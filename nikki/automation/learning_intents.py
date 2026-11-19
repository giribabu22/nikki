"""Voice commands for learning and career (P8 of docs/NIKKI_INTELLIGENCE_PLAN.md).
Registered from commands.py like planning_intents.
"""
from __future__ import annotations

import re
from typing import Any

from nikki.core.intents import ActionResult, Intent, REGISTRY, Risk
from nikki.interaction import tts
from nikki.mind import learning

_START_RE = re.compile(
    r"^(?:i am|i'm|im) (?:now |currently )?learning (?P<t1>.+)$|^(?:i want to learn|start learning|help me learn|let's learn) (?P<t2>.+)$"
)
_PAUSE_RE = re.compile(r"^(?:stop|pause) learning (?P<t>.+)$")
_COVER_RE = re.compile(r"^i (?:covered|finished|learned|learnt|did) (?P<sub>.+?) (?:in|for|of) (?P<t>.+)$")
_ADD_RE = re.compile(r"^add (?P<sub>.+) to my (?P<t>.+?) roadmap$")
_EXERCISE_WORDS = [
    "give me an exercise", "what should i practice", "what should i practise", "what should i learn next",
    "what should i study", "next exercise", "give me something to practice",
]
_DONE_WORDS = ["i did the exercise", "i finished the exercise", "exercise done", "i completed the exercise", "done with the exercise"]
_ON_RE = re.compile(r"\b(?:on|in|for|about)\s+(?P<t>[a-z][a-z.+# ]*?)(?=\s+(?:for|with)\s+\d|\s*$)", re.I)
_MIN_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|minutes?|mins?)", re.I)


def _minutes(text: str, default: int = 30) -> int:
    m = _MIN_RE.search(text)
    if not m:
        return default
    value = float(m.group(1)) * (60 if m.group(2).lower().startswith("h") else 1)
    return max(10, min(int(value), 240))


def _known(name: str) -> bool:
    return learning.canonical(name) in learning.known_topics()


def register(cmd_mod: Any) -> None:
    def _store(state):
        return getattr(state, "learning", None)

    def _handle_start(state, text, match_info=None, **_kw):
        info = match_info or {}
        name = (info.get("t1") or info.get("t2") or "").strip(" .")
        store = _store(state)
        if store is None or not name:
            tts.say("What are you learning?")
            return ActionResult(intent="START_LEARNING", ok=False)
        topic = store.start(name)
        has_map = bool(learning.roadmap(topic.name))
        tts.say(f"Great, {topic.name} it is. " + ("Ask me for an exercise whenever you have time." if has_map
                else f"I don't have a roadmap for {topic.name} yet. Add steps with, add loops to my {topic.name} roadmap."))
        cmd_mod._action_done(state, "start_learning", topic.name)
        return ActionResult(intent="START_LEARNING", detail=topic.name, is_action=False)

    def _pick_topic(store, named: str | None):
        if named:
            return store.start(named) if store.get(named) is None else store.get(named)
        active = store.topics(active_only=True)
        if not active:
            return None
        # several: the one practised least recently
        return min(active, key=lambda t: max((c["at"] for c in t.covered), default=t.started_at))

    def _handle_exercise(state, text, **_kw):
        store = _store(state)
        if store is None:
            return ActionResult(intent="LEARNING_EXERCISE", ok=False)
        named = None
        found = _ON_RE.search(text)
        if found and _known(found.group("t").strip()):
            named = found.group("t").strip()
        topic = _pick_topic(store, named)
        if topic is None:
            tts.say("Tell me what you're learning first, like I'm learning numpy.")
            return ActionResult(intent="LEARNING_EXERCISE", ok=False)
        weak: list[str] = []
        interviews = getattr(state, "interviews", None)
        if interviews is not None:
            rows = [s for s in interviews.sessions() if learning.canonical(s.get("topic", "")) == topic.name]
            weak = [w for w in (rows[-1].get("weak_areas") if rows else []) or [] if isinstance(w, str)]
        ex = learning.next_exercise(topic.name, topic.covered_names, _minutes(text), weak)
        if ex is None:
            has_map = bool(learning.roadmap(topic.name))
            tts.say(f"You've covered everything on my {topic.name} roadmap. Nice work." if has_map
                    else f"I don't have a roadmap for {topic.name} yet. Add steps with, add loops to my {topic.name} roadmap.")
            return ActionResult(intent="LEARNING_EXERCISE", ok=has_map)
        store.offered(ex.topic, ex.subtopic)
        tts.say(learning.describe_exercise(ex, topic.covered_names))
        cmd_mod._action_done(state, "learning_exercise", f"{ex.topic}: {ex.subtopic}")
        return ActionResult(intent="LEARNING_EXERCISE", detail=ex.subtopic, is_action=False)

    def _cover(state, topic_name: str, sub: str) -> ActionResult:
        store = _store(state)
        topic = store.start(topic_name) if store.get(topic_name) is None else store.get(topic_name)
        store.cover(topic.name, sub)
        left = learning.next_exercise(topic.name, store.get(topic.name).covered_names, 240)
        tts.perform(f"Marked {sub} as covered in {topic.name}." + ("" if left else f" That finishes the {topic.name} roadmap."), "happy")
        cmd_mod._action_done(state, "learning_covered", f"{topic.name}: {sub}")
        return ActionResult(intent="LEARNING_COVERED", detail=sub, is_action=False)

    def _handle_cover(state, text, match_info=None, **_kw):
        info = match_info or {}
        return _cover(state, info.get("t", "").strip(), info.get("sub", "").strip(" ."))

    def _handle_exercise_done(state, text, **_kw):
        store = _store(state)
        last = store.last_offered() if store is not None else None
        if last is None:
            tts.say("I haven't given you an exercise recently. Which subtopic did you cover?")
            return ActionResult(intent="LEARNING_COVERED", ok=False)
        return _cover(state, *last)

    def _handle_progress(state, text, **_kw):
        store = _store(state)
        tts.say(learning.describe_progress(store) if store is not None else "I'm not tracking any learning yet.")
        return ActionResult(intent="LEARNING_PROGRESS")

    def _handle_gaps(state, text, **_kw):
        interviews = getattr(state, "interviews", None)
        goals = getattr(state, "goals", None)
        long_goals = [g.text for g in goals.active("long")] if goals is not None else []
        gaps = learning.interview_gaps(interviews.sessions() if interviews is not None else [])
        tts.say(learning.describe_gaps(gaps, long_goals))
        return ActionResult(intent="LEARNING_GAPS")

    def _handle_pause(state, text, match_info=None, **_kw):
        store = _store(state)
        name = (match_info or {}).get("t", "").strip(" .")
        ok = bool(store is not None and store.pause(name))
        tts.say(f"Okay, I've paused {learning.canonical(name)}." if ok else f"You weren't learning {name}.")
        return ActionResult(intent="PAUSE_LEARNING", ok=ok)

    def _handle_add_subtopic(state, text, match_info=None, **_kw):
        info = match_info or {}
        sub, topic = info.get("sub", "").strip(" ."), info.get("t", "").strip(" .")
        if not sub or not topic:
            return ActionResult(intent="ADD_SUBTOPIC", ok=False)
        learning.add_subtopic(topic, sub)
        tts.say(f"Added {sub} to your {learning.canonical(topic)} roadmap.")
        return ActionResult(intent="ADD_SUBTOPIC")

    def _cover_matcher(text):
        m = _COVER_RE.match(text.strip().lower())
        return {"sub": m.group("sub"), "t": m.group("t")} if m and _known(m.group("t").strip()) else None

    def reg(name, description, matcher, handler, priority=78):
        REGISTRY.register(Intent(name=name, description=description, risk=Risk.LOW, priority=priority,
                                 category="Learning", matcher=matcher, handler=handler))

    reg("START_LEARNING", "Start learning a topic", _START_RE, _handle_start)
    reg("LEARNING_EXERCISE", "Give the next practice exercise", _EXERCISE_WORDS, _handle_exercise)
    reg("LEARNING_COVERED_LAST", "Mark the last exercise done", _DONE_WORDS, _handle_exercise_done, priority=79)
    reg("LEARNING_COVERED", "Mark a subtopic covered", _cover_matcher, _handle_cover)
    reg("LEARNING_PROGRESS", "Say what you are learning and how far", ["what am i learning", "my learning progress", "how is my learning going", "how's my learning going"], _handle_progress)
    reg("LEARNING_GAPS", "Say the gaps from interview practice", ["where are my gaps", "what are my weak topics", "what are my knowledge gaps", "what are my learning gaps"], _handle_gaps)
    reg("PAUSE_LEARNING", "Pause a learning topic", _PAUSE_RE, _handle_pause)
    reg("ADD_SUBTOPIC", "Add a step to a roadmap", _ADD_RE, _handle_add_subtopic)
