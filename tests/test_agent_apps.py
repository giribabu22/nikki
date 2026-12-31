from __future__ import annotations

from types import SimpleNamespace

import pytest

from nikki.agent import apps
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.policy import classify
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionClass, AgentAction


def test_risky_click_policy():
    lenient = AgentPolicy(desktop_needs_approval=False)
    safe_click = classify(AgentAction("windows", "app_click", {"window": "Notepad", "control": "OK"}), policy=lenient)
    assert safe_click.allowed and not safe_click.needs_approval

    risky_click = classify(AgentAction("windows", "app_click", {"window": "Notepad", "control": "Delete All"}), policy=AgentPolicy())
    assert risky_click.allowed and risky_click.needs_approval and risky_click.action_class == ActionClass.CONSEQUENTIAL

    close_dec = classify(AgentAction("windows", "app_close", {"app": "Notepad"}), policy=AgentPolicy())
    assert close_dec.allowed and close_dec.needs_approval


def test_strict_desktop_policy_asks_before_every_app_action():
    strict = AgentPolicy(desktop_needs_approval=True)
    assert strict.desktop_needs_approval
    for tool, args in (
        ("app_open", {"app": "Notepad"}),
        ("app_focus", {"app": "Notepad"}),
        ("app_click", {"window": "Notepad", "control": "OK"}),
        ("app_type", {"window": "Notepad", "control": "Editor", "text": "hello"}),
        ("app_close", {"app": "Notepad"}),
    ):
        dec = classify(AgentAction("windows", tool, args), policy=strict)
        assert dec.allowed and dec.needs_approval, tool
    reading = classify(AgentAction("windows", "app_controls", {"window": "Notepad"}), policy=strict)
    assert reading.allowed and not reading.needs_approval


def test_strict_type_question_masks_digits_and_names_the_app():
    dec = classify(
        AgentAction("windows", "app_type", {"window": "Notepad", "control": "Editor", "text": "card 4111 1111 1111 1111"}),
        policy=AgentPolicy(desktop_needs_approval=True),
    )
    assert "4111 1111" not in dec.reason and "Notepad" in dec.reason


def test_lenient_desktop_policy_restores_old_rules():
    lenient = AgentPolicy(desktop_needs_approval=False)
    assert not classify(AgentAction("windows", "app_open", {"app": "Notepad"}), policy=lenient).needs_approval
    assert not classify(AgentAction("windows", "app_type", {"window": "Notepad", "control": "Editor", "text": "hi"}), policy=lenient).needs_approval
    assert classify(AgentAction("windows", "app_close", {"app": "Notepad"}), policy=lenient).needs_approval


def test_desktop_policy_round_trips_and_rejects_non_bool():
    from nikki.agent import policy_file

    assert policy_file.parse({"desktop_needs_approval": False}).desktop_needs_approval is False
    bad = policy_file.parse({"desktop_needs_approval": "no"})
    assert bad.desktop_needs_approval is True and "desktop_needs_approval" in bad.ignored
    assert policy_file.parse(AgentPolicy(desktop_needs_approval=False).to_json()).desktop_needs_approval is False



def test_app_open_refuses_apps_outside_the_launch_list():
    pol = AgentPolicy(desktop_needs_approval=True, launch_apps=("Notepad", "VS Code"))
    for name in ("Notepad", "notepad.exe", "code", "Visual Studio Code"):
        dec = classify(AgentAction("windows", "app_open", {"app": name}), policy=pol)
        assert dec.allowed and dec.needs_approval, name
    refused = classify(AgentAction("windows", "app_open", {"app": "regedit"}), policy=pol)
    assert not refused.allowed and refused.category == "app_not_allowed"
    focus = classify(AgentAction("windows", "app_focus", {"app": "regedit"}), policy=pol)
    assert focus.allowed


def test_launch_apps_parse_and_default():
    from nikki.agent import policy_file

    assert "Notepad" in policy_file.DEFAULT.launch_apps
    assert "powershell" not in [a.lower() for a in policy_file.DEFAULT.launch_apps]
    assert policy_file.parse({"launch_apps": [" Spotify ", "", 3]}).launch_apps == ("Spotify", "3")
    bad = policy_file.parse({"launch_apps": "Spotify"})
    assert bad.launch_apps == policy_file.DEFAULT.launch_apps and "launch_apps" in bad.ignored
    assert not policy_file.parse({"launch_apps": []}).may_launch("Notepad")


def test_point_lookup_timeout_does_not_count_as_a_stale_refusal(monkeypatch):
    from nikki.agent.agent_common import AgentError

    monkeypatch.setattr(apps.ui_automation, "point_target",
                        lambda *_: SimpleNamespace(ok=False, data={"error": "timeout"}))
    with pytest.raises(AgentError) as exc:
        apps.inspect_point(object(), 3, 4)
    assert exc.value.code == "timeout"


def test_hotkey_focus_change_blocks_input(monkeypatch):
    from unittest.mock import Mock
    from nikki.agent import window_guard
    from nikki.interaction import system_control

    keys = Mock()
    monkeypatch.setattr(system_control, "pyautogui", keys)
    monkeypatch.setattr(window_guard, "foreground_window", lambda: SimpleNamespace(hwnd=1, pid=92))
    assert not system_control.send_hotkey("Notepad", ["enter"], expected_window=SimpleNamespace(hwnd=1, pid=40))
    keys.hotkey.assert_not_called()


@pytest.mark.parametrize("text", ["a", "abc"])
def test_focus_loss_stops_typing_and_enter(monkeypatch, text):
    from unittest.mock import Mock
    from nikki.agent import window_guard
    from nikki.interaction import system_control
    from nikki.perception import win32_windows

    keys = Mock()
    win = SimpleNamespace(hwnd=1, pid=40)
    monkeypatch.setattr(system_control, "_native_driver", lambda: None)
    monkeypatch.setattr(system_control, "pyautogui", keys)
    monkeypatch.setattr(win32_windows, "focus_window", lambda hwnd: True)
    monkeypatch.setattr(window_guard, "foreground_window", Mock(side_effect=[win, win, None]))
    assert not system_control.send_keys_to_target("Notepad", text, press_enter=True, expected_window=win)
    keys.write.assert_called_once_with("a", interval=0.01, _pause=False)
    keys.press.assert_not_called()


def test_app_snapshot_hides_names_and_refuses_blocked_apps(monkeypatch):
    import base64
    from nikki.agent.agent_common import AgentError
    from nikki.automation import ui_automation
    from nikki.core import permissions
    from nikki.perception import win32_windows
    from nikki.perception.win32_windows import WindowInfo

    monkeypatch.setenv("USERNAME", "durgauser")
    monkeypatch.setattr(permissions, "is_granted", lambda p: True)

    explorer_win = WindowInfo(51, "Taxes 2026 - File Explorer", "explorer.exe", 777, "CabinetWClass", False)
    notepad_win = WindowInfo(52, "*secret note - Notepad", "notepad.exe", 778, "Notepad", False)
    monkeypatch.setattr(apps, "_foreground_window_info", lambda: (51, explorer_win.title))
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: explorer_win if hwnd == 51 else notepad_win)
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [notepad_win] if "note" in q.lower() else [explorer_win])
    monkeypatch.setattr(apps, "_capture_screenshot_jpeg", lambda win=None: b"fake-jpeg-bytes")

    crumb = "FileExplorerExtensions.BreadcrumbBarItemControl"
    monkeypatch.setattr(
        ui_automation,
        "list_controls",
        lambda target: SimpleNamespace(
            ok=True,
            data={
                "window": "Taxes 2026 - File Explorer",
                "process": "explorer.exe",
                "controls": [
                    {"name": "durgauser", "control_type": "SplitButton", "class_name": crumb},
                    {"name": "Copy", "control_type": "Button", "automation_id": "CopyBtn"},
                    {"name": "Search Taxes 2026", "control_type": "Edit", "automation_id": "SearchBox"},
                ],
            },
        ),
    )

    snap = apps.app_snapshot()
    expected_b64 = base64.b64encode(b"fake-jpeg-bytes").decode("ascii")
    assert snap["verified"] is True
    assert snap["foreground_app"] == "explorer"
    assert snap["screenshot_b64"] == expected_b64
    assert snap["image_b64"] == expected_b64
    assert snap["count"] == 2
    assert "durgauser" not in snap["summary"] and "Taxes" not in snap["summary"]
    assert "durgauser" not in snap["controls_summary"] and "Taxes" not in snap["controls_summary"]
    assert "Button: Copy" in snap["controls_summary"]

    # A blocked process is refused even on a read-only snapshot
    blocked_win = WindowInfo(99, "LockApp", "lockapp.exe", 444, "Lock", False)
    monkeypatch.setattr(apps, "_foreground_window_info", lambda: (99, "LockApp"))
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: blocked_win)
    with pytest.raises(AgentError) as exc_blk:
        apps.app_snapshot()
    assert exc_blk.value.code == "blocked"


def test_package_install_dry_run_runner_and_validation(monkeypatch):
    import subprocess
    from nikki.agent.agent_common import AgentError

    seen_cmds = []

    def fake_runner(cmd, timeout_s=120.0):
        seen_cmds.append((list(cmd), timeout_s))
        if "failpkg" in cmd:
            return 1, "", "package not found"
        return 0, "Successfully installed pkg", ""

    monkeypatch.setattr(apps, "_run_package_command", fake_runner)

    # Dry run never invokes runner and returns planned command
    dry = apps.package_install("pip", "pytest", dry_run=True)
    assert dry["ok"] is True and dry["dry_run"] is True and dry["verified"] is True
    assert dry["command"][-3:] == ["install", "--", "pytest"]
    assert seen_cmds == []

    # Allowlisted managers (pip, npm, winget) invoke mockable runner
    ok_pip = apps.package_install("pip", "fastapi")
    assert ok_pip["ok"] is True and ok_pip["exit_code"] == 0 and ok_pip["verified"] is True
    assert seen_cmds[-1][0][-3:] == ["install", "--", "fastapi"]

    ok_npm = apps.package_install("NPM", "@nestjs/core@10.0.0")
    assert ok_npm["ok"] is True and ok_npm["manager"] == "npm" and ok_npm["verified"] is True
    assert seen_cmds[-1][0] == ["npm", "install", "--no-audit", "--no-fund", "--", "@nestjs/core@10.0.0"]

    ok_winget = apps.package_install("winget", "Git.Git")
    assert ok_winget["ok"] is True and ok_winget["manager"] == "winget" and ok_winget["verified"] is True
    assert seen_cmds[-1][0][:4] == ["winget", "install", "--id", "Git.Git"]

    # Non-zero exit code reports failure cleanly
    fail_res = apps.package_install("pip", "failpkg")
    assert fail_res["ok"] is False and fail_res["exit_code"] == 1 and fail_res["verified"] is False
    assert "package not found" in fail_res["stderr"]

    # WindowsAdapter integration
    out = WindowsAdapter().call(AgentAction("windows", "package_install", {"manager": "npm", "package": "zod", "dry_run": True}))
    assert out.ok and out.data["dry_run"] is True

    # Timeout & missing manager handling
    monkeypatch.setattr(
        apps,
        "_run_package_command",
        lambda cmd, timeout_s=120.0: (_ for _ in ()).throw(subprocess.TimeoutExpired(cmd, timeout_s)),
    )
    timed = apps.package_install("pip", "pytest")
    assert timed["ok"] is False and timed["timed_out"] is True and timed["verified"] is False

    monkeypatch.setattr(
        apps,
        "_run_package_command",
        lambda cmd, timeout_s=120.0: (_ for _ in ()).throw(FileNotFoundError("winget")),
    )
    missing = apps.package_install("winget", "Git.Git")
    assert missing["ok"] is False and missing["verified"] is False and "not installed" in missing["error"]

    # Invalid manager
    for bad_mgr in ("", "apt", "choco", "brew"):
        with pytest.raises(AgentError) as exc_mgr:
            apps.package_install(bad_mgr, "pytest")
        assert exc_mgr.value.code == "invalid_manager"

    # Unsafe / invalid package names (shell metacharacters, flags, URLs, traversal)
    for bad_pkg in (
        "",
        "pytest; rm -rf /",
        "pytest && whoami",
        "$(calc)",
        "`id`",
        "--index-url",
        "-e",
        "/etc/passwd",
        "../evil",
        "./local",
        "https://evil.test/pkg.whl",
        "http://127.0.0.1/pkg.tgz",
        "git+https://github.com/evil/repo",
        "pkg name with spaces",
        "@/broken",
        "scope/",
    ):
        with pytest.raises(AgentError) as exc_pkg:
            apps.package_install("pip", bad_pkg)
        assert exc_pkg.value.code == "invalid_package", bad_pkg
