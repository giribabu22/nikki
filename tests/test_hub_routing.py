from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from nikki.ui import ui_hub_routing as hr


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def recorded():
    return {"env": [], "warm": 0, "feedback": []}


def _section(app, recorded, info, entries=()):
    def warm():
        recorded["warm"] += 1

    return hr.DecideSection(
        status=lambda: dict(info), recent=lambda: list(entries), warm=warm,
        save_env=lambda k, v: recorded["env"].append((k, v)), feedback=recorded["feedback"].append,
        background=False,
    )


def test_status_lines_say_what_decides():
    assert hr.status_line({"on": False}).startswith("Off")
    assert "5.5 GB" in hr.status_line({"on": True, "model": ""})
    assert hr.status_line({"on": True, "model": "qwen2.5:7b-instruct", "loaded": True}).startswith("qwen2.5:7b-instruct is ready")
    assert "first use" in hr.status_line({"on": True, "model": "qwen2.5:7b-instruct", "loaded": False})


def test_the_switch_saves_the_setting(app, recorded):
    s = _section(app, recorded, {"on": True, "model": "m", "loaded": True})
    assert s.switch.isChecked()
    s.switch.setChecked(False)
    assert recorded["env"] == [("NIKKI_AI_FIRST", "false")]


def test_load_now_shows_only_when_the_model_is_not_loaded(app, recorded):
    s = _section(app, recorded, {"on": True, "model": "m", "loaded": False})
    assert not s.warm_btn.isHidden()
    s.warm_btn.click()
    assert recorded["warm"] == 1
    s2 = _section(app, recorded, {"on": True, "model": "m", "loaded": True})
    assert s2.warm_btn.isHidden()


def test_recent_decisions_can_be_marked_wrong(app, recorded):
    entries = [{"text": "do i need an umbrella", "kind": "tool", "tool": "get_weather", "outcome": "run", "ms": 740},
               {"text": "i had a long day", "kind": "chat", "tool": "", "outcome": "chat", "ms": 610}]
    s = _section(app, recorded, {"on": True, "model": "m", "loaded": True}, entries)
    assert s.list.count() == 2
    assert s.list.item(0).text() == "“do i need an umbrella” → get_weather · run · 740 ms"
    assert not s.wrong_btn.isEnabled()
    s.list.setCurrentRow(1)
    s.wrong_btn.click()
    assert recorded["feedback"] == [entries[1]]
    assert s.list.item(1).text().endswith("marked wrong")


def test_the_checks_switch_saves_its_setting(app, recorded):
    s = _section(app, recorded, {"on": True, "model": "m", "loaded": True, "checks": True})
    assert s.checks.isChecked()
    s.checks.setChecked(False)
    assert recorded["env"] == [("NIKKI_ACTION_CHECKS", "false")]
