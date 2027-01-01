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


VOLATILE_ARG_KEYS = frozenset({
    "hwnd",
    "expected_hwnd",
    "pid",
    "expected_pid",
    "element_id",
    "step",
    "timestamp",
    "ts",
})
_QUOTED_VALUE_RE = re.compile(r'"([^"\r\n]{2,120})"|\'([^\'\r\n]{2,120})\'')
_PARAM_TOKEN_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def sanitize_args_for_recording(args: Mapping[str, Any] | None) -> dict[str, Any]:
    """Drop volatile window/element handles so recorded procedures stay portable."""
    if not isinstance(args, Mapping):
        return {}
    clean: dict[str, Any] = {}
    for k, v in args.items():
        if str(k) in VOLATILE_ARG_KEYS:
            continue
        if isinstance(v, Mapping):
            clean[str(k)] = sanitize_args_for_recording(v)
        elif isinstance(v, list):
            clean[str(k)] = [sanitize_args_for_recording(i) if isinstance(i, Mapping) else i for i in v]
        elif isinstance(v, tuple):
            clean[str(k)] = [sanitize_args_for_recording(i) if isinstance(i, Mapping) else i for i in v]
        else:
            clean[str(k)] = v
    return clean


def _replace_literal(value: Any, replacements: Sequence[tuple[str, str]]) -> Any:
    if isinstance(value, str):
        for literal, placeholder in replacements:
            if value == literal:
                return placeholder
        return value
    if isinstance(value, Mapping):
        return {k: _replace_literal(v, replacements) for k, v in value.items()}
    if isinstance(value, list):
        return [_replace_literal(item, replacements) for item in value]
    return value


def parameterize_goal_and_steps(
    goal: str,
    steps: Sequence[ExecutableStep],
) -> tuple[str, tuple[ExecutableStep, ...]]:
    """Turn quoted literals that also appear as exact step arg values into {param_N} slots."""
    clean_goal = " ".join(str(goal or "").strip().split())
    if not clean_goal or not steps:
        return clean_goal, tuple(steps)

    def _collect_strings(obj: Any, out: set[str]) -> None:
        if isinstance(obj, str):
            out.add(obj)
        elif isinstance(obj, Mapping):
            for v in obj.values():
                _collect_strings(v, out)
        elif isinstance(obj, (list, tuple)):
            for item in obj:
                _collect_strings(item, out)

    arg_strings: set[str] = set()
    for st in steps:
        _collect_strings(st.args, arg_strings)

    replacements: list[tuple[str, str]] = []
    seen_literals: set[str] = set()
    template = clean_goal
    for match in _QUOTED_VALUE_RE.finditer(clean_goal):
        literal = match.group(1) if match.group(1) is not None else match.group(2)
        if not literal or literal in seen_literals or literal not in arg_strings:
            continue
        if workflow_store.contains_secret(literal):
            continue
        seen_literals.add(literal)
        idx = len(replacements) + 1
        placeholder = f"{{param_{idx}}}"
        replacements.append((literal, placeholder))
        quote_char = match.group(0)[0]
        template = template.replace(f"{quote_char}{literal}{quote_char}", placeholder, 1)

    if not replacements:
        return clean_goal, tuple(steps)

    new_steps = tuple(
        ExecutableStep(
            id=st.id,
            tool=st.tool,
            args=_replace_literal(st.args, replacements),
            expected_app=st.expected_app,
            expected_role=st.expected_role,
            expected_label=st.expected_label,
            expected_bbox=st.expected_bbox,
            preconditions=st.preconditions,
            postconditions=st.postconditions,
            risk_class=st.risk_class,
            requires_approval=st.requires_approval,
        )
        for st in steps
    )
    return template, new_steps


def extract_template_params(template: str, goal: str) -> Optional[dict[str, str]]:
    """Extract {param} bindings by matching a goal against a parameterized template."""
    tmpl_norm = " ".join(str(template or "").strip().split())
    goal_norm = " ".join(str(goal or "").strip().split())
    if not tmpl_norm:
        return {}
    names = _PARAM_TOKEN_RE.findall(tmpl_norm)
    if not names:
        return {}
    parts: list[str] = []
    pos = 0
    used_names: set[str] = set()
    for match in _PARAM_TOKEN_RE.finditer(tmpl_norm):
        parts.append(re.escape(tmpl_norm[pos:match.start()]))
        pname = match.group(1)
        if pname in used_names:
            parts.append(f"(?P={pname})")
        else:
            used_names.add(pname)
            parts.append(f"(?P<{pname}>.+?)")
        pos = match.end()
    parts.append(re.escape(tmpl_norm[pos:]))
    pattern = "^" + "".join(parts) + "$"
    matched = re.match(pattern, goal_norm, flags=re.IGNORECASE)
    if not matched:
        return None
    params: dict[str, str] = {}
    for pname, raw_val in matched.groupdict().items():
        val = raw_val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if not val:
            return None
        params[pname] = val
    return params


def _substitute_params(value: Any, params: Mapping[str, str]) -> Optional[Any]:
    if isinstance(value, str):
        missing = False

        def _repl(match: re.Match[str]) -> str:
            nonlocal missing
            key = match.group(1)
            if key not in params:
                missing = True
                return match.group(0)
            return str(params[key])

        out = _PARAM_TOKEN_RE.sub(_repl, value)
        return None if missing else out
    if isinstance(value, Mapping):
        new_map: dict[Any, Any] = {}
        for k, v in value.items():
            sub = _substitute_params(v, params)
            if sub is None:
                return None
            new_map[k] = sub
        return new_map
    if isinstance(value, list):
        new_list = []
        for item in value:
            sub = _substitute_params(item, params)
            if sub is None:
                return None
            new_list.append(sub)
        return new_list
    return value


def instantiate_procedure(
    procedure: WorkflowProcedure,
    params: Mapping[str, str] = (),
) -> Optional[tuple[ExecutableStep, ...]]:
    """Bind template parameters into a procedure's steps; fail closed on missing slots or secrets."""
    param_map = dict(params) if isinstance(params, Mapping) else {}
    instantiated: list[ExecutableStep] = []
    for st in procedure.steps:
        bound_args = _substitute_params(st.args, param_map)
        if not isinstance(bound_args, Mapping):
            return None
        if workflow_store.args_contain_secret(bound_args):
            return None
        instantiated.append(
            ExecutableStep(
                id=st.id,
                tool=st.tool,
                args=dict(bound_args),
                expected_app=st.expected_app,
                expected_role=st.expected_role,
                expected_label=st.expected_label,
                expected_bbox=st.expected_bbox,
                preconditions=st.preconditions,
                postconditions=st.postconditions,
                risk_class=st.risk_class,
                requires_approval=st.requires_approval,
            )
        )
    return tuple(instantiated)
