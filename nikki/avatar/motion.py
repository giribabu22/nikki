"""How she moves: following your cursor, and hopping onto a window ledge.

Pure functions (no Qt, no clock of their own) so each rule is unit-testable;
ui_wander.py / ui_perch.py feed them positions and apply what they answer.

Following
  She used to walk at one fixed speed toward the cursor, clamped to the two
  screen-edge zones, and sit down "beside" it only if she happened to reach
  it -- which she never did while you worked in the middle of the screen.
  Now her speed follows the distance (easing in as she arrives, hurrying
  when you are far away, a run past RUN_ABOVE_PX), she heads for a point a
  comfortable stand-off from the cursor on the side she came from instead of
  onto it, and she stops there until you move away again.

Hopping
  She used to walk in a straight diagonal up to a window's top edge. A hop is
  an arc: out and up (or down), eased at both ends, with a duration that
  grows with the distance.
"""
from __future__ import annotations

import math

# -- following ---------------------------------------------------------------------

STANDOFF_PX = 130.0  # how far from the cursor (centre to centre) she stops while following
CATCH_PX = 46.0  # ...and when chasing it, where the pounce happens
LEAVE_SLACK_PX = 150.0  # she moves again once the cursor is this much farther than STANDOFF_PX
SLOW_ZONE_PX = 170.0  # within this much of the stand-off she eases down
HURRY_FROM_PX = 200.0  # beyond this distance she walks faster than her mood's pace
MAX_SPEED_MULT = 3.6
RUN_ABOVE_PX = 450.0  # farther than this she breaks into a run...
WALK_BELOW_PX = 220.0  # ...and settles back to a walk once nearer than this
RUN_MIN_MULT = 2.3  # a run is never slower than this many times her walking pace
ACCEL = 0.16  # share of the gap to the wanted speed closed per animation tick
ARRIVE_TOL_PX = 14.0


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def gait_for(distance: float, current: str) -> str:
    """"walk" or "run" for this distance, with hysteresis so she doesn't
    flicker between the two around the threshold."""
    if current == "run":
        return "walk" if distance < WALK_BELOW_PX else "run"
    return "run" if distance > RUN_ABOVE_PX else "walk"


def approach_speed(remaining: float, base: float, gait: str = "walk") -> float:
    """Pixels per animation tick with `remaining` px still to go to the point
    she is heading for: 0 once there, eased down over the last SLOW_ZONE_PX,
    her mood's own pace (`base`) in the middle, faster the farther she has
    to go, and never below RUN_MIN_MULT x her pace while running."""
    if remaining <= 0:
        return 0.0
    if remaining < SLOW_ZONE_PX:
        mult = 0.45 + 0.55 * remaining / SLOW_ZONE_PX
    elif remaining <= HURRY_FROM_PX:
        mult = 1.0
    else:
        mult = 1.0 + (MAX_SPEED_MULT - 1.0) * clamp((remaining - HURRY_FROM_PX) / 700.0, 0.0, 1.0)
    if gait == "run":
        mult = max(mult, RUN_MIN_MULT)
    return base * mult


def follow_speed(distance: float, base: float, gait: str = "walk", standoff: float = STANDOFF_PX) -> float:
    """approach_speed for a cursor `distance` away that she stops `standoff`
    short of."""
    return approach_speed(distance - standoff, base, gait)


def ramp(current: float, wanted: float, accel: float = ACCEL) -> float:
    """One tick of speeding up / slowing down toward `wanted`: she gets going
    over about half a second and eases to a stop instead of starting and
    stopping dead."""
    if abs(wanted - current) < 0.02:
        return wanted
    return current + (wanted - current) * accel


def pick_side(me_cx: float, cursor_x: float, side: int, standoff: float = STANDOFF_PX) -> int:
    """Which side of the cursor she stands on, -1 (its left) or +1 (its
    right). Starts on the side she is already on, and only switches once she
    has been carried clear across to the other side -- not every time the
    cursor wobbles past her."""
    if side == 0:
        return -1 if me_cx <= cursor_x else 1
    wrong_side = (me_cx < cursor_x) != (side < 0)
    if wrong_side and abs(me_cx - cursor_x) > standoff * 1.6:
        return -side
    return side


def standoff_target(
    cursor_x: float, me_cx: float, side: int, x_min_cx: float, x_max_cx: float, standoff: float = STANDOFF_PX
) -> tuple[float, int]:
    """(target centre x, side): `standoff` to the chosen side of the cursor.
    Where that point is off the screen she takes the other side."""
    side = pick_side(me_cx, cursor_x, side, standoff)
    target = cursor_x + side * standoff
    if not x_min_cx <= target <= x_max_cx:
        side = -side
        target = cursor_x + side * standoff
    return clamp(target, x_min_cx, x_max_cx), side


def arrived(me_cx: float, target_cx: float, tol: float = ARRIVE_TOL_PX) -> bool:
    return abs(me_cx - target_cx) <= tol


def should_move_again(me_cx: float, cursor_x: float, standoff: float = STANDOFF_PX, slack: float = LEAVE_SLACK_PX) -> bool:
    """Waiting beside the cursor, does it now sit far enough away to follow?"""
    return abs(cursor_x - me_cx) > standoff + slack


def facing_toward(me_cx: float, point_x: float, current: int = 1) -> int:
    if abs(point_x - me_cx) < 4:
        return current
    return 1 if point_x > me_cx else -1


# -- hopping -----------------------------------------------------------------------

HOP_MIN_S = 0.5
HOP_MAX_S = 1.2


def hop_duration(distance: float) -> float:
    return clamp(0.45 + distance / 1400.0, HOP_MIN_S, HOP_MAX_S)


def hop_height(start_y: float, end_y: float, distance: float) -> float:
    """How far above the straight line the arc peaks: a real jump when
    going up, a small step when dropping down."""
    rise = start_y - end_y  # positive when the landing is higher on screen
    base = 56.0 + min(distance, 600.0) * 0.08
    if rise > 0:
        return base + rise * 0.35
    return max(34.0, base * 0.6)


def ease_in_out(t: float) -> float:
    t = clamp(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def hop_point(start: tuple[float, float], end: tuple[float, float], t: float, height: float) -> tuple[float, float]:
    """Where she is a fraction `t` (0-1) through a hop: eased along the
    line from start to end, lifted by a parabola peaking mid-hop."""
    t = clamp(t, 0.0, 1.0)
    e = ease_in_out(t)
    x = start[0] + (end[0] - start[0]) * e
    y = start[1] + (end[1] - start[1]) * e - 4.0 * height * t * (1.0 - t)
    return x, y


def ease_toward(current: float, target: float, rate: float = 0.3, snap: float = 1.5) -> float:
    """A step toward `target`, closing `rate` of the gap and snapping when
    within `snap` px -- how she rides along while a window is dragged."""
    if abs(target - current) <= snap:
        return target
    return current + (target - current) * rate


# -- perching on a window ----------------------------------------------------------


def perch_position(
    window_rect: tuple[int, int, int, int], width: int, height: int, dangle: float, x_hint: float
) -> tuple[int, int]:
    """Widget top-left that seats her on a window's top edge. `dangle` is the
    share of her height below the seat line (her dangling legs: 0 for a
    pose that sits on the edge, ~0.35 for a perch), so the legs hang down
    over the window's title bar."""
    left, top, right, _bottom = window_rect
    x = int(clamp(x_hint, left, max(left, right - width)))
    y = int(top - round((1.0 - dangle) * height))
    return x, y


def can_perch(
    window_rect: tuple[int, int, int, int],
    width: int,
    height: int,
    dangle: float,
    screen_top: int,
    screen_width: int,
    maximized: bool = False,
) -> bool:
    """Is this window one she can sit on: wide enough, not maximized (its top
    edge is the screen's), with room above it to sit."""
    left, top, right, _bottom = window_rect
    if maximized or right - left <= width * 1.2:
        return False
    if right - left >= screen_width * 0.995 and top <= screen_top + 2:
        return False
    return top - round((1.0 - dangle) * height) >= screen_top


def distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])
