"""Windows reports window rectangles in physical pixels; Qt places widgets in
logical ones. At 100% display scaling they are the same, which is how this
went unnoticed; at 125% (this machine) a window at x=1000 is at x=800 to Qt,
so every window-relative placement -- sitting on a window's top edge,
peeking over it, keeping off windows while wandering -- was 25% off, growing
with the distance from the top-left corner.

Qt keeps each screen's origin at its native (physical) position and scales
only its size: a point at native (px, py) on a screen whose native origin is
(gx, gy) and whose scale is d is at logical ((px - gx) / d + gx, (py - gy) / d
+ gy). Pure over `screens` -- a list of (gx, gy, logical width, logical
height, d) -- so it is unit-testable; screen_specs() reads the live ones.
"""
from __future__ import annotations

Screen = tuple[float, float, float, float, float]  # gx, gy, logical w, logical h, scale
Rect = tuple[int, int, int, int]  # left, top, right, bottom


def screen_specs() -> list[Screen]:
    """The live screens, or [] without a Qt application (then nothing is
    converted)."""
    try:
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.instance() is None:
            return []
        return [
            (float(s.geometry().x()), float(s.geometry().y()), float(s.geometry().width()),
             float(s.geometry().height()), float(s.devicePixelRatio()))
            for s in QGuiApplication.screens()
        ]
    except Exception:
        return []


def _screen_for(x: float, y: float, screens: list[Screen]) -> Screen | None:
    """The screen whose native rectangle holds the point, else the nearest."""
    best, best_gap = None, float("inf")
    for spec in screens:
        gx, gy, w, h, d = spec
        nw, nh = w * d, h * d
        dx = max(gx - x, 0.0, x - (gx + nw))
        dy = max(gy - y, 0.0, y - (gy + nh))
        gap = dx * dx + dy * dy
        if gap < best_gap:
            best, best_gap = spec, gap
    return best


def native_to_logical(x: float, y: float, screens: list[Screen] | None = None) -> tuple[float, float]:
    screens = screen_specs() if screens is None else screens
    spec = _screen_for(x, y, screens) if screens else None
    if spec is None or spec[4] == 1.0:
        return x, y
    gx, gy, _w, _h, d = spec
    return (x - gx) / d + gx, (y - gy) / d + gy


def rect_to_logical(rect: Rect, screens: list[Screen] | None = None) -> Rect:
    """A native rectangle in Qt's logical coordinates, scaled by the screen
    under its centre."""
    screens = screen_specs() if screens is None else screens
    left, top, right, bottom = rect
    spec = _screen_for((left + right) / 2.0, (top + bottom) / 2.0, screens) if screens else None
    if spec is None or spec[4] == 1.0:
        return rect
    gx, gy, _w, _h, d = spec
    return (
        round((left - gx) / d + gx), round((top - gy) / d + gy),
        round((right - gx) / d + gx), round((bottom - gy) / d + gy),
    )


def point_to_native(x: float, y: float, screens: list[Screen] | None = None) -> tuple[int, int]:
    """The inverse of native_to_logical, for asking Windows about a spot Qt
    knows (which window is under this point?)."""
    screens = screen_specs() if screens is None else screens
    if not screens:
        return round(x), round(y)
    # Find the screen by its logical rectangle (origin the same, size scaled).
    for gx, gy, w, h, d in screens:
        if gx <= x < gx + w and gy <= y < gy + h:
            return round((x - gx) * d + gx), round((y - gy) * d + gy)
    return round(x), round(y)
