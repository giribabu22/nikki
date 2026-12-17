from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional

from nikki.agent.schemas import ActionClass
from nikki.core.intents import REGISTRY, Intent, Risk

R, N, I, C, D, S = (
    ActionClass.READ,
    ActionClass.NAVIGATE,
    ActionClass.INPUT,
    ActionClass.CONSEQUENTIAL,
    ActionClass.DESTRUCTIVE,
    ActionClass.SYSTEM,
)
LOW, MED, HIGH = Risk.LOW, Risk.MEDIUM, Risk.HIGH

PERMISSIONS = frozenset({
    "none", "win_control", "browser_tabs", "browser_agent", "personal_info",
    "files_read", "files_write", "comms_send",
    "mic_access", "camera_access", "screen_inspection",
})


@dataclass(frozen=True)
class ToolSpec:
    name: str
    adapter: str
    action_class: ActionClass
    permission: str
    risk: Risk
    cost_hint: str = "fast"
    schema: str = ""
    verifier: str = ""
    idempotent: bool = False
    undo: str = ""
    tier_override: str = ""


_SCHEMA_SOURCE = {
    "intent": "planner", "windows": "local", "files": "local", "shell": "local",
    "browser": "browser", "user_browser": "user_browser", "overlay": "overlay", "mcp": "mcp",
}
_INTERNAL = {"browser_close", "browser_inspect", "browser_status", "browser_save_state"}

_UNDO = {
    **dict.fromkeys(("move_file", "move_any", "copy_file", "rename_file", "write_file",
                     "edit_file", "recycle_file"), "files"),
    **dict.fromkeys(("browser_open", "browser_search", "browser_click", "browser_click_at",
                     "mybrowser_navigate", "mybrowser_click"), "browser"),
    "app_type": "window",
}
_REPEATABLE = {
    "list_windows", "app_controls", "app_inspect", "screen_info", "find_files",
    "browser_snapshot", "browser_read", "browser_status", "browser_inspect", "mybrowser_snapshot",
}


def _specs(adapter: str, rows: Iterable[tuple]) -> dict[str, ToolSpec]:
    out = {}
    for row in rows:
        name, cls, permission, risk, *cost = row
        if not isinstance(name, str) or not name.strip() or name != name.strip() or name in out:
            raise ValueError(f"Invalid or duplicate tool name: {name!r}")
        if (not isinstance(cls, ActionClass) or not isinstance(risk, Risk)
                or permission not in PERMISSIONS or len(cost) > 1):
            raise ValueError(f"Invalid metadata for {name}")
        schema = "" if name in _INTERNAL else f"{_SCHEMA_SOURCE[adapter]}:{name}"
        verified_by_agent = adapter not in {"intent", "mcp"} and name != "browser_save_state"
        out[name] = ToolSpec(
            name, adapter, cls, permission, risk, *cost, schema=schema,
            verifier="step" if verified_by_agent else "",
            idempotent=name in _REPEATABLE, undo=_UNDO.get(name, ""),
        )
    return out


def _merge_specs(*groups: dict[str, ToolSpec]) -> dict[str, ToolSpec]:
    merged: dict[str, ToolSpec] = {}
    for group in groups:
        duplicates = merged.keys() & group.keys()
        if duplicates:
            raise ValueError(f"Duplicate tool names: {sorted(duplicates)}")
        merged.update(group)
    return merged


_PLANNER = _specs("intent", [
    ("set_reminder", I, "personal_info", MED),
    ("add_note", I, "personal_info", LOW),
    ("add_todo", I, "personal_info", LOW),
    ("add_task", I, "personal_info", LOW),
    ("list_reminders", R, "personal_info", LOW),
    ("list_notes", R, "personal_info", LOW),
    ("list_tasks", R, "personal_info", LOW),
    ("remember_fact", I, "personal_info", MED),
    ("plan_today", R, "personal_info", LOW),
    ("set_goal", I, "personal_info", LOW),
    ("recommend", R, "personal_info", LOW),
    ("open_app", N, "win_control", MED),
    ("get_weather", R, "none", LOW),
    ("web_search", N, "browser_tabs", LOW),
    ("play_music", N, "browser_tabs", LOW),
    ("start_interview", I, "none", MED),
    ("system_status", R, "none", LOW),
    ("focus_mode", S, "none", MED),
    ("ask_user", R, "none", LOW),
    ("propose_later", I, "none", LOW),
    ("take_screenshot", R, "screen_inspection", LOW),
    ("analyze_screen", R, "screen_inspection", LOW, "slow"),
    ("control_volume", S, "none", LOW),
    ("lock_workstation", S, "none", MED),
    ("play_game", N, "none", LOW),
    ("gold_dashboard", N, "none", LOW),
    ("focus_window", N, "win_control", LOW),
    ("close_window", C, "win_control", MED),
    ("minimize_window", N, "win_control", LOW),
    ("maximize_window", N, "win_control", LOW),
    ("restore_window", N, "win_control", LOW),
    ("snap_window", N, "win_control", LOW),
    ("save_file", I, "win_control", LOW),
    ("scroll_window", N, "win_control", LOW),
    ("run_terminal_command", S, "win_control", MED),
    ("switch_browser_tab", N, "browser_tabs", LOW),
    ("new_browser_tab", N, "browser_tabs", LOW),
    ("close_browser_tab", C, "browser_tabs", LOW),
    ("refresh_browser", N, "browser_tabs", LOW),
    ("navigate_browser", N, "browser_tabs", LOW),
    ("list_browser_tabs", R, "browser_tabs", LOW),
    ("next_browser_tab", N, "browser_tabs", LOW),
    ("previous_browser_tab", N, "browser_tabs", LOW),
    ("reopen_browser_tab", N, "browser_tabs", LOW),
    ("zoom_browser", N, "browser_tabs", LOW),
    ("inspect_window", R, "win_control", LOW),
    ("click_control", C, "win_control", MED),
    ("type_into_control", I, "win_control", MED),
    ("run_task", N, "none", LOW, "slow"),
])

_BROWSER = _specs("browser", [
    ("browser_open", N, "browser_agent", LOW),
    ("browser_back", N, "browser_agent", LOW),
    ("browser_tabs", N, "browser_agent", LOW),
    ("browser_search", N, "browser_agent", LOW),
    ("browser_snapshot", R, "browser_agent", LOW),
    ("browser_read", R, "browser_agent", LOW),
    ("browser_status", R, "browser_agent", LOW),
    ("browser_inspect", R, "browser_agent", LOW),
    ("browser_fill", I, "browser_agent", LOW),
    ("browser_select", I, "browser_agent", LOW),
    ("browser_upload", I, "browser_agent", LOW),
    ("browser_click", C, "browser_agent", LOW),
    ("browser_click_at", C, "browser_agent", LOW),
    ("browser_double_click", C, "browser_agent", LOW),
    ("browser_right_click", C, "browser_agent", LOW),
    ("browser_drag", I, "browser_agent", LOW),
    ("browser_press", C, "browser_agent", LOW),
    ("browser_download", C, "browser_agent", LOW),
    ("browser_close", N, "browser_agent", LOW),
    ("browser_scroll", N, "browser_agent", LOW),
    ("browser_hover", N, "browser_agent", LOW),
    ("browser_wait", R, "browser_agent", LOW),
    ("browser_screenshot", R, "browser_agent", LOW),
    ("browser_save_state", R, "browser_agent", LOW),
])

_LOCAL = _specs("windows", [
    ("move_file", I, "personal_info", LOW),
    ("find_files", R, "personal_info", LOW),
    ("copy_file", I, "personal_info", LOW),
    ("move_any", I, "personal_info", LOW),
    ("rename_file", I, "personal_info", LOW),
    ("recycle_file", D, "personal_info", MED),
    ("app_open", N, "win_control", LOW),
    ("app_focus", N, "win_control", LOW),
    ("app_close", C, "win_control", MED),
    ("app_controls", R, "win_control", LOW),
    ("app_click", C, "win_control", MED),
    ("app_type", I, "win_control", LOW),
    ("list_windows", R, "win_control", LOW),
    ("app_inspect", R, "win_control", LOW),
    ("window_manage", N, "win_control", LOW),
    ("app_hotkey", C, "win_control", MED),
    ("app_send_keys", I, "win_control", MED),
    ("clipboard_read", R, "personal_info", LOW),
    ("clipboard_write", I, "personal_info", LOW),
    ("package_install", S, "win_control", HIGH),
])

_USER_BROWSER = _specs("user_browser", [
    ("mybrowser_snapshot", R, "browser_tabs", LOW),
    ("mybrowser_screenshot", R, "browser_tabs", LOW),
    ("mybrowser_tabs", N, "browser_tabs", LOW),
    ("mybrowser_back", N, "browser_tabs", LOW),
    ("mybrowser_navigate", N, "browser_tabs", MED),
    ("mybrowser_scroll", N, "browser_tabs", LOW),
    ("mybrowser_hover", N, "browser_tabs", LOW),
    ("mybrowser_wait", R, "browser_tabs", LOW),
    ("mybrowser_press", I, "browser_tabs", MED),
    ("mybrowser_type", I, "browser_tabs", MED),
    ("mybrowser_select", I, "browser_tabs", MED),
    ("mybrowser_click", C, "browser_tabs", MED),
])

_MCP = _specs("mcp", [
    ("get_wifi_details", R, "none", LOW),
    ("ping_host", R, "none", LOW),
    ("flush_dns_cache", S, "none", MED),
    ("search_files", R, "personal_info", LOW),
    ("read_file", R, "personal_info", LOW),
    ("create_folder_backup", I, "personal_info", MED, "slow"),
    ("organize_downloads", I, "personal_info", MED),
    ("detailed_system_summary", R, "none", LOW),
    ("list_matching_processes", R, "none", LOW),
    ("kill_process", D, "win_control", MED),
    ("set_display_brightness", S, "none", MED),
    ("toggle_microphone_mute", S, "mic_access", MED),
    ("get_git_status", R, "none", LOW),
    ("get_git_diff_summary", R, "none", LOW),
    ("run_project_tests", S, "win_control", MED, "slow"),
    ("diagnose_terminal_error", R, "none", LOW),
    ("open_editor_file", N, "none", LOW),
    ("get_open_browser_tabs", R, "browser_tabs", LOW),
    ("fetch_webpage_summary", R, "browser_tabs", LOW),
    ("open_url_in_browser", N, "browser_tabs", MED),
    ("read_docx", R, "files_read", LOW),
    ("fill_docx", I, "files_write", MED),
    ("read_xlsx", R, "files_read", LOW),
    ("write_xlsx", I, "files_write", MED),
    ("read_pdf", R, "files_read", LOW),
    ("email_list", R, "personal_info", LOW),
    ("email_read", R, "personal_info", LOW),
    ("email_draft", I, "personal_info", LOW),
    ("email_send", D, "comms_send", HIGH),
    ("calendar_create_event", D, "comms_send", HIGH),
])

_OVERLAY = _specs("overlay", [
    ("overlay_circle", R, "none", LOW),
    ("overlay_arrow", R, "none", LOW),
    ("overlay_pointer", R, "none", LOW),
    ("overlay_checklist", R, "none", LOW),
    ("overlay_text", R, "none", LOW),
    ("overlay_style", R, "none", LOW),
    ("overlay_clear", R, "none", LOW),
])

SPECS = _merge_specs(_PLANNER, _BROWSER, _LOCAL, _USER_BROWSER, _MCP, _OVERLAY)

PHASE1_SPECS = _merge_specs(
    _specs("windows", [
        ("app_snapshot", R, "win_control", LOW),
        ("app_screenshot", R, "win_control", LOW),
        ("mouse_click", I, "win_control", MED),
        ("mouse_double_click", I, "win_control", MED),
        ("mouse_drag", I, "win_control", MED),
        ("mouse_scroll", I, "win_control", MED),
        ("mouse_move", I, "win_control", MED),
        ("mouse_right_click", I, "win_control", MED),
        ("mouse_triple_click", I, "win_control", MED),
        ("app_scroll", I, "win_control", MED),
        ("app_wait", R, "win_control", LOW),
        ("screen_info", R, "win_control", LOW),
    ]),
    _specs("files", [
        ("write_file", I, "personal_info", MED),
        ("edit_file", C, "personal_info", MED),
    ]),
    _specs("shell", [
        ("shell_exec", S, "win_control", MED),
    ]),
)

_STATIC = _merge_specs(SPECS, PHASE1_SPECS)


def all_specs() -> dict[str, ToolSpec]:
    return _STATIC.copy()


def get(name: str) -> Optional[ToolSpec]:
    return _STATIC.get(name)


_CATEGORIES = {
    "Memory": ("personal_info", R),
    "Reminders": ("personal_info", I),
    "Planning": ("personal_info", I),
    "Learning": ("personal_info", I),
    "Daily": ("personal_info", I),
    "Files": ("personal_info", I),
    "Apps": ("win_control", N),
    "Inside Apps": ("win_control", R),
    "Developer": ("win_control", R),
    "System": ("none", R),
    "Info & Web": ("browser_tabs", N),
    "Browser & Web": ("browser_tabs", N),
    "Music & Media": ("browser_tabs", N),
    "Accessibility": ("browser_tabs", N),
    "Web Agent": ("browser_agent", N),
    "Vision": ("screen_inspection", R),
    "Eyes": ("camera_access", I),
    "Gesture Control": ("camera_access", I),
    "Hand Play": ("camera_access", I),
    "Controls": ("none", I),
    "Interview Buddy": ("none", I),
    "Games": ("none", N),
    "Pet": ("none", N),
    "Companion": ("none", R),
    "Just Talking": ("none", R),
    "Multimodal": ("none", I),
    "General": ("none", R),
}
_INTENT_ACTIONS = {
    "FORGET_ALL_MEMORY": ("personal_info", D),
    "MCP_KILL_PROCESS": ("win_control", D),
    "MCP_KILL_BY_NAME": ("win_control", D),
    "MCP_RUN_TESTS": ("win_control", S),
    "MCP_FLUSH_DNS": ("win_control", S),
    "MCP_BRIGHTNESS": ("win_control", S),
    "MCP_SYSTEM_HEALTH": ("win_control", R),
    "MCP_DIAGNOSE_ERROR": ("screen_inspection", R),
    "MCP_SEARCH_FILES": ("personal_info", R),
    "TERMINAL_EXECUTE": ("win_control", S),
    "TERMINAL_INTERRUPT": ("win_control", S),
    "WINDOW_CLOSE": ("win_control", C),
    "WINDOW_SAVE": ("win_control", I),
    "UI_CLICK_CONTROL": ("win_control", C),
    "BROWSE_CLICK": ("browser_tabs", C),
    "SYSTEM_SCREENSHOT": ("screen_inspection", R),
    "SYSTEM_RECORD_START": ("screen_inspection", I),
    "SYSTEM_RECORD_STOP": ("screen_inspection", I),
    "SYSTEM_PHOTO": ("camera_access", I),
    "FACE_LEARN": ("camera_access", I),
    "CLIPBOARD_COPY": ("personal_info", I),
    "CLIPBOARD_READ": ("personal_info", R),
    "LIST_REMINDERS": ("personal_info", R),
    "SYSTEM_VOLUME_UP": ("none", I),
    "SYSTEM_VOLUME_DOWN": ("none", I),
    "SYSTEM_VOLUME_MUTE": ("none", I),
    "WORK_START": ("personal_info", I),
    "WORK_PROGRESS": ("personal_info", I),
    "WORK_PAUSE": ("personal_info", I),
    "WORK_CANCEL": ("personal_info", I),
    "REFERENCE_REPEAT": ("personal_info", I),
    "MEETING_JOIN": ("browser_tabs", C),
    "WEB_GOAL": ("browser_agent", N),
    "DOWNLOAD_MODELS": ("none", N),
    "QUIT": ("none", I),
}


def intent_spec(intent: Intent) -> ToolSpec:
    """Describe a registered intent without matching text or running its handler."""
    defaults = _INTENT_ACTIONS.get(intent.name) or _CATEGORIES.get(intent.category)
    permission, cls = defaults or ("none", D)
    if intent.risk == HIGH:
        cls = D
    elif cls in (R, N) and (intent.risk == MED or intent.explicit_confirmation):
        cls = I
    return ToolSpec(intent.name, "intent", cls, permission, intent.risk)


def spec_for(name: str) -> ToolSpec:
    spec = get(name)
    if spec is not None:
        return spec
    intent = REGISTRY.get(name)
    if intent is not None:
        return intent_spec(intent)
    return ToolSpec(name, "mcp", D, "none", MED)


_TIERS = ("low", "medium", "high", "forbidden")


def tier(spec: ToolSpec, args: Optional[Mapping[str, Any]] = None) -> str:
    """Return risk metadata only. Live grants, target checks and approval stay with policy."""
    args = args or {}
    cls = spec.action_class
    risk = spec.risk
    if cls == ActionClass.FORBIDDEN or spec.tier_override == "forbidden":
        return "forbidden"
    if (not spec.name or spec.adapter not in _SCHEMA_SOURCE or spec.permission not in PERMISSIONS
            or not isinstance(cls, ActionClass) or not isinstance(risk, Risk)
            or (spec.tier_override and spec.tier_override not in _TIERS)):
        return "high"

    if spec.name in {"shell_exec", "run_terminal_command", "TERMINAL_EXECUTE"}:
        from nikki.agent import policy
        from nikki.agent.schemas import AgentAction

        command = args.get("command")
        if not isinstance(command, str) or not command.strip():
            return "high"
        decision = policy._shell(AgentAction("shell", "shell_exec", args))
        if not decision.allowed:
            return "forbidden"
        if decision.action_class == R and risk != HIGH:
            cls, risk = R, LOW
    elif spec.adapter == "mcp":
        from nikki.core.mcp.security.risk_engine import RiskEngine, RiskMode

        mode = RiskEngine.evaluate(spec.name, dict(args))
        if mode == RiskMode.DESTRUCTIVE:
            cls = D
        elif mode == RiskMode.REVERSIBLE and risk == LOW:
            risk = MED
        elif (spec.name == "organize_downloads" and args.get("dry_run", True) is True
              and cls == I and risk == MED):
            cls, risk = R, LOW

    if (risk == HIGH or spec.permission == "comms_send" or cls in (S, D)
            or (cls == C and spec.undo not in {"files", "browser", "window"})):
        return "high"
    if spec.tier_override == "high":
        return "high"
    if risk == MED or cls in (I, C) or spec.tier_override == "medium":
        return "medium"
    return "low"


def names(adapter: Optional[str] = None) -> list[str]:
    return [n for n, s in _STATIC.items() if adapter is None or s.adapter == adapter]


def by_class(*classes: ActionClass) -> list[str]:
    wanted = set(classes)
    return [n for n, s in _STATIC.items() if s.action_class in wanted]


def allowed(name: str, permissions: Optional[dict] = None) -> bool:
    spec = spec_for(name)
    if spec.permission == "none":
        return True
    if permissions is None:
        from nikki.core import permissions as perms

        return bool(perms.is_granted(spec.permission))
    return bool(permissions.get(spec.permission, False))
