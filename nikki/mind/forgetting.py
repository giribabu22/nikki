from __future__ import annotations

import contextlib
import logging
import re
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

from nikki.core import db_recovery, memory_fts

_log = logging.getLogger(__name__)
_LEGACY = ("semantic_memory", "episodic_memory", "memory")
_CLEARED_FILES = (
    "nikki.db", "agent.db", "semantic_memory.json", "episodic_memory.json", "relationship_milestones.json",
    "conversation.jsonl", "beliefs.jsonl", "user_goals.json", "learning.json", "roadmaps.json", "day_plan.json",
    "proposed_tasks.json", "projects.json", "suggestions.jsonl", "suggestions_state.json", "work_prefs.json",
    "comms_drafts.json", "file_undo.json", "ai_routing_feedback.jsonl", "history.txt", "history_dated.jsonl",
    "word_frequency.json", "events.jsonl", "habits.json",
)
_CLEARED_FOLDERS = ("journal", "digests", "body")
_JOB_DRAFT = re.compile(r"\d{4}-\d{2}-\d{2}-\d{4}-[a-z0-9-]+\.md")
_STALE_TEMP_S = 60.0
_lock = threading.RLock()
_epoch = 0


def epoch() -> int:
    return _epoch


@contextlib.contextmanager
def unless_forgotten(seen: int):
    with _lock:
        yield seen == _epoch


def _data_dir() -> Path:
    from nikki.core.config import DATA_DIR

    return Path(DATA_DIR)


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


def _workflow_store(state):
    store = getattr(state, "workflow_store", None)
    if store is not None:
        return store
    try:
        from nikki.agent import workflow_store

        return workflow_store.shared()
    except Exception as exc:
        _log.warning("Saved workflows unavailable for a forget request (%s)", type(exc).__name__)
        return None


def _audit_log():
    try:
        from nikki.core import audit

        return audit.log()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("mind.forgetting:77", _nikki_exc)
        return None


def _databases(state) -> list:
    owners = [getattr(getattr(state, attr, None), "_db", None) for attr in _LEGACY]
    owners.append(getattr(_audit_log(), "db", None))
    owners.append(getattr(_agent_store(state), "database", None))
    owners.append(getattr(_workflow_store(state), "db", None))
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
def purging(state, result: dict | None = None, *, everything: bool = False):
    global _epoch
    with _lock:
        _epoch += 1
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
                if not everything:
                    left += db_recovery.older_copies(db)
            except Exception as exc:
                left += 1
                _log.warning("Forget compaction skipped (%s)", type(exc).__name__)
        if everything:
            left += _drop_leftovers() + _replace_backups()
        if result is not None:
            result["old_backups"] = left


def _leftovers() -> list[Path]:
    root = _data_dir()
    found: list[Path] = []
    temps: list[Path] = list((root / "backups" / "db").glob("*.tmp"))
    for folder in (root, root / "memory", root / "history"):
        for name in _CLEARED_FILES:
            for ending in (".migrated", ".corrupt.*", ".pre_rollback.*"):
                found.extend(folder.glob(name + ending))
            temps.extend(folder.glob(name + ".*.tmp"))
    for name in _CLEARED_FOLDERS:
        found.extend(p for ending in ("*.corrupt.*", "*.pre_rollback.*") for p in (root / name).glob(ending))
        temps.extend((root / name).glob("*.tmp"))
    old = time.time() - _STALE_TEMP_S
    for path in temps:
        with contextlib.suppress(OSError):
            if path.stat().st_mtime < old:
                found.append(path)
    return [p for p in dict.fromkeys(found) if p.is_file()]


def _drop_leftovers() -> int:
    left = 0
    for path in _leftovers():
        try:
            path.unlink()
        except OSError as exc:
            left += 1
            _log.warning("Forget: %s could not be removed (%s)", path.name, type(exc).__name__)
    return left


def _replace_backups() -> int:
    if not any((_data_dir() / "backups").glob("pre-update-*")):
        return 0
    from nikki.core import updater

    return updater.replace_backups(_data_dir())


def _attempt(name: str, failed: list[str], fn, *args) -> int:
    try:
        return int(fn(*args) or 0)
    except Exception as exc:
        failed.append(name)
        _log.warning("Forget: %s could not be cleared (%s)", name, type(exc).__name__)
        return 0


def _call(name: str, failed: list[str], owner, method: str, *args) -> int:
    fn = getattr(owner, method, None)
    return _attempt(name, failed, fn, *args) if callable(fn) else 0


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
    return _data_dir() / "ai_routing_feedback.jsonl"


def _row_text(row) -> str:
    return " ".join(str(v) for v in row.values()).lower() if isinstance(row, dict) else str(row).lower()


def _forget_email_drafts(term: str | None = None, since: float | None = None) -> int:
    from nikki.core.save import load_json, save_json_atomic

    path = _data_dir() / "comms_drafts.json"
    rows = load_json(path, [])
    rows = rows if isinstance(rows, list) else []
    needle = None if term is None else term.strip().lower()
    if needle == "":
        return 0

    def keep(row) -> bool:
        made = float(row.get("created_at") or 0.0) if isinstance(row, dict) else 0.0
        return (since is not None and made < since) or (needle is not None and needle not in _row_text(row))

    kept = [row for row in rows if keep(row)]
    if not kept:
        path.unlink(missing_ok=True)
    elif len(kept) != len(rows):
        save_json_atomic(path, kept, strict=True)
    return len(rows) - len(kept)


def _job_drafts() -> list[Path]:
    return [p for p in (_data_dir() / "job_applications").glob("*.md") if _JOB_DRAFT.fullmatch(p.name)]


def _forget_job_drafts(since: float | None = None) -> int:
    drafts = [p for p in _job_drafts() if since is None or p.stat().st_mtime >= since]
    for path in drafts:
        path.unlink(missing_ok=True)
    return len(drafts)


def _forget_file_history(term: str | None = None, since: float | None = None) -> int:
    from nikki.agent import files

    return files.forget_undo(term, since)


def _forget_workflows(state, term: str | None = None, since: float | None = None) -> int:
    return _workflow_store(state).forget(term, since)


def _clear_logs(term: str | None = None) -> int:
    from nikki.ai import local_brain
    from nikki.core import debug_log

    cleared = 0
    for path, clear in ((debug_log.DEBUG_LOG_FILE, debug_log.clear), (local_brain.LOG_FILE, local_brain.clear_log)):
        copies = [p for p in Path(path).parent.glob(Path(path).name + "*") if p.is_file()]
        if term is None or any(_mentions(p, term) for p in copies):
            clear()
            cleared += len(copies)
    return cleared


def _forget_tasks(state, result: dict | None, term: str | None = None, since: float | None = None) -> int:
    from nikki.agent import task_runner

    runner = task_runner.peek()
    keep = str(runner.task_id or "") if runner is not None and runner.active else ""
    if result is not None and keep and (term is None or term.strip().lower() in str(runner.goal).lower()):
        result["kept_task"] = True
    return _agent_store(state).forget_tasks(term, since, keep)


def _forget_recent_work(state) -> None:
    from nikki.agent import control

    control.forget_recent()
    state.last_user_cue = None


def _redact_audit(term: str | None = None, since: float | None = None) -> int:
    log = _audit_log()
    return len(log.redact_all_text(since) if term is None else log.redact_term(term))


def _forget_feedback(term: str | None = None, since: float | None = None) -> int:
    from nikki.core.save import load_jsonl, save_jsonl_atomic

    path = _feedback_file()
    if not path.exists():
        return 0
    if term is None and since is None:
        path.unlink(missing_ok=True)
        return 1
    rows = load_jsonl(path, [])
    if term is None:
        kept = [r for r in rows if isinstance(r, dict) and float(r.get("at") or 0.0) < since]
    else:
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
    if any(_mentions(path, topic) for path in _job_drafts()):
        found.append("job application drafts")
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
    result = {} if result is None else result
    failed = result.setdefault("failed", [])
    with purging(state, result):
        counts = recall.forget_matching(state, topic)
        for name, attr in (("conversation", "conversation"), ("journal", "journal"), ("digests", "digests"),
                           ("habits", "memory"), ("learning", "learning"), ("goals", "goals"),
                           ("projects", "projects"), ("suggestions", "suggestions"), ("plan", "plan_store"),
                           ("proposed_tasks", "proposed_tasks")):
            residue[name] = _call(name.replace("_", " "), failed, getattr(state, attr, None), "forget_matching", topic)
        for name, clear, *args in (
            ("transcript", history.forget_matching, topic), ("roadmaps", learning.forget_roadmaps, topic),
            ("work", _forget_tasks, state, result, topic), ("workflows", _forget_workflows, state, topic),
            ("email_drafts", _forget_email_drafts, topic), ("file_history", _forget_file_history, topic),
            ("logs", _clear_logs, topic), ("routing_feedback", _forget_feedback, topic),
            ("old_copies", _drop_legacy, state, topic), ("audit", _redact_audit, topic),
        ):
            residue[name] = _attempt(name.replace("_", " "), failed, clear, *args)
    result["old_backups"] += sum(_mentions(path, topic) for path in _leftovers())
    return counts, residue


def forget_all(state, result: dict | None = None) -> None:
    from nikki.avatar import body_log
    from nikki.ai import history
    from nikki.mind import learning, work_prefs

    result = {} if result is None else result
    failed = result.setdefault("failed", [])
    with purging(state, result, everything=True):
        for attr, name in (("semantic_memory", "facts"), ("episodic_memory", "memories"),
                           ("relationship_memory", "milestones"), ("memory", "habits"), ("journal", "session log"),
                           ("digests", "daily summaries"), ("beliefs", "guesses"), ("goals", "goals"),
                           ("plan_store", "day plan"), ("proposed_tasks", "suggested tasks"),
                           ("projects", "projects"), ("suggestions", "suggestions"), ("learning", "learning")):
            _call(name, failed, getattr(state, attr, None), "forget_all")
        _call("conversation", failed, getattr(state, "conversation", None), "clear")
        for name, clear, *args in (
            ("activity log", body_log.shared().forget_all), ("transcript", history.forget_all),
            ("learning plans", learning.forget_roadmaps), ("work preferences", work_prefs.forget_all),
            ("past work", _forget_tasks, state, result), ("recent work", _forget_recent_work, state),
            ("saved workflows", _forget_workflows, state), ("email drafts", _forget_email_drafts),
            ("job application drafts", _forget_job_drafts), ("file history", _forget_file_history),
            ("routing feedback", _forget_feedback), ("debug logs", _clear_logs),
            ("old copies", _drop_legacy, state), ("action log", _redact_audit),
        ):
            _attempt(name, failed, clear, *args)


def forget_today(state, result: dict | None = None) -> tuple[int, int]:
    from nikki.ai import history

    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    result = {} if result is None else result
    failed = result.setdefault("failed", [])
    with purging(state, result):
        removed = _call("memories", failed, state.episodic_memory, "forget_today")
        for attr, name in (("semantic_memory", "facts"), ("goals", "goals"), ("learning", "learning"),
                           ("memory", "habits"), ("plan_store", "day plan")):
            removed += _call(name, failed, getattr(state, attr, None), "forget_since", midnight)
        for name, clear, *args in (
            ("work", _forget_tasks, state, result, None, midnight),
            ("workflows", _forget_workflows, state, None, midnight),
            ("email drafts", _forget_email_drafts, None, midnight),
            ("job application drafts", _forget_job_drafts, midnight),
            ("file history", _forget_file_history, None, midnight),
        ):
            removed += _attempt(name, failed, clear, *args)
        for name, clear, *args in (("debug logs", _clear_logs), ("routing feedback", _forget_feedback, None, midnight),
                                   ("action log", _redact_audit, None, midnight)):
            _attempt(name, failed, clear, *args)
        logged = 0
        for attr, name in (("journal", "session log"), ("digests", "daily summary"), ("beliefs", "guesses"),
                           ("suggestions", "suggestions"), ("conversation", "conversation")):
            logged += _call(name, failed, getattr(state, attr, None), "forget_today")
        logged += _attempt("transcript", failed, history.forget_today)
    projects, proposed = getattr(state, "projects", None), getattr(state, "proposed_tasks", None)
    result["undated"] = [name for name, found in (("projects", projects and projects.tracked()),
                                                  ("suggested tasks", proposed and proposed.list())) if found]
    return removed, logged


def forget_habits(state, result: dict | None = None) -> None:
    with purging(state, result):
        state.memory.forget_all()
