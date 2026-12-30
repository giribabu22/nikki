from __future__ import annotations

import re
from unittest.mock import MagicMock

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QAbstractButton, QApplication, QFrame, QGroupBox, QWidget

from nikki.core import permissions
from nikki.core.bus import EventBus
from nikki.ui.ui_app_window import NikkiAppWindow

_LONE_AMP = re.compile(r"(?<!&)&(?!&)")


def _window() -> NikkiAppWindow:
    QApplication.instance() or QApplication([])
    worker = MagicMock()
    worker.bus = EventBus()
    worker.state.appearance.avatar_3d_model = "girl"
    worker.state.appearance.skin_name = "original"
    worker.state.appearance.size_scale = 1.0
    worker.state.muted = False
    worker.state.gestures.running = False
    return NikkiAppWindow(worker=worker)


def test_no_text_is_eaten_as_a_shortcut_marker():
    win = _window()
    texts = [b.text() for b in win.findChildren(QAbstractButton)]
    texts += [g.title() for g in win.findChildren(QGroupBox)]
    texts += [win.tabs.tabText(i) for i in range(win.tabs.count())]
    assert [t for t in texts if _LONE_AMP.search(t)] == []
    win.deleteLater()


def test_card_styles_do_not_leak_onto_their_labels():
    win = _window()
    leaky = [f for f in win.findChildren(QFrame)
             if type(f) is QFrame and f.styleSheet().strip() and "{" not in f.styleSheet()]
    assert leaky == []
    win.deleteLater()


def test_devices_tab_offers_a_speaker_choice(monkeypatch):
    from nikki.interaction import tts

    monkeypatch.setattr(tts, "list_speakers", lambda: [(4, "Headphones (USB)")])
    chosen = []
    monkeypatch.setattr(tts, "set_output_device", lambda target: chosen.append(target) or True)
    win = _window()
    win.tabs.setCurrentIndex(1)
    win._refresh_speaker_devices()
    assert win._speaker_combo.findData("Headphones (USB)") > 0
    win._speaker_combo.setCurrentIndex(win._speaker_combo.findData("Headphones (USB)"))
    assert chosen == ["Headphones (USB)"]
    win.deleteLater()


def test_permission_titles_are_plain_words():
    for meta in permissions.PERMISSION_METADATA.values():
        assert "&" not in meta["title"]


def test_opening_all_tabs_does_not_flash_unparented_windows():
    app = QApplication.instance() or QApplication([])
    flashes: list[tuple[str, str]] = []

    class _ShowSpy(QObject):
        def eventFilter(self, obj, event):
            if (
                isinstance(obj, QWidget)
                and not isinstance(obj, NikkiAppWindow)
                and obj.isWindow()
                and event.type() == QEvent.Show
            ):
                flashes.append((type(obj).__name__, obj.objectName()))
            return False

    spy = _ShowSpy(app)
    app.installEventFilter(spy)
    win = None
    try:
        win = _window()
        win.show()
        app.processEvents()
        for i in range(win.tabs.count()):
            win.tabs.setCurrentIndex(i)
            app.processEvents()
        assert flashes == []
    finally:
        app.removeEventFilter(spy)
        if win is not None:
            win.close()
            win.deleteLater()
