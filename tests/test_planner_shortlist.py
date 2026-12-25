"""Unit tests for deterministic planner tool shortlisting (P5-R6)."""
from __future__ import annotations

import copy
import json

import pytest

from nikki.ai import planner
from nikki.ai.planner import TOOL_DEFINITIONS, _shortlist_tools, tool_definitions
from nikki.core import permissions


def _names(tools: list[dict]) -> list[str]:
    return [t["function"]["name"] for t in tools]


def test_narrow_queries_reduce_count_and_retain_expected_tools(monkeypatch):
    monkeypatch.delenv("NIKKI_PLANNER_SHORTLIST", raising=False)
    monkeypatch.delenv("NIKKI_PLANNER_SHORTLIST_LIMIT", raising=False)

    cases = [
        ("remind me to call Alex tomorrow at 9 am", {"set_reminder", "list_reminders"}),
        ("open notepad and save the file", {"open_app", "save_file"}),
        ("switch to the github tab in chrome", {"switch_browser_tab", "list_browser_tabs"}),
        ("start a senior system design mock interview", {"start_interview"}),
        ("what is my cpu and battery status", {"system_status"}),
        ("help me plan today and list my tasks", {"plan_today", "list_tasks"}),
        ("compare laptop prices online", {"run_task"}),
    ]
    for query, expected in cases:
        shortlisted = tool_definitions(query)
        names = set(_names(shortlisted))
        assert len(shortlisted) <= 16, f"{query!r} returned {len(shortlisted)} tools: {names}"
        missing = expected - names
        assert not missing, f"{query!r} missing {missing} from {names}"


def test_permitted_is_strictly_preserved_in_shortlist(monkeypatch):
    base = dict(permissions.DEFAULT_PERMISSIONS)
    base.update(personal_info=False, win_control=False, network_lookup=False, browser_tabs=False)
    monkeypatch.setattr(permissions, "get_all_permissions", lambda: dict(base))
    monkeypatch.delenv("NIKKI_PLANNER_SHORTLIST", raising=False)

    rem_names = set(_names(tool_definitions("remind me to call Alex tomorrow at 9 am")))
    assert "set_reminder" not in rem_names
    assert "list_reminders" not in rem_names

    win_names = set(_names(tool_definitions("open notepad and switch to the github tab in chrome")))
    assert "focus_window" not in win_names
    assert "switch_browser_tab" not in win_names
    assert "save_file" not in win_names

    net_names = set(_names(tool_definitions("what is the weather in Tokyo and search wikipedia")))
    assert "get_weather" not in net_names
    assert "web_search" not in net_names


def test_byte_stable_original_order_and_identical_schemas():
    pool = copy.deepcopy(TOOL_DEFINITIONS)
    baseline_by_name = {t["function"]["name"]: json.dumps(t, sort_keys=True) for t in pool}
    original_index = {t["function"]["name"]: idx for idx, t in enumerate(pool)}

    first = _shortlist_tools("switch to the github tab in chrome", pool, limit=12)
    second = _shortlist_tools("switch to the github tab in chrome", pool, limit=12)

    assert len(first) <= 12
    assert first == second
    assert json.dumps(first) == json.dumps(second)

    indices = [original_index[t["function"]["name"]] for t in first]
    assert indices == sorted(indices), "shortlist must preserve original index order"
    for tool in first:
        name = tool["function"]["name"]
        assert json.dumps(tool, sort_keys=True) == baseline_by_name[name]


def test_empty_and_no_match_queries_fall_back_to_full_permitted_list():
    pool = list(TOOL_DEFINITIONS)
    assert _shortlist_tools("", pool, limit=10) == pool
    assert _shortlist_tools("   \t\n  ", pool, limit=10) == pool
    assert _shortlist_tools("xyzzy qwerty florb", pool, limit=10) == pool
    assert _shortlist_tools("hello there friend", pool, limit=10) == pool
    # Recall-safe short-circuit when pool already fits within limit
    assert _shortlist_tools("open notepad", pool[:8], limit=10) == pool[:8]


@pytest.mark.parametrize("flag", ["0", "false", "FALSE", "no", "off"])
def test_kill_switch_disables_shortlisting(monkeypatch, flag):
    monkeypatch.setenv("NIKKI_PLANNER_SHORTLIST", flag)
    pool = list(TOOL_DEFINITIONS)
    assert _shortlist_tools("switch to the github tab in chrome", pool, limit=8) == pool

    # End-to-end through tool_definitions()
    offered = tool_definitions("open notepad, save a note, and add a todo")
    assert len(offered) > 16


def test_limit_env_override_and_minimum_floor(monkeypatch):
    monkeypatch.delenv("NIKKI_PLANNER_SHORTLIST", raising=False)
    monkeypatch.setenv("NIKKI_PLANNER_SHORTLIST_LIMIT", "8")
    pool = list(TOOL_DEFINITIONS)
    res = _shortlist_tools("open notepad and switch to chrome tab and save file", pool)
    assert len(res) <= 8

    # Floor enforced at >= 6
    monkeypatch.setenv("NIKKI_PLANNER_SHORTLIST_LIMIT", "2")
    res_floor = _shortlist_tools("open notepad and switch to chrome tab and save file", pool)
    assert len(res_floor) <= 6
    assert len(res_floor) >= 4

    # Invalid env value falls back to default (16)
    monkeypatch.setenv("NIKKI_PLANNER_SHORTLIST_LIMIT", "not-a-number")
    res_invalid = _shortlist_tools("open notepad and switch to chrome tab and save file", pool)
    assert len(res_invalid) <= 16


def test_core_helper_tools_retained_when_present():
    pool = list(TOOL_DEFINITIONS)
    res = _shortlist_tools("what is my cpu and battery status", pool, limit=8)
    names = set(_names(res))
    assert "system_status" in names
    assert "ask_user" in names
    assert "propose_later" in names

    # If core tools are absent (e.g. filtered out by permissions), they are not added back
    no_core = [t for t in pool if t["function"]["name"] not in {"ask_user", "propose_later"}]
    res_no_core = _shortlist_tools("what is my cpu and battery status", no_core, limit=8)
    no_core_names = set(_names(res_no_core))
    assert "ask_user" not in no_core_names
    assert "propose_later" not in no_core_names
    assert "system_status" in no_core_names


def test_todo_hyphen_and_enum_parameter_matching():
    pool = list(TOOL_DEFINITIONS)
    todo_names = set(_names(_shortlist_tools("to-do", pool, limit=8)))
    assert "add_todo" in todo_names

    trivia_names = set(_names(_shortlist_tools("trivia", pool, limit=8)))
    assert "play_game" in trivia_names


def test_shortlist_never_calls_unpermitted_tools_in_planner(monkeypatch):
    monkeypatch.delenv("NIKKI_PLANNER_SHORTLIST", raising=False)
    monkeypatch.setattr(planner, "_permitted", lambda tools: [t for t in tools if t["function"]["name"] != "set_reminder"])
    res = tool_definitions("remind me to call Alex tomorrow")
    names = set(_names(res))
    assert "set_reminder" not in names
    assert "list_reminders" in names
