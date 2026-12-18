"""Hub pages that used to be windows of their own: Today (day view, notes and
reflection), History (past conversation) and Gold (rates, buy score and the
jewellery cost calculator). Each page builds its rows when it is first shown
and again on refresh(), so opening the Hub stays fast."""
from __future__ import annotations

import os
import threading
from datetime import datetime

from PySide6.QtCore import QObject, QPointF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from nikki.ui.ui_hub_chat import bubble
from nikki.ui.ui_material import M
from nikki.ui.ui_rows import Row, SwitchRow, group, regroup, search_field, section, set_pos


def _scroll(body: QWidget) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setWidget(body)
    return scroll


def _clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())


def _card() -> QFrame:
    card = QFrame()
    card.setObjectName("card")
    return card


def _small(text: str, variant: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setProperty("small", "true")
    if variant:
        button.setProperty("variant", variant)
    button.setCursor(Qt.PointingHandCursor)
    return button


class _LazyPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._built = False

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._built:
            self._built = True
            self.refresh()

    def refresh(self) -> None:
        raise NotImplementedError


class TodayPage(_LazyPage):
    def __init__(self, state) -> None:
        super().__init__()
        self._state = state
        self._period = "Today"
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 10, 16)
        layout.setSpacing(6)

        capture = _card()
        cap = QVBoxLayout(capture)
        cap.setContentsMargins(24, 20, 24, 20)
        cap.setSpacing(12)
        self._date = QLabel()
        self._date.setStyleSheet("font-size: 22px; font-weight: 600;")
        cap.addWidget(self._date)
        line = QHBoxLayout()
        line.setSpacing(8)
        self._input = QLineEdit()
        self._input.setPlaceholderText("Add a note or a to-do")
        self._input.returnPressed.connect(self._add_note)
        line.addWidget(self._input, 1)
        add_note = QPushButton("Add note")
        add_note.setCursor(Qt.PointingHandCursor)
        add_note.clicked.connect(self._add_note)
        add_todo = QPushButton("Add to-do")
        add_todo.setProperty("variant", "primary")
        add_todo.setCursor(Qt.PointingHandCursor)
        add_todo.clicked.connect(self._add_todo)
        line.addWidget(add_note)
        line.addWidget(add_todo)
        cap.addLayout(line)
        layout.addWidget(capture)

        self._sections = QVBoxLayout()
        self._sections.setSpacing(6)
        layout.addLayout(self._sections)

        layout.addSpacing(10)
        layout.addWidget(section("Looking back"))
        seg_row = QHBoxLayout()
        seg_row.setContentsMargins(8, 0, 0, 4)
        seg_row.setSpacing(4)
        self._segs: dict[str, QPushButton] = {}
        for name in ("Today", "This week", "This month"):
            seg = QPushButton(name)
            seg.setProperty("seg", "true")
            seg.setCheckable(True)
            seg.setCursor(Qt.PointingHandCursor)
            seg.clicked.connect(lambda _=False, n=name: self._pick_period(n))
            self._segs[name] = seg
            seg_row.addWidget(seg)
        seg_row.addStretch()
        layout.addLayout(seg_row)
        self._reflection = QVBoxLayout()
        self._reflection.setSpacing(1)
        layout.addLayout(self._reflection)
        self._suggestions = QLabel()
        self._suggestions.setObjectName("rowSub")
        self._suggestions.setWordWrap(True)
        self._suggestions.setContentsMargins(20, 8, 20, 0)
        layout.addWidget(self._suggestions)
        layout.addStretch()
        outer.addWidget(_scroll(body))
        self._reflection_tabs: dict[str, list[str]] = {}

    def refresh(self) -> None:
        from nikki.ui.ui_dashboard import DashboardModel
        from nikki.ui.ui_day_view import DayViewModel

        self._built = True
        snap = DayViewModel.build(self._state)
        self._date.setText(snap.header)
        _clear(self._sections)

        meetings = [Row("calendar", "purple", m["name"], m["when"] + {"now": "  ·  happening now", "done": "  ·  done"}
                        .get(m["status"], "")) for m in snap.meetings]
        self._add_section("Meetings", meetings, "No meetings today.")
        plan = [Row("bulb", "teal", line) for line in snap.plan]
        self._add_section("Plan", plan, "No plan yet. Say “help me plan today”.")
        todos = [self._todo_row(t) for t in snap.todos]
        todos += [Row("timer", "orange", r["what"], f"Reminder at {r['due']}") for r in snap.reminders]
        self._add_section("To-dos and reminders", todos, "Nothing to do. Add a to-do above.")
        notes = [self._note_row(n) for n in snap.notes]
        self._add_section("Notes", notes, "No notes yet.")
        noticed = [Row("eye", "grey", line) for line in snap.noticed]
        self._add_section("What Nikki noticed", noticed, "")

        dash = DashboardModel.build(self._state)
        self._reflection_tabs = dash.tabs
        self._suggestions.setText(("How my suggestions went: " + dash.suggestions) if dash.suggestions else "")
        self._suggestions.setVisible(bool(dash.suggestions))
        self._pick_period(self._period)

    def _add_section(self, title: str, rows: list[QWidget], empty: str) -> None:
        if not rows and not empty:
            return
        self._sections.addSpacing(10)
        self._sections.addWidget(section(title))
        if not rows:
            rows = [Row("", "grey", empty)]
            rows[0].title.setObjectName("rowSub")
        self._sections.addLayout(group(rows))

    def _todo_row(self, todo: dict) -> Row:
        done = bool(todo.get("done"))
        row = Row("check" if done else "list", "green" if done else "blue", todo["text"], "Done" if done else "")
        toggle = row.trail(_small("Undo" if done else "Done", "" if done else "ok"))
        toggle.clicked.connect(lambda _=False, i=todo["id"], d=done: self._toggle(i, d))
        delete = row.trail(_small("Delete", "text"))
        delete.clicked.connect(lambda _=False, i=todo["id"]: self._remove(i))
        return row

    def _note_row(self, note: dict) -> Row:
        when = note.get("created_at", "")[:16].replace("T", " ")
        row = Row("note", "gold", note["text"], when)
        row.title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        delete = row.trail(_small("Delete", "text"))
        delete.clicked.connect(lambda _=False, i=note["id"]: self._remove(i))
        return row

    def _pick_period(self, name: str) -> None:
        self._period = name
        for key, seg in self._segs.items():
            seg.setChecked(key == name)
        _clear(self._reflection)
        lines = self._reflection_tabs.get(name) or ["Nothing to show yet."]
        rows = [Row("chart", "blue", line) for line in lines]
        regroup(rows)
        for row in rows:
            self._reflection.addWidget(row)

    def _notes(self):
        return getattr(self._state, "notes", None)

    def _add_note(self) -> None:
        text = self._input.text().strip()
        if text and self._notes() is not None:
            self._notes().add_note(text)
            self._input.clear()
            self.refresh()

    def _add_todo(self) -> None:
        text = self._input.text().strip()
        if text and self._notes() is not None:
            self._notes().add_todo(text)
            self._input.clear()
            self.refresh()

    def _toggle(self, item_id: str, done: bool) -> None:
        store = self._notes()
        if store is None:
            return
        if done:
            store.reopen_todo(item_id)
        else:
            store.complete_todo(item_id)
        self.refresh()

    def _remove(self, item_id: str) -> None:
        store = self._notes()
        if store is not None:
            store.remove(item_id)
            self.refresh()


class HistoryPage(_LazyPage):
    LIMIT = 60

    def __init__(self, state) -> None:
        super().__init__()
        self._state = state
        self._turns: list = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 10, 0)
        outer.setSpacing(12)
        top = QHBoxLayout()
        self._search = search_field("Search what you and Nikki said")
        self._search.textChanged.connect(lambda _t: self._render())
        top.addWidget(self._search, 1)
        reload_btn = QPushButton("Refresh")
        reload_btn.setCursor(Qt.PointingHandCursor)
        reload_btn.clicked.connect(self.refresh)
        top.addWidget(reload_btn)
        outer.addLayout(top)
        body = QWidget()
        self._list = QVBoxLayout(body)
        self._list.setContentsMargins(0, 0, 10, 16)
        self._list.setSpacing(10)
        self._scroll_area = _scroll(body)
        outer.addWidget(self._scroll_area, 1)

    def refresh(self) -> None:
        self._built = True
        conv = getattr(self._state, "conversation", None)
        turns: list = []
        if conv is not None:
            lock = getattr(conv, "_lock", None)
            if lock is not None:
                with lock:
                    turns = list(getattr(conv, "_turns", []))
            else:
                turns = list(getattr(conv, "_turns", []))
        self._turns = turns
        self._render()

    def _render(self) -> None:
        _clear(self._list)
        query = self._search.text().strip().lower()
        turns = [t for t in self._turns if not query or query in getattr(t, "text", "").lower()]
        if not turns:
            empty = QLabel("No matching conversation." if query else
                           "No conversation yet. Say hello to Nikki or type on the Chat page.")
            empty.setObjectName("emptyState")
            empty.setAlignment(Qt.AlignCenter)
            empty.setWordWrap(True)
            self._list.addWidget(empty)
            self._list.addStretch()
            return
        for turn in turns[-self.LIMIT:]:
            self._list.addLayout(bubble(turn.role, turn.text, getattr(turn, "at", None)))
        self._list.addStretch()
        bar = self._scroll_area.verticalScrollBar()
        bar.rangeChanged.connect(lambda _lo, hi: bar.setValue(hi))


class _Spark(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.values: list[float] = []
        self.setMinimumHeight(110)

    def set_values(self, values: list[float]) -> None:
        self.values = list(values)
        self.update()

    def paintEvent(self, _event) -> None:
        if len(self.values) < 2:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        lo, hi = min(self.values), max(self.values)
        span = (hi - lo) or 1.0
        pad = 8
        step = (w - 2 * pad) / (len(self.values) - 1)
        points = [QPointF(pad + i * step, pad + (h - 2 * pad) * (1 - (v - lo) / span))
                  for i, v in enumerate(self.values)]
        fill = QPainterPath(QPointF(points[0].x(), h))
        for pt in points:
            fill.lineTo(pt)
        fill.lineTo(QPointF(points[-1].x(), h))
        tint = QColor(M["gold"])
        tint.setAlpha(40)
        p.fillPath(fill, tint)
        line = QPainterPath(points[0])
        for pt in points[1:]:
            line.lineTo(pt)
        p.setPen(QPen(QColor(M["gold"]), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(line)
        p.setBrush(QColor(M["gold"]))
        p.drawEllipse(points[-1], 4, 4)
        p.end()


class _GoldSignals(QObject):
    analysed = Signal(object)


def _money(value: float) -> str:
    return f"₹{value:,.0f}"


_CARATS = ("24k", "22k", "18k", "14k")


class GoldPage(_LazyPage):
    def __init__(self) -> None:
        super().__init__()
        self._signals = _GoldSignals()
        self._signals.analysed.connect(self._show)
        self._data: dict | None = None
        self._busy = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 10, 16)
        layout.setSpacing(6)

        hero = QFrame()
        hero.setObjectName("goldHero")
        hero.setStyleSheet("QFrame#goldHero { border: none; border-radius: 28px; background: qlineargradient("
                           "x1:0, y1:0, x2:1, y2:1, stop:0 #6b4c0c, stop:1 #261a03); }")
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(30, 26, 30, 26)
        hl.setSpacing(24)
        left = QVBoxLayout()
        left.setSpacing(4)
        self._where = QLabel("Gold rate")
        self._where.setStyleSheet("font-size: 14px; color: #f3dfae;")
        self._price = QLabel("Loading…")
        self._price.setStyleSheet("font-size: 40px; font-weight: 600; color: #ffffff;")
        self._source = QLabel("")
        self._source.setStyleSheet("font-size: 12px; color: #e6cf98;")
        self._source.setWordWrap(True)
        left.addWidget(self._where)
        left.addWidget(self._price)
        left.addWidget(self._source)
        hl.addLayout(left, 1)
        right = QVBoxLayout()
        right.setSpacing(2)
        self._score = QLabel("--")
        self._score.setAlignment(Qt.AlignRight)
        self._score.setStyleSheet("font-size: 40px; font-weight: 600; color: #ffffff;")
        self._category = QLabel("Buy score")
        self._category.setAlignment(Qt.AlignRight)
        self._category.setStyleSheet("font-size: 14px; color: #f3dfae;")
        right.addWidget(self._score)
        right.addWidget(self._category)
        right.addStretch()
        self._reload = QPushButton("Refresh")
        self._reload.setProperty("variant", "hero")
        self._reload.setCursor(Qt.PointingHandCursor)
        self._reload.clicked.connect(self.refresh)
        right.addWidget(self._reload, 0, Qt.AlignRight)
        hl.addLayout(right)
        layout.addWidget(hero)

        self._action = Row("bulb", "gold", "Checking the market…")
        set_pos(self._action, 0, 1)
        layout.addSpacing(6)
        layout.addWidget(self._action)

        layout.addSpacing(10)
        layout.addWidget(section("Last 30 days"))
        trend_card = _card()
        tl = QVBoxLayout(trend_card)
        tl.setContentsMargins(20, 16, 20, 12)
        self._spark = _Spark()
        tl.addWidget(self._spark)
        self._range = QLabel("")
        self._range.setObjectName("rowSub")
        tl.addWidget(self._range)
        layout.addWidget(trend_card)

        layout.addSpacing(10)
        layout.addWidget(section("Rates today, per gram"))
        self._rates = QVBoxLayout()
        self._rates.setSpacing(1)
        layout.addLayout(self._rates)

        layout.addSpacing(10)
        layout.addWidget(section("What will it cost?"))
        calc = _card()
        grid = QGridLayout(calc)
        grid.setContentsMargins(24, 20, 24, 20)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        self._weight = QDoubleSpinBox()
        self._weight.setRange(0.1, 1000.0)
        self._weight.setDecimals(1)
        self._weight.setSuffix(" g")
        self._carat = QComboBox()
        for c in _CARATS:
            self._carat.addItem(c.upper(), c)
        self._making = QDoubleSpinBox()
        self._making.setRange(0.0, 40.0)
        self._making.setDecimals(1)
        self._making.setSuffix(" % making")
        for col, (label, widget) in enumerate((("Weight", self._weight), ("Purity", self._carat),
                                              ("Making charge", self._making))):
            name = QLabel(label)
            name.setObjectName("rowSub")
            grid.addWidget(name, 0, col)
            grid.addWidget(widget, 1, col)
            widget.setMinimumWidth(140)
        calc_btn = QPushButton("Calculate")
        calc_btn.setProperty("variant", "primary")
        calc_btn.setCursor(Qt.PointingHandCursor)
        calc_btn.clicked.connect(self._calculate)
        grid.addWidget(calc_btn, 1, 3)
        self._total = QLabel("")
        self._total.setWordWrap(True)
        self._total.setStyleSheet("font-size: 15px;")
        grid.addWidget(self._total, 2, 0, 1, 4)
        layout.addWidget(calc)

        layout.addSpacing(10)
        layout.addWidget(section("Cities"))
        self._cities = QVBoxLayout()
        self._cities.setSpacing(1)
        layout.addLayout(self._cities)

        layout.addSpacing(10)
        layout.addWidget(section("Your gold settings"))
        city_row = Row("home", "purple", "Your city", "Rates and alerts use this city")
        self._city = QComboBox()
        self._city.setMinimumWidth(200)
        city_row.trail(self._city)
        target_row = Row("star", "gold", "Alert me below", "Price per gram that counts as a good deal")
        self._target = QDoubleSpinBox()
        self._target.setRange(100.0, 100000.0)
        self._target.setDecimals(0)
        self._target.setPrefix("₹ ")
        self._target.setMinimumWidth(160)
        target_row.trail(self._target)
        save_row = Row("", "grey", "")
        save_row.title.hide()
        save_btn = save_row.trail(QPushButton("Save"))
        save_btn.setProperty("variant", "primary")
        save_btn.setCursor(Qt.PointingHandCursor)
        save_btn.clicked.connect(self._save)
        self._alerts = SwitchRow("flash", "orange", "Gold alerts and voice commands",
                                 "Lets Nikki check rates every hour and answer “should I buy gold?”")
        self._alerts.switch.toggled.connect(self._set_alerts)
        layout.addLayout(group([city_row, target_row, save_row, self._alerts]))

        note = QLabel("")
        note.setObjectName("rowSub")
        note.setWordWrap(True)
        note.setContentsMargins(20, 10, 20, 0)
        self._note = note
        layout.addWidget(note)
        layout.addStretch()
        outer.addWidget(_scroll(body))
        self._load_settings()

    def _load_settings(self) -> None:
        from nikki.companion import gold_opportunity as gold
        from nikki.core import settings

        cfg = gold.load_gold_config()
        self._city.blockSignals(True)
        self._city.clear()
        seen = []
        for info in gold.CITY_MARKET_DIFFERENTIALS.values():
            if info["name"] not in seen:
                seen.append(info["name"])
                self._city.addItem(info["name"])
        current = str(cfg.get("location", "Hyderabad"))
        if self._city.findText(current) < 0:
            self._city.addItem(current)
        self._city.setCurrentText(current)
        self._city.blockSignals(False)
        self._target.setValue(float(cfg.get("target_price", 8500.0)))
        self._weight.setValue(float(cfg.get("weight_grams", 8.0)))
        self._making.setValue(float(cfg.get("making_charge_pct", 10.0)))
        index = self._carat.findData(str(cfg.get("carat", "22k")).lower())
        self._carat.setCurrentIndex(max(index, 0))
        self._alerts.switch.blockSignals(True)
        self._alerts.switch.setChecked(settings.get_bool("NIKKI_GOLD_FEATURES"))
        self._alerts.switch.blockSignals(False)
        self._note.setText(gold.SIMULATION_NOTE)

    def refresh(self) -> None:
        self._built = True
        if self._busy:
            return
        self._busy = True
        self._reload.setEnabled(False)
        self._action.title.setText("Checking the market…")

        def run() -> None:
            from nikki.companion import gold_opportunity as gold

            try:
                data = gold.analyze_gold_opportunity()
            except Exception as exc:
                data = {"error": str(exc)}
            self._signals.analysed.emit(data)

        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        threading.Thread(target=run, name="hub-gold", daemon=True).start()

    def _show(self, data: dict) -> None:
        self._busy = False
        self._reload.setEnabled(True)
        if "error" in data:
            self._action.title.setText("Couldn't check gold rates right now.")
            self._action.sub.setText(data["error"])
            self._action.sub.show()
            return
        self._data = data
        car = data["carat"].upper()
        self._where.setText(f"{data['location']}  ·  {car}")
        self._price.setText(f"{_money(data['current_price'])} /g")
        if data.get("price_is_live"):
            self._source.setText("Live rate")
        elif data.get("live_blocked"):
            from nikki.core.permissions import PERMISSION_METADATA

            title = PERMISSION_METADATA["network_lookup"]["title"]
            self._source.setText(f"Live rate off: turn on '{title}' in Settings. Showing the usual rate")
        else:
            self._source.setText("Live rate unavailable, showing the usual rate")
        score = data.get("smart_buy_score") or {}
        self._score.setText(f"{score.get('score', '--')}")
        self._category.setText(f"Buy score  ·  {score.get('category', '')}")
        action = str(data.get("suggested_action", "")).replace("💰", "").strip()
        self._action.title.setText(action or "No suggestion right now.")
        alerts = data.get("notifications") or []
        self._action.sub.setText(alerts[0].get("message", "") if alerts and isinstance(alerts[0], dict) else "")
        self._action.sub.setVisible(bool(self._action.sub.text()))
        trend = data.get("trend_30d") or []
        self._spark.set_values(trend)
        if trend:
            self._range.setText(f"Low {_money(min(trend))}   ·   High {_money(max(trend))}   ·   simulated history")

        _clear(self._rates)
        rates = data.get("carat_rates") or {}
        rows = [Row("star", "gold", c.upper(), "") for c in _CARATS if c in rates]
        for row, c in zip(rows, [c for c in _CARATS if c in rates]):
            row.trail(QLabel(_money(rates[c]))).setStyleSheet("font-size: 16px; font-weight: 600;")
        regroup(rows)
        for row in rows:
            self._rates.addWidget(row)

        _clear(self._cities)
        rows = []
        for city in sorted(data.get("city_comparison") or [], key=lambda c: c["price_per_gram"]):
            row = Row("", "grey", city["city"], city.get("notes", ""))
            row.trail(QLabel(_money(city["price_per_gram"]))).setStyleSheet("font-size: 15px; font-weight: 600;")
            rows.append(row)
        regroup(rows)
        for row in rows:
            self._cities.addWidget(row)
        self._calculate()

    def _calculate(self) -> None:
        from nikki.companion import gold_opportunity as gold

        carat = self._carat.currentData() or "22k"
        rate = None
        if self._data:
            rate = (self._data.get("carat_rates") or {}).get(carat)
        if rate is None:
            self._total.setText("Rates are still loading.")
            return
        calc = gold.calculate_gold_total(weight_grams=self._weight.value(), price_per_gram=rate, carat=carat,
                                         location=self._city.currentText(), making_charge_pct=self._making.value())
        self._total.setText(
            f"<b style='font-size:22px'>{_money(calc['grand_total'])}</b>"
            f"<span style='color:{M['onv']}'>  ·  gold {_money(calc['metal_value'])}"
            f"  ·  making {_money(calc['making_charge_amount'])}  ·  GST {_money(calc['gst_amount'])}"
            f"  ·  hallmark {_money(calc['hallmark_fee'])}  ·  {_money(calc['effective_per_gram'])} per gram</span>")

    def _save(self) -> None:
        from nikki.companion import gold_opportunity as gold

        gold.save_gold_config({
            "location": self._city.currentText(),
            "target_price": float(self._target.value()),
            "weight_grams": float(self._weight.value()),
            "making_charge_pct": float(self._making.value()),
            "carat": self._carat.currentData() or "22k",
        })
        self.refresh()

    def _set_alerts(self, on: bool) -> None:
        from nikki.core import settings

        settings.save("NIKKI_GOLD_FEATURES", on)

