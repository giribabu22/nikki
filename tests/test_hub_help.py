from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QApplication, QPushButton

from nikki.automation import commands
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


def test_custom_try_prompt_can_be_saved_run_and_removed(monkeypatch, tmp_path):
    from nikki.core.save import load_json

    path = tmp_path / "custom_try_prompts.json"
    monkeypatch.setattr(ui_hub_help, "_custom_try_path", lambda: path)
    win = _window()
    try:
        calls = []
        monkeypatch.setattr(win, "_execute_guide_prompt", calls.append)
        win.show_guide()
        win.custom_try_input.setText("Open Calculator")
        win.custom_try_save_btn.click()
        assert load_json(path, []) == ["Open Calculator"]
        buttons = win.findChildren(QPushButton)
        next(button for button in buttons if button.accessibleName() == "Try: Open Calculator").click()
        assert calls == ["Open Calculator"]
        next(button for button in buttons if button.accessibleName() == "Remove: Open Calculator").click()
        assert load_json(path, None) == []
    finally:
        win.close()


def test_help_page_lives_in_the_hub_and_search_opens_matching_sections():
    win = _window()
    win.show_guide()
    assert win._page_title.text() == "Help & examples"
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


def test_try_text_takes_the_first_way_to_say_it():
    assert ui_hub_help.try_text("volume up / volume down / mute the volume") == "volume up"
    assert ui_hub_help.try_text("go back  (during or just after a web task)") == "go back"
    assert ui_hub_help.try_text("hide and seek *") == "hide and seek"
    assert ui_hub_help.try_text("remind me in <time> to <thing>") == "remind me in <time> to <thing>"


def _help_page(win):
    win.show_guide()
    return ui_hub_shell.page(win, 4)


def test_new_features_have_a_try_button_that_sends_them():
    win = _window()
    sent = []
    win._execute_guide_prompt = sent.append
    page = _help_page(win)
    buttons = {b.accessibleName(): b for b in page.findChildren(QPushButton)}
    for _icon, _tone, prompt, _note in ui_hub_help.NEW_IN_NIKKI:
        assert f"Try: {prompt}" in buttons
    buttons[f"Try: {ui_hub_help.NEW_IN_NIKKI[0][2]}"].click()
    assert sent == [ui_hub_help.NEW_IN_NIKKI[0][2]]
    win.deleteLater()


def test_phrase_lines_are_built_only_when_a_section_opens():
    win = _window()
    page = _help_page(win)
    rows = page.findChildren(ExpandRow)
    assert rows and all(row.body_layout.count() == 0 for row in rows)
    rows[0].set_open(True)
    assert rows[0].body_layout.count() > 0
    win.deleteLater()


def test_every_one_click_example_starts_a_real_action():
    from nikki.agent import intents as agent_intents
    from nikki.automation import route_preview

    chat_examples = {ui_hub_help.NEW_IN_NIKKI[1][2]}
    for group in (ui_hub_help.NEW_IN_NIKKI, ui_hub_help.TRY_SAYING, ui_hub_help.TRY_SKYDIVE):
        for _icon, _tone, prompt, _note in group:
            if prompt in chat_examples:
                continue
            if agent_intents.match_quick_control(prompt.lower()) is not None:
                continue
            route = route_preview.preview(prompt, ai=False)
            assert route.stage != "fallback", f"{prompt!r} starts nothing without the AI"
            assert route.detail != "WEB_SEARCH" or "search" in prompt.lower(), f"{prompt!r} becomes a web search"


def test_every_phrase_has_a_try_that_fills_the_chat_box():
    win = _window()
    page = _help_page(win)
    for row in page.findChildren(ExpandRow):
        row.set_open(True)
    buttons = {b.accessibleName(): b for b in page.findChildren(QPushButton)}
    for _title, lines in commands.HELP_SECTIONS:
        for line in lines:
            assert f"Try: {ui_hub_help.split_phrase(line)[0]}" in buttons, line
    buttons["Try: remind me in <time> to <thing>"].click()
    assert win.tabs.currentIndex() == 0
    assert win._chat_input.text() == "remind me in <time> to <thing>"
    assert win._chat_input.selectedText() == "<time>"
    buttons["Try: lock the screen"].click()
    assert win._chat_input.text() == "lock the screen"
    assert win._chat_input.selectedText() == ""
    win.deleteLater()


def test_search_finds_new_sections():
    win = _window()
    _help_page(win)
    rows = {}
    for row in ui_hub_shell.page(win, 4).findChildren(ExpandRow):
        rows.setdefault(row.title.text(), row)
    win._help_search.setText("snap")
    assert not rows["Windows & Browser Tabs"].isHidden()
    win._help_search.setText("learn")
    assert not rows["Learning"].isHidden()
    win._help_search.setText("")
    win.deleteLater()


_KEYWORD_SECTIONS = ("Windows & Browser Tabs", "Developer", "Plans & Goals", "Learning", "Moving Nikki")
_FILL = {"<app>": "notepad", "<name>": "nikki", "<words>": "earbuds", "<command>": "pytest", "<process name>": "python",
         "<PID>": "1234", "<task>": "buy milk", "<goal>": "run 5k", "<topic>": "python", "<subtopic>": "closures"}


@pytest.mark.parametrize("title", _KEYWORD_SECTIONS)
def test_new_help_phrases_reach_a_command_without_the_ai(title, monkeypatch):
    from nikki.ai import context as context_module
    from nikki.automation import route_preview

    monkeypatch.setattr(context_module, "project_roots", lambda: ("nikki",))

    for line in dict(commands.HELP_SECTIONS)[title]:
        for alt in line.split(" / "):
            phrase = alt.strip()
            for hole, value in _FILL.items():
                phrase = phrase.replace(hole, value)
            if phrase in ("right",):
                continue
            route = route_preview.preview(phrase, ai=False)
            assert route.stage == "intent", f"{phrase!r} -> {route}"


def test_home_points_to_whats_new():
    from nikki.ui.ui_rows import LinkRow

    win = _window()
    links = {row.title.text(): row for row in ui_hub_shell.page(win, ui_hub_shell.HOME_INDEX).findChildren(LinkRow)}
    links["New in Nikki"].click()
    assert win.tabs.currentIndex() == 4
    win.deleteLater()
