import re
from pathlib import Path

import pytest

from nikki.agent import tool_registry as reg
from nikki.agent.schemas import ActionClass, AgentAction

ROOT = Path(__file__).resolve().parents[1]


def _planner_tool_names():
    from nikki.agent import control
    from nikki.ai import planner

    defs = list(planner.TOOL_DEFINITIONS) + list(planner._GOLD_TOOL_DEFINITIONS) + list(planner._ui_tool_definitions())
    defs.append(control.RUN_WEB_TASK_TOOL)
    return {d["function"]["name"] for d in defs}


def _mcp_server_tool_names():
    found = set()
    for path in (ROOT / "nikki" / "core" / "mcp" / "servers").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        found.update(re.findall(r"@server\.tool\(\)\s*\n\s*(?:async\s+)?def\s+(\w+)", text))
    return found


def _every_offered_tool():
    from nikki.agent.adapters import BROWSER_SCHEMAS, LOCAL_SCHEMAS
    from nikki.agent.user_browser import SCHEMAS as USER_BROWSER_SCHEMAS
    from nikki.core.mcp.security.risk_engine import _TOOL_RISK_MAP

    return (_planner_tool_names() | set(BROWSER_SCHEMAS) | set(LOCAL_SCHEMAS) | set(USER_BROWSER_SCHEMAS)
            | _mcp_server_tool_names() | set(_TOOL_RISK_MAP))


def test_the_server_scan_finds_tools():
    names = _mcp_server_tool_names()
    assert {"kill_process", "get_git_status", "open_url_in_browser"} <= names


def test_every_tool_nikki_can_offer_has_a_spec():
    missing = sorted(n for n in _every_offered_tool() if reg.get(n) is None)
    assert not missing, f"add to nikki/agent/tool_registry.py: {missing}"


def test_every_spec_has_a_class_and_a_known_permission():
    for spec in reg.SPECS.values():
        assert isinstance(spec.action_class, ActionClass) and spec.action_class != ActionClass.FORBIDDEN, spec.name
        assert spec.permission in reg.PERMISSIONS, spec.name


def test_no_spec_names_a_tool_that_no_longer_exists():
    rules_only = {s.name for s in reg.SPECS.values() if s.adapter == "browser" and not s.schema}
    assert not rules_only & _every_offered_tool()
    stale = sorted(set(reg.SPECS) - _every_offered_tool() - rules_only)
    assert not stale, f"remove from nikki/agent/tool_registry.py: {stale}"


def test_mcp_risk_matches_what_the_executor_confirms():
    from nikki.core.mcp.security.risk_engine import RiskMode, _TOOL_RISK_MAP

    for name, mode in _TOOL_RISK_MAP.items():
        expected = reg.LOW if mode == RiskMode.READ_ONLY else reg.MED
        assert reg.get(name).risk == expected, name


def test_planner_risk_matches_the_intent_it_runs():
    from nikki.ai import planner
    from nikki.automation import commands
    from nikki.automation.command_intents import register_all_intents
    from nikki.core.intents import REGISTRY

    register_all_intents(commands)
    p = planner.AIPlanner.__new__(planner.AIPlanner)
    checked = 0
    for d in list(planner.TOOL_DEFINITIONS) + list(planner._ui_tool_definitions()):
        f = d["function"]
        args = {}
        for key, prop in f.get("parameters", {}).get("properties", {}).items():
            if prop.get("type") in ("integer", "number"):
                args[key] = 50
            else:
                args[key] = "notepad" if "app" in key else "chrome" if ("window" in key or "title" in key) else "test thing"
        cmd = p._map_tool_to_command(f["name"], args)
        matched = REGISTRY.match(cmd) if cmd else None
        if matched is None:
            continue
        checked += 1
        assert reg.get(f["name"]).risk == matched[0].risk, f["name"]
    assert checked >= 40


def test_unknown_tools_are_treated_as_destructive():
    spec = reg.spec_for("some_external_tool")
    assert spec.action_class == ActionClass.DESTRUCTIVE and spec.risk == reg.MED


def test_permissions_gate_by_the_spec():
    assert not reg.allowed("get_weather", {})
    assert reg.allowed("get_weather", {"network_lookup": True})
    assert not reg.allowed("kill_process", {"win_control": False})
    assert reg.allowed("kill_process", {"win_control": True})
    assert not reg.allowed("browser_click", {"browser_agent": False})


@pytest.mark.parametrize("tool,args,cls,needs_approval", [
    ("detailed_system_summary", {}, ActionClass.READ, False),
    ("organize_downloads", {"dry_run": True}, ActionClass.INPUT, False),
    ("organize_downloads", {"dry_run": False}, ActionClass.INPUT, False),
    ("flush_dns_cache", {}, ActionClass.SYSTEM, True),
    ("toggle_microphone_mute", {}, ActionClass.SYSTEM, True),
    ("kill_process", {"pid": 4242}, ActionClass.DESTRUCTIVE, True),
    ("some_external_tool", {}, ActionClass.DESTRUCTIVE, True),
])
def test_the_agent_policy_reads_the_spec(tool, args, cls, needs_approval):
    from nikki.agent.policy import classify
    from nikki.agent.policy_file import AgentPolicy

    decision = classify(AgentAction("windows", tool, args), policy=AgentPolicy())
    assert decision.action_class == cls
    assert decision.needs_approval == needs_approval


def test_the_planner_does_not_offer_tools_whose_switch_is_off(monkeypatch):
    from nikki.ai import planner
    from nikki.core import permissions

    base = dict(permissions.DEFAULT_PERMISSIONS)
    monkeypatch.setattr(permissions, "get_all_permissions", lambda: dict(base))
    offered = {t["function"]["name"] for t in planner.tool_definitions("")}
    assert {"set_reminder", "focus_window"} <= offered
    base.update(personal_info=False, win_control=False)
    offered = {t["function"]["name"] for t in planner.tool_definitions("")}
    assert "set_reminder" not in offered and "focus_window" not in offered
    assert "get_weather" not in offered
    base.update(network_lookup=True)
    offered = {t["function"]["name"] for t in planner.tool_definitions("")}
    assert "get_weather" in offered


def test_phase1_browser_and_windows_specs_registered():
    for name in ("browser_scroll", "browser_hover", "browser_wait", "browser_screenshot"):
        assert reg.get(name).permission == "browser_agent"
    assert reg.get("browser_screenshot").action_class == ActionClass.READ and reg.get("browser_screenshot").risk == reg.LOW
    for name in ("list_windows", "app_inspect", "window_manage", "app_hotkey", "app_send_keys"):
        assert reg.get(name).permission == "win_control"
    assert reg.get("app_hotkey").risk == reg.MED and reg.get("app_send_keys").risk == reg.MED
    assert reg.get("window_manage").risk == reg.LOW


def test_phase1_extended_specs_exposed_cleanly():
    expected = {
        "app_snapshot": (ActionClass.READ, "win_control"),
        "app_screenshot": (ActionClass.READ, "win_control"),
        "mouse_click": (ActionClass.INPUT, "win_control"),
        "mouse_double_click": (ActionClass.INPUT, "win_control"),
        "mouse_drag": (ActionClass.INPUT, "win_control"),
        "mouse_scroll": (ActionClass.INPUT, "win_control"),
        "write_file": (ActionClass.INPUT, "personal_info"),
        "edit_file": (ActionClass.CONSEQUENTIAL, "personal_info"),
        "shell_exec": (ActionClass.SYSTEM, "win_control"),
    }
    merged = reg.all_specs()
    for name, (cls, perm) in expected.items():
        spec = reg.get(name)
        assert spec is not None, name
        assert spec.action_class == cls
        assert spec.permission == perm
        assert spec.permission in reg.PERMISSIONS
        assert reg.spec_for(name) == spec
        assert name in merged
    assert not reg.allowed("shell_exec", {"win_control": False})
    assert reg.allowed("shell_exec", {"win_control": True})
    assert not reg.allowed("write_file", {"personal_info": False})
    assert reg.allowed("write_file", {"personal_info": True})


def test_phase2_browser_and_user_browser_specs_registered():
    browser_expected = {
        "browser_click_at": (ActionClass.CONSEQUENTIAL, "browser_agent", reg.LOW),
        "browser_double_click": (ActionClass.CONSEQUENTIAL, "browser_agent", reg.LOW),
        "browser_right_click": (ActionClass.CONSEQUENTIAL, "browser_agent", reg.LOW),
        "browser_drag": (ActionClass.INPUT, "browser_agent", reg.LOW),
    }
    for name, (cls, perm, risk) in browser_expected.items():
        spec = reg.get(name)
        assert spec is not None, name
        assert spec.action_class == cls and spec.permission == perm and spec.risk == risk

    ub_expected = {
        "mybrowser_screenshot": (ActionClass.READ, "browser_tabs", reg.LOW),
        "mybrowser_wait": (ActionClass.READ, "browser_tabs", reg.LOW),
        "mybrowser_hover": (ActionClass.NAVIGATE, "browser_tabs", reg.LOW),
        "mybrowser_scroll": (ActionClass.NAVIGATE, "browser_tabs", reg.LOW),
        "mybrowser_select": (ActionClass.INPUT, "browser_tabs", reg.MED),
    }
    for name, (cls, perm, risk) in ub_expected.items():
        spec = reg.get(name)
        assert spec is not None, name
        assert spec.action_class == cls and spec.permission == perm and spec.risk == risk


def test_phase5_package_install_spec_and_schema():
    from nikki.agent.adapters import LOCAL_SCHEMAS, WindowsAdapter

    spec = reg.get("package_install")
    assert spec is not None
    assert spec.adapter == "windows"
    assert spec.action_class == ActionClass.SYSTEM
    assert spec.permission == "win_control"
    assert spec.risk == reg.HIGH
    assert not reg.allowed("package_install", {"win_control": False})
    assert reg.allowed("package_install", {"win_control": True})
    assert "package_install" in LOCAL_SCHEMAS
    assert "package_install" in WindowsAdapter().local


def test_overlay_tools_specs_registered():
    from nikki.agent.adapters import LOCAL_SCHEMAS, OVERLAY_SCHEMAS

    expected = (
        "overlay_circle",
        "overlay_arrow",
        "overlay_pointer",
        "overlay_checklist",
        "overlay_text",
        "overlay_style",
        "overlay_clear",
    )
    for name in expected:
        spec = reg.get(name)
        assert spec is not None, name
        assert spec.adapter == "overlay"
        assert spec.action_class == ActionClass.READ
        assert spec.permission == "none"
        assert spec.risk == reg.LOW
        assert reg.allowed(name, {}) is True
        assert name in OVERLAY_SCHEMAS and name in LOCAL_SCHEMAS
    assert set(reg.names("overlay")) == set(expected)
