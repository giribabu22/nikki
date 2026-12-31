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

from nikki.core.redact import redact_sensitive
from nikki.core.save import load_jsonl, save_jsonl_atomic


_MAX_TURNS = 40

_MERGE_WINDOW_S = 20.0

_REPLY_WINDOW_S = 180.0

_AMBIENT_KEEP_S = 300.0

_GAP_MARK_S = 30 * 60.0

_MAX_HISTORY_CHARS = 8000

_QUESTION_ANSWER_S = 120.0

_SESSION_GAP_S = 3 * 3600.0

_SUMMARY_MAX_CHARS = 400

_SUMMARY_ITEM_MAX_CHARS = 80


@dataclass
class Turn:
    """One exchange: the speaker ('user' or 'assistant'), what was said,
    when (monotonic seconds, for merge/reply windows) and the wall-clock
    time it happened (persisted, for gap markers across restarts)."""
    role: str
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


def _format_turns(turns: list[Turn], now: float) -> list[dict]:
    messages = []
    prev_at: float | None = None
    for t in turns:
        content = t.text
        if prev_at is None and now - t.at >= _GAP_MARK_S:
            content = f"[{_gap_phrase(now - t.at)} ago] {content}"
        elif prev_at is not None and t.at - prev_at >= _GAP_MARK_S:
            content = f"[{_gap_phrase(t.at - prev_at)} later] {content}"
        messages.append({"role": t.role, "content": content})
        prev_at = t.at
    return messages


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
        self._ambient: Turn | None = None
        self._on_turn_dropped = on_turn_dropped
        self._rolling_summary: str = ""
        self._rolling_summary_at: float = 0.0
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
            if role == "summary" and text.strip():
                self._rolling_summary = text.strip()
                self._rolling_summary_at = at
            elif role in ("user", "assistant") and text.strip():
                turns.append(Turn(role=role, text=text, timestamp=float("-inf"), at=at))
        return turns[-_MAX_TURNS:]

    def _save(self) -> None:
        if self._path is not None:
            rows = []
            if self._rolling_summary:
                rows.append({"role": "summary", "text": redact_sensitive(self._rolling_summary), "at": self._rolling_summary_at})
            rows.extend({"role": t.role, "text": redact_sensitive(t.text), "at": t.at} for t in self._turns)
            save_jsonl_atomic(self._path, rows)

    def add_user(self, text: str, now: float | None = None) -> None:
        """Record a user utterance -- after the ambient line it answers,
        if Nikki said one recently."""
        now = time.monotonic() if now is None else now
        with self._lock:
            ambient, self._ambient = self._ambient, None
            if ambient is not None and now - ambient.timestamp < _AMBIENT_KEEP_S:
                self._turns.append(ambient)
            self._turns.append(Turn(role="user", text=redact_sensitive(text), timestamp=now))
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

    def _append_summary(self, dropped: list[Turn]) -> None:
        items = [s for s in self._rolling_summary.split("; ") if s] if self._rolling_summary else []
        for i, turn in enumerate(dropped):
            self._rolling_summary_at = max(self._rolling_summary_at, turn.at)
            if turn.role != "user":
                continue
            cleaned = " ".join(turn.text.split()).strip()
            if not cleaned:
                continue
            if i > 0 and dropped[i - 1].role == "assistant" and len(cleaned.split()) <= 3:
                prev = " ".join(dropped[i - 1].text.split())[:45].rstrip(" .")
                cur = cleaned[:30].rstrip(" .")
                snippet = f"{prev} -> {cur}" if prev else cur
            else:
                snippet = cleaned
                if len(snippet) > _SUMMARY_ITEM_MAX_CHARS:
                    snippet = snippet[: _SUMMARY_ITEM_MAX_CHARS - 3].rstrip() + "..."
            if snippet and (not items or items[-1] != snippet):
                items.append(snippet)
        while len(items) > 1 and len("; ".join(items)) > _SUMMARY_MAX_CHARS:
            items.pop(0)
        summary = "; ".join(items)
        if len(summary) > _SUMMARY_MAX_CHARS:
            summary = summary[-_SUMMARY_MAX_CHARS:].lstrip("; ")
        self._rolling_summary = summary

    def rolling_summary(self) -> str:
        with self._lock:
            return self._rolling_summary

    def _trim(self) -> None:
        """Keep at most _MAX_TURNS turns; drop oldest first -- updating the
        lightweight rolling summary and handing each dropped user turn to
        on_turn_dropped before it's gone for good (called under self._lock,
        like _save(); the callback is a single cheap record() call, not worth
        restructuring every caller to avoid)."""
        if len(self._turns) <= _MAX_TURNS:
            return
        dropped, self._turns = self._turns[:-_MAX_TURNS], self._turns[-_MAX_TURNS:]
        self._append_summary(dropped)
        if self._on_turn_dropped is not None:
            for turn in dropped:
                if turn.role == "user":
                    try:
                        self._on_turn_dropped(turn)
                    except Exception as _nikki_exc:
                        from nikki.core.app_log import report_error as _nikki_report_error
                        _nikki_report_error("ai.conversation:239", _nikki_exc)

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
        what the user said plus any paired assistant turn immediately preceding
        a pre-gap user turn, while dropping stale post-user replies.
        Empty assistant turns (Nikki said nothing) are skipped so the
        model doesn't see blank entries. Oldest turns are dropped once the
        formatted text (including gap prefixes) passes max_chars (the newest
        turn is always kept).
        """
        if max_turns <= 0:
            return []
        now = time.time() if now is None else now
        with self._lock:
            turns = [t for t in self._turns if t.text.strip()]
            summary = self._rolling_summary
        summary_msg = (
            {"role": "system", "content": f"Earlier conversation summary: {summary}"}
            if summary and max_turns >= 2
            else None
        )
        turn_budget = max_turns - 1 if summary_msg is not None else max_turns
        window = turns[-turn_budget:]
        session_start = len(window)
        edge = now
        for i in range(len(window) - 1, -1, -1):
            if edge - window[i].at >= _SESSION_GAP_S:
                break
            session_start, edge = i, window[i].at
        window = [
            t
            for i, t in enumerate(window)
            if i >= session_start
            or t.role == "user"
            or (
                t.role == "assistant"
                and i + 1 < session_start
                and window[i + 1].role == "user"
                and window[i + 1].at - t.at < _SESSION_GAP_S
            )
        ]
        if not window:
            if summary_msg is not None and len(summary_msg["content"]) <= max_chars:
                return [summary_msg]
            return []
        messages = _format_turns(window[-1:], now)
        for keep_from in range(len(window) - 2, -1, -1):
            candidate = _format_turns(window[keep_from:], now)
            if sum(len(m["content"]) for m in candidate) > max_chars:
                break
            messages = candidate
        if summary_msg is not None:
            used = sum(len(m["content"]) for m in messages)
            if used + len(summary_msg["content"]) <= max_chars:
                messages = [summary_msg, *messages]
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

    def recent_turns(self, n: int = 16) -> list[Turn]:
        with self._lock:
            chosen = self._turns[-max(0, int(n)):] if n else []
            return [Turn(role=t.role, text=t.text, timestamp=t.timestamp, at=t.at) for t in chosen]

    def seconds_since_user(self, now: float | None = None) -> float:
        with self._lock:
            stamps = [t.timestamp for t in self._turns if t.role == "user"]
        if not stamps:
            return 1e9
        return max(0.0, (time.monotonic() if now is None else now) - stamps[-1])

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
            self._rolling_summary = ""
            self._rolling_summary_at = 0.0
            self._save()

    def forget_matching(self, term: str) -> int:
        needle = str(term or "").strip().lower()
        if not needle:
            return 0
        with self._lock:
            kept = [t for t in self._turns if needle not in t.text.lower()]
            removed = len(self._turns) - len(kept)
            self._turns = kept
            if self._ambient is not None and needle in self._ambient.text.lower():
                self._ambient = None
            summary_cleared = bool(self._rolling_summary) and needle in self._rolling_summary.lower()
            if summary_cleared:
                self._rolling_summary = ""
                self._rolling_summary_at = 0.0
            if removed or summary_cleared:
                self._save()
        return removed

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
            summary_cleared = False
            if self._rolling_summary and self._rolling_summary_at >= midnight:
                self._rolling_summary = ""
                self._rolling_summary_at = 0.0
                summary_cleared = True
            if removed or summary_cleared:
                self._save()
        return removed
