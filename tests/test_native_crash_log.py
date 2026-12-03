import faulthandler

from nikki.core import crash_reporter


def _reporter(tmp_path):
    return crash_reporter.CrashReporter(prefs_path=tmp_path / "prefs.json", crash_dir=tmp_path / "crashes")


def test_native_log_starts_a_block_and_points_faulthandler_at_it(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(faulthandler, "enable", lambda file, all_threads: seen.update(file=file, all_threads=all_threads))
    rep = _reporter(tmp_path)
    path = rep.enable_native_log()
    assert path == tmp_path / "crashes" / "native.log"
    assert seen["all_threads"] is True
    assert seen["file"].name == str(path)
    assert path.read_text(encoding="utf-8").startswith("\n--- ")
    assert rep.enable_native_log() == path
    seen["file"].close()


def test_a_big_native_log_is_rotated_on_start(tmp_path, monkeypatch):
    monkeypatch.setattr(faulthandler, "enable", lambda file, all_threads: file.close())
    monkeypatch.setattr(crash_reporter, "NATIVE_LOG_MAX_BYTES", 10)
    crashes = tmp_path / "crashes"
    crashes.mkdir()
    (crashes / "native.log").write_text("x" * 50, encoding="utf-8")
    _reporter(tmp_path).enable_native_log()
    assert (crashes / "native.log.1").read_text(encoding="utf-8") == "x" * 50
    assert "x" not in (crashes / "native.log").read_text(encoding="utf-8")


def test_only_a_fault_in_the_last_run_counts(tmp_path):
    crashes = tmp_path / "crashes"
    crashes.mkdir()
    log = crashes / "native.log"
    log.write_text(
        "\n--- 2026-12-01T10:00:00 pid 1 v\nWindows fatal exception: code 0xc0000374\n\nThread 0x1 ...\n"
        "\n--- 2026-12-02T10:00:00 pid 2 v\n",
        encoding="utf-8",
    )
    rep = _reporter(tmp_path)
    assert rep.previous_native_fault() is None
    with log.open("a", encoding="utf-8") as fh:
        fh.write("Windows fatal exception: access violation\n\nCurrent thread 0x2 (most recent call first):\n")
    assert rep.previous_native_fault() == "Windows fatal exception: access violation"


def test_no_log_means_no_fault(tmp_path):
    assert _reporter(tmp_path).previous_native_fault() is None


def test_install_reports_the_last_runs_fault_and_opens_a_new_block(tmp_path, monkeypatch):
    monkeypatch.setattr(faulthandler, "enable", lambda file, all_threads: file.close())
    crashes = tmp_path / "crashes"
    crashes.mkdir()
    (crashes / "native.log").write_text("\n--- old pid 1 v\nFatal Python error: Aborted\n", encoding="utf-8")
    errors = []

    class _Log:
        def error(self, *args):
            errors.append(args[0] % args[1:])

    monkeypatch.setattr(crash_reporter.app_log, "get", lambda name: _Log())
    monkeypatch.setattr(crash_reporter.sys, "excepthook", crash_reporter.sys.excepthook)
    monkeypatch.setattr(crash_reporter.threading, "excepthook", crash_reporter.threading.excepthook)
    rep = _reporter(tmp_path)
    rep.install()
    assert errors == ["the last run hit a native fault: Fatal Python error: Aborted (see native.log)"]
    assert rep.previous_native_fault() is None
