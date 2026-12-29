from __future__ import annotations

import json
import threading
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QListWidget, QPushButton, QVBoxLayout, QWidget

from nikki.ui.ui_rows import Row, SwitchRow, group, section

SHOWN = 10


def _default_status() -> dict:
    from nikki.ai import request_router as rr

    from nikki.agent import everyday

    on = rr.enabled()
    model = rr.router_model(refresh=True) if on else ""
    loaded = bool(model) and any(rr._same(model, m) for m in rr.loaded_models())
    return {"on": on, "model": model, "loaded": loaded, "checks": everyday.enabled()}


def _default_recent() -> list[dict]:
    from nikki.ai import request_router as rr

    return rr.recent()


def _default_warm():
    from nikki.ai import request_router as rr

    return rr.warm(force=True)


def _default_save_env(key: str, value: str) -> None:
    from nikki.ui import ui_hub_runtime

    ui_hub_runtime._save_env(key, value)


def _default_feedback(entry: dict) -> None:
    from nikki.core.config import DATA_DIR

    with open(DATA_DIR / "ai_routing_feedback.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": time.time(), "text": entry.get("text", ""), "kind": entry.get("kind", ""),
                             "tool": entry.get("tool", ""), "args": entry.get("args", {}),
                             "outcome": entry.get("outcome", "")}) + "\n")


def status_line(info: dict) -> str:
    if not info.get("on"):
        return "Off: keyword commands decide first, as before."
    model = info.get("model")
    if not model:
        return ("No model with room yet: it needs qwen2.5:7b-instruct and about 5.5 GB of free graphics memory. "
                "Keywords decide meanwhile.")
    if info.get("loaded"):
        return f"{model} is ready and decides in about a second, on this PC."
    return f"{model} loads on first use; until then keywords decide."


def decision_line(entry: dict) -> str:
    what = entry.get("tool") or entry.get("kind") or "?"
    outcome = entry.get("outcome") or entry.get("kind") or ""
    return f"“{entry.get('text', '')}” → {what} · {outcome} · {entry.get('ms', 0)} ms"


WARM_WAIT_S = 150.0


def warm_line(ok: Optional[bool], model: str, reason: str) -> str:
    name = model or "The model"
    if ok:
        return f"{name} is loaded and decides in about a second."
    if ok is None:
        return f"{name} is still loading; keywords decide until it is ready."
    return f"Couldn't load {model or 'the model'}: {reason or 'unknown error'}. Keywords decide meanwhile."


class _Bridge(QObject):
    loaded = Signal(dict, list)
    warmed = Signal(object, str, str)


class DecideSection(QWidget):
    def __init__(
        self,
        status: Callable[[], dict] = _default_status,
        recent: Callable[[], list[dict]] = _default_recent,
        warm: Callable[[], object] = _default_warm,
        save_env: Callable[[str, str], None] = _default_save_env,
        feedback: Callable[[dict], None] = _default_feedback,
        background: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._status, self._recent, self._warm = status, recent, warm
        self._save_env, self._feedback = save_env, feedback
        self._background = background
        self._busy = False
        self._filling = False
        self._entries: list[dict] = []
        self._bridge = _Bridge()
        self._bridge.loaded.connect(self.show_info)
        self._bridge.warmed.connect(self.show_warm_result)
        self._warming = False
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        col.addWidget(section("How Nikki decides"))
        self.switch = QCheckBox()
        self.switch.toggled.connect(self._toggled)
        self.switch_row = SwitchRow(
            "brain", "purple", "AI decides every request",
            "A model on this PC reads what you say and picks the action, so you can say it your own way.",
            switch=self.switch,
        )
        self.checks = QCheckBox()
        self.checks.toggled.connect(self._checks_toggled)
        self.checks_row = SwitchRow(
            "check", "green", "Check it really worked",
            "After an action she looks: the window opened, the music plays, the reminder was saved. "
            "She retries once, or tells you it failed.",
            switch=self.checks,
        )
        self.model_row = Row("flash", "blue", "Deciding model", "Checking…")
        self.warm_btn = QPushButton("Load now")
        self.warm_btn.clicked.connect(self._load_model)
        self.warm_btn.hide()
        self.model_row.trail(self.warm_btn)
        self.recent_row = Row("history", "grey", "Recent decisions", "Nothing decided yet")
        self.wrong_btn = QPushButton("That was wrong")
        self.wrong_btn.setToolTip("Save the selected decision so it can be added to the routing test set")
        self.wrong_btn.clicked.connect(self._mark_wrong)
        self.wrong_btn.setEnabled(False)
        self.recent_row.trail(self.wrong_btn)
        self.list = QListWidget()
        self.list.setMaximumHeight(180)
        self.list.currentRowChanged.connect(lambda i: self.wrong_btn.setEnabled(i >= 0))
        col.addLayout(group([self.switch_row, self.checks_row, self.model_row, self.recent_row]))
        col.addWidget(self.list)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        if not self._background:
            self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._timer.isActive():
            self._timer.start(10_000)
        self.refresh()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:
        self._timer.stop()
        super().closeEvent(event)

    def _tick(self) -> None:
        if self.isVisible():
            self.refresh()

    def refresh(self) -> None:
        if self._busy:
            return
        self._busy = True
        if self._background:
            threading.Thread(target=self._load, name="hub-routing", daemon=True).start()
        else:
            self._load()

    def _load(self) -> None:
        try:
            info = self._status()
        except Exception:
            info = {}
        try:
            entries = self._recent()[:SHOWN]
        except Exception:
            entries = []
        self._bridge.loaded.emit(info, entries)

    def show_info(self, info: dict, entries: list) -> None:
        self._busy = False
        self._filling = True
        try:
            self.switch.setChecked(bool(info.get("on")))
            self.checks.setChecked(bool(info.get("checks", True)))
            self.warm_btn.setVisible(bool(info.get("on") and info.get("model") and not info.get("loaded")))
            if not self._warming:
                self.model_row.sub.setText(status_line(info))
                self.warm_btn.setEnabled(True)
            if entries != self._entries:
                self._entries = list(entries)
                self.list.clear()
                self.list.addItems([decision_line(e) for e in self._entries])
                self.wrong_btn.setEnabled(False)
            self.recent_row.sub.setText(
                f"The last {len(self._entries)} requests the model looked at" if self._entries else "Nothing decided yet"
            )
        finally:
            self._filling = False

    def _toggled(self, on: bool) -> None:
        if self._filling:
            return
        self._save_env("NIKKI_AI_FIRST", "true" if on else "false")
        self.refresh()

    def _checks_toggled(self, on: bool) -> None:
        if self._filling:
            return
        self._save_env("NIKKI_ACTION_CHECKS", "true" if on else "false")

    def _load_model(self) -> None:
        if self._warming:
            return
        self._warming = True
        self.warm_btn.setEnabled(False)
        self.model_row.sub.setText("Loading the model…")
        if self._background:
            threading.Thread(target=self._warm_and_report, name="hub-routing-warm", daemon=True).start()
        else:
            self._warm_and_report()

    def _warm_and_report(self) -> None:
        try:
            job = self._warm()
        except Exception as exc:
            self._report_warm(False, "", type(exc).__name__)
            return
        if job is None or not hasattr(job, "wait"):
            self._report_warm(False, "", "loading could not start")
            return
        finished = job.wait(WARM_WAIT_S)
        ok = getattr(job, "ok", None) if finished else None
        self._report_warm(ok, str(getattr(job, "model", "") or ""), str(getattr(job, "reason", "") or ""))

    def _report_warm(self, ok: Optional[bool], model: str, reason: str) -> None:
        try:
            self._bridge.warmed.emit(ok, model, reason)
        except RuntimeError:
            pass

    def show_warm_result(self, ok: object, model: str, reason: str) -> None:
        self._warming = False
        self.model_row.sub.setText(warm_line(ok if ok is None else bool(ok), model, reason))
        self.warm_btn.setEnabled(not ok)
        if ok:
            self.warm_btn.hide()
            self.refresh()

    def _mark_wrong(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self._entries):
            self._feedback(self._entries[row])
            self.list.item(row).setText(decision_line(self._entries[row]) + " · marked wrong")
            self.wrong_btn.setEnabled(False)


def add_section(win, col: QVBoxLayout) -> DecideSection:
    widget = DecideSection()
    win._routing_section = widget
    col.addWidget(widget)
    return widget
