"""Asks before downloading an optional add-on (nikki/core/packs.py), fetches
it off the UI thread with toasts for progress, then runs what the user asked
for. A feature that needs a pack calls offer(); nothing is downloaded unless
the user says yes."""
from __future__ import annotations

import threading
from typing import Callable, Optional

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QMessageBox, QWidget

from nikki.core import packs


class _Relay(QObject):
    done = Signal(object, bool, str)


_relay: Optional[_Relay] = None
_busy: set[str] = set()


def _get_relay() -> _Relay:
    global _relay
    if _relay is None:
        _relay = _Relay()
        _relay.done.connect(_finish, Qt.QueuedConnection)
    return _relay


def _finish(callback, ok: bool, message: str) -> None:
    if callback is not None:
        callback(ok, message)


def _toast(title: str, text: str, tone: str = "blue") -> None:
    try:
        from nikki.ui import ui_toast

        ui_toast.post(title, text, "download", tone, 6000)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ui.ui_packs:42", _nikki_exc)


def ask(parent: Optional[QWidget], name: str) -> bool:
    pack = packs.PACKS[name]
    box = QMessageBox(parent)
    box.setWindowTitle(f"Download {pack.title}?")
    box.setText(packs.describe(name))
    box.setInformativeText("It downloads once from PyPI and is checked before use. Download it now?")
    box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
    box.setDefaultButton(QMessageBox.Yes)
    return box.exec() == QMessageBox.Yes


def download(name: str, then: Optional[Callable[[bool, str], None]] = None) -> bool:
    if name in _busy:
        _toast(packs.PACKS[name].title, "Already downloading…")
        return False
    _busy.add(name)
    relay = _get_relay()
    pack = packs.PACKS[name]
    _toast(f"Getting {pack.title}", f"About {packs.download_mb(name)} MB, one time.")

    def run() -> None:
        try:
            ok, message = packs.install(name, progress=lambda msg: None)
        finally:
            _busy.discard(name)
        _toast(pack.title, message, "green" if ok else "orange")
        relay.done.emit(then, ok, message)

    threading.Thread(target=run, name=f"pack-{name}", daemon=True).start()
    return True


def offer(parent: Optional[QWidget], name: str, then: Callable[[], None],
          ask_fn: Callable[[Optional[QWidget], str], bool] = ask) -> bool:
    """Run `then` now if the pack is there; otherwise ask, download, and run
    it once the download succeeds. Returns whether `then` ran right away."""
    if packs.installed(name):
        then()
        return True
    if not ask_fn(parent, name):
        return False
    download(name, lambda ok, _msg: then() if ok else None)
    return False
