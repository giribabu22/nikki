"""Tests for nikki/automation/ui_policy.py (M9 Phase 4): the app allowlist,
windows that are never touched, the browser handoff, destructive-name
detection, spoken app names, and what an AI model is allowed to see."""
import os

from nikki.automation import ui_policy
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo


def _win(process, pid=4242, title="x"):
    return WindowInfo(1, title, process, pid, "C", False)


def test_default_allowlist(monkeypatch):
    monkeypatch.delenv("NIKKI_UI_APPS", raising=False)
    assert ui_policy.allowed_apps() == set(ui_policy.DEFAULT_APPS)
    assert {"notepad", "explorer", "code", "windowsterminal", "powershell", "cmd", "pwsh",
            "calculatorapp"} == set(ui_policy.DEFAULT_APPS)


def test_allowlist_from_env(monkeypatch):
    monkeypatch.setenv("NIKKI_UI_APPS", " notepad, Paint.exe ,,")
    assert ui_policy.allowed_apps() == {"notepad", "paint"}


def test_allowed_app_passes(monkeypatch):
    monkeypatch.delenv("NIKKI_UI_APPS", raising=False)
    assert ui_policy.check(_win("notepad.exe")) is None


def test_nikki_own_window_is_blocked():
    assert ui_policy.check(_win("python.exe", pid=os.getpid()))[0] == "blocked"


def test_sign_in_and_uac_windows_are_blocked_even_if_allowlisted(monkeypatch):
    monkeypatch.setenv("NIKKI_UI_APPS", "consent,logonui,credentialuibroker,lockapp")
    for process in ("consent.exe", "LogonUI.exe", "CredentialUIBroker.exe", "LockApp.exe"):
        assert ui_policy.check(_win(process))[0] == "blocked"


def test_browsers_are_handed_off(monkeypatch):
    monkeypatch.setenv("NIKKI_UI_APPS", "chrome,msedge")
    code, message = ui_policy.check(_win("chrome.exe"))
    assert code == "browser"
    assert "search or play" in message
    assert ui_policy.check(_win("msedge.exe"))[0] == "browser"


def test_unlisted_app_explains_how_to_allow_it(monkeypatch):
    monkeypatch.delenv("NIKKI_UI_APPS", raising=False)
    assert ui_policy.check(_win("mspaint.exe")) is None
    monkeypatch.setenv("NIKKI_UI_APPS", "notepad")
    code, message = ui_policy.check(_win("mspaint.exe"))
    assert code == "not_allowed"
    assert "NIKKI_UI_APPS" in message and "mspaint" in message


def test_app_label_never_reads_the_window_title():
    assert ui_policy.app_label(_win("notepad.exe", title="*my bank pin - Notepad")) == "Notepad"
    assert ui_policy.app_label(_win("explorer.exe")) == "File Explorer"
    assert ui_policy.app_label(_win("mspaint.exe")) == "Mspaint"


def test_destructive_names():
    for name in ("Delete", "Don't save", "Close Tab", "Empty Recycle Bin", "Remove", "Sign out"):
        assert ui_policy.is_destructive(name), name
    for name in ("Save", "Closed captions", "Toggle Panel (Ctrl+J)", "File", ""):
        assert not ui_policy.is_destructive(name), name


def test_names_app(monkeypatch):
    monkeypatch.delenv("NIKKI_UI_APPS", raising=False)
    open_windows = {"paint": [_win("mspaint.exe")]}
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: open_windows.get(q, []))
    assert ui_policy.names_app("notepad")
    assert ui_policy.names_app("File Explorer")
    assert ui_policy.names_app("vs code window")
    assert ui_policy.names_app("paint")
    assert not ui_policy.names_app("hindi")
    assert not ui_policy.names_app("")


def test_for_model_strips_values_titles_and_notepad_tab_names():
    data = {
        "window": "*card pin 1234 - Notepad",
        "title_after": "*card pin 1234 - Notepad",
        "value": "the user's notes",
        "error": "ambiguous",
        "verified": False,
        "controls": [
            {"name": "card pin 1234. Modified.", "control_type": "TabItem", "automation_id": "x"},
            {"name": "File", "control_type": "MenuItem"},
            {"name": "A" * 80, "control_type": "Button"},
        ],
        "control": {"name": "Text editor", "control_type": "Document"},
    }
    out = ui_policy.for_model(data, "notepad.exe")
    flat = repr(out)
    assert "1234" not in flat and "user's notes" not in flat
    assert out["app"] == "notepad"
    assert out["controls"][0] == {"name": "(a tab)", "control_type": "TabItem"}
    assert out["controls"][1] == {"name": "File", "control_type": "MenuItem"}
    assert len(out["controls"][2]["name"]) == 40
    assert out["error"] == "ambiguous" and out["verified"] is False


def test_for_model_keeps_tab_names_outside_notepad():
    out = ui_policy.for_model({"controls": [{"name": "main.py", "control_type": "TabItem"}]}, "code.exe")
    assert out["controls"][0]["name"] == "main.py"


def test_explorer_path_and_title_never_reach_the_model(monkeypatch):
    monkeypatch.setenv("USERNAME", "durgauser")
    crumb = "FileExplorerExtensions.BreadcrumbBarItemControl"
    data = {"window": "Taxes 2026 - File Explorer", "controls": [
        {"name": "Taxes 2026", "control_type": "TabItem", "class_name": "ListViewItem"},
        {"name": 'Refresh "Taxes 2026" (F5)', "control_type": "Button"},
        {"name": " Search Taxes 2026", "control_type": "Edit"},
        {"name": "durgauser", "control_type": "SplitButton", "class_name": crumb},
        {"name": "Documents", "control_type": "SplitButton", "class_name": crumb},
        {"name": "receipts", "control_type": "ListItem"},
    ]}
    out = ui_policy.for_model(data, "explorer.exe")
    names = [c["name"] for c in out["controls"]]
    assert names == ["(this window)", 'Refresh "(this window)" (F5)', " Search (this window)", "receipts"]
    assert "durgauser" not in repr(out) and "Taxes" not in repr(out)


def test_short_titles_are_not_redacted_inside_other_names():
    out = ui_policy.for_model({"window": "C: - File Explorer",
                               "controls": [{"name": "Copy", "control_type": "Button"}]}, "explorer.exe")
    assert out["controls"][0]["name"] == "Copy"


def test_policy_allowed_apps_and_agent_scope(monkeypatch):
    from nikki.agent.policy_file import AgentPolicy

    monkeypatch.delenv("NIKKI_UI_APPS", raising=False)
    pol = AgentPolicy(launch_apps=("Spotify", "Calculator", "Google Chrome", "consent"))
    stems = ui_policy.policy_allowed_apps(pol)
    assert "spotify" in stems and "calculatorapp" in stems
    assert "chrome" not in stems and "consent" not in stems

    monkeypatch.delenv("NIKKI_UI_APPS", raising=False)
    assert ui_policy.check(_win("spotify.exe")) is None
    monkeypatch.setenv("NIKKI_UI_APPS", "notepad")
    assert ui_policy.check(_win("spotify.exe"))[0] == "not_allowed"
    with ui_policy.agent_policy_scope(pol):
        assert ui_policy.check(_win("spotify.exe")) is None
        assert ui_policy.check(_win("chrome.exe"))[0] == "browser"
        assert ui_policy.check(_win("consent.exe"))[0] == "blocked"
    assert ui_policy.check(_win("spotify.exe"))[0] == "not_allowed"
