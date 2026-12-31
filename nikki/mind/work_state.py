"""Work-state continuity (R7): what was being worked on, what is done, what
is left, where it stopped and whether it is safe to go on.

It adds no task system of its own. Every work state is a row in
agent_tasks (nikki/agent/store.py): agent runs keep their plan_json and
action receipts, and work the user declares ("I'm working on X") is a row
with task_type 'work'. Steps, verified checkpoints and status history live
in checkpoint_json. Nothing here executes anything: resuming an agent run
goes through control.resume_task, which re-checks permissions and approvals.
"""
from __future__ import annotations

import functools
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from nikki.agent.schemas import IllegalTransition, TaskStatus, check_transition
from nikki.ai import memory_reconcile as mr

log = logging.getLogger(__name__)
_WRITE = threading.RLock()

WORK = "work"
KEEP_CHECKPOINTS = 20
KEEP_HISTORY = 30
MAX_STEPS = 20
STEP_DONE, STEP_PENDING, STEP_FAILED, STEP_ACTIVE, STEP_SKIPPED = "done", "pending", "failed", "in_progress", "skipped"
STEP_UNVERIFIED = "unverified"
LIVE = ("created", "planning", "running", "verifying", "waiting_approval", "waiting_user")
RECOVERED = ("interrupted", "recoverable")
UNCONFIRMED_EVENTS = ("executing", "requires_verification", "timed_out", "partially_succeeded")
_STATUS_WORDS = {
    "created": "not started", "planning": "being planned", "running": "in progress", "verifying": "being checked",
    "paused": "paused", "waiting_approval": "waiting for your OK", "waiting_user": "waiting for you",
    "interrupted": "interrupted", "recoverable": "ready to pick up", "failed": "stopped after a failure",
    "completed": "done", "cancelled": "cancelled",
}


@dataclass
class Step:
    id: str
    brief: str
    status: str = STEP_PENDING
    result: str = ""
    evidence: str = ""
    at: float = 0.0


@dataclass
class WorkState:
    task_id: str
    title: str
    request: str
    task_type: str
    status: str
    project: str = ""
    session_id: str = ""
    description: str = ""
    steps: list[Step] = field(default_factory=list)
    checkpoints: list[dict] = field(default_factory=list)
    history: list[dict] = field(default_factory=list)
    interrupted_reason: str = ""
    unconfirmed: list[str] = field(default_factory=list)
    open_approvals: int = 0
    created_at: float = 0.0
    updated_at: float = 0.0
    last_activity_at: float = 0.0
    current_step: str = ""
    last_url: str = ""

    @property
    def is_work(self) -> bool:
        return self.task_type == WORK

    @property
    def completed(self) -> list[Step]:
        return [s for s in self.steps if s.status == STEP_DONE]

    @property
    def pending(self) -> list[Step]:
        return [s for s in self.steps if s.status in (STEP_PENDING, STEP_ACTIVE)]

    @property
    def failed(self) -> list[Step]:
        return [s for s in self.steps if s.status == STEP_FAILED]

    @property
    def last_checkpoint(self) -> Optional[dict]:
        verified = [c for c in self.checkpoints if c.get("verified")]
        return verified[-1] if verified else None

    @property
    def last_success(self) -> str:
        cp = self.last_checkpoint
        if cp:
            return str(cp.get("step") or "")
        done = self.completed
        return done[-1].brief if done else ""

    @property
    def unverified(self) -> list[Step]:
        return [s for s in self.steps if s.status == STEP_UNVERIFIED]

    @property
    def next_step(self) -> str:
        failed, pending = self.failed, self.pending
        if failed and (self.is_work or not pending):
            return failed[-1].brief
        active = [s for s in pending if s.status == STEP_ACTIVE]
        return (active or pending)[0].brief if pending else ""

    @property
    def needs_confirmation(self) -> bool:
        return self.status in RECOVERED and not self.is_work

    @property
    def last_activity(self) -> float:
        return float(self.last_activity_at or self.updated_at or self.created_at or 0.0)


def _steps_from(raw: Any) -> list[Step]:
    out: list[Step] = []
    for i, item in enumerate(raw if isinstance(raw, list) else []):
        if isinstance(item, dict) and str(item.get("brief") or "").strip():
            status = str(item.get("status") or STEP_PENDING)
            out.append(Step(
                id=str(item.get("id") or f"s{i + 1}"), brief=str(item["brief"]).strip()[:160],
                status=status if status in (STEP_DONE, STEP_PENDING, STEP_FAILED, STEP_ACTIVE, STEP_SKIPPED,
                                            STEP_UNVERIFIED) else STEP_PENDING,
                result=str(item.get("result") or item.get("error") or "")[:200], evidence=str(item.get("evidence") or ""),
                at=float(item.get("at") or 0.0) if isinstance(item.get("at"), (int, float)) else 0.0,
            ))
    return out[:MAX_STEPS]


def _dicts(raw: Any, cap: int) -> list[dict]:
    return [dict(x) for x in raw if isinstance(x, dict)][-cap:] if isinstance(raw, list) else []


def from_row(store: Any, row: dict) -> WorkState:
    task_id = str(row.get("id") or "")
    try:
        checkpoint = store.load_checkpoint(task_id) if hasattr(store, "load_checkpoint") else {}
    except Exception:
        checkpoint = {}
    try:
        plan = row.get("plan") if isinstance(row.get("plan"), dict) else (store.load_plan(task_id) or {})
    except Exception:
        plan = {}
    task_type = str(row.get("task_type") or "")
    steps = _steps_from(checkpoint.get("steps")) if task_type == WORK else _steps_from(plan.get("plan_steps"))
    unconfirmed: list[str] = []
    approvals = 0
    if task_type != WORK and str(row.get("status") or "") in RECOVERED:
        try:
            unconfirmed = [
                str(e.get("tool_name") or "an action") for e in store.events(task_id)
                if str(e.get("status") or "") in UNCONFIRMED_EVENTS
            ]
        except Exception:
            unconfirmed = []
        try:
            approvals = sum(1 for a in store.approvals(task_id)
                            if a.get("decision") in ("pending", "approved") and not a.get("consumed_at"))
        except Exception:
            approvals = 0
    checkpoints = _dicts(checkpoint.get("checkpoints"), KEEP_CHECKPOINTS)
    if task_type != WORK:
        proven = {str(c.get("key") or "") for c in checkpoints if c.get("verified")}
        for s in steps:
            if s.status == STEP_DONE and s.id not in proven:
                s.status = STEP_UNVERIFIED
    request = str(row.get("user_request") or "").strip()
    return WorkState(
        task_id=task_id, title=str(checkpoint.get("title") or request)[:160], request=request, task_type=task_type,
        status=str(row.get("status") or ""), project=str(row.get("project") or ""),
        session_id=str(row.get("session_id") or ""), description=str(checkpoint.get("description") or "")[:500],
        steps=steps, checkpoints=checkpoints,
        history=_dicts(checkpoint.get("history"), KEEP_HISTORY),
        interrupted_reason=str(row.get("interrupted_reason") or ""), unconfirmed=unconfirmed, open_approvals=approvals,
        created_at=float(row.get("created_at") or 0.0), updated_at=float(row.get("updated_at") or 0.0),
        last_activity_at=float(row.get("last_activity_at") or 0.0),
        current_step=str(plan.get("current_step") or ""), last_url=str(plan.get("last_url") or ""),
    )


def _serialised(fn):
    @functools.wraps(fn)
    def run(store, *args, **kwargs):
        with _WRITE:
            if args and isinstance(args[0], WorkState):
                fresh = load(store, args[0].task_id)
                if fresh is not None:
                    args[0].__dict__.update(fresh.__dict__)
            return fn(store, *args, **kwargs)
    return run


def load(store: Any, task_id: str) -> Optional[WorkState]:
    try:
        row = store.get_task(task_id)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("mind.work_state:207", _nikki_exc)
        return None
    return from_row(store, row) if row else None


def _now(store: Any) -> float:
    try:
        return float(store._now())
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("mind.work_state:215", _nikki_exc)
        return time.time()


def _payload(ws: WorkState) -> dict:
    return {
        "title": ws.title, "description": ws.description,
        "steps": [s.__dict__.copy() for s in ws.steps] if ws.is_work else [],
        "checkpoints": ws.checkpoints[-KEEP_CHECKPOINTS:], "history": ws.history[-KEEP_HISTORY:],
    }


def _save(store: Any, ws: WorkState, **fields: Any) -> None:
    store.update_task(ws.task_id, checkpoint=_payload(ws), last_activity_at=_now(store), **fields)


@_serialised
def transition(store: Any, task_id: str, new: str, reason: str = "") -> WorkState:
    ws = load(store, task_id)
    if ws is None:
        raise KeyError(task_id)
    try:
        current, target = TaskStatus(ws.status), TaskStatus(new)
    except ValueError as exc:
        raise IllegalTransition(f"{ws.status} -> {new} is not a known status") from exc
    check_transition(current, target)
    ws.history.append({"at": _now(store), "from": ws.status, "to": new, "reason": reason[:120]})
    fields: dict[str, Any] = {"interrupted_reason": reason} if new == "interrupted" else {}
    if not store.swap_status(task_id, (ws.status,), new, checkpoint=_payload(ws), last_activity_at=_now(store), **fields):
        raise IllegalTransition(f"{ws.status} -> {new} lost a race; the task changed meanwhile")
    ws.status = new
    return ws


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip(" .,;:!?\"'")


def _norm(text: str) -> str:
    return mr.canon(_clean(text))


@_serialised
def start_work(store: Any, title: str, steps: Iterable[str] = (), *, project: str = "", session_id: str = "",
               description: str = "") -> tuple[WorkState, bool]:
    title = _clean(title)[:160]
    wanted = _norm(title)
    for row in _open_rows(store, 30):
        if str(row.get("task_type") or "") == WORK and _norm(str(row.get("user_request") or "")) == wanted \
                and str(row.get("project") or "") == project:
            ws = from_row(store, row)
            ws = add_steps(store, ws, steps)
            return to_running(store, ws, "you picked it up again"), False
    task_id = store.create_task(title, WORK, status="created")
    store.update_task(task_id, project=project or None, session_id=session_id or None)
    ws = load(store, task_id)
    ws.description = _clean(description)[:500]
    ws.steps = [Step(id=f"s{i + 1}", brief=_clean(s)[:160]) for i, s in enumerate(_unique(steps)[:MAX_STEPS])]
    _save(store, ws)
    transition(store, task_id, "planning", "started")
    ws = transition(store, task_id, "running", "steps known" if ws.steps else "working")
    return ws, True


def _unique(items: Iterable[str]) -> list[str]:
    seen, out = set(), []
    for item in items:
        key = _norm(item)
        if key and key not in seen:
            seen.add(key)
            out.append(_clean(item))
    return out


@_serialised
def add_steps(store: Any, ws: WorkState, steps: Iterable[str]) -> WorkState:
    have = {_norm(s.brief) for s in ws.steps}
    fresh = [s for s in _unique(steps) if _norm(s) not in have]
    if not fresh:
        return ws
    start = len(ws.steps)
    ws.steps.extend(Step(id=f"s{start + i + 1}", brief=s[:160]) for i, s in enumerate(fresh[:MAX_STEPS - start]))
    _save(store, ws)
    return ws


_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "last": -1, "1st": 1,
             "2nd": 2, "3rd": 3, "4th": 4, "5th": 5}


def find_step(ws: WorkState, query: str) -> Optional[Step]:
    raw = _norm(re.sub(r"^the\s+", "", str(query or ""), flags=re.I))
    named = [s for s in ws.steps if _norm(s.brief) == raw]
    if named:
        return named[0]
    q = _norm(re.sub(r"^(?:the\s+)?(?:step\s+)?", "", str(query or ""), flags=re.I))
    q = re.sub(r"\s+step$", "", q)
    if not q or not ws.steps:
        return None
    number = _ORDINALS.get(q) if q in _ORDINALS else (int(q) if q.isdigit() else None)
    if number is not None:
        if number == -1:
            return ws.steps[-1]
        return ws.steps[number - 1] if 0 < number <= len(ws.steps) else None
    exact = [s for s in ws.steps if _norm(s.brief) == q]
    if exact:
        return exact[0]
    words = set(q.split()) - _FILLER
    best, best_score = None, (0.0, 0.0)
    for s in ws.steps:
        have = set(_norm(s.brief).split()) - _FILLER
        if not have or not words:
            continue
        hits = overlap(words, have)
        score = (hits / len(words), hits / len(words | have))
        if score > best_score:
            best, best_score = s, score
    return best if best_score[0] >= 0.5 else None


_FILLER = frozenset({"the", "a", "an", "of", "for", "to", "and", "with", "on", "in", "our", "my", "existing"})


def checkpoint(store: Any, ws: WorkState, step: str, result: str = "", *, verified: bool, refs: Iterable[str] = (),
               step_id: str = "") -> bool:
    key = step_id or _norm(step)
    if any(c.get("key") == key and c.get("verified") == verified for c in ws.checkpoints):
        return False
    ws.checkpoints.append({
        "id": f"c{len(ws.checkpoints) + 1}-{int(_now(store))}", "key": key, "step": _clean(step)[:160],
        "result": _clean(result)[:200], "next": ws.next_step, "verified": bool(verified),
        "refs": [str(r)[:200] for r in refs][:5], "at": _now(store),
    })
    ws.checkpoints = ws.checkpoints[-KEEP_CHECKPOINTS:]
    return True


@_serialised
def complete_step(store: Any, ws: WorkState, query: str, *, evidence: str = "user", result: str = "") -> Optional[Step]:
    step = find_step(ws, query)
    if step is None:
        return None
    if step.status == STEP_DONE:
        return step
    step.status, step.evidence, step.at = STEP_DONE, evidence, _now(store)
    step.result = _clean(result)[:200]
    nxt = next((s for s in ws.steps if s.status == STEP_PENDING), None)
    if nxt is not None and not any(s.status == STEP_ACTIVE for s in ws.steps):
        nxt.status = STEP_ACTIVE
    checkpoint(store, ws, step.brief, result or f"confirmed by {evidence}", verified=True, step_id=step.id)
    _save(store, ws)
    return step


@_serialised
def fail_step(store: Any, ws: WorkState, query: str, error: str = "") -> Optional[Step]:
    step = find_step(ws, query)
    if step is None:
        return None
    step.status, step.result, step.at = STEP_FAILED, _clean(error)[:200], _now(store)
    checkpoint(store, ws, step.brief, f"failed: {error}" if error else "failed", verified=False, step_id=f"{step.id}:failed:{len(ws.checkpoints)}")
    _save(store, ws)
    return step


@_serialised
def to_running(store: Any, ws: WorkState, reason: str) -> WorkState:
    if ws.status == "running":
        return ws
    if ws.status == "interrupted":
        ws = transition(store, ws.task_id, "recoverable", reason)
    if ws.status == "created":
        ws = transition(store, ws.task_id, "planning", reason)
    return transition(store, ws.task_id, "running", reason)


@_serialised
def complete_task(store: Any, ws: WorkState, *, evidence: str) -> WorkState:
    if not evidence:
        raise ValueError("A task is only completed on evidence.")
    for s in ws.steps:
        if s.status in (STEP_PENDING, STEP_ACTIVE):
            s.status = STEP_SKIPPED
    _save(store, ws)
    ws = to_running(store, ws, "resumed to finish")
    ws = transition(store, ws.task_id, "completed", f"confirmed by {evidence}")
    store.update_task(ws.task_id, verdict="verified" if evidence == "verified" else "user_confirmed",
                      result_summary=f"Finished: {ws.title}")
    return ws


@_serialised
def checkpoint_plan(store: Any, task_id: str, plan_steps: Iterable[Any], last_verdict: str, page_url: str = "") -> int:
    if not task_id or not hasattr(store, "load_checkpoint"):
        return 0
    done = [s for s in plan_steps if getattr(s, "status", "") == "done"]
    if not done:
        return 0
    ws = load(store, task_id)
    if ws is None:
        return 0
    added = 0
    seen = {str(c.get("key") or "") for c in ws.checkpoints}
    for s in done:
        if str(getattr(s, "id", "")) in seen:
            continue
        if checkpoint(store, ws, getattr(s, "brief", ""), "step finished", verified=last_verdict == "verified",
                      refs=[page_url] if page_url else (), step_id=str(getattr(s, "id", ""))):
            added += 1
    if added:
        store.update_task(task_id, checkpoint=_payload(ws), last_activity_at=_now(store))
    return added


def tag(store: Any, task_id: str, *, project: str = "", session_id: str = "") -> None:
    if not task_id:
        return
    fields = {k: v for k, v in (("project", project), ("session_id", session_id)) if v}
    try:
        store.update_task(task_id, last_activity_at=_now(store), **fields)
    except Exception:
        log.debug("work-state tag failed", exc_info=True)


def _open_rows(store: Any, limit: int) -> list[dict]:
    if hasattr(store, "list_open_tasks"):
        return store.list_open_tasks(limit=limit)
    return [r for r in store.list_tasks(limit=limit) if str(r.get("status") or "") in LIVE + RECOVERED + ("paused",)]


@dataclass(frozen=True)
class Recovery:
    recovered: tuple[str, ...] = ()
    unconfirmed: tuple[str, ...] = ()
    approvals_voided: int = 0
    errors: int = 0


@_serialised
def reconcile_startup(store: Any, *, active_task_id: str = "", reason: str = "Nikki closed before it finished",
                      limit: int = 50) -> Recovery:
    recovered, unconfirmed, voided, errors = [], [], 0, 0
    try:
        rows = store.list_open_tasks(limit=limit, statuses=LIVE + ("interrupted",))
    except Exception:
        log.warning("work-state recovery could not read tasks", exc_info=True)
        return Recovery(errors=1)
    for row in rows:
        task_id = str(row.get("id") or "")
        if not task_id or task_id == active_task_id:
            continue
        try:
            status = str(row.get("status") or "")
            if status in LIVE:
                ws = from_row(store, row)
                why = "Nikki was closed while we were on it" if ws.is_work else reason
                if status == "waiting_approval":
                    why = f"{reason} while it was waiting for your OK"
                ws.history.append({"at": _now(store), "from": status, "to": "interrupted", "reason": why[:120]})
                if not store.swap_status(task_id, (status,), "interrupted", interrupted_reason=why,
                                         checkpoint=_payload(ws)):
                    continue
            voided += store.void_open_approvals(task_id) if hasattr(store, "void_open_approvals") else 0
            ws = load(store, task_id)
            if ws is None:
                continue
            if ws.unconfirmed:
                unconfirmed.append(task_id)
                continue
            transition(store, task_id, "recoverable", "no action was left half-done")
            recovered.append(task_id)
        except Exception:
            errors += 1
            log.warning("work-state recovery failed for one task", exc_info=True)
    return Recovery(tuple(recovered), tuple(unconfirmed), voided, errors)


@_serialised
def accept_unconfirmed(store: Any, task_id: str) -> Optional[WorkState]:
    ws = load(store, task_id)
    if ws is None or ws.status != "interrupted":
        return ws
    if hasattr(store, "events") and hasattr(store, "review_event"):
        from nikki.agent.store import DESKTOP_EFFECTS

        for event in store.events(task_id) or ():
            if (
                str(event.get("tool_name") or "") in DESKTOP_EFFECTS
                and str(event.get("status") or "") in UNCONFIRMED_EVENTS
            ):
                store.review_event(str(event.get("id") or ""), "user confirmed safe to resume")
    return transition(store, task_id, "recoverable", "you confirmed it is safe to go on")


@_serialised
def resume_work(store: Any, task_id: str) -> tuple[bool, str]:
    ws = load(store, task_id)
    if ws is None:
        return False, "I couldn't find that task any more."
    if ws.status in ("completed", "cancelled"):
        return False, f"'{ws.title}' is already {_STATUS_WORDS[ws.status]}."
    try:
        ws = to_running(store, ws, "picked up again")
    except IllegalTransition as exc:
        return False, f"I can't pick that up right now ({exc})."
    return True, "Picking up " + describe(ws, brief=True)


@_serialised
def set_active_step(store: Any, ws: WorkState, query: str) -> Optional[Step]:
    step = find_step(ws, query)
    if step is None or step.status != STEP_PENDING:
        return step
    for s in ws.steps:
        if s.status == STEP_ACTIVE:
            s.status = STEP_PENDING
    step.status = STEP_ACTIVE
    _save(store, ws)
    return step


@_serialised
def pause(store: Any, ws: WorkState, reason: str = "you paused it") -> WorkState:
    if ws.status == "paused":
        return ws
    if ws.status in RECOVERED:
        if ws.status == "interrupted":
            transition(store, ws.task_id, "recoverable", reason)
        return transition(store, ws.task_id, "paused", reason)
    return transition(store, ws.task_id, "paused", reason)


@_serialised
def cancel(store: Any, ws: WorkState, reason: str = "you cancelled it") -> WorkState:
    return transition(store, ws.task_id, "cancelled", reason)


def store_for(state: Any = None) -> Any:
    found = getattr(state, "agent_store", None)
    if found is not None:
        return found
    try:
        from nikki.agent import task_runner

        runner = task_runner.peek()
        if runner is not None and getattr(runner, "store", None) is not None:
            return runner.store
        from nikki.agent import store as agent_store

        return agent_store.shared()
    except Exception:
        log.warning("work-state store unavailable", exc_info=True)
        return None


def is_confirm_question(text: str) -> bool:
    return str(text or "").endswith(("Should I continue it?", "Should I continue from the step after it?"))


def session_of(state: Any) -> str:
    threads = getattr(state, "threads", None)
    return str(getattr(threads, "_session_id", "") or "")


def project_of(state: Any, text: str) -> str:
    known: set[str] = set()
    try:
        from nikki.ai import preferences

        known = set(preferences.project_names(state))
    except Exception:
        known = set()
    m = re.search(r"\b(?:the\s+)?([\w.#+-]{2,30})\s+project\b", str(text or ""), re.I)
    if m and m.group(1).lower() not in ("this", "that", "the", "my", "our", "a", "new", "same", "current"):
        known.add(m.group(1).lower())
    if not known:
        return ""
    try:
        from nikki.ai import preferences

        return preferences.detect_project(text, known)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("mind.work_state:587", _nikki_exc)
        return ""


def candidates(store: Any, *, query: str = "", project: str = "", session_id: str = "", only_work: bool = False,
               limit: int = 30) -> list[WorkState]:
    try:
        rows = _open_rows(store, limit)
    except Exception:
        log.warning("work-state lookup failed", exc_info=True)
        return []
    out = [from_row(store, r) for r in rows if r.get("id")]
    if only_work:
        out = [w for w in out if w.is_work]
    if project:
        p = mr.canon(project)
        out = [w for w in out if mr.canon(w.project) == p or (not w.project and p in mr.canon(w.request))]
    if query:
        q = set(_norm(query).split()) - _FILLER
        if q:
            scored = [(overlap(q, set(_norm(f"{w.title} {w.project}").split()) - _FILLER), w) for w in out]
            best = max((s for s, _ in scored), default=0)
            out = [w for s, w in scored if s == best and s > 0]
    out.sort(key=lambda w: w.last_activity, reverse=True)
    if session_id and len(out) > 1:
        same = [w for w in out if w.session_id == session_id]
        if len(same) == 1:
            return same
    return out


def overlap(wanted: set[str], have: set[str]) -> int:
    hits = 0
    for w in wanted:
        if w in have or (len(w) >= 5 and any(len(h) >= 5 and (h.startswith(w[:6]) or w.startswith(h[:6])) for h in have)):
            hits += 1
    return hits


def _join(items: list[str]) -> str:
    items = [i for i in items if i]
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + ", and " + items[-1]


def describe(ws: WorkState, *, brief: bool = False, now: Optional[float] = None) -> str:
    where = f" for {ws.project}" if ws.project and _norm(ws.project) not in _norm(ws.title) else ""
    parts = [f"'{ws.title}'{where}."]
    if not brief:
        parts[0] = f"You were working on '{ws.title}'{where}. It's {_STATUS_WORDS.get(ws.status, ws.status)}."
        if ws.last_activity:
            parts[0] = parts[0][:-1] + f", last touched {mr.describe_when(ws.last_activity, now)}."
    done = [s.brief for s in ws.completed]
    if done:
        parts.append("Done: " + _join(done[-4:]) + ".")
    elif ws.last_success:
        parts.append(f"The last confirmed step was {ws.last_success}.")
    failed = ws.failed
    if failed:
        what = failed[-1].brief[:1].upper() + failed[-1].brief[1:]
        parts.append(f"{what} failed" + (f" ({failed[-1].result})." if failed[-1].result else "."))
    pending = [s.brief for s in ws.pending]
    if pending and not brief:
        parts.append("Still to do: " + _join(pending[:4]) + ("." if len(pending) <= 4 else f", and {len(pending) - 4} more."))
    if ws.status in RECOVERED and ws.interrupted_reason:
        parts.append(f"It stopped because {ws.interrupted_reason[0].lower()}{ws.interrupted_reason[1:]}.")
    if ws.unconfirmed:
        parts.append(f"My last action, {ws.unconfirmed[-1].replace('_', ' ')}, never confirmed, so I don't know if it happened.")
    unverified = [s.brief for s in ws.unverified]
    if unverified:
        parts.append("Not confirmed: " + _join(unverified[-3:]) + ".")
    nxt = ws.next_step
    if nxt:
        parts.append(f"Next step: {nxt}.")
    elif not ws.steps and not ws.is_work and ws.current_step and ws.current_step not in ("finished", "starting"):
        parts.append(f"It stopped at {ws.current_step.replace('_', ' ')}.")
    elif ws.is_work and not ws.steps:
        parts.append("Tell me what's done or what the next step is and I'll keep track.")
    return " ".join(parts)


def describe_many(items: list[WorkState], now: Optional[float] = None) -> str:
    if not items:
        return "You don't have any unfinished work with me."
    lines = []
    for w in items[:5]:
        tail = f", next: {w.next_step}" if w.next_step else ""
        proj = f" ({w.project})" if w.project and _norm(w.project) not in _norm(w.title) else ""
        lines.append(f"{w.title}{proj}, {_STATUS_WORDS.get(w.status, w.status)}{tail}")
    more = f" And {len(items) - 5} more." if len(items) > 5 else ""
    return f"You have {len(items)} unfinished task{'s' if len(items) != 1 else ''}: " + "; ".join(lines) + "." + more


def confirm_question(ws: WorkState) -> str:
    base = describe(ws)
    if ws.unconfirmed:
        return base + " Check whether it went through. Should I continue from the step after it?"
    return base + " Should I continue it?"


def preference_note(state: Any, ws: WorkState) -> str:
    try:
        from nikki.ai import preferences

        found = preferences.for_state(state, f"{ws.title} {ws.project}".strip(), action=False)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("mind.work_state:693", _nikki_exc)
        return ""
    parts = [f"{c.label} {', '.join(c.values)}" for c in getattr(found, "choices", ()) if c.values][:3]
    return f" I'll keep your preferences in mind: {'; '.join(parts)}." if parts else ""


_LEAD = r"^(?:(?:ok(?:ay)?|so|now|alright|right|nikki|hey nikki|well)[, ]+)*"
_START_RE = re.compile(
    _LEAD + r"(?:(?:i'?m|i\s+am|we'?re|we\s+are)\s+(?:now\s+)?(?:working\s+on|starting\s+on|starting\s+work\s+on)\s+(?P<a>.+)"
    r"|let'?s\s+(?:start\s+(?:working\s+on\s+|on\s+)?|work\s+on\s+|begin\s+(?:working\s+on\s+)?|(?P<verb>implement|build|tackle|fix|refactor)\s+)(?P<b>.+)"
    r"|(?:start|create|open)\s+a\s+(?:new\s+)?(?:work\s+)?task\s+(?:to|for|called)\s+(?P<c>.+))$",
    re.I,
)
_STEPS_SPLIT = re.compile(r"\s*(?:;|,\s*(?:and\s+)?(?:then\s+)?|\s+and\s+then\s+|\s+then\s+)\s*", re.I)
_DONE_RE = re.compile(
    _LEAD + r"(?:(?:we(?:'ve|\s+have)?|i(?:'ve|\s+have)|we'?re\s+(?:all\s+)?)\s*(?:just\s+)?(?:finished|completed|wrapped\s+up|done)\s+(?:with\s+)?(?:the\s+)?(?P<a>.+?)"
    r"|(?:the\s+)?(?P<b>.+?)\s+step\s+is\s+(?:done|finished|complete(?:d)?)"
    r"|(?:step\s+)(?P<c>\w+)\s+is\s+(?:done|finished|complete(?:d)?)"
    r"|(?:mark|set)\s+(?:the\s+)?(?:step\s+(?P<d>.+?)|(?P<e>.+?)\s+step)\s+(?:as\s+)?(?:done|finished|complete)"
    r"|(?:the\s+)?(?P<task>.+?)\s+(?:task|work)\s+is\s+(?:done|finished|complete(?:d)?))\s*[.!]*$",
    re.I,
)
_FAILED_RE = re.compile(
    _LEAD + r"(?:(?:the\s+)?(?P<a>.+?)\s+step\s+(?:failed|didn'?t\s+work|broke)"
    r"|(?:we|i)\s+(?:failed|got\s+stuck)\s+(?:at|on)\s+(?:the\s+)?(?P<b>.+?))(?:\s*[:,-]\s*(?P<why>.+?))?\s*[.!]*$",
    re.I,
)
_PAUSE_RE = re.compile(
    _LEAD + r"(?:let'?s\s+(?:stop|pause|break)\s+(?:(?:here|there)(?:\s+for\s+(?:now|today|the\s+day))?|for\s+now|for\s+today|for\s+the\s+day)"
    r"|we'?ll\s+(?:continue|finish|pick\s+(?:it|this|that)\s+up)(?:\s+(?:with\s+)?(?:the\s+)?(?P<a>.+?))?\s+(?:later|tomorrow)"
    r"|(?:pause|park)\s+(?:the\s+|my\s+|our\s+)?(?P<b>[\w.#+' -]+?)\s+(?:work|task)(?:\s+for\s+now)?"
    r"|we\s+stopped\s+at\s+(?:the\s+)?(?P<step>.+?))\s*[.!]*$",
    re.I,
)
_CANCEL_RE = re.compile(
    _LEAD + r"(?:cancel|drop|abandon|forget\s+about)\s+(?:the\s+|my\s+|our\s+)(?P<what>[\w.#+' -]+?)\s+(?:work|task)\s*[.!]*$",
    re.I,
)
_STATUS_RE = re.compile(
    _LEAD + r"(?:(?P<where>where\s+were\s+we|where\s+did\s+we\s+(?:stop|leave\s+off)|what\s+was\s+i\s+(?:working\s+on|doing)"
    r"|what\s+were\s+we\s+(?:working\s+on|doing))"
    r"|(?P<remaining>what(?:'s|\s+is)\s+(?:left|remaining|still\s+pending)|what\s+remains|what\s+(?:else\s+)?(?:do\s+)?(?:we|i)\s+still\s+(?:have|need)\s+to\s+do)"
    r"|(?P<list>(?:show|list|tell\s+me)\s+(?:me\s+)?(?:my|our|all\s+(?:my\s+)?)\s*(?:pending|unfinished|open|ongoing)\s+(?:work|tasks)"
    r"|what\s+(?:work\s+)?is\s+(?:still\s+)?(?:pending|unfinished))"
    r"|(?P<happened>what\s+happened\s+(?:to|with)\s+(?:the\s+|my\s+|our\s+|that\s+)?(?:previous\s+|last\s+|earlier\s+)?(?P<topic>[\w.#+' -]+?)))"
    r"(?:\s+(?:on|for|in|with)\s+(?:the\s+)?(?P<scope>[\w.#+' -]+?))?\s*[?.!]*$",
    re.I,
)
_CONTINUE_RE = re.compile(
    _LEAD + r"(?:(?:let'?s\s+)?(?:continue|carry\s+on|resume)\s+(?:from\s+)?where\s+(?:we|i|you)\s+(?P<how>stopped|left\s+off|paused|were)"
    r"|let'?s\s+(?:finish|wrap\s+up)\s+(?:this|it|that)(?:\s+(?:one|task|work))?"
    r"|(?:let'?s\s+)?continue\s+(?P<when>yesterday'?s|today'?s|this\s+morning'?s|last\s+night'?s)\s+(?:work|task)"
    r"|(?:let'?s\s+)?(?:start|continue|resume|carry\s+on)\s+from\s+where\s+(?:you|we|it)\s+(?P<fail>failed)"
    r"|(?:let'?s\s+)?continue\s+from\s+the\s+last\s+(?:completed|finished|confirmed)\s+step)\s*[.!]*$",
    re.I,
)
_BARE_CONTINUE = re.compile(r"^(?:(?:ok(?:ay)?|so|now|nikki)[, ]+)*(?:continue|carry on|let'?s continue)(?:[, ]+(?:nikki|please))*[.!]*$", re.I)
_NOT_WORK = re.compile(r"^(?:a\s+)?(?:plan|schedule|routine)\s+for\s+(?:today|tomorrow|the\s+day|my\s+day)\b", re.I)
_WEAK = frozenset({"it", "that", "this", "something", "stuff", "things", "work", "a task", "the task", "my", "our", "the"})


def parse_start(text: str) -> Optional[dict]:
    m = _START_RE.match(str(text or "").strip())
    if not m:
        return None
    raw = (m.group("a") or m.group("b") or m.group("c") or "").strip().rstrip(".!")
    steps: list[str] = []
    for marker in (r":\s*", r"\s+with\s+(?:the\s+)?steps?\s+", r"\.\s+steps?\s*:?\s*"):
        parts = re.split(marker, raw, maxsplit=1, flags=re.I)
        if len(parts) == 2 and parts[1].strip():
            raw = parts[0]
            steps = [s for s in _STEPS_SPLIT.split(parts[1]) if _clean(s)]
            break
    title = re.sub(r"^(?:the|my|our)\s+", "", _clean(raw), flags=re.I)
    if not title or title.lower() in _WEAK or len(title) < 3 or title.endswith("?") or _NOT_WORK.match(title):
        return None
    if m.group("verb"):
        title = f"{m.group('verb').lower()} {title}"
    return {"title": title, "steps": steps}


def parse_progress(text: str) -> Optional[dict]:
    s = str(text or "").strip()
    m = _FAILED_RE.match(s)
    if m:
        step = _clean(m.group("a") or m.group("b") or "")
        return {"kind": "failed", "step": step, "why": _clean(m.group("why") or "")} if step else None
    m = _DONE_RE.match(s)
    if not m:
        return None
    if m.group("task"):
        what = _clean(m.group("task"))
        return {"kind": "task_done", "task": "" if what.lower() in _WEAK else what}
    step = _clean(m.group("a") or m.group("b") or m.group("c") or m.group("d") or m.group("e") or "")
    if not step or step.lower() in _WEAK:
        return None
    tail = re.match(r"(?P<what>.+?)\s+(?:task|work)$", step, re.I)
    if tail and m.group("a"):
        return {"kind": "task_done", "task": _clean(tail.group("what"))}
    return {"kind": "done", "step": re.sub(r"\s+step$", "", step, flags=re.I)}


def parse_pause(text: str) -> Optional[dict]:
    m = _PAUSE_RE.match(str(text or "").strip())
    if not m:
        return None
    what = _clean(m.group("a") or m.group("b") or "")
    return {"what": "" if what.lower() in _WEAK else what, "step": _clean(m.group("step") or "")}


def parse_cancel(text: str) -> Optional[dict]:
    m = _CANCEL_RE.match(str(text or "").strip())
    if not m:
        return None
    what = _clean(m.group("what"))
    if not what or what.lower() in _WEAK or what.lower() in ("web", "agent", "browser", "current", "this", "that"):
        return None
    return {"what": what}


def parse_status(text: str) -> Optional[dict]:
    m = _STATUS_RE.match(str(text or "").strip())
    if not m:
        return None
    mode = next(k for k in ("where", "remaining", "list", "happened") if m.group(k))
    scope = _clean(m.group("scope") or "")
    topic = _clean(m.group("topic") or "")
    if mode == "happened" and topic.lower() in ("you", "me", "it", "that", "this", "them"):
        return None
    return {"mode": mode, "scope": "" if scope.lower() in _WEAK else scope, "topic": topic}


def parse_continue(text: str) -> Optional[dict]:
    s = str(text or "").strip()
    m = _CONTINUE_RE.match(s)
    if m:
        when = (m.group("when") or "").lower().replace("'s", "").replace("’s", "")
        when = {"yesterday": "yesterday", "today": "today", "this morning": "today", "last night": "yesterday"}.get(when, "")
        return {"when": when, "failed": bool(m.group("fail")), "bare": False}
    if _BARE_CONTINUE.match(s):
        return {"when": "", "failed": False, "bare": True}
    return None
