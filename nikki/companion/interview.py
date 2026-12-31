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
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime

from nikki.ai import llm
from nikki.core import config, profile as user_profile
from nikki.core.config import DATA_DIR, OWNER_NAME

_INITIAL_OWNER_NAME = OWNER_NAME


def _owner_name() -> str:
    if OWNER_NAME != _INITIAL_OWNER_NAME:
        return OWNER_NAME
    return config.owner_name()
from nikki.core.save import load_json, save_json_atomic

INTERVIEWS_FILE = DATA_DIR / "interviews.json"

TOPICS = [
    "node.js", "nestjs", "typescript", "react", "system design", "aws", "serverless",
    "postgresql", "redis", "docker", "devops", "java", "python",
    "leadership", "hr", "communication", "general",
]
LEVELS = ["beginner", "intermediate", "senior", "lead"]
TYPES = ["technical", "hr", "system design", "coding", "behavioral", "mixed"]

_TOPIC_ALIASES = {
    "node.js": "node.js", "node js": "node.js", "nodejs": "node.js", "node": "node.js",
    "nestjs": "nestjs", "nest js": "nestjs", "nest.js": "nestjs",
    "typescript": "typescript", "type script": "typescript",
    "react": "react", "react.js": "react", "reactjs": "react", "next.js": "react", "nextjs": "react",
    "system design": "system design", "architecture": "system design",
    "aws": "aws", "amazon web services": "aws", "cloud": "aws",
    "serverless": "serverless", "lambda": "serverless", "api gateway": "serverless", "dynamodb": "serverless",
    "postgresql": "postgresql", "postgres": "postgresql", "sql": "postgresql", "database": "postgresql", "prisma": "postgresql",
    "redis": "redis", "caching": "redis", "cache": "redis",
    "docker": "docker", "containers": "docker", "nginx": "docker",
    "java": "java",
    "python": "python",
    "devops": "devops", "ci/cd": "devops", "ci cd": "devops", "deployment": "devops",
    "leadership": "leadership", "team lead": "leadership", "tech lead": "leadership",
    "management": "leadership", "stakeholder": "leadership",
    "hr": "hr",
    "communication": "communication",
}

_TOPIC_IMPLIES_TYPE = {
    "system design": "system design",
    "hr": "hr",
    "leadership": "behavioral",
    "communication": "behavioral",
    "devops": "technical",
    "docker": "technical",
}

_LEVEL_ALIASES = {"beginner": "beginner", "junior": "beginner",
                   "intermediate": "intermediate", "mid level": "intermediate", "mid-level": "intermediate",
                   "senior": "senior", "lead": "lead", "principal": "lead"}

_TYPE_ALIASES = {"technical": "technical", "hr": "hr", "system design": "system design",
                  "coding": "coding", "behavioral": "behavioral", "behavioural": "behavioral",
                  "mixed": "mixed"}

_DURATION_QUESTIONS = {5: 2, 15: 4, 30: 8, 60: 15}

_DURATION_RE = re.compile(r"(\d+)\s*(?:minute|min)s?\b")


@dataclass
class InterviewConfig:
    topic: str = "general"
    level: str = "intermediate"
    itype: str = "mixed"
    duration_min: int = 15
    score_offline: bool = False
    # Filled in by run_interview: the distinct areas this session's questions
    # are drawn from (the profile's focus topics for a "general" request, or
    # just [topic]). Shown in the opener and on the dashboard header.
    areas: list[str] = field(default_factory=list)


def _match_alias(text: str, aliases: dict[str, str]):
    """Longest phrase first, on word boundaries -- a bare substring test let
    "leadership" set the level to "lead", "javascript" pick java, "three"
    pick hr, and "reaction" pick react."""
    for phrase in sorted(aliases, key=len, reverse=True):
        match = re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text)
        if match:
            return aliases[phrase], match
    return None, None


def _find_alias(text: str, aliases: dict[str, str]) -> str | None:
    return _match_alias(text, aliases)[0]


def parse_config(text: str | None) -> InterviewConfig:
    """Pulls topic/level/type/duration out of a spoken request ("start a 30
    minute senior system design interview"). Anything not mentioned falls
    back to a sensible default rather than requiring every field to be
    spoken -- "start interview" alone is a valid, fully-configured request.
    A topic left unsaid stays "general"; run_interview then plans the
    questions from the profile's focus topics (see _plan_areas)."""
    text = (text or "").lower()
    config = InterviewConfig()
    profile = user_profile.reload()  # pick up profile.json edits without a restart

    topic, match = _match_alias(text, _TOPIC_ALIASES)
    rest = text
    if topic:
        config.topic = topic
        # The words that named the topic can't also name the level/type
        # ("system design technical" is a technical round on system design).
        rest = f"{text[:match.start()]} {text[match.end():]}"

    level = _find_alias(rest, _LEVEL_ALIASES)
    if level:
        config.level = level
    elif profile.default_level in LEVELS:
        config.level = profile.default_level

    itype = _find_alias(rest, _TYPE_ALIASES)
    if itype:
        config.itype = itype
    elif config.topic in _TOPIC_IMPLIES_TYPE:
        config.itype = _TOPIC_IMPLIES_TYPE[config.topic]

    match = _DURATION_RE.search(text)
    if match:
        minutes = int(match.group(1))
        config.duration_min = min(_DURATION_QUESTIONS, key=lambda m: abs(m - minutes))

    return config


def question_count(duration_min: int) -> int:
    return _DURATION_QUESTIONS.get(duration_min, 4)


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
    "nestjs": [
        "How does NestJS's dependency injection work, and what does a provider's scope (default, request, transient) change?",
        "Where would you put validation in a NestJS app -- pipes, DTOs, guards, or the service layer -- and why?",
        "Walk me through how you'd structure modules for a service with 60-plus form fields and a multi-step approval flow.",
        "How do interceptors differ from middleware and guards in NestJS? Give a case for each.",
        "How would you handle a long-running job in NestJS without blocking the HTTP request?",
    ],
    "typescript": [
        "What's the difference between an interface and a type alias, and when does it actually matter?",
        "How would you type an API response that can be one of several shapes so the compiler forces you to handle each one?",
        "What do generics buy you in a repository or service layer? Show me where you'd use one.",
        "When is `any` acceptable, and what would you reach for instead -- `unknown`, assertions, type guards?",
    ],
    "serverless": [
        "How would you design an AWS Lambda behind API Gateway that has to talk to PostgreSQL without exhausting connections?",
        "What causes Lambda cold starts, and what would you do to keep them from hurting user-facing latency?",
        "When would you pick DynamoDB over PostgreSQL for a new service, and how would you model its access patterns?",
        "How do you keep a serverless function idempotent when the event source retries?",
        "How would you structure a Serverless Framework project so staging and production can't accidentally share resources?",
    ],
    "redis": [
        "How would you cache a user's progress view in Redis so it's fast but never shows stale data after a write?",
        "What's the difference between cache-aside and write-through, and which would you use for a leaderboard?",
        "How would you implement a rate limiter in Redis, and what goes wrong at the window boundary?",
        "When would Redis be the wrong tool, even though it's fast?",
    ],
    "docker": [
        "Walk me through a multi-stage Dockerfile for a Node.js service and what each stage is for.",
        "How would you put Nginx in front of a containerized API, and what would Nginx handle versus the app?",
        "A container works locally but crashes on EC2. How do you debug it?",
        "How do you keep secrets out of a Docker image while still getting them into the running container?",
    ],
    "leadership": [
        "Tell me about a time you had to coordinate several teams on one deliverable. How did you keep dependencies from stalling it?",
        "How do you turn an ambiguous requirement from a stakeholder into tasks engineers can actually start on?",
        "Describe a technical decision you made that others depended on. How did you get buy-in, and were you right?",
        "How do you run a code review so it raises the bar without slowing people down?",
        "A production issue is live and the client is on the phone. Walk me through the first fifteen minutes.",
        "How do you mentor someone who is capable but keeps shipping without tests?",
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

_SENIOR_BANK: dict[str, list[str]] = {
    "node.js": [
        "A Node.js API's p99 latency doubles under load but CPU is at 40%. Where do you look first, and why?",
        "How would you find and fix a slow memory leak in a Node service that only shows up after a day in production?",
    ],
    "react": [
        "How would you design the state management for a 60-field multi-step form with incremental save?",
        "What would make you choose Next.js server components over client-side fetching for a dashboard?",
    ],
    "system design": [
        "Design a multi-level approval workflow (create, recommend, approve/reject) with role-based access and a full audit trail.",
        "Design a code-evaluation pipeline that runs untrusted student submissions in many languages and scores them reliably.",
        "Design an access-control system that uses face recognition at the door: where does the AI run, what happens when it's unsure, and how do you audit decisions?",
    ],
    "aws": [
        "Your EC2-hosted API needs zero-downtime deploys and a CDN for static assets. Sketch the AWS pieces and the deploy flow.",
        "How would you set up IAM so a CI pipeline can deploy but can't read production data?",
    ],
    "postgresql": [
        "You need to restructure relationships in a live PostgreSQL schema without breaking existing records. How do you plan the migration?",
        "A report query joins five tables and takes eight seconds. Walk me through EXPLAIN ANALYZE and what you'd change.",
    ],
    "nestjs": [
        "How would you add multi-tenancy to an existing NestJS and Prisma codebase with the least blast radius?",
    ],
    "devops": [
        "How would you design a CI pipeline for a government system where every deploy has to be auditable?",
    ],
    "leadership": [
        "You're the technical contact for a government client whose regulations keep changing. How do you protect the team's roadmap while still saying yes?",
    ],
}

# Spoken coding prompts: a voice interview has no editor, so each one asks the
# candidate to talk through the code -- signature, approach, edge cases, cost.
_CODING_GENERAL = [
    "Talk me through a function that returns the first non-repeating character in a string. What's the time and space cost?",
    "How would you write a function that merges overlapping time intervals? Walk me through the steps and the edge cases.",
    "Describe how you'd implement an LRU cache with O(1) get and put. Which data structures, and why?",
    "Walk me through code that checks whether a string of brackets is balanced. What breaks a naive version?",
    "How would you find the two numbers in an array that add up to a target? Start simple, then make it faster.",
]

_CODING_BANK: dict[str, list[str]] = {
    "node.js": [
        "Talk me through a small Node.js function that runs an array of async tasks with at most three in flight at once.",
        "How would you write a retry helper with exponential backoff for a flaky HTTP call in Node.js? What arguments does it take?",
    ],
    "typescript": [
        "How would you type a generic `groupBy` function so the result keys and values are inferred correctly?",
        "Walk me through a type-safe event emitter in TypeScript where each event name maps to its own payload type.",
    ],
    "nestjs": [
        "Talk me through writing a custom NestJS guard that only lets a user approve a request they didn't create.",
    ],
    "react": [
        "Walk me through a `useDebounce` hook: its signature, the effect inside it, and how cleanup works.",
        "How would you build an infinite-scrolling list component without re-rendering every row on each fetch?",
    ],
    "postgresql": [
        "Write out, in words, a SQL query that returns each user's most recent order. Which approaches are there, and which is fastest?",
        "How would you write a query for the top three earners per department? Talk me through the window function.",
    ],
    "python": [
        "Talk me through a decorator that caches a function's results with a time-to-live.",
        "How would you write a generator that reads a huge log file and yields only the error lines, in batches of 100?",
    ],
    "java": [
        "Walk me through a thread-safe singleton in Java and why the naive version isn't safe.",
    ],
    "redis": [
        "Talk me through the Redis commands for a sliding-window rate limiter, and how you'd make it atomic.",
    ],
}

# A pseudo-area: questions about the candidate's own projects and roles, drawn
# from the profile (and the general behavioral bank when there isn't one).
EXPERIENCE = "experience"
_SOFT_TOPICS = ("leadership", "communication", "hr")

_PROJECT_QUESTION_TEMPLATES = (
    "Walk me through {project}: what it does, what you owned, and the hardest technical call you made on it.",
    "If you were starting {project} again today, what would you build differently and why?",
    "Tell me about a production issue on {project}. How did you find the root cause, and what changed afterwards?",
    "What was the trickiest requirement on {project}, and how did you turn it into something the team could build?",
)
_ROLE_QUESTION_TEMPLATES = (
    "You're interviewing for a {role} position. What in your last year best shows you're ready for that scope?",
    "As a {role}, how would you balance shipping fast with keeping a system auditable and maintainable?",
)

_PROFILE_QUESTION_TYPES = frozenset({"hr", "behavioral", "mixed"})
_PROFILE_QUESTION_TOPICS = frozenset({"general", "hr", "leadership", "communication"})


def _profile_questions(profile=None) -> list[str]:
    """Questions about the user's own projects/target roles, or [] with no
    profile. Deterministic order (profile order) so the rng shuffle in
    _bank_questions is the only randomness."""
    profile = profile or user_profile.load()
    if not profile.is_set():
        return []
    questions: list[str] = []
    for i, name in enumerate(profile.project_names()[:4]):
        template = _PROJECT_QUESTION_TEMPLATES[i % len(_PROJECT_QUESTION_TEMPLATES)]
        questions.append(template.format(project=name))
    for i, role in enumerate(profile.target_roles[:2]):
        questions.append(_ROLE_QUESTION_TEMPLATES[i % len(_ROLE_QUESTION_TEMPLATES)].format(role=role))
    return questions


def _bank_questions(topic: str, count: int, rng=None, level: str = "intermediate", itype: str = "mixed",
                    profile=None) -> list[str]:
    rng = rng or random
    pool = list(_QUESTION_BANK.get(topic, _GENERAL_QUESTIONS))
    if level in ("senior", "lead") and topic in _SENIOR_BANK:
        pool = list(_SENIOR_BANK[topic]) + pool
    if itype in _PROFILE_QUESTION_TYPES or topic in _PROFILE_QUESTION_TOPICS:
        pool += [q for q in _profile_questions(profile) if q not in pool]
    if len(pool) < count:
        pool += [q for q in _GENERAL_QUESTIONS if q not in pool]
    if len(pool) < count:
        pool += [q for q in _SENIOR_BANK.get(topic, []) if q not in pool]
    rng.shuffle(pool)
    if len(pool) < count:
        neighbours = [q for t in _RELATED_TOPICS.get(topic, ()) for q in _QUESTION_BANK.get(t, []) if q not in pool]
        rng.shuffle(neighbours)
        pool += neighbours
    return pool[:count]


_RELATED_TOPICS: dict[str, tuple[str, ...]] = {
    "node.js": ("nestjs", "typescript", "system design"),
    "nestjs": ("node.js", "typescript", "postgresql"),
    "typescript": ("node.js", "react", "nestjs"),
    "react": ("typescript", "node.js"),
    "system design": ("aws", "postgresql", "redis", "serverless"),
    "aws": ("serverless", "devops", "docker"),
    "serverless": ("aws", "node.js", "postgresql"),
    "postgresql": ("redis", "system design", "nestjs"),
    "redis": ("postgresql", "system design", "node.js"),
    "docker": ("devops", "aws"),
    "devops": ("docker", "aws"),
    "java": ("system design",),
    "python": ("system design",),
    "leadership": ("communication", "hr"),
    "hr": ("communication", "leadership"),
    "communication": ("hr", "leadership"),
}


def area_label(area: str) -> str:
    return "your own projects" if area == EXPERIENCE else area


def _join_words(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" and {items[-1]}"


def _session_areas(session: dict) -> list[str]:
    return session.get("areas") or ([session["topic"]] if session.get("topic") else [])


def _least_recent_first(candidates: list[str], store=None) -> list[str]:
    """Areas never practiced first (in profile order), then the ones practiced
    longest ago -- so back-to-back "start interview"s rotate through every
    focus topic instead of landing on the same few."""
    if store is None:
        return list(candidates)
    last_used: dict[str, int] = {}
    for idx, session in enumerate(store.sessions()):
        for area in _session_areas(session):
            last_used[area] = idx
    return sorted(candidates, key=lambda a: last_used.get(a, -1))


def _plan_areas(config: InterviewConfig, n: int, store=None, profile=None) -> list[str]:
    """The area each of the session's n questions comes from. A named topic
    owns the whole session. A "general" request (the Hub's start button,
    "start interview") follows what the user set up in their profile: the
    focus topics that suit the interview type, plus questions on their own
    projects for mixed/behavioral rounds. Before this, a general request
    ignored the profile entirely and drew from the same five generic
    questions every time."""
    if config.topic != "general":
        return [config.topic] * n
    profile = profile or user_profile.load()
    focus = [t for t in profile.focus_topics if t in TOPICS and t != "general"]
    if config.itype in ("hr", "behavioral"):
        candidates = [t for t in focus if t in _SOFT_TOPICS] + [t for t in _SOFT_TOPICS if t not in focus]
    elif config.itype in ("technical", "coding"):
        candidates = [t for t in focus if t not in _SOFT_TOPICS]
    elif config.itype == "system design":
        candidates = ["system design"]
    else:
        candidates = list(focus)
    # Mixed/behavioral rounds always open on the candidate's own work, like a
    # real interviewer reading their CV; the rest rotate through the focus.
    lead = [EXPERIENCE] if profile.is_set() and config.itype in ("hr", "behavioral", "mixed") else []
    chosen = lead + _least_recent_first(candidates, store)[:max(0, n - len(lead))]
    if not chosen:
        return ["general"] * n
    return [chosen[i % len(chosen)] for i in range(n)]


def _area_pools(area: str, config: InterviewConfig, profile=None) -> tuple[list[str], list[str], set[str]]:
    """(primary, padding, harder) question pools for one area. Primary is
    the area's own questions; padding is only reached once those run out;
    harder marks senior/coding questions that go first among equally fresh
    ones."""
    harder: set[str] = set()
    if area == EXPERIENCE:
        primary = _profile_questions(profile) + list(_GENERAL_QUESTIONS)
        return list(dict.fromkeys(primary)), [], harder
    primary: list[str] = []
    if config.itype == "coding":
        coding = _CODING_BANK.get(area, []) + _CODING_GENERAL
        primary += coding
        harder.update(coding)
    if config.level in ("senior", "lead"):
        primary += _SENIOR_BANK.get(area, [])
        harder.update(_SENIOR_BANK.get(area, []))
    primary += _QUESTION_BANK.get(area, _GENERAL_QUESTIONS)
    if area in _PROFILE_QUESTION_TOPICS:
        primary += _profile_questions(profile)
    padding = list(_GENERAL_QUESTIONS) + list(_SENIOR_BANK.get(area, []))
    for neighbour in _RELATED_TOPICS.get(area, ()):
        padding += _QUESTION_BANK.get(neighbour, [])
    primary = list(dict.fromkeys(primary))
    padding = [q for q in dict.fromkeys(padding) if q not in primary]
    return primary, padding, harder


def _pick_question(area: str, config: InterviewConfig, asked: set[str], seen: dict[str, int],
                   rng=None, profile=None) -> str:
    """One offline question for `area`: never one already asked this session,
    and the one asked longest ago (or never) in earlier sessions -- `seen`
    maps question -> index of the last session that asked it. Before, every
    session reshuffled the same small pool, so the same few questions came
    back session after session."""
    rng = rng or random
    primary, padding, harder = _area_pools(area, config, profile)
    for pool in (primary, padding):
        fresh = [q for q in pool if q not in asked]
        if fresh:
            rng.shuffle(fresh)
            fresh.sort(key=lambda q: (seen.get(q, -1), 0 if q in harder else 1))
            return fresh[0]
    leftovers = [q for q in _GENERAL_QUESTIONS if q not in asked] or list(_GENERAL_QUESTIONS)
    return rng.choice(leftovers)


_ACK_PHRASES = (
    "Got it, thanks.",
    "Okay, noted.",
    "Alright, thanks for that.",
    "I hear you.",
    "Thanks for walking me through that.",
    "Okay, appreciate the answer.",
)

_SKIP_ACKS = (
    "No problem, let's move on.",
    "Sure, we'll skip that one.",
    "That's fine, next one.",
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
    "nestjs": ["module", "provider", "inject", "dependency injection", "pipe", "dto", "guard", "interceptor", "middleware", "decorator", "queue", "scope", "prisma", "service"],
    "typescript": ["interface", "type", "generic", "union", "discriminat", "narrow", "type guard", "unknown", "any", "infer", "readonly", "strict"],
    "serverless": ["lambda", "cold start", "api gateway", "dynamodb", "connection", "pool", "rds proxy", "idempoten", "retry", "stage", "iam", "event", "timeout", "provisioned"],
    "redis": ["ttl", "expire", "invalidat", "cache-aside", "write-through", "key", "sorted set", "atomic", "lua", "sliding window", "eviction", "stale", "pub/sub"],
    "docker": ["multi-stage", "layer", "image", "volume", "environment", "secret", "nginx", "reverse proxy", "logs", "healthcheck", "compose", "port", "user"],
    "leadership": ["stakeholder", "dependency", "team", "priority", "review", "decision", "trade-off", "tradeoff", "mentor", "root cause", "communicate", "scope", "deliver", "blocker", "standard"],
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
    q_words = [w.strip('?,.:;"\'') for w in question.lower().split() if len(w) > 3 and w not in ('what', "what's", 'when', 'where', 'which', 'how', 'difference', 'between', 'explain', 'describe', 'would', 'your')]
    combined_expected = list(dict.fromkeys(expected_pool + q_words))

    matched = [c for c in combined_expected if c in text]
    missed = [c for c in expected_pool if c not in text][:3]

    if matched:
        coverage_score = min(70, len(matched) * 25)
        length_score = min(30, len(words) * 2)
        score = min(100, coverage_score + length_score)
    else:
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
        area = t.get("area") or config.topic
        q_score, matched, missed = _evaluate_answer_offline(q, a, area if area in _TOPIC_CONCEPTS else "general")
        q_score = max(0, q_score - 10 * int(t.get("hints") or 0))  # a nudged answer counts for a bit less
        scores.append(q_score)
        all_matched.extend(matched)
        all_missed.extend(missed)

    overall_score = round(sum(scores) / len(scores)) if scores else 0
    strengths = list(dict.fromkeys(all_matched))[:3]
    weak_areas = [c for c in dict.fromkeys(all_missed) if c not in strengths][:3]

    suggestions = []
    if weak_areas:
        covered = [area_label(a) for a in dict.fromkeys(t.get("area") or config.topic for t in transcript)]
        suggestions.append(f"Review core concepts in {_join_words(covered)}, especially {', '.join(weak_areas)}.")
    suggestions.append("Switch on the AI brain (Hub, Brain page) for follow-up questions and scoring based on what you actually said.")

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


_LEVEL_GUIDE = {
    "beginner": "fundamentals with a simple practical example",
    "intermediate": "practical use, debugging and the reasons behind common choices",
    "senior": "trade-offs, scale, failure modes, production incidents and design decisions they owned",
    "lead": "architecture across teams, technical strategy, mentoring and hard trade-offs with stakeholders",
}

_TYPE_GUIDE = {
    "technical": "Ask applied technical questions grounded in a realistic scenario, not textbook definitions.",
    "coding": ("This is spoken, with no editor: ask them to talk through writing a specific function or query "
               "(inputs, outputs, approach, edge cases, complexity)."),
    "system design": "Pose a design problem, then probe components, data model, scaling and failure handling.",
    "behavioral": "Ask about real past situations (STAR style): what happened, what they did, what changed.",
    "hr": "Ask about motivation, career direction, working style and fit for the role.",
    "mixed": "Blend technical depth with questions about how they work and the systems they built.",
}

_INTERVIEWER_PROMPT = (
    "You are Nikki, a warm, professional human interviewer running a mock {level}-level {itype} interview{role}. "
    "This interview covers: {topics}. Pitch every question at the {level} bar: {level_guide}. {type_guide} "
    "Each turn you ask exactly ONE question. The candidate's last answer has already been acknowledged out "
    "loud, so do not thank them or say 'got it' again; at most open with a short bridge that builds on "
    "something specific they said. Never critique their answer here -- evaluation comes at the end. "
    "Keep it to 1-3 spoken sentences. No markdown, no lists, no 'Sure, here's a question' preamble. "
    "Never repeat or rephrase a question that was already asked."
)

_CANDIDATE_BRIEF = (
    "\n\nYou have the candidate's CV in front of you:\n{brief}\n\n"
    "Use it the way a good interviewer does: pitch depth at their stated level, ask about the systems "
    "they actually built (architecture calls, production issues, trade-offs) instead of textbook "
    "definitions, and in HR/behavioral rounds draw on their real roles and projects. Don't recite the "
    "CV back to them or ask them to confirm facts that are already on it."
)

_EVALUATOR_PROMPT = (
    "You are Nikki, a real interviewer reacting out loud to what a candidate just said. "
    "Act like a real human interviewer: give ONE very brief, encouraging, or neutral acknowledgment "
    "(1 short sentence, 5-15 words) that, where you can, names one specific thing they said "
    "(e.g. 'Using a read replica there makes sense.'). Vary the wording; don't open with 'Got it' every time. "
    "If they gave no real answer, say something kind like 'No problem, let's keep going.' "
    "Do NOT give a long evaluation or lecture here -- save deep feedback for the final summary. No markdown, "
    "no 'Score:' or grading language here."
)

_SUMMARY_PROMPT = (
    "You are Nikki, acting as a professional interviewer wrapping up a mock "
    "{level} {topic} {itype} interview. Based on the full transcript, respond with STRICT JSON only "
    "(no markdown fences, no commentary) with exactly these keys: "
    '"overall_score" (integer 0-100, judged against the {level} bar), "strengths" (array of short strings), '
    '"weak_areas" (array of short strings), "missed_concepts" (array of short '
    'strings), "suggestions" (array of short, concrete next steps the candidate can act on this week).'
)


def _with_brief(system: str) -> str:
    brief = user_profile.load().interview_brief()
    return system + _CANDIDATE_BRIEF.format(brief=brief) if brief else system


def _normalize_question(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", (text or "").lower()).strip()


def _is_repeat(question: str, transcript: list[dict]) -> bool:
    """The prompt says "never repeat", but a model (especially a small
    local one) sometimes does anyway -- this is the guard the review notes
    asked for, so a repeat gets a retry instead of being read aloud twice."""
    norm = _normalize_question(question)
    if not norm:
        return True
    for t in transcript:
        asked = _normalize_question(t.get("question", ""))
        if norm == asked:
            return True
        if len(asked) > 30 and asked in norm:
            return True
    return False


def _interviewer_system(config: InterviewConfig) -> str:
    areas = [area_label(a) for a in (config.areas or [config.topic]) if a != "general"]
    roles = user_profile.load().target_roles
    return _with_brief(_INTERVIEWER_PROMPT.format(
        level=config.level,
        itype=config.itype,
        role=f" for a {roles[0]} role" if roles else "",
        topics=_join_words(areas) if areas else "general software engineering",
        level_guide=_LEVEL_GUIDE.get(config.level, _LEVEL_GUIDE["intermediate"]),
        type_guide=_TYPE_GUIDE.get(config.itype, _TYPE_GUIDE["mixed"]),
    ))


def _area_instruction(area: str | None) -> str:
    if not area or area == "general":
        return ""
    if area == EXPERIENCE:
        return " Ask about one of their own projects or roles from the CV -- a real decision, incident or trade-off."
    return f" This question must be about {area}."


def _llm_question(config: InterviewConfig, transcript: list[dict], area: str | None = None,
                  avoid: list[str] | None = None) -> str | None:
    """`transcript` is the full question/answer history so far (not just
    the questions) -- so the interviewer can actually react to and build on
    what the candidate said, the way a human interviewer does, instead of
    marching through an unrelated list of prewritten questions. `area` is
    the planned area for this question (_plan_areas), and `avoid` lists
    questions from earlier sessions so each session asks something new."""
    system = _interviewer_system(config)
    steer = _area_instruction(area)
    if avoid:
        steer += ("\nQuestions from earlier practice sessions -- ask something different:\n"
                  + "\n".join(f"- {q[:160]}" for q in avoid))
    if transcript:
        history = "\n\n".join(
            f"Q: {t['question']}\nA: {t['answer'] or '(no answer given)'}" for t in transcript
        )
        user_prompt = f"Conversation so far:\n{history}\n\nNow ask the next question.{steer}"
    else:
        user_prompt = f"This is the very first question of the interview -- open naturally and ask it.{steer}"
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user_prompt},
    ]
    used = transcript + [{"question": q} for q in (avoid or [])]
    reply = llm.chat(messages, max_tokens=300, temperature=0.9, timeout=25.0)
    if reply and used and _is_repeat(reply, used):
        messages.append({"role": "assistant", "content": reply})
        messages.append({"role": "user", "content": "You already asked that. Ask a different question."})
        reply = llm.chat(messages, max_tokens=300, temperature=0.9, timeout=25.0)
        if reply and _is_repeat(reply, used):
            return None
    return reply


def _llm_feedback(config: InterviewConfig, question: str, answer: str) -> str | None:
    system = _with_brief(_EVALUATOR_PROMPT.format(level=config.level, topic=config.topic))
    return llm.chat(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": f"Question: {question}\nCandidate's answer: {answer or '(no answer given)'}"},
        ],
        max_tokens=250,
        temperature=0.6,
        timeout=25.0,
    )


def _extract_json_dict(text: str | None) -> dict | None:
    """Robustly extracts a JSON dict from a model's reply, stripping markdown fences
    (```json ... ```) and extracting embedded JSON objects if surrounding commentary exists."""
    if not text:
        return None
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = cleaned.strip()
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return data
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("companion.interview:822", _nikki_exc)
    match = re.search(r"(\{.*\})", cleaned, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(1))
            if isinstance(data, dict):
                return data
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("companion.interview:830", _nikki_exc)
    return None


def _qa_note(t: dict) -> str:
    if t.get("skipped"):
        return " [candidate skipped this question]"
    hints = int(t.get("hints") or 0)
    return f" [answered after {hints} hint{'s' if hints != 1 else ''}]" if hints else ""


def _llm_summary(config: InterviewConfig, transcript: list[dict]) -> dict | None:
    lines = [f"Q: {t['question']}\nA: {t['answer'] or '(no answer given)'}{_qa_note(t)}" for t in transcript]
    system = _with_brief(_SUMMARY_PROMPT.format(level=config.level, topic=config.topic, itype=config.itype))
    reply = llm.chat(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": "\n\n".join(lines)},
        ],
        max_tokens=700,
        temperature=0.4,
        timeout=35.0,
    )
    if not reply:
        return None
    data = _extract_json_dict(reply)
    if not isinstance(data, dict) or "overall_score" not in data:
        return None
    return data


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

    def question_recency(self) -> dict[str, int]:
        """question -> index of the most recent session that asked it, so
        the offline picker can prefer questions not heard lately."""
        seen: dict[str, int] = {}
        for idx, session in enumerate(self._sessions):
            for question in session.get("questions") or []:
                seen[question] = idx
        return seen

    def recent_questions(self, areas: list[str] | None = None, sessions: int = 6, limit: int = 12) -> list[str]:
        """Questions from the last few sessions that touched any of `areas`
        (all sessions when None), newest first -- the LLM is told to steer
        clear of these, the cross-session half of "never repeat"."""
        wanted = set(areas or [])
        picked: list[str] = []
        matched = 0
        for session in reversed(self._sessions):
            if wanted and not wanted & set(_session_areas(session)) and session.get("topic") not in wanted:
                continue
            matched += 1
            for question in reversed(session.get("questions") or []):
                if question not in picked:
                    picked.append(question)
            if matched >= sessions:
                break
        return picked[:limit]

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
        strong = last.get("strengths") or []
        if weak and strong:
            return (f"Last time we did {topic}, {strong[0]} was solid but {weak[0]} needed work. "
                    "Let's see if that's moved.")
        if weak:
            return f"Last time we did {topic}, you struggled with {weak[0]}. Let's work on that again."
        return f"Nice, you've practiced {topic} before -- let's build on that."

    def trend(self, window: int = 3) -> str | None:
        """"improving" / "slipping" / "steady" from the last `window` scored
        sessions against the `window` before them, or None with fewer than
        two scored sessions to compare -- the thing avg/last alone can't
        say (see INTERVIEW_BUDDY_REVIEW.md section 9)."""
        scores = [s["score"] for s in self._sessions if s.get("score") is not None]
        if len(scores) < 2:
            return None
        recent = scores[-window:]
        earlier = scores[-2 * window:-window] or scores[:-len(recent)] or recent[:1]
        delta = sum(recent) / len(recent) - sum(earlier) / len(earlier)
        if delta >= 5:
            return "improving"
        if delta <= -5:
            return "slipping"
        return "steady"

    def best_topic(self) -> str | None:
        """Highest recency-weighted average, the mirror of weakest_topic()
        -- so stats can say where you're strong, not only where you're not."""
        ranked = self._ranked_topics()
        return ranked[-1] if ranked else None

    def weakest_topic(self) -> str | None:
        """The topic with the lowest average score across all sessions --
        feeds the "Practice My Weak Topic" quick action. None if there's no
        history yet at all. Ties fall to whichever topic sorts first, which
        is an acceptable non-decision (there's no meaningfully "more
        correct" answer between two equal averages)."""
        ranked = self._ranked_topics()
        return ranked[0] if ranked else None

    def _ranked_topics(self) -> list[str]:
        """Topics with at least one honest score, weakest first."""
        if not self._sessions:
            return []
        by_topic: dict[str, list[tuple[float, float]]] = {}
        for session in reversed(self._sessions):
            if session.get("score") is None:
                continue
            topic = session.get("topic")
            if topic:
                seen = by_topic.setdefault(topic, [])
                seen.append((session.get("score", 0), 0.5 ** len(seen)))

        def weighted(topic: str) -> float:
            pairs = by_topic[topic]
            return sum(score * w for score, w in pairs) / sum(w for _, w in pairs)

        return sorted(by_topic, key=lambda t: (weighted(t), t))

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


_MAX_EXTENSIONS_PER_ANSWER = 2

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


_EXTENSION_GRACE_S = 6.0
_EXTENSION_POLL_INTERVAL_S = 0.2


def _await_extension(
    answer: str,
    extend_check_fn,
    publish,
    index: int,
    bus_present: bool,
    grace_s: float,
    done_check_fn=None,
) -> bool:
    """Decides whether to reopen the mic for this answer -- either a
    trailing voice cue already in the text (instant, no wait), or a real
    grace window for the dashboard's "Keep Answering" button.
    If `done_check_fn` fires (e.g. user clicked "Done Answering"), finishes immediately."""
    if done_check_fn is not None and done_check_fn():
        return False
    if _wants_to_continue(answer):
        return True
    if extend_check_fn is None:
        return False
    if not bus_present:
        return extend_check_fn()
    publish("interview_awaiting_extension", index=index)
    deadline = time.monotonic() + grace_s
    while True:
        if done_check_fn is not None and done_check_fn():
            return False
        if extend_check_fn():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(_EXTENSION_POLL_INTERVAL_S)


_OPENER_TEMPLATES = (
    "Alright {name}, let's get started. This is {what} -- {n} questions, take your time with each one.",
    "Okay {name}, I'm ready when you are. Today is {what}, {n} questions -- no rush at all.",
    "Let's dive in, {name}. {n} questions today: {what}. Just talk me through your thinking as you go.",
    "Ready when you are, {name}. This is {what}, {n} questions -- take a breath, and take your time.",
)


def describe_session(config: InterviewConfig) -> str:
    """"a senior technical interview on node.js" / "an intermediate interview
    covering react, aws and your own projects" -- what the session is, as
    the user configured it, for the spoken opener."""
    kind = "" if config.itype == "mixed" else f" {config.itype}"
    areas = [area_label(a) for a in dict.fromkeys(config.areas) if a not in ("general", config.itype)]
    if config.topic not in ("general", config.itype):
        subject = f" on {config.topic}"
    elif len(areas) > 1 or (areas and config.topic == "general"):
        subject = " covering " + _join_words(areas)
    else:
        subject = ""
    phrase = f"{config.level}{kind} interview{subject}"
    return ("an " if phrase[:1] in "aeiou" else "a ") + phrase

_CLOSING_SCORED_TEMPLATES = (
    "That's a wrap. Overall score: {score} out of 100.",
    "Okay, that's the full interview. You landed at {score} out of 100.",
    "Nice work getting through all of that -- overall score: {score} out of 100.",
    "Alright, that's everything. Overall, I'd put you at {score} out of 100.",
)

# Spoken aloud, so no environment-variable names: the Hub's Brain page is
# where the AI brain is switched on. (The written scorecard still names them.)
_CLOSING_UNSCORED_TEMPLATES = (
    "That's a wrap, {name} -- I can't give you an honest score without my AI brain switched on, but you got through all {n} questions. Turn it on from the Brain page in the Hub for real evaluation next time.",
    "Okay, that's the interview done. No real score to give you without my AI brain switched on, {name}, but you made it through all {n} questions -- switch it on from the Brain page in the Hub for honest feedback.",
    "That's everything, {n} questions down. I won't fake a score without my AI brain, {name}, so switch it on from the Brain page in the Hub if you want real evaluation next time.",
)

_VOICE_TIP = "You can say 'repeat', 'hint', 'skip' or 'pause' any time."


# Mid-interview voice commands. Each has up to three tiers, so an answer that
# merely *mentions* a command word stays an answer -- before, "process.exit",
# "we repeat the request" or "I'd pass it by reference" ended the interview,
# re-asked the question or skipped it:
#   explicit  -- unmistakable, counts anywhere in an utterance of <= 12 words
#   soft      -- a command-shaped phrase, counts in an utterance of <= 6 words
#   bare      -- a lone word, counts only as the whole utterance (filler aside)
_FILLER = frozenset({
    "ok", "okay", "please", "nikki", "um", "uh", "umm", "uhm", "hmm", "just", "now", "actually",
    "yeah", "yes", "so", "sorry", "oh", "well", "then", "right", "alright", "hey",
})


@dataclass(frozen=True)
class _Command:
    explicit: tuple[str, ...] = ()
    soft: tuple[str, ...] = ()
    bare: tuple[str, ...] = ()

    def heard_in(self, answer: str) -> bool:
        words = _words(answer)
        if not words:
            return False
        text = " ".join(words)
        if len(words) <= 12 and _has_phrase(text, self.explicit):
            return True
        if len(words) <= 6 and _has_phrase(text, self.soft):
            return True
        return " ".join(w for w in words if w not in _FILLER) in self.bare


_STOP = _Command(
    explicit=("stop the interview", "stop interview", "cancel the interview", "cancel interview",
              "end the interview", "end interview", "quit the interview", "exit the interview"),
    soft=("i want to stop", "let's stop", "lets stop", "i want to cancel", "can we stop", "stop here"),
    bare=("stop", "cancel", "quit", "exit", "end it", "stop it", "enough", "that's enough"),
)
_REPEAT = _Command(
    explicit=("repeat the question", "repeat question", "can you repeat the question",
              "what was the question", "say the question again"),
    soft=("can you repeat that", "could you repeat that", "repeat that please", "say that again",
          "can you say that again", "come again", "what was that", "one more time"),
    bare=("repeat", "repeat please", "repeat it", "repeat that", "pardon", "pardon me", "say again",
          "once more", "what", "huh"),
)
_SKIP = _Command(
    soft=("skip this one", "skip this", "skip the question", "skip this question", "next question",
          "i'll pass", "let's move on", "lets move on", "can we move on", "skip it"),
    bare=("skip", "pass", "next", "move on", "next one", "i pass"),
)
_HINT = _Command(
    soft=("give me a hint", "can i get a hint", "can i have a hint", "any hints", "give me a clue",
          "help me out", "give me a nudge", "a hint please", "i need a hint"),
    bare=("hint", "clue", "nudge", "a hint"),
)
_PAUSE = _Command(
    soft=("pause the interview", "can we pause", "let's pause", "lets pause", "give me a minute",
          "i need a minute", "i need a break", "take a break", "let's take a break"),
    bare=("pause",),
)


def _words(answer: str) -> list[str]:
    return re.sub(r"[^a-z' ]+", " ", (answer or "").lower()).split()


def _has_phrase(text: str, phrases) -> bool:
    return any(re.search(rf"(?<![a-z']){re.escape(p)}(?![a-z'])", text) for p in phrases)


def _wants_repeat(answer: str) -> bool:
    """The candidate is asking to hear the question again, not answering it."""
    return _REPEAT.heard_in(answer)


def _wants_to_stop(answer: str) -> bool:
    """M3: a spoken way out mid-interview. ("cancel interview" as a command
    only ever ran between sessions -- the interview owns the mic while it
    runs -- so it has to be heard here.)"""
    return _STOP.heard_in(answer)


def _wants_skip(answer: str) -> bool:
    return _SKIP.heard_in(answer)


def _wants_hint(answer: str) -> bool:
    return _HINT.heard_in(answer)


def _wants_pause(answer: str) -> bool:
    return _PAUSE.heard_in(answer)


_STAR_HINT = ("Here's a nudge: try the STAR shape -- the situation, what you were asked to do, "
              "what you actually did, and how it turned out.")


def _offline_hint(question: str, area: str) -> str:
    """A nudge toward the concepts an answer would usually touch, never the
    answer itself. Concepts the question already names go last -- hinting
    "event loop" for an event-loop question tells them nothing."""
    if area in (EXPERIENCE, "hr", "leadership", "communication", "general"):
        return _STAR_HINT
    concepts = _TOPIC_CONCEPTS.get(area) or []
    q = question.lower()
    fresh = [c for c in concepts if c not in q and len(c) > 2]
    picks = (fresh or concepts)[:3]
    if not picks:
        return _STAR_HINT
    return f"Here's a nudge: think about {_join_words(picks)}. Start with what you'd check first, then go deeper."


_HINT_PROMPT = (
    "You are Nikki, a supportive interviewer. The candidate asked for a hint on the question below. "
    "Give ONE short spoken sentence that nudges their thinking -- a direction, a concept to consider, or a "
    "first step -- WITHOUT giving the answer away. Start with 'Here's a nudge:'. No markdown."
)


def _llm_hint(config: InterviewConfig, question: str, area: str) -> str | None:
    return llm.chat(
        [
            {"role": "system", "content": _HINT_PROMPT},
            {"role": "user", "content": f"Interview: {config.level} {config.itype}, area {area_label(area)}.\nQuestion: {question}"},
        ],
        max_tokens=80,
        temperature=0.5,
        timeout=15.0,
    )


_PAUSE_LISTENS = 12  # ~5 minutes of 25-second listens before carrying on anyway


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
    repeat_check_fn=None,
    done_check_fn=None,
    score_offline: bool | None = None,
    skip_check_fn=None,
    hint_check_fn=None,
    pause_check_fn=None,
) -> dict:
    """Runs one full mock interview turn by turn -- one question at a time,
    brief feedback after each answer, a final summary -- then persists the
    session. Uses the LLM path (dynamic follow-ups, real evaluation) when
    llm.available(), otherwise falls back to the built-in question bank and
    a heuristic evaluator so the feature works fully offline.

    While answering, the candidate can say (or press on the Hub page)
    repeat, hint, skip, pause or stop; each *_check_fn is the button half
    of that, a check-and-clear callable like extend_check_fn."""
    from nikki.interaction import tts

    previous_voice = tts.current_voice() if hasattr(tts, "current_voice") else "nikki"
    if previous_voice == "nikki" and hasattr(tts, "VOICES") and "michelle" in getattr(tts, "VOICES", {}):
        tts.set_voice("michelle")

    executor = None
    try:
        n = question_count(config.duration_min)
        use_llm = llm.available()
        ask = ask_fn or say_fn
        react = react_fn or say_fn
        pick = rng or random
        profile = user_profile.reload()  # the profile as it is now, not as it was at launch

        # What each question is about, from what the user asked for and set
        # up in their profile -- and what earlier sessions already asked, so
        # this one doesn't replay them.
        plan = _plan_areas(config, n, store, profile)
        config.areas = list(dict.fromkeys(plan))
        seen = store.question_recency()
        avoid: list[str] = []
        if use_llm:
            avoid = store.recent_questions(config.areas + (["general"] if config.topic == "general" else []))
            # The next LLM question is generated while the reaction to the
            # last answer is being spoken, instead of after it (dead air).
            executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="interview-question")
        pending = None

        def _publish(event: str, **payload) -> None:
            if bus is not None:
                bus.publish(event, **payload)

        _publish("interview_started", config=config, recall_hint=recall_hint, total=n)

        opener = pick.choice(_OPENER_TEMPLATES).format(name=_owner_name(), what=describe_session(config), n=n)
        if recall_hint:
            opener = f"{recall_hint} {opener}"
        if len(store.sessions()) < 3:  # teach the voice commands until they're familiar
            opener = f"{opener} {_VOICE_TIP}"
        say_fn(opener)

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
                "areas": [t["area"] for t in transcript],
                "questions": [t["question"] for t in transcript],
                "answers": [t["answer"] for t in transcript],
                "feedback": [t["feedback"] for t in transcript],
                "skipped": [bool(t.get("skipped")) for t in transcript],
                "hints": [t.get("hints", 0) for t in transcript],
                **extra,
            }

        def _pending_button() -> str | None:
            """A Hub button pressed since the last check (each check clears it)."""
            for kind, check in (("stop", stop_check_fn), ("repeat", repeat_check_fn),
                                ("skip", skip_check_fn), ("hint", hint_check_fn), ("pause", pause_check_fn)):
                if check is not None and check():
                    return kind
            return None

        def _hear(index: int) -> tuple[str, str]:
            """One listen, classified: "stop" | "repeat" | "skip" | "hint" |
            "pause" | "answer". A button pressed before the mic opened wins
            without listening at all."""
            early = _pending_button()
            if early:
                return early, ""
            _publish("interview_listening", index=index)
            heard = listen_fn() or ""
            for kind, wants in (("stop", _wants_to_stop), ("repeat", _wants_repeat), ("skip", _wants_skip),
                                ("hint", _wants_hint), ("pause", _wants_pause)):
                if wants(heard):
                    return kind, heard
            late = _pending_button()
            if late:
                return late, heard
            return "answer", heard

        def _pause(index: int) -> str:
            """Hold the interview until the candidate speaks again (or presses
            Resume) -- "resume" or "stop"."""
            say_fn("Sure, take your time. Just say 'ready' when you want to carry on.")
            _publish("interview_paused", index=index)
            try:
                for _ in range(_PAUSE_LISTENS):
                    if stop_check_fn is not None and stop_check_fn():
                        return "stop"
                    if done_check_fn is not None and done_check_fn():
                        return "resume"
                    heard = listen_fn() or ""
                    if _wants_to_stop(heard) or (stop_check_fn is not None and stop_check_fn()):
                        return "stop"
                    if heard.strip() or (done_check_fn is not None and done_check_fn()):
                        return "resume"
                return "resume"
            finally:
                _publish("interview_resumed", index=index)

        stopped = False
        for i in range(n):
            area = plan[i]
            question = None
            if use_llm:
                if pending is not None:
                    try:
                        question = pending.result()
                    except Exception:
                        question = None
                    pending = None
                else:
                    question = _llm_question(config, transcript, area=area, avoid=avoid)
            if not question:
                asked = {t["question"] for t in transcript}
                question = _pick_question(area, config, asked, seen, rng=pick, profile=profile)

            hints_used = 0
            skipped = False
            answer = ""
            while True:
                if hasattr(tts, "clear_interrupt"):
                    tts.clear_interrupt()
                _publish("interview_question", index=i, total=n, question=question, area=area)
                ask(question)

                waited_on_silence = False
                while True:
                    kind, answer = _hear(i)
                    if (kind == "answer" and not answer.strip() and not waited_on_silence
                            and not (done_check_fn is not None and done_check_fn())):
                        # Silence: a real interviewer waits rather than moving on.
                        waited_on_silence = True
                        say_fn("Take your time -- I'm still listening. Say 'hint' if you'd like a nudge.")
                        continue
                    if kind == "hint":
                        hints_used += 1
                        if hints_used > 2:
                            hint = "That's all the hints I've got for this one -- give it your best shot."
                        else:
                            _publish("interview_thinking", index=i)
                            hint = (_llm_hint(config, question, area) if use_llm else None) or _offline_hint(question, area)
                        _publish("interview_hint", index=i, hint=hint)
                        react(hint)
                        continue
                    if kind == "pause":
                        kind = _pause(i)
                    break

                if kind in ("repeat", "resume"):
                    if hasattr(tts, "clear_interrupt"):
                        tts.clear_interrupt()
                    say_fn("Sure, let me repeat the question." if kind == "repeat" else "Okay, here's the question again.")
                    continue

                if kind == "stop":
                    stopped = True
                    say_fn("Okay, let's stop here.")
                    break

                if kind == "skip":
                    skipped = True
                    answer = ""
                    break

                for _ in range(_MAX_EXTENSIONS_PER_ANSWER):
                    if done_check_fn is not None and done_check_fn():
                        break
                    if repeat_check_fn is not None and repeat_check_fn():
                        break
                    if not _await_extension(
                        answer, extend_check_fn, _publish, i, bus is not None, extension_grace_s, done_check_fn=done_check_fn
                    ):
                        break
                    if done_check_fn is not None and done_check_fn():
                        break
                    if repeat_check_fn is not None and repeat_check_fn():
                        break
                    _publish("interview_listening", index=i)
                    more = listen_fn() or ""
                    if not more:
                        break
                    answer = f"{answer} {more}".strip()

                if _wants_repeat(answer) or (repeat_check_fn is not None and repeat_check_fn()):
                    if hasattr(tts, "clear_interrupt"):
                        tts.clear_interrupt()
                    say_fn("Sure, let me repeat the question.")
                    continue
                break

            if stopped:
                break
            _publish("interview_answer", index=i, question=question, answer=answer, skipped=skipped)

            if skipped:
                feedback = pick.choice(_SKIP_ACKS)
            else:
                _publish("interview_thinking", index=i)
                feedback = _llm_feedback(config, question, answer) if use_llm else None
                if not feedback:
                    feedback = _heuristic_feedback(answer, rng=rng)

            transcript.append({"question": question, "answer": answer, "feedback": feedback, "area": area,
                               "skipped": skipped, "hints": hints_used})
            store.save_progress(_record(score=None, scored_by=None))
            if executor is not None and i + 1 < n:
                pending = executor.submit(_llm_question, config, list(transcript), plan[i + 1], avoid)

            react(feedback)
            _publish("interview_feedback", index=i, feedback=feedback)

        if stopped and not transcript:
            store.discard(record_id)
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
        suggestions = summary.get("suggestions") or []
        if score is None:
            closing = pick.choice(_CLOSING_UNSCORED_TEMPLATES).format(name=_owner_name(), n=len(transcript))
        else:
            closing = pick.choice(_CLOSING_SCORED_TEMPLATES).format(score=score)
            if strengths:
                closing += f" You did well on {strengths[0]}."
            if weak_areas:
                closing += f" Focus on {weak_areas[0]} before your next practice."
            if scored_by == "llm" and suggestions:
                closing += f" One thing to try this week: {suggestions[0].rstrip('.')}."
        if bus is not None:
            closing += " Your full scorecard is on the Interview page."
        say_fn(closing)

        record = _record(
            score=score,
            scored_by=scored_by,
            strengths=strengths,
            weak_areas=weak_areas,
            missed_concepts=summary.get("missed_concepts") or [],
            suggestions=suggestions,
            **({"stopped_early": True} if stopped else {}),
        )
        store.add_session(record)
        _publish("interview_ended", record=record)
        return record
    finally:
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)
        if hasattr(tts, "set_voice"):
            tts.set_voice(previous_voice)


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
            f"but none were scored -- switch on my AI brain from the Brain page in the Hub for real evaluation. "
            f"Topics practiced: {topics}."
        )
    scored_note = (
        "" if stats["scored_total"] == stats["total"]
        else f" ({stats['scored_total']} of them scored)"
    )
    line = (
        f"You've done {stats['total']} interview{'s' if stats['total'] != 1 else ''} with me{scored_note}, "
        f"averaging {stats['avg_score']} out of 100, most recently scoring {stats['last_score']}."
    )
    trend = store.trend()
    if trend == "improving":
        line += " You're trending up."
    elif trend == "slipping":
        line += " The last few have slipped a bit."
    best, weakest = store.best_topic(), store.weakest_topic()
    if best and weakest and best != weakest:
        line += f" Strongest topic: {best}; the one to work on: {weakest}."
    elif weakest:
        line += f" Topics practiced: {topics}."
    return line


def topics_line() -> str:
    """Spoken answer to "what interview topics can I practice" -- the list
    lives in TOPICS, so a new topic shows up here without a second edit.
    Leads with the profile's focus topics when there are any."""
    focus = [t for t in user_profile.load().focus_topics if t in TOPICS]
    rest = [t for t in TOPICS if t not in focus and t != "general"]
    line = "I can run " + ", ".join(rest[:-1]) + f" or {rest[-1]} interviews"
    if focus:
        line = "For your target roles I'd lean on " + ", ".join(focus) + ". " + line.replace("I can run", "I can also run")
    return (
        line + ". Say a level -- beginner, intermediate, senior or lead -- and a type like technical, "
        "behavioral, system design or HR, for example 'start a 30 minute senior system design interview'."
    )
