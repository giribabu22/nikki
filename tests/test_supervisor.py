import os

import pytest

from nikki.core import app_log, supervisor


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def logged(monkeypatch):
    lines = []

    class _Log:
        def error(self, msg, *args):
            lines.append(msg % args)

        warning = error

    monkeypatch.setattr(app_log, "setup", lambda *a, **k: None)
    monkeypatch.setattr(app_log, "get", lambda name: _Log())
    return lines


def _spawner(codes, clock, run_s=60.0):
    calls = []

    def spawn(cmd, env):
        calls.append(env)
        clock.now += run_s
        return codes.pop(0)

    return spawn, calls


@pytest.mark.parametrize("code", [0xC0000005, 0xC0000374, 0xC0000409, -1073741819, 3])
def test_native_crash_codes_count_as_crashes(code):
    assert supervisor.is_crash(code)


@pytest.mark.parametrize("code", [0, 1, 2])
def test_quit_kill_and_startup_failure_are_not_crashes(code):
    assert not supervisor.is_crash(code)


def test_a_normal_quit_ends_the_supervisor(logged):
    clock = _Clock()
    spawn, calls = _spawner([0], clock)
    assert supervisor.run(spawn=spawn, clock=clock, sleep=lambda s: None) == 0
    assert len(calls) == 1
    assert logged == []


def test_a_crash_restarts_her_and_tells_the_child_who_watches(logged):
    clock = _Clock()
    spawn, calls = _spawner([0xC0000374, 0], clock, run_s=12 * 60)
    pauses = []
    assert supervisor.run(spawn=spawn, clock=clock, sleep=pauses.append) == 0
    assert len(calls) == 2
    assert calls[0][supervisor.ENV_PARENT] == str(os.getpid())
    assert calls[0][supervisor.ENV_RESTARTS] == "0"
    assert calls[1][supervisor.ENV_RESTARTS] == "1"
    assert pauses == [supervisor.PAUSE_S]
    assert logged == ["Nikki crashed (0xC0000374) after 12.0 min; restarting (1/5)"]


@pytest.mark.parametrize("code", [0xFFFFFFFF, -1, 0xCFFFFFFF, -805306369, 0xC000013A])
def test_being_ended_from_outside_is_not_a_crash(code):
    assert not supervisor.is_crash(code)


def test_end_task_from_the_taskbar_is_not_undone(logged):
    clock = _Clock()
    spawn, calls = _spawner([0xCFFFFFFF], clock)
    supervisor.run(spawn=spawn, clock=clock, sleep=lambda s: None)
    assert len(calls) == 1
    assert logged == []


def test_a_crash_after_quit_was_chosen_is_not_restarted(logged, monkeypatch):
    clock = _Clock()
    calls = []

    def spawn(cmd, env):
        calls.append(env)
        monkeypatch.setenv(supervisor.ENV_QUIT_MARKER, env[supervisor.ENV_QUIT_MARKER])
        supervisor.note_quit()
        return 0xC0000005

    supervisor.run(spawn=spawn, clock=clock, sleep=lambda s: None)
    assert len(calls) == 1


def test_choosing_quit_marks_it_before_the_shutdown_starts(monkeypatch):
    from types import SimpleNamespace

    from nikki.ui import ui_menu

    order = []
    monkeypatch.setattr(supervisor, "note_quit", lambda: order.append("marked"))
    monkeypatch.setattr(ui_menu.QApplication, "quit", staticmethod(lambda: order.append("qt quit")))
    monkeypatch.setattr(ui_menu.threading, "Thread", lambda *a, **k: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr("nikki.ai.local_brain.stop", lambda: None)
    stub = SimpleNamespace(hide=lambda: order.append("hide"), worker=SimpleNamespace(submit_quit=lambda: order.append("worker")))
    ui_menu.MenuMixin._do_app_exit(stub)
    assert order[0] == "marked"
    assert "qt quit" in order


def test_end_task_from_task_manager_is_not_undone(logged):
    clock = _Clock()
    spawn, calls = _spawner([1], clock)
    assert supervisor.run(spawn=spawn, clock=clock, sleep=lambda s: None) == 1
    assert len(calls) == 1


def test_it_gives_up_after_too_many_crashes_in_a_short_time(logged):
    clock = _Clock()
    spawn, calls = _spawner([0xC0000005] * 10, clock, run_s=30.0)
    assert supervisor.run(spawn=spawn, clock=clock, sleep=lambda s: None) == 0xC0000005
    assert len(calls) == supervisor.MAX_RESTARTS + 1
    assert "giving up" in logged[-1]


def test_crashes_spread_over_a_long_run_keep_being_restarted(logged):
    clock = _Clock()
    spawn, calls = _spawner([0xC0000005] * 8 + [0], clock, run_s=supervisor.WINDOW_S / 2)
    assert supervisor.run(spawn=spawn, clock=clock, sleep=lambda s: None) == 0
    assert len(calls) == 9


def test_the_child_does_not_supervise_itself(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(supervisor, "_another_instance_running", lambda: False)
    monkeypatch.setenv(supervisor.ENV_PARENT, str(os.getppid()))
    assert not supervisor.wanted()
    monkeypatch.setenv(supervisor.ENV_PARENT, "999999999")
    assert supervisor.wanted()


def test_a_child_behind_the_venv_launcher_still_knows_its_supervisor(monkeypatch):
    import psutil

    grandparent = psutil.Process().parents()[1].pid
    monkeypatch.setenv(supervisor.ENV_PARENT, str(grandparent))
    assert supervisor.is_child()
    monkeypatch.setenv(supervisor.ENV_PARENT, "not-a-pid")
    assert not supervisor.is_child()


def test_it_can_be_switched_off_and_stays_out_of_a_second_launch(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv(supervisor.ENV_PARENT, raising=False)
    monkeypatch.setattr(supervisor, "_another_instance_running", lambda: False)
    assert supervisor.wanted()
    monkeypatch.setenv(supervisor.ENV_SWITCH, "off")
    assert not supervisor.wanted()
    monkeypatch.delenv(supervisor.ENV_SWITCH)
    monkeypatch.setattr(supervisor, "_another_instance_running", lambda: True)
    assert not supervisor.wanted()


def test_the_child_runs_the_same_launch(monkeypatch):
    monkeypatch.setattr(supervisor.sys, "argv", ["main.py", "--x"])
    assert supervisor.child_command() == [supervisor.sys.executable, "main.py", "--x"]
    monkeypatch.setattr(supervisor.sys, "frozen", True, raising=False)
    monkeypatch.setattr(supervisor.sys, "argv", ["C:/Nikki/Nikki.exe", "--x"])
    assert supervisor.child_command() == [supervisor.sys.executable, "--x"]


def test_a_crash_while_quitting_is_not_undone(logged):
    clock = _Clock()
    calls = []

    def spawn(cmd, env):
        calls.append(env)
        clock.now += 120
        supervisor.os.environ[supervisor.ENV_QUIT_MARKER] = env[supervisor.ENV_QUIT_MARKER]
        try:
            supervisor.note_quit()
        finally:
            del supervisor.os.environ[supervisor.ENV_QUIT_MARKER]
        return 0xC0000005

    assert supervisor.run(spawn=spawn, clock=clock, sleep=lambda s: None) == 0xC0000005
    assert len(calls) == 1
    assert logged == ["Nikki crashed while quitting (0xC0000005) after 2.0 min; not restarting"]
    assert not supervisor.Path(calls[0][supervisor.ENV_QUIT_MARKER]).exists()


def test_a_marker_left_from_an_earlier_run_does_not_block_a_restart(logged):
    clock = _Clock()
    marker = supervisor.Path(supervisor.tempfile.gettempdir()) / f"nikki-quit-{os.getpid()}.flag"
    marker.write_text("quit", encoding="utf-8")
    spawn, calls = _spawner([0xC0000005, 0], clock)
    assert supervisor.run(spawn=spawn, clock=clock, sleep=lambda s: None) == 0
    assert len(calls) == 2


def test_the_child_arms_the_marker_on_about_to_quit(tmp_path, monkeypatch):
    marker = tmp_path / "quit.flag"
    connected = []
    app = type("App", (), {"aboutToQuit": type("Sig", (), {"connect": staticmethod(connected.append)})()})()
    monkeypatch.delenv(supervisor.ENV_QUIT_MARKER, raising=False)
    assert not supervisor.arm_quit_marker(app)
    monkeypatch.setenv(supervisor.ENV_QUIT_MARKER, str(marker))
    assert supervisor.arm_quit_marker(app)
    assert connected == [supervisor.note_quit]
    connected[0]()
    assert marker.read_text(encoding="utf-8") == "quit"


def _root_launcher():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("nikki_root_launcher", Path(__file__).resolve().parent.parent / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("flag", ["--mcp-server", "--local-brain-server", "--bootstrap", "-m"])
def test_the_launcher_never_watches_her_helper_processes(flag, monkeypatch):
    launcher = _root_launcher()
    monkeypatch.setattr(supervisor, "wanted", lambda: True)
    monkeypatch.setattr(supervisor, "run", lambda: pytest.fail("supervised a helper"))
    monkeypatch.setattr(launcher.sys, "argv", ["main.py", flag, "x"])
    launcher._supervise_if_wanted()


def test_the_launcher_watches_a_normal_start_before_loading_the_app(monkeypatch):
    launcher = _root_launcher()
    monkeypatch.setattr(supervisor, "wanted", lambda: True)
    monkeypatch.setattr(supervisor, "run", lambda: 0)
    monkeypatch.setattr(launcher.sys, "argv", ["main.py"])
    with pytest.raises(SystemExit) as exited:
        launcher._supervise_if_wanted()
    assert exited.value.code == 0
