"""Dev-workflow delight: build success/failure and downloads-completed --
the two "notice what happened on my computer" reactions a dev-focused
desktop pet is missing without touching any IDE-specific integration.

Both are plain filesystem polling (same background-thread shape as every
other sensor in this codebase: available()/opt-in gate, start()/stop(),
the classification logic kept pure and separate from the polling so tests
can drive it directly):

  - Build status: a user's build/CI script writes its outcome to a small
    status file (NIKKI_BUILD_STATUS_FILE) after each run -- e.g.
    `echo success > .nikki_build_status` as the last line of a build task,
    or a CI webhook script. Nikki never runs the build herself (that would
    mean silently executing an arbitrary configured command on a timer,
    which is a much bigger trust boundary than reading a file); she only
    reacts to the file's content changing.
  - Downloads: the user's Downloads folder is polled for new, fully-written
    files (in-progress browser downloads use extensions like .crdownload/
    .part/.tmp/.download, which are filtered out so a reaction doesn't fire
    on a half-finished file).

Both are opt-in (off unless configured) since they read filesystem state
outside the app's own data directory.

Events published:
  - "build_success" / "build_failure"   no payload
  - "download_completed"                {"text": filename} (same payload
    key as the "notification" event, so the reaction table's prefix
    formatting works unmodified)
"""
from __future__ import annotations

import os
import threading

_POLL_S = 2.0
_PARTIAL_SUFFIXES = (".crdownload", ".part", ".tmp", ".download", ".partial")

_SUCCESS_WORDS = ("success", "succeeded", "passed", "pass", "ok", "green", "0")
_FAILURE_WORDS = ("failure", "failed", "fail", "error", "red")


def build_status_file() -> str:
    return os.getenv("NIKKI_BUILD_STATUS_FILE", "").strip()


def downloads_watch_enabled() -> bool:
    return os.getenv("NIKKI_DOWNLOAD_WATCH", "false").strip().lower() == "true"


def downloads_dir() -> str:
    configured = os.getenv("NIKKI_DOWNLOADS_DIR", "").strip()
    if configured:
        return configured
    return str(os.path.join(os.path.expanduser("~"), "Downloads"))


def classify_build_status(content: str) -> str | None:
    """Maps a status file's content to "success"/"failure"/None (unknown/
    empty), tolerant of whitespace/case and either a word or a bare exit
    code. Pure so tests can drive every wording variant directly."""
    text = (content or "").strip().lower()
    if not text:
        return None
    if text in _SUCCESS_WORDS:
        return "success"
    if text in _FAILURE_WORDS:
        return "failure"
    try:
        code = int(text)
        return "success" if code == 0 else "failure"
    except ValueError:
        return None


def is_partial_download(name: str) -> bool:
    return name.lower().endswith(_PARTIAL_SUFFIXES)


def new_completed_downloads(before: set[str], after: set[str]) -> list[str]:
    """Filenames present in `after` but not `before`, excluding in-progress
    download artifacts -- pure so tests can drive it with fake listings."""
    return sorted(name for name in after - before if not is_partial_download(name))


class DevWatcher:
    """Background thread publishing build_success/build_failure/
    download_completed. Both sub-watches are independently opt-in (a build
    status file configured / NIKKI_DOWNLOAD_WATCH=true); either or both can
    be inert with zero cost beyond a no-op poll. First poll seeds the
    downloads baseline silently -- a restart never replays every file
    already in the folder as a fresh "completed" event."""

    def __init__(
        self,
        bus=None,
        poll_s: float = _POLL_S,
        status_path_fn=build_status_file,
        downloads_dir_fn=downloads_dir,
        downloads_enabled_fn=downloads_watch_enabled,
    ):
        self._bus = bus
        self._poll_s = poll_s
        self._status_path_fn = status_path_fn
        self._downloads_dir_fn = downloads_dir_fn
        self._downloads_enabled_fn = downloads_enabled_fn
        self._last_status_content: str | None = None
        self._last_downloads: set[str] | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def subscribe_to(self, bus) -> None:
        self._bus = bus

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._thread = None

    def check(self) -> None:
        self._check_build_status()
        self._check_downloads()

    def _check_build_status(self) -> None:
        path = self._status_path_fn()
        if not path:
            return
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                content = f.read()
        except OSError:
            return
        if content == self._last_status_content:
            return
        seeded = self._last_status_content is not None
        self._last_status_content = content
        if not seeded:
            return
        outcome = classify_build_status(content)
        if outcome and self._bus is not None:
            self._bus.publish(f"build_{outcome}")

    def _check_downloads(self) -> None:
        if not self._downloads_enabled_fn():
            return
        try:
            names = set(os.listdir(self._downloads_dir_fn()))
        except OSError:
            return
        if self._last_downloads is None:
            self._last_downloads = names
            return
        completed = new_completed_downloads(self._last_downloads, names)
        self._last_downloads = names
        if self._bus is not None:
            for name in completed:
                self._bus.publish("download_completed", text=name)

    def _run(self) -> None:
        while not self._stop.wait(self._poll_s):
            try:
                self.check()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("companion.dev_watch:171", _nikki_exc)
