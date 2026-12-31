"""Saved multi-step agent workflows (Phase 4C / B5) persisted in data/nikki.db.

Verified `PlanStep` sequences can be saved under a name + goal template +
optional trigger phrase, matched against new goals, replayed into fresh
`PlanStep` lists, and tracked across executions via `workflow_runs`.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Optional

from nikki.agent.schemas import PlanStep
from nikki.core.db import Database, ensure_workflow_schema
from nikki.core.db import shared as shared_database

_PLACEHOLDER_RE = re.compile(r"\{[^{}]+\}|<[^<>]+>")
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset({
    "a", "an", "and", "at", "by", "for", "from", "in", "into", "is", "it",
    "me", "my", "of", "on", "or", "please", "the", "to", "with",
})
_SUCCESS_STATUSES = frozenset({"completed", "succeeded", "success", "verified", "ok"})
_FAILURE_STATUSES = frozenset({"failed", "error", "aborted"})
_EXTRA_SECRET_RE = re.compile(
    r"(?:\b(?:api[_ -]?key|bearer|private[_ -]?key|access[_ -]?key|auth[_ -]?token|passwd|passcode|password)\b"
    r"|\b(?:sk|pk|ghp|gho|glpat|xoxb|xoxp|xoxa)[-_][A-Za-z0-9_-]{12,}"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\bAIza[0-9A-Za-z_-]{20,}\b"
    r"|(?<!\d)(?:\d[ -]?){13,19}(?!\d))",
    re.IGNORECASE,
)


def contains_secret(text: Any) -> bool:
    """Return True if text appears to contain credentials, tokens, or card numbers."""
    raw = str(text or "")
    if not raw.strip():
        return False
    if _EXTRA_SECRET_RE.search(raw):
        return True
    try:
        from nikki.agent.approvals import _SECRET_WORDS

        return bool(_SECRET_WORDS.search(raw))
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.workflow_store:51", _nikki_exc)
        return False


def args_contain_secret(args: Mapping[str, Any] | None) -> bool:
    """Return True if any key or string value in tool args looks secret-bearing."""
    if not isinstance(args, Mapping):
        return False
    for k, v in args.items():
        if contains_secret(k):
            return True
        if isinstance(v, str) and contains_secret(v):
            return True
        if isinstance(v, Mapping) and args_contain_secret(v):
            return True
        if isinstance(v, (list, tuple)):
            for item in v:
                if isinstance(item, str) and contains_secret(item):
                    return True
                if isinstance(item, Mapping) and args_contain_secret(item):
                    return True
    return False


def is_safe_to_store(
    goal: str,
    steps: Sequence[PlanStep | Mapping[str, Any]],
    *,
    executed_steps: Sequence[Mapping[str, Any]] = (),
) -> bool:
    """Gate auto-recording so secrets and failed/unverified templates are never persisted."""
    if not str(goal or "").strip() or contains_secret(goal):
        return False
    if not steps:
        return False
    for step in steps:
        brief = step.brief if isinstance(step, PlanStep) else str(step.get("brief") or "")
        if not brief.strip() or contains_secret(brief):
            return False
    for rec in executed_steps:
        if not isinstance(rec, Mapping):
            continue
        cls = str(rec.get("class") or "").lower()
        if cls in {"forbidden", "destructive"}:
            return False
        if contains_secret(rec.get("brief") or "") or contains_secret(rec.get("summary") or ""):
            return False
    return True


def _normalize_step(step: PlanStep | Mapping[str, Any], index: int) -> dict[str, Any]:
    if isinstance(step, PlanStep):
        step_id = step.id or f"step_{index}"
        brief = step.brief
        adapter = step.adapter
    elif isinstance(step, Mapping):
        step_id = str(step.get("id") or f"step_{index}")
        brief = str(step.get("brief") or "").strip()
        adapter = str(step.get("adapter") or "windows").strip()
    else:
        raise TypeError(f"Expected PlanStep or mapping, got {type(step).__name__}")
    if not brief:
        raise ValueError(f"Workflow step {index} must have a non-empty brief")
    return {"id": step_id, "brief": brief, "adapter": adapter}


def _to_plan_steps(raw_steps: Sequence[Mapping[str, Any]]) -> list[PlanStep]:
    return [
        PlanStep(
            id=str(item.get("id") or f"step_{idx}"),
            brief=str(item["brief"]),
            adapter=item.get("adapter", "windows"),  # type: ignore[arg-type]
            status="pending",
            attempts=0,
            error="",
        )
        for idx, item in enumerate(raw_steps, start=1)
    ]


def _tokens(text: str) -> set[str]:
    cleaned = _PLACEHOLDER_RE.sub(" ", text.lower())
    return {t for t in _TOKEN_RE.findall(cleaned) if len(t) >= 2 and t not in _STOPWORDS}


def _row_to_workflow(row: dict) -> dict[str, Any]:
    raw_steps = json.loads(row["steps_json"]) if row.get("steps_json") else []
    tags = json.loads(row["tags_json"]) if row.get("tags_json") else []
    plan_steps = _to_plan_steps(raw_steps)
    return {
        "id": row["id"],
        "name": row["name"],
        "goal_template": row["goal_template"],
        "steps": [
            {
                "id": s.id,
                "brief": s.brief,
                "adapter": s.adapter,
                "status": s.status,
                "attempts": s.attempts,
                "error": s.error,
            }
            for s in plan_steps
        ],
        "plan_steps": plan_steps,
        "trigger": row["trigger_phrase"] or "",
        "tags": list(tags),
        "enabled": bool(row["enabled"]),
        "success_count": int(row["success_count"]),
        "failure_count": int(row["failure_count"]),
        "last_run_at": float(row["last_run_at"]) if row["last_run_at"] is not None else None,
        "created_at": float(row["created_at"]),
        "updated_at": float(row["updated_at"]),
    }


def _row_to_run(row: dict) -> dict[str, Any]:
    return {
        "id": row["id"],
        "workflow_id": row["workflow_id"],
        "task_id": row["task_id"],
        "status": row["status"],
        "verdict": row["verdict"],
        "detail": row["detail"],
        "started_at": float(row["started_at"]),
        "completed_at": float(row["completed_at"]) if row["completed_at"] is not None else None,
    }


class WorkflowStore:
    """SQLite-backed store for reusable multi-step `PlanStep` workflows."""

    def __init__(
        self,
        db: Optional[Database] = None,
        path: Optional[Path | str] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if db is not None:
            self.db, self._owns_db = db, False
        elif path is not None:
            self.db, self._owns_db = Database(Path(path)), True
        else:
            self.db, self._owns_db = shared_database(), False
        self._clock = clock
        ensure_workflow_schema(self.db)

    def close(self) -> None:
        if self._owns_db:
            self.db.close()

    def _now(self) -> float:
        return float(self._clock())

    def save_workflow(
        self,
        name: str,
        goal_template: str,
        steps: Sequence[PlanStep | Mapping[str, Any]],
        *,
        trigger: str = "",
        tags: Sequence[str] = (),
        enabled: bool = True,
        workflow_id: Optional[str] = None,
    ) -> dict[str, Any]:
        clean_name = name.strip()
        clean_goal = goal_template.strip()
        if not clean_name:
            raise ValueError("Workflow name must not be empty")
        if not clean_goal:
            raise ValueError("Workflow goal_template must not be empty")
        normalized_steps = [_normalize_step(s, i) for i, s in enumerate(steps, start=1)]
        if not normalized_steps:
            raise ValueError("Workflow must contain at least one PlanStep")
        steps_json = json.dumps(normalized_steps, ensure_ascii=False)
        tags_json = json.dumps([str(t).strip() for t in tags if str(t).strip()], ensure_ascii=False)
        clean_trigger = (trigger or "").strip()
        now = self._now()

        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT id FROM workflows WHERE name = ? OR id = ?",
                (clean_name, workflow_id or ""),
            ).fetchone()
            if existing is not None:
                wf_id = existing["id"]
                conn.execute(
                    "UPDATE workflows SET name = ?, goal_template = ?, steps_json = ?, "
                    "trigger_phrase = ?, tags_json = ?, enabled = ?, updated_at = ? WHERE id = ?",
                    (
                        clean_name,
                        clean_goal,
                        steps_json,
                        clean_trigger,
                        tags_json,
                        1 if enabled else 0,
                        now,
                        wf_id,
                    ),
                )
            else:
                wf_id = workflow_id or uuid.uuid4().hex
                conn.execute(
                    "INSERT INTO workflows "
                    "(id, name, goal_template, steps_json, trigger_phrase, tags_json, enabled, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        wf_id,
                        clean_name,
                        clean_goal,
                        steps_json,
                        clean_trigger,
                        tags_json,
                        1 if enabled else 0,
                        now,
                        now,
                    ),
                )
        wf = self.get_workflow(wf_id)
        assert wf is not None
        return wf

    def get_workflow(self, identifier: str) -> Optional[dict[str, Any]]:
        row = self.db.one(
            "SELECT * FROM workflows WHERE id = ? OR name = ? LIMIT 1",
            (identifier, identifier),
        )
        return _row_to_workflow(row) if row is not None else None

    def list_workflows(self, *, enabled_only: bool = False, limit: int = 100) -> list[dict[str, Any]]:
        if enabled_only:
            rows = self.db.query(
                "SELECT * FROM workflows WHERE enabled = 1 ORDER BY success_count DESC, updated_at DESC LIMIT ?",
                (int(limit),),
            )
        else:
            rows = self.db.query(
                "SELECT * FROM workflows ORDER BY success_count DESC, updated_at DESC LIMIT ?",
                (int(limit),),
            )
        results: list[dict[str, Any]] = []
        for r in rows:
            try:
                results.append(_row_to_workflow(r))
            except (ValueError, TypeError, KeyError):
                continue
        return results

    def replay_steps(self, identifier: str) -> list[PlanStep]:
        wf = self.get_workflow(identifier)
        if wf is None:
            raise KeyError(f"Unknown workflow: {identifier}")
        return _to_plan_steps(wf["steps"])

    def find_matching_workflow(
        self,
        goal: str,
        *,
        min_score: float = 0.4,
        enabled_only: bool = True,
        require_reliable: bool = False,
    ) -> Optional[dict[str, Any]]:
        goal_norm = " ".join((goal or "").strip().lower().split())
        if not goal_norm:
            return None
        goal_tokens = _tokens(goal_norm)
        best: tuple[float, int, dict[str, Any]] | None = None

        for wf in self.list_workflows(enabled_only=enabled_only, limit=500):
            if require_reliable and wf["failure_count"] > wf["success_count"]:
                continue
            if not wf["steps"]:
                continue
            trigger = " ".join(wf["trigger"].lower().split())
            name = " ".join(wf["name"].lower().split())
            template_plain = " ".join(_PLACEHOLDER_RE.sub(" ", wf["goal_template"].lower()).split())

            if goal_norm in (trigger, name, template_plain):
                score = 1.0
            elif trigger and trigger in goal_norm:
                score = 0.9
            else:
                tmpl_matched = False
                if _PLACEHOLDER_RE.search(wf["goal_template"]) or _PLACEHOLDER_RE.search(wf["trigger"]):
                    try:
                        from nikki.agent.workflow_procedures import extract_template_params

                        if (
                            "{" in wf["goal_template"]
                            and extract_template_params(wf["goal_template"], goal) is not None
                        ) or (
                            "{" in wf["trigger"]
                            and extract_template_params(wf["trigger"], goal) is not None
                        ):
                            tmpl_matched = True
                    except Exception:
                        tmpl_matched = False
                if tmpl_matched:
                    score = 0.95
                else:
                    wf_tokens = _tokens(wf["goal_template"]) | _tokens(wf["trigger"]) | _tokens(wf["name"])
                    if not wf_tokens or not goal_tokens:
                        score = 0.0
                    else:
                        overlap = len(wf_tokens & goal_tokens)
                        if overlap == 0:
                            score = 0.0
                        else:
                            template_cov = overlap / len(wf_tokens)
                            goal_cov = overlap / len(goal_tokens)
                            score = 0.65 * template_cov + 0.35 * goal_cov
            if score < min_score:
                continue
            reliability = wf["success_count"] - wf["failure_count"]
            if best is None or (score, reliability) > (best[0], best[1]):
                best = (score, reliability, wf)

        return best[2] if best is not None else None

    def record_run(
        self,
        workflow_id: str,
        status: str,
        *,
        task_id: Optional[str] = None,
        verdict: Optional[str] = None,
        detail: Optional[str] = None,
        started_at: Optional[float] = None,
        completed_at: Optional[float] = None,
    ) -> dict[str, Any]:
        wf = self.get_workflow(workflow_id)
        if wf is None:
            raise KeyError(f"Unknown workflow: {workflow_id}")
        now = self._now()
        started = float(started_at) if started_at is not None else now
        finished = float(completed_at) if completed_at is not None else now
        run_id = uuid.uuid4().hex
        status_l = status.strip().lower()
        verdict_l = (verdict or "").strip().lower()
        is_success = status_l in _SUCCESS_STATUSES or verdict_l == "verified"
        is_failure = status_l in _FAILURE_STATUSES or verdict_l == "failed"

        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO workflow_runs "
                "(id, workflow_id, task_id, status, verdict, detail, started_at, completed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, wf["id"], task_id, status, verdict, detail, started, finished),
            )
            conn.execute(
                "UPDATE workflows SET "
                "success_count = success_count + ?, "
                "failure_count = failure_count + ?, "
                "last_run_at = ?, updated_at = ? WHERE id = ?",
                (1 if is_success else 0, 1 if is_failure else 0, finished, now, wf["id"]),
            )
        row = self.db.one("SELECT * FROM workflow_runs WHERE id = ?", (run_id,))
        assert row is not None
        return _row_to_run(row)

    def list_runs(self, workflow_id: str, limit: int = 20) -> list[dict[str, Any]]:
        wf = self.get_workflow(workflow_id)
        target_id = wf["id"] if wf is not None else workflow_id
        rows = self.db.query(
            "SELECT * FROM workflow_runs WHERE workflow_id = ? ORDER BY started_at DESC, rowid DESC LIMIT ?",
            (target_id, int(limit)),
        )
        return [_row_to_run(r) for r in rows]

    def forget(self, term: Optional[str] = None, since: Optional[float] = None) -> int:
        needle = None if term is None else term.strip().lower()
        if needle == "":
            return 0
        gone = []
        for row in self.db.query("SELECT * FROM workflows"):
            if since is not None and float(row["created_at"] or 0.0) < since:
                continue
            if needle is not None:
                runs = self.db.query("SELECT detail FROM workflow_runs WHERE workflow_id = ?", (row["id"],))
                saved = [json.loads(row[c] or "[]") for c in ("steps_json", "tags_json")]
                text = [row["name"], row["goal_template"], row["trigger_phrase"], *saved, *(r["detail"] for r in runs)]
                if needle not in " ".join(str(part) for part in text if part).lower():
                    continue
            gone.append(row["id"])
        with self.db.transaction() as conn:
            for workflow_id in gone:
                conn.execute("DELETE FROM workflow_runs WHERE workflow_id = ?", (workflow_id,))
                conn.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))
        return len(gone)

    def delete_workflow(self, identifier: str) -> bool:
        with self.db.transaction() as conn:
            cur = conn.execute(
                "DELETE FROM workflows WHERE id = ? OR name = ?",
                (identifier, identifier),
            )
            return cur.rowcount > 0

    def save_procedure(
        self,
        procedure: Any,
        *,
        goal_template: str = "",
        trigger: str = "",
        tags: Sequence[str] = (),
        enabled: bool = True,
    ) -> dict[str, Any]:
        """Persist a user-reviewed `WorkflowProcedure` in the existing `workflows` table (zero migration)."""
        from dataclasses import asdict
        from nikki.agent.workflow_procedures import WorkflowProcedure

        if not isinstance(procedure, WorkflowProcedure):
            raise TypeError(f"Expected WorkflowProcedure, got {type(procedure).__name__}")
        if not procedure.user_reviewed:
            raise ValueError("Only user-reviewed procedures can be persisted.")
        if not procedure.steps:
            raise ValueError("Procedure must contain at least one step.")
        if contains_secret(procedure.name) or contains_secret(procedure.expected_result) or contains_secret(goal_template):
            raise ValueError("Procedure metadata contains secret-like data.")

        step_rows: list[dict[str, Any]] = []
        for s in procedure.steps:
            if args_contain_secret(s.args) or contains_secret(s.expected_label):
                raise ValueError(f"Step '{s.id}' contains secret-like data.")
            if str(s.risk_class or "").lower() in {"forbidden", "destructive"}:
                raise ValueError(f"Step '{s.id}' has blocked risk class '{s.risk_class}'.")
            if s.tool.startswith("mybrowser_"):
                adapter = "user_browser"
            elif s.tool.startswith("browser_"):
                adapter = "browser"
            elif s.tool.startswith(("file_", "read_file", "write_file", "move_file", "copy_file", "list_dir")):
                adapter = "files"
            else:
                adapter = "windows"
            step_rows.append({
                "id": s.id,
                "brief": f"{s.tool}: {s.expected_label or s.expected_app or procedure.app}",
                "adapter": adapter,
                "exec": asdict(s),
            })

        all_tags = list(dict.fromkeys(["procedure_v2", f"app:{procedure.app}", *(str(t).strip() for t in tags if str(t).strip())]))
        steps_json = json.dumps(step_rows, ensure_ascii=False)
        tags_json = json.dumps(all_tags, ensure_ascii=False)
        stored_goal = (goal_template or procedure.expected_result or procedure.name).strip()
        now = self._now()
        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT id FROM workflows WHERE name = ? OR id = ?",
                (procedure.name, procedure.id),
            ).fetchone()
            if existing is not None:
                wf_id = existing["id"]
                conn.execute(
                    "UPDATE workflows SET name = ?, goal_template = ?, steps_json = ?, "
                    "trigger_phrase = ?, tags_json = ?, enabled = ?, updated_at = ? WHERE id = ?",
                    (procedure.name, stored_goal, steps_json,
                     (trigger or stored_goal).strip(), tags_json, 1 if enabled else 0, now, wf_id),
                )
            else:
                wf_id = procedure.id
                conn.execute(
                    "INSERT INTO workflows "
                    "(id, name, goal_template, steps_json, trigger_phrase, tags_json, enabled, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (wf_id, procedure.name, stored_goal, steps_json,
                     (trigger or stored_goal).strip(), tags_json, 1 if enabled else 0, now, now),
                )
        res = self.get_workflow(wf_id)
        assert res is not None
        return res

    def get_procedure(self, identifier: str) -> Optional[Any]:
        """Load and reconstruct a persisted `WorkflowProcedure`, or None if absent/legacy."""
        from nikki.agent.workflow_procedures import ExecutableStep, WorkflowProcedure, _coerce_bbox

        row = self.db.one(
            "SELECT * FROM workflows WHERE id = ? OR name = ? LIMIT 1",
            (identifier, identifier),
        )
        if row is None:
            return None
        tags = json.loads(row["tags_json"]) if row.get("tags_json") else []
        if "procedure_v2" not in tags:
            return None
        raw_steps = json.loads(row["steps_json"]) if row.get("steps_json") else []
        exec_steps: list[ExecutableStep] = []
        app = ""
        for t in tags:
            if isinstance(t, str) and t.startswith("app:"):
                app = t[4:]
                break
        for item in raw_steps:
            payload = item.get("exec") if isinstance(item, Mapping) else None
            if not isinstance(payload, Mapping):
                continue
            step_app = str(payload.get("expected_app") or app)
            app = app or step_app
            exec_steps.append(
                ExecutableStep(
                    id=str(payload["id"]),
                    tool=str(payload["tool"]),
                    args=dict(payload.get("args") or {}),
                    expected_app=step_app,
                    expected_role=str(payload.get("expected_role") or ""),
                    expected_label=str(payload.get("expected_label") or ""),
                    expected_bbox=_coerce_bbox(payload.get("expected_bbox")),
                    preconditions=tuple(payload.get("preconditions") or ()),
                    postconditions=tuple(payload.get("postconditions") or ()),
                    risk_class=str(payload.get("risk_class") or "input"),
                    requires_approval=bool(payload.get("requires_approval", False)),
                )
            )
        if not exec_steps:
            return None
        return WorkflowProcedure(
            id=str(row["id"]),
            name=str(row["name"]),
            app=app,
            context_version="",
            steps=tuple(exec_steps),
            preconditions=(f"app:{app}",) if app else (),
            expected_result=str(row["goal_template"] or ""),
            user_reviewed=True,
        )

    def list_procedures(self, *, enabled_only: bool = False, limit: int = 100) -> list[Any]:
        rows = self.list_workflows(enabled_only=enabled_only, limit=limit)
        out: list[Any] = []
        for wf in rows:
            if "procedure_v2" in (wf.get("tags") or ()):
                proc = self.get_procedure(wf["id"])
                if proc is not None:
                    out.append(proc)
        return out


_shared: Optional[WorkflowStore] = None
_shared_lock = threading.Lock()


def shared() -> WorkflowStore:
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = WorkflowStore()
        return _shared


def reset_shared_for_tests(store: Optional[WorkflowStore] = None) -> None:
    global _shared
    with _shared_lock:
        _shared = store
