"""Tests for nikki/companion/dev_watch.py -- build success/failure and
downloads-completed reactions.

Covers the pure classification/diff functions, the watcher's seeding
behavior (no replay of pre-existing state), and the opt-in gates."""
from nikki.companion.dev_watch import DevWatcher, classify_build_status, is_partial_download, new_completed_downloads


# -- pure classification -----------------------------------------------------

def test_classify_build_status_success_words():
    for text in ("success", "SUCCESS", " Succeeded ", "passed", "pass", "ok", "green", "0"):
        assert classify_build_status(text) == "success", text


def test_classify_build_status_failure_words():
    for text in ("failure", "FAILED", "fail", "error", "red", "1", "-1", "2"):
        assert classify_build_status(text) == "failure", text


def test_classify_build_status_unknown_or_empty():
    assert classify_build_status("") is None
    assert classify_build_status("   ") is None
    assert classify_build_status("banana") is None


def test_is_partial_download():
    assert is_partial_download("movie.mp4.crdownload") is True
    assert is_partial_download("report.pdf.part") is True
    assert is_partial_download("archive.zip.tmp") is True
    assert is_partial_download("report.pdf") is False


def test_new_completed_downloads_excludes_partials_and_existing():
    before = {"old.pdf"}
    after = {"old.pdf", "new.pdf", "still-going.crdownload"}
    assert new_completed_downloads(before, after) == ["new.pdf"]


def test_new_completed_downloads_empty_when_nothing_new():
    before = {"a.txt", "b.txt"}
    assert new_completed_downloads(before, before) == []


# -- watcher: build status ----------------------------------------------------

class _FakeBus:
    def __init__(self):
        self.events = []

    def publish(self, event_name, **payload):
        self.events.append((event_name, payload))


def test_build_status_first_read_seeds_silently(tmp_path):
    status_file = tmp_path / "status.txt"
    status_file.write_text("success")
    bus = _FakeBus()
    watcher = DevWatcher(bus, status_path_fn=lambda: str(status_file))
    watcher.check()
    assert bus.events == []


def test_build_status_change_publishes_success(tmp_path):
    status_file = tmp_path / "status.txt"
    status_file.write_text("running")
    bus = _FakeBus()
    watcher = DevWatcher(bus, status_path_fn=lambda: str(status_file))
    watcher.check()  # seed
    status_file.write_text("success")
    watcher.check()
    assert ("build_success", {}) in bus.events


def test_build_status_change_publishes_failure(tmp_path):
    status_file = tmp_path / "status.txt"
    status_file.write_text("running")
    bus = _FakeBus()
    watcher = DevWatcher(bus, status_path_fn=lambda: str(status_file))
    watcher.check()  # seed
    status_file.write_text("failed")
    watcher.check()
    assert ("build_failure", {}) in bus.events


def test_build_status_unchanged_content_publishes_nothing(tmp_path):
    status_file = tmp_path / "status.txt"
    status_file.write_text("success")
    bus = _FakeBus()
    watcher = DevWatcher(bus, status_path_fn=lambda: str(status_file))
    watcher.check()  # seed
    watcher.check()
    assert bus.events == []


def test_build_status_missing_path_is_inert():
    bus = _FakeBus()
    watcher = DevWatcher(bus, status_path_fn=lambda: "")
    watcher.check()
    watcher.check()
    assert bus.events == []


def test_build_status_missing_file_is_inert(tmp_path):
    bus = _FakeBus()
    missing = tmp_path / "does-not-exist.txt"
    watcher = DevWatcher(bus, status_path_fn=lambda: str(missing))
    watcher.check()
    assert bus.events == []


# -- watcher: downloads --------------------------------------------------------

def test_downloads_disabled_by_default_is_inert(tmp_path):
    (tmp_path / "file.pdf").write_text("x")
    bus = _FakeBus()
    watcher = DevWatcher(
        bus,
        status_path_fn=lambda: "",
        downloads_dir_fn=lambda: str(tmp_path),
        downloads_enabled_fn=lambda: False,
    )
    watcher.check()
    (tmp_path / "new.pdf").write_text("x")
    watcher.check()
    assert bus.events == []


def test_downloads_first_poll_seeds_silently(tmp_path):
    (tmp_path / "existing.pdf").write_text("x")
    bus = _FakeBus()
    watcher = DevWatcher(
        bus,
        status_path_fn=lambda: "",
        downloads_dir_fn=lambda: str(tmp_path),
        downloads_enabled_fn=lambda: True,
    )
    watcher.check()
    assert bus.events == []


def test_downloads_new_file_publishes_download_completed(tmp_path):
    bus = _FakeBus()
    watcher = DevWatcher(
        bus,
        status_path_fn=lambda: "",
        downloads_dir_fn=lambda: str(tmp_path),
        downloads_enabled_fn=lambda: True,
    )
    watcher.check()  # seed (empty dir)
    (tmp_path / "report.pdf").write_text("x")
    watcher.check()
    assert ("download_completed", {"text": "report.pdf"}) in bus.events


# -- start()/stop() lifecycle -------------------------------------------


def test_stop_resets_thread_so_a_later_start_actually_restarts():
    # Regression: stop() used to set the shutdown Event but never reset
    # self._thread to None or join it -- a later start() call saw
    # self._thread is not None and silently no-opped, leaving the watcher
    # permanently dead until process restart even though it looked "on".
    watcher = DevWatcher(status_path_fn=lambda: "")
    watcher.start()
    assert watcher._thread is not None
    first_thread = watcher._thread
    watcher.stop()
    assert watcher._thread is None
    assert not first_thread.is_alive()
    watcher.start()
    assert watcher._thread is not None
    assert watcher._thread.is_alive()
    watcher.stop()


def test_downloads_partial_file_does_not_publish(tmp_path):
    bus = _FakeBus()
    watcher = DevWatcher(
        bus,
        status_path_fn=lambda: "",
        downloads_dir_fn=lambda: str(tmp_path),
        downloads_enabled_fn=lambda: True,
    )
    watcher.check()  # seed
    (tmp_path / "movie.mp4.crdownload").write_text("x")
    watcher.check()
    assert bus.events == []
