from __future__ import annotations

import pytest

from scenarios.catalog import build_scenarios


SCENARIOS = build_scenarios()


def test_scenario_catalog_has_68_goals():
    assert len(SCENARIOS) == 68
    domains = {s.domain for s in SCENARIOS}
    assert domains == {"web", "files", "apps", "mixed", "safety"}


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s.id for s in SCENARIOS])
def test_scenario_passes(scenario, tmp_path, request):
    if scenario.domain in {"web", "mixed"}:
        request.getfixturevalue("web_task_permission")
        request.getfixturevalue("network_lookup_permission")
    ctx = {"tmp": tmp_path, "n": 0}
    ok, detail = scenario.check(ctx)
    assert ok, f"{scenario.id} failed: {detail}"
