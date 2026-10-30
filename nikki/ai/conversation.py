"""Multi-turn conversation context for Nikki.

This module gives Nikki the ability to:
1. Remember the last N turns of a conversation (rolling window).
2. Ask a clarifying question and remember what she asked, so the
   very next utterance can be treated as the answer rather than a
   fresh command.
3. Supply the conversation history to the LLM as real messages
   (user/assistant pairs), giving the model actual conversational
   memory instead of just a flat context string.

Design principles
-----------------
* Zero I/O: everything lives in-memory for the session only.  Turns
  are not persisted to disk -- the episodic memory store already
  handles long-term storage of significant events.
* Thread-safe: a single threading.Lock guards all state so the Qt
  worker thread and any background tick both see a consistent view.
* Graceful degradation: if the LLM is not available, clarification
  questions still work -- the next turn is routed back as an answer,
  even if the reply that uses it is canned rather than AI-generated.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Optional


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
    """Rolling window of recent turns plus optional clarification state.

    Usage (commands.py):
        # After Nikki speaks:
        state.conversation.add_assistant("Got it, I'll remind you.")

        # After user speaks:
        state.conversation.add_user(spoken_text)

        # Before dispatching: resolve a pending clarification
        if state.conversation.has_pending_clarification():
            answer = state.conversation.resolve(spoken_text)
            # nswer is the original intent that needs the argument
            # e.g. "open project" -- caller fills in the blank

    Usage (llm.py):
        messages = state.conversation.build_history()
        # messages is a list of {"role": ..., "content": ...} dicts
        # ready to splice into the chat API call.
    """

    def __init__(self) -> None:
        self._turns: list[Turn] = []
        self._lock = threading.Lock()
        # When Nikki asks "which one?" or "for how long?", she records
        # the INTENT that needs the answer and the question she asked.
        self._pending_intent: str | None = None   # e.g. "open_project"
        self._pending_question: str | None = None # what she literally asked

    # ------------------------------------------------------------------
    # Recording turns
    # ------------------------------------------------------------------

    def add_user(self, text: str) -> None:
        """Record a user utterance.  Clears pending clarification so
        two unanswered questions never stack up."""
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
    # Clarification flow
    # ------------------------------------------------------------------

    def ask_clarification(self, intent: str, question: str) -> None:
        """Called when a command needs a missing argument.
        intent   -- a short tag for what command is pending,
                      e.g. 'open_project', 'weather', 'reminder_what'
        question -- the spoken question Nikki will say (caller does
                      the actual tts.say; this just records it).
        """
        with self._lock:
            self._pending_intent = intent
            self._pending_question = question

    def has_pending_clarification(self) -> bool:
        """True if the PREVIOUS turn was a clarifying question that has
        not yet been answered."""
        with self._lock:
            return self._pending_intent is not None

    def resolve(self, answer_text: str) -> str | None:
        """Consume a pending clarification and return the intent tag.
        The caller uses the tag to decide how to handle nswer_text.
        Returns None if there was no pending clarification (so callers
        can safely call this unconditionally).
        """
        with self._lock:
            intent = self._pending_intent
            self._pending_intent = None
            self._pending_question = None
            return intent

    def pending_intent(self) -> str | None:
        """Read the pending intent WITHOUT consuming it (for logging/debug)."""
        with self._lock:
            return self._pending_intent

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
        """Return the text of the last 
 user turns (newest last)."""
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
            self._pending_intent = None
            self._pending_question = None
