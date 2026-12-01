"""Desktop-icon peek/hide wander targets (Phase 12 of the living-companion
roadmap).

Windows keeps its desktop icons in a grid in the top-left region of the
screen. This module gives the wander logic a pure, testable way to aim a
wander at that region -- the pet walks over, does a little hop (the
existing bounce flourish in ui.py), and moves on, reading as "peeking at /
hiding behind the icons". It's a new *target category* alongside the
bottom-corner shuffle and the vertical side patrol, not a new animation:
ui.py picks the spot from here and walks to it like any other target.

Selection is best-effort like ui_wander.py's _free_spot: a few random candidates
inside the icon zone, and it settles for the last one if every candidate
sits on another app's window (window avoidance is never allowed to block
the pet from moving).
"""
from __future__ import annotations

import random

from nikki.perception import window_avoid

_ICON_GRID_W_FRACTION = 0.30  # icons occupy roughly the left third of the screen
_ICON_GRID_H_FRACTION = 0.45  # ...and roughly the top half


def icon_zone(screen_w: int, screen_h: int, pet_w: int, pet_h: int) -> tuple[tuple[int, int], tuple[int, int]]:
    """((x_lo, x_hi), (y_lo, y_hi)) covering the desktop-icon grid region,
    clamped so a pet-sized widget stays fully on-screen."""
    max_x = max(screen_w - pet_w, 0)
    max_y = max(screen_h - pet_h, 0)
    x_hi = min(int(screen_w * _ICON_GRID_W_FRACTION), max_x)
    y_hi = min(int(screen_h * _ICON_GRID_H_FRACTION), max_y)
    return ((0, x_hi), (0, y_hi))


def roll_icon_peek(chance: float, rng=None) -> bool:
    """The dice roll for "does this wander head for the icons". Pure and
    rng-injectable so tests can pin the frequency exactly."""
    rng = rng or random
    return rng.random() < chance


def pick_icon_spot(
    screen_w: int,
    screen_h: int,
    pet_w: int,
    pet_h: int,
    rects: list[tuple[int, int, int, int]] | None = None,
    rng=None,
) -> tuple[int, int]:
    """A spot inside the icon zone that doesn't sit on another app's window
    (best-effort: up to a few candidates, then settle for the last one, the
    same shape as ui_wander.py's _free_spot). `rects` is injectable for tests and
    defaults to window_avoid.blocked_rects()."""
    rng = rng or random
    (x_lo, x_hi), (y_lo, y_hi) = icon_zone(screen_w, screen_h, pet_w, pet_h)
    best = (0, 0)
    for _ in range(6):
        x = rng.randint(x_lo, x_hi) if x_hi > x_lo else x_lo
        y = rng.randint(y_lo, y_hi) if y_hi > y_lo else y_lo
        best = (x, y)
        if window_avoid.avoid_overlap(x, y, pet_w, pet_h, rects=rects):
            return best
    return best
