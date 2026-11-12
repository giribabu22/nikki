"""Learning from conversation: what Nikki takes away from talking with you.

semantic_memory's passive extraction is a handful of regexes (name/job/
city/pet) -- deliberately narrow, since a regex can't tell "I love
cricket" from "I'd love to sleep". With an AI key there's a better reader:
every few exchanges that reached the model, one background call reads the
recent turns and pulls out what a friend would remember --

* durable facts (interests, goals, what they're working on, people in
  their life) -> semantic memory, source="conversation", so "what do you
  know about me" and every later reply can use them;
* one line on what you talked about and how they seemed -> an episodic
  "conversation" entry, so the next day she can ask how the interview
  went instead of starting from zero.

Same opt-in as the regex extraction (NIKKI_PASSIVE_MEMORY=true): learning
things the user never asked to be remembered is the privacy-sensitive
part, and it stays off unless they turn it on. Never speaks, never blocks
the reply (runs on a daemon thread after it), and every failure is silent
-- a missed fact is harmless.
"""
from __future__ import annotations

import json
import threading
import time

from nikki.ai import llm
from nikki.ai.semantic_memory import passive_memory_enabled
from nikki.core import debug_log

# Reflect after this many new user turns -- often enough that today's topic
# is caught the same day, rarely enough to be one cheap call per few
# exchanges.
_EVERY_N_USER_TURNS = 3
_HISTORY_TURNS = 12
_MAX_FACTS_PER_PASS = 4

PREDICATES = (
    "name", "likes", "dislikes", "interest", "works_on", "job", "works_at",
    "lives_in", "goal", "family", "pet_name", "birthday", "note", "decision", "lesson", "task",
)
_LONG_KINDS = ("decision", "lesson")  # a choice and its reason, or a problem and its fix

_PROMPT = (
    "You maintain the long-term memory of Nikki, a desktop companion, about the user. "
    "Read the recent conversation and return ONLY a JSON object: "
    '{"facts": [{"kind": "...", "value": "..."}], "topic": "..."}. '
    "facts: durable things about the user worth remembering for weeks -- interests, likes and "
    "dislikes, what they work on, goals, people and pets in their life. kind is one of: "
    + ", ".join(PREDICATES)
    + ". value is a short phrase (e.g. kind \"interest\", value \"cricket\"). Only include facts the "
    "user clearly stated about themselves; skip passing moods, guesses, anything about Nikki, and "
    "anything already in the known list. Also keep, as kind \"decision\", a choice the user made with "
    "its reason (e.g. \"use SQLite because it works offline\"), and, as kind \"lesson\", a problem and what "
    "fixed it (e.g. \"the build failed on a missing DLL; reinstalling fixed it\"); those may be a full "
    "sentence. Also kind \"task\": something the user said they need to do (e.g. \"send the invoice by Friday\"); "
    "these are only suggestions the user will review. Usually there are none -- an empty list is fine. "
    "topic: one short sentence in the past tense, naming the user, about what you talked about and "
    "how they seemed (e.g. \"Prem was nervous about Friday's Python interview\"), or an empty string "
    "if it was only small talk or commands."
)


def parse_reflection(content: str | None) -> tuple[list[tuple[str, str]], str]:
    """(facts, topic) from the model's JSON reply. Pure and forgiving: a
    fenced block is unwrapped, an unknown kind or blank value is skipped,
    and anything unparseable yields ([], "") -- never raises."""
    if not content:
        return [], ""
    raw = content.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw[:4].lower() == "json":
            raw = raw[4:]
    try:
        data = json.loads(raw.strip())
    except ValueError:
        return [], ""
    if not isinstance(data, dict):
        return [], ""
    facts = []
    for item in data.get("facts") or []:
        if not isinstance(item, dict):
            continue
        kind, value = item.get("kind"), item.get("value")
        if kind in PREDICATES and isinstance(value, str) and value.strip():
            facts.append((kind, value.strip()[:160 if kind in _LONG_KINDS else 80]))
    topic = data.get("topic")
    topic = topic.strip()[:200] if isinstance(topic, str) else ""
    return facts[:_MAX_FACTS_PER_PASS], topic


class ConversationReflector:
    def __init__(self, state) -> None:
        self._state = state
        self._lock = threading.Lock()
        self._running = False
        self._last_at = time.time()

    def enabled(self) -> bool:
        return llm.available() and passive_memory_enabled()

    def note_exchange(self) -> None:
        """Called after each reply the model gave; starts a background
        reflection once enough new user turns have built up."""
        conv = getattr(self._state, "conversation", None)
        if conv is None or not self.enabled():
            return
        with self._lock:
            if self._running or conv.user_turns_since(self._last_at) < _EVERY_N_USER_TURNS:
                return
            self._running = True
        threading.Thread(target=self._run, name="nikki-reflect", daemon=True).start()

    def _run(self) -> None:
        try:
            self.reflect()
        finally:
            with self._lock:
                self._running = False

    def reflect(self, now: float | None = None) -> tuple[list[tuple[str, str]], str]:
        """One synchronous pass over the recent turns; stores and returns
        what it learned."""
        state = self._state
        self._last_at = time.time() if now is None else now
        history = state.conversation.build_history(_HISTORY_TURNS)
        if not any(m["role"] == "user" for m in history):
            return [], ""
        semantic = getattr(state, "semantic_memory", None)
        known = [f"{f['predicate']}: {f['value']}" for f in semantic.facts()] if semantic else []
        transcript = "\n".join(f"{'User' if m['role'] == 'user' else 'Nikki'}: {m['content']}" for m in history)
        content = llm.chat(
            [
                {"role": "system", "content": _PROMPT},
                {"role": "user", "content": f"Known already: {'; '.join(known) or 'nothing'}\n\nConversation:\n{transcript}"},
            ],
            max_tokens=250,
            temperature=0.2,
        )
        facts, topic = parse_reflection(content)
        proposed = getattr(state, "proposed_tasks", None)
        notes = getattr(state, "notes", None)
        for predicate, value in facts:
            if predicate == "task":
                # Suggestions only: she never adds a to-do from a guess about what you said.
                if proposed is not None and not (notes is not None and any(value.lower() == t["text"].lower() for t in notes.pending_todos())):
                    proposed.add(value)
            elif semantic is not None:
                semantic.remember(predicate, value, source="conversation", confidence=0.7, importance=0.5)
        episodic = getattr(state, "episodic_memory", None)
        if topic and episodic is not None:
            episodic.record("conversation", topic, source="conversation", importance=0.4)
        debug_log.log("memory", action="reflect", facts=len(facts), topic=bool(topic))
        return facts, topic
