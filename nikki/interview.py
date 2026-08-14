"""Interview Buddy: a voice-driven mock-interview mode built on the same
patterns as the rest of the pet -- pure logic separated from I/O (games.py's
listen_fn/say_fn injection), JSON persistence via save.py's atomic helpers
(reminders.py/memory.py's pattern), and an LLM path that is *optional*: with
no NIKKI_LLM_API_KEY configured, sessions still run end-to-end off a small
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
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from . import llm
from .config import DATA_DIR
from .save import load_json, save_json_atomic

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


def _heuristic_feedback(answer: str) -> str:
    words = len((answer or "").split())
    if words == 0:
        return "I didn't catch an answer there -- worth having a concrete example ready for that one."
    if words < 8:
        return "That's a start, but try to go deeper -- walk through a specific example next time."
    return "Good, solid detail there."


def _heuristic_summary(config: InterviewConfig, answers: list[str]) -> dict:
    lengths = [len((a or "").split()) for a in answers]
    answered = sum(1 for length in lengths if length > 0)
    avg_words = (sum(lengths) / len(lengths)) if lengths else 0.0
    # a rough completeness/depth proxy -- not a real evaluation, just enough
    # to give a usable number when no LLM is configured.
    score = round(min(100, (answered / max(1, len(answers))) * 60 + min(40, avg_words * 2)))
    weak = [] if avg_words >= 15 else ["giving fuller, example-backed answers"]
    strengths = ["showing up and finishing every question"] if answered == len(answers) and answers else []
    return {
        "overall_score": score,
        "strengths": strengths,
        "weak_areas": weak,
        "missed_concepts": [],
        "suggestions": ["Practice narrating your reasoning out loud, not just the final answer."],
    }


# -- LLM-backed path (optional) ----------------------------------------------

_INTERVIEWER_PROMPT = (
    "You are Nikki, acting as a professional interviewer conducting a mock "
    "{level} {topic} {itype} interview. Ask exactly ONE clear interview "
    "question appropriate to that level and type. No numbering, no markdown, "
    "no preamble like 'Sure, here's a question' -- just the question itself, "
    "one or two sentences at most. Do not repeat a question already asked."
)

_EVALUATOR_PROMPT = (
    "You are Nikki, acting as a professional interviewer. Give brief spoken "
    "feedback (1-2 sentences) on the candidate's answer to your last "
    "question: acknowledge what was right, and if it was incomplete or "
    "incorrect, say so directly and ask a short follow-up or point out what "
    "was missing. No markdown."
)

_SUMMARY_PROMPT = (
    "You are Nikki, acting as a professional interviewer wrapping up a mock "
    "interview. Based on the full transcript, respond with STRICT JSON only "
    "(no markdown fences, no commentary) with exactly these keys: "
    '"overall_score" (integer 0-100), "strengths" (array of short strings), '
    '"weak_areas" (array of short strings), "missed_concepts" (array of short '
    'strings), "suggestions" (array of short strings).'
)


def _llm_question(config: InterviewConfig, asked: list[str]) -> str | None:
    system = _INTERVIEWER_PROMPT.format(level=config.level, topic=config.topic, itype=config.itype)
    history = "\n".join(f"- {q}" for q in asked) or "(none yet)"
    return llm.chat(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": f"Questions already asked this session:\n{history}\nAsk the next one."},
        ],
        max_tokens=120,
        temperature=0.9,
    )


def _llm_feedback(config: InterviewConfig, question: str, answer: str) -> str | None:
    return llm.chat(
        [
            {"role": "system", "content": _EVALUATOR_PROMPT},
            {"role": "user", "content": f"Question: {question}\nCandidate's answer: {answer or '(no answer given)'}"},
        ],
        max_tokens=100,
        temperature=0.6,
    )


def _llm_summary(config: InterviewConfig, transcript: list[dict]) -> dict | None:
    lines = [f"Q: {t['question']}\nA: {t['answer'] or '(no answer given)'}" for t in transcript]
    reply = llm.chat(
        [
            {"role": "system", "content": _SUMMARY_PROMPT},
            {"role": "user", "content": "\n\n".join(lines)},
        ],
        max_tokens=400,
        temperature=0.4,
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
        self._sessions.append(record)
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
        by_topic: dict[str, list[int]] = {}
        for session in self._sessions:
            topic = session.get("topic")
            if topic:
                by_topic.setdefault(topic, []).append(session.get("score", 0))
        if not by_topic:
            return None
        return min(by_topic, key=lambda t: (sum(by_topic[t]) / len(by_topic[t]), t))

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
        scores = [s.get("score", 0) for s in sessions]
        topics = sorted({s.get("topic") for s in sessions if s.get("topic")})
        return {
            "total": len(sessions),
            "avg_score": round(sum(scores) / len(scores)) if scores else 0,
            "last_score": scores[-1] if scores else None,
            "topics_practiced": topics,
        }


# -- the interview loop -------------------------------------------------------

def run_interview(config: InterviewConfig, listen_fn, say_fn, store: InterviewStore, recall_hint: str | None = None, rng=None) -> dict:
    """Runs one full mock interview turn by turn -- one question at a time,
    brief feedback after each answer, a final summary -- then persists the
    session. Uses the LLM path (dynamic follow-ups, real evaluation) when
    llm.available(), otherwise falls back to the built-in question bank and
    a heuristic evaluator so the feature works fully offline, same
    graceful-degradation contract as llm.py's unmatched-input fallback."""
    n = question_count(config.duration_min)
    use_llm = llm.available()

    opener = f"Let's begin. This is a {config.level} {config.topic} {config.itype} interview, {n} questions. Take your time."
    if recall_hint:
        opener = f"{recall_hint} {opener}"
    say_fn(opener)

    bank_questions = None if use_llm else _bank_questions(config.topic, n, rng=rng)
    transcript: list[dict] = []
    for i in range(n):
        if use_llm:
            question = _llm_question(config, [t["question"] for t in transcript])
        else:
            question = None
        if not question:
            # either no LLM, or the model call failed this turn -- fall
            # back to the bank so the session never silently stalls.
            if bank_questions is None:
                bank_questions = _bank_questions(config.topic, n, rng=rng)
            question = bank_questions[i] if i < len(bank_questions) else random.choice(_GENERAL_QUESTIONS)

        say_fn(question)
        answer = listen_fn() or ""

        feedback = _llm_feedback(config, question, answer) if use_llm else None
        if not feedback:
            feedback = _heuristic_feedback(answer)
        say_fn(feedback)

        transcript.append({"question": question, "answer": answer, "feedback": feedback})

    summary = _llm_summary(config, transcript) if use_llm else None
    if not summary:
        summary = _heuristic_summary(config, [t["answer"] for t in transcript])

    score = summary.get("overall_score", 0)
    strengths = summary.get("strengths") or []
    weak_areas = summary.get("weak_areas") or []
    closing = f"That's the interview. Overall score: {score} out of 100."
    if strengths:
        closing += f" You did well on {strengths[0]}."
    if weak_areas:
        closing += f" Focus on {weak_areas[0]} before your next practice."
    say_fn(closing)

    record = {
        "id": str(uuid.uuid4()),
        "date": datetime.now().isoformat(timespec="seconds"),
        "topic": config.topic,
        "level": config.level,
        "type": config.itype,
        "duration_min": config.duration_min,
        "questions": [t["question"] for t in transcript],
        "answers": [t["answer"] for t in transcript],
        "feedback": [t["feedback"] for t in transcript],
        "score": score,
        "strengths": strengths,
        "weak_areas": weak_areas,
        "missed_concepts": summary.get("missed_concepts") or [],
        "suggestions": summary.get("suggestions") or [],
    }
    store.add_session(record)
    return record


def describe_stats(store: InterviewStore) -> str:
    """One spoken line summarizing progress -- the "progress dashboard"
    reduced to what's tellable in a sentence, matching daily.py's
    morning_briefing/evening_recap style rather than a separate window."""
    stats = store.stats()
    if stats["total"] == 0:
        return "You haven't practiced an interview with me yet -- say 'start interview' to begin."
    topics = ", ".join(stats["topics_practiced"]) or "a few topics"
    return (
        f"You've done {stats['total']} interview{'s' if stats['total'] != 1 else ''} with me, "
        f"averaging {stats['avg_score']} out of 100, most recently scoring {stats['last_score']}. "
        f"Topics practiced: {topics}."
    )
