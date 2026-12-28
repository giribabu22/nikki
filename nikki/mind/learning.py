"""Learning & career (P8 of docs/NIKKI_INTELLIGENCE_PLAN.md): what the user
is learning, what is covered, and the next practical exercise that fits the
time they have.

A topic exists only because the user said they are learning it (or started it
from an exercise). Interview results are shown as *gaps* to consider, never
turned into topics on their own. Roadmaps are a small built-in table of
ordered subtopics with one concrete exercise each; the user can add their own
(data/roadmaps.json) and those win.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime

from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, save_json_atomic

LEARNING_FILE = DATA_DIR / "learning.json"
ROADMAPS_FILE = DATA_DIR / "roadmaps.json"

BUILT_IN: dict[str, list[tuple[str, str, int]]] = {
    "numpy": [
        ("array creation", "Build a 2D array of 5 students' marks in 4 subjects with np.array, then print its shape and dtype and make a zeros array of the same shape.", 20),
        ("indexing and slicing", "From the marks array, pull out one student's row, one subject's column and the top-left 2 by 2 block.", 20),
        ("broadcasting", "Subtract each subject's average from every student's mark without a loop, and explain why the shapes line up.", 25),
        ("aggregations", "Use mean, max and argmax along each axis to find the topper in each subject and the best student overall.", 30),
        ("boolean masks", "Mark every score under 40 as failed with a mask, count the failures per subject and list who needs support.", 25),
        ("a student marks analysis", "Put it together: rank the students and print a short report with the class average and the three strongest subjects.", 45),
    ],
    "python": [
        ("functions and scope", "Write three small functions with default and keyword arguments, then predict what a closure over a loop variable prints before running it.", 20),
        ("comprehensions", "Rewrite five for loops as list, dict and set comprehensions and check they give the same results.", 20),
        ("classes and dataclasses", "Model a library with a Book dataclass and a Library class that can add, find and list overdue books.", 30),
        ("error handling", "Wrap a file parser so bad lines raise a custom error, are logged, and never stop the good ones.", 25),
        ("generators", "Turn a function that builds a big list into a generator and measure the memory difference.", 25),
        ("testing with pytest", "Write parametrized pytest tests for a function with three edge cases and one failure case.", 30),
    ],
    "sql": [
        ("select and filter", "Query a students table for those above 70 in maths, ordered by name, limited to five.", 15),
        ("joins", "Join students, marks and subjects to list each student's subject marks, then find students with no marks using a left join.", 25),
        ("group by and aggregates", "Compute the average mark per subject and the subjects where the average is under 50.", 20),
        ("subqueries and CTEs", "Rewrite the toppers query with a CTE and a window function, and compare the two.", 30),
        ("indexes and explain", "Run EXPLAIN on a slow filter, add an index, and show how the plan changes.", 30),
        ("transactions", "Move marks between two tables inside a transaction and prove a failure rolls everything back.", 25),
    ],
    "system design": [
        ("requirements and estimation", "Pick a chat app, write the functional and non-functional requirements, and estimate users, storage and requests per second.", 30),
        ("load balancing and caching", "Add a load balancer and a cache to a read-heavy API and say what you would invalidate and when.", 30),
        ("databases and sharding", "Choose a database for the chat messages and decide how to shard them and why.", 35),
        ("queues and async work", "Move email sending to a queue, and explain retries and idempotency.", 30),
        ("consistency and CAP", "For three features in your design, decide which needs strong consistency and which can be eventual.", 30),
        ("design a URL shortener", "Design a URL shortener end to end in 40 minutes: API, storage, ID generation, scaling and failures.", 40),
    ],
    "react": [
        ("components and props", "Build a StudentCard component and render a list of them from props.", 20),
        ("state and effects", "Add a search box and fetch results in an effect, handling loading and error states.", 30),
        ("lists and keys", "Render a reorderable list and show what breaks with index keys.", 20),
        ("context and reducers", "Move the selected student into context and manage the list with useReducer.", 30),
        ("performance", "Find an unnecessary re-render with the profiler and fix it with memo or a stable callback.", 30),
        ("testing components", "Write React Testing Library tests for the search flow, including the error case.", 30),
    ],
    "typescript": [
        ("types and interfaces", "Type a Student and a Mark, then write a function that only accepts valid ones.", 20),
        ("generics", "Write a generic groupBy function and use it on two different types.", 25),
        ("narrowing and unions", "Model API results as a discriminated union and handle each case exhaustively.", 25),
        ("utility types", "Derive a read-only summary type from Student using Pick, Omit and Partial.", 20),
        ("migrating a file", "Convert one small JavaScript file to TypeScript with strict mode and fix every error properly.", 40),
    ],
    "docker": [
        ("images and containers", "Run an nginx container, change its page, and explain the difference between image and container.", 20),
        ("a dockerfile", "Write a Dockerfile for a small API and run it with a port mapping.", 25),
        ("volumes and networks", "Persist a database with a volume and connect two containers by name.", 30),
        ("compose", "Bring the API and database up together with docker compose and one environment file.", 30),
        ("multi-stage builds", "Shrink the API image with a multi-stage build and compare sizes.", 30),
    ],
    "node": [
        ("the event loop", "Predict the print order of timers, promises and nextTick, then run it to check.", 20),
        ("streams", "Pipe a large file through a transform stream without loading it all into memory.", 30),
        ("async patterns", "Fetch five URLs with limited concurrency and handle one failing.", 30),
        ("express routes", "Build CRUD routes for students with validation and error middleware.", 40),
        ("testing apis", "Write supertest tests for the routes, including auth failure.", 30),
    ],
    "git": [
        ("branching", "Create a feature branch, make two commits, and merge it back with a clean history.", 15),
        ("merge versus rebase", "Rebase a branch onto main, then explain when you would merge instead.", 20),
        ("resolving conflicts", "Create a conflict on purpose and resolve it by hand.", 20),
        ("bisect and reflog", "Find a planted bug with git bisect and recover a dropped commit from the reflog.", 30),
    ],
}

_ALIASES = {
    "np": "numpy", "numpy": "numpy", "python": "python", "py": "python", "sql": "sql", "postgres": "sql", "postgresql": "sql",
    "mysql": "sql", "system design": "system design", "react": "react", "reactjs": "react", "react.js": "react",
    "typescript": "typescript", "ts": "typescript", "docker": "docker", "node": "node", "node.js": "node", "nodejs": "node",
    "nestjs": "node", "git": "git",
}


def canonical(name: str) -> str:
    key = " ".join(name.lower().strip(" .").split())
    return _ALIASES.get(key, key)


@dataclass(frozen=True)
class Exercise:
    topic: str
    subtopic: str
    text: str
    minutes: int
    fits: bool


def roadmap(topic: str) -> list[tuple[str, str, int]]:
    """The user's own subtopics for a topic first (they win), then the built-in ones."""
    key = canonical(topic)
    custom = load_json(ROADMAPS_FILE, {})
    mine = []
    if isinstance(custom, dict):
        for item in custom.get(key, []):
            if isinstance(item, dict) and item.get("subtopic"):
                mine.append((str(item["subtopic"]), str(item.get("exercise") or f"Practise {item['subtopic']} with a small example of your own."),
                             int(item.get("minutes") or 25)))
    names = {m[0].lower() for m in mine}
    return mine + [b for b in BUILT_IN.get(key, []) if b[0].lower() not in names]


def add_subtopic(topic: str, subtopic: str, exercise: str = "", minutes: int = 25) -> None:
    custom = load_json(ROADMAPS_FILE, {})
    custom = custom if isinstance(custom, dict) else {}
    items = custom.setdefault(canonical(topic), [])
    if not any(i.get("subtopic", "").lower() == subtopic.lower() for i in items):
        items.append({"subtopic": subtopic.strip(), "exercise": exercise.strip(), "minutes": minutes})
        save_json_atomic(ROADMAPS_FILE, custom)


def forget_roadmaps(term: str | None = None) -> int:
    custom = load_json(ROADMAPS_FILE, {})
    if not isinstance(custom, dict) or not custom:
        return 0
    if term is None:
        ROADMAPS_FILE.unlink(missing_ok=True)
        return len(custom)
    needle = term.strip().lower()
    if not needle:
        return 0
    kept, removed = {}, 0
    for topic, items in custom.items():
        items = items if isinstance(items, list) else []
        left = [] if needle in topic.lower() else [i for i in items if needle not in str(i).lower()]
        removed += len(items) - len(left)
        if left:
            kept[topic] = left
    if removed:
        save_json_atomic(ROADMAPS_FILE, kept)
    return removed


def next_exercise(topic: str, covered: list[str], available_min: int, prefer: list[str] | None = None) -> Exercise | None:
    """The first uncovered subtopic that fits the time. `prefer` (words from a
    recent interview's weak areas) moves matching subtopics to the front.
    None when the roadmap is empty or everything is covered."""
    key = canonical(topic)
    done = {c.lower() for c in covered}
    todo = [r for r in roadmap(key) if r[0].lower() not in done]
    if not todo:
        return None
    words = [w.lower() for w in (prefer or [])]
    todo.sort(key=lambda r: 0 if any(w in r[0].lower() or r[0].lower() in w for w in words) else 1)
    fitting = [r for r in todo if r[2] <= available_min]
    pick = fitting[0] if fitting else min(todo, key=lambda r: r[2])
    return Exercise(key, pick[0], pick[1], pick[2], bool(fitting))


@dataclass
class Topic:
    name: str
    status: str = "learning"
    covered: list[dict] = None
    started_at: float = 0.0
    source: str = "told"

    def __post_init__(self) -> None:
        if self.covered is None:
            self.covered = []

    @property
    def covered_names(self) -> list[str]:
        return [c["sub"] for c in self.covered]


class LearningStore:
    def __init__(self, path=LEARNING_FILE) -> None:
        self._path = path
        self._lock = threading.Lock()
        raw = load_json(path, {})
        raw = raw if isinstance(raw, dict) else {}
        self._topics = [Topic(**t) for t in raw.get("topics", []) if isinstance(t, dict) and t.get("name")]
        self._last = raw.get("last_exercise") if isinstance(raw.get("last_exercise"), dict) else None

    def _save(self) -> None:
        save_json_atomic(self._path, {
            "topics": [t.__dict__ for t in self._topics], "last_exercise": self._last})

    def topics(self, active_only: bool = False) -> list[Topic]:
        with self._lock:
            return [t for t in self._topics if not active_only or t.status == "learning"]

    def get(self, name: str) -> Topic | None:
        key = canonical(name)
        with self._lock:
            return next((t for t in self._topics if t.name == key), None)

    def start(self, name: str, source: str = "told", now: float | None = None) -> Topic:
        """Begin (or resume) a topic. Only ever called because the user said so."""
        key = canonical(name)
        with self._lock:
            topic = next((t for t in self._topics if t.name == key), None)
            if topic is None:
                topic = Topic(key, started_at=time.time() if now is None else now, source=source)
                self._topics.append(topic)
            topic.status = "learning"
            self._save()
            return topic

    def pause(self, name: str) -> bool:
        topic = self.get(name)
        if topic is None:
            return False
        with self._lock:
            topic.status = "paused"
            self._save()
        return True

    def cover(self, name: str, subtopic: str, now: float | None = None) -> Topic | None:
        topic = self.get(name)
        if topic is None:
            return None
        with self._lock:
            if subtopic.lower() not in (s.lower() for s in topic.covered_names):
                topic.covered.append({"sub": subtopic, "at": time.time() if now is None else now})
            self._save()
        return topic

    def offered(self, topic: str, subtopic: str) -> None:
        with self._lock:
            self._last = {"topic": canonical(topic), "sub": subtopic}
            self._save()

    def last_offered(self) -> tuple[str, str] | None:
        return (self._last["topic"], self._last["sub"]) if self._last else None

    def covered_since(self, cutoff: float) -> dict[str, int]:
        with self._lock:
            return {t.name: n for t in self._topics if (n := sum(1 for c in t.covered if c["at"] >= cutoff))}

    def covered_this_week(self, now: float | None = None) -> dict[str, int]:
        return self.covered_since((time.time() if now is None else now) - 7 * 86400)

    def covered_today(self, now: float | None = None) -> bool:
        start = datetime.combine(datetime.fromtimestamp(time.time() if now is None else now).date(), datetime.min.time()).timestamp()
        with self._lock:
            return any(c["at"] >= start for t in self._topics for c in t.covered)

    def forget_matching(self, term: str) -> int:
        needle = str(term or "").strip().lower()
        if not needle:
            return 0
        with self._lock:
            kept = [t for t in self._topics if needle not in t.name.lower()]
            removed = len(self._topics) - len(kept)
            for topic in kept:
                covered = [c for c in topic.covered if needle not in str(c.get("sub", "")).lower()]
                removed += len(topic.covered) - len(covered)
                topic.covered = covered
            self._topics = kept
            if self._last and needle in f"{self._last.get('topic')} {self._last.get('sub')}".lower():
                self._last = None
                removed += 1
            if removed:
                self._save()
        return removed

    def forget_since(self, cutoff: float) -> int:
        with self._lock:
            kept = [t for t in self._topics if float(t.started_at or 0.0) < cutoff]
            removed = len(self._topics) - len(kept)
            for topic in kept:
                covered = [c for c in topic.covered if float(c.get("at") or 0.0) < cutoff]
                removed += len(topic.covered) - len(covered)
                topic.covered = covered
            self._topics = kept
            if removed:
                self._last = None
                self._save()
        return removed

    def forget_all(self) -> int:
        with self._lock:
            removed = len(self._topics)
            self._topics, self._last = [], None
            self._save()
        return removed


def interview_gaps(sessions: list[dict], limit: int = 3, floor: float = 65.0, recent: int = 3) -> list[tuple[str, float, list[str]]]:
    """(topic, average of its last few honest scores, weak areas from the latest
    session) for topics below `floor`, weakest first. Unscored sessions never count."""
    by_topic: dict[str, list[dict]] = {}
    for s in sessions:
        if s.get("score") is not None and s.get("topic"):
            by_topic.setdefault(canonical(s["topic"]), []).append(s)
    gaps = []
    for topic, rows in by_topic.items():
        last = rows[-recent:]
        avg = sum(r["score"] for r in last) / len(last)
        if avg < floor:
            gaps.append((topic, round(avg), [w for w in (rows[-1].get("weak_areas") or []) if isinstance(w, str)][:3]))
    return sorted(gaps, key=lambda g: g[1])[:limit]


def career_links(goal_texts: list[str], topic: str) -> list[str]:
    """Long-term goals that mention the topic -- why it matters."""
    key = canonical(topic)
    return [g for g in goal_texts if key in g.lower() or topic.lower() in g.lower()]


def describe_progress(store: LearningStore) -> str:
    topics = store.topics()
    if not topics:
        return "You haven't told me what you're learning yet. Say, I'm learning numpy, for example."
    parts = []
    for t in topics:
        total = len(roadmap(t.name))
        done = len(t.covered)
        state = "" if t.status == "learning" else " (paused)"
        parts.append(f"{t.name}{state}: {done} of {total} subtopics" if total else f"{t.name}{state}: {done} covered")
    return "You're learning " + "; ".join(parts) + "."


def describe_exercise(ex: Exercise, covered: list[str]) -> str:
    done = ""
    if covered:
        shown = ", ".join(covered[-2:])
        done = f"You've covered {shown}. "
    fit = "" if ex.fits else " It's longer than the time you have, so do the first part."
    return f"{done}Next in {ex.topic} is {ex.subtopic}, about {ex.minutes} minutes. {ex.text}{fit}"


def describe_gaps(gaps: list[tuple[str, float, list[str]]], goal_texts: list[str] | None = None) -> str:
    if not gaps:
        return "Your interview scores don't show a weak topic right now."
    parts = []
    for topic, avg, weak in gaps:
        bit = f"{topic} (averaging {avg}" + (f", weak on {', '.join(weak)}" if weak else "") + ")"
        links = career_links(goal_texts or [], topic)
        if links:
            bit += f", which supports your goal to {links[0]}"
        parts.append(bit)
    return "From your interview practice, the gaps are " + "; ".join(parts) + "."


def week_line(counts: dict[str, int], period: str = "this week") -> str | None:
    if not counts:
        return None
    return "You covered " + ", ".join(f"{n} subtopic{'s' if n != 1 else ''} of {t}" for t, n in sorted(counts.items(), key=lambda kv: -kv[1])[:3]) + f" {period}."


def known_topics() -> set[str]:
    """Topics the matcher may treat as learning topics: built in, in the
    user's own roadmaps, or already started."""
    names = set(BUILT_IN)
    custom = load_json(ROADMAPS_FILE, {})
    if isinstance(custom, dict):
        names |= set(custom)
    started = load_json(LEARNING_FILE, {})
    if isinstance(started, dict):
        names |= {t.get("name") for t in started.get("topics", []) if isinstance(t, dict) and t.get("name")}
    return names
