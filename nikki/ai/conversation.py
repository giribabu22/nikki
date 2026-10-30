"""Multi-turn conversation context for Nikki.

This module gives Nikki the ability to:
1. Remember the last N turns of a conversation (rolling window) --
   everything she says, fed from the voice layer, and what she heard.
2. Supply the conversation history to the LLM as real messages
   (user/assistant pairs), giving the model actual conversational
   memory instead of just a flat context string.

Questions Nikki is waiting on an answer to live in nikki/ai/threads.py
(they used to be a single pending-clarification slot here).

Design principles
-----------------
* Zero I/O: everything lives in-memory for the session only.  Turns
  are not persisted to disk -- the episodic memory store already
  handles long-term storage of significant events.
* Thread-safe: a single threading.Lock guards all state so the Qt
  worker thread and any background tick both see a consistent view.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field


# Maximum number of turns kept in the rolling window.  Old turns are
# dropped from the front once the window is full.  Sized for 3-4 complete
# exchanges plus the odd ambient remark in between (those are recorded too,
# via add_spoken) -- enough for context without overwhelming the model's
# token budget.
_MAX_TURNS = 10

# Lines Nikki speaks this close together belong to one reply: a streamed AI
# answer arrives sentence by sentence, each say() blocking for its own
# playback, so consecutive sentences land a few seconds apart.
_MERGE_WINDOW_S = 20.0


@dataclass
class Turn:
    """One exchange: the speaker ('user' or 'assistant'), what was
    said, and when it happened (monotonic seconds, for recency checks)."""
    role: str        # 'user' or 'assistant'
    text: str
    timestamp: float = field(default_factory=time.monotonic)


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

    def __init__(self) -> None:
        self._turns: list[Turn] = []
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Recording turns
    # ------------------------------------------------------------------

    def add_user(self, text: str) -> None:
        """Record a user utterance."""
        with self._lock:
            self._turns.append(Turn(role="user", text=text))
            self._trim()

    def add_assistant(self, text: str) -> None:
        """Record Nikki's reply so the LLM sees both sides."""
        with self._lock:
            self._turns.append(Turn(role="assistant", text=text))
            self._trim()

    def add_spoken(self, text: str, now: float | None = None) -> None:
        """Record one line Nikki just spoke (fed from tts's said-listener,
        so it covers ambient remarks and reminders as well as replies).
        Sentences spoken back to back -- a streamed reply -- merge into the
        previous assistant turn instead of each taking a turn of its own."""
        if not text.strip():
            return
        now = time.monotonic() if now is None else now
        with self._lock:
            last = self._turns[-1] if self._turns else None
            if last is not None and last.role == "assistant" and now - last.timestamp < _MERGE_WINDOW_S:
                last.text = f"{last.text} {text}".strip()
                last.timestamp = now
                return
            self._turns.append(Turn(role="assistant", text=text, timestamp=now))
            self._trim()

    def _trim(self) -> None:
        """Keep at most _MAX_TURNS turns; drop oldest first."""
        if len(self._turns) > _MAX_TURNS:
            self._turns = self._turns[-_MAX_TURNS:]

    # ------------------------------------------------------------------
    # LLM history building
    # ------------------------------------------------------------------

    def build_history(self, max_turns: int = _MAX_TURNS) -> list[dict]:
        """Return the last max_turns turns as a list of
        {"role": ..., "content": ...} dicts suitable for splicing into
        a chat-completions messages list before the final user prompt.

        Empty assistant turns (Nikki said nothing) are skipped so the
        model doesn't see blank entries.
        """
        with self._lock:
            window = self._turns[-max_turns:]
        return [
            {"role": t.role, "content": t.text}
            for t in window
            if t.text.strip()
        ]

    def recent_user_text(self, n: int = 1) -> list[str]:
        """Return the text of the last n user turns (newest last)."""
        with self._lock:
            user_turns = [t.text for t in self._turns if t.role == "user"]
        return user_turns[-n:]

    def is_empty(self) -> bool:
        with self._lock:
            return len(self._turns) == 0

    def clear(self) -> None:
        """Reset everything -- called when a goodbye/bye is detected."""
        with self._lock:
            self._turns.clear()
