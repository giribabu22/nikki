from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nikki.ai import capabilities, request_router as rr


def _skill_tool() -> dict:
    return {
        "type": "function",
        "function": {
            "name": "use_skill",
            "description": "Use one of these other Nikki abilities.",
            "parameters": {
                "type": "object",
                "properties": {
                    "skill": {"type": "string", "enum": ["BATTERY_STATUS"]},
                    "command": {"type": "string"},
                },
                "required": ["skill", "command"],
            },
        },
    }


@pytest.mark.usefixtures("network_lookup_permission")
@pytest.mark.parametrize(
    "utterance,expected_tool",
    [
        ("open spotify", "open_app"),
        ("set a timer for 5 minutes", "set_reminder"),
        ("volume up", "control_volume"),
        ("turn on dark mode", "focus_mode"),
        ("take a screenshot", "take_screenshot"),
        ("remember I like tea", "remember_fact"),
        ("search the web for python", "web_search"),
        ("lock the workstation", "lock_workstation"),
        ("switch browser tab to github", "switch_browser_tab"),
        ("snap window left", "snap_window"),
    ],
)
def test_specific_requests_narrow_and_keep_expected_tool(monkeypatch, utterance, expected_tool):
    monkeypatch.delenv("NIKKI_ROUTER_SHORTLIST", raising=False)
    monkeypatch.delenv("NIKKI_ROUTER_SHORTLIST_LIMIT", raising=False)
    full = rr.route_tools()
    assert len(full) == 43

    short = rr.shortlist_tools(utterance, full)
    names = [t["function"]["name"] for t in short]

    assert len(short) <= 12
    assert len(short) < len(full)
    assert expected_tool in names


@pytest.mark.usefixtures("network_lookup_permission")
def test_shortlist_preserves_original_order_and_byte_identical_schemas():
    full = rr.route_tools()
    index_by_name = {t["function"]["name"]: i for i, t in enumerate(full)}
    raw_by_name = {
        t["function"]["name"]: json.dumps(t, ensure_ascii=False, sort_keys=False)
        for t in full
    }

    short_a = rr.shortlist_tools("open spotify", full)
    short_b = rr.shortlist_tools("open spotify", full)

    indices = [index_by_name[t["function"]["name"]] for t in short_a]
    assert indices == sorted(indices)
    assert json.dumps(short_a, ensure_ascii=False) == json.dumps(short_b, ensure_ascii=False)
    for tool in short_a:
        name = tool["function"]["name"]
        assert json.dumps(tool, ensure_ascii=False, sort_keys=False) == raw_by_name[name]


@pytest.mark.usefixtures("network_lookup_permission")
def test_use_skill_tool_is_always_retained_when_present():
    full = rr.route_tools()
    skill = _skill_tool()
    with_skill = full + [skill]

    short = rr.shortlist_tools("open spotify", with_skill, limit=8)
    assert len(short) == 8
    assert short[-1] is skill
    assert "open_app" in [t["function"]["name"] for t in short]

    with_skill_front = [skill] + full
    short_front = rr.shortlist_tools("volume up", with_skill_front, limit=6)
    assert len(short_front) == 6
    assert short_front[0] is skill
    assert "control_volume" in [t["function"]["name"] for t in short_front]


@pytest.mark.usefixtures("network_lookup_permission")
@pytest.mark.parametrize(
    "text,context",
    [
        ("", ""),
        ("   ", ""),
        ("tell me a joke", ""),
        ("what time is it", ""),
        ("do it again", ""),
        ("open it", "launch spotify"),
        ("play that song", "we talked about jazz"),
        ("close this", "open notepad"),
    ],
)
def test_recall_safe_fallback_returns_full_tool_list(text, context):
    full = rr.route_tools()
    result = rr.shortlist_tools(text, full, context=context)
    assert result == full
    assert len(result) == len(full)


@pytest.mark.usefixtures("network_lookup_permission")
@pytest.mark.parametrize("value", ["0", "false", "FALSE", "no", "off"])
def test_env_kill_switch_disables_shortlisting(monkeypatch, value):
    monkeypatch.setenv("NIKKI_ROUTER_SHORTLIST", value)
    full = rr.route_tools()
    assert rr.shortlist_tools("open spotify", full) == full


@pytest.mark.usefixtures("network_lookup_permission")
def test_env_limit_override_and_invalid_values(monkeypatch):
    monkeypatch.delenv("NIKKI_ROUTER_SHORTLIST", raising=False)
    full = rr.route_tools()

    monkeypatch.setenv("NIKKI_ROUTER_SHORTLIST_LIMIT", "6")
    assert len(rr.shortlist_tools("open spotify", full)) == 6

    for bad in ("3", "0", "-5", "abc", ""):
        monkeypatch.setenv("NIKKI_ROUTER_SHORTLIST_LIMIT", bad)
        assert len(rr.shortlist_tools("open spotify", full)) == 12


@pytest.mark.usefixtures("network_lookup_permission")
def test_shortlist_never_warms_or_calls_scored_when_not_ready(monkeypatch):
    full = rr.route_tools()
    monkeypatch.setattr(capabilities, "semantic_ready", lambda: False)
    monkeypatch.setattr(
        capabilities,
        "warm",
        lambda *a, **k: pytest.fail("shortlist_tools must never warm embeddings"),
    )
    monkeypatch.setattr(
        capabilities,
        "scored",
        lambda *a, **k: pytest.fail("shortlist_tools must not call scored() when not ready"),
    )

    short = rr.shortlist_tools("take a screenshot", full)
    assert "take_screenshot" in [t["function"]["name"] for t in short]


@pytest.mark.usefixtures("network_lookup_permission")
def test_shortlist_reuses_scored_when_semantic_ready(monkeypatch):
    full = rr.route_tools()
    called = []
    monkeypatch.setattr(capabilities, "semantic_ready", lambda: True)
    monkeypatch.setattr(
        capabilities,
        "warm",
        lambda *a, **k: pytest.fail("shortlist_tools must never warm embeddings"),
    )

    def _fake_scored(text, context=""):
        called.append((text, context))
        return [
            (
                0.85,
                SimpleNamespace(
                    name="SYSTEM_LOCK",
                    description="Lock the Windows workstation screen",
                ),
            )
        ]

    monkeypatch.setattr(capabilities, "scored", _fake_scored)

    short = rr.shortlist_tools("secure my pc please", full, limit=4)
    assert called == [("secure my pc please", "")]
    assert "lock_workstation" in [t["function"]["name"] for t in short]


@pytest.mark.usefixtures("network_lookup_permission")
def test_decide_uses_shortlisted_tools_keeps_skill_and_logs_reduction(monkeypatch):
    skill = _skill_tool()
    monkeypatch.setattr(rr, "_skill_tool", lambda text, context="": skill)
    events = []
    monkeypatch.setattr(rr.debug_log, "log", lambda cat, **fields: events.append((cat, fields)))

    seen_tools: list[dict] = []

    def _fake_chat(model, messages, tools, timeout):
        seen_tools.extend(tools)
        return {"tool_calls": [{"function": {"name": "take_screenshot", "arguments": {}}}]}

    decision = rr.decide("take a screenshot", model="fake", chat_fn=_fake_chat, require_loaded=False)
    assert decision is not None
    assert (decision.kind, decision.tool) == ("tool", "take_screenshot")

    seen_names = [t["function"]["name"] for t in seen_tools]
    assert len(seen_tools) == 12
    assert "take_screenshot" in seen_names
    assert "use_skill" in seen_names

    shortlist_events = [f for cat, f in events if cat == "ai_router" and f.get("action") == "shortlist"]
    assert shortlist_events == [{"action": "shortlist", "before": 44, "after": 12}]


@pytest.mark.usefixtures("network_lookup_permission")
def test_route_tools_still_returns_full_list_unchanged():
    full = rr.route_tools()
    assert len(full) == 43
    names = {t["function"]["name"] for t in full}
    assert {"open_app", "play_music", "run_task", "zoom_browser"} <= names
