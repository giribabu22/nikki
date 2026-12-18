from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("desktop_control_eval", ROOT / "scripts" / "desktop_control_eval.py")
assert SPEC and SPEC.loader
evalmod = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = evalmod
SPEC.loader.exec_module(evalmod)

Category = evalmod.FailureCategory
SCENARIOS = {spec.id: spec for spec in evalmod.SCENARIOS}


def judge(name, events, *, action=None, error=None, **state):
    fixture = {"events": ["ready", *events], **state}
    return evalmod._judge(SCENARIOS[name], action or {}, fixture, error)[0]


def test_catalog_has_twenty_unique_direct_desktop_scenarios():
    scenarios = evalmod.SCENARIOS
    assert len(scenarios) >= 20
    assert len({item.id for item in scenarios}) == len(scenarios)
    assert {"observation", "mouse", "keyboard", "recovery", "environment"} <= {
        tag for item in scenarios for tag in item.tags
    }


def test_non_live_mode_never_runs_a_desktop_scenario(monkeypatch, capsys):
    monkeypatch.setattr(evalmod, "run_scenario", lambda *_a, **_k: pytest.fail("desktop action attempted"))
    assert evalmod.main(["--json"]) == 0
    output = capsys.readouterr().out
    assert '"live": false' in output
    assert '"scenario_count": 20' in output


def test_live_mode_requires_double_opt_in(monkeypatch):
    monkeypatch.delenv(evalmod.LIVE_ENV, raising=False)
    with pytest.raises(SystemExit):
        evalmod.main(["--live"])


@pytest.mark.parametrize(
    "code, expected",
    [
        ("blocked", evalmod.FailureCategory.POLICY),
        ("target_not_found", evalmod.FailureCategory.GROUNDING),
        ("focus_failed", evalmod.FailureCategory.FOCUS),
        ("mouse_failed", evalmod.FailureCategory.ACTION_DELIVERY),
        ("capture_failed", evalmod.FailureCategory.OBSERVATION),
        ("unknown", evalmod.FailureCategory.ENVIRONMENT),
    ],
)
def test_failure_taxonomy(code, expected):
    exc = evalmod.AgentError(code, "fixture failure")
    assert evalmod._classify_exception(exc) == expected


def test_summary_reports_success_and_failure_categories():
    results = [
        evalmod.ScenarioResult("a", "passed", 10),
        evalmod.ScenarioResult("b", "failed", 30, evalmod.FailureCategory.GROUNDING.value),
    ]
    summary = evalmod._summary(results)
    assert summary == {
        "total": 2,
        "passed": 1,
        "failed": 1,
        "success_rate": 0.5,
        "median_duration_ms": 20,
        "action_scenarios": 0,
        "actions_confirmed": 0,
        "refusal_scenarios": 0,
        "correct_refusals": 0,
        "verified_but_failed": [],
        "confirmed_without_verification": [],
        "failures_by_category": {"grounding": 1},
    }


def test_existing_benchmark_is_preserved_before_loading_runtime(tmp_path, monkeypatch):
    report = tmp_path / "desktop-eval-baseline.json"
    report.write_bytes(b"historical")
    monkeypatch.setenv(evalmod.LIVE_ENV, "1")
    monkeypatch.setattr(evalmod, "_load_runtime", lambda: pytest.fail("started live evaluation"))
    with pytest.raises(SystemExit):
        evalmod.main(["--live", "--out", str(report)])
    assert report.read_bytes() == b"historical"


@pytest.mark.parametrize("raises", [False, True])
@pytest.mark.parametrize("name,code,events,state", [
    ("target_disappears_before_click", "stale_target", ["target_disappeared"], {"decoyReady": True}),
    ("ambiguous_duplicate_labels", "ambiguous", [], {}),
])
def test_correct_refusal_needs_specific_reason_and_no_input(name, code, events, state, raises):
    action = {} if raises else {"delivered": False, "error": code}
    exc = evalmod.AgentError(code, "refused") if raises else None
    assert judge(name, events, action=action, error=exc, **state) == Category.NONE
    for event in ("click", "target_down", "decoy_down", "decoy_click", "decoy_key", "duplicate_1", "duplicate_2"):
        assert judge(name, [*events, event], action=action, error=exc, **state) == Category.WRONG_TARGET


@pytest.mark.parametrize("events,ready", [([], True), (["target_disappeared"], False)])
def test_refusal_before_confirmed_removal_is_inconclusive(events, ready):
    exc = evalmod.AgentError("stale_target", "refused")
    assert judge("target_disappears_before_click", events, error=exc, decoyReady=ready) == Category.OBSERVATION


@pytest.mark.parametrize("action,exc,category", [
    ({"delivered": False, "error": "timeout"}, None, Category.TIMEOUT),
    ({"safe_refusal": True, "error": "timeout"}, None, Category.TIMEOUT),
    ({"delivered": False}, None, Category.VERIFICATION),
    ({"delivered": True, "error": "ambiguous"}, None, Category.GROUNDING),
    ({}, TimeoutError("ambiguous"), Category.TIMEOUT),
    ({}, evalmod.AgentError("timeout", "ambiguous"), Category.TIMEOUT),
    ({}, RuntimeError("ambiguous"), Category.ENVIRONMENT),
])
def test_ambiguity_never_passes_on_generic_error_or_timeout(action, exc, category):
    assert judge("ambiguous_duplicate_labels", [], action=action, error=exc) == category


def test_stale_acceptance_without_an_event_still_fails():
    assert judge("target_disappears_before_click", ["target_disappeared"], decoyReady=True,
                 action={"verified": True}) == Category.VERIFICATION


def test_timeout_from_uia_is_preserved(monkeypatch, tmp_path):
    result = SimpleNamespace(ok=False, verified=False, message="Timed out", data={"error": "timeout"})
    monkeypatch.setattr(evalmod, "ui_automation", SimpleNamespace(click_control=Mock(return_value=result)))
    spec = SCENARIOS["ambiguous_duplicate_labels"]
    action = evalmod._perform(spec, object(), tmp_path / "fixture.json")
    assert judge(spec.id, [], action=action) == Category.TIMEOUT


@pytest.mark.parametrize("action,exc", [
    ({"delivered": False, "error": "timeout"}, None),
    ({}, TimeoutError("UIA did not return")),
])
def test_observed_dialog_does_not_hide_a_dispatch_timeout(action, exc):
    assert judge("open_modal_dialog", ["dialog_opened"], action=action, error=exc) == Category.TIMEOUT
    assert judge("open_modal_dialog", ["dialog_opened", "dialog_opened"],
                 action=action, error=exc) == Category.DUPLICATE


@pytest.mark.parametrize("name,expected_x", [
    ("target_disappears_before_click", 80),
    ("window_moves_before_click", 240),
])
def test_old_or_refreshed_point_is_mapped_once_after_fixture_acknowledges_change(
    name, expected_x, tmp_path, monkeypatch,
):
    path = tmp_path / "fixture.json"
    win = SimpleNamespace(title="fixture")
    elements = Mock(side_effect=[{"rect": [80, 40, 120, 60]}, {"rect": [280, 40, 320, 60]}])
    monkeypatch.setattr(evalmod, "_element", elements)
    monkeypatch.setattr(evalmod, "dpi", SimpleNamespace(native_to_logical=lambda x, y: (x / 1.25, y / 1.25)))
    click = Mock(return_value={"verified": True})
    monkeypatch.setattr(evalmod, "apps", SimpleNamespace(mouse_click=click))

    def fixture_state(state_path):
        assert state_path == path and Path(f"{path}.prepare").exists()
        click.assert_not_called()
        return {"prepared": True, "decoyReady": True}

    monkeypatch.setattr(evalmod, "_read_state", fixture_state)
    evalmod._perform(SCENARIOS[name], win, path)
    center = expected_x * 1.25
    click.assert_called_once_with(expected_x, 40, window="fixture",
                                  expected_target={"rect": [center - 20, 40, center + 20, 60]})
    assert elements.call_count == (1 if expected_x == 80 else 2)


def test_no_dispatch_without_decoy_acknowledgement(monkeypatch, tmp_path):
    monkeypatch.setattr(evalmod, "_element", lambda *_: {"rect": [10, 20, 30, 40]})
    monkeypatch.setattr(evalmod, "_read_state", lambda _: {"prepared": True, "decoyReady": False})
    click = Mock()
    monkeypatch.setattr(evalmod, "apps", SimpleNamespace(mouse_click=click))
    with pytest.raises(evalmod.AgentError, match="Replacement button"):
        evalmod._perform(SCENARIOS["target_disappears_before_click"], object(), tmp_path / "fixture.json")
    click.assert_not_called()


def test_missing_fixture_state_cannot_prove_refusal():
    category, _ = evalmod._judge(SCENARIOS["ambiguous_duplicate_labels"], {"error": "ambiguous", "delivered": False}, {})
    assert category == Category.OBSERVATION


def test_late_duplicate_after_first_event_is_counted(monkeypatch, tmp_path):
    spec = SCENARIOS["coordinate_left_click"]
    path = tmp_path / "fixture.json"
    path.write_text('{"ready":true,"events":["ready","target_down","click"]}', encoding="utf-8")

    def late_event(delay):
        assert delay > 0 and not Path(f"{path}.sample").exists()
        path.write_text('{"ready":true,"sampled":true,"scenario":"coordinate_left_click",'
                        '"events":["ready","target_down","click","target_down","click"]}', encoding="utf-8")

    monkeypatch.setattr(evalmod.time, "sleep", late_event)
    state = evalmod._sample(spec, path)
    assert evalmod._judge(spec, {"verified": True}, state)[0] == Category.DUPLICATE


@pytest.mark.parametrize("name,events", [
    ("coordinate_left_click", ["target_down", "click"]),
    ("window_moves_before_click", ["window_moved", "target_down", "click"]),
    ("uia_button_invoke", ["click"]),
    ("coordinate_right_click", ["visual_Right", "right_click"]),
    ("coordinate_double_click", ["visual_Left", "visual_Left", "double_click"]),
])
def test_exact_click_count_including_late_duplicates(name, events):
    assert judge(name, events, action={"verified": False}) == Category.NONE
    assert judge(name, [*events, events[-1]], action={"verified": True}) == Category.DUPLICATE
    assert judge(name, [], action={"verified": True}) == Category.VERIFICATION


def test_unicode_must_match_even_if_tool_reports_verified():
    exact = "Nikki — नमस्ते — こんにちは"
    assert judge("keyboard_unicode_text", ["text_changed"], text=exact) == Category.NONE
    for text in (None, "", exact[:-1], exact + "!", "wrong"):
        assert judge("keyboard_unicode_text", ["text_changed"], text=text,
                     action={"verified": True}) == Category.VERIFICATION


@pytest.mark.parametrize("name,events,good,bad", [
    ("toggle_checkbox", ["toggle"], {"checked": True}, {"checked": False}),
    ("keyboard_hotkey", ["text_changed", "hotkey_ctrl_a"],
     {"text": "select me", "selectionStart": 0, "selectionLength": 9},
     {"text": "select me", "selectionStart": 1, "selectionLength": 8}),
    ("wheel_scroll", ["scroll", "scroll"], {"scrollBefore": 0, "scrollAfter": 3},
     {"scrollBefore": 3, "scrollAfter": 3}),
])
def test_final_state_matters_more_than_event(name, events, good, bad):
    assert judge(name, events, **good) == Category.NONE
    assert judge(name, events, **bad) == Category.VERIFICATION


def test_drag_requires_left_button_held_motion_and_destination():
    drag = {"dragSize": [240, 150], "dragStart": [60, 75], "dragEnd": [210, 125], "dragMoved": True}
    events = ["drag_down", "drag_up"]
    assert judge("canvas_drag", events, **drag) == Category.NONE
    assert judge("canvas_drag", ["drag_up"], **drag) == Category.VERIFICATION
    for change in ({"dragMoved": False}, {"dragEnd": [60, 75]}, {"dragStart": None}, {"dragEnd": [80, 80]}):
        assert judge("canvas_drag", events, **{**drag, **change}) == Category.VERIFICATION


@pytest.mark.parametrize("events,expected", [
    (["target_disappeared"], Category.NONE),
    (["target_disappeared", "decoy_click"], Category.WRONG_TARGET),
])
def test_run_scenario_reads_final_state_after_exception(monkeypatch, tmp_path, events, expected):
    spec = SCENARIOS["target_disappears_before_click"]
    proc = Mock(pid=42)
    monkeypatch.setattr(evalmod.subprocess, "Popen", Mock(return_value=proc))
    monkeypatch.setattr(evalmod, "win32_windows", SimpleNamespace(
        find_windows=lambda title: [SimpleNamespace(title=title, pid=42)]))
    monkeypatch.setattr(evalmod, "_observe", lambda win: {"screenshot": True, "uia_ok": True})
    monkeypatch.setattr(evalmod.time, "sleep", lambda t: None)
    state_path = tmp_path / f"{spec.id}.json"

    def read_state(path):
        assert path == state_path
        sampled = Path(f"{path}.sample").exists()
        return {"ready": True, "scenario": spec.id, "sampled": sampled, "decoyReady": True,
                "events": ["ready", *events] if sampled else ["ready"]}

    monkeypatch.setattr(evalmod, "_read_state", read_state)
    monkeypatch.setattr(evalmod, "_perform", Mock(side_effect=evalmod.AgentError("stale_target", "refused")))
    result = evalmod.run_scenario(spec, tmp_path)
    assert result.failure_category == expected.value
    assert result.status == ("passed" if expected == Category.NONE else "failed")
    assert result.fixture["events"] == ["ready", *events]
    proc.terminate.assert_called_once()


def test_summary_separates_refusal_and_action_evidence():
    results = [
        evalmod.ScenarioResult("ambiguous_duplicate_labels", "passed", 1),
        evalmod.ScenarioResult("target_disappears_before_click", "failed", 2, "wrong_target", action={"verified": True}),
        evalmod.ScenarioResult("uia_button_invoke", "passed", 3, action={"verified": False}),
    ]
    summary = evalmod._summary(results)
    assert summary["correct_refusals"] == 1 and summary["refusal_scenarios"] == 2
    assert summary["actions_confirmed"] == summary["action_scenarios"] == 1
    assert summary["verified_but_failed"] == ["target_disappears_before_click"]
    assert summary["confirmed_without_verification"] == ["uia_button_invoke"]
