"""Tests for nikki/automation/app_launcher.py -- the fuzzy Start Menu
shortcut matcher (_match_in is pure and the real target of these tests) and
the index-refresh/open_app wiring, driven against fake indices/os.startfile
so nothing touches a real Start Menu or launches a real app."""
import sys
from pathlib import Path

import pytest

from nikki.automation import app_launcher

ON_WINDOWS = pytest.mark.skipif(sys.platform != "win32", reason="checks Windows shortcuts and programs, or pretends os.name is nt")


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


@ON_WINDOWS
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


@ON_WINDOWS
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



@ON_WINDOWS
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


@ON_WINDOWS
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


@ON_WINDOWS
def test_build_index_discovers_url_shortcuts_and_prefers_lnk(monkeypatch, tmp_path):
    start_menu = tmp_path / "StartMenu"
    start_menu.mkdir()
    (start_menu / "Game.url").write_text("[InternetShortcut]\nURL=steam://rungameid/123\n")
    (start_menu / "Slack.url").write_text("")
    (start_menu / "Slack.lnk").write_text("")
    monkeypatch.setattr(app_launcher, "_START_MENU_DIRS", [start_menu])
    index = app_launcher.refresh_index()
    assert index["game"] == start_menu / "Game.url"
    assert index["slack"] == start_menu / "Slack.lnk"


@ON_WINDOWS
def test_discover_start_apps_parses_json_and_handles_timeout(monkeypatch):
    import subprocess
    from types import SimpleNamespace

    monkeypatch.setattr(app_launcher.os, "name", "nt")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    monkeypatch.setattr(
        app_launcher.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(
            returncode=0,
            stdout='{"Name": "Spotify", "AppID": "SpotifyAB.SpotifyMusic!Spotify"}',
        ),
    )
    found = app_launcher._discover_start_apps()
    assert found == {"spotify": r"shell:AppsFolder\SpotifyAB.SpotifyMusic!Spotify"}

    def _timeout(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="powershell", timeout=3.0)

    monkeypatch.setattr(app_launcher.subprocess, "run", _timeout)
    assert app_launcher._discover_start_apps() == {}


@ON_WINDOWS
def test_open_app_launches_store_aumid_via_explorer(monkeypatch, tmp_path):
    monkeypatch.setattr(app_launcher.os, "name", "nt")
    monkeypatch.setattr(app_launcher, "_START_MENU_DIRS", [tmp_path])
    monkeypatch.setattr(
        app_launcher,
        "_discover_start_apps",
        lambda: {"spotify": r"shell:AppsFolder\SpotifyAB.SpotifyMusic!Spotify"},
    )
    launched = []
    monkeypatch.setattr(app_launcher.subprocess, "Popen", lambda args: launched.append(args))
    assert app_launcher.open_app("Spotify") is True
    assert launched == [["explorer.exe", r"shell:AppsFolder\SpotifyAB.SpotifyMusic!Spotify"]]


@ON_WINDOWS
def test_discover_app_paths_reads_registry_and_prefers_start_menu(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace

    monkeypatch.setattr(app_launcher.os, "name", "nt")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    exe_a = tmp_path / "Notion.exe"
    exe_a.write_text("")
    exe_b = tmp_path / "Slack.exe"
    exe_b.write_text("")

    entries = {
        "notion.exe": f'"{exe_a}" --arg',
        "slack.exe": str(exe_b),
        "missing.exe": str(tmp_path / "missing.exe"),
    }

    class _Key:
        def __init__(self, name=None):
            self.name = name

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _open_key(parent, subkey):
        if parent == 1 and subkey == app_launcher._APP_PATHS_KEY:
            return _Key(subkey)
        if isinstance(parent, _Key) and parent.name == app_launcher._APP_PATHS_KEY and subkey in entries:
            return _Key(subkey)
        raise OSError("missing")

    fake_winreg = SimpleNamespace(
        HKEY_CURRENT_USER=1,
        HKEY_LOCAL_MACHINE=2,
        OpenKey=_open_key,
        QueryInfoKey=lambda key: (len(entries) if key.name == app_launcher._APP_PATHS_KEY else 0, 0, 0),
        EnumKey=lambda key, idx: list(entries.keys())[idx],
        QueryValueEx=lambda key, val_name: (entries[key.name], 1),
    )
    monkeypatch.setitem(sys.modules, "winreg", fake_winreg)

    discovered = app_launcher._discover_app_paths()
    assert discovered["notion"] == exe_a
    assert discovered["slack"] == exe_b
    assert "missing" not in discovered

    start_menu = tmp_path / "StartMenu"
    start_menu.mkdir()
    (start_menu / "Slack.lnk").write_text("")
    monkeypatch.setattr(app_launcher, "_START_MENU_DIRS", [start_menu])
    monkeypatch.setattr(app_launcher, "_discover_app_paths", lambda: {"slack": exe_b, "notion": exe_a})
    idx = app_launcher.refresh_index()
    assert idx["slack"] == start_menu / "Slack.lnk"
    assert idx["notion"] == exe_a


def _as(monkeypatch, system: str) -> None:
    monkeypatch.setattr(app_launcher, "_system", lambda: system)
    monkeypatch.setattr(app_launcher, "_index", None)


def _linux_apps(tmp_path):
    apps = tmp_path / "applications"
    apps.mkdir()
    (apps / "google-chrome.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Google Chrome\nExec=/usr/bin/google-chrome-stable %U\n"
        "[Desktop Action new-window]\nName=New Window\nExec=/usr/bin/google-chrome-stable --new-window\n"
    )
    (apps / "org.gnome.TextEditor.desktop").write_text("[Desktop Entry]\nName=Text Editor\nExec=gnome-text-editor %U\n")
    (apps / "secret.desktop").write_text("[Desktop Entry]\nName=Secret Tool\nNoDisplay=true\nExec=secret\n")
    (apps / "site.desktop").write_text("[Desktop Entry]\nType=Link\nName=Some Site\nURL=https://example.com\n")
    return apps


def test_linux_finds_apps_by_their_desktop_entry(monkeypatch, tmp_path):
    _as(monkeypatch, "linux")
    apps = _linux_apps(tmp_path)
    monkeypatch.setattr(app_launcher, "_linux_app_dirs", lambda: [apps])
    assert app_launcher.resolve("chrome") == str(apps / "google-chrome.desktop")
    assert app_launcher.resolve("notepad") == str(apps / "org.gnome.TextEditor.desktop")
    assert app_launcher.resolve("secret tool") is None
    assert app_launcher.resolve("some site") is None


@pytest.mark.parametrize(
    "which, expected",
    [
        ({"gio": "/usr/bin/gio"}, lambda d: ["gio", "launch", str(d)]),
        ({"gtk-launch": "/usr/bin/gtk-launch"}, lambda d: ["gtk-launch", d.name]),
        ({}, lambda d: ["/usr/bin/google-chrome-stable"]),
    ],
)
def test_linux_opens_the_app_from_its_desktop_entry(monkeypatch, tmp_path, which, expected):
    _as(monkeypatch, "linux")
    apps = _linux_apps(tmp_path)
    monkeypatch.setattr(app_launcher, "_linux_app_dirs", lambda: [apps])
    monkeypatch.setattr(app_launcher.shutil, "which", lambda name: which.get(name))
    started = []
    monkeypatch.setattr(app_launcher.subprocess, "Popen", lambda cmd, **kw: started.append((cmd, kw)))
    assert app_launcher.open_app("chrome") is True
    assert started[0][0] == expected(apps / "google-chrome.desktop")
    assert started[0][1]["start_new_session"] is True


def test_linux_does_not_open_an_unknown_app(monkeypatch, tmp_path):
    _as(monkeypatch, "linux")
    apps = _linux_apps(tmp_path)
    monkeypatch.setattr(app_launcher, "_linux_app_dirs", lambda: [apps])
    monkeypatch.setattr(app_launcher.subprocess, "Popen", lambda *a, **k: pytest.fail("nothing should start"))
    assert app_launcher.open_app("totally unknown app") is False


def test_mac_opens_apps_from_the_applications_folders(monkeypatch, tmp_path):
    from types import SimpleNamespace

    _as(monkeypatch, "mac")
    (tmp_path / "Google Chrome.app").mkdir()
    (tmp_path / "TextEdit.app").mkdir()
    monkeypatch.setattr(app_launcher, "_MAC_APP_DIRS", [tmp_path])
    ran = []
    monkeypatch.setattr(app_launcher.subprocess, "run", lambda cmd, **kw: ran.append(cmd) or SimpleNamespace(returncode=0))
    assert app_launcher.open_app("chrome") is True
    assert app_launcher.open_app("notepad") is True
    assert ran == [["open", "-a", str(tmp_path / "Google Chrome.app")], ["open", "-a", str(tmp_path / "TextEdit.app")]]


@pytest.mark.parametrize("returncode, expected", [(0, True), (1, False)])
def test_mac_asks_launch_services_for_apps_it_did_not_index(monkeypatch, tmp_path, returncode, expected):
    from types import SimpleNamespace

    _as(monkeypatch, "mac")
    monkeypatch.setattr(app_launcher, "_MAC_APP_DIRS", [tmp_path])
    ran = []
    monkeypatch.setattr(
        app_launcher.subprocess, "run", lambda cmd, **kw: ran.append(cmd) or SimpleNamespace(returncode=returncode)
    )
    assert app_launcher.open_app("file explorer") is expected
    assert ran == [["open", "-a", "finder"]]


def test_linux_opens_the_desktops_own_downloads_folder(monkeypatch, tmp_path):
    from types import SimpleNamespace

    _as(monkeypatch, "linux")
    downloads = tmp_path / "Téléchargements"
    downloads.mkdir()
    monkeypatch.setattr(app_launcher.Path, "home", staticmethod(lambda: tmp_path))
    monkeypatch.setattr(app_launcher.shutil, "which", lambda name: "/usr/bin/xdg-user-dir" if name == "xdg-user-dir" else None)
    monkeypatch.setattr(app_launcher.subprocess, "run", lambda cmd, **kw: SimpleNamespace(stdout=f"{downloads}\n"))
    started = []
    monkeypatch.setattr(app_launcher.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    assert app_launcher.open_common_folder("downloads") is True
    assert started == [["xdg-open", str(downloads)]]


def test_mac_opens_movies_when_asked_for_videos(monkeypatch, tmp_path):
    _as(monkeypatch, "mac")
    (tmp_path / "Movies").mkdir()
    monkeypatch.setattr(app_launcher.Path, "home", staticmethod(lambda: tmp_path))
    started = []
    monkeypatch.setattr(app_launcher.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    assert app_launcher.open_common_folder("videos") is True
    assert started == [["open", str(tmp_path / "Movies")]]
