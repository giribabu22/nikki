from __future__ import annotations



from nikki.agent import policy_file, tool_registry
from nikki.agent.adapters import LOCAL_SCHEMAS, WindowsAdapter
from nikki.agent.policy import classify
from nikki.agent.schemas import ActionClass, AgentAction


def test_core_desktop_tools_are_registered_classified_and_offered():
    names = {
        "mouse_move",
        "mouse_right_click",
        "mouse_triple_click",
        "app_scroll",
        "app_wait",
        "screen_info",
    }
    offered = {schema["function"]["name"] for schema in WindowsAdapter().tool_schemas()}
    assert names <= set(LOCAL_SCHEMAS)
    assert names <= offered
    assert names <= set(tool_registry.PHASE1_SPECS)
    assert {tool_registry.get(name).adapter for name in names} == {"windows"}

    desktop_policy = policy_file.AgentPolicy(desktop_needs_approval=False)
    for name in ("app_wait", "screen_info"):
        decision = classify(AgentAction("windows", name, {"window": "Notepad"}), policy=desktop_policy)
        assert decision.allowed and not decision.needs_approval and decision.action_class == ActionClass.READ
    for name, args in (
        ("mouse_move", {"x": 1, "y": 2}),
        ("mouse_right_click", {"x": 1, "y": 2}),
        ("mouse_triple_click", {"x": 1, "y": 2}),
        ("app_scroll", {"window": "Notepad", "delta": -1}),
    ):
        decision = classify(AgentAction("windows", name, args), policy=desktop_policy)
        assert decision.allowed and not decision.needs_approval and decision.action_class == ActionClass.INPUT


def test_default_launch_apps_include_follow_on_catalog():
    expected = {
        "Chrome", "Edge", "Firefox", "Discord", "Slack", "Zoom", "VLC", "OBS Studio",
        "Figma", "GIMP", "Notion", "Obsidian",
    }
    assert expected <= set(policy_file.DEFAULT_LAUNCH_APPS)
    for sensitive in ("Task Manager", "Windows Terminal", "Git Bash"):
        assert sensitive not in policy_file.DEFAULT_LAUNCH_APPS
