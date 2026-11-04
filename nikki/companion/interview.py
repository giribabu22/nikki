"""Interview Buddy: a voice-driven mock-interview mode built on the same
patterns as the rest of the pet -- pure logic separated from I/O (games.py's
listen_fn/say_fn injection), JSON persistence via save.py's atomic helpers
(reminders.py/memory.py's pattern), and an LLM path that is *optional*: with
no AI brain (no local brain, no NIKKI_LLM_API_KEY), sessions still run end-to-end off a small
built-in question bank and a heuristic evaluator -- same "inert without a
key, never a hard requirement" contract llm.py already established for the
unmatched-input fallback.

Every session is appended to data/interviews.json (topic, level, questions,
answers, per-answer feedback, final score, strengths/weak areas) so later
sessions can open with a callback to what was weak last time -- the "smart
learning" hook from the feature proposal, kept to the one thing that's
cheap and genuinely useful without a whole analytics dashboard: `recall_line`.
"""
from __future__ import annotations

import json
import random
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from nikki.ai import llm
from nikki.core.config import DATA_DIR, OWNER_NAME
from nikki.core.save import load_json, save_json_atomic

INTERVIEWS_FILE = DATA_DIR / "interviews.json"

TOPICS = [
    "node.js", "react", "system design", "aws", "postgresql",
    "java", "python", "devops", "hr", "communication", "general",
]
LEVELS = ["beginner", "intermediate", "senior", "lead"]
TYPES = ["technical", "hr", "system design", "coding", "behavioral", "mixed"]

# Spoken aliases -> canonical topic. Checked longest-phrase-first so
# "system design" (itself a topic AND a type) isn't shadowed by a shorter
# accidental substring match.
_TOPIC_ALIASES = {
    "node.js": "node.js", "node js": "node.js", "nodejs": "node.js", "node": "node.js",
    "react": "react", "react.js": "react", "reactjs": "react",
    "system design": "system design",
    "aws": "aws", "amazon web services": "aws",
    "postgresql": "postgresql", "postgres": "postgresql",
    "java": "java",
    "python": "python",
    "devops": "devops",
    "hr": "hr",
    "communication": "communication",
}

_LEVEL_ALIASES = {"beginner": "beginner", "junior": "beginner",
                   "intermediate": "intermediate", "mid level": "intermediate", "mid-level": "intermediate",
                   "senior": "senior", "lead": "lead", "principal": "lead"}

_TYPE_ALIASES = {"technical": "technical", "hr": "hr", "system design": "system design",
                  "coding": "coding", "behavioral": "behavioral", "behavioural": "behavioral",
                  "mixed": "mixed"}

# minutes -> roughly how many questions fit in that slot at a considered,
# one-at-a-time pace (not rapid-fire) -- used both to size a session and to
# round a spoken duration to the nearest supported slot.
_DURATION_QUESTIONS = {5: 2, 15: 4, 30: 8, 60: 15}

_DURATION_RE = re.compile(r"(\d+)\s*(?:minute|min)s?\b")


@dataclass
class InterviewConfig:
    topic: str = "general"
    level: str = "intermediate"
    itype: str = "mixed"
    duration_min: int = 15
    score_offline: bool = False


def _find_alias(text: str, aliases: dict[str, str]) -> str | None:
    for phrase in sorted(aliases, key=len, reverse=True):
        if phrase in text:
            return aliases[phrase]
    return None


def parse_config(text: str | None) -> InterviewConfig:
    """Pulls topic/level/type/duration out of a spoken request ("start a 30
    minute senior system design interview"). Anything not mentioned falls
    back to a sensible default rather than requiring every field to be
    spoken -- "start interview" alone is a valid, fully-configured request."""
    text = (text or "").lower()
    config = InterviewConfig()

    topic = _find_alias(text, _TOPIC_ALIASES)
    if topic:
        config.topic = topic

    level = _find_alias(text, _LEVEL_ALIASES)
    if level:
        config.level = level

    itype = _find_alias(text, _TYPE_ALIASES)
    if itype:
        config.itype = itype
    elif config.topic == "system design":
        # the topic implies the type unless the user said otherwise
        config.itype = "system design"
    elif config.topic == "hr":
        config.itype = "hr"

    match = _DURATION_RE.search(text)
    if match:
        minutes = int(match.group(1))
        # snap to the nearest supported slot rather than rejecting an
        # unsupported number outright (e.g. "20 minutes" -> 15).
        config.duration_min = min(_DURATION_QUESTIONS, key=lambda m: abs(m - minutes))

    return config


def question_count(duration_min: int) -> int:
    return _DURATION_QUESTIONS.get(duration_min, 4)


# -- fallback question bank (no LLM key required) ---------------------------

_GENERAL_QUESTIONS = [
    "Tell me about a project you're proud of and your specific role in it.",
    "Describe a time you disagreed with a teammate. How did you handle it?",
    "What's a mistake you made recently, and what did you learn from it?",
    "How do you prioritize when you have multiple deadlines at once?",
    "Walk me through how you'd debug a production issue you've never seen before.",
]

_QUESTION_BANK: dict[str, list[str]] = {
    "node.js": [
        "How does the event loop handle a mix of I/O and CPU-bound work in Node.js?",
        "What's the difference between process.nextTick and setImmediate?",
        "How would you handle an unhandled promise rejection in a long-running service?",
        "Explain how streams help with processing a large file without high memory use.",
    ],
    "react": [
        "What's the difference between useMemo and useCallback, and when would you reach for each?",
        "How does React's reconciliation decide whether to re-render a component?",
        "Walk me through how you'd debug a component that re-renders too often.",
        "When would you lift state up versus reach for a context provider?",
    ],
    "system design": [
        "Design a URL shortener that needs to handle high read traffic. Walk me through your approach.",
        "How would you design a rate limiter for a public API?",
        "Design a notification system that can fan out to millions of users.",
        "How would you shard a database that's outgrown a single instance?",
    ],
    "aws": [
        "How would you design a highly available web app across multiple availability zones?",
        "What's the difference between an Application Load Balancer and a Network Load Balancer?",
        "How would you secure secrets for a Lambda function?",
        "Walk me through how you'd set up autoscaling for a spiky traffic pattern.",
    ],
    "postgresql": [
        "How does a B-tree index speed up a query, and when could it hurt write performance?",
        "Explain the difference between a clustered read and a full table scan, and how you'd spot one in EXPLAIN output.",
        "How would you design a schema for a many-to-many relationship, and what indexes would you add?",
        "What's a deadlock, and how would you go about diagnosing one in Postgres?",
    ],
    "java": [
        "What's the difference between an abstract class and an interface, and when would you choose each?",
        "How does the JVM garbage collector decide when to reclaim an object?",
        "Explain how you'd make a class thread-safe without over-synchronizing it.",
        "Walk me through what happens when you throw a checked exception versus an unchecked one.",
    ],
    "python": [
        "What's the difference between a list and a generator, and when would each blow up your memory usage?",
        "How does Python's GIL affect a CPU-bound multithreaded program?",
        "Explain how you'd debug a memory leak in a long-running Python service.",
        "What's the difference between *args/**kwargs and how would you use them in a decorator?",
    ],
    "devops": [
        "How would you design a CI/CD pipeline for a service with a strict zero-downtime requirement?",
        "What's the difference between blue-green and canary deployments?",
        "How would you set up alerting so you catch a real incident without drowning in noise?",
        "Walk me through how you'd roll back a bad deploy that's already serving traffic.",
    ],
    "hr": [
        "Tell me about yourself and why you're interested in this role.",
        "Where do you see yourself in three to five years?",
        "Describe a conflict with a manager or teammate and how you resolved it.",
        "Why are you looking to leave your current role?",
        "What's a strength and a weakness you'd bring to this team?",
    ],
    "communication": [
        "Explain a technical concept you know well to someone with no technical background.",
        "Describe a time you had to deliver bad news to a stakeholder. How did you frame it?",
        "How do you make sure a distributed/remote team stays aligned on priorities?",
        "Tell me about a time your first explanation didn't land, and how you adjusted.",
    ],
}


def _bank_questions(topic: str, count: int, rng=None) -> list[str]:
    rng = rng or random
    pool = list(_QUESTION_BANK.get(topic, _GENERAL_QUESTIONS))
    if len(pool) < count:
        # pad with the general pool (deduped) rather than repeating a
        # topic-specific question within the same session.
        pool += [q for q in _GENERAL_QUESTIONS if q not in pool]
    rng.shuffle(pool)
    return pool[:count]


_ACK_PHRASES = (
    "Got it, thanks.",
    "Okay, noted.",
    "Alright, thanks for that.",
    "I hear you.",
    "Thanks for walking me through that.",
    "Okay, appreciate the answer.",
)

_TOPIC_CONCEPTS: dict[str, list[str]] = {
    "node.js": ["event loop", "nexttick", "setimmediate", "promise", "stream", "buffer", "async", "cluster", "worker", "i/o", "callback"],
    "react": ["usememo", "usecallback", "hook", "reconciliation", "render", "re-render", "state", "context", "provider", "virtual dom", "props"],
    "system design": ["cache", "load balancer", "sharding", "database", "latency", "throughput", "cdn", "scale", "partition", "consistency", "availability", "key-value"],
    "aws": ["availability zone", "az", "alb", "nlb", "lambda", "secrets", "iam", "s3", "ec2", "autoscale", "cloudwatch"],
    "postgresql": ["index", "btree", "b-tree", "scan", "explain", "foreign key", "join", "deadlock", "transaction", "acid", "vacuum"],
    "java": ["interface", "abstract", "garbage collect", "jvm", "thread", "synchronize", "exception", "checked", "unchecked", "heap"],
    "python": ["generator", "yield", "gil", "thread", "multiprocess", "memory", "tracemalloc", "gc", "decorator", "args", "kwargs"],
    "devops": ["ci/cd", "pipeline", "zero-downtime", "blue-green", "canary", "deploy", "alert", "monitor", "rollback", "docker", "kubernetes"],
    "hr": ["team", "role", "grow", "conflict", "manager", "resolve", "strength", "weakness", "learn", "collaborate"],
    "communication": ["technical", "audience", "simplify", "stakeholder", "remote", "align", "explain", "adjust", "feedback"],
    "general": ["approach", "debug", "test", "measure", "tradeoff", "collaborate", "priority", "problem", "solve"],
}


def _evaluate_answer_offline(question: str, answer: str, topic: str = "general") -> tuple[int, list[str], list[str]]:
    """Evaluates an answer against keyword/concept coverage for the given question and topic."""
    text = (answer or "").lower().strip()
    words = text.split()
    if not words or len(words) < 2 or text in ("not sure", "don't know", "dont know", "pass", "no idea"):
        return 0, [], ["basic answer structure"]

    expected_pool = _TOPIC_CONCEPTS.get(topic, _TOPIC_CONCEPTS["general"])
    # Also extract distinctive nouns/terms from the question itself
    q_words = [w.strip('?,.:;"\'') for w in question.lower().split() if len(w) > 3 and w not in ('what', "what's", 'when', 'where', 'which', 'how', 'difference', 'between', 'explain', 'describe', 'would', 'your')]
    combined_expected = list(dict.fromkeys(expected_pool + q_words))

    matched = [c for c in combined_expected if c in text]
    missed = [c for c in expected_pool if c not in text][:3]

    if matched:
        coverage_score = min(70, len(matched) * 25)
        length_score = min(30, len(words) * 2)
        score = min(100, coverage_score + length_score)
    else:
        # Substantive answer without exact keyword hit
        score = min(40, max(15, len(words) * 2))

    return score, matched, missed


def _concept_summary(config: InterviewConfig, transcript: list[dict]) -> dict:
    """Computes an honest offline score and feedback based on concept/keyword coverage."""
    if not transcript:
        return _heuristic_summary(config, [])

    scores = []
    all_matched = []
    all_missed = []
    for t in transcript:
        q = t.get("question", "")
        a = t.get("answer", "")
        q_score, matched, missed = _evaluate_answer_offline(q, a, config.topic)
        scores.append(q_score)
        all_matched.extend(matched)
        all_missed.extend(missed)

    overall_score = round(sum(scores) / len(scores)) if scores else 0
    strengths = list(dict.fromkeys(all_matched))[:3]
    weak_areas = [c for c in dict.fromkeys(all_missed) if c not in strengths][:3]

    suggestions = []
    if weak_areas:
        suggestions.append(f"Review core concepts in {config.topic}, especially {', '.join(weak_areas)}.")
    suggestions.append("Set NIKKI_LLM_BACKEND=local or NIKKI_LLM_API_KEY for dynamic conversational follow-ups.")

    return {
        "overall_score": overall_score,
        "scored_by": "heuristic",
        "strengths": strengths or ["attempted answers"],
        "weak_areas": weak_areas or ["deeper technical details"],
        "missed_concepts": weak_areas,
        "suggestions": suggestions,
    }


def _heuristic_feedback(answer: str, rng=None) -> str:
    """A plain acknowledgment, not a quality judgment -- word count alone
    can't tell a correct answer from a confident wrong one, so this never
    claims to grade the *content* of the answer (see _heuristic_summary).
    Picked from a small pool rather than one fixed line -- a real
    interviewer doesn't say the exact same sentence after every answer, and
    that repetition was one of the things that made the offline path feel
    like a quiz script rather than a conversation."""
    words = len((answer or "").split())
    if words == 0:
        return "I didn't catch an answer there."
    rng = rng or random
    return rng.choice(_ACK_PHRASES)


def _heuristic_summary(config: InterviewConfig, answers: list[str]) -> dict:
    """No LLM configured -- there's no honest way to grade answer content
    from word count alone, so this deliberately returns an *unscored*
    summary instead of a fabricated number (run_interview's closing line
    and the persisted record both key off overall_score/scored_by being
    None to say so plainly, rather than presenting a word-count proxy as
    real feedback)."""
    return {
        "overall_score": None,
        "scored_by": None,
        "strengths": [],
        "weak_areas": [],
        "missed_concepts": [],
        "suggestions": ["Set NIKKI_LLM_BACKEND=local or NIKKI_LLM_API_KEY for real scored feedback based on what you actually said."],
    }


# -- LLM-backed path (optional) ----------------------------------------------

_INTERVIEWER_PROMPT = (
    "You are Nikki, a real person conducting a mock {level} {topic} {itype} "
    "interview -- not a quiz app reading from a list. You'll be shown the "
    "full conversation so far (every question you asked and what the "
    "candidate actually said). Before asking your next question, react to "
    "what they just said like a real interviewer would: a short, genuine, "
    "VARIED transition -- sometimes a brief reaction ('Interesting, that "
    "tracks.' / 'Fair enough.' / 'Okay, makes sense.'), sometimes a natural "
    "segue to a new topic ('Let's shift gears --' / 'Switching tracks for a "
    "moment,'), and sometimes -- when their answer left something genuinely "
    "unexplored -- a direct follow-up question that builds on what they "
    "specifically said instead of an unrelated new topic. Never use the "
    "exact same transition phrasing twice in one session. Keep the whole "
    "thing to 1-3 short sentences, no numbering, no markdown, no 'Sure, "
    "here's a question' style preamble. Never repeat a question already "
    "asked in this session."
)

_EVALUATOR_PROMPT = (
    "You are Nikki, a real interviewer reacting out loud to what a "
    "candidate just said -- not filling out a rubric. Give brief, genuinely "
    "conversational feedback (1-2 sentences): react like a person actually "
    "listening would (interested, mildly impressed, unconvinced, whatever "
    "actually fits), be honest and specific about what was right and what "
    "was missing or wrong rather than vague praise, and vary your phrasing "
    "from earlier in the session -- don't fall into a template. No markdown, "
    "no 'Score:' or grading language here (the score comes later)."
)

_SUMMARY_PROMPT = (
    "You are Nikki, acting as a professional interviewer wrapping up a mock "
    "interview. Based on the full transcript, respond with STRICT JSON only "
    "(no markdown fences, no commentary) with exactly these keys: "
    '"overall_score" (integer 0-100), "strengths" (array of short strings), '
    '"weak_areas" (array of short strings), "missed_concepts" (array of short '
    'strings), "suggestions" (array of short strings).'
)


def _llm_question(config: InterviewConfig, transcript: list[dict]) -> str | None:
    """`transcript` is the full question/answer history so far (not just
    the questions) -- so the interviewer can actually react to and build on
    what the candidate said, the way a human interviewer does, instead of
    marching through an unrelated list of prewritten questions."""
    system = _INTERVIEWER_PROMPT.format(level=config.level, topic=config.topic, itype=config.itype)
    if transcript:
        history = "\n\n".join(
            f"Q: {t['question']}\nA: {t['answer'] or '(no answer given)'}" for t in transcript
        )
        user_prompt = f"Conversation so far:\n{history}\n\nReact to their last answer, then ask the next question."
    else:
        user_prompt = "This is the very first question of the interview -- start it off naturally."
    return llm.chat(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user_prompt},
        ],
        # Generous headroom, not just enough for the one-sentence reply --
        # a reasoning model (e.g. a ":free" tier model on OpenRouter) can
        # spend part of the budget on hidden chain-of-thought before ever
        # writing the visible answer; too tight a cap gets truncated to an
        # empty reply, which reads as "the LLM path is broken" when it's
        # really just starved of tokens.
        max_tokens=300,
        temperature=0.9,
        timeout=25.0,
    )


def _llm_feedback(config: InterviewConfig, question: str, answer: str) -> str | None:
    return llm.chat(
        [
            {"role": "system", "content": _EVALUATOR_PROMPT},
            {"role": "user", "content": f"Question: {question}\nCandidate's answer: {answer or '(no answer given)'}"},
        ],
        max_tokens=250,  # see _llm_question's comment on reasoning-model headroom
        temperature=0.6,
        timeout=25.0,
    )


def _llm_summary(config: InterviewConfig, transcript: list[dict]) -> dict | None:
    lines = [f"Q: {t['question']}\nA: {t['answer'] or '(no answer given)'}" for t in transcript]
    reply = llm.chat(
        [
            {"role": "system", "content": _SUMMARY_PROMPT},
            {"role": "user", "content": "\n\n".join(lines)},
        ],
        max_tokens=700,  # see _llm_question's comment on reasoning-model headroom; the JSON summary is also the longest reply of the three
        temperature=0.4,
        timeout=35.0,
    )
    if not reply:
        return None
    try:
        data = json.loads(reply)
    except ValueError:
        return None
    if not isinstance(data, dict) or "overall_score" not in data:
        return None
    return data


# -- persistence --------------------------------------------------------------

class InterviewStore:
    """Session history, persisted to data/interviews.json (same "load once,
    save on every write" pattern as reminders.ReminderStore)."""

    def __init__(self, path=INTERVIEWS_FILE) -> None:
        self._path = path
        data = load_json(path, [])
        self._sessions: list[dict] = data if isinstance(data, list) else []

    def add_session(self, record: dict) -> None:
        """Adds a session, or replaces the in-progress copy saved under the
        same id (save_progress) with the finished one."""
        self._sessions = [s for s in self._sessions if s.get("id") != record.get("id")]
        self._sessions.append(record)
        save_json_atomic(self._path, self._sessions)

    def save_progress(self, record: dict) -> None:
        """M3: called after every answer, so a crash or a closed window
        mid-interview keeps what was answered (marked in_progress)."""
        self.add_session({**record, "in_progress": True})

    def discard(self, record_id: str) -> None:
        self._sessions = [s for s in self._sessions if s.get("id") != record_id]
        save_json_atomic(self._path, self._sessions)

    def sessions(self) -> list[dict]:
        return list(self._sessions)

    def sessions_for_topic(self, topic: str) -> list[dict]:
        return [s for s in self._sessions if s.get("topic") == topic]

    def last_session(self, topic: str | None = None) -> dict | None:
        pool = self.sessions_for_topic(topic) if topic else self._sessions
        return pool[-1] if pool else None

    def recall_line(self, topic: str) -> str | None:
        """A one-line callback to last time's weak areas for this topic --
        the one "smart learning" hook cheap enough to ship without a full
        analytics/habit engine. None if there's no prior session to recall."""
        last = self.last_session(topic)
        if not last:
            return None
        weak = last.get("weak_areas") or []
        if weak:
            return f"Last time we did {topic}, you struggled with {weak[0]}. Let's work on that again."
        return f"Nice, you've practiced {topic} before -- let's build on that."

    def weakest_topic(self) -> str | None:
        """The topic with the lowest average score across all sessions --
        feeds the "Practice My Weak Topic" quick action. None if there's no
        history yet at all. Ties fall to whichever topic sorts first, which
        is an acceptable non-decision (there's no meaningfully "more
        correct" answer between two equal averages)."""
        if not self._sessions:
            return None
        # M3: newest first, each older scored session of a topic counting
        # half as much as the one after it -- last week's improvement
        # outweighs a bad session from a month ago.
        by_topic: dict[str, list[tuple[float, float]]] = {}
        for session in reversed(self._sessions):
            # M3: newest first, each older scored session of a topic counting
            # half as much as the one after it. Only sessions with an honest
            # score (LLM or concept-heuristic) count; unscored practice is ignored.
            if session.get("score") is None:
                continue
            topic = session.get("topic")
            if topic:
                seen = by_topic.setdefault(topic, [])
                seen.append((session.get("score", 0), 0.5 ** len(seen)))

        def weighted(topic: str) -> float:
            pairs = by_topic[topic]
            return sum(score * w for score, w in pairs) / sum(w for _, w in pairs)

        if not by_topic:
            return None
        return min(by_topic, key=lambda t: (weighted(t), t))

    def revision_config(self) -> "InterviewConfig | None":
        """Rebuilds the config of the most recent session (any topic) for a
        quick "revise my last interview" replay -- same topic/level/type,
        but a short 5-minute slot since this is a refresher, not a full
        session. None if there's no prior session at all."""
        last = self.last_session()
        if not last:
            return None
        return InterviewConfig(
            topic=last.get("topic", "general"),
            level=last.get("level", "intermediate"),
            itype=last.get("type", "mixed"),
            duration_min=5,
        )

    def stats(self) -> dict:
        sessions = self._sessions
        # only LLM-scored sessions feed the average/last-score numbers --
        # mixing in unscored (offline) sessions would either fabricate a
        # score for them or silently drag the average down with a 0/None,
        # neither of which is honest (see _heuristic_summary).
        scored = [s for s in sessions if s.get("score") is not None]
        scores = [s.get("score", 0) for s in scored]
        topics = sorted({s.get("topic") for s in sessions if s.get("topic")})
        return {
            "total": len(sessions),
            "scored_total": len(scored),
            "avg_score": round(sum(scores) / len(scores)) if scores else None,
            "last_score": scores[-1] if scores else None,
            "topics_practiced": topics,
        }


# -- the interview loop -------------------------------------------------------

_MAX_EXTENSIONS_PER_ANSWER = 2

# A trailing cue near the end of an answer that reads as "wait, I'm not
# actually done" rather than the answer just running out -- checked against
# the last few words only, so an answer that happens to *discuss* one of
# these words earlier on doesn't false-trigger (e.g. "actually" used mid-
# explanation, not as a last-second "hang on").
_CONTINUE_CUES = (
    "wait", "hold on", "hold on a second", "one more thing", "let me add",
    "let me also add", "actually", "give me a second", "one sec", "one second",
    "sorry, one more", "also,",
)


def _wants_to_continue(answer: str) -> bool:
    """True if the tail of the answer sounds like the speaker trailed off
    wanting to keep going rather than actually finishing -- the voice-native
    half of the "keep going" affordance (the other half is the dashboard's
    manual button, passed in as extend_check_fn)."""
    text = (answer or "").strip().lower()
    if not text:
        return False
    tail = " ".join(text.split()[-6:])
    return any(cue in tail for cue in _CONTINUE_CUES)


_EXTENSION_GRACE_S = 2.5  # how long the dashboard's "Keep Answering" stays live
_EXTENSION_POLL_INTERVAL_S = 0.2


def _await_extension(answer: str, extend_check_fn, publish, index: int, bus_present: bool, grace_s: float) -> bool:
    """Decides whether to reopen the mic for this answer -- either a
    trailing voice cue already in the text (instant, no wait), or a real
    grace window for the dashboard's "Keep Answering" button.

    The button case NEEDS an actual wait: a human can't click a button
    that only gets shown/enabled after the decision to extend has already
    been made another way -- which is what a single instantaneous
    extend_check_fn() check (the old behavior) amounted to. Publishing
    interview_awaiting_extension and then polling extend_check_fn for up
    to `grace_s` is what actually gives the button a window to matter.

    That wait only happens when `bus_present` -- without a live EventBus
    there's no dashboard that could ever receive the click, so waiting
    would just be a pointless stall (this also keeps every caller/test that
    doesn't wire a bus exactly as fast and side-effect-free as before this
    grace window existed -- a single instant check, same as the old code)."""
    if _wants_to_continue(answer):
        return True
    if extend_check_fn is None:
        return False
    if not bus_present:
        return extend_check_fn()
    publish("interview_awaiting_extension", index=index)
    deadline = time.monotonic() + grace_s
    while True:
        if extend_check_fn():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(_EXTENSION_POLL_INTERVAL_S)


# Opener/closing lines, picked from a pool rather than one fixed template --
# a human interviewer doesn't open or wrap up every session with the exact
# same sentence, and that flat repetition (plus the fact that it never used
# OWNER_NAME) was one of the things that made this feel like a script being
# read rather than someone actually talking to you.
_OPENER_TEMPLATES = (
    "Alright {name}, let's get started. This is a {level} {topic} {itype} interview -- {n} questions, take your time with each one.",
    "Okay {name}, I'm ready when you are. We'll go through {n} {topic} questions today, pitched at a {level} level -- no rush at all.",
    "Let's dive in, {name}. {n} questions on {topic} today, {level} level. Just talk me through your thinking as you go.",
    "Ready when you are, {name}. {n} {topic} questions coming your way -- take a breath, and take your time.",
)

_CLOSING_SCORED_TEMPLATES = (
    "That's a wrap. Overall score: {score} out of 100.",
    "Okay, that's the full interview. You landed at {score} out of 100.",
    "Nice work getting through all of that -- overall score: {score} out of 100.",
    "Alright, that's everything. Overall, I'd put you at {score} out of 100.",
)

_CLOSING_UNSCORED_TEMPLATES = (
    "That's a wrap, {name} -- I can't give you an honest score without my AI brain switched on, but you got through all {n} questions. Set NIKKI_LLM_BACKEND=local or NIKKI_LLM_API_KEY for real evaluation next time.",
    "Okay, that's the interview done. No real score to give you without my AI brain switched on, {name}, but you made it through all {n} questions -- set NIKKI_LLM_BACKEND=local or NIKKI_LLM_API_KEY next time for honest feedback.",
    "That's everything, {n} questions down. I won't fake a score without my AI brain, {name}, so set NIKKI_LLM_BACKEND=local or NIKKI_LLM_API_KEY if you want real evaluation next time.",
)


_STOP_PHRASES = (
    "stop the interview", "stop interview", "cancel the interview", "cancel interview",
    "end the interview", "end interview", "i want to stop", "let's stop", "lets stop",
    "cancel", "stop", "quit", "exit", "cancel please", "stop please", "please stop",
    "i want to cancel", "end it",
)


def _wants_to_stop(answer: str) -> bool:
    """M3: a spoken way out mid-interview. ("cancel interview" as a command
    only ever ran between sessions -- the interview owns the mic while it
    runs -- so it has to be heard here.)"""
    text = (answer or "").lower()
    return any(phrase in text for phrase in _STOP_PHRASES)


def run_interview(
    config: InterviewConfig,
    listen_fn,
    say_fn,
    store: InterviewStore,
    recall_hint: str | None = None,
    rng=None,
    bus=None,
    extend_check_fn=None,
    ask_fn=None,
    react_fn=None,
    extension_grace_s: float = _EXTENSION_GRACE_S,
    stop_check_fn=None,
    score_offline: bool | None = None,
) -> dict:
    """Runs one full mock interview turn by turn -- one question at a time,
    brief feedback after each answer, a final summary -- then persists the
    session. Uses the LLM path (dynamic follow-ups, real evaluation) when
    llm.available(), otherwise falls back to the built-in question bank and
    a heuristic evaluator so the feature works fully offline, same
    graceful-degradation contract as llm.py's unmatched-input fallback.

    `bus` (nikki.bus.EventBus, optional) publishes interview_* events for a
    live UI (the Interview Dashboard) to subscribe to; entirely optional so
    existing non-UI callers/tests are unaffected. `extend_check_fn`, if
    given, is how a dashboard "Keep Answering" button (set from the Qt main
    thread) reaches this worker-thread loop without either side reaching
    into the other -- see _await_extension(): with a bus present, it's
    polled for up to `extension_grace_s` after each answer (a real window
    for the click to land), alongside the voice-native _wants_to_continue()
    trailing-cue check which never needs to wait at all.

    `ask_fn`/`react_fn`, if given, replace say_fn specifically for questions
    and for reactions/feedback -- purely a delivery hook (e.g. commands.py
    passes a slightly more attentive/energetic tone for questions than for
    feedback) so a session doesn't sound flatly identical from the opener to
    the close. Both default to say_fn, so existing callers that only pass
    say_fn behave exactly as before."""
    n = question_count(config.duration_min)
    use_llm = llm.available()
    ask = ask_fn or say_fn
    react = react_fn or say_fn
    pick = rng or random

    def _publish(event: str, **payload) -> None:
        if bus is not None:
            bus.publish(event, **payload)

    _publish("interview_started", config=config, recall_hint=recall_hint, total=n)

    opener = pick.choice(_OPENER_TEMPLATES).format(
        name=OWNER_NAME, level=config.level, topic=config.topic, itype=config.itype, n=n
    )
    if recall_hint:
        opener = f"{recall_hint} {opener}"
    say_fn(opener)

    bank_questions = None if use_llm else _bank_questions(config.topic, n, rng=rng)
    transcript: list[dict] = []
    record_id = str(uuid.uuid4())
    started = datetime.now().isoformat(timespec="seconds")

    def _record(**extra) -> dict:
        return {
            "id": record_id,
            "date": started,
            "topic": config.topic,
            "level": config.level,
            "type": config.itype,
            "duration_min": config.duration_min,
            "questions": [t["question"] for t in transcript],
            "answers": [t["answer"] for t in transcript],
            "feedback": [t["feedback"] for t in transcript],
            **extra,
        }

    stopped = False
    for i in range(n):
        if use_llm:
            question = _llm_question(config, transcript)
        else:
            question = None
        if not question:
            # either no LLM, or the model call failed this turn -- fall
            # back to the bank so the session never silently stalls.
            if bank_questions is None:
                bank_questions = _bank_questions(config.topic, n, rng=rng)
            question = bank_questions[i] if i < len(bank_questions) else random.choice(_GENERAL_QUESTIONS)

        _publish("interview_question", index=i, total=n, question=question)
        ask(question)

        _publish("interview_listening", index=i)
        answer = listen_fn() or ""
        for _ in range(_MAX_EXTENSIONS_PER_ANSWER):
            if not _await_extension(answer, extend_check_fn, _publish, i, bus is not None, extension_grace_s):
                break
            more = listen_fn() or ""
            _publish("interview_listening", index=i)
            if not more:
                break
            answer = f"{answer} {more}".strip()
        if _wants_to_stop(answer) or (stop_check_fn is not None and stop_check_fn()):
            stopped = True
            say_fn("Okay, let's stop here.")
            break
        _publish("interview_answer", index=i, question=question, answer=answer)

        _publish("interview_thinking", index=i)
        feedback = _llm_feedback(config, question, answer) if use_llm else None
        if not feedback:
            feedback = _heuristic_feedback(answer, rng=rng)
        react(feedback)
        _publish("interview_feedback", index=i, feedback=feedback)

        transcript.append({"question": question, "answer": answer, "feedback": feedback})
        store.save_progress(_record(score=None, scored_by=None))

    if stopped and not transcript:
        store.discard(record_id)  # stopped before answering anything: nothing to keep
        _publish("interview_cancelled")
        return {}

    summary = _llm_summary(config, transcript) if use_llm else None
    if summary is not None:
        summary["scored_by"] = "llm"
    else:
        should_score = config.score_offline if score_offline is None else score_offline
        if should_score:
            summary = _concept_summary(config, transcript)
        else:
            summary = _heuristic_summary(config, [t["answer"] for t in transcript])

    score = summary.get("overall_score")
    scored_by = summary.get("scored_by")
    strengths = summary.get("strengths") or []
    weak_areas = summary.get("weak_areas") or []
    if score is None:
        closing = pick.choice(_CLOSING_UNSCORED_TEMPLATES).format(name=OWNER_NAME, n=n)
    else:
        closing = pick.choice(_CLOSING_SCORED_TEMPLATES).format(score=score)
        if strengths:
            closing += f" You did well on {strengths[0]}."
        if weak_areas:
            closing += f" Focus on {weak_areas[0]} before your next practice."
    say_fn(closing)

    record = _record(
        score=score,
        scored_by=scored_by,
        strengths=strengths,
        weak_areas=weak_areas,
        missed_concepts=summary.get("missed_concepts") or [],
        suggestions=summary.get("suggestions") or [],
        **({"stopped_early": True} if stopped else {}),
    )
    store.add_session(record)
    _publish("interview_ended", record=record)
    return record


def describe_stats(store: InterviewStore) -> str:
    """One spoken line summarizing progress -- the "progress dashboard"
    reduced to what's tellable in a sentence, matching daily.py's
    morning_briefing/evening_recap style rather than a separate window."""
    stats = store.stats()
    if stats["total"] == 0:
        return "You haven't practiced an interview with me yet -- say 'start interview' to begin."
    topics = ", ".join(stats["topics_practiced"]) or "a few topics"
    if stats["scored_total"] == 0:
        return (
            f"You've done {stats['total']} interview{'s' if stats['total'] != 1 else ''} with me, "
            f"but none were scored -- set NIKKI_LLM_BACKEND=local or NIKKI_LLM_API_KEY for real evaluation. "
            f"Topics practiced: {topics}."
        )
    scored_note = (
        "" if stats["scored_total"] == stats["total"]
        else f" ({stats['scored_total']} of them scored)"
    )
    return (
        f"You've done {stats['total']} interview{'s' if stats['total'] != 1 else ''} with me{scored_note}, "
        f"averaging {stats['avg_score']} out of 100, most recently scoring {stats['last_score']}. "
        f"Topics practiced: {topics}."
    )
