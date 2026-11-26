"""Bubble mixin: hand play (nikki/perception/hand_play.py) -- the pet side.

Picking her up needs nothing here: hand play's pinch is a real mouse press,
so ui_drag.py's ordinary mouse handlers carry her. This mixin tells the
camera thread whether the pointer is over her (so a pinch there becomes a
gesture on her rather than a click), and turns the rotate/scale/animate
events into the mechanisms the menu already uses: the turn clip,
appearance.py's persisted size, and a held forced pose. Held hand shapes
(wave/fist/thumbs-up/point) are reaction-table rows (reactions.py), not
handled here."""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QActionGroup, QColor, QCursor, QGuiApplication, QPainter
from PySide6.QtWidgets import QMenu

from nikki.avatar import sprites
from nikki.avatar.appearance import CUSTOM_SCALE_RANGE
from nikki.interaction import tts
from nikki.perception import hand_play
from nikki.perception.gestures import _SCREEN_W
from nikki.ui.ui_shared import _ANIM_TICK_MS

_HAND_POSE_HOLD_S = 600.0  # an animate-mode pose holds this long, or until she's picked up / hand play stops
_GRAB_ASSIST_PX = 40  # a pinch this close to her (logical px) still counts as on her

# Animate mode's pose carousel: (action name, sprites attribute, hold the
# last frame instead of looping). Looked up with getattr at call time since
# sprites.set_skin() swaps the module-level lists; clips the current skin
# lacks (the built-in sheet has no rows 8+) are skipped.
_HAND_POSES = (
    ("idle", "IDLE", False),
    ("happy", "HAPPY", False),
    ("curious", "CURIOUS", False),
    ("playful", "PLAYFUL", False),
    ("silly", "SILLY", False),
    ("proud", "PROUD", False),
    ("grateful", "GRATEFUL", False),
    ("nervous", "NERVOUS", False),
    ("shocked", "SHOCKED", False),
    ("grumpy", "GRUMPY", False),
    ("sad", "SAD", False),
    ("dance", "DANCE", False),
    ("cheer", "CHEER", False),
    ("wave", "WAVE", False),
    ("thank_you", "THANK_YOU", False),
    ("tease", "TEASE", False),
    ("apology", "APOLOGY", False),
    ("stretch", "STRETCH", False),
    ("bow", "BOW", True),
    ("sitting", "SIT", True),
    ("sleepy", "SLEEPY", False),
)

# One color per mode for the glow under her feet -- the playground tints the
# tracked hand per mode the same way; here it's the only on-screen sign of
# the active mode, since Nikki has no camera preview.
_MODE_COLORS = {
    "drag": QColor(66, 133, 244),
    "rotate": QColor(251, 188, 5),
    "scale": QColor(52, 168, 83),
    "animate": QColor(155, 81, 224),
}
_MODE_LINES = {
    "drag": "Drag mode. Your hand is the mouse now. Point at me and pinch to pick me up, or pinch anywhere to click.",
    "rotate": "Rotate mode. Point at me, pinch, and swipe sideways to turn me around.",
    "scale": "Scale mode. Point at me, pinch, then pinch with your other hand too and pull them apart or together.",
    "animate": "Animate mode. Point at me, pinch, and swipe up or down to change my pose.",
}
_MODE_MENU_LABELS = (
    ("drag", "Drag -- point at her, pinch and move to carry her"),
    ("rotate", "Rotate -- point at her, pinch, swipe sideways to turn her"),
    ("scale", "Scale -- point at her, pinch with both hands to resize her"),
    ("animate", "Animate -- point at her, pinch, swipe up/down to change pose"),
)


class HandPlayMixin:
    # Class-level defaults so the paths shared with the rest of the pet
    # (paintEvent, the menu sync) work on any Bubble, including the bare
    # ones the tests build with __new__.
    _hand_play_mode: str | None = None  # active mode while hand play runs, else None
    _hand_target_timer: QTimer | None = None
    _hand_hover = False  # the cursor is close enough that a pinch would catch her
    _hand_scale_base: float | None = None  # size_scale when the current two-hand resize started
    _hand_scale_now = 1.0
    _hand_pose_index = 0
    _hand_play_toggle = None  # the menu's Start/Stop hand play QAction
    _hand_play_actions: dict | None = None  # mode -> the mode submenu's QAction

    def _init_hand_play(self) -> None:
        bus = self.worker.bus
        bus.subscribe(hand_play.HAND_PLAY_MODE_EVENT, self._on_hand_play_mode)
        bus.subscribe(hand_play.HAND_PLAY_STOPPED_EVENT, self._on_hand_play_stopped)
        bus.subscribe(hand_play.HAND_PLAY_TURN_EVENT, self._on_hand_turn)
        bus.subscribe(hand_play.HAND_PLAY_SCALE_EVENT, self._on_hand_scale)
        bus.subscribe(hand_play.HAND_PLAY_ANIMATE_EVENT, self._on_hand_animate)
        self._hand_target_timer = QTimer(self)
        self._hand_target_timer.timeout.connect(self._report_hand_target)

    # -- Mode / lifecycle ------------------------------------------------------

    def _on_hand_play_mode(self, mode: str | None = None) -> None:
        self._hand_play_mode = mode
        if self._hand_target_timer is not None and not self._hand_target_timer.isActive():
            self._hand_target_timer.start(_ANIM_TICK_MS)
        line = _MODE_LINES.get(mode)
        if line:
            threading.Thread(target=tts.say, args=(line,), daemon=True).start()
        self._sync_hand_play_menu()
        self.update()

    def _on_hand_play_stopped(self, reason: str = "stopped") -> None:
        self._hand_play_mode = None
        self._hand_hover = False
        if self._hand_target_timer is not None:
            self._hand_target_timer.stop()
        self._finish_hand_scale()
        if self._forced_clip is not None:
            self._cancel_forced_pose()  # an animate-mode pose ends with hand play
        if reason == "no_camera":
            threading.Thread(target=tts.say, args=("I couldn't open the camera for hand play.",), daemon=True).start()
        elif reason == "no_mediapipe":
            line = "Hand play needs the mediapipe package, and it isn't installed."
            threading.Thread(target=tts.say, args=(line,), daemon=True).start()
        self._sync_hand_play_menu()
        self.update()

    def _report_hand_target(self) -> None:
        """Where the cursor is relative to her, for the camera thread to
        read when a pinch starts: on her, within grab-assist range, and the
        offset to her center (for drag mode's snap). Worked out here, in
        Qt's logical coordinates like her own geometry, and the offset
        converted to pyautogui's pixels -- physical ones on a scaled
        display -- by the primary screen's ratio between the two."""
        hand = self.worker.state.hand_play
        if not self.isVisible():
            hand.pointer_target = (False, False, 0.0, 0.0)
            near = False
        else:
            cursor = QCursor.pos()
            rect = self.frameGeometry()
            margin = _GRAB_ASSIST_PX
            on = rect.contains(cursor)
            near = on or rect.adjusted(-margin, -margin, margin, margin).contains(cursor)
            screen = QGuiApplication.primaryScreen()
            to_pyautogui = _SCREEN_W / screen.geometry().width() if screen is not None else 1.0
            center = rect.center()
            hand.pointer_target = (on, near, (center.x() - cursor.x()) * to_pyautogui, (center.y() - cursor.y()) * to_pyautogui)
        if near != self._hand_hover:
            self._hand_hover = near
            self.update()

    # -- Rotate ----------------------------------------------------------------

    def _on_hand_turn(self, direction: int = 1) -> None:
        if direction == self._facing or self._drag_offset is not None:
            return
        self._halt_activity()
        self._pause_before_wandering()

        def _finish_turn() -> None:
            self._turning = False
            self._facing = direction

        if sprites.TURN:
            self._turning = True
            self._set_action("turn", sprites.TURN, on_done=_finish_turn)
        else:
            _finish_turn()

    # -- Scale -----------------------------------------------------------------

    def _on_hand_scale(self, factor: float = 1.0, done: bool = False) -> None:
        if done and self._hand_scale_base is None:
            return  # both hands pinched but never actually resized -- keep her preset size
        if self._hand_scale_base is None:
            self._hand_scale_base = self.worker.state.appearance.size_scale
        low, high = CUSTOM_SCALE_RANGE
        self._hand_scale_now = min(max(self._hand_scale_base * factor, low), high)
        self._resize_keeping_feet(self._hand_scale_now)
        if done:
            self._finish_hand_scale()

    def _finish_hand_scale(self) -> None:
        if self._hand_scale_base is None:
            return
        self.worker.state.appearance.set_custom_size(self._hand_scale_now)
        self._hand_scale_base = None

    def _resize_keeping_feet(self, scale: float) -> None:
        """Resizes around her bottom-center, so she grows up from where
        she's standing instead of out from her top-left corner."""
        base_w, base_h = self._base_frame_size()
        width, height = int(base_w * scale), int(base_h * scale)
        old_w, old_h = self.width(), self.height()
        if (width, height) == (old_w, old_h):
            return
        self.resize(width, height)
        self.move(self.x() + (old_w - width) // 2, self.y() + old_h - height)
        self.update()

    # -- Animate ---------------------------------------------------------------

    def _hand_pose_clips(self) -> list[tuple[str, list[str]]]:
        clips = []
        for name, attr, hold_last in _HAND_POSES:
            frames = getattr(sprites, attr, None) or []
            if frames:
                clips.append((name, frames[-1:] if hold_last else frames))
        return clips

    def _on_hand_animate(self, step: int = 1) -> None:
        clips = self._hand_pose_clips()
        if not clips or self._drag_offset is not None:
            return
        self._hand_pose_index = (self._hand_pose_index + step) % len(clips)
        name, frames = clips[self._hand_pose_index]
        self._halt_activity()  # also ends any previous forced pose, restoring its mute
        self._sitting = False
        self._forced_action = name
        self._forced_clip = frames
        self._forced_until = time.monotonic() + _HAND_POSE_HOLD_S
        self._apply_forced_pose()

    # -- Menu ------------------------------------------------------------------

    def _build_hand_play_menu(self, menu: QMenu) -> None:
        """A top-level Start/Stop toggle shaped like gesture control's (and
        placed right under it), plus a mode picker whose labels say what
        each pinch does -- the menu is the main way to discover this."""
        self._hand_play_toggle = menu.addAction("Start hand play", self._toggle_hand_play)
        self._hand_play_toggle.setCheckable(True)
        submenu = menu.addMenu("Hand play mode")
        group = QActionGroup(self)
        group.setExclusive(True)
        self._hand_play_actions = {}
        for mode, label in _MODE_MENU_LABELS:
            action = submenu.addAction(label, lambda m=mode: self._pick_hand_play_mode(m))
            action.setCheckable(True)
            group.addAction(action)
            self._hand_play_actions[mode] = action
        self._sync_hand_play_menu()

    def _toggle_hand_play(self) -> None:
        hand = self.worker.state.hand_play
        if hand.running:
            hand.stop()
            threading.Thread(target=tts.say, args=("Hand play off.",), daemon=True).start()
            self._sync_hand_play_menu()
        else:
            self._pick_hand_play_mode(hand.mode)

    def _pick_hand_play_mode(self, mode: str) -> None:
        """Starts hand play in this mode, or just switches if it's running."""
        state = self.worker.state
        if state.gestures.running:
            state.gestures.stop()  # both need the camera, and both drive the real cursor
        state.hand_play.start(mode)
        self._sync_hand_play_menu()

    def _sync_hand_play_menu(self) -> None:
        if not self._hand_play_actions:
            return
        hand = self.worker.state.hand_play
        running = hand.running
        # When off, the picker shows the mode the toggle will start in.
        self._hand_play_actions[hand.mode].setChecked(True)
        self._hand_play_toggle.setChecked(running)
        self._hand_play_toggle.setText(f"Stop hand play ({hand.mode} mode)" if running else "Start hand play")

    # -- Paint -----------------------------------------------------------------

    def _paint_hand_play_marker(self, painter: QPainter) -> None:
        color = _MODE_COLORS.get(self._hand_play_mode)
        if color is None:
            return
        glow = QColor(color)
        # Brighter and wider while a pinch would catch her -- the aiming cue.
        glow.setAlpha(235 if self._hand_hover else 150)
        spread = 0.85 if self._hand_hover else 0.6
        width, height = self.width(), self.height()
        glow_h = max(7, height // 11) if self._hand_hover else max(5, height // 16)
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(int(width * (1 - spread) / 2), height - glow_h - 1, int(width * spread), glow_h)
        painter.restore()
