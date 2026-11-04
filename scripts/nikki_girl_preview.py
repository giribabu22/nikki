"""Interactive Desktop Preview for Nikki Anime Girl Character.

Renders the silver-haired twintail chibi anime girl directly from the user's artwork.
Features full 4-angle 3D-style turnaround (front, 3/4, side, back), idle breathing,
walking stride, mood auras, and desktop dragging.
"""
import sys
import math
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ART_DIR = PROJECT_ROOT / "nikki" / "assets" / "art"
VIEWS = ("front", "three_quarter", "side", "back")
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class NikkiGirlView(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

        self.pixmaps = {view: QPixmap(str(ART_DIR / f"nikki_{view}_clean.png")) for view in VIEWS}

        self.current_view = "front"
        self.facing = 1  # 1 = right, -1 = left
        self.status = "idle"  # idle, walking, listening, thinking
        self.mood = "happy"

        self._start_time = time.monotonic()
        self._step_phase = 0.0

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._on_tick)
        self.timer.start(33)

    def _on_tick(self) -> None:
        if self.status == "walking":
            self._step_phase += 0.25
            cycle = int(self._step_phase) % 4
            if cycle == 0:
                self.current_view = "front"
            elif cycle in (1, 3):
                self.current_view = "three_quarter"
            else:
                self.current_view = "side"
        self.update()

    def set_action(self, action: str) -> None:
        if action == "Walk":
            self.status = "walking"
        elif action == "Turn":
            order = ["front", "three_quarter", "side", "back"]
            idx = (order.index(self.current_view) + 1) % len(order)
            self.current_view = order[idx]
        elif action == "Idle":
            self.status = "idle"
            self.current_view = "front"
        elif action == "Listen":
            self.status = "listening" if self.status != "listening" else "idle"
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)

        t = time.monotonic() - self._start_time

        bob_y = math.sin(t * 2.5) * 3.5 if self.status == "idle" else math.sin(self._step_phase * 2.0) * 5.0

        # Reactive aura
        if self.status in ("listening", "thinking") or self.mood == "happy":
            painter.save()
            glow_color = (
                QColor(100, 180, 255, 60) if self.status == "listening" else
                QColor(255, 215, 80, 60) if self.status == "thinking" else
                QColor(255, 180, 200, 45)
            )
            painter.setBrush(glow_color)
            painter.setPen(Qt.NoPen)
            r = min(self.width(), self.height()) / 2 - 10
            painter.drawEllipse(self.width() / 2 - r, self.height() / 2 - r + 20, r * 2, r * 2)
            painter.restore()

        pm = self.pixmaps.get(self.current_view)
        if pm and not pm.isNull():
            target_h = int(self.height() * 0.88)
            scaled = pm.scaledToHeight(target_h, Qt.SmoothTransformation)

            if self.facing < 0 and self.current_view in ("three_quarter", "side"):
                scaled = scaled.transformed(QTransform().scale(-1, 1))

            x = (self.width() - scaled.width()) // 2
            y = self.height() - scaled.height() - 20 + int(bob_y)
            painter.drawPixmap(x, y, scaled)


class NikkiGirlWindow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Nikki Desktop Companion")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.resize(350, 470)

        self._drag_pos = QPoint()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        self.girl_view = NikkiGirlView(self)
        layout.addWidget(self.girl_view)

        # Control bar
        btn_bar = QWidget(self)
        btn_bar.setStyleSheet("""
            QWidget {
                background: rgba(25, 25, 35, 220);
                border-radius: 12px;
                padding: 4px;
            }
            QPushButton {
                background: rgba(255, 255, 255, 35);
                color: #ffffff;
                border: none;
                border-radius: 6px;
                padding: 5px 8px;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover {
                background: rgba(255, 255, 255, 70);
            }
        """)
        h_layout = QHBoxLayout(btn_bar)
        h_layout.setContentsMargins(4, 4, 4, 4)
        h_layout.setSpacing(4)

        btn_walk = QPushButton("Walk 🚶")
        btn_walk.clicked.connect(lambda: self.girl_view.set_action("Walk"))
        h_layout.addWidget(btn_walk)

        btn_turn = QPushButton("Turn ⮂")
        btn_turn.clicked.connect(lambda: self.girl_view.set_action("Turn"))
        h_layout.addWidget(btn_turn)

        btn_idle = QPushButton("Idle 🌸")
        btn_idle.clicked.connect(lambda: self.girl_view.set_action("Idle"))
        h_layout.addWidget(btn_idle)

        btn_listen = QPushButton("Listen 🎙")
        btn_listen.clicked.connect(lambda: self.girl_view.set_action("Listen"))
        h_layout.addWidget(btn_listen)

        btn_close = QPushButton("✕")
        btn_close.clicked.connect(self.close)
        h_layout.addWidget(btn_close)

        layout.addWidget(btn_bar)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()


def main() -> None:
    missing = [view for view in VIEWS if not (ART_DIR / f"nikki_{view}_clean.png").is_file()]
    if missing:
        # The turnaround art isn't in the public repo (THIRD_PARTY_NOTICES.md).
        sys.exit(f"This preview needs the turnaround art in {ART_DIR} (missing: {', '.join(missing)}).")
    app = QApplication.instance() or QApplication(sys.argv)
    window = NikkiGirlWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
