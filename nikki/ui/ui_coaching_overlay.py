"""Click-through transparent desktop Coaching & Text Overlay (Skydive UX).

Draws multiple live guidance items keyed by id -- circles, arrows, pointers,
step checklists, and customizable text callouts -- over the virtual desktop
without stealing window focus or intercepting mouse clicks. Driven directly or
via EventBus (`coaching_overlay_show`, `coaching_overlay_clear`,
`coaching_overlay_config`, `kill_switch_triggered`).
"""
from __future__ import annotations

import math
import os
import re
from typing import Any

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QApplication, QWidget

_HEX_RE = re.compile(r"^#([0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")

_DEFAULT_ENABLED = True
_DEFAULT_TEXT_COLOR = "#FFFFFF"
_DEFAULT_BG_COLOR = "#0F172AD9"
_DEFAULT_ACCENT_COLOR = "#FF6B35"
_DEFAULT_OPACITY = 0.95


def _get_bool_setting(name: str, default: bool) -> bool:
    try:
        from nikki.core import settings

        if name in settings.SETTINGS:
            return settings.get_bool(name)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ui.ui_coaching_overlay:35", _nikki_exc)
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _get_str_setting(name: str, default: str) -> str:
    try:
        from nikki.core import settings

        if name in settings.SETTINGS:
            val = settings.get_str(name)
            return val if val else default
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ui.ui_coaching_overlay:50", _nikki_exc)
    raw = os.environ.get(name)
    return raw.strip() if raw and raw.strip() else default


def parse_color(value: Any, fallback: str = "#FFFFFF", opacity: float | None = None) -> QColor:
    """Parse hex (#RGB, #RGBA, #RRGGBB, #RRGGBBAA CSS order) or named Qt colors."""
    color = _parse_raw_color(value)
    if not color.isValid():
        color = _parse_raw_color(fallback)
    if not color.isValid():
        color = QColor(255, 255, 255)
    if opacity is not None:
        try:
            op = max(0.0, min(1.0, float(opacity)))
        except (TypeError, ValueError):
            op = 1.0
        has_explicit_alpha = _has_alpha_channel(value if _parse_raw_color(value).isValid() else fallback)
        if has_explicit_alpha:
            color.setAlpha(max(0, min(255, round(color.alpha() * op))))
        else:
            color.setAlpha(max(0, min(255, round(255 * op))))
    return color


def _has_alpha_channel(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    m = _HEX_RE.match(value.strip())
    return bool(m and len(m.group(1)) in (4, 8))


def _parse_raw_color(value: Any) -> QColor:
    if isinstance(value, QColor):
        return QColor(value)
    if not isinstance(value, str):
        return QColor()
    text = value.strip()
    if not text:
        return QColor()
    m = _HEX_RE.match(text)
    if m:
        hex_part = m.group(1)
        if len(hex_part) == 3:
            r, g, b = (int(c * 2, 16) for c in hex_part)
            return QColor(r, g, b)
        if len(hex_part) == 4:
            r, g, b, a = (int(c * 2, 16) for c in hex_part)
            return QColor(r, g, b, a)
        if len(hex_part) == 6:
            return QColor(int(hex_part[0:2], 16), int(hex_part[2:4], 16), int(hex_part[4:6], 16))
        if len(hex_part) == 8:
            # Treat 8-digit hex in standard CSS #RRGGBBAA order (e.g. #0F172AD9).
            return QColor(
                int(hex_part[0:2], 16),
                int(hex_part[2:4], 16),
                int(hex_part[4:6], 16),
                int(hex_part[6:8], 16),
            )
    named = QColor(text)
    return named if named.isValid() else QColor()


def _virtual_desktop_geometry() -> QRect:
    try:
        primary = QGuiApplication.primaryScreen()
        if primary is not None:
            geo = primary.virtualGeometry()
            if geo is not None and not geo.isNull() and geo.width() > 0 and geo.height() > 0:
                return geo
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ui.ui_coaching_overlay:119", _nikki_exc)
    try:
        screens = QGuiApplication.screens() or []
        combined = QRect()
        for screen in screens:
            if screen is not None:
                geo = screen.geometry()
                if geo is not None and not geo.isNull():
                    combined = combined.united(geo)
        if not combined.isNull() and combined.width() > 0 and combined.height() > 0:
            return combined
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ui.ui_coaching_overlay:127", _nikki_exc)
    try:
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.geometry()
            if not geo.isNull() and geo.width() > 0 and geo.height() > 0:
                return geo
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ui.ui_coaching_overlay:134", _nikki_exc)
    return QRect(0, 0, 1920, 1080)


def _int_coord(value: Any, default: int = 0) -> int:
    try:
        return int(round(float(value))) if value is not None else default
    except (TypeError, ValueError):
        return default


def _normalize_checklist_items(raw_items: Any) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    if not isinstance(raw_items, (list, tuple)):
        return normalized
    for entry in raw_items:
        if isinstance(entry, dict):
            text = str(entry.get("text") if entry.get("text") is not None else (entry.get("label") or "")).strip()
            done = bool(entry.get("done", False))
        else:
            text = str(entry or "").strip()
            done = False
        if text:
            normalized.append({"text": text, "label": text, "done": done})
    return normalized


class CoachingOverlay(QWidget):
    """Click-through, always-on-top transparent overlay rendering teaching shapes & text."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("coachingOverlay")
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)

        self._enabled: bool = _get_bool_setting("NIKKI_OVERLAY_ENABLED", _DEFAULT_ENABLED)
        self._text_color: str = _get_str_setting("NIKKI_OVERLAY_TEXT_COLOR", _DEFAULT_TEXT_COLOR)
        self._bg_color: str = _get_str_setting("NIKKI_OVERLAY_BG_COLOR", _DEFAULT_BG_COLOR)
        self._opacity: float = _DEFAULT_OPACITY

        self._items: dict[str, dict[str, Any]] = {}
        self._timers: dict[str, QTimer] = {}
        self._seq: int = 0

        self._sync_geometry()
        self.hide()

    def _sync_geometry(self) -> None:
        geo = _virtual_desktop_geometry()
        if self.geometry() != geo:
            self.setGeometry(geo)

    def is_enabled(self) -> bool:
        return self._enabled

    def config(self) -> dict[str, Any]:
        return {
            "enabled": self._enabled,
            "text_color": self._text_color,
            "bg_color": self._bg_color,
            "opacity": self._opacity,
        }

    def active_items(self) -> dict[str, dict[str, Any]]:
        return {k: dict(v) for k, v in self._items.items()}

    def _stop_timer(self, item_id: str) -> None:
        timer = self._timers.pop(item_id, None)
        if timer is not None:
            try:
                timer.stop()
                timer.deleteLater()
            except RuntimeError:
                pass

    def show_item(self, payload: dict[str, Any] | None = None, **kwargs: Any) -> str | None:
        """Add or update an overlay item (`coaching_overlay_show` handler)."""
        data = dict(payload or {})
        if kwargs:
            data.update(kwargs)
        if not self._enabled:
            return None

        kind = str(data.get("kind") or "text").strip().lower()
        if kind not in ("circle", "arrow", "pointer", "checklist", "text"):
            kind = "text"

        raw_id = str(data.get("id") or "").strip()
        if not raw_id:
            if kind == "checklist":
                raw_id = "checklist"
            else:
                self._seq += 1
                raw_id = f"{kind}-{self._seq}"

        x = _int_coord(data.get("x", data.get("x1")), 40)
        y = _int_coord(data.get("y", data.get("y1")), 40)
        x2 = _int_coord(data.get("x2"), x + 80)
        y2 = _int_coord(data.get("y2"), y + 40)
        radius = max(8, _int_coord(data.get("radius"), 36))

        label_val = data.get("text") if data.get("text") is not None else data.get("label")
        text = str(label_val or "").strip()

        color = str(data.get("color") or _DEFAULT_ACCENT_COLOR).strip() or _DEFAULT_ACCENT_COLOR
        fg_raw = data.get("text_color") if data.get("text_color") is not None else data.get("fg_color")
        text_color = str(fg_raw or self._text_color).strip() or self._text_color
        bg_color = str(data.get("bg_color") or self._bg_color).strip() or self._bg_color

        raw_opacity = data.get("opacity", self._opacity)
        try:
            opacity = max(0.05, min(1.0, float(raw_opacity))) if raw_opacity is not None else self._opacity
        except (TypeError, ValueError):
            opacity = self._opacity

        width = _int_coord(data.get("width"), 0)
        height = _int_coord(data.get("height"), 0)

        item: dict[str, Any] = {
            "id": raw_id,
            "kind": kind,
            "x": x,
            "y": y,
            "x2": x2,
            "y2": y2,
            "radius": radius,
            "text": text,
            "label": text,
            "title": str(data.get("title") or "").strip(),
            "items": _normalize_checklist_items(data.get("items")),
            "color": color,
            "text_color": text_color,
            "fg_color": text_color,
            "bg_color": bg_color,
            "_custom_text_color": bool(fg_raw and str(fg_raw).strip()),
            "_custom_bg_color": bool(data.get("bg_color") and str(data.get("bg_color")).strip()),
            "opacity": opacity,
            "width": width,
            "height": height,
        }

        duration_ms: int
        if data.get("duration_ms") is not None:
            duration_ms = _int_coord(data.get("duration_ms"), 0)
        elif data.get("ttl_s") is not None:
            try:
                duration_ms = int(round(float(data["ttl_s"]) * 1000))
            except (TypeError, ValueError):
                duration_ms = 5000
        else:
            duration_ms = 15000 if kind == "checklist" else 5000

        self._stop_timer(raw_id)
        self._items[raw_id] = item
        if duration_ms > 0:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda _id=raw_id: self.clear_items({"id": _id}))
            self._timers[raw_id] = timer
            timer.start(duration_ms)

        self._sync_geometry()
        if not self.isVisible():
            self.show()
        self.raise_()
        self.update()
        return raw_id

    def clear_items(self, payload: dict[str, Any] | None = None, **kwargs: Any) -> None:
        """Clear one overlay item by id, or all active items (`coaching_overlay_clear` handler)."""
        data = dict(payload or {})
        if kwargs:
            data.update(kwargs)
        item_id = str(data.get("id") or "").strip()
        if item_id:
            self._stop_timer(item_id)
            self._items.pop(item_id, None)
        else:
            for tid in list(self._timers):
                self._stop_timer(tid)
            self._items.clear()

        if not self._items:
            self.hide()
        self.update()

    def apply_config(self, payload: dict[str, Any] | None = None, **kwargs: Any) -> None:
        """Apply live overlay styling/enabled updates (`coaching_overlay_config` handler)."""
        data = dict(payload or {})
        if kwargs:
            data.update(kwargs)

        if "enabled" in data and data["enabled"] is not None:
            self._enabled = bool(data["enabled"])
        fg = data.get("text_color") if data.get("text_color") is not None else data.get("fg_color")
        if isinstance(fg, str) and fg.strip():
            self._text_color = fg.strip()
        bg = data.get("bg_color")
        if isinstance(bg, str) and bg.strip():
            self._bg_color = bg.strip()
        if "opacity" in data and data["opacity"] is not None:
            try:
                self._opacity = max(0.05, min(1.0, float(data["opacity"])))
            except (TypeError, ValueError):
                pass

        for item in self._items.values():
            if not item.get("_custom_text_color"):
                item["text_color"] = self._text_color
                item["fg_color"] = self._text_color
            if not item.get("_custom_bg_color"):
                item["bg_color"] = self._bg_color

        if not self._enabled:
            self.clear_items()
        elif self._items:
            self.update()

    def on_kill_switch(self, payload: dict[str, Any] | None = None, **kwargs: Any) -> None:
        """Immediately clear all coaching overlays on kill-switch activation."""
        self.clear_items()

    def closeEvent(self, event) -> None:
        for tid in list(self._timers):
            self._stop_timer(tid)
        self._items.clear()
        super().closeEvent(event)

    def paintEvent(self, _event) -> None:
        if not self._enabled or not self._items:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        geo = self.geometry()
        painter.translate(-geo.x(), -geo.y())
        try:
            for item in list(self._items.values()):
                kind = item["kind"]
                if kind == "circle":
                    self._paint_circle(painter, item)
                elif kind == "arrow":
                    self._paint_arrow(painter, item)
                elif kind == "pointer":
                    self._paint_pointer(painter, item)
                elif kind == "checklist":
                    self._paint_checklist(painter, item)
                else:
                    self._paint_text_card(painter, item)
        finally:
            painter.end()

    def _paint_pill(self, painter: QPainter, x: int, y: int, text: str, fg_color: QColor, bg_color: QColor, border: QColor) -> None:
        if not text:
            return
        font = QFont("Segoe UI", 10)
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        fm = QFontMetrics(font)
        pad_x, pad_y = 10, 5
        max_w = 340
        rect_text = fm.boundingRect(QRect(0, 0, max_w, 200), Qt.TextWordWrap, text)
        box_w = rect_text.width() + pad_x * 2
        box_h = rect_text.height() + pad_y * 2
        geo = self.geometry()
        px = max(geo.left() + 8, min(x - box_w // 2, geo.right() - box_w - 8))
        py = max(geo.top() + 8, min(y, geo.bottom() - box_h - 8))
        pill_rect = QRectF(px, py, box_w, box_h)
        painter.setPen(QPen(border, 1.5))
        painter.setBrush(bg_color)
        painter.drawRoundedRect(pill_rect, 10, 10)
        painter.setPen(fg_color)
        painter.drawText(
            QRectF(px + pad_x, py + pad_y, rect_text.width() + 2, rect_text.height() + 2),
            Qt.TextWordWrap,
            text,
        )

    def _paint_circle(self, painter: QPainter, item: dict[str, Any]) -> None:
        x, y, r = item["x"], item["y"], item["radius"]
        accent = parse_color(item["color"], _DEFAULT_ACCENT_COLOR)
        halo = QColor(accent)
        halo.setAlpha(65)
        painter.setPen(QPen(halo, 9.0))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(QPointF(x, y), r + 2, r + 2)

        painter.setPen(QPen(QColor(0, 0, 0, 140), 5.5))
        painter.drawEllipse(QPointF(x, y), r, r)
        painter.setPen(QPen(accent, 3.2))
        painter.drawEllipse(QPointF(x, y), r, r)

        if item["text"]:
            fg = parse_color(item["text_color"], self._text_color)
            bg = parse_color(item["bg_color"], self._bg_color, item["opacity"])
            self._paint_pill(painter, x, y + r + 10, item["text"], fg, bg, accent)

    def _paint_arrow(self, painter: QPainter, item: dict[str, Any]) -> None:
        x1, y1, x2, y2 = item["x"], item["y"], item["x2"], item["y2"]
        accent = parse_color(item["color"], _DEFAULT_ACCENT_COLOR)

        painter.setPen(QPen(QColor(0, 0, 0, 140), 6.0, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        painter.setPen(QPen(accent, 3.5, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        angle = math.atan2(y2 - y1, x2 - x1)
        head_len = 15.0
        spread = math.radians(27.0)
        p1 = QPointF(x2 - head_len * math.cos(angle - spread), y2 - head_len * math.sin(angle - spread))
        p2 = QPointF(x2 - head_len * math.cos(angle + spread), y2 - head_len * math.sin(angle + spread))
        painter.setPen(QPen(QColor(0, 0, 0, 140), 1.5))
        painter.setBrush(accent)
        painter.drawPolygon(QPolygonF([QPointF(x2, y2), p1, p2]))

        if item["text"]:
            fg = parse_color(item["text_color"], self._text_color)
            bg = parse_color(item["bg_color"], self._bg_color, item["opacity"])
            mid_x = (x1 + x2) // 2
            mid_y = (y1 + y2) // 2 + 12
            self._paint_pill(painter, mid_x, mid_y, item["text"], fg, bg, accent)

    def _paint_pointer(self, painter: QPainter, item: dict[str, Any]) -> None:
        x, y = item["x"], item["y"]
        accent = parse_color(item["color"], _DEFAULT_ACCENT_COLOR)
        glow = QColor(accent)
        glow.setAlpha(70)
        painter.setPen(Qt.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(x, y), 20, 20)

        painter.setPen(QPen(QColor(255, 255, 255, 230), 2.0))
        painter.setBrush(accent)
        painter.drawEllipse(QPointF(x, y), 7, 7)

        # Pointer caret anchored toward (x, y) from lower-right
        tip = QPointF(x + 2, y + 2)
        caret = QPolygonF([tip, QPointF(x + 18, y + 9), QPointF(x + 11, y + 12), QPointF(x + 9, y + 19)])
        painter.setPen(QPen(QColor(15, 23, 42, 220), 1.5))
        painter.setBrush(accent)
        painter.drawPolygon(caret)

        if item["text"]:
            fg = parse_color(item["text_color"], self._text_color)
            bg = parse_color(item["bg_color"], self._bg_color, item["opacity"])
            self._paint_pill(painter, x + 20, y + 24, item["text"], fg, bg, accent)

    def _paint_checklist(self, painter: QPainter, item: dict[str, Any]) -> None:
        fg = parse_color(item["text_color"], self._text_color)
        bg = parse_color(item["bg_color"], self._bg_color, item["opacity"])
        accent = parse_color(item["color"], _DEFAULT_ACCENT_COLOR)

        title = item["title"] or item["text"] or "Steps"
        rows = item["items"] or []

        title_font = QFont("Segoe UI", 10)
        title_font.setBold(True)
        row_font = QFont("Segoe UI", 10)
        tfm = QFontMetrics(title_font)
        rfm = QFontMetrics(row_font)

        pad_x, pad_y = 14, 12
        max_w = max(240, item["width"] or 340)
        content_w = max(tfm.horizontalAdvance(title) + 12, 180)
        for row in rows:
            content_w = max(content_w, min(max_w, rfm.horizontalAdvance(row["text"]) + 34))

        card_w = min(max_w + pad_x * 2, content_w + pad_x * 2)
        line_h = max(rfm.height() + 8, 24)
        title_h = tfm.height() + 10
        card_h = pad_y * 2 + title_h + max(len(rows), 1) * line_h

        geo = self.geometry()
        px = max(geo.left() + 8, min(item["x"], geo.right() - card_w - 8))
        py = max(geo.top() + 8, min(item["y"], geo.bottom() - card_h - 8))

        painter.setPen(QPen(accent, 1.5))
        painter.setBrush(bg)
        painter.drawRoundedRect(QRectF(px, py, card_w, card_h), 12, 12)

        painter.setFont(title_font)
        painter.setPen(fg)
        painter.drawText(QRectF(px + pad_x, py + pad_y, card_w - pad_x * 2, title_h), Qt.AlignLeft | Qt.AlignVCenter, title)

        cur_y = py + pad_y + title_h
        sep_color = QColor(fg)
        sep_color.setAlpha(45)
        painter.setPen(QPen(sep_color, 1))
        painter.drawLine(QPointF(px + pad_x, cur_y - 3), QPointF(px + card_w - pad_x, cur_y - 3))

        painter.setFont(row_font)
        for row in rows:
            done = bool(row.get("done"))
            box_rect = QRectF(px + pad_x, cur_y + 4, 15, 15)
            if done:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor("#10B981"))
                painter.drawRoundedRect(box_rect, 4, 4)
                painter.setPen(QPen(QColor("#FFFFFF"), 2.0))
                painter.drawLine(QPointF(box_rect.left() + 3.5, box_rect.center().y()),
                                 QPointF(box_rect.center().x() - 0.5, box_rect.bottom() - 3.5))
                painter.drawLine(QPointF(box_rect.center().x() - 0.5, box_rect.bottom() - 3.5),
                                 QPointF(box_rect.right() - 3.0, box_rect.top() + 3.5))
                muted = QColor(fg)
                muted.setAlpha(170)
                painter.setPen(muted)
            else:
                painter.setPen(QPen(accent, 1.5))
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(box_rect, 4, 4)
                painter.setPen(fg)

            painter.drawText(
                QRectF(px + pad_x + 24, cur_y, card_w - pad_x * 2 - 24, line_h),
                Qt.AlignLeft | Qt.AlignVCenter,
                rfm.elidedText(row["text"], Qt.ElideRight, int(card_w - pad_x * 2 - 24)),
            )
            cur_y += line_h

    def _paint_text_card(self, painter: QPainter, item: dict[str, Any]) -> None:
        text = item["text"] or item["title"]
        if not text:
            return
        fg = parse_color(item["text_color"], self._text_color)
        bg = parse_color(item["bg_color"], self._bg_color, item["opacity"])
        border = parse_color(item["color"], _DEFAULT_ACCENT_COLOR)

        font = QFont("Segoe UI", 11)
        font.setWeight(QFont.Medium)
        painter.setFont(font)
        fm = QFontMetrics(font)
        pad_x, pad_y = 14, 10
        max_w = max(180, item["width"] or 420)
        bounds = fm.boundingRect(QRect(0, 0, max_w, 600), Qt.TextWordWrap, text)
        card_w = max(item["width"] or 0, bounds.width() + pad_x * 2)
        card_h = max(item["height"] or 0, bounds.height() + pad_y * 2)

        geo = self.geometry()
        px = max(geo.left() + 8, min(item["x"], geo.right() - card_w - 8))
        py = max(geo.top() + 8, min(item["y"], geo.bottom() - card_h - 8))

        painter.setPen(QPen(border, 1.5))
        painter.setBrush(bg)
        painter.drawRoundedRect(QRectF(px, py, card_w, card_h), 12, 12)
        painter.setPen(fg)
        painter.drawText(
            QRectF(px + pad_x, py + pad_y, card_w - pad_x * 2, card_h - pad_y * 2),
            Qt.TextWordWrap,
            text,
        )
