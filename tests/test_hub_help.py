from __future__ import annotations

from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication

from nikki.core.bus import EventBus
from nikki.ui import ui_hub_help, ui_hub_shell
from nikki.ui.ui_rows import ExpandRow


def _window():
    from nikki.ui.ui_app_window import NikkiAppWindow

    QApplication.instance() or QApplication([])
    worker = MagicMock()
    worker.bus = EventBus()
    worker.state.appearance.avatar_3d_model = "girl"
    worker.state.appearance.skin_name = "original"
    worker.state.appearance.size_scale = 1.0
    worker.state.muted = False
    worker.state.gestures.running = False
    return NikkiAppWindow(worker=worker)


def test_help_page_lives_in_the_hub_and_search_opens_matching_sections():
    win = _window()
    win.show_guide()
    assert win._page_title.text() == "Help"
    rows = {}
    for row in ui_hub_shell.page(win, 4).findChildren(ExpandRow):
        rows.setdefault(row.title.text(), row)
    assert "Games" in rows and "Moves" in rows
    win._help_search.setText("trivia")
    assert not rows["Games"].isHidden() and not rows["Games"].body.isHidden()
    assert rows["Memory"].isHidden()
    win._help_search.setText("")
    assert not rows["Memory"].isHidden() and rows["Games"].body.isHidden()
    win.deleteLater()


def test_phrases_split_into_command_and_note():
    assert ui_hub_help.split_phrase("Mute -- stop listening") == ("Mute", "stop listening")
    assert ui_hub_help.split_phrase("play trivia") == ("play trivia", "")
    assert ui_hub_help.section_icon("Games")[0] == "games"
