"""Contextual recall (P4 of docs/NIKKI_INTELLIGENCE_PLAN.md): one question --
"what do we know that matters here?" -- answered from every store Nikki has,
instead of each consumer reading a store by hand.

Stores read: facts (including decisions and lessons), episodes, the journal,
daily digests, beliefs and the user's to-dos/notes. Each item becomes a
Recollection that says which store it came from and when, so the user can
see, correct and delete what Nikki "remembers" (the inspector commands).

SQLite supplies lexical candidates. Keyword, FTS and optional vector scores
are weighted by recency and importance across all stores.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache

import numpy as np

from nikki.ai.session_journal import describe_minutes
from nikki.core import memory_fts
from nikki.mind import embed, embed_model

_log = logging.getLogger(__name__)
_JOURNAL_KINDS = ("action", "episode", "goal", "event")
_RECENCY_HALF_LIFE_DAYS = 30.0
_HISTORY_WEIGHT = 0.2
_FTS_WEIGHT = 0.9
_TOPIC = re.compile(
    r"(?:\bwhat do you (?:remember|know) about |^what did we (?:discuss|decide) (?:about |on )?"
    r"|^find (?:the )?discussion about )(?P<topic>(?!me\b|myself\b)[\w'\" -]+)", re.I,
)
_DECISION = re.compile(r"^remember the ([\w' -]+) decision we made[.?!]*$", re.I)
_TECH = re.compile(r"^what technology did (?:i|we) (?:choose|pick)(?: previously)?[.?!]*$", re.I)
_LAST_TASK = re.compile(r"^what was the last implementation task[.?!]*$", re.I)


def topic_request(text: str) -> dict | None:
    """Recognize read-only recall requests without intercepting 'remember that' writes."""
    if match := _TOPIC.search(text):
        return {"topic": match["topic"].strip()}
    if match := _DECISION.match(text):
        return {"topic": match[1].strip()}
    if _TECH.match(text):
        return {"topic": "technology", "query": "technology chose chosen decision"}
    if _LAST_TASK.match(text):
        return {"topic": "implementation task", "last_task": True}
    return None


@dataclass(frozen=True)
class Recollection:
    text: str
    store: str
    ts: float
    score: float = 0.0
    key: tuple | None = field(default=None, compare=False, repr=False)


@lru_cache(maxsize=1)
def _stopwords() -> frozenset[str]:
    from nikki.ai import llm

    return frozenset(llm._STOPWORDS - {"nikki"})


def _keywords(text: str) -> set[str]:
    """Keep 'nikki' for project queries even though chat treats it as a stopword."""
    stop = _stopwords()
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) >= 3 and w not in stop}


def _episode_key(content, created_at) -> tuple:
    return ("episode", str(content or ""), float(created_at or 0.0))


def _candidates(state, query, now, stores, limit):
    """Use native stores only. A custom store may impose its own visibility rules."""
    from nikki.ai.episodic_memory import EpisodicMemoryStore
    from nikki.ai.semantic_memory import SemanticMemoryStore

    db = _state_db(state)
    if db is None:
        return None
    memory = getattr(state, "semantic_memory", None)
    tables = []
    for store_name, store, cls, table in (
        ("fact", memory, SemanticMemoryStore, "memories"),
        ("episode", getattr(state, "episodic_memory", None), EpisodicMemoryStore, "episodic_memories"),
    ):
        if stores is not None and store_name not in stores:
            continue
        if store is not None:
            if type(store) is not cls or store._db is not db:
                return None
            store.prepare_recall()
        tables.append(table)
    if not tables:
        return []
    try:
        return memory_fts.search(
            db, query, stopwords=_stopwords(), tables=tables, now=now, history=memory is not None,
            limit=max(memory_fts.DEFAULT_LIMIT, limit),
        )
    except Exception:
        return None


def _hit_key(hit):
    if hit.table == "memories":
        return ("memory", hit.id)
    return _episode_key(hit.text, hit.row["created_at"])


def _fact_item(row, older=None):
    text = _memory_text(row)
    ts = row.get("last_used_at") or row.get("created_at") or 0.0
    imp = float(row.get("importance", 0.6))
    if row.get("status") == "disputed":
        text += f" (not settled, also {older})" if older else " (not settled)"
        imp *= 0.5
    elif row.get("status") == "proposed":
        text += " (inferred, not confirmed)"
        imp *= 0.4
    return Recollection(text, str(row.get("kind") or "fact"), ts, key=("memory", str(row.get("id")))), imp


def _history_item(row, historical):
    from nikki.ai.semantic_memory import history_line

    weight = (1.1 if historical else _HISTORY_WEIGHT) * float(row.get("importance", 0.6))
    ts = row.get("ended_at") or row.get("created_at") or 0.0
    return Recollection(history_line(row, labelled=False), "fact", ts, key=("memory", str(row.get("id")))), weight


def _indexed_items(hits, now, historical):
    from nikki.ai.memory_reconcile import is_active

    for hit in hits:
        row = hit.row
        if hit.table == "episodic_memories":
            yield Recollection(hit.text, "episode", row["created_at"], key=_hit_key(hit)), row["importance"]
        elif is_active(row, now):
            yield _fact_item(row, row.get("conflict_value"))
        else:
            yield _history_item({**row, "ended_at": row["superseded_at"] or row["expires_at"]}, historical)


def _day_ts(day: date) -> float:
    return datetime.combine(day, datetime.min.time()).timestamp() + 12 * 3600


def describe_digest(digest: dict) -> str:
    """One sentence for a day's digest, from facts it holds."""
    parts = []
    projects = digest.get("project_minutes") or {}
    if projects:
        name = max(projects, key=projects.get)
        parts.append(f"worked on {name} for {describe_minutes(projects[name])}")
    elif digest.get("app_minutes"):
        apps = digest["app_minutes"]
        name = max(apps, key=apps.get)
        parts.append(f"spent {describe_minutes(apps[name])} in {name}")
    if digest.get("plan"):
        parts.append(f"planned: {digest['plan']}")
    if digest.get("meetings"):
        parts.append("meetings: " + ", ".join(digest["meetings"][:3]))
    if digest.get("accomplishments"):
        parts.append("finished: " + ", ".join(digest["accomplishments"][:3]))
    return f"On {digest['day']} you " + "; ".join(parts) if parts else f"On {digest['day']} there is little recorded"


def _state_db(state):
    db = getattr(state, "db", None)
    if db is not None:
        return db
    for attr in ("semantic_memory", "episodic_memory"):
        store = getattr(state, attr, None)
        store_db = getattr(store, "_db", None)
        if store_db is not None:
            return store_db
    return None


def _vector_model_name() -> str:
    if embed._custom is None:
        return "hashed"
    if embed._custom is embed_model.embed_text:
        return "all-MiniLM-L6-v2"
    return "custom"


def _memory_text(row: dict) -> str:
    return memory_fts.visible_text("memories", row)


def _load_sqlite_vector_map(db, model: str, dim: int) -> dict[tuple[str, str], np.ndarray]:
    try:
        rows = db.query(
            "SELECT m.kind, m.predicate, m.value, m.content, mv.vec "
            "FROM memories m JOIN memory_vectors mv ON mv.memory_id = m.id "
            "WHERE mv.model = ? AND mv.dim = ? AND m.superseded_by IS NULL AND m.subject = 'user'",
            (model, dim),
        )
    except Exception:
        return {}
    out: dict[tuple[str, str], np.ndarray] = {}
    for row in rows:
        blob = row.get("vec")
        if not blob:
            continue
        vec = np.frombuffer(blob, dtype=np.float32)
        if vec.size == dim:
            out[(str(row.get("kind", "fact")), _memory_text(row))] = vec
    return out


def upsert_vector(db, memory_id: str, text: str, ts: float | None = None) -> bool:
    """Persist an embedding vector for `memory_id` in SQLite `memory_vectors`."""
    try:
        vec = np.asarray(embed.embed(text), dtype=np.float32)
        if vec.ndim != 1 or vec.size == 0:
            return False
        now = time.time() if ts is None else ts
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO memory_vectors (memory_id, model, dim, vec, updated_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(memory_id) DO UPDATE SET model=excluded.model, dim=excluded.dim, "
                "vec=excluded.vec, updated_at=excluded.updated_at",
                (memory_id, _vector_model_name(), int(vec.size), vec.tobytes(), now),
            )
        return True
    except Exception:
        return False


def search_vectors(
    db,
    query: str,
    *,
    limit: int = 6,
    kind: str | None = None,
    floor: float | None = None,
    now: float | None = None,
) -> list[Recollection]:
    """Query SQLite `memories` + `memory_vectors` by cosine similarity with
    in-memory `embed.relevance` fallback for unindexed or mismatched-model rows."""
    if not isinstance(query, str) or not query.strip() or limit <= 0:
        return []
    query = query[:memory_fts.MAX_QUERY_CHARS]
    now = time.time() if now is None else now
    min_floor = embed.floor() if floor is None else float(floor)
    model = _vector_model_name()
    q_vec = np.asarray(embed.embed(query), dtype=np.float32)
    q_dim = int(q_vec.size)
    parsed = memory_fts.build_query(query, _stopwords())
    hits = memory_fts.search(db, query, tables=("memories",), stopwords=_stopwords(), now=now)
    lexical = {_hit_key(hit): hit.relevance for hit in hits or ()}
    sql = (
        "SELECT m.id, m.kind, m.predicate, m.value, m.content, m.status, m.importance, m.created_at, m.last_used_at, "
        "mv.model AS vec_model, mv.dim AS vec_dim, mv.vec AS vec_blob "
        "FROM memories m LEFT JOIN memory_vectors mv ON mv.memory_id = m.id "
        "WHERE m.superseded_by IS NULL AND (m.expires_at IS NULL OR m.expires_at > ?) "
        "AND m.status != 'proposed' AND m.subject = 'user'"
    )
    params: tuple = (now,)
    if kind is not None:
        sql += " AND m.kind = ?"
        params = (now, kind)
    rows = db.query(sql, params)
    wanted = _keywords(query)
    scored: list[Recollection] = []
    seen_texts: set[tuple[str, str]] = set()
    for row in rows:
        text = _memory_text(row)
        if not text or (parsed and parsed.phrases and not memory_fts.matches_phrases(parsed, text)):
            continue
        status = row.get("status") or "confirmed"
        sim = 0.0
        blob = row.get("vec_blob")
        if blob and row.get("vec_model") == model and int(row.get("vec_dim") or 0) == q_dim:
            vec = np.frombuffer(blob, dtype=np.float32)
            if vec.size == q_dim:
                sim = float(np.dot(q_vec, vec))
        if sim < min_floor and (not blob or row.get("vec_model") != model or embed._custom is None):
            sim = max(sim, embed.relevance(query, text))
        overlap = len(_keywords(text) & wanted) if wanted else 0
        lex = lexical.get(("memory", str(row.get("id"))), 0.0)
        if not overlap and sim < min_floor and lex <= 0.0:
            continue
        if status == "disputed":
            text = f"{text} (not settled)"
        rec_kind = str(row.get("kind") or "fact")
        if (rec_kind, text) in seen_texts:
            continue
        seen_texts.add((rec_kind, text))
        ts = float(row.get("last_used_at") or row.get("created_at") or 0.0)
        importance = float(row.get("importance") if row.get("importance") is not None else 0.6)
        if status == "disputed":
            importance *= 0.5
        age_days = max(0.0, (now - ts) / 86400.0) if ts else 365.0
        weight = (0.3 + 0.7 * 0.5 ** (age_days / _RECENCY_HALF_LIFE_DAYS)) * (0.5 + importance)
        kw_score = (overlap / len(wanted)) * weight if wanted else 0.0
        score = max(kw_score, 0.6 * sim * weight, _FTS_WEIGHT * lex * weight)
        scored.append(Recollection(text, rec_kind, ts, round(score, 4)))
    scored.sort(key=lambda r: (-r.score, -r.ts))
    return scored[:limit]


def _is_historical_query(query: str) -> bool:
    from nikki.ai import llm

    return bool(llm._HISTORY_RE.search(query.lower()))


def _scan_memory(state, now, historical):
    items = []
    db = _state_db(state)
    memory = getattr(state, "semantic_memory", None)
    if memory is not None:
        facts = memory.facts()
        by_id = {f["id"]: f for f in facts if f.get("id")}
        for f in facts:
            older = by_id.get(f.get("conflicts_with"))
            items.append(_fact_item(f, older["value"] if older else None))
        history = getattr(memory, "history", None)
        if callable(history):
            items.extend(_history_item(h, historical) for h in history())
    elif db is not None:
        try:
            for row in db.query(
                "SELECT id, kind, predicate, value, content, status, importance, created_at, last_used_at "
                "FROM memories WHERE subject = 'user' AND superseded_by IS NULL AND (expires_at IS NULL OR expires_at > ?) "
                "AND status != 'proposed' ORDER BY rowid ASC",
                (now,),
            ):
                items.append(_fact_item(row))
        except Exception:
            pass

    episodic = getattr(state, "episodic_memory", None)
    if episodic is not None:
        for e in episodic.entries_since(90 * 86400, now):
            key = _episode_key(e.get("content"), e.get("created_at"))
            items.append((Recollection(str(e.get("content", "")), "episode", e.get("created_at", 0.0), key=key), e.get("importance", 0.4)))
    elif db is not None:
        try:
            cutoff = now - 90 * 86400
            for row in db.query(
                "SELECT content, importance, created_at FROM episodic_memories WHERE created_at >= ? ORDER BY rowid ASC",
                (cutoff,),
            ):
                items.append(
                    (
                        Recollection(
                            str(row.get("content", "")), "episode", float(row.get("created_at") or 0.0),
                            key=_episode_key(row.get("content"), row.get("created_at")),
                        ),
                        float(row.get("importance") if row.get("importance") is not None else 0.4),
                    )
                )
        except Exception:
            pass

    return items


def _items(state, now: float, *, historical: bool = False, said: bool = False, hits=None):
    items = _scan_memory(state, now, historical) if hits is None else list(_indexed_items(hits, now, historical))
    journal = getattr(state, "journal", None)
    if journal is not None:
        for e in journal.since(14 * 86400, now=now, kinds=_JOURNAL_KINDS):
            items.append((Recollection(e.summary, "journal", e.ts), 0.3))

    digests = getattr(state, "digests", None)
    if digests is not None:
        for day in digests.days():
            digest = digests.load(day)
            if digest:
                items.append((Recollection(describe_digest(digest), "digest", _day_ts(day)), 0.5))

    beliefs = getattr(state, "beliefs", None)
    if beliefs is not None:
        for b in beliefs.active():
            weight = 0.9 if b.status == "confirmed" else 0.6 * b.confidence
            items.append((Recollection(f"{b.claim} ({b.status})", "belief", b.updated_at), weight))

    registry = getattr(state, "projects", None)
    if registry is not None:
        notes_for_projects = getattr(state, "notes", None)
        for p in registry.tracked():
            from nikki.mind import projects as projects_mod

            open_n = len(projects_mod.project_tasks(notes_for_projects, p.name))
            phase = f", {p.phase} phase" if p.phase else ""
            items.append((Recollection(f"project {p.name}{phase}, {open_n} open task{'s' if open_n != 1 else ''}", "project", 0.0), 0.7))

    items.extend(_reminder_items(state, now))
    if said and journal is not None:
        for e in journal.since(14 * 86400, now=now, kinds=("user_said",)):
            items.append((Recollection(e.summary, "said", e.ts), 0.25))

    notes = getattr(state, "notes", None)
    if notes is not None:
        for item in notes.list_items(include_done=False):
            try:
                ts = datetime.fromisoformat(item["created_at"]).timestamp()
            except (KeyError, ValueError):
                ts = 0.0
            items.append((Recollection(item["text"], "task" if item["kind"] == "todo" else "note", ts), 0.6))
    return items


_REMINDER_RECENT_S = 7 * 86400


def _reminder_items(state, now: float) -> list[tuple[Recollection, float]]:
    from nikki.ai.memory_reconcile import describe_when

    reminders = getattr(state, "reminders", None)
    if reminders is None:
        return []
    try:
        rows = reminders.list_active() if hasattr(reminders, "list_active") else reminders.pending()
    except Exception:
        return []
    out = []
    for r in rows or []:
        what = str(r.get("what") or "").strip()
        if not what:
            continue
        due = r.get("due_at")
        if due is None and r.get("due") is not None:
            try:
                due = r["due"].timestamp()
            except Exception:
                due = None
        status = str(r.get("status") or "pending")
        when = describe_when(due, now) if due else ""
        if status in ("delivered", "missed", "acknowledged"):
            if due and now - float(due) > _REMINDER_RECENT_S:
                continue
            text = f"reminded you {when} to {what}" if when else f"reminded you to {what}"
        else:
            text = f"reminder {when} to {what}" if when else f"reminder to {what}"
        out.append((Recollection(text, "reminder", float(r.get("created_at") or due or 0.0)), 0.6))
    return out


def recall(state, query: str, now: float | None = None, limit: int = 6, stores: tuple[str, ...] | None = None) -> list[Recollection]:
    """Rank visible memories and other stores, enforcing explicit phrases even on fallback."""
    if not isinstance(query, str) or not query.strip() or limit <= 0:
        return []
    now = time.time() if now is None else now
    query = query[:memory_fts.MAX_QUERY_CHARS]
    request = topic_request(query)
    if request:
        query = request.get("query", request["topic"])
    wanted = _keywords(query)
    parsed = memory_fts.build_query(query, _stopwords())
    if not wanted and not parsed:
        return []
    fuzzy = embed.enabled()
    hits = _candidates(state, query, now, stores, limit) if parsed else None
    lexical = {_hit_key(h): h.relevance for h in hits or ()}
    if not wanted and not lexical and not (parsed and parsed.phrases):
        return []
    if fuzzy:
        embed_model.ensure_background()
    floor = embed.floor()
    q_vec: np.ndarray | None = None
    sqlite_vecs: dict[tuple[str, str], np.ndarray] = {}
    if fuzzy:
        db = _state_db(state)
        if db is not None:
            q_vec = np.asarray(embed.embed(query), dtype=np.float32)
            sqlite_vecs = _load_sqlite_vector_map(db, _vector_model_name(), int(q_vec.size))
    scored: list[Recollection] = []
    # History labels can mention a replacement that isn't in the original
    # row (e.g. "before PostgreSQL" matches an earlier MongoDB decision).
    historical = _is_historical_query(query)
    items = _items(
        state, now, historical=historical, said=bool(stores and "said" in stores),
        hits=None if fuzzy or historical else hits,
    )
    for rec, importance in items:
        if stores is not None and rec.store not in stores:
            continue
        if parsed and parsed.phrases and not memory_fts.matches_phrases(parsed, rec.text):
            continue
        overlap = len(_keywords(rec.text) & wanted)
        lex = lexical.get(rec.key, 0.0)
        if parsed and parsed.phrases and not lex:
            lex = memory_fts.coverage(parsed, rec.text)
        sim = 0.0
        if fuzzy:
            cached_vec = sqlite_vecs.get((rec.store, rec.text)) if q_vec is not None else None
            if cached_vec is not None and q_vec is not None:
                sim = float(np.dot(q_vec, cached_vec))
                if sim < floor and embed._custom is None:
                    sim = max(sim, embed.relevance(query, rec.text))
            else:
                sim = embed.relevance(query, rec.text)
        if not overlap and sim < floor and lex <= 0.0:
            continue
        age_days = max(0.0, (now - rec.ts) / 86400.0) if rec.ts else 365.0
        weight = (0.3 + 0.7 * 0.5 ** (age_days / _RECENCY_HALF_LIFE_DAYS)) * (0.5 + importance)
        kw_score = (overlap / len(wanted)) * weight if wanted else 0.0
        score = max(kw_score, 0.6 * sim * weight, _FTS_WEIGHT * lex * weight)
        scored.append(Recollection(rec.text, rec.store, rec.ts, round(score, 4)))
    scored.sort(key=lambda r: (-r.score, -r.ts))
    distinct = {}
    for rec in scored:
        distinct.setdefault((rec.store, rec.text), rec)
        if len(distinct) == limit:
            break
    return list(distinct.values())


@dataclass(frozen=True)
class Continuation:
    day: date | None
    project: str | None
    minutes: float
    plan: str | None
    open_tasks: tuple[str, ...]
    confirmed: tuple[str, ...]
    accomplishments: tuple[str, ...]
    work: tuple[str, ...] = ()


def _open_work(store, now: float) -> tuple[str, ...]:
    if store is None:
        return ()
    try:
        from nikki.ai.references import TASK_STALE_S
        from nikki.mind import work_state

        items = [w for w in work_state.candidates(store, limit=10) if now - w.last_activity < TASK_STALE_S]
    except Exception:
        return ()
    if not items:
        return ()
    if len(items) == 1:
        return (work_state.describe(items[0], now=now),)
    return (work_state.describe_many(items, now=now),)


def continue_from(state, now: float | None = None, work_store=None) -> Continuation:
    """Where you left off: the most recent finished day's digest (rebuilt from
    the journal when the digest store is off), plus what is still open."""
    from nikki.mind.digests import build_digest

    now = time.time() if now is None else now
    today = datetime.fromtimestamp(now).date()
    digests = getattr(state, "digests", None)
    journal = getattr(state, "journal", None)
    digest, day = None, None
    for back in range(1, 8):
        candidate = today - timedelta(days=back)
        found = digests.load(candidate) if digests is not None else None
        if found is None and journal is not None:
            found = build_digest(journal, candidate, now)
        if found:
            digest, day = found, candidate
            break
    projects = (digest or {}).get("project_minutes") or {}
    project = max(projects, key=projects.get) if projects else None
    notes = getattr(state, "notes", None)
    open_tasks = tuple(t["text"] for t in (notes.pending_todos() if notes is not None else []))[:3]
    beliefs = getattr(state, "beliefs", None)
    confirmed = tuple(
        b.claim for b in (beliefs.confirmed() if beliefs is not None else [])
        if project and b.subject.endswith(f":{project}")
    )
    return Continuation(
        day, project, projects.get(project, 0.0) if project else 0.0,
        (digest or {}).get("plan"), open_tasks, confirmed, tuple((digest or {}).get("accomplishments") or ()),
        _open_work(work_store, now),
    )


def describe_continuation(c: Continuation, today: date | None = None) -> str:
    today = today or date.today()
    if c.day is None and not c.open_tasks and not c.work:
        return "I don't have anything from earlier to pick up from yet."
    parts = list(c.work)
    if c.work and c.day is None and not c.open_tasks:
        return " ".join(parts)
    if c.day is not None:
        when = "Yesterday" if c.day == today - timedelta(days=1) else f"On {c.day.strftime('%A')}"
        if c.project:
            parts.append(f"{when} you spent {describe_minutes(c.minutes)} on {c.project}.")
        else:
            parts.append(f"{when} I have no project time recorded.")
        if c.accomplishments:
            parts.append("You finished " + ", ".join(c.accomplishments) + ".")
        if c.plan:
            parts.append(f"Your plan was: {c.plan}.")
        for claim in c.confirmed:
            parts.append(f"You told me {claim}.")
    if c.open_tasks:
        parts.append("Still open: " + "; ".join(c.open_tasks) + f". A good next step is {c.open_tasks[0]}.")
    else:
        parts.append("I don't see any open tasks, so you choose the next step.")
    return " ".join(parts)


_STORE_LABELS = {
    "fact": "something you told me", "episode": "a memory", "journal": "from our log", "digest": "from a daily summary",
    "belief": "something I guessed", "task": "a to-do", "note": "a note", "project": "a project I follow",
}


def describe_recollections(topic: str, found: list[Recollection], limit: int = 4) -> str:
    if not found:
        return f"I don't have anything about {topic}."
    lines = []
    for r in found[:limit]:
        when = datetime.fromtimestamp(r.ts).strftime("%b %d") if r.ts else "undated"
        lines.append(f"{r.text} ({_STORE_LABELS.get(r.store, r.store)}, {when})")
    more = f" And {len(found) - limit} more." if len(found) > limit else ""
    return f"About {topic}, I have {len(found)} thing{'s' if len(found) != 1 else ''}: " + "; ".join(lines) + "." + more


def forget_matching(state, topic: str) -> dict[str, int]:
    """Delete everything in the facts, episodes and beliefs stores that
    mentions `topic`. Journal entries and daily digests are not edited here:
    they expire or go with "forget today" / "forget everything"."""
    counts = {}
    for name, attr in (("facts", "semantic_memory"), ("memories", "episodic_memory"), ("guesses", "beliefs")):
        store = getattr(state, attr, None)
        counts[name] = store.forget_matching(topic) if store is not None else 0
    return counts


def _state_dbs(state) -> list:
    found = []
    for attr in ("semantic_memory", "episodic_memory"):
        db = getattr(getattr(state, attr, None), "_db", None)
        if db is not None and all(db is not d for d in found):
            found.append(db)
    return found


def _secure_delete(dbs: list, on: bool) -> list:
    previous = []
    for db in dbs:
        try:
            with db.lock:
                previous.append(int(db.conn.execute("PRAGMA secure_delete").fetchone()[0]))
                db.conn.execute(f"PRAGMA secure_delete = {1 if on else 0}")
        except Exception:
            previous.append(None)
    return previous


def forget_everywhere(state, topic: str) -> tuple[dict[str, int], dict[str, int]]:
    """Forget `topic` from the stores, then purge what still mentions it:
    the search index, transcripts, journal, digests and audit text. Audit
    rows are redacted and resealed, and a deletion record is added."""
    from nikki.core import audit

    dbs = _state_dbs(state)
    try:
        audit_db = audit.log().db
        if all(audit_db is not d for d in dbs):
            dbs.append(audit_db)
    except Exception:
        pass
    previous = _secure_delete(dbs, True)
    residue: dict[str, int] = {}
    try:
        counts = forget_matching(state, topic)
        conv = getattr(state, "conversation", None)
        residue["conversation"] = conv.forget_matching(topic) if conv is not None and hasattr(conv, "forget_matching") else 0
        try:
            from nikki.ai import history

            residue["transcript"] = history.forget_matching(topic)
        except OSError:
            residue["transcript"] = 0
        journal = getattr(state, "journal", None)
        residue["journal"] = journal.forget_matching(topic) if journal is not None and hasattr(journal, "forget_matching") else 0
        digests = getattr(state, "digests", None)
        residue["digests"] = digests.forget_matching(topic) if digests is not None and hasattr(digests, "forget_matching") else 0
        try:
            residue["audit"] = len(audit.log().redact_term(topic))
        except Exception:
            residue["audit"] = 0
        for db in dbs:
            memory_fts.purge_deleted(db)
    finally:
        for db, was in zip(dbs, previous):
            if was is None:
                continue
            try:
                with db.lock:
                    db.conn.execute(f"PRAGMA secure_delete = {int(was)}")
            except Exception:
                pass
    for db in dbs:
        try:
            with db.lock:
                if not db.conn.in_transaction:
                    db.conn.execute("VACUUM")
                db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception as exc:
            _log.warning("Forget compaction skipped (%s)", type(exc).__name__)
    return counts, residue
