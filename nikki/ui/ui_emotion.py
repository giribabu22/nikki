"""Bubble mixin: the avatar's half of the emotion pipeline.

    event -> emotion engine (what she feels; nikki/ai/emotion_engine.py)
          -> "emotion_update" on the bus
          -> character_brain.decide_emotional_response (what she does)
          -> _play_gesture (this file: sprite clips, hops, facing)

The pose, glow, walk speed, face and voice already read Bubble.mood, which
now reads through to the engine -- so they follow every change for free.
What this adds is the deliberate part: the gesture a fresh feeling earns
(a wave for hello, a huff at teasing, a yawn before sleeping), waking up
with a stretch, and checking on you while you're idle.

Gestures never change Bubble.status: one that lands mid-reply mustn't end
the conversation tier early (the REACTING flourishes in ui_reactions.py
do flip status, and stay the reaction table's business).
"""
from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtGui import QCursor

from nikki.ai import character_brain
from nikki.avatar import sprites
from nikki.avatar.animation_registry import ONE_SHOT_GESTURE_ACTIONS as _ONE_SHOT_GESTURE_ACTIONS
from nikki.core import debug_log, state_machine
from nikki.ui.ui_shared import _CELEBRATE_DURATION_S

_PEEK_HOLD_MS = 3_000  # checking on you: how long she stays up looking before dozing off again


class EmotionMixin:
    def _wire_emotion(self, bus) -> None:
        """The avatar's subscriptions: every engine update, the idle check,
        and the signs that you're there."""
        bus.subscribe("emotion_update", self._on_emotion_update)
        bus.subscribe("background_tick", self._on_check_on_user_tick)
        bus.subscribe("tap", self._on_user_active)
        bus.subscribe("welcomed_back", self._on_user_active)

    # -- the one mood source -------------------------------------------------

    def _emotion_engine(self):
        """The state's EmotionEngine, or None for a Bubble built without one
        (tests drive mixins with a bare state) -- every caller keeps a
        plain-attribute fallback for that case."""
        state = getattr(getattr(self, "worker", None), "state", None)
        return getattr(state, "emotion", None)

    def _set_baseline_mood(self, mood: str, reason: str) -> None:
        """The drift's or the activity's mood: the engine's baseline layer,
        which only shows once no caused reaction is live."""
        engine = self._emotion_engine()
        if engine is not None:
            engine.set_baseline(mood, reason=reason)
            return
        before, self.mood = self.mood, mood
        state = getattr(getattr(self, "worker", None), "state", None)
        if state is not None:
            state.mood = mood
        if before != mood:
            debug_log.log("mood", old=before, new=mood, reason=reason)

    def _emotion_tick(self) -> None:
        """Lets a finished reaction decay back toward baseline -- from the
        anim tick; a no-op comparison when nothing is due."""
        engine = self._emotion_engine()
        if engine is not None:
            engine.tick()

    # -- feeling -> behaviour --------------------------------------------------

    def _on_emotion_update(
        self, old=None, new=None, cause=None, reason="", intensity=0.5, settling=False, **_ignored
    ) -> None:
        """Bus handler for every emotion update. Ends a teasing sulk with
        an apology when it resolves, and plays the gesture the brain picks
        for a fresh cause -- including one that was acknowledged without
        changing the feeling."""
        if old == "grumpy" and new != "grumpy":
            self._maybe_fire_apology(old, new)
        now = time.monotonic()
        signals = character_brain.EmotionSignals(
            cause=cause,
            mood=new,
            intensity=intensity or 0.0,
            current_tier=state_machine.effective_tier(self.status, dragging=self._drag_offset is not None),
            affection_level=self.worker.state.affection.level,
            now=now,
            last_gesture_at=self._last_gesture_at,
            settling=bool(settling),
        )
        decision = character_brain.decide_emotional_response(signals)
        debug_log.log(
            "behaviour", event=cause, mood=new, selected=decision is not None,
            gesture=decision.animation_hint if decision else None,
            reason=decision.reason if decision else f"no gesture for {cause} -> {new}",
        )
        if decision is not None:
            self._last_gesture_at[decision.animation_hint] = now
            # A gesture answering something you did always plays; an
            # ambient-tier one (a build passing, being ignored) has to fit
            # her mode right now (director.py).
            self._play_gesture(decision.animation_hint, reactive=decision.priority != state_machine.AMBIENT)
        self.update()

    def _gesture_clip_ok(self) -> bool:
        """A one-shot clip can start: not mid-walk, not mid another one."""
        return not self._is_wandering and self._action not in _ONE_SHOT_GESTURE_ACTIONS

    def _play_clip_or_hop(self, action: str, frames: list[str]) -> None:
        if frames and self._gesture_clip_ok():
            self._set_action(action, frames, on_done=lambda: self._set_action("idle", sprites.IDLE))
        else:
            self._bounce_start = time.monotonic()

    def _play_gesture(self, gesture: str, reactive: bool = True) -> None:
        """Executes one gesture with what the skin has, degrading to the
        hop every sheet can show -- once the Behavior Director admits it."""
        if not self._admit_beat(gesture, reactive=reactive):
            return
        now = time.monotonic()
        if gesture == "wave":
            self._play_clip_or_hop("wave", sprites.WAVE)
        elif gesture == "hop":
            self._bounce_start = now
        elif gesture == "celebrate":
            self._bounce_start = now
            self._celebrating_until = now + _CELEBRATE_DURATION_S
            if sprites.CHEER and self._gesture_clip_ok():
                self._set_action("cheer", sprites.CHEER, on_done=lambda: self._set_action("idle", sprites.IDLE))
        elif gesture == "thank_you":
            self._play_clip_or_hop("thank_you", sprites.THANK_YOU or sprites.HAPPY)
        elif gesture == "tease":
            self._play_clip_or_hop("tease", sprites.TEASE)
        elif gesture == "huff":
            # A comic "hmph": turns her back on you (the grumpy pose and
            # frown come from the mood itself).
            if sprites.TURN and self._gesture_clip_ok():

                def _turned_away() -> None:
                    self._facing = -self._facing
                    self._set_action("idle", sprites.IDLE)

                self._set_action("turn", sprites.TURN, on_done=_turned_away)
        elif gesture == "attend":
            self._stop_and_face_user()
        elif gesture == "look_at_user":
            if not self._is_wandering:
                self._face_cursor()
        elif gesture == "chase":
            if self._cursor_follow_enabled and self.status == "idle" and not self._falling:
                self._try_start_follow(forced_mode="chase")
        elif gesture == "yawn_sleep":
            self._fall_asleep()
        elif gesture == "stretch":
            self._play_clip_or_hop("stretch", sprites.STRETCH)

    def _face_cursor(self) -> None:
        center_x = self.mapToGlobal(QPoint(self.width() // 2, 0)).x()
        self._facing = 1 if QCursor.pos().x() >= center_x else -1

    def _stop_and_face_user(self) -> None:
        """Paying attention: stop whatever walk is going and turn to you."""
        self._is_wandering = False
        self._wander_target = None
        self._patrol_facing = None
        self._following = False
        self._cursor_mode = None
        self._face_cursor()

    # -- sleep and waking --------------------------------------------------------

    def _fall_asleep(self) -> None:
        """Yawn (the stretch clip, where the skin has one), then doze off
        and stay asleep until you're back -- the same nap state the OS-idle
        nap uses, so waking works the same way."""
        self._is_wandering = False
        self._wander_target = None
        self._sitting = False

        def _doze() -> None:
            self._os_idle_napping = True
            if sprites.SLEEPY:
                self._set_action("sleepy", sprites.SLEEPY)

        if sprites.STRETCH:
            self._set_action("stretch", sprites.STRETCH, on_done=_doze)
        else:
            _doze()

    def _wake_up(self) -> None:
        """Out of a nap with a stretch -- never straight from asleep to
        bouncing."""
        self._os_idle_napping = False
        self._unanswered_checks = 0
        if sprites.STRETCH:
            self._set_action("stretch", sprites.STRETCH, on_done=lambda: self._set_action("idle", sprites.IDLE))
        else:
            self._set_action("idle", sprites.IDLE)

    def _on_user_active(self, **_ignored) -> None:
        """Any sign you're there (a tap, coming back) answers her checks."""
        self._unanswered_checks = 0

    # -- checking on you -----------------------------------------------------------

    def _on_check_on_user_tick(self, **_ignored) -> None:
        """60s tick: while you're idle she occasionally wakes from her doze,
        looks for you, and settles back -- backing off each time nobody
        answers (character_brain.decide_check_on_user)."""
        availability = self.worker.state.availability
        current = state_machine.effective_tier(self.status, dragging=self._drag_offset is not None)
        decision = character_brain.decide_check_on_user(character_brain.CheckSignals(
            now=time.monotonic(),
            idle=availability.idle,
            away=availability.away,
            tier_ok=current == state_machine.IDLE,
            idle_since=self._idle_since,
            last_check_at=self._last_check_at,
            unanswered=self._unanswered_checks,
        ))
        if decision is None:
            return
        debug_log.log("behaviour", event="check_on_user", selected=True, reason=decision.reason)
        self._last_check_at = time.monotonic()
        self._unanswered_checks += 1
        was_napping = self._os_idle_napping
        self._os_idle_napping = False
        self._set_action("idle", sprites.IDLE)
        self._face_cursor()

        def _settle_back() -> None:
            if was_napping and self.worker.state.availability.idle and self.status == "idle":
                self._os_idle_napping = True

        QTimer.singleShot(_PEEK_HOLD_MS, _settle_back)

