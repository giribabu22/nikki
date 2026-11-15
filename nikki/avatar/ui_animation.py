"""Bubble mixin: sprite/fallback-face painting, blink timing, and the sprite
animation state machine -- split out of ui.py verbatim."""
from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QCursor, QPainter, QPen, QPolygon, QRadialGradient

from nikki.ai import goals, mood_bias, moods
from nikki.avatar import sprites
from nikki.avatar.animation_registry import ONE_SHOT_BODY_ACTIONS as _ONE_SHOT_BODY_ACTIONS
from nikki.ai.moods import FACE_MOUTH, FACE_SLEEPY_EYES, GLOW as _LISTEN_GLOW
from nikki.ui.ui_shared import _ANIM_TICK_MS, _CELEBRATE_DURATION_S, _COLORS, _SIZE, _SPRITE_H, _SPRITE_W

_ACTION_FRAME_MS = {
    "idle": 750,
    "walk": 130,  # relaxed, natural stride pacing (~7.7 fps)
    "run": 90,   # Phase 12 gap-fill: chase mode -- faster than walk, but clear and readable
    "dance": 105, # music reaction: rhythmic, smooth jig
    "sleepy": 950,
    "turn": 110,
    "sit_down": 135,
    "stand_up": 135,
    "sitting": 750,
    "bow": 175,
    "cheer": 125, # game-win celebration flourish
    "wave": 160,  # farewell/greeting wave
    # Character 2.0 Phase 12 gap-fill: one-shot gestures, generated skins
    # only (built-in sheet still needs an artist -- ANIMATION_ART_SPEC.md).
    "sad": 160,
    "thank_you": 160,
    "tease": 155,
    "apology": 160,
    "stretch": 155,
    # Mood-idle poses (rows 17-24) -- tempo matches each pose's energy:
    # nervous/silly read as jittery, proud/grateful as slow and composed.
    "happy": 240,
    "curious": 480,
    "playful": 190,
    "silly": 170,
    "nervous": 140,
    "proud": 420,
    "grateful": 460,
    "shocked": 200,
}

# Actions whose art doesn't already carry a mood-specific face -- see the
# comment on _paint_accessories' _draw_mood_mouth call for why turn/
# sit_down/stand_up/bow are excluded.
_MOOD_NEUTRAL_ACTIONS = {"idle", "walk", "run", "sitting"}

# Face-anchor fractions (of the widget's current height) for the default
# standing pose, derived from make_avatar.py's own layout math (row 0,
# col 0: bottom=94, body h=56, dy=0 -> body_top=38, eye_y=body_top+h*0.44
# =62.64, mouth center ~eye_y+8.5=71.14, out of the 104-tall frame canvas)
# and confirmed by rendering the generated frame with test gridlines at
# each candidate fraction. Every head-anchored procedural overlay below
# (hat/headphones/sunglasses/x-eyes/the mood mouth) reads off these instead
# of guessing, since the accessories were originally tuned against the old
# hand-drawn sheet's proportions -- swapping in the procedural "nikki" art
# (make_avatar.py) shifted the head lower in the frame and left them all
# floating above the actual head until this recalibration.
_FACE_EYE_Y_FRAC = 0.60
_FACE_MOUTH_Y_FRAC = 0.685
_HEAD_TOP_Y_FRAC = 0.20
# The same, for the 3D model in its compact framing (measured on Michelle).
_HEAD_TOP_3D_FRAC = 0.09
_FACE_3D_Y_FRAC = 0.17

_BLINK_MS = (2_000, 6_000)  # (min, max) delay between blinks
_BLINK_DURATION_MS = 150
_BOUNCE_DURATION_S = 0.8  # length of the happy hop after an answer finishes


class AnimationMixin:
    # (dx_frac, start_dy_frac, color) for each confetti piece -- a fixed
    # scatter that falls from near the top of the widget toward the bottom,
    # procedural like the accessories above rather than new art. Kept
    # strictly inside [0, w] x [0, h]: the Bubble widget is sized exactly to
    # the sprite frame with no margin, so anything drawn above y=0 or
    # outside x=[0, w] gets silently clipped by Qt and never actually
    # renders -- an earlier version placed pieces above the pet's head
    # (negative dy) and off the left/right edges, which is why the
    # celebration looked like it wasn't showing up at all.
    _CONFETTI_PIECES = (
        (-0.35, 0.00, QColor(255, 90, 90)),
        (-0.18, 0.05, QColor(255, 200, 60)),
        (0.02, 0.00, QColor(90, 200, 255)),
        (0.20, 0.04, QColor(120, 220, 120)),
        (0.38, 0.10, QColor(255, 120, 220)),
        (-0.30, 0.15, QColor(255, 200, 60)),
        (0.10, 0.12, QColor(255, 90, 90)),
        (0.32, 0.18, QColor(90, 200, 255)),
    )

    def _schedule_next_blink(self) -> None:
        self._blink_timer.start(random.randint(*_BLINK_MS))

    def _trigger_blink(self) -> None:
        if self.status == "idle" and not self._blinking:
            self._blinking = True
            QTimer.singleShot(_BLINK_DURATION_MS, self._end_blink)
        else:
            self._schedule_next_blink()

    def _end_blink(self) -> None:
        self._blinking = False
        self._schedule_next_blink()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt override)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        self._paint_hand_play_marker(painter)  # under her feet, so drawn first
        if self._avatar_3d is not None and self._drag_offset is None and not self._falling:
            self._paint_ground_shadow(painter)  # under the 3D model (drawn on top of this widget)

        if self._avatar_3d is not None:
            if self.status in ("listening", "thinking", "speaking") or getattr(self, "_voice_live", False):
                self._paint_active(painter)
            # Render the 3D viewport framebuffer directly into the window's backing store
            # so Windows DWM reliably composites it on transparent desktop windows.
            frame = self._avatar_3d.grabFramebuffer()
            if not frame.isNull():
                painter.drawImage(self.rect(), frame)
            if self.status == "listening":
                self._paint_sound_waves(painter)
            elif self.status == "thinking":
                self._paint_thought_bubble(painter)
                self._paint_thought_particles(painter)
            if self._celebrating():
                self._draw_confetti(painter)
        elif self.status in ("listening", "thinking", "speaking") or getattr(self, "_voice_live", False):
            # The pet itself carries these states -- no red/yellow bubble.
            # A soft breathing glow plus state-specific flourishes render
            # whether or not sprite art is available (the drawn face gets
            # the matching expressions), so the signal never gets weaker.
            self._paint_active(painter)
        elif self._use_sprites and self._action_frames:
            tilt = 90 if self._playing_dead() else (18 * self._facing if self._falling else 0)
            self._paint_sprite(painter, tilt=tilt, offset_y=self._bounce_offset())
        else:
            bounce = self._bounce_offset()
            painter.save()
            if self._falling:
                painter.translate(self.width() / 2, self.height() / 2)
                painter.rotate(18 * self._facing)
                painter.translate(-self.width() / 2, -self.height() / 2)
            if bounce:
                painter.translate(0, bounce)
            painter.setBrush(QBrush(_COLORS["idle"]))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(2, 2, _SIZE - 4, _SIZE - 4)
            self._paint_face(painter)
            painter.restore()

    def _paint_ground_shadow(self, painter: QPainter) -> None:
        """A soft contact shadow where her feet meet the taskbar, so she
        stands *on* the desktop instead of floating over it -- smaller and
        fainter while she's up in the air on a hop."""
        lift = min(abs(self._bounce_offset()) / 30.0, 0.6)
        rx = self.width() * 0.30 * (1.0 - 0.5 * lift)
        ry = max(3.0, self.height() * 0.022)
        cx, cy = self.width() / 2, self.height() - ry - 1
        gradient = QRadialGradient(0.0, 0.0, rx)
        gradient.setColorAt(0.0, QColor(10, 10, 20, int(95 * (1.0 - lift))))
        gradient.setColorAt(0.55, QColor(10, 10, 20, int(45 * (1.0 - lift))))
        gradient.setColorAt(1.0, QColor(10, 10, 20, 0))
        painter.save()
        painter.translate(cx, cy)
        painter.scale(1.0, ry / rx)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(gradient))
        painter.drawEllipse(QPointF(0.0, 0.0), rx, rx)
        painter.restore()

    def _bounce_offset(self) -> int:
        """Vertical hop while the happy 'just answered' bounce is playing;
        returns 0 when not bouncing or once it has settled. The damped
        sine gives one quick hop up, a soft landing squash, then rest.
        _bounce_intensity (Nikki Performance Controller) scales the hop
        height -- a 0.3-intensity line gives a small hop, a full-strength
        click/petted reaction (default 1.0) keeps the original leap."""
        if self._bounce_start is None:
            return 0
        elapsed = time.monotonic() - self._bounce_start
        if elapsed > _BOUNCE_DURATION_S:
            self._bounce_start = None
            return 0
        return int(-12.0 * self._bounce_intensity * math.sin(elapsed * 9.0) * math.exp(-3.5 * elapsed))

    def _paint_sprite(self, painter: QPainter, tilt: float = 0.0, offset_y: int = 0) -> None:
        frame_file = self._action_frames[self._frame_index % len(self._action_frames)]
        # walk/dance now use genuinely direction-specific art (see
        # sprites.WALK_RIGHT/WALK_LEFT) and must never be mirrored; every
        # other clip only has one drawn direction, so it still flips to face
        # the way the pet's actually facing.
        directional_clip = self._action in ("walk", "dance")
        frame = sprites.pixmap(frame_file, flipped=(not directional_clip) and self._facing < 0)
        painter.save()
        if tilt:
            painter.translate(self.width() / 2, self.height() / 2)
            painter.rotate(tilt)
            painter.translate(-self.width() / 2, -self.height() / 2)
        if offset_y:
            painter.translate(0, offset_y)
        # drawPixmap(QRect, QPixmap) scales the frame to fill the widget's
        # current size -- a no-op at the default 1.0 size_scale (the widget
        # is already resized to the frame's native size), and how a resized
        # pet (appearance.py's size preference) actually gets bigger/smaller.
        painter.drawPixmap(self.rect(), frame)
        painter.restore()
        self._paint_accessories(painter)

    def _paint_accessories(self, painter: QPainter) -> None:
        """Manual outfit (appearance.py, right-click menu) plus contextual
        accessories computed live rather than stored -- headphones while
        music is playing. All drawn procedurally with QPainter primitives,
        not new sprite art (see appearance.py's docstring for why), sized
        as fractions of the widget's current size so they scale with the
        size preference automatically."""
        accessory = self.worker.state.appearance.accessory
        if accessory == "hat":
            self._draw_hat(painter)
        elif accessory == "bowtie":
            self._draw_bowtie(painter)
        if self.worker.context.music_playing:
            self._draw_headphones(painter)
        # Weather-driven (weather_watch.py, NIKKI_HOME_LOCATION) -- live
        # condition, not a stored preference, layered on top of whatever
        # manual outfit/headphones are already showing.
        if self._weather_condition == "sunny":
            self._draw_sunglasses(painter)
        elif self._weather_condition == "rain":
            self._draw_umbrella(painter)
        if self._playing_dead():
            self._draw_x_eyes(painter)
        if self._celebrating():
            self._draw_confetti(painter)
        elif (
            (self.status == "idle" or getattr(self, "_voice_live", False))
            and self._action in _MOOD_NEUTRAL_ACTIONS
            and not self._playing_dead()
        ):
            # The mood-idle poses (rows 17-24) only cover the *resting*
            # pose -- walk/run/the held sit pose reuse the same generic
            # face for every mood (moods.py's BASE_CLIP only ever swaps the
            # resting clip). A small procedural mouth layered on top, same
            # vocabulary as the non-sprite fallback face's FACE_MOUTH,
            # keeps the mood legible while wandering or sitting too.
            #
            # Deliberately NOT extended to turn/sit_down/stand_up/bow: those
            # are brief squash-and-settle one-shots where the character's
            # actual on-canvas position shifts a lot frame to frame (see
            # make_avatar.py rows 3/4/7's `scale`/`dy` math) -- a
            # fixed-fraction overlay would drift off the shrunken/sunk face
            # mid-transition instead of sitting on it.
            self._draw_mood_mouth(painter)

    def _draw_hat(self, painter: QPainter) -> None:
        w, h = self.width(), self.height()
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(60, 40, 120)))
        cx, top = w * 0.5, h * _HEAD_TOP_Y_FRAC
        brim_w, brim_h = w * 0.42, h * 0.05
        painter.drawRoundedRect(int(cx - brim_w / 2), int(top + h * 0.06), int(brim_w), int(brim_h), 3, 3)
        cap_w, cap_h = w * 0.24, h * 0.10
        painter.drawRoundedRect(int(cx - cap_w / 2), int(top), int(cap_w), int(cap_h), 4, 4)
        painter.restore()

    def _draw_bowtie(self, painter: QPainter) -> None:
        w, h = self.width(), self.height()
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(200, 40, 60)))
        cx, cy = w * 0.5, h * 0.78  # sits at the neck/chest, below the mouth
        size = w * 0.12
        left = QPolygon([
            QPoint(int(cx - size), int(cy - size * 0.6)),
            QPoint(int(cx), int(cy)),
            QPoint(int(cx - size), int(cy + size * 0.6)),
        ])
        right = QPolygon([
            QPoint(int(cx + size), int(cy - size * 0.6)),
            QPoint(int(cx), int(cy)),
            QPoint(int(cx + size), int(cy + size * 0.6)),
        ])
        painter.drawPolygon(left)
        painter.drawPolygon(right)
        painter.setBrush(QBrush(QColor(140, 20, 40)))
        knot = size * 0.35
        painter.drawEllipse(int(cx - knot / 2), int(cy - knot / 2), int(knot), int(knot))
        painter.restore()

    def _draw_headphones(self, painter: QPainter) -> None:
        w, h = self.width(), self.height()
        painter.save()
        painter.setPen(QPen(QColor(30, 30, 30), max(2, int(w * 0.03))))
        painter.setBrush(Qt.NoBrush)
        band_w, band_h = w * 0.5, h * 0.35
        cx, top = w * 0.5, h * _HEAD_TOP_Y_FRAC - h * 0.05
        painter.drawArc(int(cx - band_w / 2), int(top), int(band_w), int(band_h), 0, 180 * 16)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(30, 30, 30)))
        ear_w, ear_h = w * 0.14, h * 0.16
        ear_y = top + band_h * 0.55
        painter.drawEllipse(int(cx - band_w / 2 - ear_w / 4), int(ear_y), int(ear_w), int(ear_h))
        painter.drawEllipse(int(cx + band_w / 2 - ear_w * 0.75), int(ear_y), int(ear_w), int(ear_h))
        painter.restore()

    def _draw_sunglasses(self, painter: QPainter) -> None:
        w, h = self.width(), self.height()
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(20, 20, 20)))
        cx, cy = w * 0.5, h * _FACE_EYE_Y_FRAC
        lens_w, lens_h = w * 0.16, h * 0.09
        gap = w * 0.04
        painter.drawRoundedRect(int(cx - gap / 2 - lens_w), int(cy - lens_h / 2), int(lens_w), int(lens_h), 3, 3)
        painter.drawRoundedRect(int(cx + gap / 2), int(cy - lens_h / 2), int(lens_w), int(lens_h), 3, 3)
        painter.setPen(QPen(QColor(20, 20, 20), max(1, int(w * 0.015))))
        painter.drawLine(int(cx - gap / 2), int(cy), int(cx + gap / 2), int(cy))
        painter.restore()

    def _draw_umbrella(self, painter: QPainter) -> None:
        w, h = self.width(), self.height()
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(40, 90, 200)))
        cx, top = w * 0.78, h * _HEAD_TOP_Y_FRAC - h * 0.06
        canopy_w, canopy_h = w * 0.42, h * 0.20
        painter.drawChord(int(cx - canopy_w / 2), int(top), int(canopy_w), int(canopy_h) * 2, 0, 180 * 16)
        painter.setPen(QPen(QColor(90, 60, 30), max(2, int(w * 0.025))))
        painter.drawLine(int(cx), int(top + canopy_h), int(cx), int(top + canopy_h + h * 0.35))
        painter.restore()

    def _draw_mood_mouth(self, painter: QPainter) -> None:
        """The mood-disambiguating overlay described in _paint_accessories.
        Reuses FACE_MOUTH's vocabulary (smile/frown/o/neutral) so it stays
        in sync with the fallback drawn face and moods.py's own tables --
        "neutral" (curious/sleepy) draws nothing, same as the fallback
        face, since it's meant to read as "no particular expression" rather
        than a fourth shape."""
        mood = getattr(self, "_performance_mood", None) or self.mood
        mouth = FACE_MOUTH.get(mood, "neutral")
        if getattr(self, "_mouth_open", False):
            mouth = "o"  # mid-syllable while she's talking (performance.mouth_open)
        if mouth == "neutral":
            return
        w, h = self.width(), self.height()
        # The held sit pose (make_avatar.py row 4's last frame) is shorter
        # and squatter than idle/walk (w 62 vs 54, h 42 vs 56, bottom 96 vs
        # 94), which shifts its face noticeably lower in the frame -- reusing
        # idle's _FACE_MOUTH_Y_FRAC there lands the mouth up around the eyes
        # instead. Calibrated the same way (test gridlines against the
        # rendered frame), not derived algebraically from the pose's params.
        mouth_y_frac = 0.78 if self._action == "sitting" else _FACE_MOUTH_Y_FRAC
        cx, cy = w * 0.5, h * mouth_y_frac
        mw, mh = w * 0.14, h * 0.07
        painter.save()
        if mouth == "smile":
            painter.setPen(QPen(QColor(20, 20, 20), max(1, int(w * 0.02))))
            painter.setBrush(Qt.NoBrush)
            painter.drawArc(int(cx - mw / 2), int(cy - mh / 2), int(mw), int(mh), 200 * 16, 140 * 16)
        elif mouth == "frown":
            painter.setPen(QPen(QColor(20, 20, 20), max(1, int(w * 0.02))))
            painter.setBrush(Qt.NoBrush)
            painter.drawArc(int(cx - mw / 2), int(cy - mh / 2), int(mw), int(mh), 20 * 16, 140 * 16)
        elif mouth == "o":
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(20, 20, 20)))
            d = w * 0.05
            painter.drawEllipse(int(cx - d / 2), int(cy - d / 2), int(d), int(d))
        painter.restore()

    def _draw_x_eyes(self, painter: QPainter) -> None:
        """Quick Draw's death flourish -- comedic "X_X" eyes drawn the same
        procedural way as the sunglasses/umbrella above, over roughly where
        the sunglasses' lens positions already are so it reads as "over the
        eyes" regardless of which sprite pose is frozen underneath."""
        w, h = self.width(), self.height()
        painter.save()
        painter.setPen(QPen(QColor(20, 20, 20), max(2, int(w * 0.025))))
        cx, cy = w * 0.5, h * _FACE_EYE_Y_FRAC
        gap = w * 0.04
        size = w * 0.07
        for ex in (cx - gap / 2 - size, cx + gap / 2 + size):
            painter.drawLine(int(ex - size / 2), int(cy - size / 2), int(ex + size / 2), int(cy + size / 2))
            painter.drawLine(int(ex - size / 2), int(cy + size / 2), int(ex + size / 2), int(cy - size / 2))
        painter.restore()

    def _draw_confetti(self, painter: QPainter) -> None:
        w, h = self.width(), self.height()
        elapsed = time.monotonic() - (self._celebrating_until - _CELEBRATE_DURATION_S)
        fall_frac = min(1.0, max(0.0, elapsed / _CELEBRATE_DURATION_S))
        painter.save()
        piece = max(3, int(w * 0.05))
        for dx_frac, start_dy_frac, color in self._CONFETTI_PIECES:
            x = min(w - piece, max(0.0, w * 0.5 + w * dx_frac))
            y = min(h - piece, max(0.0, h * (start_dy_frac + fall_frac * 0.7)))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(color))
            painter.drawRect(int(x - piece / 2), int(y - piece / 2), piece, piece)
        painter.restore()

    def _window_gaze_target(self):
        """Character 2.0 Phase 12 gap-fill ("look_at_window"): the active
        window's rect while pursuing OBSERVE, or None otherwise -- pursued
        goal is the only clean, existing signal for "this is a moment to
        watch the window, not the cursor" (see goals.OBSERVE's own
        eligibility: only turns on while coding). Drawn-face-fallback only
        -- the real sprite sheet has no independently-movable eyes to
        redirect, so this doesn't touch sprite rendering at all."""
        if self.worker.state.daily_life.current_goal != goals.OBSERVE:
            return None
        return self.worker.context.current_window_rect

    def _paint_face(self, painter: QPainter, state: str | None = None) -> None:
        """The fallback drawn face. state=None is the normal idle/walking
        look; "listening" gives wide, attentively-blinking eyes looking
        toward the speaker; "thinking" looks up with a thoughtful mouth."""
        cx, cy = self.width() / 2, self.height() / 2 - 2
        eye_dx, eye_dy = 10, -2
        eye_w = 6
        listening = state == "listening"
        thinking = state == "thinking"
        # While listening the pet blinks attentively -- brief, frequent
        # blinks driven by the animation phase (the normal blink timer only
        # runs while idle).
        blink_now = self._blinking or (listening and (self._phase % 3.2) < 0.5)
        # Nikki Performance Controller: while a spoken line with its own
        # emotion is live, the face wears THAT emotion (ui_speech.py's
        # _poll_speech sets _performance_mood for the line's duration);
        # otherwise the persistent mood as always -- so a shocked line is
        # drawn with an 'o' mouth even when the ambient mood is happy.
        face_mood = getattr(self, "_performance_mood", None) or self.mood
        eye_h = 2 if (blink_now or face_mood in FACE_SLEEPY_EYES) else 8

        pupil_offset = 2 * self._facing
        pupil_dy = -2 if thinking else 0
        if not self._is_wandering and state is None:
            # Phase 12 gap-fill ("look_at_window"): while pursuing the
            # OBSERVE goal (goals.py, coding-context curiosity) and
            # standing still, glance toward the active window instead of
            # the cursor -- same clamped pupil-offset math as the ordinary
            # cursor glance below, just pointed at a different target.
            window_rect = self._window_gaze_target()
            if window_rect is not None:
                wleft, wtop, wright, wbottom = window_rect
                window_center = self.mapFromGlobal(QPoint(int((wleft + wright) / 2), int((wtop + wbottom) / 2)))
                pupil_offset = max(-2, min(2, (window_center.x() - cx) / 12))
            else:
                # Glance toward the actual cursor while standing still --
                # small, clamped offset, not literal eye tracking.
                cursor = self.mapFromGlobal(QCursor.pos())
                pupil_offset = max(-2, min(2, (cursor.x() - cx) / 12))

        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(20, 20, 20)))
        for side in (-1, 1):
            ex, ey = cx + side * eye_dx, cy + eye_dy
            painter.drawEllipse(int(ex - eye_w / 2), int(ey - eye_h / 2), eye_w, eye_h)
            if eye_h > 3:  # only draw a pupil when the eye isn't a closed/sleepy slit
                painter.setBrush(QBrush(QColor(255, 255, 255)))
                painter.drawEllipse(int(ex - 1 + pupil_offset), int(ey - 1 + pupil_dy), 2, 2)
                painter.setBrush(QBrush(QColor(20, 20, 20)))

        if thinking:
            # A small thoughtful 'o' mouth.
            painter.setBrush(QBrush(QColor(20, 20, 20)))
            painter.drawEllipse(int(cx - 2), int(cy + 6), 4, 4)
        else:
            is_speaking_open = getattr(self, "_mouth_open", False)
            mouth = "o" if is_speaking_open else FACE_MOUTH.get(face_mood, "neutral")
            if mouth == "smile":
                pen = QPen(QColor(20, 20, 20), 2)
                painter.setPen(pen)
                painter.drawArc(int(cx - 8), int(cy + 6), 16, 8, 200 * 16, 140 * 16)
            elif mouth == "frown":
                pen = QPen(QColor(20, 20, 20), 2)
                painter.setPen(pen)
                painter.drawArc(int(cx - 8), int(cy + 6), 16, 8, 20 * 16, 140 * 16)
            elif mouth == "o":
                painter.setBrush(QBrush(QColor(20, 20, 20)))
                if is_speaking_open and FACE_MOUTH.get(face_mood) == "smile":
                    pen = QPen(QColor(20, 20, 20), 1.5)
                    painter.setPen(pen)
                    painter.drawChord(int(cx - 5), int(cy + 5), 10, 6, 180 * 16, 180 * 16)
                elif is_speaking_open and face_mood == "shocked":
                    painter.setPen(Qt.NoPen)
                    painter.drawEllipse(int(cx - 3), int(cy + 5), 6, 7)
                elif is_speaking_open:
                    # As wide as her voice is loud (performance.mouth_level).
                    level = float(getattr(self, "_mouth_level", 1.0) or 0.0)
                    height = 3 + round(4 * min(max(level, 0.0), 1.0))
                    painter.setPen(Qt.NoPen)
                    painter.drawEllipse(int(cx - 2), int(cy + 6), 4, height)
                else:
                    painter.setPen(Qt.NoPen)
                    painter.drawEllipse(int(cx - 2), int(cy + 6), 4, 4)

    def _paint_active(self, painter: QPainter) -> None:
        """Listening/thinking/speaking render as the pet itself with expressive
        effects -- no generic red/yellow bubble. A soft breathing glow rings
        the pet (thinking=amber, speaking=mood glow, listening=blue); the sprite
        leans toward the person it's listening to (or gently sways while thinking);
        and state-specific flourishes layer on top: live sound waves while listening,
        a thought cloud and drifting sparkles while thinking."""
        listening = self.status == "listening"
        thinking = self.status == "thinking"
        pulse = 1.5 + 1.3 * math.sin(self._phase * 1.4)
        glow_r = self.width() / 2 - 2 + pulse
        if listening:
            # Listening glow is fresh blue (#64b5f6)
            accent = QColor(100, 181, 246, 75)
        elif thinking:
            # Thinking keeps its warm amber (#ffd54f)
            accent = QColor(255, 205, 110, 75)
        else:
            # Speaking glow reflects the mood glow
            base = _LISTEN_GLOW.get(self.mood, _LISTEN_GLOW.get("happy", (255, 158, 196)))
            if hasattr(self, "worker") and hasattr(self.worker, "state") and hasattr(self.worker.state, "needs"):
                base = mood_bias.glow_tint(base, self.worker.state.needs)
            accent = QColor(*base, 70)
        # A soft glow that fades out at its edge, like light -- not a flat disc.
        gradient = QRadialGradient(self.width() / 2, self.height() / 2, glow_r)
        gradient.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 80))
        gradient.setColorAt(0.6, QColor(accent.red(), accent.green(), accent.blue(), 40))
        gradient.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 0))
        painter.setBrush(QBrush(gradient))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(
            int(self.width() / 2 - glow_r), int(self.height() / 2 - glow_r),
            int(glow_r * 2), int(glow_r * 2),
        )
        if self._avatar_3d is not None:
            pass  # drawn (and leaned/glowing) by the 3D scene, on top of this
        elif self._use_sprites and self._action_frames:
            if listening:
                # Lean slightly toward whoever it's listening to.
                self._paint_sprite(painter, tilt=3.0 * self._facing)
            else:
                # A gentle sway while it mulls the request over.
                self._paint_sprite(painter, offset_y=int(1.5 * math.sin(self._phase * 2.0)))
        else:
            self._paint_face(painter, state=self.status)
        if listening:
            self._paint_sound_waves(painter)
        else:
            self._paint_thought_bubble(painter)
            self._paint_thought_particles(painter)

    def _paint_sound_waves(self, painter: QPainter) -> None:
        """A few soft arcs off the pet's forward side, their radius pulsing
        with the live mic level (nikki/audio_level.py) so they dance with
        the person actually speaking."""
        level = self.worker.level_meter.level
        side = 1 if self._facing > 0 else -1
        cx = self.width() / 2 + side * 15
        # From her head: mid-frame on the sprite, up at her face on the 3D model.
        cy = self.height() * _FACE_3D_Y_FRAC if self._avatar_3d is not None else self.height() / 2 - 8
        base = _LISTEN_GLOW.get(self.mood, _LISTEN_GLOW["happy"])
        painter.setPen(QPen(QColor(*base, 170), 2))
        painter.setBrush(Qt.NoBrush)
        for i in range(3):
            radius = 6 + i * 5 + 5 * level + 1.5 * math.sin(self._phase * 2.4 + i * 1.2)
            start = -35 if side > 0 else 180 - 35
            painter.drawArc(
                int(cx - radius), int(cy - radius), int(radius * 2), int(radius * 2),
                start * 16, 70 * 16,
            )

    def _paint_thought_bubble(self, painter: QPainter) -> None:
        """A small thought cloud tucked into the top corner on the side
        opposite the pet's facing, kept close to the widget edge so it never
        sits over the sprite's head/face -- three dots pop in sequence, the
        classic 'thinking...' cue."""
        bw, bh = 22, 14
        bx = 2 if self._facing > 0 else self.width() - 2 - bw
        # Beside her head: the 3D window keeps headroom above her hair.
        by = int(self.height() * _HEAD_TOP_3D_FRAC) if self._avatar_3d is not None else 2
        painter.setBrush(QBrush(QColor(255, 255, 255, 235)))
        painter.setPen(QPen(QColor(160, 160, 170, 200), 1))
        painter.drawRoundedRect(bx, by, bw, bh, 7, 7)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(90, 90, 100, 220)))
        for i in range(3):
            pop = 0.5 + 0.5 * math.sin(self._phase * 3.0 - i * 2.1)
            d = 2.2 + 1.8 * pop
            painter.drawEllipse(int(bx + 5 + i * 6), int(by + bh / 2 - d / 2), int(d), int(d))

    def _paint_thought_particles(self, painter: QPainter) -> None:
        """Tiny warm sparkles drifting gently up around the pet while it
        thinks -- mostly calm, with occasional star-like twinkle pops instead
        of a steady pulse. The 9th-power sine keeps each sparkle near its dim
        resting level for long stretches, then flashes it bright briefly."""
        painter.setPen(Qt.NoPen)
        span = max(1, self.height() - 24)
        for i in range(5):
            t = (self._phase * 0.45 + i * 0.63) % 2.0
            y = max(4, self.height() - 10 - int((t * 40) % span))
            x = self.width() / 2 + 22 * math.sin(t * 2.6 + i * 1.7)
            twinkle = abs(math.sin(t * 3.0 + i * 1.9)) ** 9
            alpha = int(70 + 150 * twinkle)
            r = 1.4 + 0.9 * twinkle
            painter.setBrush(QBrush(QColor(255, 216, 120, max(18, min(255, alpha)))))
            painter.drawEllipse(int(x - r), int(y - r), int(r * 2), int(r * 2))

    def _on_anim_tick(self) -> None:
        self._phase += 0.15
        self._step_fall()
        self._step_wander()
        if self._use_sprites:
            self._sync_action()
            self._advance_animation()
        self._poll_speech()
        self._director_tick()  # her mode, from this tick's state (voice included)
        self._sync_avatar_3d()  # after _poll_speech: a line's body action is already set
        self._emotion_tick()
        self._poll_debug_hud()
        self._publish_proximity()
        self._publish_music()
        self._publish_presence()
        self.update()

    def _playing_dead(self) -> bool:
        return time.monotonic() < self._dying_until

    def _celebrating(self) -> bool:
        return time.monotonic() < self._celebrating_until

    # -- Sprite animation ---------------------------------------------------

    def _set_action(self, name: str, frames: list[str], on_done=None) -> None:
        """on_done=None means "loop forever" (idle/walk/sleepy/sitting); a
        callback means "play once, then call this" (turn/sit_down/stand_up/
        bow) -- used to chain e.g. stand-up -> walk, or sit-down -> settle
        into the held sitting pose. Looping calls (on_done=None) that are
        already the current action are a no-op, so _sync_action can call
        _set_action("idle", ...) every tick without restarting the loop from
        frame 0 each time; one-shot calls always restart, since callers only
        trigger those at a real event (a new wander, a quip), never per-tick.
        """
        # Comparing frame-list *identity*, not just the action name, matters
        # now that "walk" can mean either sprites.WALK_RIGHT or
        # sprites.WALK_LEFT: a mid-walk direction change is still named
        # "walk" both before and after, so a name-only guard would silently
        # keep playing the old direction's frames forever once the pet
        # turned around. Module-level clip constants (sprites.IDLE etc.) are
        # the same list object every time they're passed in, so this still
        # correctly no-ops repeated same-clip calls from _sync_action.
        if on_done is None and self._action == name and self._action_frames is frames:
            return
        self._action = name
        self._action_frames = frames or sprites.IDLE
        self._frame_index = 0
        self._frame_elapsed_ms = 0.0
        self._on_action_done = on_done

    def _sync_action(self) -> None:
        """Picks which clip should be playing right now, every tick -- except
        while a one-shot (turn/sit_down/stand_up/bow) is mid-playback; those
        run to completion and their on_done callback decides what's next.
        A one-shot whose callback was cancelled (e.g. the pet was picked up
        mid-clip) counts as finished and gets replaced by the right looping
        clip instead of looping the one-shot forever."""
        if self.status != "idle" or self._drag_offset is not None:
            # The pet itself now carries the listening/thinking states
            # visually, so stand in the neutral pose for them instead of
            # freezing in whatever it was last doing -- but never interrupt
            # a one-shot that's mid-playback (its on_done callback owns
            # what happens next, e.g. a turn finishing into a walk), or the
            # chain would be dropped and the pet could stop wandering.
            # Being held stays frozen, as before.
            if (
                self.status in ("listening", "thinking")
                and self._drag_offset is None
                and self._on_action_done is None
            ):
                self._set_action("idle", sprites.IDLE)
            elif self.status == "speaking":
                # Never show walk/run or sleep while speaking without a performance body action
                if self._action in ("walk", "run", "sleepy"):
                    self._set_action("idle", sprites.IDLE)
            return
        if (
            self._action in _ONE_SHOT_BODY_ACTIONS
            and self._on_action_done is not None
        ):
            return
        if self._forced_action is not None:
            if time.monotonic() < self._forced_until:
                self._apply_forced_pose()
                return
            self._cancel_forced_pose()  # timer's up -- fall through to the normal cycle below
        if self._playing_dead():
            # Stay frozen in the sit pose _execute_reaction set -- paintEvent
            # tilts it and draws X eyes for the duration; _revive_from_death
            # ends this on its own timer, not a per-tick check here.
            return
        if getattr(self, "_os_idle_napping", False) and sprites.SLEEPY:
            # Asleep (idle nap, or after good night) stays asleep -- the
            # mood pose below used to replace the nap on the very next tick.
            self._set_action("sleepy", sprites.SLEEPY)
            return
        if time.monotonic() < self._dancing_until and not self._is_wandering:
            # Generated skins ship a real dance clip (arms up, bounce); the
            # built-in sheet has none, so it falls back to the walk clip sped
            # up -- same little jig either way.
            self._set_action("dance", sprites.DANCE if sprites.DANCE else self._walk_clip())
        elif self._is_wandering:
            # Phase 12 gap-fill ("run"): a chase session already moves
            # faster than a normal wander (_CHASE_SPEED_MULT, ui_wander.py)
            # -- reuse the exact same WALK_RIGHT/WALK_LEFT frames, just
            # cycled at "run"'s faster _ACTION_FRAME_MS, so the legs
            # visibly keep pace with the higher ground speed instead of
            # looking like a slide.
            if self._following and (self._cursor_mode == "chase" or getattr(self, "_gait", "walk") == "run"):
                self._set_action("run", self._walk_clip())
            else:
                self._set_action("walk", self._walk_clip())
        elif self._sitting:
            self._set_action("sitting", sprites.SIT[-1:] if sprites.SIT else sprites.IDLE)
        else:
            base_clip = moods.BASE_CLIP.get(self.mood, "idle")
            if base_clip == "sleepy":
                self._set_action("sleepy", sprites.SLEEPY)
            elif base_clip == "walk":
                if self._is_wandering:
                    self._set_action("walk", self._walk_clip())
                else:
                    self._set_action("happy", sprites.HAPPY if sprites.HAPPY else sprites.IDLE)
            else:
                # Every other mood points at its own dedicated pose
                # (make_avatar.py rows 17-24) -- MOOD_CLIP_FRAMES is read
                # live off the sprites module (not cached), so a skin swap
                # mid-session picks up the new skin's frames immediately,
                # same as every other clip constant here. A skin that
                # hasn't been regenerated with rows 17-24 yet (or grumpy's
                # row 11 on the built-in sheet before this pass) resolves
                # an empty list and falls straight back to idle.
                frames = self._MOOD_CLIP_FRAMES().get(base_clip) or []
                if frames:
                    self._set_action(base_clip, frames)
                else:
                    self._set_action("idle", sprites.IDLE)

    def _MOOD_CLIP_FRAMES(self) -> dict[str, list[str]]:
        return {
            "grumpy": sprites.GRUMPY,
            "happy": sprites.HAPPY,
            "curious": sprites.CURIOUS,
            "playful": sprites.PLAYFUL,
            "silly": sprites.SILLY,
            "nervous": sprites.NERVOUS,
            "proud": sprites.PROUD,
            "grateful": sprites.GRATEFUL,
            "shocked": sprites.SHOCKED,
        }

    def _walk_clip(self) -> list[str]:
        """Row 1 and row 2 of the sprite sheet are separately-drawn
        right-facing and left-facing walk cycles, not one cycle meant to be
        mirrored for the other direction -- see the comment on
        sprites.WALK_RIGHT/WALK_LEFT."""
        return sprites.WALK_RIGHT if self._facing >= 0 else sprites.WALK_LEFT

    def _advance_animation(self) -> None:
        if not self._action_frames:
            return
        duration = _ACTION_FRAME_MS.get(self._action, 700)
        self._frame_elapsed_ms += _ANIM_TICK_MS
        if self._frame_elapsed_ms < duration:
            return
        self._frame_elapsed_ms = 0.0
        if self._frame_index + 1 < len(self._action_frames):
            self._frame_index += 1
            return
        if self._on_action_done is not None:
            callback = self._on_action_done
            self._on_action_done = None
            callback()
        else:
            self._frame_index = 0  # loop
