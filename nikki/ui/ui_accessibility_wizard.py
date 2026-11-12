"""Accessibility Mode Calibration Wizard (Phase 3).

Guides a tester through enabling Accessibility Mode and Large-Target Mode,
recentering and tuning the head-steered cursor, verifying a large-target hit,
and optionally running the 5-point eye-gaze calibration.

Follows the pure-model / thin-QDialog split: `CalibrationWizardModel` has no
Qt imports and drives `state.accessibility` + `state.gestures` directly.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

WIZARD_STEPS: tuple[tuple[str, str], ...] = (
    (
        "welcome",
        "Accessibility Mode lets you browse and control Nikki hands-free using voice, "
        "head steering, pinch/dwell, and enlarged targets.",
    ),
    (
        "cursor",
        "Sit comfortably and recenter the head-steered cursor, pick a speed preset, "
        "and tap the large test target below without using your hands.",
    ),
    (
        "gaze",
        "Optional: run the 5-point eye calibration so 'click this' and 'move cursor here' "
        "follow where you look. You can skip this step if using head + voice only.",
    ),
    (
        "ready",
        "Accessibility Mode is ready. Try hands-free browsing: say 'open website wikipedia.org', "
        "'scroll down', 'read this page', 'click <link>', or 'go back'.",
    ),
)

_PRESET_CHANGES = {
    "steady": ("slower", "steadier"),
    "balanced": ("reset",),
    "fast": ("faster", "more_sensitive"),
}


@dataclass
class WizardState:
    step_index: int = 0
    large_target: bool = True
    target_hit: bool = False
    gaze_calibrated: bool = False
    status_note: str = ""
    completed: bool = False


class CalibrationWizardModel:
    """Pure state machine for the Accessibility Calibration Wizard."""

    def __init__(self, state) -> None:
        self._state = state
        a11y = getattr(state, "accessibility", None)
        gestures = getattr(state, "gestures", None)
        self.data = WizardState(
            large_target=bool(getattr(a11y, "large_target", True)) if a11y is not None else True,
            gaze_calibrated=bool(getattr(gestures, "gaze_calibrated", False)) if gestures is not None else False,
        )

    @property
    def step_name(self) -> str:
        return WIZARD_STEPS[self.data.step_index][0]

    @property
    def step_description(self) -> str:
        return WIZARD_STEPS[self.data.step_index][1]

    @property
    def can_go_back(self) -> bool:
        return self.data.step_index > 0

    @property
    def is_last_step(self) -> bool:
        return self.data.step_index >= len(WIZARD_STEPS) - 1

    def set_large_target(self, on: bool) -> None:
        self.data.large_target = bool(on)
        a11y = getattr(self._state, "accessibility", None)
        if a11y is not None:
            a11y.set_large_target(self.data.large_target)

    def recenter_cursor(self) -> str:
        gestures = getattr(self._state, "gestures", None)
        if gestures is not None and hasattr(gestures, "recenter"):
            gestures.recenter()
            self.data.status_note = "Cursor recentered to your current head posture."
        else:
            self.data.status_note = "Gesture controller isn't attached right now."
        return self.data.status_note

    def apply_cursor_preset(self, preset: str) -> str:
        gestures = getattr(self._state, "gestures", None)
        changes = _PRESET_CHANGES.get(preset, ("reset",))
        if gestures is not None and hasattr(gestures, "tune"):
            line = ""
            for ch in changes:
                line = gestures.tune(ch)
            self.data.status_note = line or f"Applied {preset} preset."
        else:
            self.data.status_note = f"Selected {preset} preset."
        return self.data.status_note

    def record_target_hit(self) -> str:
        self.data.target_hit = True
        self.data.status_note = "Large target acquired!"
        return self.data.status_note

    def start_gaze_calibration(self) -> bool:
        gestures = getattr(self._state, "gestures", None)
        if gestures is None or not getattr(gestures, "running", False):
            self.data.status_note = "Start gesture control first to run camera eye calibration, or skip to continue."
            return False
        gestures.start_gaze_calibration()
        self.data.status_note = "Follow each orange dot until it moves."
        return True

    def on_gaze_calibration_done(self, ok: bool = False, **_ignored) -> None:
        self.data.gaze_calibrated = bool(ok)
        self.data.status_note = (
            "5-point eye calibration saved."
            if ok
            else "Eye calibration did not complete; you can retry or skip."
        )

    def next_step(self) -> str:
        if not self.is_last_step:
            self.data.step_index += 1
        return self.step_name

    def back_step(self) -> str:
        if self.can_go_back:
            self.data.step_index -= 1
        return self.step_name

    def finish(self) -> dict:
        a11y = getattr(self._state, "accessibility", None)
        snap = {}
        if a11y is not None:
            a11y.enable(large_target=self.data.large_target)
            snap = a11y.record_calibrated()
        self.data.completed = True
        return snap


class CalibrationWizardDialog(QDialog):
    """Guided 4-step Accessibility Calibration Wizard window."""

    def __init__(self, state, parent=None) -> None:
        super().__init__(parent)
        self._state = state
        self.model = CalibrationWizardModel(state)
        self.setWindowTitle("Nikki -- Accessibility Calibration Wizard")
        self.resize(520, 420)

        layout = QVBoxLayout(self)
        self._step_label = QLabel()
        self._step_label.setStyleSheet("font-weight: bold; font-size: 15px;")
        layout.addWidget(self._step_label)

        self._desc_label = QLabel()
        self._desc_label.setWordWrap(True)
        layout.addWidget(self._desc_label)

        self._large_target_chk = QCheckBox("Enable Large-Target Mode (bigger hit targets, text, and web links)")
        self._large_target_chk.setChecked(self.model.data.large_target)
        self._large_target_chk.toggled.connect(self._on_large_target_toggled)
        layout.addWidget(self._large_target_chk)

        # Step 2 controls (cursor)
        self._cursor_row = QHBoxLayout()
        self._recenter_btn = QPushButton("Recenter Cursor")
        self._recenter_btn.clicked.connect(self._on_recenter)
        self._steady_btn = QPushButton("Steady")
        self._steady_btn.clicked.connect(lambda: self._on_preset("steady"))
        self._balanced_btn = QPushButton("Balanced")
        self._balanced_btn.clicked.connect(lambda: self._on_preset("balanced"))
        self._fast_btn = QPushButton("Fast")
        self._fast_btn.clicked.connect(lambda: self._on_preset("fast"))
        for btn in (self._recenter_btn, self._steady_btn, self._balanced_btn, self._fast_btn):
            self._cursor_row.addWidget(btn)
        layout.addLayout(self._cursor_row)

        self._test_target_btn = QPushButton("Large Test Target (Pinch / Dwell / Click Here)")
        self._test_target_btn.clicked.connect(self._on_test_target)
        layout.addWidget(self._test_target_btn)

        # Step 3 controls (gaze)
        self._gaze_btn = QPushButton("Start 5-Point Eye Calibration")
        self._gaze_btn.clicked.connect(self._on_start_gaze)
        layout.addWidget(self._gaze_btn)

        self._status_label = QLabel("")
        self._status_label.setWordWrap(True)
        layout.addWidget(self._status_label)

        layout.addStretch(1)

        nav = QHBoxLayout()
        self._back_btn = QPushButton("Back")
        self._back_btn.clicked.connect(self._on_back)
        self._next_btn = QPushButton("Next")
        self._next_btn.clicked.connect(self._on_next)
        nav.addWidget(self._back_btn)
        nav.addStretch(1)
        nav.addWidget(self._next_btn)
        layout.addLayout(nav)

        self._sync_ui()

    def _apply_large_target_styles(self) -> None:
        large = self.model.data.large_target
        min_h = 56 if large else 32
        font_sz = 15 if large else 12
        self._test_target_btn.setMinimumHeight(min_h)
        self._test_target_btn.setStyleSheet(
            f"font-size: {font_sz}px; font-weight: bold; padding: 10px; "
            + ("border: 2px solid #ff8c00; border-radius: 8px;" if large else "")
        )
        for btn in (self._recenter_btn, self._steady_btn, self._balanced_btn, self._fast_btn, self._gaze_btn, self._back_btn, self._next_btn):
            btn.setMinimumHeight(44 if large else 28)

    def _sync_ui(self) -> None:
        step = self.model.step_name
        idx = self.model.data.step_index + 1
        total = len(WIZARD_STEPS)
        self._step_label.setText(f"Step {idx} of {total}: {step.title()}")
        self._desc_label.setText(self.model.step_description)
        self._status_label.setText(self.model.data.status_note)

        self._large_target_chk.setVisible(step == "welcome")
        for w in (self._recenter_btn, self._steady_btn, self._balanced_btn, self._fast_btn, self._test_target_btn):
            w.setVisible(step == "cursor")
        self._gaze_btn.setVisible(step == "gaze")
        self._back_btn.setEnabled(self.model.can_go_back)
        self._next_btn.setText("Finish & Enable" if self.model.is_last_step else "Next")
        self._apply_large_target_styles()

    def _on_large_target_toggled(self, checked: bool) -> None:
        self.model.set_large_target(checked)
        self._apply_large_target_styles()

    def _on_recenter(self) -> None:
        self.model.recenter_cursor()
        self._sync_ui()

    def _on_preset(self, preset: str) -> None:
        self.model.apply_cursor_preset(preset)
        self._sync_ui()

    def _on_test_target(self) -> None:
        self.model.record_target_hit()
        self._sync_ui()

    def _on_start_gaze(self) -> None:
        self.model.start_gaze_calibration()
        self._sync_ui()

    def _on_back(self) -> None:
        self.model.back_step()
        self._sync_ui()

    def _on_next(self) -> None:
        if self.model.is_last_step:
            self.model.finish()
            self.accept()
        else:
            self.model.next_step()
            self._sync_ui()
