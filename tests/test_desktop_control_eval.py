from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

import pytest


ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("desktop_control_eval", ROOT / "scripts" / "desktop_control_eval.py")
assert SPEC and SPEC.loader
evalmod = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = evalmod
SPEC.loader.exec_module(evalmod)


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
        "median_duration_ms": 30,
        "failures_by_category": {"grounding": 1},
    }
