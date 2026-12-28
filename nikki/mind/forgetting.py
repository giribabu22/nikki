from __future__ import annotations

import contextlib
import logging
from datetime import datetime
from pathlib import Path

from nikki.core import db_recovery, memory_fts

_log = logging.getLogger(__name__)
_LEGACY = ("semantic_memory", "episodic_memory", "memory")


def _agent_store(state):
    store = getattr(state, "agent_store", None)
    if store is not None:
        return store
    try:
        from nikki.agent import store as agent_store

        return agent_store.shared()
    except Exception as exc:
        _log.warning("Work history unavailable for a forget request (%s)", type(exc).__name__)
        return None


def _audit_log():
    try:
        from nikki.core import audit

        return audit.log()
    except Exception:
        return None


def _databases(state) -> list:
    owners = [getattr(getattr(state, attr, None), "_db", None) for attr in _LEGACY]
    owners.append(getattr(_audit_log(), "db", None))
    owners.append(getattr(_agent_store(state), "database", None))
    found: list = []
    for db in owners:
        if hasattr(db, "conn") and all(db is not d for d in found):
            found.append(db)
    return found


def _set_secure_delete(dbs: list, values: list) -> list:
    previous = []
    for db, value in zip(dbs, values):
        try:
            with db.lock:
                previous.append(int(db.conn.execute("PRAGMA secure_delete").fetchone()[0]))
                if value is not None:
                    db.conn.execute(f"PRAGMA secure_delete = {int(value)}")
        except Exception:
            previous.append(None)
    return previous


@contextlib.contextmanager
def purging(state, result: dict | None = None):
    dbs = _databases(state)
    previous = _set_secure_delete(dbs, [1] * len(dbs))
    try:
        yield
        for db in dbs:
            memory_fts.purge_deleted(db)
    finally:
        _set_secure_delete(dbs, previous)
    left = 0
    for db in dbs:
        try:
            with db.lock:
                if not db.conn.in_transaction:
                    db.conn.execute("VACUUM")
                db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            left += db_recovery.replace_snapshots(db)
        except Exception as exc:
            left += 1
            _log.warning("Forget compaction skipped (%s)", type(exc).__name__)
    if result is not None:
        result["old_backups"] = left


def _call(owner, method: str, *args) -> int:
    fn = getattr(owner, method, None)
    if not callable(fn):
        return 0
    try:
        return int(fn(*args) or 0)
    except OSError as exc:
        _log.warning("Forget: %s.%s failed (%s)", type(owner).__name__, method, type(exc).__name__)
        return 0


def _legacy_copies(state) -> list[Path]:
    paths = []
    for attr in _LEGACY:
        store = getattr(state, attr, None)
        for name in ("_path", "_habits_path"):
            path = getattr(store, name, None)
            if isinstance(path, (str, Path)):
                paths.append(Path(path).with_name(Path(path).name + ".migrated"))
    from nikki.agent import store as agent_store

    old = agent_store.legacy_path()
    paths.append(old.with_name(old.name + ".migrated"))
    return [p for p in paths if p.is_file()]


def _drop_legacy(state, term: str | None = None) -> int:
    removed = 0
    for path in _legacy_copies(state):
        try:
            if term is not None and not _mentions(path, term):
                continue
            path.unlink()
            removed += 1
        except OSError as exc:
            _log.warning("Forget: %s could not be removed (%s)", path.name, type(exc).__name__)
    return removed


def _mentions(path: Path, term: str) -> bool:
    try:
        text = path.read_bytes().decode("utf-8", "ignore").lower()
    except OSError:
        return False
    needle = term.strip().lower()
    return bool(needle) and (needle in text or needle.encode("ascii", "backslashreplace").decode() in text)


def _feedback_file() -> Path:
    from nikki.core.config import DATA_DIR

    return Path(DATA_DIR) / "ai_routing_feedback.jsonl"


def _forget_feedback(term: str | None = None) -> int:
    from nikki.core.save import load_jsonl, save_jsonl_atomic

    path = _feedback_file()
    if not path.exists():
        return 0
    if term is None:
        path.unlink(missing_ok=True)
        return 1
    rows = load_jsonl(path, [])
    needle = term.strip().lower()
    kept = [r for r in rows if not needle or needle not in str(r).lower()]
    if len(kept) != len(rows):
        save_jsonl_atomic(path, kept)
    return len(rows) - len(kept)


def kept_mentions(topic: str) -> list[str]:
    from nikki.companion.interview import INTERVIEWS_FILE
    from nikki.companion.reminders import REMINDERS_FILE
    from nikki.core import config
    from nikki.core.profile import PROFILE_FILE

    places = (("notes", config.NOTES_FILE), ("reminders", REMINDERS_FILE), ("meetings", config.MEETINGS_FILE),
              ("interview history", INTERVIEWS_FILE), ("profile", PROFILE_FILE))
    found = [name for name, path in places if _mentions(Path(path), topic)]
    if "reminders" not in found:
        with contextlib.suppress(Exception):
            from nikki.core import db

            rows = db.shared().query("SELECT * FROM reminders") if db.sqlite_memory_enabled() else []
            if any(topic.strip().lower() in str(r).lower() for r in rows):
                found.append("reminders")
    return found


def forget_topic(state, topic: str, result: dict | None = None) -> tuple[dict[str, int], dict[str, int]]:
    from nikki.ai import history
    from nikki.mind import learning, recall

    residue: dict[str, int] = {}
    if not str(topic or "").strip():
        return recall.forget_matching(state, topic), residue
    with purging(state, result):
        counts = recall.forget_matching(state, topic)
        for name, attr in (("conversation", "conversation"), ("journal", "journal"), ("digests", "digests"),
                           ("habits", "memory"), ("learning", "learning"), ("goals", "goals"),
                           ("projects", "projects"), ("suggestions", "suggestions"), ("plan", "plan_store"),
                           ("proposed_tasks", "proposed_tasks")):
            residue[name] = _call(getattr(state, attr, None), "forget_matching", topic)
        residue["transcript"] = _call(history, "forget_matching", topic)
        residue["roadmaps"] = _call(learning, "forget_roadmaps", topic)
        residue["work"] = _call(_agent_store(state), "forget_tasks", topic)
        residue["routing_feedback"] = _forget_feedback(topic)
        residue["old_copies"] = _drop_legacy(state, topic)
        try:
            residue["audit"] = len(_audit_log().redact_term(topic))
        except Exception:
            residue["audit"] = 0
    return counts, residue


def forget_all(state, result: dict | None = None) -> None:
    from nikki.avatar import body_log
    from nikki.ai import history
    from nikki.mind import learning, work_prefs

    with purging(state, result):
        for attr in ("semantic_memory", "episodic_memory", "relationship_memory", "memory", "journal", "digests",
                     "beliefs", "goals", "plan_store", "proposed_tasks", "projects", "suggestions", "learning"):
            store = getattr(state, attr, None)
            if store is not None:
                store.forget_all()
        body_log.shared().forget_all()
        conversation = getattr(state, "conversation", None)
        if conversation is not None:
            conversation.clear()
        history.forget_all()
        learning.forget_roadmaps()
        work_prefs.forget_all()
        _call(_agent_store(state), "forget_tasks")
        _forget_feedback()
        _drop_legacy(state)
        with contextlib.suppress(Exception):
            _audit_log().redact_all_text()


def forget_today(state, result: dict | None = None) -> tuple[int, int]:
    from nikki.ai import history

    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    with purging(state, result):
        removed = _call(state.episodic_memory, "forget_today")
        for attr in ("semantic_memory", "goals", "learning", "memory", "plan_store"):
            removed += _call(getattr(state, attr, None), "forget_since", midnight)
        removed += _call(_agent_store(state), "forget_tasks", None, midnight)
        logged = 0
        for attr in ("journal", "digests", "beliefs", "suggestions", "conversation"):
            logged += _call(getattr(state, attr, None), "forget_today")
        logged += _call(history, "forget_today")
    return removed, logged


def forget_habits(state, result: dict | None = None) -> None:
    with purging(state, result):
        state.memory.forget_all()
