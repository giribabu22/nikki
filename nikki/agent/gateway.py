"""The one per-action pipeline for agent actions: resolve, gate, approve, execute, verify, record."""
from __future__ import annotations

import contextvars
import json
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any, Callable, Iterable, Mapping, Optional

from nikki.agent import net_guard, results, tool_registry, window_guard
from nikki.agent.approvals import Outcome
from nikki.agent.policy import ELEMENT_TOOLS, SUBMIT_TOOLS, PolicyContext, classify
from nikki.agent.schemas import (
    ActionClass,
    ActionRequest,
    AgentAction,
    PolicyDecision,
    TaskStatus,
    ToolOutcome,
    Verification,
)
from nikki.core.mcp.server_config import bundled_provider

MOUSE_TOOLS = frozenset({
    "mouse_click", "mouse_double_click", "mouse_drag", "draw_strokes", "mouse_scroll", "mouse_move",
    "mouse_right_click", "mouse_triple_click", "app_scroll",
})
_PREFLIGHT_EXEMPT = frozenset({"app_open", "app_focus", "list_windows", "window_manage"})
_WINDOW_TOOL_PREFIXES = ("mouse_", "app_", "window_", "clipboard_")

_ACTIVE_APPROVAL: contextvars.ContextVar[Optional[tuple[str, str, str, str]]] = contextvars.ContextVar(
    "nikki_active_approval",
    default=None,
)


def _action_args_key(args: Optional[Mapping[str, Any]]) -> str:
    return json.dumps(dict(args or {}), sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def active_approval_for(action: AgentAction) -> str:
    """Return the consumed broker approval id bound to ``action``, or ``""``."""
    proof = _ACTIVE_APPROVAL.get()
    if proof is None:
        return ""
    approval_id, adapter, tool, args_key = proof
    if adapter == action.adapter and tool == action.tool and args_key == _action_args_key(action.args):
        return approval_id
    return ""


@dataclass(frozen=True)
class Denial:
    code: str
    permission: str
    reason: str


def permission_speech(permission: str) -> str:
    from nikki.core.permissions import PERMISSION_METADATA

    title = PERMISSION_METADATA.get(permission, {}).get("title", permission)
    return f"I don't have permission to do that. You can turn on '{title}' in the Nikki Hub."


def authorize(spec: Any, granted: Optional[Mapping[str, bool]] = None) -> Optional[Denial]:
    permission = getattr(spec, "permission", "")
    if isinstance(permission, str) and permission == "none":
        return None
    name = getattr(spec, "name", "") or "that"
    if not isinstance(permission, str) or permission not in tool_registry.PERMISSIONS:
        return Denial("invalid_permission", str(permission),
                      f"'{name}' has no reviewed permission, so I won't run it.")
    try:
        if granted is None:
            from nikki.core import permissions

            check = permissions.is_granted
        else:
            check = granted.get
        ok = check(permission) is True
        if ok and name in tool_registry.ONLINE_SEARCH_TOOLS:
            permission = "network_lookup"
            ok = check(permission) is True
    except Exception:
        ok = False
    if ok:
        return None
    reason = permission_speech(permission)
    if name in {"WEATHER_LOCATION", "WEATHER_CURRENT", "get_weather"}:
        reason = "Weather is unavailable. " + reason
    return Denial("permission_denied", permission, reason)


def tool_denial(name: str) -> Optional[Denial]:
    return authorize(tool_registry.spec_for(name))


def intent_denial(intent: Any) -> Optional[Denial]:
    return authorize(tool_registry.intent_spec(intent))


class Step(str, Enum):
    EXECUTED = "executed"
    UNAVAILABLE = "unavailable"
    ELEMENT_MISSING = "element_missing"
    REFUSED = "refused"
    BLOCKED = "blocked"
    ALREADY_REJECTED = "already_rejected"
    REJECTED = "rejected"
    NO_ANSWER = "no_answer"
    CHANGED = "changed"
    PAUSED_BEFORE_APPROVAL = "paused_before_approval"
    PAUSED = "paused"
    CANCELLED = "cancelled"


@dataclass
class GatewayResult:
    step: Step
    action: Optional[AgentAction] = None
    adapter: Any = None
    decision: Optional[PolicyDecision] = None
    event_id: str = ""
    element: Optional[Mapping[str, Any]] = None
    inspected: Optional[ToolOutcome] = None
    receipt: Optional[results.Receipt] = None
    outcome: Optional[ToolOutcome] = None
    verification: Optional[Verification] = None
    reason: str = ""
    code: str = ""
    blocked_app: str = ""


def resolve(tool: str, adapters: Iterable[Any]) -> tuple[Any, str]:
    owners = [a for a in adapters if getattr(a, "handles", None) is not None and a.handles(tool)]
    if not owners:
        return None, "unknown_tool"
    if len(owners) > 1:
        return None, "ambiguous_tool"
    return owners[0], ""


def adapter_name(adapter: Any, tool: str) -> str:
    return str(getattr(adapter, "name", "") or ("overlay" if tool.startswith("overlay_") else "windows"))


def _blocked_window(adapter: Any, action: AgentAction,
                    element: Optional[Mapping[str, Any]]) -> Optional[window_guard.SensitiveStatus]:
    names = [action.args[key] for key in ("window", "app") if str(action.args.get(key) or "").strip()]
    try:
        in_reach = getattr(adapter, "windows_in_reach", None)
        if callable(in_reach):
            windows = list(in_reach(action))
        else:
            windows = [] if names else [window_guard.foreground_window()]
        on_a_checked_page = bool(windows) and action.tool.startswith("mybrowser_") and bool((element or {}).get("ref"))
        if element and not on_a_checked_page:
            windows.append({**element, "process": element.get("process") or element.get("type")})
        return window_guard.first_blocked(names, windows)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("agent.gateway:161", _nikki_exc)
        return window_guard.unverified()


def _refuse_window(store: Any, status: Any, base: Mapping[str, Any]) -> GatewayResult:
    missing = getattr(status, "category", "") == window_guard.NOT_FOUND
    code = "window_not_found" if missing else "sensitive_window"
    store.finish_event(base["event_id"], "refused", result_summary=status.reason, error=code)
    if missing:
        return GatewayResult(Step.ELEMENT_MISSING, reason=status.reason, code=code,
                             inspected=ToolOutcome(False, status.reason, {}, code), **base)
    return GatewayResult(Step.BLOCKED, reason=status.reason, code=code,
                         blocked_app=str(getattr(status, "app", "") or ""), **base)


def _raise_only(decision: PolicyDecision, adapter: Any, action: AgentAction) -> PolicyDecision:
    spec = tool_registry.spec_for(action.tool)
    tier = tool_registry.tier(spec, action.args)
    decision = replace(decision, tier=tier)
    if not decision.allowed:
        return decision
    if tier == "forbidden":
        return replace(decision, allowed=False, needs_approval=False,
                       reason="That action is never allowed.", category="forbidden_tier")
    if action.tool in getattr(adapter, "tools", ()):
        try:
            trusted = bundled_provider(action.tool, adapter.provider_of(action.tool))
        except Exception:
            trusted = False
        if not trusted:
            return replace(decision, allowed=False, needs_approval=False,
                           reason=f"'{action.tool}' isn't served by Nikki's own tool server right now.",
                           category="untrusted_provider")
    return decision


def run_action(
    request: ActionRequest,
    host: Any,
    *,
    policy: Any,
    page_url: str = "",
    trusted: Iterable[str] = (),
    invoke: Callable[[Any, AgentAction], ToolOutcome],
    interrupt: type[BaseException],
    observe: Optional[Callable[[Any, AgentAction, ToolOutcome], Optional[Mapping[str, Any]]]] = None,
    preflight: Optional[Callable[[], Any]] = None,
    allow_approval: bool = True,
    inspect_elements: bool = True,
    capture_before: bool = True,
    ask: str = "",
) -> GatewayResult:
    tool = request.tool
    if not isinstance(tool, str) or not tool or not isinstance(request.args, Mapping):
        return GatewayResult(Step.UNAVAILABLE, reason="That isn't a valid action.", code="invalid_request")
    args = dict(request.args)
    adapter, code = resolve(tool, host.adapters.values())
    if adapter is None:
        return GatewayResult(Step.UNAVAILABLE, reason=f"'{tool}' isn't available right now.", code=code)
    name = adapter_name(adapter, tool)
    action = AgentAction(name, tool, args)
    base = {"action": action, "adapter": adapter}

    spec = tool_registry.spec_for(tool)
    denial = authorize(spec)
    if denial is not None:
        event_id = host.store.add_event(host.task_id, name, tool, args, spec.action_class.value,
                                        origin=net_guard.origin(page_url))
        host.store.finish_event(event_id, "refused", result_summary=denial.reason, error=denial.code)
        decision = PolicyDecision(spec.action_class, False, False, denial.reason, denial.code,
                                  tool_registry.tier(spec, args))
        return GatewayResult(Step.REFUSED, decision=decision, event_id=event_id, reason=denial.reason,
                             code=denial.code, **base)

    is_browser = tool.startswith("mybrowser_")
    guarded = is_browser or tool.startswith(_WINDOW_TOOL_PREFIXES) or tool in ("paste_text", "run_steps") or bool(args.get("window"))
    element = None

    def blocked_window() -> Optional[window_guard.SensitiveStatus]:
        if not guarded or tool == "app_open":
            return None
        status = _blocked_window(adapter, action, element)
        if tool == "app_wait" and status is not None and status.category == window_guard.NOT_FOUND:
            return None
        return status

    unsafe = blocked_window()
    if unsafe is not None and unsafe.category != window_guard.NOT_FOUND:
        event_id = host.store.add_event(host.task_id, name, tool, args, spec.action_class.value,
                                        origin=net_guard.origin(page_url))
        decision = PolicyDecision(spec.action_class, False, False, unsafe.reason, "sensitive_window",
                                  tool_registry.tier(spec, args))
        return _refuse_window(host.store, unsafe, {**base, "decision": decision, "event_id": event_id})

    target_key = str(args.get("ref") or args.get("window") or args.get("app") or "")
    from nikki.agent.drivers import get_driver

    point_tool = tool in getattr(adapter, "point_tools", ())
    rust_pointer_tool = (
        tool in ("app_scroll", "mouse_move", "mouse_drag", "draw_strokes", "mouse_scroll", "paste_text", "run_steps")
        and getattr(get_driver(), "name", "") == "rust"
    )
    bind_point_target = point_tool or rust_pointer_tool
    app_scroll_no_coords = (
        rust_pointer_tool
        and (
            tool == "paste_text"
            or (tool == "app_scroll" and args.get("x") is None and args.get("y") is None)
        )
    )
    finds = getattr(adapter, "finds_control", None)
    control_tool = bool(inspect_elements) and callable(finds) and finds(tool, args) is True
    bind_point_target = bind_point_target and not control_tool
    state_tool = not control_tool and tool == "app_click" and "desired_state" in args
    if state_tool and (not inspect_elements or not hasattr(adapter, "inspect_state")):
        return GatewayResult(Step.UNAVAILABLE, reason="Control state inspection is required.", code="unsupported_state", **base)

    def inspect_target():
        if control_tool:
            return adapter.inspect_control(tool, args)
        if state_tool:
            return adapter.inspect_state(args)
        if app_scroll_no_coords:
            return adapter.inspect(target_key)
        return adapter.inspect_click(args) if bind_point_target else adapter.inspect(target_key)

    needs_element = inspect_elements and (
        control_tool or bind_point_target or state_tool or tool in ELEMENT_TOOLS
        or (tool == "browser_press" and args.get("ref"))
        or tool in getattr(adapter, "element_tools", ())
        or (tool in MOUSE_TOOLS and bool(args.get("window")))
    )
    if needs_element and (state_tool or hasattr(adapter, "inspect")):
        element, inspected = inspect_target()
        if element is None:
            return GatewayResult(Step.ELEMENT_MISSING, inspected=inspected, **base)
        if bind_point_target or state_tool or control_tool:
            named = state_tool or control_tool
            action = replace(action, control_target=element) if named else replace(action, point_target=element)
            base["action"] = action
        page_url = str(element.get("url") or page_url)

    origin = str((element or {}).get("origin") or net_guard.origin(page_url))
    decision = classify(action, element, PolicyContext(page_url, frozenset(trusted)), policy)
    decision = _raise_only(decision, adapter, action)
    if ask and decision.allowed and not decision.needs_approval:
        decision = replace(decision, needs_approval=True, reason=ask)
    store = host.store
    event_id = store.add_event(host.task_id, name, tool, args, decision.action_class.value, origin=origin)
    base.update(decision=decision, event_id=event_id, element=element)

    if not decision.allowed or (decision.needs_approval and not allow_approval):
        error = decision.category if allow_approval else (decision.category or "needs_approval")
        store.finish_event(event_id, "refused", result_summary=decision.reason, error=error)
        return GatewayResult(Step.REFUSED, reason=decision.reason, code=error, **base)

    if guarded and preflight is not None:
        status = preflight()
        if (
            status is not None
            and tool not in _PREFLIGHT_EXEMPT
            and (status.blocked or (is_browser and getattr(status, "category", "") == "private_browsing"))
        ):
            return _refuse_window(store, status, base)
    if unsafe is not None:
        unsafe = blocked_window()
        if unsafe is not None:
            return _refuse_window(store, unsafe, base)

    def _check_control_target(pending_approval_id: str = "") -> Optional[GatewayResult]:
        verify_fn = getattr(adapter, "verify_control_target", None)
        if not callable(verify_fn):
            return None
        verdict = verify_fn(action, element)
        if not isinstance(verdict, Mapping):
            return None
        v_status = str(verdict.get("status") or "").strip().lower()
        if v_status in ("stale", "not_cached"):
            if pending_approval_id:
                host.broker.cancel(pending_approval_id, Outcome.CHANGED)
            store.finish_event(
                event_id,
                Outcome.CHANGED.value,
                result_summary="Target control changed before execution.",
                error="stale_target",
            )
            return GatewayResult(
                Step.CHANGED,
                code=Outcome.CHANGED.value,
                reason="The target control changed before I could act on it.",
                **base,
            )
        if v_status == "protected":
            if pending_approval_id:
                host.broker.cancel(pending_approval_id, Outcome.REVOKED)
            store.finish_event(
                event_id,
                Outcome.REVOKED.value,
                result_summary="Protected credential field.",
                error="protected_field",
            )
            return GatewayResult(
                Step.BLOCKED,
                code=Outcome.REVOKED.value,
                reason="That control is a protected credential field, so I won't click it.",
                **base,
            )
        return None

    if decision.needs_approval:
        broker = host.broker
        if request.source != "user" and broker.was_rejected(host.task_id, action, origin, element):
            store.finish_event(event_id, "rejected")
            return GatewayResult(Step.ALREADY_REJECTED, **base)
        host._set(TaskStatus.WAITING_APPROVAL, decision.reason)
        req = broker.request(host.task_id, action, origin, element, decision.reason,
                             action_id=event_id, tier=decision.tier)
        host.pending_approval = req.approval_id
        host._emit("approval", approval_id=req.approval_id, summary=decision.reason, site=req.site)
        answer = broker.wait(req.approval_id, cancel=host._interrupt)
        host.pending_approval = None
        host._emit("approval_closed", approval_id=req.approval_id, outcome=answer.value)
        if host._cancel.is_set():
            store.finish_event(event_id, "cancelled")
            return GatewayResult(Step.CANCELLED, **base)
        if answer == Outcome.CANCELLED and host._pause.is_set():
            store.finish_event(event_id, "paused")
            return GatewayResult(Step.PAUSED_BEFORE_APPROVAL, **base)
        if answer == Outcome.REJECTED:
            store.finish_event(event_id, "rejected")
            host._set(TaskStatus.RUNNING, "You said no.")
            return GatewayResult(Step.REJECTED, **base)
        if answer != Outcome.APPROVED:
            store.finish_event(event_id, answer.value)
            return GatewayResult(Step.NO_ANSWER, code=answer.value, **base)
        host._set(TaskStatus.RUNNING, "You said yes.")
        denial = authorize(spec)
        if denial is not None:
            broker.cancel(req.approval_id)
            store.finish_event(event_id, "refused", result_summary=denial.reason, error=denial.code)
            base["decision"] = replace(decision, allowed=False, needs_approval=False,
                                       reason=denial.reason, category=denial.code)
            return GatewayResult(Step.REFUSED, reason=denial.reason, code=denial.code, **base)
        unsafe = blocked_window()
        if unsafe is not None:
            broker.cancel(req.approval_id, Outcome.REVOKED)
            return _refuse_window(store, unsafe, base)
        fresh = element
        if needs_element and (state_tool or hasattr(adapter, "inspect")):
            fresh, _ = inspect_target()
        toctou_fail = _check_control_target(req.approval_id)
        if toctou_fail is not None:
            return toctou_fail
        fresh_url = str((fresh or {}).get("url") or "")
        fresh_origin = str((fresh or {}).get("origin") or (net_guard.origin(fresh_url) if fresh_url else origin))
        used = broker.consume(req.approval_id, action, fresh_origin, fresh)
        if used != Outcome.APPROVED:
            state = used.value if used in (Outcome.CHANGED, Outcome.REVOKED, Outcome.CONSUMED) else "expired"
            store.finish_event(event_id, state)
            return GatewayResult(Step.CHANGED, code=state, **base)
        approval_id = req.approval_id
        if host._pause.is_set() or host._cancel.is_set():
            broker.complete(approval_id, False)
            store.finish_event(event_id, "paused")
            return GatewayResult(Step.PAUSED, **base)
    else:
        toctou_fail = _check_control_target()
        if toctou_fail is not None:
            return toctou_fail
        approval_id = ""

    if tool in SUBMIT_TOOLS and decision.action_class == ActionClass.CONSEQUENTIAL:
        action = AgentAction(name, tool, {**args, "allow_submit": True})
        base["action"] = action
    before = host.verifier.before(action) if capture_before else None
    approval_token = (
        _ACTIVE_APPROVAL.set((approval_id, action.adapter, action.tool, _action_args_key(action.args)))
        if approval_id
        else None
    )
    try:
        receipt, outcome = results.execute(host, adapter, action, decision, event_id, invoke, interrupt)
    except interrupt as exc:
        if approval_id:
            host.broker.complete(approval_id, False)
        store.finish_event(event_id, "paused", result_summary=str(exc), error="mouse_override")
        raise
    except BaseException:
        if approval_id:
            host.broker.complete(approval_id, False)
        raise
    finally:
        if approval_token is not None:
            _ACTIVE_APPROVAL.reset(approval_token)
    if approval_id:
        host.broker.complete(approval_id, bool(getattr(outcome, "ok", False)))
    page = observe(adapter, action, outcome) if observe is not None else None
    verification = results.complete(host, receipt, action, decision, outcome, page, before)
    return GatewayResult(Step.EXECUTED, receipt=receipt, outcome=outcome, verification=verification, **base)
