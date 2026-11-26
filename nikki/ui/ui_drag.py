"""Bubble mixin: mouse press/move/release (pick-up, petting, drag, drop),
falling back to the toolbar band, and tap detection -- split out of ui.py
verbatim."""
from __future__ import annotations

import random
import time

from PySide6.QtCore import QPoint, Qt

from nikki.interaction import stt, tts
from nikki.ai.moods import WANDER_PAUSE_MS as _WANDER_PAUSE_MS

_PET_HOLD_MS = 850  # press-and-hold this long without dragging to count as petting, not a tap
_PET_JITTER_PX = 6  # movement below this during the hold still counts as "still"
_DRAG_WINDOW_S = 45  # rolling window for counting how often it's been picked up
_DRAG_ANNOY_THRESHOLD = 4  # picks-up within the window that counts as "being teased"
_FALL_GRAVITY_PX = 2.2  # per-tick downward acceleration while falling back to the toolbar band
_FALL_MAX_SPEED_PX = 30.0  # terminal velocity for the drop
# Only a real drop gets the startled "Whoaaa!": set down just above the
# taskbar band, she lands quietly. Each drop is measured from where she was let go.
_STARTLING_FALL_PX = 200
# After you let go, cursor movement near her is you moving on, not playing.
_HANDLED_QUIET_S = 3.0
# Velocity thresholds for physical mouse shove / flick:
_SHOVE_FLICK_THRESHOLD_PX_S = 550.0  # release speed in px/s that counts as a flick/shove
_HARD_SHOVE_THRESHOLD_PX_S = 1200.0  # release speed for deep balance recovery hold


class DragMixin:
    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            if hasattr(self, "_chat_bar") and self._chat_bar is not None:
                top_left = self.mapToGlobal(QPoint(0, 0))
                self._chat_bar.show_at(top_left.x() + self.width() // 2, top_left.y())
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MiddleButton:
            if hasattr(self, "_chat_bar") and self._chat_bar is not None:
                top_left = self.mapToGlobal(QPoint(0, 0))
                self._chat_bar.show_at(top_left.x() + self.width() // 2, top_left.y())
            return
        if event.button() == Qt.LeftButton:
            pos = event.globalPosition().toPoint()
            self._drag_offset = pos - self.pos()
            self._press_pos = pos
            now = time.monotonic()
            self._drag_history = [(now, pos)]
            if hasattr(self, "_glide_timer") and self._glide_timer.isActive():
                self._glide_timer.stop()
            self._glide_vx = 0.0
            self._falling = False  # picking it up mid-fall cancels the drop
            self._fall_vel = 0.0
            detector = getattr(self, "_cursor_play", None)
            if detector is not None:
                detector.reset()  # aiming at her to grab her isn't play either
            # _halt_activity wakes her; a tap (not a drag) stretches awake.
            self._napped_at_press = getattr(self, "_os_idle_napping", False)
            self._halt_activity()
            self._react_to_pickup()
            # Petting: if the press turns into a held-still hold rather than
            # a drag or a quick tap, _on_pet_hold fires a separate "petted"
            # reaction and suppresses the tap-click on release.
            self._petted_this_press = False
            self._pet_timer.start(_PET_HOLD_MS)

    def _halt_activity(self) -> None:
        """Hand takes over from here -- cancel any walk (and any pending
        one-shot animation callback, e.g. mid-turn) rather than fighting or
        resuming it once dropped. Also used by hand play's turn/pose
        gestures (ui_hand_play.py)."""
        self._is_wandering = False
        self._wander_target = None
        self._patrol_facing = None
        self._turning = False
        self._walk_origin = None
        self._reversed = False
        self._reverse_roll = None
        self._following = False
        self._follow_until = 0.0
        self._cursor_mode = None
        self._peeking_icons = False  # picking it up cancels a desktop-icon peek walk
        self._pending_window_sit = False
        self._pending_window_peek = False
        self._sitting_on_window = False  # picking it up cancels a window-sit too
        self._cancel_hop()
        self._perch_hwnd = None
        self._perch_token += 1  # a stay timer from the seat she was just lifted off must not fire
        self._set_follow_rate(fast=False)
        self._pending_quiet_sit = False
        self._sitting_quiet = False  # picking it up cancels a quiet-sit too
        self._quiet_sit_reason = None
        self._os_idle_napping = False  # picking it up wakes it from an OS-idle nap
        self._on_action_done = None
        self._cancel_forced_pose()  # touching overrides any menu-forced pose back to normal

    def _react_to_pickup(self) -> None:
        """First pick-up in a while publishes a "drag" event (mild reaction);
        repeated pick-ups within _DRAG_WINDOW_S read as being teased and
        publish "teased" -- but only once per burst, not on every single
        pick-up past the threshold. Phase 9: the *lines* come from the
        reaction table (drag/teased entries), so this only decides which
        event to fire."""
        now = time.monotonic()
        self._drag_times = [t for t in self._drag_times if now - t < _DRAG_WINDOW_S]
        self._drag_times.append(now)
        if len(self._drag_times) == 1:
            self._annoyed_shown = False
            self.worker.bus.publish("drag")
        # Phase 2: mischievous pets enjoy being picked up and tolerate more
        # drags before the annoyed reaction kicks in.
        elif len(self._drag_times) >= int(_DRAG_ANNOY_THRESHOLD * self._personality.drag_annoy_factor()) and not self._annoyed_shown:
            self._annoyed_shown = True
            self.worker.state.affection.record("teased")
            self.worker.bus.publish("teased")

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is None:
            return
        now = time.monotonic()
        pos = event.globalPosition().toPoint()
        if not hasattr(self, "_drag_history"):
            self._drag_history = []
        self._drag_history.append((now, pos))
        self._drag_history = [p for p in self._drag_history if now - p[0] <= 0.15]

        # Real movement past a small jitter tolerance means this is an
        # actual drag, not a held-still pet -- stop the pet-hold timer so it
        # doesn't fire mid-drag.
        moved = (pos - self._press_pos).manhattanLength()
        if moved > _PET_JITTER_PX and self._pet_timer.isActive():
            self._pet_timer.stop()
        new_pos = pos - self._drag_offset
        # The walk clip keeps playing while the pet is held -- keep it facing
        # the actual drag direction so it never animates the wrong way while
        # moving.
        if new_pos.x() != self.x():
            self._facing = 1 if new_pos.x() > self.x() else -1
            # Dynamic tilt while dragged for responsive physical carry feel
            if len(self._drag_history) >= 2:
                dt = now - self._drag_history[0][0]
                if dt > 0.02:
                    vx = (pos.x() - self._drag_history[0][1].x()) / dt
                    self._drag_tilt = max(-16.0, min(16.0, vx * 0.015))
        self.move(new_pos)

    def _on_pet_hold(self) -> None:
        """The press has been held still (no real drag) for _PET_HOLD_MS --
        that reads as petting rather than a pickup-in-progress."""
        if self._drag_offset is None:
            return  # already released before the timer fired
        self._petted_this_press = True
        self.worker.bus.publish("petted")

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is None:
            return
        self._pet_timer.stop()
        now = time.monotonic()
        pos = event.globalPosition().toPoint()
        moved = (pos - self._press_pos).manhattanLength()
        self._drag_offset = None
        self._drag_tilt = 0.0
        self._handled_until = now + _HANDLED_QUIET_S

        # Measure release velocity (px / s)
        vx, vy, speed = 0.0, 0.0, 0.0
        history = getattr(self, "_drag_history", [])
        if history and len(history) >= 2:
            t0, p0 = history[0]
            dt = now - t0
            if dt >= 0.02:
                vx = (pos.x() - p0.x()) / dt
                vy = (pos.y() - p0.y()) / dt
                speed = (vx * vx + vy * vy) ** 0.5
        self._drag_history = []

        zones = self._screen_zones()
        band_top, _band_bottom = zones["bottom_band"]
        if self.y() < band_top:
            # Dropped above the toolbar band -- gravity takes over.
            # If flicked vertically, give initial launch velocity:
            if speed >= 350.0:
                if vy < -100.0:
                    self._fall_vel = max(-22.0, min(-8.0, vy * 0.022))
                else:
                    self._fall_vel = max(-10.0, min(20.0, vy * 0.016))
            self._start_fall(zones)
        else:
            from PySide6.QtWidgets import QApplication
            drag_thresh = max(10, QApplication.startDragDistance())
            if moved >= drag_thresh:
                # Was it a fast shove or flick across the floor?
                if speed >= _SHOVE_FLICK_THRESHOLD_PX_S:
                    self._on_pushed(vx, vy, speed, zones)
                else:
                    self._pause_before_wandering()
            elif not self._petted_this_press:  # tap
                self._on_tapped()
        self._napped_at_press = False

    def _on_pushed(self, vx: float, vy: float, speed: float, zones: dict) -> None:
        """Physical response when Nikki is shoved or flicked with the cursor."""
        now = time.monotonic()
        push_times = getattr(self, "_push_times", [])
        push_times = [t for t in push_times if now - t < 30.0]
        push_times.append(now)
        self._push_times = push_times

        # Directional reaction based on impulse vector
        if speed >= _HARD_SHOVE_THRESHOLD_PX_S:
            action = "balance"  # intense jolt -> deep balance hold
        elif abs(vx) >= abs(vy):
            action = "stumble_side"  # lateral shove
            self._facing = 1 if vx > 0 else -1
        else:
            action = "stumble_back"  # direct push

        # Apply realistic physical inertia slide in the push direction
        self._start_shove_glide(vx * 0.045, zones)

        # Repeated shoving irritates Nikki (agency & emotional response)
        if len(push_times) >= 3:
            self.mood = "grumpy"
            if hasattr(self.worker, "state"):
                setattr(self.worker.state, "mood", "grumpy")
            self.worker.state.affection.record("teased")

        print(f"Nikki: Physical push detected! speed={speed:.0f} px/s -> action '{action}'", flush=True)
        self.worker.bus.publish("pushed", speed=speed, vx=vx, vy=vy, action=action)

    def _start_shove_glide(self, vel_x: float, zones: dict) -> None:
        """Smooth decelerating inertia slide when pushed horizontally."""
        self._glide_vx = max(-35.0, min(35.0, vel_x))
        self._glide_zones = zones
        if not hasattr(self, "_glide_timer"):
            try:
                from PySide6.QtCore import QTimer
                self._glide_timer = QTimer(self)
                self._glide_timer.setInterval(16)  # ~60 fps
                self._glide_timer.timeout.connect(self._step_shove_glide)
            except (RuntimeError, TypeError):
                self._glide_timer = None
        if self._glide_timer is not None:
            self._glide_timer.start()

    def _step_shove_glide(self) -> None:
        if not hasattr(self, "_glide_vx") or abs(self._glide_vx) < 0.8:
            if hasattr(self, "_glide_timer") and self._glide_timer.isActive():
                self._glide_timer.stop()
            return
        self._glide_vx *= 0.86  # friction deceleration
        new_x = int(self.x() + self._glide_vx)
        zones = getattr(self, "_glide_zones", None)
        if zones:
            new_x = min(max(new_x, zones["origin_x"]), zones["max_x"])
        if new_x == self.x():  # hit screen border
            if abs(self._glide_vx) > 4.0:
                self._glide_vx = -self._glide_vx * 0.35  # soft elastic rebound
                self._facing = 1 if self._glide_vx > 0 else -1
            else:
                self._glide_vx = 0.0
                if hasattr(self, "_glide_timer") and self._glide_timer.isActive():
                    self._glide_timer.stop()
            return
        self.move(new_x, self.y())

    def _pause_before_wandering(self) -> None:
        low, high = _WANDER_PAUSE_MS.get(self.mood, _WANDER_PAUSE_MS["happy"])
        self._wander_timer.start(random.randint(low, high))

    def _start_fall(self, zones: dict) -> None:
        x = min(max(self.x(), zones["origin_x"]), zones["max_x"])
        if x != self.x():
            self.move(x, self.y())
        self._falling = True
        self._fall_vel = 0.0
        self._fall_target_y = zones["max_y"]
        self._fall_from_y = self.y()
        if getattr(self, "_avatar_3d", None) and hasattr(self, "_set_action"):
            from nikki.avatar import sprites
            self._set_action("jump", sprites.IDLE)

    def _step_fall(self) -> None:
        if not self._falling:
            return
        self._fall_vel = min(self._fall_vel + _FALL_GRAVITY_PX, _FALL_MAX_SPEED_PX)
        new_y = self.y() + self._fall_vel
        if new_y >= self._fall_target_y:
            self.move(self.x(), self._fall_target_y)
            self._falling = False
            last_fall_vel = self._fall_vel
            self._fall_vel = 0.0
            self._handled_until = time.monotonic() + _HANDLED_QUIET_S

            fall_dist = self._fall_target_y - getattr(self, "_fall_from_y", self._fall_target_y)
            # Physical landing action is ALWAYS executed in 3D:
            if getattr(self, "_avatar_3d", None):
                from nikki.avatar import sprites
                impact_hard = (fall_dist >= 180 or last_fall_vel >= 16.0)
                landing_action = "land_hard" if impact_hard else "land_soft"
                self.worker.bus.publish("state_changed", status="reacting")
                self._set_action(landing_action, sprites.IDLE)
                try:
                    from PySide6.QtCore import QTimer
                    QTimer.singleShot(2400, lambda: (
                        self._set_action("idle", sprites.IDLE),
                        self.worker.bus.publish("state_changed", status="idle"),
                    ))
                except Exception:
                    pass

            # Only high falls trigger startled vocalizations:
            if fall_dist >= _STARTLING_FALL_PX:
                self.worker.bus.publish("fell", height=fall_dist)
            self._pause_before_wandering()
            return
        self.move(self.x(), int(new_y))

    def _on_tapped(self) -> None:
        # Nikki performance sync: tapping while she's actually mid-speech
        # interrupts it (stops the audio, same as clicking during a
        # sentence) regardless of Bubble.status -- the primary command-
        # response path never leaves "thinking" while audio plays (say()
        # runs synchronously inside handle()), so status alone can't tell
        # "is she talking right now" the way tts.is_speaking() can.
        if tts.is_speaking() or tts.is_busy():
            tts.stop_speaking()
        elif getattr(self.worker, "_listening", False):
            # Tapping while Nikki is actively listening finishes the phrase immediately
            # so transcription starts without waiting for silence pause threshold:
            stt.finish_listen()
            return
        elif self.status != "idle":
            return  # already mid listen/respond cycle, and not currently speaking

        # Tapping Nikki to talk is an explicit user action, so it lifts a mute
        # or focus timer -- except a meeting's mute, which stays until the
        # meeting ends (ui_agenda) so a stray tap can't make her talk on a call.
        state = getattr(self.worker, "state", None)
        if state is not None and not getattr(state, "muted_by_meeting", False):
            state.muted = False
            state.focus_until = None
            if hasattr(self, "_muted_by_pose"):
                self._muted_by_pose = False

        if getattr(self, "_napped_at_press", False):
            self._napped_at_press = False
            self._wake_up()
        now = time.monotonic()
        # Phase 9: a tap is also a "click" reaction (visual jump flourish);
        # two taps within half a second count as a double-click.
        if now - self._last_tap_time < 0.5:
            self.worker.bus.publish("double_click")
        else:
            self.worker.bus.publish("click")
        self._last_tap_time = now
        self.worker.state.affection.record("tap")
        self.worker.bus.publish("tap")
        self.worker.submit_tap()
