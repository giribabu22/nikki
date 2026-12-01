"""Bubble mixin: the Phase 9 declarative reaction dispatcher, sensor-event
publishers (proximity/music/presence), and the assorted bus-event handlers
(app focus, habits, routine transitions, session lock/wake, weather, guard,
break suggestions) -- split out of ui.py verbatim."""
from __future__ import annotations

import math
import random
import threading
import time
from datetime import datetime

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtGui import QCursor

from nikki.ai import character_brain, goals, memory, moods, relationship_memory, routine, social_awareness, threads
from nikki.avatar import performance, reactions, signature_behaviors, sprites
from nikki.companion import daily, music_sense, reminders
from nikki.core import debug_log, guard, speech_arbiter, state_machine
from nikki.interaction import tts
from nikki.avatar.animation_registry import ONE_SHOT_GESTURE_ACTIONS as _ONE_SHOT_GESTURE_ACTIONS
from nikki.ai import context as context_module
from nikki.ai.context import reaction_for
from nikki.mind import triggers as suggestions_module
from nikki.ui.ui_shared import _CELEBRATE_DURATION_S, _COLORS, _make_dot_icon

_DEATH_DURATION_S = 5.0  # Quick Draw: how long the "playing dead" flourish holds before reviving
_SULK_DURATION_S = 2.0  # "ignored" reaction: how long the bow flourish holds the REACTING tier
_APP_REACTION_COOLDOWN_S = 600  # don't react to every alt-tab; focused-app quips are rare
# An app she saw focused within this long isn't new: no remark on the way back.
_APP_NOVELTY_S = 2 * 3600.0
# Said while she peeks at the window you're in, when she knows the app.
_PEEK_LINES = ["Ooh, what's going on in {app}?", "Just peeking at {app}... don't mind me."]
_PROXIMITY_PX = 55  # cursor-to-pet-center distance that counts as "close"
_CURSOR_PLAY_PX = 140  # the area around her where waving the cursor reads as play
# The tone the LLM tags its own reply with is a softer signal than what you
# just did: it colours her mood when nothing stronger is live, but a happy-
# toned "sleep well!" mustn't stomp the sleepiness "good night" caused.
_REPLY_TONE_WEIGHT = 0.8
# Character 2.0 Phase 12 gap-fill (apology): the previously-flagged
# "behavior gap, not just an art gap" (ANIMATION_ART_SPEC.md) -- a grumpy
# stretch that resolves within this window of a "teased" burst reads as an
# implicit "sorry I was short with you" beat.
_APOLOGY_WINDOW_S = 300.0
APOLOGY_LINES = [
    "Sorry I was a bit grumpy there.",
    "My bad for being short with you earlier.",
    "I didn't mean to be grumpy -- sorry about that.",
]
# Reaction animations that play the skin's own one-shot clip: (action name,
# sprites attribute) candidates in preference order. Added for hand play's
# held shapes; the built-in sheet lacks most of these, so each falls back to
# the hop every other reaction uses.
_CLIP_ANIMATIONS = {
    "wave": (("wave", "WAVE"),),
    "happy": (("thank_you", "THANK_YOU"), ("happy", "HAPPY")),
    "bow": (("bow", "BOW"),),
    "stretch": (("stretch", "STRETCH"),),
}
# What animation "random" (hand play's pointing finger) picks from.
_RANDOM_ANIMATIONS = ("jump", "dance", "celebrate", "spin", *_CLIP_ANIMATIONS)


class ReactionsMixin:
    # -- Phase 9: detection-only publishers + one table-driven dispatcher ---

    def _ambient_gate_open(self) -> bool:
        """True if an AMBIENT-tier reaction (proximity/habit/routine/app
        quips etc) is allowed to fire right now -- centralizes what used to
        be a dozen copies of `status != "idle" or dragging` so a future tier
        addition doesn't require re-auditing every call site. See
        state_machine.py for the tier table."""
        current = state_machine.effective_tier(self.status, dragging=self._drag_offset is not None)
        return state_machine.may_enter(current, state_machine.AMBIENT)

    def _publish_proximity(self) -> None:
        """Detects the cursor close to the pet and publishes the event; the
        reaction table (nikki/avatar/reactions.py) owns cooldown and the line."""
        if not self._ambient_gate_open():
            return
        center = self.mapToGlobal(QPoint(self.width() // 2, self.height() // 2))
        cursor = QCursor.pos()
        distance = math.hypot(cursor.x() - center.x(), cursor.y() - center.y())
        if distance < _PROXIMITY_PX:
            self.worker.bus.publish("proximity")
        # Waving the cursor around her (not just passing by) is an
        # invitation to play -- the emotion engine makes her playful and the
        # brain answers with a chase (ui_emotion.py).
        detector = getattr(self, "_cursor_play", None)
        if detector is not None and self._cursor_busy_with_her():
            # Carrying her, watching her fall, or letting go a moment ago:
            # that cursor movement is moving her, not playing with her.
            detector.reset()
        elif detector is not None and detector.feed(
            time.monotonic(), cursor.x(), cursor.y(), distance < _CURSOR_PLAY_PX
        ):
            self.worker.bus.publish("cursor_play")

    def _cursor_busy_with_her(self) -> bool:
        if getattr(self, "_falling", False):
            return True
        return time.monotonic() < getattr(self, "_handled_until", 0.0)

    def _publish_music(self) -> None:
        """Publishes the music event whenever audio is actually playing; the
        table gates the dance/chance/cooldown (never mid-wander or already
        dancing -- see the "music_ok" condition). Also tracks focus_mode
        (music/video/fullscreen/coding/normal) each tick and reacts to it
        changing -- see _on_focus_mode_changed."""
        mode = self.worker.context.focus_mode
        if mode != self._focus_mode:
            old = self._focus_mode
            self._focus_mode = mode
            self._focus_mode_since = time.monotonic()
            self._on_focus_mode_changed(old, mode)
        if not music_sense.available() or not self.worker.context.music_playing:
            return
        self.worker.bus.publish("music")

    def _publish_presence(self) -> None:
        """Publishes on the empty->occupied edge; cooldown and the greeting
        live in the reaction table. EMO-style guard mode: the SAME edge also
        publishes a separate "guard_alert" event when state.guard_mode is on
        -- kept distinct from "presence" so the ordinary greeting still
        fires independently and a guard alert is never silently swallowed
        by the greeting's cooldown/idle gate."""
        present = self.worker.context.presence_present
        if present and not self._presence_was_present:
            self.worker.bus.publish("presence")
            if self.worker.state.guard_mode:
                self.worker.bus.publish("guard_alert")
        self._presence_was_present = present

    def _dispatch_reaction(self, event: str, **payload) -> None:
        """The one reaction dispatcher (Phase 9): consults the declarative
        table for this event, and executes the response -- line, animation,
        and/or action -- when the table says so. Every reaction event on the
        bus routes through here; no per-reaction if/else."""
        now = time.monotonic()
        ctx = {
            "status": self.status,
            "dragging": self._drag_offset is not None,
            "wandering": self._is_wandering,
            "dancing": now < self._dancing_until,
            "last": dict(self._last_reaction),
            "now": now,
            "roll": random.random(),
            "text": payload.get("text"),
        }
        entry = reactions.response_for(event, ctx)
        # proximity/music are published every anim tick (~30/s) while they
        # hold, and nearly always gated out: logging each refusal flushed
        # debug_log's 200-entry ring (the HUD's "why") in under 7 seconds.
        # A refusal is logged once, until the event is next selected.
        refused = self.__dict__.setdefault("_refused_reactions", set())
        if entry is None:
            if event not in refused:
                refused.add(event)
                debug_log.log("reaction", event=event, selected=False)
            return
        refused.discard(event)
        debug_log.log("reaction", event=event, selected=True, animation=entry.get("animation"), action=entry.get("action"))
        self._last_reaction[event] = now
        self._execute_reaction(entry, payload, event=event)

    def _execute_reaction(self, entry: dict, payload: dict, event: str = "reaction") -> None:
        """Runs a table entry: speaks the line (delegating to dynamic LLM intelligence
        via reactions.resolve_reaction_speech or using clean fallback), plays the animation,
        and applies any action (e.g. quiet mode)."""
        text = payload.get("text") or ""
        state = getattr(self.worker, "state", None) if hasattr(self, "worker") else None
        ctx = {
            "status": self.status,
            "dragging": self._drag_offset is not None,
            "wandering": self._is_wandering,
            "dancing": time.monotonic() < self._dancing_until,
            "text": text,
        }
        line, dyn_mood, dyn_body = reactions.resolve_reaction_speech(
            event,
            entry,
            ctx=ctx,
            payload=payload,
            state=state,
        )
        mood = dyn_mood or entry.get("mood") or self.mood
        cause = _reaction_cause(event, text)
        if entry.get("ambient", True):
            if line and hasattr(self, "_queue_ambient_cause"):
                self._queue_ambient_cause(event, cause)
            self._say_ambient(line, mood=entry.get("mood"))
        elif line:
            if hasattr(self, "_speech_arbiter"):
                verdict = self._speech_arbiter().evaluate(
                    speech_arbiter.SpeechRequest(kind="direct_reaction", text=line, source=event, cause=cause),
                    self._speech_signals(),
                )
                reason = verdict.reason
            else:
                reason = cause
            debug_log.log("speech", spoke=True, code="direct_reaction", reason=reason, text=line)
            # A handful of reactions are a DIRECT consequence of something
            # you just did (finishing a game), not idle flavor chatter --
            # entry["ambient"] = False opts them out of the shared
            # ambient-speech gap (same reasoning reminders/guard alerts are
            # exempted for), so playing a couple of games back to back
            # doesn't silently eat the second one's celebrate/troll line.
            # Character 2.0 Phase 10 + Performance Controller: one perform()
            # call, one emotion -- voice, body, and intensity all from the
            # entry's emotion. The entry's own dispatch-time animation
            # (celebrate/jump) still leads; _play_performance_body's guards
            # keep the timeline body from doubling it up.
            threading.Thread(
                target=tts.perform,
                args=(line, mood),
                kwargs={"traits": self._personality.traits()},
                daemon=True,
            ).start()

        now = time.monotonic()
        animation = entry.get("animation")
        if animation == "random":
            # Any animation this skin can actually show -- clip-based ones
            # only when the skin has the clip, so it's never just a hop
            # wearing a different name.
            # "Do a trick": the one she's done least lately (director.py),
            # so asking twice gets two different tricks.
            options = [a for a in _RANDOM_ANIMATIONS if a not in _CLIP_ANIMATIONS or self._reaction_clip(a)]
            animation = self._director.least_recent(options) if self._director is not None else random.choice(options)
        if animation and not self._admit_beat(animation, reactive=True):
            # Every table animation answers an event and is recorded so
            # ambient flourishes give it room -- but seated, a small one is
            # a nod rather than getting up for it (ui_director.py).
            animation = None
        if animation == "dance":
            self._dancing_until = now + 4.0
            # Generated skins have a real dance clip; the built-in sheet
            # falls back to the walk clip sped up, as before.
            self._set_action("dance", sprites.DANCE if sprites.DANCE else self._walk_clip())
        elif animation in ("jump", "surprised"):
            self._bounce_start = now
        elif animation in ("land", "landing"):
            # E4: landing reaction (replacing the little hop in 3D). In 2D, falls back to the bounce.
            self.worker.bus.publish("state_changed", status="reacting")
            if getattr(self, "_avatar_3d", None):
                height = payload.get("height", 0)
                action = "land_hard" if height >= 250 else "land_soft"
                self._set_action(action, sprites.IDLE)
            else:
                self._bounce_start = now
            QTimer.singleShot(int(2.5 * 1000), lambda: self.worker.bus.publish("state_changed", status="idle"))
        elif animation in ("stumble", "slide", "stumble_back", "stumble_side", "balance"):
            # E4: stumble or balance reaction on push, window movement or perturbation
            self.worker.bus.publish("state_changed", status="reacting")
            if getattr(self, "_avatar_3d", None):
                sim_action = payload.get("action") or animation
                self._set_action(sim_action, sprites.IDLE)
            else:
                self._bounce_start = now
            QTimer.singleShot(int(2.5 * 1000), lambda: (
                self._set_action("idle", sprites.IDLE),
                self.worker.bus.publish("state_changed", status="idle"),
            ))
        elif animation == "sulk":
            # EMO-style visible sulk on the "ignored" reaction -- Character
            # 2.0 Phase 12 gap-fill: prefers the real "sad" droop-plus-
            # teardrop clip (generated skins) over the plain bow flourish
            # now that one exists, falling back to bow exactly as before
            # when it doesn't (built-in sheet). Promoted to the REACTING
            # tier (state_machine.py) so a stray cursor-proximity ambient
            # reaction can't cut the flourish off mid-pose; reverts to idle
            # on its own short timer.
            self.worker.bus.publish("state_changed", status="reacting")
            sulk_clip = sprites.SAD if sprites.SAD else sprites.BOW
            sulk_action = "sad" if sprites.SAD else "bow"
            if sulk_clip and not self._is_wandering and self._action not in _ONE_SHOT_GESTURE_ACTIONS:
                self._set_action(sulk_action, sulk_clip)
            QTimer.singleShot(int(_SULK_DURATION_S * 1000), lambda: self.worker.bus.publish("state_changed", status="idle"))
        elif animation == "celebrate":
            # game_win: the usual happy-hop bounce plus a confetti burst
            # overlay (see _draw_confetti), and on generated skins a real
            # arms-up cheer clip (one-shot, then back to idle -- same chain
            # pattern as the sulk flourish, same guards). REACTING tier for
            # the same reason as sulk above -- a celebration shouldn't get
            # trampled by routine ambient chatter.
            self.worker.bus.publish("state_changed", status="reacting")
            self._bounce_start = now
            self._celebrating_until = now + _CELEBRATE_DURATION_S
            if sprites.CHEER and not self._is_wandering and self._action not in ("turn", "sit_down", "stand_up", "bow"):
                self._set_action("cheer", sprites.CHEER, on_done=lambda: self._set_action("idle", sprites.IDLE))
            QTimer.singleShot(int(_CELEBRATE_DURATION_S * 1000), lambda: self.worker.bus.publish("state_changed", status="idle"))
        elif animation == "die":
            # Camera-based Quick Draw landed a shot -- cancel any wander in
            # progress, freeze on the sit pose (paintEvent tilts it 90° and
            # draws X eyes while _playing_dead(), see there), and come back
            # to life on a timer. REACTING tier for the same reason as
            # celebrate/sulk above; _revive_from_death publishes idle.
            self.worker.bus.publish("state_changed", status="reacting")
            self._is_wandering = False
            self._wander_target = None
            self._patrol_facing = None
            self._sitting = False
            self._dying_until = now + _DEATH_DURATION_S
            self._set_action("sitting", sprites.SIT[-1:] if sprites.SIT else sprites.IDLE)
            QTimer.singleShot(int(_DEATH_DURATION_S * 1000), self._revive_from_death)
        elif animation in _CLIP_ANIMATIONS:
            # The skin's own one-shot clip, then back to idle -- same guards
            # as the cheer clip above.
            clip = self._reaction_clip(animation)
            if clip and not self._is_wandering and self._action not in _ONE_SHOT_GESTURE_ACTIONS:
                self._set_action(clip[0], clip[1], on_done=lambda: self._set_action("idle", sprites.IDLE))
            else:
                self._bounce_start = now
        elif animation == "spin":
            if sprites.TURN and not self._is_wandering and self._action not in _ONE_SHOT_GESTURE_ACTIONS:

                def _spun() -> None:
                    self._facing = -self._facing
                    self._set_action("idle", sprites.IDLE)

                self._set_action("turn", sprites.TURN, on_done=_spun)
            else:
                self._bounce_start = now
        if entry.get("action") == "quiet_mode":
            state = self.worker.state
            if not state.muted:
                state.muted = True
                state.muted_by_meeting = True  # ui_agenda._on_meeting_ended switches it back off

    def _reaction_clip(self, animation: str) -> tuple[str, list[str]] | None:
        """(action name, frames) for a _CLIP_ANIMATIONS entry, or None if
        the current skin has none of its clips. Read at call time since
        sprites.set_skin() swaps the module-level lists."""
        for action, attr in _CLIP_ANIMATIONS.get(animation, ()):
            frames = getattr(sprites, attr, None)
            if frames:
                return action, frames
        return None

    def _revive_from_death(self) -> None:
        """Ends the Quick Draw death flourish -- a random REVIVE_LINES line
        plus the same happy-hop bounce jump/surprised already use, so
        "waking back up" needs zero new animation code."""
        self._dying_until = 0.0
        # Nikki Performance Controller: the revive line is a happy
        # reawakening -- one happy performance (voice + hop riding the
        # shared timeline, same as the bounce below), not the ambient mood
        # that happened to be set when the shot landed.
        threading.Thread(
            target=tts.perform, args=(random.choice(reactions.REVIVE_LINES), "happy"), daemon=True
        ).start()
        self._bounce_start = time.monotonic()
        self.worker.bus.publish("state_changed", status="idle")

    def _on_daily_life_tick(self, **_ignored) -> None:
        """Character 2.0 Phase 3: re-evaluates the current autonomous goal
        (nikki/ai/goals.py, via NikkiState.daily_life) on the same 60s tick
        everything else uses -- no new timer. Every goal now gets one
        concrete, low-risk consequence by reusing existing, already-tested
        behavior under the exact guard _on_long_session already uses for
        the same "walk over" move: GET_ATTENTION (approach the cursor),
        DANCE (the same flourish the music reaction plays), PEEK_AT_WINDOW
        (Character 2.0 Phase 9: an occasional curiosity line via
        nikki/avatar/signature_behaviors.py, no wander-system changes), REST (sits
        in place -- the same sit_down/_settle_sitting the wander system
        already uses on its own dice roll), NAP (the same sleepy pose
        _on_idle_state plays for an OS-idle nap), PLAY/STAY_NEAR_USER (pin
        _try_start_follow's usual weighted roll to chase/follow instead of
        leaving it to chance), and EXPLORE/OBSERVE (nudge the very next
        wander target toward curiosity-flavored picks -- monitor jump/icon
        peek, or window peek/sit -- via WanderMixin._pending_goal_bias,
        consumed by _begin_walk_to_new_target). WANDER stays signal-only:
        it's the fallback goal the passive wander cycle already runs by
        default, so there's nothing new to add."""
        needs_v = self.worker.state.needs.snapshot()
        deep_focus = getattr(getattr(self.worker.state, "situation", None), "focus_state", None) == "deep"
        current_app = getattr(self.worker.context, "current_app", None)
        signals = goals.GoalSignals(
            hour=datetime.now().hour,
            mood=self.mood,
            energy=needs_v["energy"],
            sleepiness=needs_v["sleepiness"],
            curiosity=needs_v["curiosity"],
            playfulness=needs_v["playfulness"],
            focus_mode=self.worker.context.focus_mode,
            affection_level=self.worker.state.affection.level,
            idle_ticks=self.worker.state.needs.idle_ticks,
            status=self.status,
            dragging=self._drag_offset is not None,
            focus_minutes=(time.monotonic() - getattr(self, "_focus_mode_since", time.monotonic())) / 60.0,
            deep_focus=deep_focus,
            working=deep_focus or context_module.is_coding_app(current_app),
        )
        new_goal = self.worker.state.daily_life.check(
            signals, duration_factor=self.worker.state.user_controls.autonomous_duration_factor()
        )
        if new_goal is None:
            return
        self._adopt_activity_mood(new_goal)
        if not (self.status == "idle" and self._drag_offset is None and not self._is_wandering and not self._falling):
            return
        if new_goal == goals.GET_ATTENTION:
            self._try_start_follow()
        elif new_goal == goals.DANCE:
            if not self._sitting and self._admit_beat("dance", reactive=False):
                now = time.monotonic()
                self._dancing_until = now + 4.0
                self._set_action("dance", sprites.DANCE if sprites.DANCE else self._walk_clip())
            elif self._sitting:
                self._seated_nod()
        elif new_goal == goals.PEEK_AT_WINDOW and self._chatter_allowed():
            # Character 2.0 Phase 9: the one signature-behavior "curiosity"
            # call site -- PEEK_AT_WINDOW was signal-only since Phase 3;
            # this doesn't touch the wander system, just occasionally says
            # a curiosity line (nikki/avatar/signature_behaviors.py) on the goal.
            line = signature_behaviors.maybe_signature_line("curiosity", self._personality.traits())
            # She's peeking at the focused window: when she knows the app,
            # say so, so the line is about something you can see.
            app_name = context_module.display_name(getattr(self.worker.context, "current_app", None))
            if line and app_name:
                line = random.choice(_PEEK_LINES).format(app=app_name)
            if line:
                if hasattr(self, "_queue_ambient_cause"):
                    self._queue_ambient_cause("curiosity", "I said that out of curiosity while exploring your screen.")
                self._say_ambient(line)
        elif new_goal in (goals.REST, goals.SUPPORT_FOCUS):
            # SUPPORT_FOCUS (M2): you're heads-down, so she settles down too.
            if sprites.SIT and not self._sitting:
                self._set_action("sit_down", sprites.SIT, on_done=self._settle_sitting)
        elif new_goal == goals.NAP:
            if sprites.SLEEPY:
                self._set_action("sleepy", sprites.SLEEPY)
        elif new_goal == goals.PLAY and self._cursor_follow_enabled:
            self._try_start_follow(forced_mode="chase")
        elif new_goal == goals.STAY_NEAR_USER and self._cursor_follow_enabled:
            self._try_start_follow(forced_mode="follow")
        elif new_goal == goals.EXPLORE:
            self._pending_goal_bias = "explore"
            self._start_new_wander()
        elif new_goal == goals.OBSERVE:
            self._pending_goal_bias = "observe"
            self._start_new_wander()

    def _on_milestone_reached(self, milestone: str | None = None, **_ignored) -> None:
        """Character 2.0 Phase 5: a relationship milestone (nikki/
        relationship_memory.py) was reached for the first time ever -- a
        rare, one-shot celebratory line, proposed to the agenda (M2): a
        milestone landing mid-conversation or while you're away waits
        there (for up to two days) instead of being dropped --
        RelationshipMemory.mark() guarantees it fires at most once ever."""
        if not milestone:
            return
        line = relationship_memory.milestone_line(milestone)
        if line:
            # M2: proposed rather than spoken -- the agenda holds it through
            # a conversation or an absence instead of the idle gate dropping it.
            self.worker.state.agenda.propose("milestone", line, 0.4, 2 * 86400.0)

    def _on_app_focused(self, app: str | None = None) -> None:
        """Phase 4 (living-companion roadmap): reacts to the focused app
        (opt-in NIKKI_APP_AWARENESS). Daily-help: also checks any
        app-triggered reminders ("remind me when I open vs code to commit")
        regardless of idle/cooldown state -- unlike the commentary below, a
        reminder the user explicitly set up should still fire even
        mid-conversation, not get swallowed by the gate.

        Character 2.0 Phase 4: whether/how to comment now goes through
        character_brain.decide_app_focus -- the pipeline decides intent
        (BehaviorDecision), this method still owns execution (looking up
        the actual line via reactions.reaction_for and speaking it),
        exactly the "Brain decides, existing systems execute" split the
        plan requires."""
        if app:
            for what in self.worker.state.reminders.check_app_trigger(app):
                reminders.propose(self.worker.state, what)
        now = time.monotonic()
        seen = getattr(self, "_app_seen_at", None)
        if seen is None:
            seen = self._app_seen_at = {}
        seen_recently = bool(app) and now - seen.get(app, float("-inf")) < _APP_NOVELTY_S
        if app:
            seen[app] = now
        signals = character_brain.BrainSignals(
            status=self.status,
            dragging=self._drag_offset is not None,
            focus_mode=self.worker.context.focus_mode,
            app=app,
            affection_level=self.worker.state.affection.level,
            curiosity=self.worker.state.needs.get("curiosity"),
            last_reaction_at=self._last_app_reaction,
            cooldown_s=_APP_REACTION_COOLDOWN_S * self._personality.app_reaction_cooldown_factor(),
            now=now,
            roll=random.random(),
            current_goal=self.worker.state.daily_life.current_goal,
            app_seen_recently=seen_recently,
        )
        state = getattr(self.worker, "state", None) if hasattr(self, "worker") else None
        arbiter = self._speech_arbiter() if hasattr(self, "_speech_arbiter") else None
        decision = character_brain.decide_app_focus(
            signals,
            state=state,
            context={"app": app},
            arbiter=arbiter,
        )
        debug_log.log("reaction", event="app_focused", selected=decision is not None, reason=getattr(decision, "reason", ""))
        if decision is None:
            return
        line = decision.speech_text or reaction_for(decision.target, state=state)
        if line is None:
            return
        self._last_app_reaction = now
        if decision.speech_required:
            if hasattr(self, "_queue_ambient_cause"):
                self._queue_ambient_cause("app_focused", f"I commented on {app} because you switched to it while I was curious.")
            if decision.emotion:
                try:
                    self._say_ambient(line, mood=decision.emotion)
                except TypeError:
                    self._say_ambient(line)
            else:
                self._say_ambient(line)

    def _on_habit_detected(self, event: str | None = None, value: str | None = None, hour: int | None = None) -> None:
        """Phase 5: a learned routine recurred (or its usual hour rolled
        around) -- propose its line to the agenda (M2). Phase 6: at Friend
        tier and above the line warms up a notch (see memory.habit_line's
        `friend` flag). Low urgency and short-lived: the brain holds it
        through a conversation or focused work (the interaction policy,
        nikki/ai/social_awareness.py) and lets it expire after ten minutes --
        flavor commentary only matters around when the habit happens."""
        friend = self.worker.state.affection.unlocked_for("friend")
        line = memory.habit_line(event or "", value or "", friend=friend)
        # M2: the agenda's brain applies the same idle/focus backoff, and a
        # habit line only matters around when it happens -- 10 minutes.
        self.worker.state.agenda.propose("habit", line, 0.3, 600.0)

    def _on_routine_transition(self, from_bucket: str | None = None, to_bucket: str | None = None) -> None:
        """Phase 7: the daily routine bucket changed (e.g. night -> morning)
        -- propose a one-line wake/sleep quip to the agenda (M2), with the
        same low urgency and focus backoff as _on_habit_detected."""
        if not to_bucket:
            return
        self.worker.state.agenda.propose("routine", routine.transition_quip(to_bucket), 0.3, 1800.0)

    def _chatter_allowed(self) -> bool:
        """Consult the unified speech arbiter for flavor-chatter eligibility."""
        if hasattr(self, "_speech_arbiter") and hasattr(self, "_speech_signals"):
            return self._speech_arbiter().check(
                speech_arbiter.SpeechRequest(kind="quip", text="(chatter)", source="chatter"),
                self._speech_signals(),
            ).allow
        return social_awareness.allows_chatter(self.worker.context.focus_mode, datetime.now().hour)

    def _on_morning_briefing_due(self) -> None:
        """Daily-help: DailyAnnouncer's once-a-day morning briefing,
        proposed to the agenda so it waits for a moment you can hear it."""
        # M2: proposed, not spoken on the spot -- DailyAnnouncer fires once
        # a day, so a briefing that found Nikki busy used to be lost until
        # tomorrow. It ends by asking "What are we starting with?", which
        # opens when it's actually said (commands.py's _answer_plan_today).
        self.worker.state.agenda.propose(
            "briefing", daily.morning_briefing(self.worker.state), 0.7, 4 * 3600.0,
            thread=(threads.PLAN_TODAY, {"question": "What are we starting with?"}),
        )

    def _on_evening_recap_due(self) -> None:
        """Daily-help: DailyAnnouncer's once-a-day end-of-day recap,
        proposed to the agenda like the briefing."""
        self.worker.state.agenda.propose("recap", daily.evening_recap(self.worker.state), 0.65, 3 * 3600.0)

    def _on_long_session(self, hours: float | None = None) -> None:
        """EMO-style: it's been a long time since you last unlocked the
        laptop (session_watch's last unlock, including one Windows saw
        while Nikki was closed). Proposed at
        "important" urgency (M2), so it skips the chatter gap and interrupts
        ordinary work, but still waits out a conversation, a meeting or a
        fullscreen game. Delivered with the "approach" gesture: she walks to
        the cursor (the existing cursor-follow behavior) to physically get
        attention, same spirit as EMO coming over."""
        hours_i = int(hours or 0)
        # M2: still walks over (the delivery's "approach" gesture), but waits
        # out a meeting or fullscreen game; "Maybe take a break?" is a real
        # question -- a yes takes the break.
        suggestions_module.propose_logged(
            self.worker.state, "long_session", f"Hey, it's been {hours_i}+ hours since you unlocked the laptop. Maybe take a break?",
            0.6, 3600.0, f"the laptop was unlocked {hours_i}+ hours ago", threads.BREAK_OFFER, gesture="approach",
        )

    def _on_session_locked(self, locked: bool = False, **_ignored) -> None:
        """PC screen lock/unlock (session_watch.py, polling-based on the
        foreground process). Only unlocking gets a reaction -- "runs to
        greet you when you unlock" -- locking doesn't need a visible
        response from a pet that's still sitting right there."""
        if not locked:
            self.worker.bus.publish("welcomed_back")

    def _on_session_woke(self, **_ignored) -> None:
        """Woke from sleep (session_watch.py's poll-gap heuristic) -- the
        same greet reaction as an unlock. A real resume is very often also
        a lock-screen unlock moments later; "welcomed_back"'s cooldown
        naturally collapses the two into one greeting instead of firing
        twice for the same "you're back" moment."""
        self.worker.bus.publish("welcomed_back")

    def _on_idle_state(self, idle: bool = False, **_ignored) -> None:
        """OS-level input idle time (session_watch.py's GetLastInputInfo
        poll, NIKKI_IDLE_MINUTES threshold) -- "falls asleep if inactive
        long enough" and "knows when you return". Distinct from the
        camera-based PresenceMonitor (opt-in, answers "is a face in
        frame"): this needs no camera and reacts to keyboard/mouse
        inactivity, which is what "idle" actually means for a desktop pet."""
        if idle:
            self._idle_since = time.monotonic()
            if not self._ambient_gate_open() or self._forced_action is not None:
                return  # don't nap mid-conversation, mid-drag, or over a menu-forced pose
            self._os_idle_napping = True
            self._is_wandering = False
            self._wander_target = None
            self._sitting = False
            if sprites.SLEEPY:
                self._set_action("sleepy", sprites.SLEEPY)
        else:
            if not self._os_idle_napping:
                return
            self._wake_up()  # a stretch first -- never straight from asleep to bouncing
            self.worker.bus.publish("welcomed_back")

    def _on_weather_state(self, condition: str | None = None, **_ignored) -> None:
        """weather_watch.py's classified condition ("rain"/"snow"/"sunny"/
        None) -- just updates the flag _paint_accessories reads; the ambient
        line is a separate table-driven reaction on weather_rain/etc."""
        self._weather_condition = condition
        self.update()

    def _on_guard_alert(self) -> None:
        """EMO-style guard mode: logs the timestamp and announces it --
        deliberately NOT idle-gated (unlike the other reactions), since
        noticing someone while guarding is the one case that should cut
        through whatever else is happening. Character 2.0 Phase 9 gap-fill:
        occasionally prefixes a signature "surprise" line -- the one
        genuinely surprise-shaped moment that didn't already have its own
        tested pool (double_click/window_moved/quick_draw_hit/fell all do,
        which is exactly why "surprise" had no call site until now). Always
        keeps the actual alert text intact rather than replacing it -- this
        is a security-relevant message, not idle flavor chatter."""
        guard.log_alert()
        prefix = signature_behaviors.maybe_signature_line("surprise", self._personality.traits())
        line = f"{prefix} Guard alert -- someone's here!" if prefix else "Guard alert -- someone's here!"
        if hasattr(self, "_speech_arbiter"):
            self._speech_arbiter().evaluate(
                speech_arbiter.SpeechRequest(
                    kind="direct_reaction",
                    text=line,
                    source="guard_alert",
                    cause="I sounded an alert because guard mode detected someone at your desk.",
                ),
                self._speech_signals(),
            )
        threading.Thread(target=tts.say, args=(line,), daemon=True).start()

    def _on_greeted(self, **_ignored) -> None:
        """A tap just opened the mic: a silent happy hop instead of a spoken
        greeting, so the user can start talking immediately."""
        if not self._is_wandering and self._admit_beat("hop", reactive=True):
            self._bounce_start = time.monotonic()
            self._bounce_intensity = 0.6

    def _on_praise(self, **_ignored) -> None:
        """Character 2.0 Phase 12 gap-fill (thank_you): a grateful gesture
        alongside the mood bias emotion_rules.py's "praise" rule already
        applies (commands.py's "good job"/"well done"/"proud of you").
        Idle-gated -- a gesture layered on top of an already-spoken "thank
        you" line, not worth interrupting anything for."""
        if (
            sprites.THANK_YOU
            and self._ambient_gate_open()
            and not self._is_wandering
            and self._action not in _ONE_SHOT_GESTURE_ACTIONS
            and self._admit_beat("thank_you", reactive=True)
        ):
            self._set_action("thank_you", sprites.THANK_YOU)

    def _on_chase_caught(self, **_ignored) -> None:
        """Character 2.0 Phase 12 gap-fill (tease): a mischievous-trait-
        gated chance the pounce that caught the cursor (ui_wander.py's
        _settle_beside_cursor) becomes a playful wink instead of the plain
        gotcha pose -- layered on top of reactions.py's own chase_caught
        entry (the GOTCHA_LINES line + jump bounce still fire from that
        separate subscriber; this only adds the sprite flourish, never
        replaces the reaction table's own response)."""
        mischievous = self._personality.traits().get("mischievous", 0.0)
        if (
            sprites.TEASE
            and random.random() < 0.3 + 0.4 * mischievous
            and self._action not in _ONE_SHOT_GESTURE_ACTIONS
            and self._admit_beat("tease", reactive=True)
        ):
            self._set_action("tease", sprites.TEASE)

    def _on_teased(self, **_ignored) -> None:
        """Tracks when "teased" last fired -- the signal _maybe_fire_apology
        (below) needs to decide whether a grumpy mood resolving shortly
        after counts as "sorry I was short with you." Character 2.0 Phase
        12 gap-fill; no other call site reads this."""
        self._last_teased_at = time.monotonic()

    def _maybe_fire_apology(self, before_mood: str, new_mood: str) -> None:
        """Character 2.0 Phase 12 gap-fill: called by WanderMixin._change_mood
        after each mood-drift tick with the before/after mood. Fires at most
        once per "teased" burst -- the timestamp is cleared immediately on
        firing (or on going stale past _APOLOGY_WINDOW_S) so a later,
        unrelated grumpy->calm transition can't retrigger it."""
        if before_mood != "grumpy" or new_mood == "grumpy" or not self._last_teased_at:
            return
        recent_enough = time.monotonic() - self._last_teased_at < _APOLOGY_WINDOW_S
        self._last_teased_at = 0.0
        if not recent_enough or not self._chatter_allowed():
            return
        if (
            sprites.APOLOGY
            and not self._is_wandering
            and self._action not in _ONE_SHOT_GESTURE_ACTIONS
            and self._admit_beat("apology", reactive=True)
        ):
            self._set_action("apology", sprites.APOLOGY)
        if hasattr(self, "_queue_ambient_cause"):
            self._queue_ambient_cause("apology", "I apologized because I had been grumpy after being teased earlier.")
        self._say_ambient(random.choice(APOLOGY_LINES))

    def _on_vision_insight(self, text: str = "", **_ignored) -> None:
        """The opt-in screen monitor noticed something (proactive_vision.py).
        Unprompted, so it goes through the ambient arbiter like any remark:
        quiet in a meeting, fullscreen, focus, or while you type."""
        self._queue_ambient_cause("vision", "I noticed something in the window you're working in")
        self._say_ambient(text, "curious")

    def _on_break_suggested(self, minutes: int | None = None) -> None:
        """Daily-help: a continuous session ran past the configured
        interval -- propose a stretch/water break offer (M2); the agenda
        holds it through a conversation or a meeting."""
        hours = round((minutes or 0) / 60, 1)
        line = f"You've been at this for about {hours} hours. Want to take a quick stretch or water break?"
        # A real question: the next tap's yes/no is the answer
        # (commands.py's _answer_break_offer), asked when it's actually said.
        suggestions_module.propose_logged(
            self.worker.state, "break_offer", line, 0.6, 1200.0,
            f"you have been working for about {hours} hours without a break", threads.BREAK_OFFER,
        )

    def _on_hide_and_seek_start(self, **_ignored) -> None:
        """The pet actually disappears from the desktop for the game's
        duration (see commands.py's _play_hide_and_seek) instead of just
        narrating a made-up hiding spot. Not idle-gated -- the game already
        only starts from a direct command, so the pet is mid-"thinking"/
        "listening" the whole time anyway, never idle. Cancels any wander/
        sit in progress so nothing tries to move it while it's invisible;
        _on_hide_and_seek_end always brings it back regardless of what state
        this left it in."""
        self._is_wandering = False
        self._wander_target = None
        self._patrol_facing = None
        self._sitting = False
        self.setVisible(False)

    def _on_hide_and_seek_end(self, found: bool = False, **_ignored) -> None:
        """Reappears where it was -- games.hide_and_seek's own say_fn already
        spoke the "found you"/"got away" line before this fires, so this is
        visuals only: a found gets the same happy-hop bounce other wins use,
        a clean getaway just calmly reappears."""
        self.setVisible(True)
        self._set_action("idle", sprites.IDLE)
        if found:
            self._bounce_start = time.monotonic()
        self.update()

    def _on_llm_emotion(self, emotion: str | None = None, **_ignored) -> None:
        """An LLM-sourced reply (commands.py's _stream_ai_reply, which
        publishes it before the first sentence) tagged its own emotion --
        nudge mood the same way ui_wander.py's periodic drift does
        (self.mood + worker.state.mood, so moods.py's existing
        BASE_CLIP/GLOW/FACE_MOUTH/WALK_SPEED_PX tables pick it up for free),
        plus the same happy-hop flourish already used elsewhere for a
        handful of high-energy tags. Deliberately not a reactions.py table row
        -- an emotion tag is a continuous mood nudge, not a discrete line-pool
        event.

        With the emotion engine it's a reaction caused by the conversation,
        decaying like any other -- and it can't stomp a stronger live one
        (the reply to "good night" stays sleepy even when tagged happy)."""
        if not emotion or emotion not in moods.MOODS:
            return
        engine = self._emotion_engine()
        if engine is not None:
            landed = engine.express(
                emotion,
                performance.intensity_for(emotion) * _REPLY_TONE_WEIGHT,
                cause="conversation",
                reason=f"her reply felt {emotion}",
            )
            if landed is not None and emotion in ("excited", "shocked", "proud"):
                self._bounce_start = time.monotonic()
            return
        before = self.mood
        self.mood = emotion
        self.worker.state.mood = emotion
        if emotion != before:
            debug_log.log("mood", old=before, new=emotion, reason="llm_emotion")
        if emotion in ("excited", "shocked", "proud"):
            self._bounce_start = time.monotonic()

    def request_quit(self, **_ignored) -> None:
        """Bus handler for "quit_requested" (the voice "exit" command) --
        marshaled to the Qt main thread via quit_requested_signal."""
        if hasattr(self, "quit_requested_signal"):
            self.quit_requested_signal.emit()
        else:
            self._quit_with_farewell()

    def _apply_status(self, status: str) -> None:
        """The single subscriber to the "state_changed" bus event -- now
        also the single priority-enforcement point (see state_machine.py):
        a request to enter a lower-priority status than what's already in
        progress (e.g. a stray "idle" arriving mid-celebration) is silently
        dropped instead of clobbering it."""
        requested_tier = state_machine.STATUS_TIER.get(status, state_machine.IDLE)
        current_tier = state_machine.effective_tier(self.status, dragging=self._drag_offset is not None)
        if not state_machine.may_enter(current_tier, requested_tier):
            debug_log.log("state", old=self.status, requested=status, allowed=False)
            return
        was_thinking = self.status == "thinking"
        debug_log.log("state", old=self.status, new=status, allowed=True)
        self.status = status
        if status == "thinking":
            if hasattr(self, "_on_listening_ended_speech"):
                self._on_listening_ended_speech()
            if hasattr(self, "_show_thinking_speech"):
                self._show_thinking_speech()
        elif status == "listening":
            if hasattr(self, "_on_thinking_ended_speech"):
                self._on_thinking_ended_speech()
            if hasattr(self, "_show_listening_speech"):
                self._show_listening_speech()
        elif status == "idle":
            if hasattr(self, "_on_listening_ended_speech"):
                self._on_listening_ended_speech()
            if was_thinking and hasattr(self, "_on_thinking_ended_speech"):
                self._on_thinking_ended_speech()
            if was_thinking:
                # The AI just finished its turn -- a quick happy hop before the
                # pet settles back into its idle routine.
                self._bounce_start = time.monotonic()
        self.tray.setIcon(_make_dot_icon(_COLORS[status]))
        self.update()


_REACTION_CAUSES = {
    "proximity": "I greeted you because your cursor lingered right over me.",
    "long_listening": "I commented on the music because you had been listening for several songs.",
    "presence": "I greeted you because the camera noticed you sat down.",
    "drag": "I spoke because you picked me up and moved me around.",
    "teased": "I got grumpy because you kept dragging me around.",
    "fell": "I cried out because I dropped back down to the taskbar.",
    "double_click": "I reacted because you double-clicked me.",
    "ignored": "I sulked because it felt like you had been ignoring me for a while.",
    "petted": "I reacted happily because you were petting me.",
    "run_away": "I teased you because I ran away from your cursor.",
    "chase_start": "I spoke up because I started chasing your cursor.",
    "chase_caught": "I cheered because I caught up to your cursor.",
    "sit_beside": "I spoke because I settled down beside your cursor.",
    "welcomed_back": "I welcomed you back because you just unlocked or returned to your PC.",
    "build_success": "I cheered because your build succeeded.",
    "build_failure": "I reacted with disappointment because your build failed.",
    "weather_rain": "I mentioned the weather because it started raining.",
    "weather_snow": "I mentioned the weather because it started snowing.",
    "weather_sunny": "I mentioned the weather because it turned sunny.",
    "quick_draw_hit": "I reacted dramatically because you hit me in Quick Draw.",
    "game_win": "I celebrated because you just won the game.",
    "game_loss": "I teased you because I won that round of the game.",
    "gesture_fist": "I reacted because you held up a fist gesture.",
    "gesture_point": "I reacted because you pointed at something on screen.",
    "hand_play_wave": "I waved back because you waved at me.",
    "hand_play_fist": "I reacted because you gave me a fist bump.",
    "hand_play_thumbs_up": "I thanked you because you gave me a thumbs up.",
    "hand_play_point": "I did a trick because you pointed during hand play.",
}


def _reaction_cause(event: str, payload_text: str = "") -> str:
    if event == "notification":
        return "I read that out because a new desktop notification arrived."
    if event == "download_completed":
        return "I spoke up because a file download just finished."
    if event == "meeting_started":
        name = f" ({speech_arbiter.quote_snippet(payload_text, 40)})" if payload_text else ""
        return f"I let you know I was going quiet because your meeting{name} started."
    return _REACTION_CAUSES.get(event, f"I spoke because a {event.replace('_', ' ')} reaction fired.")
