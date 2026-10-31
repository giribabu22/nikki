"""The M9 "Inside Apps" right-click submenu, Feature Status row, Setup
switch and Help entry (nikki/ui/ui_menu.py, ui_setup.py, commands.py).
Built against duck-typed stand-ins for QMenu/QAction -- the suite's "no
real Qt widgets" rule -- and every menu phrase routed through the real
intent registry."""
from types import SimpleNamespace

import pytest

from nikki.automation import commands, ui_automation
from nikki.core.env_file import read_env
from nikki.core.intents import REGISTRY
from nikki.ui import ui_setup
from nikki.ui.ui_menu import MenuMixin


class _Action:
    def __init__(self, label, slot):
        self.label, self.slot, self.enabled = label, slot, True

    def setEnabled(self, on):
        self.enabled = on


class _Menu:
    def __init__(self, title=""):
        self.title, self.items = title, []

    def addMenu(self, title):
        sub = _Menu(title)
        self.items.append(sub)
        return sub

    def addAction(self, label, slot=None):
        action = _Action(label, slot)
        self.items.append(action)
        return action

    def addSeparator(self):
        self.items.append("---")


def _build(monkeypatch, enabled, available=True):
    monkeypatch.setenv("NIKKI_UI_AUTOMATION", "true" if enabled else "false")
    monkeypatch.setattr(ui_automation, "available", lambda: available)
    submitted, opened = [], []
    owner = SimpleNamespace(
        _INSIDE_APPS_MENU=MenuMixin._INSIDE_APPS_MENU,
        worker=SimpleNamespace(submit_command=submitted.append),
        _show_setup=lambda: opened.append("setup"),
        _type_to_nikki=lambda: opened.append("chat"),
    )
    root = _Menu()
    MenuMixin._build_inside_apps_menu(owner, root)
    (submenu,) = root.items
    return submenu, submitted, opened


def test_menu_when_on_runs_each_command_through_the_normal_path(monkeypatch):
    submenu, submitted, opened = _build(monkeypatch, enabled=True)
    assert submenu.title == "Inside Apps"
    actions = [i for i in submenu.items if isinstance(i, _Action)]
    for action in actions:
        action.slot()
    assert submitted == [phrase for _label, phrase in MenuMixin._INSIDE_APPS_MENU]
    assert opened == ["chat"]  # "Click or type something..." opens the typing bar


@pytest.mark.parametrize("phrase", [p for _l, p in MenuMixin._INSIDE_APPS_MENU])
def test_every_menu_phrase_reaches_a_read_only_ui_intent(phrase):
    intent, _ = REGISTRY.match(phrase)
    assert intent.name in ("UI_LIST_CONTROLS", "UI_READ_CONTROL", "UI_REPORT")
    assert intent.risk.value == "low"  # nothing in the menu clicks or types without asking


def test_menu_when_off_points_to_setup(monkeypatch):
    submenu, submitted, opened = _build(monkeypatch, enabled=False)
    first, second = submenu.items
    assert not first.enabled and "can't work inside" in first.label
    second.slot()
    assert opened == ["setup"] and submitted == []


def test_menu_without_the_package_says_what_to_install(monkeypatch):
    submenu, _, _ = _build(monkeypatch, enabled=True, available=False)
    (only,) = submenu.items
    assert not only.enabled and "pip install uiautomation" in only.label


def test_setup_switch_writes_the_env_and_prefills(tmp_path):
    env = tmp_path / ".env"
    env.write_text("NIKKI_UI_AUTOMATION=false\n", encoding="utf-8")
    state = SimpleNamespace(semantic_memory=None)
    ui_setup.save_setup({"work_inside_apps": True}, state, env_path=env, marker=tmp_path / "m.json")
    assert read_env(env)["NIKKI_UI_AUTOMATION"] == "true"
    assert ui_setup.prefill(read_env(env))["work_inside_apps"] is True


def test_help_lists_inside_apps_in_both_halves():
    assert "Inside Apps" in dict(commands.MENU_HELP_SECTIONS)
    voice = dict(commands.HELP_SECTIONS)
    assert any(title.startswith("Inside Apps") for title in voice)
