"""Tests for nikki/core/single_instance.py -- the lock-file guard that
refuses a second `python main.py` launch while an earlier one is still
alive. Driven against a tmp_path lock file and a mocked psutil.Process so
nothing touches a real process table."""
import sys

import psutil
import pytest

from nikki.core import single_instance


@pytest.fixture(autouse=True)
def _redirect_lock_file(tmp_path, monkeypatch):
    monkeypatch.setattr(single_instance, "LOCK_FILE", tmp_path / "nikki.lock")


class _FakeProcess:
    def __init__(self, cmdline: list[str]):
        self._cmdline = cmdline

    def cmdline(self):
        return self._cmdline


# -- _pid_is_this_app ---------------------------------------------------


def test_pid_is_this_app_true_for_a_matching_main_py_process(monkeypatch):
    monkeypatch.setattr(psutil, "Process", lambda pid: _FakeProcess(["python", "main.py", "--nikki"]))
    assert single_instance._pid_is_this_app(1234) is True


def test_pid_is_this_app_false_for_an_unrelated_process(monkeypatch):
    monkeypatch.setattr(psutil, "Process", lambda pid: _FakeProcess(["notepad.exe"]))
    assert single_instance._pid_is_this_app(1234) is False


def test_pid_is_this_app_false_when_process_no_longer_exists(monkeypatch):
    def _raise(pid):
        raise psutil.NoSuchProcess(pid)

    monkeypatch.setattr(psutil, "Process", _raise)
    assert single_instance._pid_is_this_app(1234) is False


def test_pid_is_this_app_false_on_access_denied(monkeypatch):
    class _DeniedProcess:
        def cmdline(self):
            raise psutil.AccessDenied(1234)

    monkeypatch.setattr(psutil, "Process", lambda pid: _DeniedProcess())
    assert single_instance._pid_is_this_app(1234) is False


def test_pid_is_this_app_requires_both_main_py_and_nikki_in_cmdline(monkeypatch):
    # "main.py" alone (some unrelated project's entry point) must not match.
    monkeypatch.setattr(psutil, "Process", lambda pid: _FakeProcess(["python", "main.py"]))
    assert single_instance._pid_is_this_app(1234) is False


# -- acquire_or_exit / _release -------------------------------------------


def test_acquire_writes_the_current_pid(monkeypatch):
    monkeypatch.setattr(single_instance.atexit, "register", lambda *_a: None)
    single_instance.acquire_or_exit()
    assert single_instance.LOCK_FILE.read_text().strip() == str(single_instance.os.getpid())


def test_acquire_registers_release_on_exit(monkeypatch):
    registered = []
    monkeypatch.setattr(single_instance.atexit, "register", lambda fn: registered.append(fn))
    single_instance.acquire_or_exit()
    assert registered == [single_instance._release]


def test_acquire_exits_when_a_matching_process_holds_the_lock(monkeypatch):
    single_instance.LOCK_FILE.write_text("999")
    monkeypatch.setattr(single_instance, "_pid_is_this_app", lambda pid: pid == 999)
    with pytest.raises(SystemExit) as exc_info:
        single_instance.acquire_or_exit()
    assert exc_info.value.code == 1


def test_acquire_proceeds_when_the_lock_pid_is_a_different_app(monkeypatch):
    # A stale lock file left by an unrelated process (or a crash where the
    # PID got reused by something else entirely) must not block startup.
    single_instance.LOCK_FILE.write_text("999")
    monkeypatch.setattr(single_instance, "_pid_is_this_app", lambda pid: False)
    monkeypatch.setattr(single_instance.atexit, "register", lambda *_a: None)
    single_instance.acquire_or_exit()  # must not raise/exit
    assert single_instance.LOCK_FILE.read_text().strip() == str(single_instance.os.getpid())


def test_acquire_proceeds_when_lock_file_content_is_not_a_valid_pid(monkeypatch):
    single_instance.LOCK_FILE.write_text("not-a-pid")
    monkeypatch.setattr(single_instance.atexit, "register", lambda *_a: None)
    single_instance.acquire_or_exit()  # must not raise
    assert single_instance.LOCK_FILE.read_text().strip() == str(single_instance.os.getpid())


def test_release_removes_the_lock_file_when_owned_by_this_process():
    single_instance.LOCK_FILE.write_text(str(single_instance.os.getpid()))
    single_instance._release()
    assert not single_instance.LOCK_FILE.exists()


def test_release_leaves_the_lock_file_when_owned_by_a_different_pid():
    # A later process must never delete a lock file some OTHER, still-live
    # instance now owns (e.g. this process lost a race and exited without
    # ever truly acquiring it).
    single_instance.LOCK_FILE.write_text("424242")
    single_instance._release()
    assert single_instance.LOCK_FILE.exists()


def test_release_is_a_safe_noop_when_lock_file_is_already_gone():
    single_instance._release()  # must not raise
