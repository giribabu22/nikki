"""Unified Interactive 3D Companion for Nikki (Robot and Human 3D Preview).

Features:
- Full 3D model switcher:
  * 3D Robot Companion (RobotExpressive with breakdance, jump, wave, thumbs-up)
  * 3D Anime Human Model (Nikki / Mira with school uniform, silver hair, expressions)
  * 3D Realistic Human Model (Michelle with samba dance, walking, waving poses)
- Looping locomotion: Walk, Run, SitIdle, Idle
- Dynamic gestures: Wave, Cheer, Dance, Jump, Expressions (Happy, Shy, Surprise)
- Interactive aura states: Reactive Listen glow, Turn toggle, and mouse drag.
- Seamless transparent desktop window.
"""
from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

def _reexec_venv_if_needed() -> None:
    try:
        from PySide6.QtQuick3D import QQuick3D  # noqa: F401
    except ImportError:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        venv_py = os.path.join(base_dir, ".venv", "Scripts", "python.exe")
        if os.path.isfile(venv_py) and os.path.normcase(sys.executable) != os.path.normcase(venv_py):
            import subprocess
            sys.exit(subprocess.call([venv_py] + sys.argv))

_reexec_venv_if_needed()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from nikki.avatar.avatar_3d import Avatar3DView

_window = None
_is_standalone = False

from nikki.avatar.avatar_3d import installed_models  # noqa: E402

# Only the models installed here (some aren't in the public repo).
MODELS = [
    (label, key) for label, key in (
        ("💃 3D Realistic Human (Michelle)", "michelle"),
        ("🤖 3D Robot Companion", "robot"),
        ("👩 3D Realistic Human (CloneX Mocap)", "human"),
        ("👧 3D Anime Human (Nikki)", "girl"),
    ) if key in installed_models()
]

ACTIONS = [
    # Row 0: Locomotion & Performance
    ("Idle 🌸", "Idle (Looping)", {"girl": "Idle", "robot": "Idle", "human": "idle", "michelle": "idle"}),
    ("Walk 🚶", "Walk (Physics)", {"girl": "Walk", "robot": "Walking", "human": "walk", "michelle": "sim_walk"}),
    ("Run 🏃", "Run (Looping)", {"girl": "Run", "robot": "Running", "human": "run", "michelle": "run"}),
    ("Dance 💃", "Samba Dance (Physics)", {"girl": "Cheer", "robot": "Dance", "human": "dance", "michelle": "sim_dance"}),
    # Row 1: Gestures & Poses
    ("Wave 👋", "Wave (One-shot)", {"girl": "Wave", "robot": "Wave", "human": "wave", "michelle": "wave"}),
    ("Cheer ✨", "Cheer (One-shot)", {"girl": "Cheer", "robot": "Jump", "human": "cheer", "michelle": "cheer"}),
    ("Sit 🪑", "Sit Down", {"girl": "SitIdle", "robot": "Sitting", "human": "sit", "michelle": "sit"}),
    ("Stand 🧍", "Stand Up", {"girl": "StandUp", "robot": "Standing", "human": "idle", "michelle": "idle"}),
    # Row 2: Emotions & Perception
    ("Happy 😊", "Happy / Yes", {"girl": "Expression_happy", "robot": "Yes", "human": "turn", "michelle": "happy"}),
    ("Shy 🥺", "Shy / Head Shake", {"girl": "Expression_shy", "robot": "No", "human": "idle", "michelle": "shy"}),
    ("Surprise 😲", "Surprise / Flair", {"girl": "Expression_surprised", "robot": "ThumbsUp", "human": "jump", "michelle": "surprise"}),
    # Row 3: Physics & Simulation moves from nikki-sim
    ("Jump 🦘", "Physics Jump", {"girl": "Cheer", "robot": "Jump", "human": "jump", "michelle": "sim_jump"}),
    ("Balance ⚖️", "Balance Recovery (Physics)", {"girl": "Idle", "robot": "Idle", "human": "idle", "michelle": "sim_balance"}),
    ("Stumble 💥", "Stumble Recovery (Physics)", {"girl": "Expression_shy", "robot": "No", "human": "turn", "michelle": "sim_stumble_back"}),
    ("Land 🛬", "Impact Landing (Physics)", {"girl": "Cheer", "robot": "Jump", "human": "jump", "michelle": "sim_land_soft"}),
]


class PreviewWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Nikki 3D Live Companion")
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint)
        self.setObjectName("PreviewWindow")
        self.setStyleSheet("""
            QWidget#PreviewWindow {
                background-color: #121422;
                color: #ffffff;
                font-family: 'Segoe UI', sans-serif;
            }
        """)
        self.resize(400, 680)
        screen = QApplication.primaryScreen()
        if screen:
            geom = screen.availableGeometry()
            self.move(
                geom.x() + (geom.width() - 400) // 2,
                geom.y() + (geom.height() - 680) // 2,
            )

        self._drag_pos = QPoint()
        self._current_facing = 1
        self._current_model_key = MODELS[0][1]

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # 3D Viewport
        self.view3d = Avatar3DView(self, model_type=self._current_model_key)
        self.view3d.setMinimumSize(360, 360)
        layout.addWidget(self.view3d, stretch=1)

        # Floating control panel
        panel = QWidget(self)
        panel.setStyleSheet("""
            QWidget {
                background: rgba(20, 22, 33, 238);
                border-radius: 14px;
                padding: 4px;
            }
            QLabel {
                color: #e2e8f0;
                font-size: 11px;
                font-weight: 600;
            }
            QComboBox {
                background: rgba(255, 255, 255, 28);
                color: #ffffff;
                border: 1px solid rgba(255, 255, 255, 45);
                border-radius: 6px;
                padding: 3px 8px;
                font-size: 11px;
                font-weight: 500;
            }
            QComboBox QAbstractItemView {
                background: #181a28;
                color: #ffffff;
                selection-background-color: #ec4899;
            }
            QPushButton {
                background: rgba(255, 255, 255, 22);
                color: #f8fafc;
                border: 1px solid rgba(255, 255, 255, 28);
                border-radius: 6px;
                padding: 6px 4px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background: rgba(255, 255, 255, 55);
                border-color: rgba(236, 72, 153, 140);
            }
            QPushButton:pressed {
                background: rgba(236, 72, 153, 190);
                color: #ffffff;
            }
        """)

        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(8, 8, 8, 8)
        panel_layout.setSpacing(5)

        # Top bar: Model selector + Turn + Close
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(2, 2, 2, 2)
        top_bar.setSpacing(6)
        top_bar.addWidget(QLabel("Model:"))

        self.combo_model = QComboBox()
        for label, _ in MODELS:
            self.combo_model.addItem(label)
        self.combo_model.currentIndexChanged.connect(self._on_model_changed)
        top_bar.addWidget(self.combo_model, stretch=1)

        btn_turn = QPushButton("Turn ⮂")
        btn_turn.setToolTip("Flip character facing direction")
        btn_turn.clicked.connect(self._toggle_facing)
        top_bar.addWidget(btn_turn)

        btn_close = QPushButton("✕")
        btn_close.setFixedWidth(26)
        btn_close.setToolTip("Close Preview")
        btn_close.clicked.connect(self._on_close)
        top_bar.addWidget(btn_close)
        panel_layout.addLayout(top_bar)

        # Active action indicator
        self.lbl_status = QLabel("Action: Idle (Looping)")
        self.lbl_status.setAlignment(Qt.AlignCenter)
        self.lbl_status.setStyleSheet("color: #ec4899; font-size: 11px; font-weight: bold; padding: 2px;")
        panel_layout.addWidget(self.lbl_status)

        # Action Grid: 4 rows x 4 columns
        grid = QGridLayout()
        grid.setContentsMargins(0, 2, 0, 0)
        grid.setSpacing(4)

        for idx in range(11):
            btn_name, status_desc, mapping = ACTIONS[idx]
            r = idx // 4
            c = idx % 4
            btn = QPushButton(btn_name)
            btn.clicked.connect(self._make_action_handler(mapping, status_desc))
            grid.addWidget(btn, r, c)

        # 12th button (Row 2, Column 3): Listen (Microphone Aura & Audio Pulse)
        btn_listen = QPushButton("Listen 🎙")
        btn_listen.setToolTip("Trigger reactive listening glow and speech audio bob")
        btn_listen.clicked.connect(self._on_listen)
        grid.addWidget(btn_listen, 2, 3)

        # Row 3 (4 physics moves: Jump, Balance, Stumble, Land)
        for idx in range(11, len(ACTIONS)):
            btn_name, status_desc, mapping = ACTIONS[idx]
            col = idx - 11
            btn = QPushButton(btn_name)
            btn.clicked.connect(self._make_action_handler(mapping, status_desc))
            grid.addWidget(btn, 3, col)

        panel_layout.addLayout(grid)
        layout.addWidget(panel)

        # Poll QML action to update indicator label if one-shot finishes
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(300)
        self._poll_timer.timeout.connect(self._sync_action_label)
        self._poll_timer.start()

    def _make_action_handler(self, mapping: dict[str, str], status_desc: str):
        def handler() -> None:
            self.lbl_status.setText(f"Action: {status_desc}")
            action_name = mapping.get(self._current_model_key, "Idle")
            self.view3d.set_action(action_name)
        return handler

    def _sync_action_label(self) -> None:
        try:
            root = self.view3d._root()
            if root is not None:
                current = root.property("action")
                if current in ("Idle", "idle") and not self.lbl_status.text().startswith("Action: Idle") and not self.lbl_status.text().startswith("Action: Listening"):
                    self.lbl_status.setText("Action: Idle (Looping)")
        except Exception:
            pass

    def _on_close(self) -> None:
        self.close()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._poll_timer and self._poll_timer.isActive():
            self._poll_timer.stop()
        event.accept()
        if _is_standalone:
            app = QApplication.instance()
            if app is not None:
                app.quit()

    def _on_listen(self) -> None:
        self.lbl_status.setText("Action: Listening (Aura & Voice Active)")
        self.view3d.set_status("listening")
        self.view3d.apply({"voiceLevel": 1.0, "talkBob": 3.0})
        QTimer.singleShot(2500, lambda: (
            self.view3d.set_status("idle"),
            self.view3d.apply({"voiceLevel": 0.0, "talkBob": 0.0}),
            self.lbl_status.setText("Action: Idle (Looping)")
        ))

    def _on_model_changed(self, idx: int) -> None:
        if 0 <= idx < len(MODELS):
            _, model_key = MODELS[idx]
            self._current_model_key = model_key
            self.view3d.set_model(model_key)
            self.view3d.set_facing(self._current_facing)
            default_idle = "idle" if model_key in ("human", "michelle") else "Idle"
            self.view3d.set_action(default_idle)
            self.lbl_status.setText("Action: Idle (Looping)")

    def _toggle_facing(self) -> None:
        self._current_facing *= -1
        self.view3d.set_facing(self._current_facing)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()


def main() -> None:
    global _window, _is_standalone
    _is_standalone = True
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    if not MODELS:
        sys.exit("No 3D models are installed under nikki/assets/3d -- see README, '3D avatar'.")

    try:
        from PySide6.QtGui import QSurfaceFormat
        _fmt = QSurfaceFormat()
        _fmt.setAlphaBufferSize(8)
        _fmt.setDepthBufferSize(24)
        _fmt.setStencilBufferSize(8)
        QSurfaceFormat.setDefaultFormat(_fmt)
    except Exception:
        pass

    app = QApplication.instance() or QApplication(sys.argv)
    _window = PreviewWindow()
    _window.show()
    _window.raise_()
    _window.activateWindow()
    print("Nikki: 3D Companion window opened and ready.", flush=True)
    code = app.exec()
    sys.exit(code)


if __name__ == "__main__":
    main()
