"""Bubble mixin: sitting on a window's top edge.

Before: she walked in a straight diagonal up to the foreground window's top
edge, followed whichever window was in front (so alt-tabbing teleported her to
a different window, even on another monitor), glued herself on once a second,
used the ground-sit pose on a ledge, and walked diagonally back down.

Now she is attached to ONE window, by handle:
  * she walks along the floor to the spot under it and hops up in an arc;
  * her seat rides the window's top edge smoothly as it is dragged or resized,
    and stays on it when you switch to another window;
  * in 3D her legs dangle over the title bar (Michelle's perch pose: the pet
    window is placed so the seat is on the edge and the legs overlap it);
  * if the window is closed or minimized under her she falls (and is startled);
    if it is maximized, shrunk too narrow, or something covers it, she hops
    down on purpose; "get down" and the stay timer end it the same way.
The geometry (where the seat goes, can she sit here) is motion.py; where
Windows puts a window, in Qt's coordinates, is perception/dpi.py.
"""
from __future__ import annotations

import random
import time

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtGui import QCursor, QGuiApplication

from nikki.avatar import motion, sprites
from nikki.perception import dpi, win32_windows

_FOLLOW_FAST_MS = 50  # while perched: how often her seat is re-anchored to the window
_FOLLOW_IDLE_MS = 1000
_CHECK_EVERY_S = 0.5  # how often the heavier checks (is something covering the window) run
_COVERED_STRIKES = 3  # consecutive covered checks before she hops down
_STAY_S = (120.0, 300.0)  # an autonomous perch lasts this long...
_ASKED_STAY_S = 30 * 60.0  # ...one you asked for, until told (or half an hour)


class PerchMixin:
    # Class-level defaults: bare Bubbles built via __new__ in tests read these.
    _perch_hwnd: int | None = None  # the window she is sitting on, or walking to
    _perch_x_hint = 0.0  # where along it she wants to sit (logical px)
    _perch_offset = 0.0  # px from the window's left edge to her left edge, once seated
    _perch_stay_s = _STAY_S
    _perch_token = 0  # bumped per seat, so an old stay timer can't end a newer one
    _perch_next_check = 0.0
    _perch_strikes = 0
    _hop: dict | None = None  # the hop in progress (see _start_hop), else None
    _hop_timer: QTimer | None = None

    # -- geometry ---------------------------------------------------------------------

    def _perch_dangle(self) -> float:
        fn = getattr(self, "perch_dangle", None)
        return fn() if fn is not None else 0.0

    def _window_geometry_logical(self, hwnd: int):
        """(visible rect in Qt's logical coordinates, geometry), or None once
        the window is gone."""
        geo = win32_windows.window_geometry(hwnd)
        if geo is None:
            return None
        return dpi.rect_to_logical(geo.rect), geo

    def _perch_problem(self, rect, maximized: bool = False) -> str | None:
        """Why she can't sit on this window, as a short spoken reason, or None."""
        center = QPoint(int((rect[0] + rect[2]) / 2), int((rect[1] + rect[3]) / 2))
        screen = QGuiApplication.screenAt(center) or self.screen()
        geo = screen.availableGeometry() if screen is not None else None
        top = geo.y() if geo is not None else 0
        width = geo.width() if geo is not None else 1920
        if maximized or (rect[2] - rect[0] >= width * 0.995 and rect[1] <= top + 2):
            return "That window fills the screen, so there's no edge to sit on."
        if rect[2] - rect[0] <= self.width() * 1.2:
            return "That window's too narrow for me."
        if not motion.can_perch(rect, self.width(), self.height(), self._perch_dangle(), top, width):
            return "There's no room above that window for me."
        return None

    # -- going up --------------------------------------------------------------------

    def perch_on_window(self) -> None:
        """"Sit on my window": the window you were last using."""
        hwnd = self.worker.context.current_hwnd
        info = self._window_geometry_logical(hwnd) if hwnd else None
        if info is None:
            self._say_ambient("I can't see a window to sit on.")
            return
        rect, geo = info
        problem = self._perch_problem(rect, geo.maximized)
        if problem is not None:
            self._say_ambient(problem)
            return
        if self._sitting_on_window and self._perch_hwnd == hwnd:
            self._say_ambient("I'm already up here!")
            return
        cursor = QCursor.pos()
        self._begin_perch(hwnd, rect, x_hint=cursor.x() - self.width() / 2, asked=True)

    def _try_perch(self, hwnd: int, rect, x_hint: float) -> bool:
        """The wander cycle's own choice to sit on the window in front (never
        while you code); False when this window won't do."""
        info = self._window_geometry_logical(hwnd)
        if info is None or self._perch_problem(info[0], info[1].maximized) is not None:
            return False
        self._begin_perch(hwnd, info[0], x_hint, asked=False)
        return True

    def _begin_perch(self, hwnd: int, rect, x_hint: float, asked: bool) -> None:
        """Walk along the floor to the spot under the window; arriving hops
        her up (_finish_wander -> _hop_onto_window)."""
        if self._companion_active():
            self.stop_companion()
        if self._sitting_on_window:
            self._leave_window_seat()
        self._perch_hwnd = hwnd
        self._perch_x_hint = x_hint
        self._perch_stay_s = (_ASKED_STAY_S, _ASKED_STAY_S) if asked else _STAY_S
        self._pending_window_sit = True
        self._patrol_facing = None
        center = QPoint(int((rect[0] + rect[2]) / 2), int((rect[1] + rect[3]) / 2))
        zones = self._screen_zones(QGuiApplication.screenAt(center))
        x = int(motion.clamp(motion.clamp(x_hint, rect[0], rect[2] - self.width()), zones["origin_x"], zones["max_x"]))
        target = QPoint(x, zones["max_y"])

        def _go() -> None:
            self._wander_target = target
            self._begin_walk(1 if x >= self.x() else -1)

        if self._sitting and sprites.SIT:
            def _stood() -> None:
                self._sitting = False
                self._stood_up_at = time.monotonic()
                _go()

            self._set_action("stand_up", list(reversed(sprites.SIT)), on_done=_stood)
        else:
            _go()

    def _hop_onto_window(self) -> bool:
        """Arrived under the window: hop up onto its top edge. False (and the
        plan dropped) when the window is gone or no longer a place to sit."""
        hwnd = self._perch_hwnd
        info = self._window_geometry_logical(hwnd) if hwnd else None
        if info is None or self._perch_problem(info[0], info[1].maximized) is not None:
            self._perch_hwnd = None
            return False
        rect, _geo = info
        x, y = motion.perch_position(rect, self.width(), self.height(), self._perch_dangle(), x_hint=self.x())
        self._perch_offset = x - rect[0]
        self._sitting_on_window = True
        self._start_hop(QPoint(x, y), self._settle_sitting_on_window)
        return True

    def _settle_sitting_on_window(self) -> None:
        """Landed: sit down for the stay (30 minutes if you asked, 2-5 if it
        was her own idea); the seat is then kept on the window's edge by
        _reposition_on_window."""
        if not self._sitting_on_window:
            return  # picked up or sent down mid-hop
        self._sitting = True
        self._set_action("sitting", sprites.SIT[-1:] if sprites.SIT else sprites.IDLE)
        self._perch_strikes = 0
        self._perch_next_check = time.monotonic() + 1.0
        self._set_follow_rate(fast=True)
        self._perch_token += 1
        token = self._perch_token
        stay = random.uniform(*self._perch_stay_s)
        QTimer.singleShot(int(stay * 1000), lambda: self._stay_over(token))

    def _stay_over(self, token: int) -> None:
        if token == self._perch_token:
            self._leave_window_seat()

    # -- coming down -----------------------------------------------------------------

    def get_down_from_window(self) -> None:
        """"Get down": end a perch, or call off one she is still walking to."""
        if self._sitting_on_window:
            self._leave_window_seat()
        elif self._pending_window_sit:
            self._pending_window_sit = False
            self._perch_hwnd = None
            self._finish_wander()
        else:
            self._say_ambient("I'm not up on a window.")

    def _leave_window_seat(self, unexpected: bool = False) -> None:
        """Leave the window. On purpose (the default): stand up and hop down to
        the floor. Unexpected (it was closed or minimized under her): fall,
        startled -- the ordinary drop, which says so out loud."""
        if not self._sitting_on_window and self._hop is None:
            return  # already left some other way (picked up, window gone)
        self._cancel_hop()
        self._pending_window_sit = False
        self._sitting_on_window = False
        self._perch_hwnd = None
        self._perch_token += 1
        self._set_follow_rate(fast=False)
        zones = self._screen_zones()
        if unexpected:
            self._sitting = False
            self._set_action("idle", sprites.IDLE)
            self._start_fall(zones)
            return

        def _hop_down() -> None:
            x = int(motion.clamp(self.x(), zones["origin_x"], zones["max_x"]))
            landing = QPoint(x, zones["max_y"])

            def _landed() -> None:
                self._sitting = False
                self._stood_up_at = time.monotonic()
                self._bounce_start = time.monotonic()
                if getattr(self, "_avatar_3d", None) and hasattr(self, "_set_action"):
                    from nikki.avatar import sprites
                    self._set_action("land_soft", sprites.IDLE)
                    try:
                        from PySide6.QtCore import QTimer
                        QTimer.singleShot(1800, lambda: self._set_action("idle", sprites.IDLE))
                    except Exception:
                        pass
                self._pause_before_wandering()

            self._start_hop(landing, _landed)

        if self._sitting and sprites.SIT:
            self._set_action("stand_up", list(reversed(sprites.SIT)), on_done=_hop_down)
        else:
            _hop_down()

    def _set_follow_rate(self, fast: bool) -> None:
        timer = getattr(self, "_window_follow_timer", None)
        if timer is not None:
            timer.setInterval(_FOLLOW_FAST_MS if fast else _FOLLOW_IDLE_MS)

    # -- staying with the window -------------------------------------------------------

    def _reposition_on_window(self) -> None:
        """Runs on a light timer (every 50 ms while she is up there): keeps her
        seat on the window's top edge as it moves or resizes -- eased, so a
        dragged window carries her along instead of snapping -- and notices
        when it has gone, shrunk, been maximized or been covered."""
        if not self._sitting_on_window or self._hop is not None or self._drag_offset is not None:
            return
        hwnd = self._perch_hwnd
        info = self._window_geometry_logical(hwnd) if hwnd else None
        if info is None:
            self._leave_window_seat(unexpected=True)  # closed under her
            return
        rect, geo = info
        if geo.minimized or not geo.visible:
            self._leave_window_seat(unexpected=True)
            return
        if self._perch_problem(rect, geo.maximized) is not None:
            self._leave_window_seat()  # maximized, too narrow, no room: down she hops
            return
        now = time.monotonic()
        if now >= self._perch_next_check:
            self._perch_next_check = now + _CHECK_EVERY_S
            self._perch_strikes = self._perch_strikes + 1 if self._perch_covered(rect) else 0
            if self._perch_strikes >= _COVERED_STRIKES:
                self._leave_window_seat()  # another window is on top of hers
                return
        tx, ty = motion.perch_position(
            rect, self.width(), self.height(), self._perch_dangle(), x_hint=rect[0] + self._perch_offset
        )
        nx = motion.ease_toward(self.x(), tx)
        ny = motion.ease_toward(self.y(), ty)
        if round(nx) != self.x() or round(ny) != self.y():
            self.move(round(nx), round(ny))

    def _perch_covered(self, rect) -> bool:
        """Is some other window on top of the spot beside her on the window's
        title bar? (If so she'd be sitting on thin air.)"""
        px = self.x() + self.width() + 12
        if px >= rect[2] - 4:
            px = self.x() - 12
        nx, ny = dpi.point_to_native(px, rect[1] + 12)
        top = win32_windows.root_window_at(nx, ny)
        own = int(self.winId()) if hasattr(self, "winId") else None
        return top is not None and top != self._perch_hwnd and top != own

    # -- hopping ----------------------------------------------------------------------

    def _start_hop(self, target: QPoint, on_done=None, height: float | None = None) -> None:
        """Arc from here to `target`, eased at both ends, then call on_done."""
        start = (float(self.x()), float(self.y()))
        end = (float(target.x()), float(target.y()))
        dist = motion.distance(start, end)
        self._hop = {
            "start": start,
            "end": end,
            "t0": time.monotonic(),
            "dur": motion.hop_duration(dist),
            "height": motion.hop_height(start[1], end[1], dist) if height is None else height,
            "done": on_done,
        }
        self._facing = motion.facing_toward(start[0] + self.width() / 2, end[0] + self.width() / 2, self._facing)
        self._bounce_start = time.monotonic()  # the little take-off flourish
        if getattr(self, "_avatar_3d", None) and hasattr(self, "_set_action"):
            from nikki.avatar import sprites
            self._set_action("jump", sprites.IDLE)
        if self._hop_timer is None:
            self._hop_timer = QTimer(self)
            self._hop_timer.timeout.connect(self._tick_hop)
        self._hop_timer.start(16)

    def _tick_hop(self) -> None:
        hop = self._hop
        if hop is None:
            if self._hop_timer is not None:
                self._hop_timer.stop()
            return
        t = (time.monotonic() - hop["t0"]) / hop["dur"]
        if t >= 1.0:
            self.move(round(hop["end"][0]), round(hop["end"][1]))
            self._hop = None
            self._hop_timer.stop()
            if hop["done"] is not None:
                hop["done"]()
            return
        x, y = motion.hop_point(hop["start"], hop["end"], t, hop["height"])
        self.move(round(x), round(y))

    def _cancel_hop(self) -> None:
        self._hop = None
        if self._hop_timer is not None:
            self._hop_timer.stop()
