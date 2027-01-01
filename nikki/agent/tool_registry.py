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
    "mic_access", "camera_access", "screen_inspection", "network_lookup",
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
_OFFERED_WEB = {"browser_open", "browser_search", "browser_read"}

_UNDO = {
    **dict.fromkeys(("move_file", "move_any", "copy_file", "rename_file", "write_file",
                     "edit_file", "recycle_file"), "files"),
    **dict.fromkeys(("browser_open", "browser_search", "browser_click", "browser_click_at",
                     "mybrowser_navigate", "mybrowser_click"), "browser"),
    "app_type": "window",
}
ONLINE_SEARCH_TOOLS = frozenset({
    "WEB_SEARCH", "web_search", "browser_search", "fetch_webpage_summary", "BOOK_SEARCH", "YOUTUBE_SEARCH",
    "PLAY_MUSIC", "play_music",
})

_REPEATABLE = {
    "list_windows", "app_controls", "app_inspect", "screen_info", "find_files",
    "browser_snapshot", "browser_read", "browser_status", "browser_inspect", "mybrowser_snapshot",
}


def _specs(adapter: str, rows: Iterable[tuple]) -> dict[str, ToolSpec]:
    if adapter not in _SCHEMA_SOURCE:
        raise ValueError(f"Unknown tool adapter: {adapter}")
    out = {}
    for row in rows:
        if len(row) not in (4, 5):
            raise ValueError(f"Invalid tool declaration for {adapter}")
        name, cls, permission, risk = row[:4]
        cost = row[4] if len(row) == 5 else "fast"
        if not isinstance(name, str) or not name.strip() or name != name.strip() or name in out:
            raise ValueError(f"Invalid or duplicate tool name: {name!r}")
        if (not isinstance(cls, ActionClass) or not isinstance(risk, Risk)
                or permission not in PERMISSIONS or not isinstance(cost, str) or not cost.strip()):
            raise ValueError(f"Invalid metadata for {name}")
        schema = "" if adapter == "browser" and name not in _OFFERED_WEB else f"{_SCHEMA_SOURCE[adapter]}:{name}"
        verified_by_agent = adapter not in {"intent", "mcp"} and name != "browser_save_state"
        out[name] = ToolSpec(
            name, adapter, cls, permission, risk, cost, schema=schema,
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
    ("get_weather", R, "network_lookup", LOW),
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
    ("inspect_window", R, "screen_inspection", LOW),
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
    ("browser_upload", I, "browser_agent", LOW),        # policy-reserved stub; no open_browser runtime handler
    ("browser_click", C, "browser_agent", LOW),
    ("browser_click_at", C, "browser_agent", LOW),
    ("browser_double_click", C, "browser_agent", LOW),
    ("browser_right_click", C, "browser_agent", LOW),
    ("browser_drag", I, "browser_agent", LOW),          # policy-reserved stub; no open_browser runtime handler
    ("browser_press", C, "browser_agent", LOW),
    ("browser_download", C, "browser_agent", LOW),      # policy-reserved stub; no open_browser runtime handler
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
    ("app_set", I, "win_control", LOW),
    ("app_drag", I, "win_control", MED),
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
    ("flush_dns_cache", S, "win_control", MED),
    ("search_files", R, "personal_info", LOW),
    ("read_file", R, "personal_info", LOW),
    ("create_folder_backup", I, "personal_info", MED, "slow"),
    ("organize_downloads", I, "personal_info", MED),
    ("detailed_system_summary", R, "win_control", LOW),
    ("list_matching_processes", R, "win_control", LOW),
    ("kill_process", D, "win_control", MED),
    ("set_display_brightness", S, "win_control", MED),
    ("toggle_microphone_mute", S, "mic_access", MED),
    ("get_git_status", R, "win_control", LOW),
    ("get_git_diff_summary", R, "win_control", LOW),
    ("run_project_tests", S, "win_control", MED, "slow"),
    ("diagnose_terminal_error", R, "screen_inspection", LOW),
    ("open_editor_file", N, "win_control", LOW),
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
        ("draw_strokes", I, "win_control", MED),
        ("mouse_scroll", I, "win_control", MED),
        ("mouse_move", I, "win_control", MED),
        ("mouse_right_click", I, "win_control", MED),
        ("mouse_triple_click", I, "win_control", MED),
        ("paste_text", I, "win_control", LOW),
        ("run_steps", I, "win_control", MED),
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

OFFICE_SPECS = _merge_specs(
    _specs("files", [
        ("excel_build_tsv", I, "personal_info", LOW),
        ("excel_build_xlsx", C, "personal_info", MED),
        ("word_build_docx", C, "personal_info", MED),
        ("powerpoint_build_pptx", C, "personal_info", MED),
        ("office_recalc", C, "personal_info", MED),
    ]),
    _specs("windows", [
        ("explorer_plan_drop", C, "win_control", HIGH),
        ("excel_paste_live", C, "win_control", MED),
        ("office_edit_open", C, "win_control", MED),
    ]),
)

_STATIC = _merge_specs(SPECS, PHASE1_SPECS, OFFICE_SPECS)


def office_specs() -> dict[str, ToolSpec]:
    """Return Phase F Office and Explorer skill tool specs (opt-in registry extension)."""
    return OFFICE_SPECS.copy()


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


_INTENT_PERMISSIONS: dict[str, str] = {
    **dict.fromkeys((
        "AGENT_OPEN_LINK",
    ), "browser_agent"),
    **dict.fromkeys((
        "BOOK_SEARCH", "BROWSE_BACK", "BROWSE_FORWARD", "BROWSE_OPEN", "BROWSE_READ", "BROWSE_SCROLL",
        "DESKTOP_BROWSER_CLOSE_TAB", "DESKTOP_BROWSER_LIST_TABS", "DESKTOP_BROWSER_NEW_TAB",
        "DESKTOP_BROWSER_NEXT_TAB", "DESKTOP_BROWSER_PREV_TAB", "DESKTOP_BROWSER_REFRESH",
        "DESKTOP_BROWSER_REOPEN_TAB", "DESKTOP_BROWSER_TAB", "DESKTOP_BROWSER_ZOOM", "MEDIA_NEXT",
        "MEDIA_PREVIOUS", "MEETING_COLLECT", "OPEN_EMAIL", "OPEN_WEBSITE", "PLAY_MUSIC", "WEB_SEARCH",
        "YOUTUBE_SEARCH",
    ), "browser_tabs"),
    **dict.fromkeys((
        "CALIBRATE_GAZE", "GAME_QUICK_DRAW", "GAME_RPS", "GAZE_CLICK", "GAZE_FOCUS", "GAZE_MOVE", "GAZE_WHAT",
        "GESTURE_PRECISION", "GESTURE_RECENTER", "GUARD_MODE_ON",
    ), "camera_access"),
    **dict.fromkeys((
        "ABOUT_NIKKI", "ACCESSIBILITY_OFF", "ACCESSIBILITY_ON", "ACCESSIBILITY_WIZARD", "AFFECTION_STATUS",
        "AGENT_GO_BACK",
        "AGENT_LIST_LINKS", "AGENT_NEXT_TASK", "AGENT_PAUSE", "AGENT_RESUME", "AGENT_STATUS", "AGENT_STEER",
        "AGENT_STOP", "AGENT_TAKE_CONTROL", "AGENT_TASK", "APOLOGY", "ASK_NIKKI", "BYE", "CALCULATE", "CANCEL",
        "CHECK_UPDATES", "CONFIRM", "CONVERSATIONAL_OK", "FOCUS_MODE", "FUN_FACT",
        "GAME_GUESS_NUMBER", "GAME_HIDE_AND_SEEK", "GAME_MEMORY_CARDS", "GAME_REACTION_TIME", "GAME_TRIVIA",
        "GAME_WORD_GUESS", "GESTURE_CONTROL", "GESTURE_TUNE", "GOLD_DASHBOARD", "GOLD_PRICE", "GOODNIGHT", "GREETING_HELLO",
        "GREETING_TIME_OF_DAY", "GUARD_LOG", "GUARD_MODE_OFF", "HAND_PLAY", "HAPPY_BIRTHDAY", "HELP", "HOW_DO_YOU_FEEL",
        "HOW_IS_YOUR_DAY", "INTERVIEW_STATS", "INTERVIEW_TOPICS", "JOKE", "LARGE_TARGET_OFF", "LARGE_TARGET_ON",
        "MCP_PING", "MCP_WIFI_STATUS", "NAME_TELL", "PAUSE_LEARNING", "PET_BALL",
        "PET_DANCE", "PET_FOLLOW_ME", "PET_GET_DOWN", "PET_MOVE_CORNER", "PET_MOVE_LEFT", "PET_MOVE_RIGHT",
        "PET_PHONE", "PET_SIT_CHAIR", "PET_SIT_ON_WINDOW", "PET_SLEEP", "PET_STAND_UP", "PET_STOP_FOLLOW",
        "PET_WAIT", "PRACTICE_WEAK_TOPIC", "PRAISE", "RELATIONSHIP_STATUS", "REPEAT_THAT",
        "REVISE_LAST_INTERVIEW", "ROUTINE_DAY_TOUR", "ROUTINE_EVENING", "ROUTINE_LUNCH", "ROUTINE_MORNING",
        "ROUTINE_NIGHT", "START_INTERVIEW", "STOP_ALL_SUGGESTIONS", "STOP_EVERYTHING", "STOP_INTERVIEW",
        "STOP_MUSIC", "STOP_SUGGESTING", "SYSTEM_BATTERY", "SYSTEM_DATE", "SYSTEM_DISK", "SYSTEM_FULL_REPORT",
        "SYSTEM_LOCK", "SYSTEM_NETWORK", "SYSTEM_PROCESSES", "SYSTEM_STATUS", "SYSTEM_TIME", "SYSTEM_UPTIME",
        "TALK_REPORT", "THANK_YOU", "TIME_AT_HOME", "TIME_IN", "USER_EMPATHY", "USER_NAME_TELL",
        "WHAT_CAN_YOU_DO", "WHY_SAID_THAT",
    ), "none"),
    **dict.fromkeys((
        "CURRENCY", "DEFINE", "MY_IP", "NEWS_TODAY", "TRANSLATE", "WEATHER_CURRENT", "WEATHER_LOCATION",
        "WHO_IS",
    ), "network_lookup"),
    **dict.fromkeys((
        "ACCEPT_SUGGESTED_TASKS", "ACHIEVE_GOAL", "ADD_SUBTOPIC", "CANCEL_REMINDER", "CLEAR_HABITS",
        "CLEAR_RELATIONSHIP", "CLEAR_SUGGESTED_TASKS", "CONTINUE_FROM_YESTERDAY", "CORRECT_LAST_FACT",
        "DAILY_REPORT", "DAY_VIEW_SHOW", "DESCRIBE_MEMORY", "DROP_GOAL", "EPISODIC_SUMMARY", "EVENING_RECAP",
        "EXPLAIN_PREFERENCE", "FILE_TIDY", "FORGET_ABOUT", "FORGET_THIS", "FORGET_TODAY", "LEARNING_COVERED",
        "LEARNING_COVERED_LAST", "LEARNING_EXERCISE", "LEARNING_GAPS", "LEARNING_PROGRESS", "LOG_WATER",
        "MCP_BACKUP_FOLDER", "MCP_ORGANIZE_DOWNLOADS", "MONTHLY_REVIEW", "MORNING_BRIEFING", "MOVE_TASK",
        "NOTE_ADD", "PLAN_TODAY_NOW", "PREFERENCE_STATEMENT", "PROJECT_STATUS", "RECALL_ABOUT",
        "RECALL_PREFERENCE", "RECOMMEND_NEXT", "REFERENCE_CONTINUE_TASK", "REMEMBER_FACT", "REMIND_APP",
        "REMIND_ONESHOT", "REMIND_RECURRING", "RESUME_SUGGESTIONS", "SESSION_RECAP", "SET_BREAK_EVERY", "SET_PROJECT_PHASE",
        "SET_USER_GOAL", "SET_WORK_HOURS", "SHOW_DASHBOARD", "SNOOZE_REMINDER", "START_LEARNING",
        "SUGGESTED_TASKS", "SUGGESTION_REPORT", "TIMER_SET", "TIME_CHECK", "TODO_ADD", "TODO_DONE",
        "TOOK_BREAK", "TRACK_PROJECT", "UI_REPORT", "UNTRACK_PROJECT", "USER_GOALS_STATUS", "USER_PROJECTS",
        "WEEKLY_REVIEW", "WHAT_AM_I_DOING", "WHAT_DID_I_DO", "WHERE_DO_I_LIVE", "WORK_CONTINUE", "WORK_PREFS",
        "WORK_STATUS",
    ), "personal_info"),
    **dict.fromkeys((
        "UI_LIST_CONTROLS", "UI_READ_CONTROL", "VISION_ANALYZE_SCREEN", "WHAT_CAN_WE_DO_HERE",
    ), "screen_inspection"),
    **dict.fromkeys((
        "ACTIVE_FIND", "CREATE_PROJECT", "MCP_GIT_STATUS", "OPEN_AND_CONTINUE", "OPEN_APP", "OPEN_ROUTINE", "UI_TYPE_INTO",
        "WINDOW_FOCUS", "WINDOW_MAXIMIZE", "WINDOW_MINIMIZE", "WINDOW_RESTORE", "WINDOW_SNAP",
    ), "win_control"),
}


def intent_permission(name: str) -> str:
    explicit = _INTENT_ACTIONS.get(name)
    return explicit[0] if explicit else _INTENT_PERMISSIONS.get(name, "")


def intent_spec(intent: Intent) -> ToolSpec:
    """Describe a registered intent without matching text or running its handler."""
    defaults = _INTENT_ACTIONS.get(intent.name) or _CATEGORIES.get(intent.category)
    cls = (defaults or ("none", D))[1]
    permission = intent_permission(intent.name)
    if intent.risk == HIGH:
        cls = D
    elif cls in (R, N) and (intent.risk == MED or intent.explicit_confirmation):
        cls = I
    return ToolSpec(intent.name, "intent", cls, permission, intent.risk)


def spec_for(name: str) -> ToolSpec:
    spec = get(name) or OFFICE_SPECS.get(name)
    if spec is not None:
        return spec
    intent = REGISTRY.get(name)
    if intent is not None:
        return intent_spec(intent)
    return ToolSpec(name, "mcp", D, "none", MED)


_TIERS = ("low", "medium", "high", "forbidden")


def tier(spec: ToolSpec, args: Optional[Mapping[str, Any]] = None) -> str:
    """Describe risk before execution. Policy still checks live targets and grants.

    Overrides can raise the tier. Only a known read-only argument variant
    can relax a static classification.
    """
    args = args or {}
    cls = spec.action_class
    risk = spec.risk
    if cls == ActionClass.FORBIDDEN or spec.tier_override == "forbidden":
        return "forbidden"
    if (not spec.name or spec.adapter not in _SCHEMA_SOURCE or spec.permission not in PERMISSIONS
            or not isinstance(cls, ActionClass) or not isinstance(risk, Risk)
            or (spec.tier_override and spec.tier_override not in _TIERS)):
        return "high"

    if spec.name in {"shell_exec", "run_terminal_command", "TERMINAL_EXECUTE"} and cls == S:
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
            or spec.tier_override == "high" or (cls == C and spec.undo not in {"files", "browser", "window"})):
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
    from nikki.agent import gateway

    return gateway.authorize(spec_for(name), permissions) is None
