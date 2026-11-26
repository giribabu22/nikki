"""Bubble mixin: the 3D avatar (nikki/avatar/avatar_3d.py) in place of the
sprite sheet, when Appearance.avatar_mode is "3d" (the default).

Everything that makes her *her* -- wandering, reactions, moods, the body
action each spoken line carries -- still runs on the sprite state machine
(ui_animation.py's _action/status/_facing...). This mixin only mirrors that
state into the 3D scene once per animation tick (AvatarDriver), so every
existing behavior shows up in 3D without its call site knowing 3D exists:

  - her voice: the line's body action plays as the audio starts, a line with
    no body action opens with a small nod, and the scene's glow pulses with
    the speech rhythm (performance.mouth_open) while the audio plays;
  - listening/thinking: the scene's blue/amber glow, plus the same sound
    waves / thought cloud ui_animation.py paints around the 2D pet;
  - walking turns her side-on toward where she's going, the happy hop, the
    lean while listening, the tilt while falling.

One catch: most gestures (cheer, wave, sad, thank_you...) are guarded by
"does the current skin have this clip?", and the classic built-in sheet has
none of them, so on it they never fire at all. In 3D mode the clip lists come
from a generated skin that has every row instead -- used for timing only,
never drawn -- so they all do.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QCursor

from nikki.avatar import body_log, posture, sprites, talk_gestures
from nikki.core import debug_log
from nikki.interaction import tts
from nikki.ui.ui_shared import _AVATAR_3D_H, _AVATAR_3D_W, _SIZE, _SPRITE_H, _SPRITE_W


# Her voice follows the model she's wearing (tts.VOICES); the anime Nikki and
# every 2D skin keep the original voice.
_MODEL_VOICES = {"michelle": "michelle", "human": "clonex", "robot": "robot", "girl": tts.DEFAULT_VOICE}


def _timing_skin(chosen: str) -> str:
    """The skin whose clip lists drive the state machine under the 3D model:
    the user's own pick unless it's the built-in sheet (no gesture rows)."""
    if chosen != sprites.BUILTIN_SKIN:
        return chosen
    return next((s for s in sprites.available_skins() if s != sprites.BUILTIN_SKIN), chosen)


class Avatar3DMixin:
    # Class-level defaults: bare Bubbles built via __new__ in tests are 2D.
    _avatar_3d = None  # the view while she's wearing a 3D model, else None
    _avatar_driver = None
    # Made once and then only hidden/shown: deleting a QtQuick3D QQuickWidget
    # and creating another in the same window crashes Qt (access violation).
    _avatar_3d_view = None
    _eye_contact_until = 0.0  # set by a "look at you" fidget (ui_director.py)

    def _base_frame_size(self) -> tuple[int, int]:
        """Her size at size_scale 1.0 -- the 3D model needs more height than
        the 96x104 sprite frame to stand at a readable size."""
        if self._avatar_3d is not None:
            return _AVATAR_3D_W, _AVATAR_3D_H
        if self._use_sprites:
            return _SPRITE_W, _SPRITE_H
        return _SIZE, _SIZE

    def _apply_avatar_mode(self) -> None:
        """Show the persisted look: the chosen 3D model, or the chosen 2D
        sheet. Safe to call again after any Appearance change (the menu does)."""
        appearance = self.worker.state.appearance
        if appearance.avatar_mode == "3d":
            self._show_avatar_3d(appearance.avatar_3d_model)
        else:
            self._hide_avatar_3d()
        sprites.set_skin(_timing_skin(appearance.skin_name) if self._avatar_3d is not None else appearance.skin_name)
        wearing = self._avatar_driver.model if self._avatar_driver is not None else None
        tts.set_voice(_MODEL_VOICES.get(wearing, tts.DEFAULT_VOICE))
        if sprites.AVAILABLE:
            self._use_sprites = True
        self._resize_keeping_feet(appearance.size_scale)
        if self._avatar_3d is not None:
            # 3D view is a separate top-level window; sync its screen position.
            self._avatar_3d.sync_to_companion()
        if self.status == "idle" and self._on_action_done is None and self._use_sprites:
            # New list objects after set_skin, so this restarts with them.
            self._set_action("idle", sprites.IDLE)
        self.update()

    def _show_avatar_3d(self, model: str) -> None:
        try:
            from nikki.avatar.avatar_3d import Avatar3DView, AvatarDriver, installed_models
        except ImportError as exc:  # PySide6 built without QtQuick3D
            debug_log.log(f"3D avatar unavailable ({exc}); using the 2D sprites")
            return
        installed = installed_models()
        if not installed:
            debug_log.log("3D avatar scenes missing; using the 2D sprites")
            return
        if model not in installed:
            # Picked on a machine that has a model this one doesn't (some
            # aren't in the public repo): wear the first one that is here.
            debug_log.log(f"3D model '{model}' isn't installed; wearing '{installed[0]}'")
            model = installed[0]
        if self._avatar_driver is not None and self._avatar_driver.model == model and self._avatar_3d is not None and self._avatar_3d.isVisible():
            return
        view = self._avatar_3d_view
        if view is None:
            view = self._avatar_3d_view = Avatar3DView(
                self,  # companion reference — NOT a Qt parent (view is top-level)
                model_type=model,
                on_ready=self._on_avatar_3d_ready if hasattr(self, "_on_avatar_3d_ready") else None,
            )
            from PySide6.QtQuickWidgets import QQuickWidget
            loaded = (view.status() != QQuickWidget.Error)
        else:
            loaded = view.set_model(model)
        if not loaded:
            errors = [e.toString() for e in view.errors()]
            debug_log.log(f"3D avatar '{model}' failed to load: {errors}; using the 2D sprites")
            print(f"Nikki: 3D avatar '{model}' failed to load ({errors}); using 2D sprites", flush=True)
            self._hide_avatar_3d()
            return
        view.sync_to_companion()
        view.show()
        self._avatar_3d = view
        self._avatar_driver = AvatarDriver(model)

    def perch_dangle(self) -> float:
        """The share of her height that hangs below the seat when she sits on
        a ledge in her current 3D model (0 in 2D, or a model that just sits
        on the edge)."""
        if self._avatar_driver is None:
            return 0.0
        from nikki.avatar.avatar_3d import PERCH_DANGLE

        return PERCH_DANGLE.get(self._avatar_driver.model, 0.0)

    def _hide_avatar_3d(self) -> None:
        if self._avatar_3d_view is not None:
            self._avatar_3d_view.hide()
        self._avatar_3d = self._avatar_driver = None

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().resizeEvent(event)
        if self._avatar_3d is not None:
            self._avatar_3d.sync_to_companion()

    def moveEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().moveEvent(event)
        if self._avatar_3d is not None:
            self._avatar_3d.sync_to_companion()

    def _sync_avatar_3d(self) -> None:
        """One animation tick's worth of pet state -> the 3D scene."""
        if self._avatar_3d is None:
            return
        dead = self._playing_dead()
        if self._falling:
            tilt = -18.0 * self._facing  # the sprite's tilt, mirrored: the scene's +Z turns counter-clockwise
        elif getattr(self, "_drag_offset", None) is not None:
            tilt = getattr(self, "_drag_tilt", 0.0)
        elif self.status == "listening":
            tilt = -3.0 * self._facing  # lean in toward whoever's talking
        else:
            tilt = 0.0
        now = time.monotonic()
        # Where her eyes go: her mode's choice (director.py), or a moment of
        # eye contact when a "look at you" fidget just played.
        if now < self._eye_contact_until:
            look = "user"
        else:
            look = self._director.profile.look if self._director is not None else "near_cursor"
        head_y_factor = 0.30 if self._avatar_3d is not None else 0.18
        head = self.mapToGlobal(QPoint(self.width() // 2, int(self.height() * head_y_factor)))
        cursor = QCursor.pos()
        props = self._avatar_driver.frame(
            action="dead" if dead else self._action,
            status=self.status,
            facing=self._facing,
            tilt=tilt,
            hop=-self._bounce_offset() / _SPRITE_H,
            voice_live=self._voice_live,
            mouth_open=self._mouth_open,
            mouth_level=getattr(self, "_mouth_level", None),
            playing=self._avatar_3d.playing_action(),
            look=look,
            cursor=(float(cursor.x() - head.x()), float(cursor.y() - head.y())),
            mood=self.mood,
            mic_level=self.worker.level_meter.level if self.status == "listening" else 0.0,
            now=now,
            # While a line plays, her face wears that line's emotion (the
            # performance's), as the drawn 2D face already does.
            expression=getattr(self, "_performance_mood", None) or self.mood,
            perched=bool(getattr(self, "_sitting_on_window", False)),
        )
        if props:
            self._avatar_3d.apply(props)
        self._sync_posture(dead)
        gesturing = self._sync_gestures(dead)
        # E0 measurement (docs/NIKKI_EMBODIMENT_PLAN.md): what her body really
        # played this tick; writes only on a change.
        body_log.shared().tick(
            action="dead" if dead else self._action,
            clip=self._avatar_3d.playing_action() or "",
            mood=self.mood,
            talking=bool(self._voice_live),
            model=self._avatar_driver.model,
            mode=self._director.mode if self._director is not None else "",
            gesturing=gesturing,
        )

    def _sync_posture(self, dead: bool) -> None:
        """Her feeling in her whole body (nikki/avatar/posture.py): the
        line's emotion while she speaks, else her mood, as strong as the
        emotion engine says it is right now. Sent only when it changes."""
        if self._avatar_driver.model not in posture.MODELS:
            return
        engine = getattr(self.worker.state, "emotion", None)
        try:
            intensity = engine.intensity() if engine is not None else None
        except Exception:  # never let measuring a feeling break her body
            intensity = None
        mood = getattr(self, "_performance_mood", None) or self.mood
        # breathing / weight shifts keep even a long idle from looking frozen
        wanted = posture.posture_for(None if dead else mood, intensity, self._action,
                                     sway_t=None if dead else time.monotonic())
        model = self._avatar_driver.model
        sent = getattr(self, "_posture_sent", {}) if getattr(self, "_posture_model", None) == model else {}
        changed = {k: v for k, v in wanted.items() if sent.get(k) != v}
        if changed and self._avatar_3d.apply(changed):
            self._posture_sent = {**sent, **changed}
            self._posture_model = model

    # Clips her arm gestures may layer over: standing or sitting still. A
    # one-shot (wave, cheer, nod) already moves her arms its own way.
    _GESTURE_CLIPS = frozenset({"idle", "listen", "sit", "perch"})

    def _sync_gestures(self, dead: bool) -> bool:
        """Her hands move with the words (nikki/avatar/talk_gestures.py)
        while her voice plays; when it stops -- finished or cut off -- every
        gesture value goes to 0 and the scene eases her arms back. Returns
        whether a gesture is visibly under way."""
        if self._avatar_driver.model not in posture.MODELS:
            return False
        perf = tts.current_performance
        started = tts.playback_started_at
        clip = self._avatar_3d.playing_action() or ""
        wanted = dict.fromkeys(talk_gestures.PROPS, 0.0)
        if perf is not None and started is not None and not dead and clip in self._GESTURE_CLIPS:
            if perf is not getattr(self, "_gesture_perf", None):
                self._gesture_perf = perf
                self._gesture_plan = talk_gestures.plan(
                    perf.words, perf.duration_s, perf.mood or self.mood, perf.intensity)
            heard_s = time.monotonic() - started - tts.output_latency_s
            wanted = talk_gestures.evaluate(self._gesture_plan, heard_s)
        model = self._avatar_driver.model
        sent = getattr(self, "_gesture_sent", {}) if getattr(self, "_gesture_model", None) == model else {}
        changed = {k: v for k, v in wanted.items() if sent.get(k) != v}
        if changed and self._avatar_3d.apply(changed):
            self._gesture_sent = {**sent, **changed}
            self._gesture_model = model
        return any(abs(v) > 3.0 for v in wanted.values())

    def _set_avatar_3d(self, model: str) -> None:
        """Avatar menu pick of a 3D model."""
        appearance = self.worker.state.appearance
        appearance.set_avatar_3d_model(model)
        appearance.set_avatar_mode("3d")
        self._apply_avatar_mode()
