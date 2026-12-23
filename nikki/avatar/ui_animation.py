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
from nikki.ui.ui_shared import _ANIM_TICK_MS, _CELEBRATE_DURATION_S, _COLORS, _SIZE

_ACTION_FRAME_MS = {
    "idle": 750,
    "walk": 130,
    "run": 90,
    "dance": 105,
    "sleepy": 950,
    "turn": 110,
    "sit_down": 135,
    "stand_up": 135,
    "sitting": 750,
    "bow": 175,
    "cheer": 125,
    "wave": 160,
    "sad": 160,
    "thank_you": 160,
    "tease": 155,
    "apology": 160,
    "stretch": 155,
    "happy": 240,
    "curious": 480,
    "playful": 190,
    "silly": 170,
    "nervous": 140,
    "proud": 420,
    "grateful": 460,
    "shocked": 200,
    "sim_walk": 130,
    "sim_run": 90,
    "sim_dance": 105,
    "sim_balance": 220,
    "sim_jump": 150,
    "sim_land_soft": 160,
    "sim_land_hard": 160,
    "sim_stumble_back": 150,
    "sim_stumble_side": 150,
    "sim_turn_left": 140,
    "turn_left": 140,
    "sleep": 950,
    "yawn": 155,
    "thoughtful": 420,
}

_FADE_ACTION_MS = 140.0
_FADE_FRAME_MS = 220.0
_FADE_MIN_FRAME_MS = 200

_STRIDE_ACTIONS = frozenset({"walk", "run", "walk_start", "sim_walk", "sim_run"})
_STRIDE_PX_PER_FRAME = {"run": 11.0, "sim_run": 11.0}
_STRIDE_WALK_PX_PER_FRAME = 8.0
_STRIDE_FRAME_MS = (66.0, 190.0)
_STRIDE_SMOOTHING = 0.25

_MOOD_NEUTRAL_ACTIONS = {"idle", "walk", "run", "sitting"}
_MOOD_CLIP_ACTIONS = _MOOD_NEUTRAL_ACTIONS | set(moods.BASE_CLIP.values())
_GLOW_ALIAS = {
    "sad": "nervous",
    "concerned": "nervous",
    "empathetic": "grateful",
    "thoughtful": "curious",
    "confused": "curious",
    "surprised": "shocked",
    "angry": "grumpy",
    "neutral": "content",
}

_HEAD_TOP_3D_FRAC = 0.09
_FACE_3D_Y_FRAC = 0.17

_BLINK_MS = (2_000, 6_000)
_BLINK_DURATION_MS = 150
_BOUNCE_DURATION_S = 0.8


class AnimationMixin:
    _sim_action: str | None = None
    _sim_until: float = 0.0
    _sim_seq_token: int = 0
    _sim_sequence_name: str | None = None
    _sim_step_caption: str | None = None
    _night_sleeping: bool = False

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

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)

        avatar_3d_ready = self._avatar_3d is not None and getattr(self._avatar_3d, "scene_ready", True)
        if self._avatar_3d is not None and not avatar_3d_ready:
            return
        self._paint_hand_play_marker(painter)
        if avatar_3d_ready and self._drag_offset is None and not self._falling:
            self._paint_ground_shadow(painter)

        if avatar_3d_ready:
            if self.status in ("listening", "thinking", "speaking") or getattr(self, "_voice_live", False):
                self._paint_active(painter)
            if self.status == "listening":
                self._paint_sound_waves(painter)
            elif self.status == "thinking":
                self._paint_thought_bubble(painter)
                self._paint_thought_particles(painter)
            if self._celebrating():
                self._draw_confetti(painter)
        elif self.status in ("listening", "thinking", "speaking") or getattr(self, "_voice_live", False):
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

    def _current_frame_key(self) -> tuple[str, bool] | None:
        if not self._action_frames:
            return None
        frame_file = self._action_frames[self._frame_index % len(self._action_frames)]
        directional_clip = (
            self._action in ("walk", "dance")
            or self._action_frames is sprites.WALK_RIGHT
            or self._action_frames is sprites.WALK_LEFT
        )
        return frame_file, (not directional_clip) and getattr(self, "_facing", 1) < 0

    def _begin_fade(self, ms: float) -> None:
        key = self._current_frame_key() if getattr(self, "_action_frames", None) else None
        if key is None:
            return
        self._fade_from = key
        self._fade_started = time.monotonic()
        self._fade_ms = ms

    def _fade_left(self) -> float:
        start = getattr(self, "_fade_started", None)
        if start is None or getattr(self, "_fade_from", None) is None:
            return 0.0
        done = (time.monotonic() - start) * 1000.0 / max(1.0, self._fade_ms)
        if done >= 1.0:
            self._fade_from = None
            return 0.0
        return 1.0 - done

    def _paint_sprite(self, painter: QPainter, tilt: float = 0.0, offset_y: int = 0) -> None:
        frame_file, flipped = self._current_frame_key()
        frame = sprites.pixmap(frame_file, flipped=flipped)
        painter.save()
        if tilt:
            painter.translate(self.width() / 2, self.height() / 2)
            painter.rotate(tilt)
            painter.translate(-self.width() / 2, -self.height() / 2)
        if offset_y:
            painter.translate(0, offset_y)
        painter.drawPixmap(self.rect(), frame)
        left = self._fade_left()
        if left > 0.0 and self._fade_from != (frame_file, flipped):
            painter.setOpacity(left)
            painter.drawPixmap(self.rect(), sprites.pixmap(*self._fade_from))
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
        if self._weather_condition == "sunny":
            self._draw_sunglasses(painter)
        elif self._weather_condition == "rain":
            self._draw_umbrella(painter)
        if self._playing_dead():
            self._draw_x_eyes(painter)
        if self._action in ("phone", "check_phone"):
            self._draw_phone(painter)
        elif self._action in ("ball", "play_ball"):
            self._draw_ball(painter)
        if self._celebrating():
            self._draw_confetti(painter)
        elif (
            (getattr(self, "_voice_live", False) or (self.status == "idle" and self._action in _MOOD_CLIP_ACTIONS))
            and not self._playing_dead()
        ):
            self._draw_mood_mouth(painter)

    def _draw_hat(self, painter: QPainter) -> None:
        w, h = self.width(), self.height()
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(60, 40, 120)))
        face = sprites.face_layout()
        cx, top = w * 0.5, h * face.head_top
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
        face = sprites.face_layout()
        cx, cy = w * 0.5, h * face.neck_y
        size = w * 0.12 * face.feature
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
        cx, top = w * 0.5, h * sprites.face_layout().head_top - h * 0.05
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
        face = sprites.face_layout()
        cx, cy = w * 0.5, h * face.eye_y
        lens_w, lens_h = w * 0.16 * face.feature, h * 0.09 * face.feature
        gap = w * 0.04 * face.feature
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
        cx, top = w * 0.78, max(0.0, h * sprites.face_layout().head_top - h * 0.06)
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
        face = sprites.face_layout()
        talking = getattr(self, "_mouth_open", False)
        if not talking and not face.mood_mouth:
            return
        mood = getattr(self, "_performance_mood", None) or self.mood
        mouth = "o" if talking else FACE_MOUTH.get(mood, "neutral")
        if mouth == "neutral":
            return
        w, h = self.width(), self.height()
        ink = QColor(*face.mouth_rgb)
        mouth_y_frac = face.sit_mouth_y if self._action == "sitting" else face.mouth_y
        cx, cy = w * 0.5, h * mouth_y_frac
        mw, mh = w * 0.14 * face.feature, h * 0.07 * face.feature
        painter.save()
        if mouth == "smile":
            painter.setPen(QPen(ink, max(1, int(w * 0.02))))
            painter.setBrush(Qt.NoBrush)
            painter.drawArc(int(cx - mw / 2), int(cy - mh / 2), int(mw), int(mh), 200 * 16, 140 * 16)
        elif mouth == "frown":
            painter.setPen(QPen(ink, max(1, int(w * 0.02))))
            painter.setBrush(Qt.NoBrush)
            painter.drawArc(int(cx - mw / 2), int(cy - mh / 2), int(mw), int(mh), 20 * 16, 140 * 16)
        elif mouth == "o":
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(ink))
            if talking:
                level = min(max(float(getattr(self, "_mouth_level", 1.0) or 0.0), 0.0), 1.0)
                dw = w * (0.04 + 0.025 * level) * face.feature
                dh = w * (0.025 + 0.045 * level) * face.feature
            else:
                dw = dh = w * 0.05 * face.feature
            painter.drawEllipse(int(cx - dw / 2), int(cy - dh / 2), int(dw), int(dh))
        painter.restore()

    def _prop_x(self, frac: float) -> float:
        return self.width() * (frac if self._facing >= 0 else 1.0 - frac)

    def _draw_phone(self, painter: QPainter) -> None:
        w, h = self.width(), self.height()
        face = sprites.face_layout()
        pw, ph = w * 0.11, h * 0.13
        cx, cy = self._prop_x(face.hold_x), h * face.hold_y
        painter.save()
        painter.setPen(QPen(QColor(255, 255, 255), max(1, int(w * 0.012))))
        painter.setBrush(QBrush(QColor(35, 35, 45)))
        painter.drawRoundedRect(int(cx - pw / 2), int(cy - ph / 2), int(pw), int(ph), 3, 3)
        glow = 150 + int(60 * math.sin(self._phase * 2.0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(120, 190, 255, glow)))
        inset = pw * 0.14
        painter.drawRoundedRect(int(cx - pw / 2 + inset), int(cy - ph / 2 + inset * 1.4), int(pw - inset * 2), int(ph - inset * 3), 2, 2)
        painter.restore()

    def _draw_ball(self, painter: QPainter) -> None:
        w, h = self.width(), self.height()
        r = w * 0.075
        cx = self._prop_x(0.80)
        floor = h - r - 2
        cy = floor - abs(math.sin(self._phase * 3.2)) * h * 0.22
        painter.save()
        painter.setPen(QPen(QColor(150, 30, 40), max(1, int(w * 0.012))))
        painter.setBrush(QBrush(QColor(230, 70, 80)))
        painter.drawEllipse(QPointF(cx, cy), r, r)
        painter.setPen(QPen(QColor(255, 255, 255), max(1, int(w * 0.018))))
        painter.setBrush(Qt.NoBrush)
        painter.drawArc(int(cx - r), int(cy - r * 0.35), int(r * 2), int(r * 0.7), 0, 180 * 16)
        painter.restore()

    def _draw_x_eyes(self, painter: QPainter) -> None:
        """Quick Draw's death flourish -- comedic "X_X" eyes drawn the same
        procedural way as the sunglasses/umbrella above, over roughly where
        the sunglasses' lens positions already are so it reads as "over the
        eyes" regardless of which sprite pose is frozen underneath."""
        w, h = self.width(), self.height()
        painter.save()
        painter.setPen(QPen(QColor(20, 20, 20), max(2, int(w * 0.025))))
        face = sprites.face_layout()
        cx, cy = w * 0.5, h * face.eye_y
        gap = w * 0.04 * face.feature
        size = w * 0.07 * face.feature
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
        blink_now = self._blinking or (listening and (self._phase % 3.2) < 0.5)
        face_mood = getattr(self, "_performance_mood", None) or self.mood
        eye_h = 2 if (blink_now or face_mood in FACE_SLEEPY_EYES) else 8

        pupil_offset = 2 * self._facing
        pupil_dy = -2 if thinking else 0
        if not self._is_wandering and state is None:
            window_rect = self._window_gaze_target()
            if window_rect is not None:
                wleft, wtop, wright, wbottom = window_rect
                window_center = self.mapFromGlobal(QPoint(int((wleft + wright) / 2), int((wtop + wbottom) / 2)))
                pupil_offset = max(-2, min(2, (window_center.x() - cx) / 12))
            else:
                cursor = self.mapFromGlobal(QCursor.pos())
                pupil_offset = max(-2, min(2, (cursor.x() - cx) / 12))

        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(20, 20, 20)))
        for side in (-1, 1):
            ex, ey = cx + side * eye_dx, cy + eye_dy
            painter.drawEllipse(int(ex - eye_w / 2), int(ey - eye_h / 2), eye_w, eye_h)
            if eye_h > 3:
                painter.setBrush(QBrush(QColor(255, 255, 255)))
                painter.drawEllipse(int(ex - 1 + pupil_offset), int(ey - 1 + pupil_dy), 2, 2)
                painter.setBrush(QBrush(QColor(20, 20, 20)))

        if thinking:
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
                    level = min(max(float(getattr(self, "_mouth_level", 1.0) or 0.0), 0.0), 1.0)
                    chord_h = 3 + round(5 * level)
                    pen = QPen(QColor(20, 20, 20), 1.5)
                    painter.setPen(pen)
                    painter.drawChord(int(cx - 5), int(cy + 5), 10, chord_h, 180 * 16, 180 * 16)
                elif is_speaking_open and face_mood == "shocked":
                    painter.setPen(Qt.NoPen)
                    painter.drawEllipse(int(cx - 3), int(cy + 5), 6, 7)
                elif is_speaking_open:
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
            accent = QColor(100, 181, 246, 75)
        elif thinking:
            accent = QColor(255, 205, 110, 75)
        else:
            active_mood = getattr(self, "_performance_mood", None) or self.mood
            glow_mood = active_mood if active_mood in _LISTEN_GLOW else _GLOW_ALIAS.get(active_mood, self.mood)
            base = _LISTEN_GLOW.get(glow_mood, _LISTEN_GLOW.get("happy", (255, 158, 196)))
            if hasattr(self, "worker") and hasattr(self.worker, "state") and hasattr(self.worker.state, "needs"):
                base = mood_bias.glow_tint(base, self.worker.state.needs)
            accent = QColor(*base, 70)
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
        if self._avatar_3d is not None and getattr(self._avatar_3d, "scene_ready", True):
            pass
        elif self._use_sprites and self._action_frames:
            if listening:
                self._paint_sprite(painter, tilt=3.0 * self._facing)
            else:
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
        with the live mic level (nikki/perception/audio_level.py) so they dance with
        the person actually speaking."""
        level = self.worker.level_meter.level
        side = 1 if self._facing > 0 else -1
        cx = self.width() / 2 + side * 15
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
        if not self.isVisible():
            self._poll_speech()
            self._director_tick()
            self._publish_music()
            self._publish_presence()
            return
        self._phase += 0.15
        self._step_fall()
        self._step_wander()
        if self._use_sprites:
            self._sync_action()
            self._advance_animation()
        self._poll_speech()
        self._director_tick()
        self._sync_avatar_3d()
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
        if on_done is None and self._action == name and self._action_frames is frames:
            return
        self._begin_fade(_FADE_ACTION_MS)
        self._action = name
        self._action_frames = frames or sprites.IDLE
        self._frame_index = 0
        self._frame_elapsed_ms = 0.0
        self._on_action_done = on_done

    def _frames_for_action(self, name: str) -> list[str]:
        """Resolve a sprite frame list for timed simulation/choreography playback."""
        walk = self._walk_clip()
        mapping = {
            "walk": walk,
            "sim_walk": walk,
            "run": walk,
            "sim_run": walk,
            "dance": sprites.DANCE or walk,
            "sim_dance": sprites.DANCE or walk,
            "stretch": sprites.STRETCH or sprites.IDLE,
            "yawn": sprites.STRETCH or sprites.SLEEPY or sprites.IDLE,
            "wave": sprites.gesture_clip("WAVE") or sprites.IDLE,
            "cheer": sprites.CHEER or sprites.IDLE,
            "celebrate": sprites.CHEER or sprites.IDLE,
            "jump": sprites.CHEER or sprites.IDLE,
            "sim_jump": sprites.CHEER or sprites.IDLE,
            "sit": sprites.SIT[-1:] if sprites.SIT else sprites.IDLE,
            "sitting": sprites.SIT[-1:] if sprites.SIT else sprites.IDLE,
            "sleep": sprites.SLEEPY or sprites.IDLE,
            "sleepy": sprites.SLEEPY or sprites.IDLE,
            "sit_sleep": sprites.SLEEPY or sprites.IDLE,
            "turn": sprites.TURN or sprites.IDLE,
            "turn_left": sprites.TURN or sprites.IDLE,
            "sim_turn_left": sprites.TURN or sprites.IDLE,
            "happy": sprites.HAPPY or sprites.IDLE,
            "thank_you": sprites.gesture_clip("THANK_YOU") or sprites.IDLE,
            "grateful": sprites.gesture_clip("GRATEFUL") or sprites.IDLE,
            "bow": sprites.BOW[-1:] if sprites.BOW else sprites.IDLE,
            "thoughtful": sprites.CURIOUS or sprites.IDLE,
            "curious": sprites.CURIOUS or sprites.IDLE,
            "sad": sprites.gesture_clip("SAD") or sprites.IDLE,
            "apology": sprites.gesture_clip("APOLOGY") or sprites.IDLE,
            "tease": sprites.gesture_clip("TEASE") or sprites.IDLE,
            "grumpy": sprites.GRUMPY or sprites.IDLE,
            "playful": sprites.PLAYFUL or sprites.IDLE,
            "silly": sprites.SILLY or sprites.IDLE,
            "nervous": sprites.NERVOUS or sprites.IDLE,
            "proud": sprites.PROUD or sprites.IDLE,
            "shocked": sprites.SHOCKED or sprites.IDLE,
            "surprised": sprites.SHOCKED or sprites.IDLE,
            "ball": sprites.PLAYFUL or sprites.IDLE,
            "play_ball": sprites.PLAYFUL or sprites.IDLE,
            "phone": sprites.IDLE,
            "check_phone": sprites.IDLE,
            "balance": sprites.PLAYFUL or sprites.IDLE,
            "sim_balance": sprites.PLAYFUL or sprites.IDLE,
            "land": sprites.HAPPY or sprites.IDLE,
            "land_soft": sprites.HAPPY or sprites.IDLE,
            "sim_land_soft": sprites.HAPPY or sprites.IDLE,
            "land_hard": sprites.SHOCKED or sprites.IDLE,
            "sim_land_hard": sprites.SHOCKED or sprites.IDLE,
            "sim_stumble_back": sprites.SHOCKED or sprites.IDLE,
            "sim_stumble_side": sprites.SHOCKED or sprites.IDLE,
            "agree": sprites.BOW or sprites.IDLE,
        }
        return mapping.get(name) or sprites.IDLE

    def _start_sim_action(
        self,
        action: str,
        duration_s: float = 3.0,
        *,
        mood: str | None = None,
        facing: int | None = None,
        caption: str | None = None,
    ) -> None:
        """Hold a physics/simulation or routine beat for `duration_s` without
        the 33ms _sync_action tick immediately overwriting it back to idle."""
        self._sim_action = action
        self._sim_until = time.monotonic() + max(0.25, float(duration_s))
        self._sim_step_caption = caption
        if facing in (-1, 1):
            self._facing = facing
        if mood and mood in moods.MOODS:
            self.mood = mood
        self._set_action(action, self._frames_for_action(action), on_done=None)
        if hasattr(self, "_sync_avatar_3d"):
            self._sync_avatar_3d()

    def _cancel_sim_sequence(self, *, reset_idle: bool = False) -> None:
        """Stop any running simulation action or multi-step routine tour."""
        self._sim_seq_token = getattr(self, "_sim_seq_token", 0) + 1
        self._sim_action = None
        self._sim_until = 0.0
        self._sim_sequence_name = None
        self._sim_step_caption = None
        if reset_idle and hasattr(self, "_set_action"):
            self._set_action("idle", sprites.IDLE)

    def _play_sim_sequence(
        self,
        name: str,
        steps,
        *,
        sleep_after: bool = False,
        on_complete=None,
    ) -> None:
        """Run a multi-step embodied simulation choreography using QTimer."""
        self._cancel_sim_sequence()
        step_list = list(steps)
        if not step_list:
            if sleep_after:
                self._enter_night_sleep()
            if on_complete is not None:
                on_complete()
            return
        token = self._sim_seq_token
        self._sim_sequence_name = name

        def _get(step, key: str, default=None):
            return step.get(key, default) if isinstance(step, dict) else getattr(step, key, default)

        def _run_step(index: int) -> None:
            if getattr(self, "_sim_seq_token", 0) != token:
                return
            if self._drag_offset is not None or self.status not in ("idle", "reacting"):
                self._cancel_sim_sequence()
                return
            if index >= len(step_list):
                self._sim_action = None
                self._sim_until = 0.0
                self._sim_sequence_name = None
                self._sim_step_caption = None
                if sleep_after:
                    self._enter_night_sleep()
                else:
                    self._set_action("idle", sprites.IDLE)
                    if hasattr(self, "_sync_avatar_3d"):
                        self._sync_avatar_3d()
                if on_complete is not None:
                    on_complete()
                return
            step = step_list[index]
            action = str(_get(step, "action", "idle") or "idle")
            dur = float(_get(step, "duration_s", 2.0) or 2.0)
            mood = _get(step, "mood")
            facing = _get(step, "facing")
            caption = _get(step, "caption")
            if sleep_after and action in ("sleep", "sleepy", "sit_sleep"):
                self._night_sleeping = True
            self._start_sim_action(action, dur, mood=mood, facing=facing, caption=caption)
            QTimer.singleShot(max(150, int(dur * 1000)), lambda next_i=index + 1: _run_step(next_i))

        _run_step(0)

    def _enter_night_sleep(self) -> None:
        """Settle into calm night sleep without breaking idle-tier gating."""
        self._is_wandering = False
        self._wander_target = None
        self._sitting = False
        self._following = False
        self._night_sleeping = True
        if "sleepy" in moods.MOODS:
            self.mood = "sleepy"
        if sprites.SLEEPY:
            self._set_action("sleepy", sprites.SLEEPY)
        else:
            self._set_action("sleepy", sprites.IDLE)
        if hasattr(self, "_sync_avatar_3d"):
            self._sync_avatar_3d()

    def _sync_action(self) -> None:
        """Picks which clip should be playing right now, every tick -- except
        while a one-shot (turn/sit_down/stand_up/bow) or timed simulation
        action is mid-playback."""
        if self.status != "idle" or self._drag_offset is not None:
            if getattr(self, "_sim_action", None) is not None:
                self._cancel_sim_sequence()
            if self._drag_offset is not None or self.status in ("listening", "thinking"):
                self._night_sleeping = False
            if (
                self.status in ("listening", "thinking")
                and self._drag_offset is None
                and self._on_action_done is None
            ):
                self._set_action("idle", sprites.IDLE)
            elif self.status == "speaking":
                if self._action in ("walk", "run", "sleepy", "sleep"):
                    self._night_sleeping = False
                    self._set_action("idle", sprites.IDLE)
            return
        if (
            self._action in _ONE_SHOT_BODY_ACTIONS
            and self._on_action_done is not None
        ):
            return
        if getattr(self, "_sim_action", None) is not None:
            if time.monotonic() < getattr(self, "_sim_until", 0.0):
                return
            self._sim_action = None
            self._sim_until = 0.0
            self._sim_step_caption = None
        if self._forced_action is not None:
            if time.monotonic() < self._forced_until:
                self._apply_forced_pose()
                return
            self._cancel_forced_pose()
        if self._playing_dead():
            return
        if getattr(self, "_os_idle_napping", False) and sprites.SLEEPY:
            self._set_action("sleepy", sprites.SLEEPY)
            return
        if getattr(self, "_night_sleeping", False):
            self._set_action("sleepy", sprites.SLEEPY or sprites.IDLE)
            return
        if time.monotonic() < self._dancing_until and not self._is_wandering:
            self._set_action("dance", sprites.DANCE if sprites.DANCE else self._walk_clip())
        elif self._is_wandering:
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

    def _stride_frame_ms(self, duration: float) -> float:
        moved = getattr(self, "_stride_moved_px", 0.0)
        self._stride_moved_px = 0.0
        speed = getattr(self, "_stride_speed", 0.0)
        speed += (moved - speed) * _STRIDE_SMOOTHING
        self._stride_speed = speed
        if speed < 0.3:
            return duration
        stride_px = _STRIDE_PX_PER_FRAME.get(self._action, _STRIDE_WALK_PX_PER_FRAME) * self.width() / sprites.FRAME_SIZE[0]
        low, high = _STRIDE_FRAME_MS
        return max(low, min(high, stride_px / speed * _ANIM_TICK_MS))

    def _advance_animation(self) -> None:
        if not self._action_frames:
            return
        duration = _ACTION_FRAME_MS.get(self._action, 700)
        stride = self._action in _STRIDE_ACTIONS
        if stride:
            duration = self._stride_frame_ms(duration)
        self._frame_elapsed_ms += _ANIM_TICK_MS
        if self._frame_elapsed_ms < duration:
            return
        self._frame_elapsed_ms = min(self._frame_elapsed_ms - duration, duration) if stride else 0.0
        if self._frame_index + 1 < len(self._action_frames):
            if duration >= _FADE_MIN_FRAME_MS:
                self._begin_fade(min(_FADE_FRAME_MS, duration * 0.45))
            self._frame_index += 1
            return
        if self._on_action_done is not None:
            callback = self._on_action_done
            self._on_action_done = None
            callback()
        else:
            self._frame_index = 0
