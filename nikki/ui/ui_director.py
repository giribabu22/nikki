"""Bubble mixin: the Behavior Director (nikki/avatar/director.py) wired into
the pet -- the one place her mode is worked out each tick and every
flourish asks before it plays.

  _director_tick   every animation tick: this tick's state -> her mode
                   (published as "behavior_mode" when it changes).
  _admit_beat      every optional flourish's gate -- emotion gestures, the
                   reaction table's animations, the flourish after an idle
                   remark, a spoken line's body action, praise/tease/apology
                   gestures. Replaces their separate "is it OK now?" checks
                   with one shared memory and the mode's own rules.
  _maybe_fidget    (ui_speech.py) asks _director.fidget_due every second
                   instead of rolling its own dice; _do_fidget executes it.
  _attend_user     while the mode faces you (talking, being held, the
                   moment after), she keeps turned toward you.

Wandering and idle remarks ask may_wander / may_quip the same way
(ui_wander.py, ui_speech.py).
"""
from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtGui import QCursor

from nikki.avatar import director as director_module
from nikki.avatar import sprites
from nikki.avatar.animation_registry import ONE_SHOT_GESTURE_ACTIONS as _ONE_SHOT_GESTURE_ACTIONS
from nikki.core import debug_log
from nikki.interaction import tts

# Gestures that need her standing. Seated, she answers with a nod instead
# of getting up, gesturing and sitting back down -- a sit/stand loop. Big
# moments (celebrating, a sulk, playing dead) still get her up.
_STANDING_BEATS = frozenset({
    "wave", "cheer", "thank_you", "tease", "sad", "apology", "stretch", "bow", "spin", "huff", "dance", "happy",
})

_ATTEND_DEADZONE_PX = 40  # the cursor has to be this far to one side before she turns to it
_GLANCE_BACK_MS = 700  # a seated glance: look away, then back after this long
_EYE_CONTACT_S = 1.6  # how long a "look at you" fidget meets your eyes


class DirectorMixin:
    # Class-level default: bare Bubbles built via __new__ in tests have no
    # director, and every gate below then answers as it did before it.
    _director = None

    def _init_director(self) -> None:
        self._director = director_module.BehaviorDirector()

    def _director_signals(self) -> director_module.DirectorSignals:
        now = time.monotonic()
        daily_life = getattr(self.worker.state, "daily_life", None)
        return director_module.DirectorSignals(
            status=self.status,
            # Her line is being prepared (tts generating) or playing: she
            # turns to you before the first word, not on it.
            voice_live=self._voice_live or tts.is_busy(),
            dragging=self._drag_offset is not None,
            falling=self._falling,
            performing=(
                self._playing_dead()
                or self._celebrating()
                or now < self._dancing_until
                or self._forced_action is not None
            ),
            napping=self._os_idle_napping,
            focus_mode=self._focus_mode,
            wandering=self._is_wandering and not self._following,
            cursor_play=self._following,
            sitting=self._sitting,
            goal=daily_life.current_goal if daily_life is not None else None,
            mood=self.mood,
        )

    def _director_tick(self) -> None:
        if self._director is None:
            return
        self._director.fidget_scale = self.worker.state.user_controls.fidget_chance_factor()
        old = self._director.mode
        if self._director.observe(self._director_signals(), time.monotonic()):
            new = self._director.mode
            debug_log.log("mode", old=old, new=new, label=self._director.profile.label)
            self.worker.bus.publish("behavior_mode", mode=new, label=self._director.profile.label)
        self._attend_user()

    def _admit_beat(self, beat: str, *, reactive: bool = False) -> bool:
        """Whether a flourish may play now -- the caller still checks her
        body is free for it (not mid-walk, not mid another one-shot)."""
        if self._director is None:
            return True
        now = time.monotonic()
        if self._sitting and beat in _STANDING_BEATS:
            if reactive:
                self._seated_nod()
            debug_log.log("beat", beat=beat, played=False, reason="seated: a nod instead", mode=self._director.mode)
            return False
        if not reactive:
            reason = self._director.reason_to_skip(beat, now)
            if reason is not None:
                debug_log.log("beat", beat=beat, played=False, reason=reason, mode=self._director.mode)
                return False
        self._director.admit(beat, now, reactive=reactive)
        debug_log.log("beat", beat=beat, played=True, reactive=reactive, mode=self._director.mode)
        return True

    def _seated_nod(self) -> None:
        """A seated acknowledgement: in 3D she nods (avatar_3d.py)."""
        if self._avatar_driver is not None:
            self._avatar_driver.nod(time.monotonic())

    def _body_free(self) -> bool:
        """Not walking and not in the middle of another one-shot."""
        return not self._is_wandering and self._action not in _ONE_SHOT_GESTURE_ACTIONS

    def _attend_user(self) -> None:
        """While her mode faces you, she keeps turned toward the cursor --
        with a dead zone, so she isn't flipping back and forth."""
        if (
            not self._director.faces_user()
            or self._is_wandering
            or self._drag_offset is not None
            or self._action in _ONE_SHOT_GESTURE_ACTIONS
            or not self.isVisible()
        ):
            return
        center_x = self.mapToGlobal(QPoint(self.width() // 2, 0)).x()
        dx = QCursor.pos().x() - center_x
        if abs(dx) > _ATTEND_DEADZONE_PX:
            self._facing = 1 if dx > 0 else -1

    def _do_fidget(self, fidget: str) -> None:
        """Executes one fidget the director picked, with what she's got.
        Seated, she only turns her head/body -- no standing clips."""
        now = time.monotonic()
        if fidget == director_module.LOOK_AT_USER:
            self._face_cursor()
            self._eye_contact_until = now + _EYE_CONTACT_S  # in 3D, she looks right at you
        elif fidget in (director_module.GLANCE, director_module.LOOK_AROUND):
            if self._sitting or not sprites.TURN:
                before = self._facing
                self._facing = -before
                QTimer.singleShot(_GLANCE_BACK_MS, lambda: self._face_back(before))
            elif fidget == director_module.GLANCE:
                self._set_action("turn", sprites.TURN, on_done=lambda: None)
            else:
                self._set_action("turn", sprites.TURN, on_done=lambda: self._set_action("turn", sprites.TURN, on_done=lambda: None))
        elif fidget == director_module.HOP and not self._sitting:
            self._bounce_start = now
        elif fidget == director_module.STRETCH and not self._sitting and sprites.STRETCH:
            self._set_action("stretch", sprites.STRETCH, on_done=lambda: self._set_action("idle", sprites.IDLE))

    def _face_back(self, facing: int) -> None:
        """End of a seated glance -- unless something has turned her since."""
        if self._facing == -facing and not self._is_wandering and self._drag_offset is None:
            self._facing = facing

    def _director_hud_lines(self) -> list[str]:
        if self._director is None:
            return []
        now = time.monotonic()
        recent = ", ".join(f"{beat}{'!' if reactive else ''} {now - t:.0f}s" for t, beat, reactive in self._director.recent[-4:][::-1])
        return [f"mode: {self._director.mode} ({self._director.profile.label})", f"beats: {recent or '-'}"]
