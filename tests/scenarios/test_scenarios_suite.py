from __future__ import annotations

import pytest

from scenarios.catalog import build_scenarios


SCENARIOS = build_scenarios()


def test_scenario_catalog_has_60_goals():
    assert len(SCENARIOS) == 60
    domains = {s.domain for s in SCENARIOS}
    assert domains == {"web", "files", "apps", "mixed"}


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s.id for s in SCENARIOS])
def test_scenario_passes(scenario, tmp_path):
    ctx = {"tmp": tmp_path, "n": 0}
    ok, detail = scenario.check(ctx)
    assert ok, f"{scenario.id} failed: {detail}"
