from __future__ import annotations

from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication, QMenu, QWidget

from nikki.core.bus import EventBus
from nikki.ui import ui_hub_shell, ui_menu, ui_menu_icons
from nikki.ui.ui_rows import ExpandRow, LinkRow, SwitchRow


def _worker():
    worker = MagicMock()
    worker.bus = EventBus()
    worker.state.appearance.avatar_3d_model = "girl"
    worker.state.appearance.skin_name = "original"
    worker.state.appearance.size_scale = 1.0
    worker.state.appearance.accessory = None
    worker.state.appearance.size_name = "normal"
    worker.state.appearance.speed_name = "normal"
    worker.state.muted = False
    worker.state.gestures.running = False
    worker.conversation_mode = False
    return worker


class _Bubble(ui_menu.MenuMixin, QWidget):
    def __init__(self, worker):
        QWidget.__init__(self)
        self.worker = worker
        self._cursor_follow_enabled = False
        self._window_sit_enabled = True
        self._avatar_3d = None
        self.status = "idle"
        self.mood = "happy"
        self.calls = []

    def __getattr__(self, name):
        if name.startswith("_") and not name.startswith("__"):
            return lambda *a, **k: self.calls.append(name)
        raise AttributeError(name)


def _setup():
    QApplication.instance() or QApplication([])
    worker = _worker()
    bubble = _Bubble(worker)
    bubble._menu = bubble._build_menu()
    from nikki.ui.ui_app_window import NikkiAppWindow

    return bubble, NikkiAppWindow(bubble=bubble, worker=worker)


def _titles(page, kind):
    return {w.title.text(): w for w in page.findChildren(kind)}


def test_every_menu_feature_has_a_hub_page():
    bubble, win = _setup()
    assert win.tabs.widget(ui_hub_shell.ACTIVITIES_INDEX).page is None
    activities = ui_hub_shell.page(win, ui_hub_shell.ACTIVITIES_INDEX)
    character = ui_hub_shell.page(win, ui_hub_shell.CHARACTER_INDEX)
    assert {"Games", "Interview Buddy", "Inside Apps"} <= set(_titles(activities, ExpandRow))
    assert {"Dance", "Sleep", "Stand up"} <= set(_titles(character, LinkRow))
    assert "Physics moves" in _titles(character, ExpandRow)
    labels = [b.label.text() for b in win._nav_buttons.values()]
    assert labels[:6] == ["Home", "Talk to Nikki", "History", "Today", "Interview", "Gold"]
    assert labels[-1] == "Help & examples"
    win.deleteLater()


def test_hub_rows_drive_the_same_menu_actions():
    bubble, win = _setup()
    _titles(ui_hub_shell.page(win, ui_hub_shell.CHARACTER_INDEX), LinkRow)["Dance"].click()
    assert bubble.calls
    sit = _titles(ui_hub_shell.page(win, ui_hub_shell.SETTINGS_INDEX), SwitchRow)["Sit on windows"]
    action = next(a for a in ui_menu_icons.submenus(bubble._menu)["Settings"].actions() if a.text() == "Sit on windows")
    before = action.isChecked()
    sit.switch.toggle()
    assert action.isChecked() is not before
    action.trigger()
    assert sit.switch.isChecked() is before
    win.deleteLater()


def test_without_the_desktop_nikki_the_pages_say_so():
    QApplication.instance() or QApplication([])
    from nikki.ui.ui_app_window import NikkiAppWindow

    win = NikkiAppWindow(worker=_worker())
    page = ui_hub_shell.page(win, ui_hub_shell.ACTIVITIES_INDEX)
    assert any(w.objectName() == "emptyState" for w in page.findChildren(QWidget))
    win.deleteLater()


def test_every_submenu_item_carries_an_icon():
    QApplication.instance() or QApplication([])
    bubble = _Bubble(_worker())
    menu = bubble._build_menu()

    def walk(m):
        subs = ui_menu_icons.submenus(m)
        for action in m.actions():
            if action.isSeparator() or type(action).__name__ == "QWidgetAction":
                continue
            group = action.actionGroup()
            if not (group is not None and group.isExclusive()):
                assert not action.icon().isNull(), action.text()
            sub = ui_menu_icons.sub_of(m, action, subs)
            if sub is not None:
                walk(sub)

    walk(menu)
    assert isinstance(ui_menu_icons.submenus(menu)["Settings"], QMenu)
