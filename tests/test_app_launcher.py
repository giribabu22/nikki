"""Tests for nikki/automation/app_launcher.py -- the fuzzy Start Menu
shortcut matcher (_match_in is pure and the real target of these tests) and
the index-refresh/open_app wiring, driven against fake indices/os.startfile
so nothing touches a real Start Menu or launches a real app."""
import sys
from pathlib import Path

import pytest

from nikki.automation import app_launcher

ON_WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="pretends os.name is nt, which breaks pathlib elsewhere")


@pytest.fixture(autouse=True)
def _reset_index_state():
    """Module-level index/timestamps are global mutable state -- reset
    between tests so one test's index doesn't leak into another."""
    app_launcher._index = None
    app_launcher._index_built_at = 0.0
    app_launcher._last_force_rebuild_at = 0.0
    yield
    app_launcher._index = None
    app_launcher._index_built_at = 0.0
    app_launcher._last_force_rebuild_at = 0.0


def _index(*names: str) -> dict[str, Path]:
    return {name: Path(f"C:/StartMenu/{name}.lnk") for name in names}


def test_match_in_exact_name_wins():
    idx = _index("notepad", "notepad++")
    assert app_launcher._match_in(idx, "notepad") == idx["notepad"]


def test_match_in_close_typo_match():
    idx = _index("spotify")
    assert app_launcher._match_in(idx, "spotifyy") == idx["spotify"]


def test_match_in_no_match_returns_none():
    idx = _index("notepad", "chrome")
    assert app_launcher._match_in(idx, "zzz totally unrelated zzz") is None


def test_match_in_prefers_whole_word_match_over_unrelated_substring():
    idx = _index("visual studio code", "mastercode-feature-login-logout")
    assert app_launcher._match_in(idx, "code") == idx["visual studio code"]


def test_match_in_shortest_whole_word_match_wins():
    idx = _index("code", "visual studio code")
    assert app_launcher._match_in(idx, "code") == idx["code"]


def test_match_in_falls_back_to_substring_when_no_whole_word_match():
    idx = _index("mycodeeditor")
    assert app_launcher._match_in(idx, "code") == idx["mycodeeditor"]


def test_match_in_empty_index_returns_none():
    assert app_launcher._match_in({}, "notepad") is None


def test_refresh_index_builds_from_configured_dirs(monkeypatch, tmp_path):
    start_menu = tmp_path / "StartMenu"
    start_menu.mkdir()
    (start_menu / "Notepad.lnk").write_text("")
    monkeypatch.setattr(app_launcher, "_START_MENU_DIRS", [start_menu])
    index = app_launcher.refresh_index()
    assert "notepad" in index


def test_get_index_reuses_a_fresh_index(monkeypatch, tmp_path):
    start_menu = tmp_path / "StartMenu"
    start_menu.mkdir()
    monkeypatch.setattr(app_launcher, "_START_MENU_DIRS", [start_menu])
    first = app_launcher._get_index()
    second = app_launcher._get_index()
    assert first is second


def test_get_index_rebuilds_when_stale(monkeypatch, tmp_path):
    start_menu = tmp_path / "StartMenu"
    start_menu.mkdir()
    monkeypatch.setattr(app_launcher, "_START_MENU_DIRS", [start_menu])
    first = app_launcher._get_index()
    app_launcher._index_built_at -= app_launcher._INDEX_MAX_AGE_S + 1
    second = app_launcher._get_index()
    assert first is not second


def test_find_blank_name_returns_none(monkeypatch, tmp_path):
    monkeypatch.setattr(app_launcher, "_START_MENU_DIRS", [tmp_path])
    assert app_launcher.find("   ") is None


def test_find_force_rebuilds_once_on_a_miss(monkeypatch, tmp_path):
    start_menu = tmp_path / "StartMenu"
    start_menu.mkdir()
    monkeypatch.setattr(app_launcher, "_START_MENU_DIRS", [start_menu])
    app_launcher.refresh_index()
    app_launcher._last_force_rebuild_at -= app_launcher._FORCE_REBUILD_MIN_GAP_S + 1

    (start_menu / "Slack.lnk").write_text("")
    assert app_launcher.find("slack") is not None


def test_find_does_not_force_rebuild_again_within_the_rate_limit(monkeypatch, tmp_path):
    start_menu = tmp_path / "StartMenu"
    start_menu.mkdir()
    monkeypatch.setattr(app_launcher, "_START_MENU_DIRS", [start_menu])
    app_launcher.refresh_index()
    app_launcher._last_force_rebuild_at -= app_launcher._FORCE_REBUILD_MIN_GAP_S + 1

    (start_menu / "Slack.lnk").write_text("")
    app_launcher.find("slack")

    (start_menu / "Slack.lnk").unlink()
    (start_menu / "Discord.lnk").write_text("")
    assert app_launcher.find("discord") is None


def test_open_app_returns_false_off_windows(monkeypatch):
    monkeypatch.setattr(app_launcher.os, "name", "posix")
    assert app_launcher.open_app("notepad") is False


@ON_WINDOWS
def test_open_app_returns_false_when_not_found(monkeypatch, tmp_path):
    monkeypatch.setattr(app_launcher.os, "name", "nt")
    monkeypatch.setattr(app_launcher, "_START_MENU_DIRS", [tmp_path])
    assert app_launcher.open_app("totally unknown app") is False


@ON_WINDOWS
def test_open_app_launches_the_resolved_shortcut(monkeypatch, tmp_path):
    start_menu = tmp_path / "StartMenu"
    start_menu.mkdir()
    (start_menu / "Slack.lnk").write_text("")
    monkeypatch.setattr(app_launcher, "_START_MENU_DIRS", [start_menu])
    monkeypatch.setattr(app_launcher.os, "name", "nt")
    started = []
    monkeypatch.setattr(app_launcher.os, "startfile", lambda path: started.append(path))
    assert app_launcher.open_app("slack") is True
    assert started and "Slack.lnk" in started[0]


def test_open_common_folder_returns_false_off_windows(monkeypatch):
    monkeypatch.setattr(app_launcher.os, "name", "posix")
    assert app_launcher.open_common_folder("downloads") is False


@ON_WINDOWS
def test_open_common_folder_unknown_name_returns_false(monkeypatch):
    monkeypatch.setattr(app_launcher.os, "name", "nt")
    assert app_launcher.open_common_folder("not a real folder") is False


@ON_WINDOWS
def test_open_common_folder_launches_a_known_existing_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(app_launcher.os, "name", "nt")
    monkeypatch.setattr(app_launcher.Path, "home", staticmethod(lambda: tmp_path))
    (tmp_path / "Downloads").mkdir()
    started = []
    monkeypatch.setattr(app_launcher.os, "startfile", lambda path: started.append(path))
    assert app_launcher.open_common_folder("Downloads") is True
    assert started


@ON_WINDOWS
def test_open_common_folder_missing_folder_returns_false(monkeypatch, tmp_path):
    monkeypatch.setattr(app_launcher.os, "name", "nt")
    monkeypatch.setattr(app_launcher.Path, "home", staticmethod(lambda: tmp_path))
    assert app_launcher.open_common_folder("downloads") is False



def test_built_in_apps_launch_by_program_not_fuzzy_shortcut(monkeypatch, tmp_path):
    start_menu = tmp_path / "StartMenu"
    start_menu.mkdir()
    for name in ("OneNote", "Narrator", "pgAdmin 4", "Steps Recorder", "WSL Settings"):
        (start_menu / f"{name}.lnk").write_text("")
    monkeypatch.setattr(app_launcher, "_START_MENU_DIRS", [start_menu])
    assert app_launcher.resolve("Notepad") == "notepad.exe"
    assert app_launcher.resolve("calculator") == "calc.exe"
    assert app_launcher.resolve("calc.exe") == "calc.exe"
    assert app_launcher.resolve("Paint") == "mspaint.exe"
    assert app_launcher.resolve("settings") == "ms-settings:"
    assert app_launcher.resolve("explorer") == "explorer.exe"


def test_loose_fuzzy_matches_are_refused(monkeypatch, tmp_path):
    start_menu = tmp_path / "StartMenu"
    start_menu.mkdir()
    (start_menu / "Steps Recorder.lnk").write_text("")
    monkeypatch.setattr(app_launcher, "_START_MENU_DIRS", [start_menu])
    assert app_launcher.resolve("VS Code") is None


def test_vs_code_aliases_find_the_visual_studio_code_shortcut(monkeypatch, tmp_path):
    start_menu = tmp_path / "StartMenu"
    start_menu.mkdir()
    (start_menu / "Visual Studio Code.lnk").write_text("")
    (start_menu / "Free Claude Code.lnk").write_text("")
    monkeypatch.setattr(app_launcher, "_START_MENU_DIRS", [start_menu])
    for name in ("VS Code", "code", "vscode", "Visual Studio Code"):
        assert app_launcher.resolve(name).endswith("Visual Studio Code.lnk"), name


def test_canonical_name_folds_aliases_and_exe():
    assert app_launcher.canonical_name("Calc.exe") == "calculator"
    assert app_launcher.canonical_name("  File   Explorer ") == "file explorer"
    assert app_launcher.canonical_name("VSCode") == "vs code"
    assert app_launcher.canonical_name("Spotify") == "spotify"
