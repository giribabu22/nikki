"""Multi-turn conversation context for Nikki.

This module gives Nikki the ability to:
1. Remember the last N turns of conversation -- what she heard and what
   she said back -- across restarts, so "how did that go?" works the next
   day instead of every session starting from zero.
2. Supply the conversation history to the LLM as real messages
   (user/assistant pairs), giving the model actual conversational
   memory instead of just a flat context string.

Questions Nikki is waiting on an answer to live in nikki/ai/threads.py
(they used to be a single pending-clarification slot here).

Design principles
-----------------
* Dialogue, not a speech log: every spoken line arrives here (tts's
  said-listener), but only lines that are part of an exchange become turns
  -- a reply right after the user spoke, or the one ambient remark the user
  then answers ("Want a break?" -> "sure"). Unanswered ambient chatter
  ("Careful with that window!") used to fill the whole window and crowd
  out the actual conversation. The full speech log is the session
  journal's job.
* Persisted when given a path (NikkiState passes data/conversation.jsonl);
  in-memory only without one, which is what tests use. Covered by the
  "forget today" / "clear all Nikki memory" commands.
* Thread-safe: a single threading.Lock guards all state so the Qt
  worker thread and any background tick both see a consistent view.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from nikki.core.save import load_jsonl, save_jsonl_atomic


# Maximum number of turns kept (and handed to the model): about 20 complete
# exchanges, enough for "what were we talking about yesterday" without the
# token budget growing unbounded.
_MAX_TURNS = 40

# Lines Nikki speaks this close together belong to one reply: a streamed AI
# answer arrives sentence by sentence, each say() blocking for its own
# playback, so consecutive sentences land a few seconds apart.
_MERGE_WINDOW_S = 20.0

# A line spoken within this long of the user's last turn is the reply to it
# (an AI answer can take a while to start: planner round trips, TTS warm-up).
_REPLY_WINDOW_S = 90.0

# An ambient remark the user speaks within this long of is kept as the
# thing they're answering; older ones are dropped unheard.
_AMBIENT_KEEP_S = 300.0

# A pause this long between turns is marked in the history, so the model
# knows "the interview" was yesterday, not a minute ago.
_GAP_MARK_S = 30 * 60.0

# Upper bound on the history text sent with each reply (~2k tokens): forty
# turns of long explanations would otherwise cost more than the reply. The
# newest turns are kept; older sessions survive as reflection's summaries.
_MAX_HISTORY_CHARS = 8000

# A yes/no this soon after Nikki asked something answers her question.
_QUESTION_ANSWER_S = 120.0

# A pause this long ends a conversation. Earlier conversations still reach
# the model, but only the user's side: her own old replies, shown back to
# her, got copied word for word ("Let's update sutradhara... here's the
# code" answered "I'm bored" two days running, a week apart).
_SESSION_GAP_S = 3 * 3600.0


@dataclass
class Turn:
    """One exchange: the speaker ('user' or 'assistant'), what was said,
    when (monotonic seconds, for merge/reply windows) and the wall-clock
    time it happened (persisted, for gap markers across restarts)."""
    role: str        # 'user' or 'assistant'
    text: str
    timestamp: float = field(default_factory=time.monotonic)
    at: float = field(default_factory=time.time)


def _gap_phrase(seconds: float) -> str:
    hours = seconds / 3600
    if hours < 1:
        return f"{int(seconds // 60)} minutes"
    if hours < 24:
        return "an hour" if hours < 1.5 else f"{round(hours)} hours"
    days = round(hours / 24)
    return "a day" if days <= 1 else f"{days} days"


class ConversationContext:
    """Rolling window of recent turns.

    Usage:
        # Every line Nikki speaks (NikkiState.record_spoken, via tts):
        state.conversation.add_spoken("Got it, I'll remind you.")

        # After user speaks (commands.handle):
        state.conversation.add_user(spoken_text)

    Usage (llm.py):
        messages = state.conversation.build_history()
        # messages is a list of {"role": ..., "content": ...} dicts
        # ready to splice into the chat API call.
    """

    def __init__(self, path: Path | None = None, on_turn_dropped: Callable[[Turn], None] | None = None) -> None:
        self._path = Path(path) if path is not None else None
        self._lock = threading.Lock()
        # The latest unanswered ambient line, held back until the user
        # either answers it (it becomes a turn) or it goes stale.
        self._ambient: Turn | None = None
        # Called (outside the lock) for each USER turn _trim() permanently
        # drops past _MAX_TURNS -- NikkiState wires this to episodic_memory,
        # so what was discussed survives past the live window (llm.py's
        # talked_about reads it back; see state.py's construction).
        self._on_turn_dropped = on_turn_dropped
        self._turns: list[Turn] = self._load()

    def _load(self) -> list[Turn]:
        if self._path is None:
            return []
        turns = []
        for raw in load_jsonl(self._path, []):
            try:
                role, text, at = str(raw["role"]), str(raw["text"]), float(raw["at"])
            except (KeyError, TypeError, ValueError):
                continue
            if role in ("user", "assistant") and text.strip():
                # -inf: a turn from an earlier run never merges with, or
                # counts as the prompt for, a line spoken in this one.
                turns.append(Turn(role=role, text=text, timestamp=float("-inf"), at=at))
        return turns[-_MAX_TURNS:]

    def _save(self) -> None:
        if self._path is not None:
            save_jsonl_atomic(self._path, [{"role": t.role, "text": t.text, "at": t.at} for t in self._turns])

    # ------------------------------------------------------------------
    # Recording turns
    # ------------------------------------------------------------------

    def add_user(self, text: str, now: float | None = None) -> None:
        """Record a user utterance -- after the ambient line it answers,
        if Nikki said one recently."""
        now = time.monotonic() if now is None else now
        with self._lock:
            ambient, self._ambient = self._ambient, None
            if ambient is not None and now - ambient.timestamp < _AMBIENT_KEEP_S:
                self._turns.append(ambient)
            self._turns.append(Turn(role="user", text=text, timestamp=now))
            self._trim()
            self._save()

    def add_assistant(self, text: str) -> None:
        """Record Nikki's reply so the LLM sees both sides."""
        with self._lock:
            self._turns.append(Turn(role="assistant", text=text))
            self._trim()
            self._save()

    def add_spoken(self, text: str, now: float | None = None) -> None:
        """Record one line Nikki just spoke (fed from tts's said-listener,
        so it covers ambient remarks and reminders as well as replies).
        Sentences spoken back to back -- a streamed reply -- merge into the
        previous assistant turn instead of each taking a turn of its own; a
        line that isn't a reply is held as the pending ambient remark."""
        if not text.strip():
            return
        now = time.monotonic() if now is None else now
        with self._lock:
            ambient = self._ambient
            if ambient is not None and now - ambient.timestamp < _MERGE_WINDOW_S:
                ambient.text = f"{ambient.text} {text}".strip()
                ambient.timestamp = now
                return
            last = self._turns[-1] if self._turns else None
            if last is not None and last.role == "assistant" and now - last.timestamp < _MERGE_WINDOW_S:
                last.text = f"{last.text} {text}".strip()
                last.timestamp = now
                self._save()
                return
            if last is not None and last.role == "user" and now - last.timestamp < _REPLY_WINDOW_S:
                self._turns.append(Turn(role="assistant", text=text, timestamp=now))
                self._trim()
                self._save()
                return
            self._ambient = Turn(role="assistant", text=text, timestamp=now)

    def _trim(self) -> None:
        """Keep at most _MAX_TURNS turns; drop oldest first -- each dropped
        user turn goes to on_turn_dropped before it's gone for good (called
        under self._lock, like _save(); the callback is a single cheap
        record() call, not worth restructuring every caller to avoid)."""
        if len(self._turns) <= _MAX_TURNS:
            return
        dropped, self._turns = self._turns[:-_MAX_TURNS], self._turns[-_MAX_TURNS:]
        if self._on_turn_dropped is not None:
            for turn in dropped:
                if turn.role == "user":
                    try:
                        self._on_turn_dropped(turn)
                    except Exception:  # a failed side-effect must not cost the trim itself
                        pass

    # ------------------------------------------------------------------
    # LLM history building
    # ------------------------------------------------------------------

    def build_history(
        self, max_turns: int = _MAX_TURNS, now: float | None = None, max_chars: int = _MAX_HISTORY_CHARS
    ) -> list[dict]:
        """Return the last max_turns turns as a list of
        {"role": ..., "content": ...} dicts suitable for splicing into
        a chat-completions messages list before the final user prompt.

        A turn that follows a long pause -- or the oldest turn, when it's
        from a while ago -- is prefixed with how long ago / how much later
        it was, e.g. "[2 days ago] ...", so old exchanges read as old.
        Turns before the current conversation (a _SESSION_GAP_S pause) keep
        only what the user said, never Nikki's old replies.
        Empty assistant turns (Nikki said nothing) are skipped so the
        model doesn't see blank entries. Oldest turns are dropped once the
        text passes max_chars (the newest turn is always kept).
        """
        now = time.time() if now is None else now
        with self._lock:
            window = [t for t in self._turns[-max_turns:] if t.text.strip()]
        # This conversation: back from now until a _SESSION_GAP_S pause.
        session_start = len(window)
        edge = now
        for i in range(len(window) - 1, -1, -1):
            if edge - window[i].at >= _SESSION_GAP_S:
                break
            session_start, edge = i, window[i].at
        window = [t for i, t in enumerate(window) if i >= session_start or t.role == "user"]
        total = 0
        for keep_from in range(len(window) - 1, -1, -1):
            total += len(window[keep_from].text)
            if total > max_chars and keep_from < len(window) - 1:
                window = window[keep_from + 1:]
                break
        messages = []
        prev_at: float | None = None
        for t in window:
            content = t.text
            if prev_at is None and now - t.at >= _GAP_MARK_S:
                content = f"[{_gap_phrase(now - t.at)} ago] {content}"
            elif prev_at is not None and t.at - prev_at >= _GAP_MARK_S:
                content = f"[{_gap_phrase(t.at - prev_at)} later] {content}"
            messages.append({"role": t.role, "content": content})
            prev_at = t.at
        return messages

    def answering_question(self, now: float | None = None, within_s: float = _QUESTION_ANSWER_S) -> bool:
        """Is the user's latest turn a reply to a question Nikki just asked
        ("Want to hear the rest?" -> "yeah")? Only this run's turns count."""
        now = time.monotonic() if now is None else now
        with self._lock:
            if len(self._turns) < 2 or self._turns[-1].role != "user":
                return False
            asked = self._turns[-2]
        return asked.role == "assistant" and asked.text.rstrip().endswith("?") and now - asked.timestamp < within_s

    def user_turns_since(self, at: float) -> int:
        """How many user turns were recorded after wall-clock time `at`."""
        with self._lock:
            return sum(1 for t in self._turns if t.role == "user" and t.at > at)

    def recent_user_text(self, n: int = 1) -> list[str]:
        """Return the text of the last n user turns (newest last)."""
        with self._lock:
            user_turns = [t.text for t in self._turns if t.role == "user"]
        return user_turns[-n:]

    def is_empty(self) -> bool:
        with self._lock:
            return len(self._turns) == 0

    def clear(self) -> None:
        """Forget every turn, on disk too ("clear all Nikki memory")."""
        with self._lock:
            self._turns.clear()
            self._ambient = None
            self._save()

    def forget_today(self, now: float | None = None) -> int:
        """Drop the turns from today; returns how many were removed."""
        midnight = datetime.fromtimestamp(time.time() if now is None else now).replace(
            hour=0, minute=0, second=0, microsecond=0
        ).timestamp()
        with self._lock:
            kept = [t for t in self._turns if t.at < midnight]
            removed = len(self._turns) - len(kept)
            self._turns = kept
            self._ambient = None
            if removed:
                self._save()
        return removed
