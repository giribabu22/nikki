"""Design tokens: one place for the colours the custom-styled windows use,
in a light and a dark palette that follows Windows' app mode.

Stock Qt dialogs already follow the system theme; this covers the widgets
that style themselves (chat bar, conversation history). Every text/background
pair here is checked against WCAG AA (4.5:1) by tests/test_theme.py.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    surface: str
    surface_alt: str
    border: str
    text: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_pressed: str
    on_accent: str
    control: str
    control_hover: str
    user: str
    user_bg: str
    user_border: str
    nikki: str
    nikki_bg: str
    nikki_border: str


LIGHT = Palette(
    surface="#ffffff", surface_alt="#f8fafc", border="#c7d2fe",
    text="#1e293b", text_muted="#64748b",
    accent="#4f46e5", accent_hover="#4338ca", accent_pressed="#3730a3", on_accent="#ffffff",
    control="#e2e8f0", control_hover="#cbd5e1",
    user="#1d4ed8", user_bg="#eff6ff", user_border="#bfdbfe",
    nikki="#6d28d9", nikki_bg="#f5f3ff", nikki_border="#ddd6fe",
)

DARK = Palette(
    surface="#211f26", surface_alt="#141218", border="#49454f",
    text="#e6e0e9", text_muted="#cac4d0",
    accent="#d0bcff", accent_hover="#dccbff", accent_pressed="#c4adf5", on_accent="#381e72",
    control="#36343b", control_hover="#4a4458",
    user="#a8c7fa", user_bg="#0f3a66", user_border="#2d5a8f",
    nikki="#d0bcff", nikki_bg="#2d2540", nikki_border="#4f378b",
)


def system_is_dark() -> bool:
    """True when Windows (or the platform) is in dark app mode. NIKKI_THEME=
    light|dark overrides it. Falls back to light when Qt can't say."""
    forced = os.getenv("NIKKI_THEME", "").strip().lower()
    if forced in ("light", "dark"):
        return forced == "dark"
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication

        hints = QGuiApplication.styleHints()
        return hints is not None and hints.colorScheme() == Qt.ColorScheme.Dark
    except Exception:
        return False


def current() -> Palette:
    return DARK if system_is_dark() else LIGHT


def _luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    channels = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = channels
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(fg: str, bg: str) -> float:
    """WCAG contrast ratio between two #rrggbb colours."""
    a, b = _luminance(fg), _luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)
