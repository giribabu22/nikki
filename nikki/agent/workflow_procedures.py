"""OpenAdapt-inspired executable workflow procedures & replay validation (Phase E).

Stores structured, reviewed procedures (`ExecutableStep` sequences with semantic
UI descriptors, preconditions, postconditions, and verification metadata) while
reusing Nikki's existing `workflow_store` secret guards. Never alters `nikki.db`
schemas and never replays stale coordinates or unreviewed/secret recordings.
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Mapping, Optional, Sequence

from nikki.agent import visual_grounding, workflow_store

_BLOCKED_CLASSES = frozenset({"forbidden", "destructive"})
_IGNORED_NOISE_TOOLS = frozenset({"mouse_move", "hover", "noop"})
_COMMITTING_CLASSES = frozenset({"consequential", "system"})


@dataclass(frozen=True)
class ExecutableStep:
    id: str
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    expected_app: str = ""
    expected_role: str = ""
    expected_label: str = ""
    expected_bbox: Optional[tuple[int, int, int, int]] = None
    preconditions: tuple[str, ...] = ()
    postconditions: tuple[str, ...] = ()
    risk_class: str = "input"
    requires_approval: bool = False


@dataclass(frozen=True)
class WorkflowProcedure:
    id: str
    name: str
    app: str
    context_version: str
    steps: tuple[ExecutableStep, ...]
    preconditions: tuple[str, ...] = ()
    expected_result: str = ""
    verification: str = ""
    user_reviewed: bool = False
    failure_history: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReplayCheck:
    ok: bool
    status: str  # "ready", "unreviewed", "app_mismatch", "missing_permission", "secret_detected", "ui_drift", "missing_target", "empty"
    reason: str
    failing_step_id: str = ""
    needs_reauth: bool = False


def _safe_slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")[:48]
    return slug or f"proc-{uuid.uuid4().hex[:8]}"


def _coerce_bbox(raw: Any) -> Optional[tuple[int, int, int, int]]:
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    try:
        l, t, r, b = (int(v) for v in raw)
    except (TypeError, ValueError):
        return None
    return (l, t, r, b) if r > l and b > t else None


def compile_demonstration(
    name: str,
    app: str,
    raw_events: Sequence[Mapping[str, Any]],
    *,
    user_reviewed: bool = False,
    context_version: str = "",
    expected_result: str = "",
    verification: str = "",
) -> WorkflowProcedure:
    """Compile a user-reviewed demonstration trace into a reusable procedure.

    Refuses unreviewed, empty, secret-bearing, or destructive/forbidden traces.
    """
    if not user_reviewed:
        raise ValueError("Demonstration must be reviewed and approved by the user before saving.")
    clean_name = " ".join(str(name or "").split())[:80]
    clean_app = str(app or "").strip().lower()[:64]
    if not clean_name or not clean_app:
        raise ValueError("Procedure requires a non-empty name and target app.")
    if workflow_store.contains_secret(clean_name) or workflow_store.contains_secret(expected_result):
        raise ValueError("Procedure metadata appears to contain sensitive data.")

    compiled: list[ExecutableStep] = []
    for idx, ev in enumerate(raw_events or (), 1):
        if not isinstance(ev, Mapping):
            continue
        tool = str(ev.get("tool") or "").strip().lower()
        if not tool or tool in _IGNORED_NOISE_TOOLS:
            continue
        risk = str(ev.get("risk_class") or ev.get("class") or "input").strip().lower()
        if risk in _BLOCKED_CLASSES:
            raise ValueError(f"Step {idx} ({tool}) has blocked risk class '{risk}' and cannot be saved.")
        args = dict(ev.get("args") or {})
        if workflow_store.args_contain_secret(args):
            raise ValueError(f"Step {idx} ({tool}) contains secret-like data and cannot be saved.")
        label = str(ev.get("expected_label") or ev.get("label") or "").strip()[:120]
        if label and workflow_store.contains_secret(label):
            raise ValueError(f"Step {idx} ({tool}) label contains secret-like data.")
        pre = tuple(str(p).strip()[:100] for p in (ev.get("preconditions") or ()) if str(p).strip())
        post = tuple(str(p).strip()[:100] for p in (ev.get("postconditions") or ()) if str(p).strip())
        compiled.append(
            ExecutableStep(
                id=str(ev.get("id") or f"step_{len(compiled) + 1}"),
                tool=tool,
                args=args,
                expected_app=str(ev.get("expected_app") or clean_app).strip().lower()[:64],
                expected_role=str(ev.get("expected_role") or ev.get("role") or "").strip().lower()[:32],
                expected_label=label,
                expected_bbox=_coerce_bbox(ev.get("expected_bbox") or ev.get("bbox")),
                preconditions=pre,
                postconditions=post,
                risk_class=risk,
                requires_approval=bool(ev.get("requires_approval") or risk in _COMMITTING_CLASSES),
            )
        )

    if not compiled:
        raise ValueError("No valid executable steps remained after filtering.")

    return WorkflowProcedure(
        id=f"wp-{_safe_slug(clean_name)}-{uuid.uuid4().hex[:6]}",
        name=clean_name,
        app=clean_app,
        context_version=str(context_version or "").strip()[:32],
        steps=tuple(compiled),
        preconditions=(f"app:{clean_app}",),
        expected_result=str(expected_result or "").strip()[:160],
        verification=str(verification or "").strip()[:160],
        user_reviewed=True,
    )


def validate_procedure_for_replay(
    procedure: WorkflowProcedure,
    *,
    active_app: str,
    live_screen: Optional[visual_grounding.ScreenRepresentation] = None,
    granted_permissions: Sequence[str] = (),
    required_permission: str = "win_control",
    max_drift_px: float = visual_grounding.DEFAULT_MAX_DRIFT_PX,
) -> ReplayCheck:
    """Validate app identity, review flag, permissions, secrets, and live UI targets before replay."""
    if not procedure.user_reviewed:
        return ReplayCheck(False, "unreviewed", "Procedure has not been reviewed by the user.")
    if not procedure.steps:
        return ReplayCheck(False, "empty", "Procedure contains no steps.")
    if required_permission and required_permission not in set(granted_permissions):
        return ReplayCheck(False, "missing_permission", f"Missing required permission '{required_permission}'.")
    cur_app = str(active_app or "").strip().lower()
    if cur_app != procedure.app:
        return ReplayCheck(
            False,
            "app_mismatch",
            f"Expected active app '{procedure.app}', got '{cur_app or 'none'}'.",
        )

    needs_reauth = False
    for step in procedure.steps:
        if workflow_store.args_contain_secret(step.args):
            return ReplayCheck(False, "secret_detected", f"Step '{step.id}' contains secret-like data.", step.id)
        if step.requires_approval:
            needs_reauth = True
        if live_screen is not None and step.expected_label and step.expected_bbox is not None:
            expected_elem = visual_grounding.VisualElement(
                id=step.id,
                source="uia",
                role=step.expected_role or "ctrl",
                label=step.expected_label,
                bbox=step.expected_bbox,
            )
            reloc = visual_grounding.verify_or_relocate_target(
                expected_elem, live_screen, max_drift_px=max_drift_px
            )
            if reloc.status in ("missing", "ambiguous", "protected"):
                return ReplayCheck(
                    False,
                    "missing_target" if reloc.status == "missing" else "ui_drift",
                    f"Step '{step.id}': {reloc.reason}",
                    step.id,
                    needs_reauth=False,
                )
            if reloc.needs_reauth:
                needs_reauth = True

    return ReplayCheck(True, "ready", "Procedure validated for replay.", needs_reauth=needs_reauth)


def serialize_procedure(procedure: WorkflowProcedure) -> str:
    return json.dumps(asdict(procedure), ensure_ascii=True, separators=(",", ":"))


def deserialize_procedure(payload: str) -> WorkflowProcedure:
    raw = json.loads(payload)
    steps = tuple(
        ExecutableStep(
            id=str(s["id"]),
            tool=str(s["tool"]),
            args=dict(s.get("args") or {}),
            expected_app=str(s.get("expected_app") or ""),
            expected_role=str(s.get("expected_role") or ""),
            expected_label=str(s.get("expected_label") or ""),
            expected_bbox=_coerce_bbox(s.get("expected_bbox")),
            preconditions=tuple(s.get("preconditions") or ()),
            postconditions=tuple(s.get("postconditions") or ()),
            risk_class=str(s.get("risk_class") or "input"),
            requires_approval=bool(s.get("requires_approval", False)),
        )
        for s in (raw.get("steps") or ())
    )
    return WorkflowProcedure(
        id=str(raw["id"]),
        name=str(raw["name"]),
        app=str(raw["app"]),
        context_version=str(raw.get("context_version") or ""),
        steps=steps,
        preconditions=tuple(raw.get("preconditions") or ()),
        expected_result=str(raw.get("expected_result") or ""),
        verification=str(raw.get("verification") or ""),
        user_reviewed=bool(raw.get("user_reviewed", False)),
        failure_history=tuple(raw.get("failure_history") or ()),
    )
