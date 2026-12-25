"""Tests for the Developer Autonomy MCP Server (P10 Advanced Autonomy)."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from nikki.core.mcp.servers import dev_tools_server
from nikki.core.mcp.server_config import get_default_server_configs


def test_get_git_status_clean(monkeypatch, tmp_path):
    git_dir = tmp_path / ".git"
    git_dir.mkdir()

    fake_branch = MagicMock(stdout="main\n", returncode=0)
    fake_status = MagicMock(stdout="", returncode=0)

    def fake_run(cmd, **kw):
        if "branch" in cmd:
            return fake_branch
        return fake_status

    monkeypatch.setattr(dev_tools_server.subprocess, "run", fake_run)
    res = dev_tools_server.get_git_status(str(tmp_path))
    assert "clean" in res.lower()
    assert "main" in res


def test_get_git_status_dirty(monkeypatch, tmp_path):
    git_dir = tmp_path / ".git"
    git_dir.mkdir()

    fake_branch = MagicMock(stdout="feature-mcp\n", returncode=0)
    fake_status = MagicMock(stdout=" M nikki/app.py\n?? data/temp.txt\n", returncode=0)

    def fake_run(cmd, **kw):
        if "branch" in cmd:
            return fake_branch
        return fake_status

    monkeypatch.setattr(dev_tools_server.subprocess, "run", fake_run)
    res = dev_tools_server.get_git_status(str(tmp_path))
    assert "feature-mcp" in res
    assert "Modified (1)" in res
    assert "Untracked (1)" in res


def test_get_git_diff_summary(monkeypatch, tmp_path):
    git_dir = tmp_path / ".git"
    git_dir.mkdir()

    fake_diff = MagicMock(stdout=" nikki/app.py | 5 +++--\n 1 file changed, 3 insertions(+), 2 deletions(-)\n", returncode=0)
    monkeypatch.setattr(dev_tools_server.subprocess, "run", lambda cmd, **kw: fake_diff)

    res = dev_tools_server.get_git_diff_summary(repo_path=str(tmp_path))
    assert "nikki/app.py" in res
    assert "changed" in res


def test_run_project_tests_pass(monkeypatch):
    fake_proc = MagicMock(stdout="9 passed in 0.5s\n", stderr="", returncode=0)
    monkeypatch.setattr(dev_tools_server.subprocess, "run", lambda cmd, **kw: fake_proc)

    res = dev_tools_server.run_project_tests("tests/test_dummy.py")
    assert "All tests passed" in res
    assert "9 passed" in res


def test_run_project_tests_fail(monkeypatch):
    fake_proc = MagicMock(
        stdout="FAILED tests/test_foo.py::test_bar - AssertionError\n1 failed, 8 passed in 1.2s\n",
        stderr="",
        returncode=1,
    )
    monkeypatch.setattr(dev_tools_server.subprocess, "run", lambda cmd, **kw: fake_proc)

    res = dev_tools_server.run_project_tests("tests/test_foo.py")
    assert "Tests failed" in res
    assert "1 failed" in res
    assert "test_foo.py::test_bar" in res


def test_open_editor_file(monkeypatch, tmp_path):
    dummy_file = tmp_path / "hello.py"
    dummy_file.write_text("print('hello')", encoding="utf-8")

    from nikki.automation import window_controller
    monkeypatch.setattr(window_controller, "focus_target", lambda t: (True, "focused"))
    monkeypatch.setattr(window_controller.subprocess, "Popen", lambda *a, **k: MagicMock())

    res = dev_tools_server.open_editor_file(str(dummy_file), line_number=10)
    assert "Opened hello.py" in res


def test_multi_server_configuration_includes_dev_tools(monkeypatch):
    monkeypatch.delenv("NIKKI_DEV_TOOLS", raising=False)
    configs = get_default_server_configs()
    assert "windows_automation" in configs
    assert "dev_tools" in configs
    assert configs["dev_tools"].enabled is False
    assert "dev_tools_server" in " ".join(configs["dev_tools"].args)

    monkeypatch.setenv("NIKKI_DEV_TOOLS", "true")
    enabled_configs = get_default_server_configs()
    assert enabled_configs["dev_tools"].enabled is True


@pytest.mark.parametrize("target", ["notepad.exe", "notepad", "C:/Windows/notepad.exe", "Word.lnk"])
def test_open_editor_file_refuses_apps_and_points_to_app_open(target):
    with pytest.raises(ValueError, match="app_open"):
        dev_tools_server.open_editor_file(target)


def test_open_editor_file_reports_a_missing_file_as_a_failure(tmp_path):
    with pytest.raises(ValueError, match="not found"):
        dev_tools_server.open_editor_file(str(tmp_path / "nope.txt"))
