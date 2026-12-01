"""Bubble mixin: wandering/roaming, cursor-relational play (follow/chase/
run_away), window-sitting, quiet-sit mode, and mood drift -- split out of
ui.py verbatim."""
from __future__ import annotations

import math
import random
import time
from datetime import datetime

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QApplication

from nikki.ai import goals, mood_weighting
from nikki.avatar import motion, sprites
from nikki.core import state_machine
from nikki.perception import icon_targets, window_avoid
from nikki.ai.moods import REVERSAL_CHANCE as _REVERSAL_CHANCE, SIT_CHANCE as _SIT_CHANCE, WALK_SPEED_PX as _WALK_SPEED_PX, WANDER_PAUSE_MS as _WANDER_PAUSE_MS

_MARGIN = 30
_WANDER_BAND_HEIGHT = 160  # stay within this band above the screen bottom
_EDGE_ZONE_FRACTION = 0.22  # share of screen width treated as the left/right edge zones
_SIDE_PATROL_CHANCE = 0.35  # chance a wander becomes a vertical patrol along one screen edge
_ICON_PEEK_CHANCE = 0.15  # Phase 12: chance a wander heads for the desktop-icon grid instead
_MONITOR_JUMP_CHANCE = 0.12  # chance a wander heads for an adjacent monitor instead, when one exists
_WINDOW_SIT_CHANCE = 0.12  # chance a wander lands on top of the active window instead (needs app awareness)
_WINDOW_PEEK_CHANCE = 0.10  # chance a wander does a shallow peek over the active window's top edge instead
_WINDOW_SIT_DURATION_S = (120.0, 300.0)  # 2-5 min: much longer than a normal sit -- "keeps you company" while you work
_REVERSAL_MIN_FRACTION = 0.3  # must cover this much of a walk before it can turn around mid-walk
_FOLLOW_CHANCE = 0.22  # per wander: chance to shadow the cursor along the bottom strip
_FOLLOW_DURATION_S = (4.0, 14.0)  # min/max length of a cursor-shadowing session
_FOLLOW_BAND_HEIGHT = 140  # follow the cursor within this band above the screen bottom
# Cursor-relational play: once a "shadow the cursor" wander is rolled, which
# specific behavior it becomes. Weights, not chances -- normalized and
# sampled once per session. Chase/run_away are further scaled by mood/
# personality in _pick_cursor_mode.
_CURSOR_MODE_WEIGHTS = {"follow": 0.55, "chase": 0.25, "run_away": 0.20}
_CHASE_SPEED_MULT = 1.6  # chase closes distance faster than a plain follow
# "Follow me" / "come here": she stays with your cursor until told to stop, or
# until the cursor has been still this long (renewed whenever it moves).
_COMPANION_DURATION_S = 15 * 60.0
_COMPANION_IDLE_S = 5 * 60.0
_COMPANION_RECHECK_MS = 600  # while waiting beside the cursor, how often she checks it moved off
_MOOD_CHANGE_MS = (300_000, 600_000)  # 5-10 min between mood shifts
# A sit is a real sit: she settles in for a while, not a quick blip -- and
# having just got up, she doesn't plop straight back down after the next walk
# (sitting and standing every minute read as a loop, not a person).
_SIT_DURATION_S = (120.0, 300.0)
_SIT_AGAIN_AFTER_S = 240.0
_ACTIVITY_RECHECK_MS = 30_000  # while an activity holds her still, how often to check it's still on
_NEAR_USER_SPREAD = 160  # px either side of the cursor a "stay near you" walk aims for


class WanderMixin:
    # Class-level defaults: bare Bubbles built via __new__ in tests, and every
    # session until the first follow, read these.
    _follow_speed_now = 0.0  # px per tick she is moving at right now (eased, see motion.ramp)
    _follow_side = 0  # -1/+1: which side of the cursor she stands on while following
    _gait = "walk"  # "walk" or "run" while following (motion.gait_for)
    _companion_until = 0.0  # monotonic time "follow me" mode ends; 0 = off
    _companion_cursor: tuple[int, int] | None = None  # where the cursor was when last checked
    _companion_waiting = False  # arrived beside the cursor and holding there

    def _is_idle_tier(self) -> bool:
        """True if the pet is clear to act as IDLE-tier (wander/sit/stand)
        right now -- folds in dragging via state_machine.effective_tier so
        every autonomous-behavior guard here reads the same rule as the
        ambient-reaction guards in ui_reactions.py. See state_machine.py."""
        current = state_machine.effective_tier(self.status, dragging=self._drag_offset is not None)
        return current == state_machine.IDLE

    def _activity_style(self) -> goals.GoalStyle:
        """How the current daily-life goal says she should carry herself
        (goals.STYLES) -- read on every wander decision below."""
        daily_life = getattr(getattr(self.worker, "state", None), "daily_life", None)
        return goals.style_for(daily_life.current_goal if daily_life is not None else None)

    def _adopt_activity_mood(self, goal: str) -> None:
        """A new activity brings its mood (napping is sleepy, playing is
        playful), so face, pace and words match what she's doing. It
        becomes the emotion engine's baseline: a caused reaction (grumpy
        after teasing, proud after a win) stays on top of it until it
        decays, then she settles into the activity's mood."""
        mood = goals.style_for(goal).mood
        if not mood:
            return
        if self._emotion_engine() is None and (mood == self.mood or self.mood in mood_weighting.CAUSED_MOODS):
            return
        self._set_baseline_mood(mood, f"activity:{goal}")

    def _snap_to_corner(self) -> None:
        zones = self._screen_zones()
        target_x = zones["origin_x"] + max(0, (zones["max_x"] - zones["origin_x"]) // 2)
        target_y = zones["origin_y"] + max(0, (zones["max_y"] - zones["origin_y"]) // 2)
        self.move(target_x, target_y)

    def _screen_zones(self, screen=None) -> dict:
        """Total screen size plus the bottom-band and left/right side-edge
        rects the pet is allowed to roam in, computed fresh each call (cheap
        -- a couple of arithmetic ops) so it always reflects the current
        screen/taskbar geometry rather than a value that could go stale if
        the display setup changes mid-session. Centralized here so wandering
        and any future zone-specific behavior (a reaction that only happens
        in a corner, a "play" spot, etc.) read the same numbers instead of
        each recomputing its own copy of this math.

        Uses whichever screen the pet is *currently* on (self.screen()),
        not always the primary one -- a multi-monitor setup can have the
        primary display anywhere in the virtual desktop, and once the pet
        wanders onto a secondary monitor its zones need to reflect that
        monitor's own geometry/origin, not the primary's. origin_x/origin_y
        are that screen's top-left in global (virtual-desktop) coordinates;
        every other x/y value here is already offset by them, adjusted for
        the pet's own size (e.g. max_x is the rightmost x that keeps the
        whole widget on-screen) and in the screen's *available* geometry
        (i.e. taskbar excluded), so they can be used directly as
        move()/randint() bounds without further adjustment. screen_width/
        screen_height stay local (0-based) since some callers (icon target
        selection) work in local coordinates and add the origin themselves.

        `screen` overrides the pet's own screen -- cursor follow/chase pass
        the monitor the cursor is on, so she can cross over to it.
        """
        screen = screen or self.screen() or QApplication.primaryScreen()
        geo = screen.availableGeometry()
        ox, oy = geo.x(), geo.y()
        max_x = ox + max(geo.width() - self.width(), 0)
        max_y = oy + max(geo.height() - self.height(), 0)
        edge_w = min(int(geo.width() * _EDGE_ZONE_FRACTION), max_x - ox)
        band_top = oy + max(geo.height() - _WANDER_BAND_HEIGHT - self.height(), 0)
        follow_band_top = oy + max(geo.height() - _FOLLOW_BAND_HEIGHT - self.height(), 0)

        return {
            "screen": screen,
            "screen_width": geo.width(),
            "screen_height": geo.height(),
            "origin_x": ox,
            "origin_y": oy,
            "max_x": max_x,
            "max_y": max_y,
            "left_zone": (ox, ox + edge_w),
            "right_zone": (max(max_x - edge_w, ox), max_x),
            "bottom_band": (band_top, max_y),
            "follow_band": (follow_band_top, max_y),
            "top_margin": oy + _MARGIN,
        }

    def _adjacent_screens(self, zones: dict) -> list:
        """Other monitors that sit directly left/right of the pet's current
        screen (horizontally adjacent, with overlapping vertical range) --
        the set a wander could plausibly continue onto, for "walk across /
        jump between monitors". Touching within a few px covers monitors
        arranged edge-to-edge even when Windows' scaling introduces small
        rounding gaps in the reported geometry."""
        screen = zones["screen"]
        geo = screen.availableGeometry()
        neighbors = []
        for other in QApplication.screens():
            if other is screen:
                continue
            og = other.availableGeometry()
            vertical_overlap = min(geo.bottom(), og.bottom()) - max(geo.top(), og.top())
            if vertical_overlap <= 0:
                continue
            if abs(og.left() - geo.right()) <= 4 or abs(og.right() - geo.left()) <= 4:
                neighbors.append(other)
        return neighbors

    # -- Wandering ---------------------------------------------------------

    def _start_new_wander(self) -> None:
        if self._playing_dead():
            self._wander_timer.start(2_000)  # Quick Draw death flourish -- check back once it's over
            return
        if self._hop is not None:
            self._wander_timer.start(500)  # mid-hop onto or off a window
            return
        mode = self.worker.context.focus_mode
        if mode == "fullscreen":
            self._wander_timer.start(5_000)  # frozen -- check back once the fullscreen app loses focus
            return
        # You asked her to follow you: that outranks resting, a quiet sit and
        # staying attentive after a chat (but never a fullscreen app, above).
        companion = self._companion_active()
        if mode in ("music", "video") and not companion:
            if not self._sitting_quiet:
                self._enter_quiet_sit_mode(mode)
            self._wander_timer.start(30_000)  # settled (or retrying) -- avoid unnecessary movement
            return
        if not self._is_idle_tier() or self._falling or not self.isVisible():
            self._wander_timer.start(2_000)  # not a good time to start walking, try again soon
            return
        if self._forced_action is not None:
            self._wander_timer.start(2_000)  # holding a menu-forced pose -- check back later
            return
        if self._os_idle_napping:
            self._wander_timer.start(2_000)  # napping from OS-level idle -- check back later
            return
        if self._director is not None and not companion and not self._director.may_wander():
            # Her mode says stay -- e.g. still with you after you talked to
            # her (director.ATTENTIVE) -- so check back shortly.
            self._wander_timer.start(3_000)
            return
        style = self._activity_style()
        if style.stay and not companion:
            # Resting/napping/keeping you company while you focus: stay put
            # (sitting, if the activity sits) until the activity ends.
            if style.sit and sprites.SIT and not self._sitting:
                self._set_action("sit_down", sprites.SIT, on_done=self._settle_sitting)
            self._wander_timer.start(_ACTIVITY_RECHECK_MS)
            return
        if self._sitting and sprites.SIT:
            def _after_stand_up() -> None:
                self._sitting = False
                self._stood_up_at = time.monotonic()
                self._begin_walk_to_new_target()

            self._set_action("stand_up", list(reversed(sprites.SIT)), on_done=_after_stand_up)
        else:
            self._begin_walk_to_new_target()

    def _begin_walk_to_new_target(self) -> None:
        # Re-checked here too: this can run moments later, after a stand-up
        # animation finishes, by which point a tap may have arrived.
        if not self._is_idle_tier() or self._falling or not self.isVisible():
            self._wander_timer.start(2_000)
            return
        # Character 2.0 Phase 3 gap-fill: EXPLORE/OBSERVE goals (nikki/ai/goals.py,
        # via _on_daily_life_tick) set this once to nudge this call toward
        # curiosity-flavored targets instead of a plain wander -- consumed
        # here so it never leaks into the wander cycle after this one.
        goal_bias, self._pending_goal_bias = self._pending_goal_bias, None
        if self._companion_active():
            self._companion_step()  # "follow me": walk to the cursor, or wait beside it
            return
        # The current activity keeps steering every walk while it lasts,
        # not just the first one after it started.
        style = self._activity_style()
        goal_bias = goal_bias or style.roam
        follow_chance = min(1.0, _FOLLOW_CHANCE * style.follow * self._personality.follow_frequency_factor())
        if (
            self._cursor_follow_enabled
            and random.random() < follow_chance
            and self._try_start_follow(forced_mode=style.cursor_mode)
        ):
            return  # this wander is a cursor-shadowing session instead
        zones = self._screen_zones()
        if goal_bias == "near_user":
            # Keeping you company: a spot along the bottom band near
            # wherever you're working, not a random corner.
            band_top, band_bottom = zones["bottom_band"]
            cursor_x = QCursor.pos().x() - self.width() // 2
            lo = max(zones["origin_x"], cursor_x - _NEAR_USER_SPREAD)
            hi = max(lo, min(zones["max_x"], cursor_x + _NEAR_USER_SPREAD))
            x, y = self._free_spot((lo, hi), (band_top, band_bottom))
            self._patrol_facing = None
            self._wander_target = QPoint(x, y)
            self._begin_walk(1 if x >= self.x() else -1)
            return
        left_zone, right_zone = zones["left_zone"], zones["right_zone"]
        # Multi-monitor: sometimes a wander heads onto a horizontally
        # adjacent monitor instead of staying on the current one -- picks a
        # spot in that monitor's own bottom band and walks there like any
        # other target, so crossing the shared edge (or "jumping" across a
        # gap between non-contiguous monitors) reads as one continuous walk.
        neighbors = self._adjacent_screens(zones)
        monitor_jump_chance = _MONITOR_JUMP_CHANCE * (2.0 if goal_bias == "explore" else 1.0)
        if neighbors and random.random() < monitor_jump_chance:
            target_screen = random.choice(neighbors)
            tgeo = target_screen.availableGeometry()
            tox, toy = tgeo.x(), tgeo.y()
            t_max_x = tox + max(tgeo.width() - self.width(), 0)
            t_max_y = toy + max(tgeo.height() - self.height(), 0)
            t_band_top = toy + max(tgeo.height() - _WANDER_BAND_HEIGHT - self.height(), 0)
            x = random.randint(tox, t_max_x) if t_max_x > tox else tox
            y = random.randint(t_band_top, t_max_y) if t_max_y > t_band_top else t_max_y
            if window_avoid.avoid_overlap(x, y, self.width(), self.height()):
                self._peeking_icons = False
                self._patrol_facing = None
                self._wander_target = QPoint(x, y)
                self._begin_walk(1 if x >= self.x() else -1)
                return
        # Window sitting/peeking: reuses the same foreground-window sensor
        # as app-focus reactions (opt-in NIKKI_APP_AWARENESS) -- when a
        # window rect is available, sometimes head there instead of a
        # normal target: land on top and settle in for a while ("sits on
        # the active window"), or just hop up for a shallow peek over the
        # top edge before moving on. Deliberately skips window-overlap
        # avoidance for this target -- landing ON the window is the point.
        window_rect = self.worker.context.current_window_rect if self._window_sit_enabled else None
        if window_rect is not None and self._focus_mode != "coding":
            wleft, wtop, wright, _wbottom = window_rect
            if wright - wleft > self.width():
                observe_mult = 2.0 if goal_bias == "observe" else 1.0
                window_sit_chance = _WINDOW_SIT_CHANCE * observe_mult
                window_peek_chance = _WINDOW_PEEK_CHANCE * observe_mult
                roll = random.random()
                hwnd = getattr(self.worker.context, "current_hwnd", None)
                if roll < window_sit_chance and hwnd:
                    # Attached to THIS window (by handle): she walks to the floor
                    # under it and hops up (ui_perch.py).
                    x_hint = random.randint(wleft, max(wleft, wright - self.width()))
                    if self._try_perch(hwnd, window_rect, x_hint):
                        return
                elif window_sit_chance <= roll < window_sit_chance + window_peek_chance:
                    x = random.randint(wleft, wright - self.width())
                    y = max(0, wtop - self.height() // 2)  # a shallower peek, half-height over the edge
                    self._pending_window_peek = True
                    self._patrol_facing = None
                    self._wander_target = QPoint(x, y)
                    self._begin_walk(1 if x >= self.x() else -1)
                    return
        # Phase 12: sometimes this wander is a desktop-icon peek instead --
        # head for the icon grid region (top-left) and do a little hop on
        # arrival (handled in _finish_wander). Same target-selection shape,
        # new target category; falls back to a normal target if the icon
        # zone is fully blocked.
        icon_peek_chance = _ICON_PEEK_CHANCE * (2.0 if goal_bias == "explore" else 1.0)
        if icon_targets.roll_icon_peek(icon_peek_chance):
            local_x, local_y = icon_targets.pick_icon_spot(
                zones["screen_width"], zones["screen_height"], self.width(), self.height()
            )
            x, y = zones["origin_x"] + local_x, zones["origin_y"] + local_y
            if window_avoid.avoid_overlap(x, y, self.width(), self.height()):
                self._peeking_icons = True
                self._patrol_facing = None
                self._wander_target = QPoint(x, y)
                self._begin_walk(1 if x >= self.x() else -1)
                return
            self._peeking_icons = False
        if random.random() < _SIDE_PATROL_CHANCE:
            # Vertical patrol: hug whichever side edge the pet is already on,
            # so the walk is straight up/down along the screen edge instead of
            # cutting across the middle of the screen. Face that edge -- the
            # left edge faces left, the right edge faces right -- so a purely
            # vertical climb still shows the pet looking toward the edge, and
            # the turn clip plays first if it needs to turn around. If the
            # patrol happens to be horizontal-dominant, just face its walk
            # direction instead so it doesn't turn twice in a row.
            # Clamped to the toolbar band (not top_margin..max_y) -- the
            # patrol no longer climbs up the screen edge past that strip.
            near_left = self.x() < zones["origin_x"] + zones["screen_width"] / 2
            zone = left_zone if near_left else right_zone
            top, bottom = zones["bottom_band"]
            x, y = self._free_spot(zone, (top, bottom))
            if abs(x - self.x()) > abs(y - self.y()):
                new_facing = 1 if x >= self.x() else -1
                self._patrol_facing = None
            else:
                new_facing = -1 if near_left else 1
                self._patrol_facing = new_facing
        else:
            # Bottom-corner shuffle: stay in one of the two edge zones, within
            # the band above the screen bottom -- never the center of the screen.
            band_top, band_bottom = zones["bottom_band"]
            x, y = self._free_spot(random.choice([left_zone, right_zone]), (band_top, band_bottom))
            new_facing = 1 if x >= self.x() else -1
            self._patrol_facing = None
        self._wander_target = QPoint(x, y)
        self._begin_walk(new_facing)

    def _free_spot(self, x_range: tuple[int, int], y_range: tuple[int, int]) -> tuple[int, int]:
        """Pick a wander target inside (x_range, y_range) that doesn't sit on
        top of another app's window (win32gui), retrying a few candidates
        before settling for the last one -- window avoidance is best-effort,
        never something that blocks the pet from moving at all."""
        best: tuple[int, int] | None = None
        for _ in range(6):
            x = random.randint(*x_range)
            y = random.randint(*y_range) if y_range[1] > y_range[0] else y_range[1]
            best = (x, y)
            if window_avoid.avoid_overlap(x, y, self.width(), self.height()):
                return x, y
        return best

    def _begin_walk(self, new_facing: int, allow_reverse: bool = True) -> None:
        """Starts the walk clip toward the current _wander_target, playing
        the brief turn clip first if the facing has to change. allow_reverse
        gates the mid-walk change-of-mind (off while shadowing the cursor,
        so the follow target isn't yanked back to where the walk began)."""

        def _actually_walk() -> None:
            self._facing = new_facing
            self._is_wandering = True
            self._walk_origin = QPoint(self.pos())
            self._reversed = not allow_reverse
            self._reverse_roll = random.random() if allow_reverse else None
            self._turning = False
            if hasattr(self, "_avatar_driver") and self._avatar_driver is not None and self._avatar_driver.model == "michelle":
                self._set_action("walk_start", self._walk_clip(), on_done=lambda: self._set_action("walk", self._walk_clip()))
            else:
                self._set_action("walk", self._walk_clip())

        if new_facing != self._facing:
            if new_facing < 0 and hasattr(self, "_avatar_driver") and self._avatar_driver is not None and self._avatar_driver.model == "michelle":
                self._set_action("turn_left", sprites.TURN, on_done=_actually_walk)
            elif sprites.TURN:
                self._set_action("turn", sprites.TURN, on_done=_actually_walk)
            else:
                _actually_walk()
        else:
            _actually_walk()

    def _pick_cursor_mode(self) -> str:
        """Which cursor-relational behavior a shadowing session becomes.
        Weighted random, nudged by personality (shy pets flee more, curious
        pets chase more) and current mood (sleepy/nervous/grumpy pets are
        less inclined to actively chase or flee)."""
        traits = self._personality.traits()
        weights = dict(_CURSOR_MODE_WEIGHTS)
        weights["run_away"] *= 1.0 + traits.get("shy", 0.0)
        weights["chase"] *= 1.0 + traits.get("curious", 0.0) * 0.5
        if self.mood in ("sleepy", "nervous", "grumpy"):
            weights["chase"] *= 0.3
            weights["run_away"] *= 0.5
        total = sum(weights.values())
        roll = random.random() * total
        upto = 0.0
        for mode, weight in weights.items():
            upto += weight
            if roll <= upto:
                return mode
        return "follow"

    def _try_start_follow(self, forced_mode: str | None = None) -> bool:
        """Starts a short cursor-relational session -- follow, chase, or
        run_away, picked by _pick_cursor_mode (or pinned to forced_mode --
        Character 2.0 Phase 3 gap-fill: PLAY always chases, STAY_NEAR_USER
        always follows, instead of leaving it to the usual weighted roll).
        Returns False (leaving state untouched) when there's nowhere
        meaningful to go -- e.g. the cursor is already right on top of the
        pet for a follow/chase, closer than a single walk step -- and the
        caller picks a normal target instead."""
        self._cursor_mode = forced_mode or self._pick_cursor_mode()
        self._follow_speed_now = 0.0  # she gets going over about half a second
        self._follow_side = 0  # starts on the side she is already on
        self._gait = "walk"
        self._update_follow_target()
        speed = _WALK_SPEED_PX.get(self.mood, 3.0)
        if (
            self._cursor_mode != "run_away"
            and math.hypot(self._wander_target.x() - self.x(), self._wander_target.y() - self.y())
            <= max(speed, motion.ARRIVE_TOL_PX)
        ):
            self._cursor_mode = None
            return False
        self._following = True
        # An ordinary session is a few seconds of shadowing; "follow me" lasts
        # until told to stop (the step loop keeps renewing this).
        session_s = 20.0 if self._companion_active() else random.uniform(*_FOLLOW_DURATION_S)
        self._follow_until = time.monotonic() + session_s
        self._patrol_facing = None
        new_facing = 1 if self._wander_target.x() >= self.x() else -1
        self._begin_walk(new_facing, allow_reverse=False)
        if self._cursor_mode == "run_away":
            self.worker.bus.publish("run_away")
        elif self._cursor_mode == "chase":
            self.worker.bus.publish("chase_start")
        return True

    def _settle_beside_cursor(self) -> None:
        """A chase/follow session that closed the distance to the cursor --
        stop pursuing and settle beside it instead of endlessly re-chasing a
        moving target. A chase catching up is a triumphant "gotcha" (pounce
        bounce + its own line pool, no calm sit-down) rather than the same
        settle every time; a follow closing the gap keeps the original
        casual sit-beside -- same fleeing-vs-pursuing distinction the
        run_away/chase_start lines already draw."""
        caught_a_chase = self._cursor_mode == "chase"
        self._cursor_mode = None
        self.worker.bus.publish("chase_caught" if caught_a_chase else "sit_beside")
        self._finish_follow()
        if caught_a_chase:
            if self._action in ("walk", "run"):
                self._set_action("idle", sprites.IDLE)
            return  # chase_caught's reaction table entry plays the pounce bounce
        if sprites.SIT and self._action not in ("sit_down", "sitting"):
            self._set_action("sit_down", sprites.SIT, on_done=self._settle_sitting)

    def _update_follow_target(self) -> None:
        """Re-points the wander target based on the active cursor mode:
        follow shadows the cursor along the bottom strip within whichever
        edge zone it's currently on; chase pursues it directly along the
        bottom strip (no edge-zone clamp, so it actually closes the gap);
        run_away heads for the far edge of the strip, away from the cursor."""
        cursor = QCursor.pos()
        if self._cursor_mode == "run_away":
            zones = self._screen_zones()  # she flees along the monitor she's on
        else:
            # Follow/chase aim at the monitor the cursor is on, so she walks
            # across to it (the walk itself never clamps to a screen).
            zones = self._screen_zones(QGuiApplication.screenAt(cursor))
        band_top, band_bottom = zones["follow_band"]
        if self._cursor_mode == "run_away":
            fleeing_right = self.x() < cursor.x()
            x = zones["max_x"] if fleeing_right else zones["origin_x"]
            y = max(band_top, min(self.y(), band_bottom))
            self._wander_target = QPoint(x, y)
            return
        # Follow and chase aim for a point beside the cursor, on the side she
        # came from -- not onto it, and not clamped into the screen-edge zones
        # (which kept her away from a cursor in the middle of the screen, so
        # she never arrived). A chase closes to pouncing range; a follow keeps
        # a comfortable stand-off.
        half = self.width() / 2
        standoff = motion.CATCH_PX if self._cursor_mode == "chase" else motion.STANDOFF_PX
        target_cx, self._follow_side = motion.standoff_target(
            cursor.x(), self.x() + half, self._follow_side,
            zones["origin_x"] + half, zones["max_x"] + half, standoff,
        )
        y = max(band_top, min(cursor.y(), band_bottom))
        self._wander_target = QPoint(int(target_cx - half), y)

    def _finish_follow(self) -> None:
        """Follow session over -- settle back into the normal wander cycle."""
        self._following = False
        self._follow_until = 0.0
        self._follow_speed_now = 0.0
        self._gait = "walk"
        self._finish_wander()

    # -- "follow me": stay with the cursor until told to stop ----------------------

    def _on_companion_request(self, mode: str = "", **_ignored) -> None:
        """A voice command about where she goes (published by the intents in
        command_intents.py; runs on the Qt thread via the bus)."""
        if mode == "follow":
            self.start_companion()
        elif mode == "stop":
            self.stop_companion()
        elif mode == "sit_window" and hasattr(self, "perch_on_window"):
            self.perch_on_window()
        elif mode == "get_down" and hasattr(self, "get_down_from_window"):
            self.get_down_from_window()
        elif mode in ("sit", "sit_chair", "sitting"):
            if hasattr(self, "_start_forced_pose"):
                self._start_forced_pose("sit")
        elif mode in ("stand", "stand_up"):
            if hasattr(self, "_cancel_forced_pose"):
                try:
                    self._cancel_forced_pose(say_standing=True)
                except TypeError:
                    self._cancel_forced_pose()
        elif mode in ("phone", "check_phone"):
            if hasattr(self, "_start_forced_pose"):
                self._start_forced_pose("phone")
        elif mode in ("ball", "play_ball"):
            if hasattr(self, "_start_forced_pose"):
                self._start_forced_pose("ball")

    def _companion_active(self) -> bool:
        return time.monotonic() < self._companion_until

    def start_companion(self) -> None:
        """"Follow me" / "come here": she walks to your cursor and keeps
        coming along as it moves, for up to _COMPANION_DURATION_S (renewed
        while the cursor moves; it ends quietly once the cursor has been still
        for _COMPANION_IDLE_S). Stands up from a seat or a window first."""
        now = time.monotonic()
        self._companion_until = now + _COMPANION_DURATION_S
        self._companion_cursor = None
        self._companion_waiting = False
        if self._sitting_on_window:
            self._leave_window_seat()
        self._pending_window_sit = self._pending_window_peek = self._pending_quiet_sit = False
        self._sitting_quiet = False
        self._cancel_forced_pose()
        if self._following and self._cursor_mode == "run_away":
            self._finish_follow()
        self._wander_timer.start(200)  # set off right away

    def stop_companion(self) -> None:
        """"Stop following" / "stay here": ends follow-me mode where she is."""
        was_on = self._companion_until > 0.0
        self._companion_until = 0.0
        self._companion_waiting = False
        if self._following:
            self._finish_follow()
        elif was_on:
            self._wander_timer.start(_COMPANION_RECHECK_MS)

    def _companion_step(self) -> None:
        """One "follow me" decision (the wander timer): walk to the cursor if
        it is clearly away, otherwise keep waiting beside it, facing it. Ends
        the mode once the cursor has been still for _COMPANION_IDLE_S."""
        now = time.monotonic()
        cursor = QCursor.pos()
        here = (cursor.x(), cursor.y())
        if self._companion_cursor is None or here != self._companion_cursor:
            self._companion_cursor = here
            self._companion_until = max(self._companion_until, now + _COMPANION_IDLE_S)
        me_cx = self.x() + self.width() / 2
        if motion.should_move_again(me_cx, cursor.x()) or not self._companion_waiting:
            if self._try_start_follow(forced_mode="follow"):
                self._companion_waiting = False
                return
        # Close enough: wait beside the cursor, turned toward it.
        self._companion_waiting = True
        self._facing = motion.facing_toward(me_cx, cursor.x(), self._facing)
        self._wander_timer.start(_COMPANION_RECHECK_MS)

    def _companion_arrive(self) -> None:
        """Reached her spot beside the cursor in follow-me mode: stop and wait
        there (no sitting down), facing it."""
        self._companion_waiting = True
        cursor = QCursor.pos()
        self._facing = motion.facing_toward(self.x() + self.width() / 2, cursor.x(), self._facing)
        self._cursor_mode = None
        self._finish_follow()

    def _finish_wander(self) -> None:
        self._is_wandering = False
        self._following = False
        self._follow_until = 0.0
        self._patrol_facing = None
        self._turning = False
        self._walk_origin = None
        self._reversed = False
        self._reverse_roll = None
        self._wander_target = None
        if self._director is not None:
            self._director.arrived(time.monotonic())  # first thing on arriving: a look over at you
        if self._action in ("walk", "run", "walk_start"):
            if hasattr(self, "_avatar_driver") and self._avatar_driver is not None and self._avatar_driver.model == "michelle":
                self._set_action("walk_stop", sprites.IDLE, on_done=lambda: self._set_action("idle", sprites.IDLE))
            else:
                self._set_action("idle", sprites.IDLE)
        # Phase 12: arrived at the desktop-icon peek target -- a tiny hop
        # reads as peeking at / hiding behind the icons, reusing the same
        # bounce flourish as the click reaction.
        if self._peeking_icons:
            self._peeking_icons = False
            self._bounce_start = time.monotonic()
        # Arrived at a window-peek target -- same shallow hop as an icon
        # peek, no dedicated animation needed.
        if self._pending_window_peek:
            self._pending_window_peek = False
            self._bounce_start = time.monotonic()
        # Phase 2: personality scales the mood's own knobs -- explorers pause
        # less between walks, lazy pets longer; lazy pets also sit more often.
        style = self._activity_style()
        pause_factor = self._personality.wander_pause_factor() * style.pause
        low, high = _WANDER_PAUSE_MS.get(self.mood, _WANDER_PAUSE_MS["happy"])
        if self._companion_active():
            self._wander_timer.start(_COMPANION_RECHECK_MS)  # "follow me": keep checking where you went
            self._sitting = False
            return
        self._wander_timer.start(random.randint(int(low * pause_factor), int(high * pause_factor)))

        # Arrived at a window-sit target: always sits (not the usual dice
        # roll) and stays anchored to that window (see
        # _reposition_on_window) rather than standing up after the normal
        # short sit duration.
        if self._pending_window_sit:
            self._pending_window_sit = False
            if sprites.SIT and self._hop_onto_window():
                return
        # Arrived at the quiet-sit spot (music/video focus_mode) -- always
        # sits, no dice roll, and stays until focus_mode moves on (see
        # _exit_quiet_sit_mode), not a short timeout.
        if self._pending_quiet_sit:
            self._pending_quiet_sit = False
            if sprites.SIT:
                self._set_action("sit_down", sprites.SIT, on_done=self._settle_quiet_sit)
                return
        base_sit = style.sit if style.sit is not None else _SIT_CHANCE.get(self.mood, 0.2)
        sit_chance = min(1.0, base_sit * self._personality.sit_chance_factor())
        rested_lately = time.monotonic() - self._stood_up_at < _SIT_AGAIN_AFTER_S
        if sprites.SIT and not rested_lately and random.random() < sit_chance:
            self._set_action("sit_down", sprites.SIT, on_done=self._settle_sitting)
        else:
            self._sitting = False

    def _settle_sitting(self) -> None:
        self._sitting = True
        self._sat_down_at = time.monotonic()
        self._set_action("sitting", sprites.SIT[-1:] if sprites.SIT else sprites.IDLE)
        # A sit is a calm pause, not the same thing as the (now 4-10 minute)
        # gap between wanders -- without its own timeout it would otherwise
        # just hold the sitting pose for the entire wander pause. Stands
        # back up into the normal idle/mood pose on its own after a lap
        # around _SIT_DURATION_S, independent of when the next wander fires.
        # Settling back in (after a seated gesture) moves the one stand-up
        # time rather than stacking another timer that would get her up early.
        delay = random.uniform(*_SIT_DURATION_S)
        self._stand_up_at = time.monotonic() + delay
        QTimer.singleShot(int(delay * 1000) + 50, self._maybe_stand_up_from_idle_sit)

    def _settle_quiet_sit(self) -> None:
        self._sitting = True
        self._sitting_quiet = True
        self._sat_down_at = time.monotonic()
        self._stand_up_at = time.monotonic() + 45.0
        self._set_action("sitting", sprites.SIT[-1:] if sprites.SIT else sprites.IDLE)
        # Settle in quietly with a hold buffer -- _exit_quiet_sit_mode respects
        # this minimum sit time so brief audio/video pauses do not cause rapid popups.

    def _enter_quiet_sit_mode(self, reason: str) -> None:
        """Settles into an edge/corner spot and stays -- triggered by music
        actually playing or a recognized video site gaining focus (see
        context.classify_focus). Mirrors the window-sit pattern
        (_pending_window_sit/_sitting_on_window) but a no-op when the pet is
        busy (conversing, already wandering) -- _start_new_wander retries on
        its own next tick, no separate retry timer needed here."""
        self._quiet_sit_reason = reason
        if self._forced_action is not None:
            return  # a menu-forced pose (sit/dance/sleep/bow) is holding -- don't interrupt it to walk to a corner; _cancel_forced_pose re-checks this once the pose ends
        if self._sitting_on_window:
            self._sitting_quiet = True  # already anchored somewhere sensible -- leave it
            return
        if self._sitting:
            self._sitting_quiet = True  # already resting -- treat this spot as the favorite one
            return
        if not self._is_idle_tier() or self._is_wandering:
            return
        zones = self._screen_zones()
        band_top, band_bottom = zones["bottom_band"]
        x, y = self._free_spot(random.choice([zones["left_zone"], zones["right_zone"]]), (band_top, band_bottom))
        self._pending_quiet_sit = True
        self._patrol_facing = None
        self._wander_target = QPoint(x, y)
        self._begin_walk(1 if x >= self.x() else -1)

    def _exit_quiet_sit_mode(self) -> None:
        self._pending_quiet_sit = False
        self._quiet_sit_reason = None
        if self._sitting_quiet:
            self._sitting_quiet = False
            now = time.monotonic()
            sat_time = getattr(self, "_sat_down_at", 0.0)
            if now - sat_time < 30.0:
                # Hold calm posture for at least 30s before standing up to prevent rapid bouncing
                delay_ms = int(max(1.0, 30.0 - (now - sat_time)) * 1000)
                QTimer.singleShot(delay_ms, self._maybe_stand_up_from_idle_sit)
            else:
                self._maybe_stand_up_from_idle_sit()

    def _on_focus_mode_changed(self, old: str, new: str) -> None:
        """Reacts to worker.context.focus_mode changing (see _publish_music,
        which polls it every anim tick): settles into a quiet sit for
        music/video, leaves it once focus moves elsewhere, and wakes back up
        promptly when a fullscreen app/game loses focus (fullscreen itself
        needs no action here -- _start_new_wander freezes on its own while
        that mode holds)."""
        is_quiet = new in ("music", "video")
        if is_quiet:
            if not self._sitting_quiet and not self._pending_quiet_sit:
                self._enter_quiet_sit_mode(new)
            else:
                self._quiet_sit_reason = new
        elif new != "fullscreen" and (self._sitting_quiet or self._pending_quiet_sit):
            self._exit_quiet_sit_mode()
        if old == "fullscreen" and new != "fullscreen":
            self._wander_timer.start(2_000)

    def _maybe_stand_up_from_idle_sit(self) -> None:
        if not self._sitting:
            return  # already stood up some other way (e.g. a wander began)
        if time.monotonic() < self._stand_up_at - 0.5:
            return  # she settled back in since this timer was set; a later one owns the stand-up
        if not self._is_idle_tier():
            QTimer.singleShot(2_000, self._maybe_stand_up_from_idle_sit)  # try again shortly
            return
        if self._activity_style().stay:
            QTimer.singleShot(_ACTIVITY_RECHECK_MS, self._maybe_stand_up_from_idle_sit)  # still resting
            return
        if not sprites.SIT:
            self._sitting = False
            return

        def _done_standing() -> None:
            self._sitting = False
            self._stood_up_at = time.monotonic()

        self._set_action("stand_up", list(reversed(sprites.SIT)), on_done=_done_standing)

    def _step_wander(self) -> None:
        if not self._is_wandering or self._wander_target is None or self._drag_offset is not None:
            return
        if not self._is_idle_tier():
            return  # freeze in place mid-conversation instead of walking off
        if self._turning:
            return  # a mid-walk turn clip is playing; walking resumes when it finishes
        speed = _WALK_SPEED_PX.get(self.mood, 3.0) * self.worker.state.appearance.speed_scale
        if self._following:
            # Cursor-shadowing session: keep re-pointing the target at a spot
            # beside the cursor until the timer runs out, she arrives, or (a
            # "follow me" session) she is told to stop.
            now = time.monotonic()
            if self._companion_active():
                self._follow_until = max(self._follow_until, now + 20.0)
            if now >= self._follow_until:
                self._finish_follow()
                return
            self._update_follow_target()
            if self._cursor_mode in ("chase", "follow", "run_away"):
                half = self.width() / 2
                me_cx = self.x() + half
                target_cx = self._wander_target.x() + half
                if motion.arrived(me_cx, target_cx):
                    if self._cursor_mode == "follow" and self._companion_active():
                        self._companion_arrive()
                    else:
                        self._settle_beside_cursor()
                    return
                # Speed follows the distance still to go: eased as she
                # arrives, hurrying (and breaking into a run) when you are far
                # away, and built up over the first half second instead of
                # starting at full pace.
                remaining = abs(target_cx - me_cx)
                if self._cursor_mode in ("chase", "run_away"):
                    self._gait = "run"
                elif self._cursor_mode == "follow":
                    self._gait = motion.gait_for(remaining, self._gait)
                else:
                    self._gait = "walk"
                gait = self._gait
                wanted = motion.approach_speed(remaining, speed, gait)
                if self._cursor_mode == "chase":
                    wanted *= _CHASE_SPEED_MULT
                self._follow_speed_now = motion.ramp(self._follow_speed_now, wanted)
                speed = max(self._follow_speed_now, 0.6)
                if gait == "run" and getattr(self, "_action", None) != "run":
                    self._action = "run"
                    self._set_action("run", self._walk_clip())
                elif gait == "walk" and getattr(self, "_action", None) == "run":
                    self._action = "walk"
                    self._set_action("walk", self._walk_clip())
        current = self.pos()
        dx = self._wander_target.x() - current.x()
        dy = self._wander_target.y() - current.y()
        distance = math.hypot(dx, dy)
        if distance <= speed:
            self.move(self._wander_target)
            if self._following:
                if self._cursor_mode == "follow" and self._companion_active():
                    self._companion_arrive()
                else:
                    self._finish_follow()  # caught up to the cursor -- chase over
            else:
                self._finish_wander()
            return
        # Sometimes change its mind partway and head back the way it came;
        # flipping the target reverses the walk direction, and the turn clip
        # below plays when the facing needs to change.
        self._maybe_reverse(distance, current)
        dx = self._wander_target.x() - current.x()
        dy = self._wander_target.y() - current.y()
        distance = math.hypot(dx, dy)
        # Desired facing this tick: a side patrol climbing mostly vertically
        # keeps facing the screen edge it's on; anything else follows
        # horizontal-dominant movement, so a mostly-vertical walk keeps the
        # direction chosen at wander start.
        if self._patrol_facing is not None and abs(dy) >= abs(dx):
            desired = self._patrol_facing
        elif abs(dx) >= abs(dy):
            desired = 1 if dx > 0 else -1 if dx < 0 else self._facing
        else:
            desired = self._facing
        if desired != self._facing and sprites.TURN:
            # Reversing direction: play a brief turn clip instead of snapping
            # the sprite around mid-stride, then continue the walk.
            self._turning = True

            def _finish_turn() -> None:
                self._turning = False
                self._facing = desired
                self._set_action("walk", self._walk_clip())

            self._set_action("turn", sprites.TURN, on_done=_finish_turn)
            return
        self._facing = desired
        step_x = speed * dx / distance
        step_y = speed * dy / distance
        move_x = int(round(step_x))
        move_y = int(round(step_y))
        if move_x == 0 and dx != 0:
            move_x = 1 if dx > 0 else -1
        if move_y == 0 and dy != 0:
            move_y = 1 if dy > 0 else -1
        self.move(current.x() + move_x, current.y() + move_y)

    def _maybe_reverse(self, distance: float, current: QPoint) -> None:
        """Occasionally changes its mind partway through a horizontal walk
        and heads back to where it started, so a mid-walk turn-around with
        the turn clip actually happens from time to time. The dice are
        rolled once per walk (see _actually_walk), so the chance below is a
        true per-walk probability rather than a per-tick one."""
        if self._reversed or self._walk_origin is None or self._reverse_roll is None:
            return
        origin = self._walk_origin
        walk_dx = self._wander_target.x() - origin.x()
        walk_dy = self._wander_target.y() - origin.y()
        if abs(walk_dy) > abs(walk_dx):
            return  # mostly-vertical walk -- nothing to turn around for
        covered = math.hypot(current.x() - origin.x(), current.y() - origin.y())
        if covered < distance * _REVERSAL_MIN_FRACTION:
            return  # not far enough along yet to bother turning back
        if covered > 3 * distance:
            return  # nearly arrived -- just finish the walk instead of turning back
        # Phase 2: mischievous pets change their mind mid-walk more often.
        reversal = min(1.0, _REVERSAL_CHANCE.get(self.mood, 0.25) * self._personality.reversal_chance_factor())
        if self._reverse_roll >= reversal:
            return
        self._reversed = True
        self._wander_target = QPoint(origin)

    # -- Mood / blink / idle remarks ----------------------------------------

    def _change_mood(self) -> None:
        # Phase 3: this drift's weight table is assembled from the hour, the
        # needs vector, and any recent sensor events (music, notification,
        # low battery) -- still on the same random 3-7 min timer.
        # An activity's mood holds for as long as the activity does; otherwise
        # drift_mood usually keeps an ordinary mood and never lands on
        # grumpy/nervous/... without a cause.
        # The drift moves the emotion engine's baseline; a live reaction
        # stays on top until it decays, so drift starts from the baseline.
        before = self.mood
        engine = self._emotion_engine()
        current = engine.state.baseline if engine is not None else self.mood
        activity_mood = self._activity_style().mood
        self._set_baseline_mood(
            activity_mood or mood_weighting.drift_mood(
                current,
                datetime.now().hour,
                self.worker.state.needs,
                self.worker.state.recent_events.active(),
                extra_bias=self.worker.state.emotional_events.bias_weights(),
            ),
            "drift",
        )
        # Character 2.0 Phase 12 gap-fill: a grumpy mood resolving shortly
        # after being "teased" gets an implicit apology beat (see
        # ReactionsMixin._maybe_fire_apology, ui_reactions.py).
        self._maybe_fire_apology(before, self.mood)
        self._mood_timer.start(random.randint(*_MOOD_CHANGE_MS))
