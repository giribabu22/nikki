from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

from nikki.agent.schemas import ActionClass
from nikki.core.intents import Risk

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


def _specs(adapter: str, rows: Iterable[tuple]) -> dict[str, ToolSpec]:
    out = {}
    for row in rows:
        name, cls, permission, risk = row[:4]
        cost = row[4] if len(row) > 4 else "fast"
        out[name] = ToolSpec(name, adapter, cls, permission, risk, cost)
    return out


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
    ("list_windows", R, "win_control", LOW),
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
    ("set_display_brightness", S, "none", LOW),
    ("toggle_microphone_mute", S, "mic_access", MED),
    ("get_git_status", R, "none", LOW),
    ("get_git_diff_summary", R, "none", LOW),
    ("run_project_tests", S, "none", LOW, "slow"),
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

SPECS: dict[str, ToolSpec] = {**_PLANNER, **_BROWSER, **_LOCAL, **_USER_BROWSER, **_MCP, **_OVERLAY}

PHASE1_SPECS: dict[str, ToolSpec] = {
    **_specs("windows", [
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
    **_specs("files", [
        ("write_file", I, "personal_info", MED),
        ("edit_file", C, "personal_info", MED),
    ]),
    **_specs("shell", [
        ("shell_exec", S, "win_control", MED),
    ]),
}


def all_specs() -> dict[str, ToolSpec]:
    return {**PHASE1_SPECS, **SPECS}


def get(name: str) -> Optional[ToolSpec]:
    return SPECS.get(name) or PHASE1_SPECS.get(name)


def spec_for(name: str) -> ToolSpec:
    return get(name) or ToolSpec(name, "mcp", D, "none", MED)


def names(adapter: Optional[str] = None) -> list[str]:
    return [n for n, s in SPECS.items() if adapter is None or s.adapter == adapter]


def by_class(*classes: ActionClass) -> list[str]:
    wanted = set(classes)
    return [n for n, s in SPECS.items() if s.action_class in wanted]


def allowed(name: str, permissions: Optional[dict] = None) -> bool:
    spec = spec_for(name)
    if spec.permission == "none":
        return True
    if permissions is None:
        from nikki.core import permissions as perms

        return bool(perms.is_granted(spec.permission))
    return bool(permissions.get(spec.permission, False))
