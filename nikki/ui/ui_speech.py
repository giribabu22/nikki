"""SpeechBubble widget + the Bubble speech/idle-remark behavior (quips,
fidgets, the floating text balloon) -- split out of ui.py verbatim."""
from __future__ import annotations

import random
import threading
import time
from datetime import datetime

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QWidget

from nikki.ai import dialogue_quality, goals, social_awareness
from nikki.avatar import micro_behaviors, performance, sprites
from nikki.companion import activities, jokes
from nikki.core import debug_log
from nikki.interaction import tts
from nikki.avatar.animation_registry import ONE_SHOT_BODY_ACTIONS as _ONE_SHOT_BODY_ACTIONS
from nikki.avatar.animation_registry import ONE_SHOT_GESTURE_ACTIONS as _ONE_SHOT_GESTURE_ACTIONS
from nikki.core.config import AMBIENT_SPEECH_GAP_S
from nikki.ai.moods import QUIPS as _QUIPS

_SPEECH_DISPLAY_MIN_S = 2.0  # floor -- even "Hi!" needs a moment to be readable
_SPEECH_DISPLAY_MAX_S = 12.0  # ceiling -- a very long reply doesn't hold the bubble forever
_SPEECH_DISPLAY_PAD_S = 0.6  # a little extra beyond the raw speaking time so reading isn't a race
_SPEECH_MAX_WIDTH = 220
_SPEECH_PADDING = 10

_QUIP_MS = (480_000, 1_200_000)  # 8-20 min between unprompted remarks
_FIDGET_MS = (12_000, 30_000)  # 12-30s between silent idle "glance" flourishes
_FIDGET_CHANCE = 0.4  # most fidget ticks just reschedule quietly; this one actually plays

# Occasional idle antics -- stretch/yawn/hum -- text + audio only, no new
# art needed. Mixed into the mood-quip pool at ~30% so the pet's idle
# chatter has physical little moments, not just commentary.
_IDLE_ANTICS = [
    "*stretches* Ahh, that's better.",
    "*yawn* ...okay, I'm awake.",
    "*hums a little tune*",
    "la la la~",
    "*cracks my knuckles* Ready when you are.",
]


def _speech_display_seconds(text: str) -> float:
    """How long to keep the speech bubble up: matched to how long tts.say()
    actually takes to speak `text` (tts._SPEECH_RATE words/minute) instead of
    a fixed 4s -- a one-word quip and a full sentence used to get the same
    on-screen time, so short lines lingered and long ones vanished mid-read."""
    words = max(1, len(text.split()))
    spoken_s = words / tts._SPEECH_RATE * 60
    return min(_SPEECH_DISPLAY_MAX_S, max(_SPEECH_DISPLAY_MIN_S, spoken_s + _SPEECH_DISPLAY_PAD_S))


class SpeechBubble(QWidget):
    """A floating text balloon shown above the pet whenever it speaks or
    when the user speaks -- showing both sides of the dialogue so the user
    has clear visual confirmation of what was heard and answered."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._text = ""
        self._speaker = "nikki"
        self._font = QFont()
        self._font.setPointSize(9)
        self._header_font = QFont()
        self._header_font.setPointSize(8)
        self._header_font.setBold(True)
        self.hide()

    def show_text(self, text: str, anchor_global_x: int, anchor_global_y: int, speaker: str = "nikki") -> None:
        self._text = text
        self._speaker = speaker
        metrics = QFontMetrics(self._font)
        bounds = metrics.boundingRect(0, 0, _SPEECH_MAX_WIDTH, 1000, int(Qt.TextWordWrap), text)
        header_height = 14
        self.resize(max(80, bounds.width() + _SPEECH_PADDING * 2), bounds.height() + _SPEECH_PADDING * 2 + header_height)
        self.reposition(anchor_global_x, anchor_global_y)
        self.show()
        self.raise_()
        self.update()

    def reposition(self, anchor_global_x: int, anchor_global_y: int) -> None:
        self.move(anchor_global_x - self.width() // 2, anchor_global_y - self.height() - 12)

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt override)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        is_user = self._speaker == "user"
        if is_user:
            bg_color = QColor(245, 248, 255, 245)
            border_color = QColor(99, 102, 241, 200)
            tag_color = QColor(79, 70, 229)
            text_color = QColor(30, 41, 59)
            speaker_tag = "You"
        else:
            bg_color = QColor(255, 255, 255, 245)
            border_color = QColor(168, 85, 247, 180)
            tag_color = QColor(147, 51, 234)
            text_color = QColor(30, 41, 59)
            speaker_tag = "Nikki"

        painter.setBrush(QBrush(bg_color))
        painter.setPen(QPen(border_color, 1.2))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -2, -2), 9, 9)

        # Header speaker label
        painter.setFont(self._header_font)
        painter.setPen(tag_color)
        painter.drawText(_SPEECH_PADDING, _SPEECH_PADDING + 9, speaker_tag)

        # Body text
        painter.setFont(self._font)
        painter.setPen(text_color)
        text_rect = self.rect().adjusted(_SPEECH_PADDING, _SPEECH_PADDING + 14, -_SPEECH_PADDING, -_SPEECH_PADDING)
        painter.drawText(text_rect, int(Qt.TextWordWrap), self._text)


class SpeechMixin:
    """Bubble mixin: idle remarks (quips/fidgets) and the speech-bubble
    polling loop. Depends on other mixins' state/methods via self (e.g.
    self._set_action from AnimationMixin, self._settle_sitting from
    WanderMixin) -- fine once composed into one Bubble instance."""

    def _pick_varied(self, pool: list[str]) -> str:
        """random.choice(pool), but excludes whatever line was said last
        (when the pool has another option) so a 2-3 line quip pool doesn't
        visibly repeat itself back to back. Character 2.0 Phase 11: also
        prefers lines nikki/dialogue_quality.py's DialogueHistory hasn't
        seen recently (a longer, session-wide window on top of the
        immediate-last-line rule) -- still never goes silent, since
        pick_fresh() falls back to the full pool if every option was said
        recently."""
        if len(pool) > 1 and self._last_quip_text in pool:
            pool = [line for line in pool if line != self._last_quip_text]
        return self.worker.state.dialogue_history.pick_fresh(pool)

    def _maybe_quip(self) -> None:
        # Stay quiet while music plays or the interaction policy says the
        # user is focused/busy (Character 2.0 Phase 8: nikki/
        # social_awareness.py -- meeting/fullscreen/coding, replacing the
        # old fixed ("fullscreen", "coding") tuple with the richer, tested
        # policy) -- the reaction table's "long_listening"/quiet-mode
        # handling covers the occasional remark instead; this is only the
        # ambient chatter.
        if (
            self.worker.context.music_playing
            or not social_awareness.allows_chatter(self._focus_mode, datetime.now().hour)
            or self._playing_dead()
        ):
            self._quip_timer.start(self._next_quip_delay_ms())
            return
        if self.status == "idle" and self._drag_offset is None and self.isVisible():
            # Mostly a mood quip, but occasionally a stretch/yawn/hum moment.
            # Phase 8: the antic branch can also pick a weighted idle
            # activity (reading / light exercise / drawing -- chosen by
            # personality traits and needs), still through the same
            # text+audio flourish mechanism; no new animation code.
            if random.random() < 0.3:
                # Character 2.0 Phase 11: an occasional personal callback
                # (nikki/dialogue_quality.py) built from a known fact
                # (semantic_memory.py, Phase 6) -- "prefer callbacks when
                # memory supports them" -- before falling through to the
                # existing joke/activity/idle-antic sources.
                facts = self.worker.state.semantic_memory.facts()
                callback = dialogue_quality.callback_line(facts) if facts and random.random() < 0.25 else None
                # Funny pets turn some of these moments into an actual joke
                # instead of a stretch/yawn/activity line -- same text+audio
                # flourish, just a different line source.
                if callback:
                    text = callback
                    self.worker.state.dialogue_history.record(text)
                elif random.random() < self._personality.funny_joke_chance():
                    text = jokes.random_joke()
                elif random.random() < 0.6:
                    activity = activities.pick_activity(
                        self._personality.traits(), self.worker.state.needs
                    )
                    text = self._pick_varied(activity["lines"])
                else:
                    text = self._pick_varied(_IDLE_ANTICS)
            else:
                text = self._pick_varied(_QUIPS[self._quip_pool()])
            self._last_quip_text = text
            self._say_ambient(text)
            # Character 2.0 Phase 12 gap-fill: the stretch idle antic gets
            # its own real pose (generated skins only) instead of the
            # generic bow-after-quip flourish every other line gets.
            one_shot_action = "stretch" if text == _IDLE_ANTICS[0] and sprites.STRETCH else "bow"
            one_shot_clip = sprites.STRETCH if one_shot_action == "stretch" else sprites.BOW
            if one_shot_clip and not self._is_wandering and self._action not in _ONE_SHOT_GESTURE_ACTIONS:
                was_sitting = self._sitting

                def _after_one_shot() -> None:
                    if was_sitting:
                        self._settle_sitting()
                    # otherwise leave it to _sync_action, which picks idle/sleepy next tick

                self._sitting = False  # bow/stretch use the standing pose regardless of prior state
                self._set_action(one_shot_action, one_shot_clip, on_done=_after_one_shot)
        self._quip_timer.start(self._next_quip_delay_ms())

    def _next_quip_delay_ms(self) -> int:
        """A fresh random delay before the next unprompted remark, scaled
        by the Talkative trait -- down to half the wait at max Talkative --
        by the current interaction-policy tier (Character 2.0 Phase 8):
        shorter while the user's idle/away (more active when available),
        longer while they're focused on something (quieter when busy) --
        and by the user's own speech-frequency preference (Character 2.0
        Phase 13, user_controls.py -- a Quiet-preset pet waits longer, a
        Very-Social one shorter, regardless of everything else)."""
        base = random.randint(*_QUIP_MS) * self._personality.talkative_quip_interval_factor()
        category = social_awareness.classify_activity(self._focus_mode, datetime.now().hour)
        base *= social_awareness.quip_interval_multiplier(category)
        base *= self.worker.state.user_controls.quip_interval_factor()
        return int(base)

    def _maybe_fidget(self) -> None:
        """A brief idle flourish on a 12-30s timer -- "aliveness" between the
        much longer quip/wander timers, without any new art or speech. Most
        ticks are silent (_FIDGET_CHANCE) so it reads as an occasional tic,
        not a twitch. Character 2.0 Phase 7: which flourish plays is now a
        mood/personality-weighted pick among a small registry (nikki/
        micro_behaviors.py) instead of always the same "turn" glance --
        still zero new art, just varied selection among existing
        mechanisms (the turn clip, the same bounce/hop reactions.py's
        click/petted entries use)."""
        self._fidget_timer.start(random.randint(*_FIDGET_MS))
        if (
            self.status != "idle"
            or self._drag_offset is not None
            or not self.isVisible()
            or self._is_wandering
            or self._sitting
            or not sprites.TURN
            or self._action in _ONE_SHOT_GESTURE_ACTIONS
            or not social_awareness.allows_chatter(self._focus_mode, datetime.now().hour)
            or self._playing_dead()
            or time.monotonic() < self._dancing_until
        ):
            return
        # Character 2.0 Phase 13: the user's own interaction-frequency
        # preference further scales how often a fidget tick actually does
        # something, clamped so it can never exceed a sure thing.
        fidget_chance = min(1.0, _FIDGET_CHANCE * self.worker.state.user_controls.fidget_chance_factor())
        if random.random() >= fidget_chance:
            return
        now = time.monotonic()
        picked = micro_behaviors.pick_micro_behavior(
            self.mood, self._personality.traits(), self._last_micro_behavior, now
        )
        if picked is None:
            return
        self._last_micro_behavior[picked.name] = now
        if picked.name == micro_behaviors.HOP:
            self._bounce_start = now
        elif picked.name == micro_behaviors.LOOK_AROUND:
            self._set_action("turn", sprites.TURN, on_done=lambda: self._set_action("turn", sprites.TURN, on_done=lambda: None))
        else:  # GLANCE
            self._set_action("turn", sprites.TURN, on_done=lambda: None)

    # -- Speech bubble / cursor-proximity reaction ---------------------------

    def _poll_speech(self) -> None:
        """Anything Nikki says, from anywhere in the app, shows up here.
        Nikki performance sync: when tts.py has a real performance timeline
        for the current line (nikki/performance.py -- built right after
        audio generation finishes, from the actual measured duration), the
        bubble reveals text progressively in step with real playback
        instead of showing the full line all at once. Falls back to the
        old full-text/estimated-hold behavior (tts.last_said) for the
        narrow window before a performance becomes available -- e.g. the
        first tick or two after say() is called, while generation is still
        running.

        Nikki Performance Controller: the ONE timeline object is also what
        drives the body -- when a new performance carries a body action
        (the emotion's choice from performance.py's matrix), it plays as
        the audio starts, and while the line is live the fallback drawn
        face wears the performance's emotion instead of the persistent
        mood, so text + voice + face + body all answer to the same clock."""
        perf = tts.current_performance
        started = tts.playback_started_at
        # The body and mouth follow the voice: live only while audio plays.
        self._voice_live = perf is not None and started is not None
        self._mouth_open = self._voice_live and performance.mouth_open(perf, time.monotonic() - started)
        if perf is not None and started is None:
            # Playback for the current line finished (or was cut off by
            # stop_speaking) -- the performance's transient emotion is no
            # longer live, so the drawn face falls back to the persistent
            # mood.
            self._performance_mood = None
        if perf is not None and started is not None:
            if perf is not self._active_performance:
                self._active_performance = perf
                self._last_shown_speech = perf.text
                hold_s = min(_SPEECH_DISPLAY_MAX_S, max(_SPEECH_DISPLAY_MIN_S, perf.duration_s + _SPEECH_DISPLAY_PAD_S))
                self._speech_hide_timer.start(int(hold_s * 1000))
                if perf.body:
                    self._play_performance_body(perf.body, intensity=perf.intensity or 1.0)
                self._performance_mood = perf.mood
            elapsed = time.monotonic() - started
            self._update_speech_text(performance.revealed_text(perf, elapsed))
            return
        if tts.is_busy() and tts._HAS_OMNIVOICE:
            return
        if tts.last_said and tts.last_said != self._last_shown_speech:
            self._last_shown_speech = tts.last_said
            self._active_performance = None
            self._show_speech(tts.last_said)
        elif self._speech.isVisible():
            self._reposition_speech()

    # -- Nikki Performance Controller: body action for the current line ----

    # body action name -> sprites clip attribute. Every one is a real,
    # existing one-shot clip (generated skins ship all of them; the built-in
    # sheet degrades to no flourish when a clip is missing, guarded per
    # action below). "jump" is special-cased: it's the paint-only happy hop
    # (_bounce_start), which works on every sheet.
    _BODY_CLIP_ATTR = {
        "cheer": "CHEER",
        "wave": "WAVE",
        "sad": "SAD",
        "thank_you": "THANK_YOU",
        "tease": "TEASE",
        "apology": "APOLOGY",
        "stretch": "STRETCH",
        "turn": "TURN",
    }

    def _play_performance_body(self, body: str, intensity: float = 1.0) -> None:
        """Plays the performance's body action as its audio starts -- the
        emotion's chosen flourish (performance.py's matrix), driven by the
        shared timeline instead of a separate timer. The guards mirror the
        other one-shot call sites (ui_reactions.py's sulk/celebrate): never
        yank out of a higher-priority state (listening, a REACTING
        flourish), being held, a walk, a dance, or another gesture already
        mid-play -- a line spoken over any of those just keeps the existing
        pose, exactly as before."""
        if body == "jump":
            self._bounce_start = time.monotonic()
            # The line's intensity scales the hop (see _bounce_offset); a
            # plain click/petted reaction that never went through a
            # performance keeps the default full-strength 1.0.
            self._bounce_intensity = intensity
            return
        if (
            self.status in ("listening", "reacting")
            or self._drag_offset is not None
            or self._is_wandering
            or self._playing_dead()
            or time.monotonic() < self._dancing_until
            or self._action in _ONE_SHOT_BODY_ACTIONS
        ):
            return
        clip = getattr(sprites, self._BODY_CLIP_ATTR[body], None) if body in self._BODY_CLIP_ATTR else None
        if not clip:
            return
        was_sitting = self._sitting
        self._sitting = False  # gesture clips use the standing pose regardless of prior state

        def _after_one_shot() -> None:
            if was_sitting:
                self._settle_sitting()
            # otherwise leave it to _sync_action, which picks the mood base
            # clip next tick

        self._set_action(body, clip, on_done=_after_one_shot)

    def _show_user_speech(self, text: str) -> None:
        """Display what the user said in the SpeechBubble so they immediately see
        Nikki heard and transcribed their input."""
        if not text or not self.isVisible():
            return
        top_left = self.mapToGlobal(QPoint(0, 0))
        self._speech.show_text(text, top_left.x() + self.width() // 2, top_left.y(), speaker="user")
        self._speech_hide_timer.start(4000)

    def _update_speech_text(self, text: str) -> None:
        """Repaints the bubble only when the revealed substring actually
        grew (SpeechBubble.show_text resizes/repositions on every call, so
        calling it every ~33ms tick with an unchanged string would just be
        wasted layout work)."""
        if text == self._speech._text and self._speech.isVisible() and getattr(self._speech, "_speaker", None) == "nikki":
            self._reposition_speech()
            return
        top_left = self.mapToGlobal(QPoint(0, 0))
        self._speech.show_text(text, top_left.x() + self.width() // 2, top_left.y(), speaker="nikki")

    def _show_speech(self, text: str) -> None:
        top_left = self.mapToGlobal(QPoint(0, 0))
        self._speech.show_text(text, top_left.x() + self.width() // 2, top_left.y(), speaker="nikki")
        self._speech_hide_timer.start(int(_speech_display_seconds(text) * 1000))

    def _reposition_speech(self) -> None:
        top_left = self.mapToGlobal(QPoint(0, 0))
        self._speech.reposition(top_left.x() + self.width() // 2, top_left.y())

    def _quip_pool(self) -> str:
        """Which mood's quip pool an idle remark draws from: what she's
        doing (her current goal) wins over the ambient mood, so a napping
        Nikki never pipes up with a playful "let's play!" (M2)."""
        daily_life = getattr(getattr(self.worker, "state", None), "daily_life", None)
        goal = daily_life.current_goal if daily_life is not None else None
        if goal in (goals.REST, goals.NAP):
            return "sleepy"
        if goal == goals.PLAY:
            return "playful"
        if goal in (goals.EXPLORE, goals.OBSERVE, goals.PEEK_AT_WINDOW):
            return "curious"
        return self.mood

    def _say_ambient(self, text: str | None, mood: str | None = None) -> bool:
        """Speaks `text` only if at least AMBIENT_SPEECH_GAP_S has passed
        since the last ambient remark of ANY kind -- the shared gate that
        keeps unrelated flavor events (a proximity greeting, a drag flourish,
        an idle quip, a weather comment...) from queuing up and coming out
        back-to-back just because each one's OWN per-event cooldown happened
        to allow it around the same time. Too soon -> silently skipped, no
        queueing/delaying (a missed "ooh, nice song!" is harmless; this is
        never used for reminders/alerts/briefings, which stay direct
        tts.say calls precisely so they're never silently dropped this way).
        Returns whether it actually spoke, for callers that also drive an
        animation off the same line.

        `mood` (Nikki Performance Controller) overrides the ambient mood
        for this ONE line -- a reaction's own emotion (reactions.py's
        `mood` key), so voice delivery AND the emotion's body action come
        from the same decision instead of the persistent mood. Omitted =
        speak in the persistent mood, exactly as before."""
        if not text:
            return False
        if getattr(getattr(self.worker, "state", None), "meeting", None):
            # M2: no ambient chatter into a meeting (lines that must wait
            # for its end go through the agenda instead).
            debug_log.log("speech", spoke=False, reason="meeting", text=text)
            return False
        now = time.monotonic()
        if now - self._last_ambient_speech_at < AMBIENT_SPEECH_GAP_S:
            debug_log.log("speech", spoke=False, reason="ambient_gap", text=text)
            return False
        self._speak_unprompted(text, mood)
        return True

    def _speak_unprompted(self, text: str, mood: str | None = None, reason: str = "ambient") -> None:
        """Speaks one line Nikki says on her own -- the shared path for
        in-the-moment ambient remarks (_say_ambient, after its gap check)
        and for the agenda's deliveries (ui_agenda.py, which the brain has
        already gated). Restarts the ambient gap either way, so a quip
        never lands right on top of a reminder, and counts the line for
        the HUD's lines-per-hour."""
        self._last_ambient_speech_at = time.monotonic()
        debug_log.log("speech", spoke=True, reason=reason, text=text)
        agenda = getattr(getattr(self.worker, "state", None), "agenda", None)
        if agenda is not None:
            agenda.note_unprompted()
        self.worker.bus.publish("state_changed", status="speaking")

        def _speak_and_return() -> None:
            # Character 2.0 Phase 10 + Performance Controller: one perform()
            # call, one emotion -- voice delivery, body action (rides the
            # shared timeline so it plays as the audio starts, see
            # _play_performance_body for the guards), and intensity, all
            # resolved from the emotion by tts.perform.
            tts.perform(text, mood or self.mood, traits=self._personality.traits())
            # Only revert to idle if nothing higher-priority (e.g. a REACTING
            # flourish that started while this line was still in flight, see
            # ui_reactions.py's celebrate/die/sulk branches) has already
            # taken over -- otherwise this would end that flourish early.
            if self.status == "speaking":
                self.worker.bus.publish("state_changed", status="idle")

        threading.Thread(target=_speak_and_return, daemon=True).start()
