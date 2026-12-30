"""The Hub's AI Brain page styled after BUA Dive's Settings UI:
a header bar (Refresh models / Save), 5 segmented sub-tabs
(Model | Voice | Controls | Providers | Updates), provider pill bar,
Model ID + Reasoning Effort toggle, dynamic quick model pills,
auth/CLI status row, and all existing Nikki brain/voice/memory widgets.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from nikki.ai import cli_brain
from nikki.ui import ui_buadive_providers as bp
from nikki.ui.ui_material import M, IconBadge, glyph_icon
from nikki.ui.ui_rows import Row, SwitchRow, group, regroup, repolish, scroll_page, section

# Kept as module constant for any external callers referencing the 5 legacy labels.
PROVIDERS = tuple(label for _idx, _slug, label in bp.API_PROVIDER_COMBO_ITEMS)


SUB_TABS = ("Model", "Voice", "Controls", "Providers", "Updates")


class _FlowLayout(QLayout):
    """Lightweight wrapping layout so provider and model pills never clip."""

    def __init__(self, parent: QWidget | None = None, margin: int = 0, hspacing: int = 6, vspacing: int = 6) -> None:
        super().__init__(parent)
        self._items: list = []
        self._hspacing = hspacing
        self._vspacing = vspacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Orientation(0))

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_height = 0
        for item in self._items:
            w = item.sizeHint().width()
            h = item.sizeHint().height()
            next_x = x + w + self._hspacing
            if next_x - self._hspacing > eff.right() + 1 and line_height > 0:
                x = eff.x()
                y += line_height + self._vspacing
                next_x = x + w + self._hspacing
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), item.sizeHint()))
            x = next_x
            line_height = max(line_height, h)
        return y + line_height - rect.y() + m.bottom()


def _bua_css() -> str:
    from PySide6.QtGui import QColor

    m = M
    is_dark = m["bg"].lower() == "#050505"
    solid_hover = (
        QColor(m["primary"]).lighter(118).name()
        if is_dark
        else QColor(m["primary"]).darker(115).name()
    )
    solid_pressed = QColor(m["primary"]).darker(115 if is_dark else 130).name()
    track_bg = m["low"] if is_dark else m["high"]
    tab_hover = m["high"] if is_dark else m["highest"]
    tab_checked_border = m["outline"] if is_dark else m["ov"]
    seg_checked_bg = m["high"] if is_dark else m["con"]
    seg_checked_border = "transparent" if is_dark else m["ov"]
    action_outline_bg = m["high"] if is_dark else m["con"]
    action_outline_hover = m["highest"] if is_dark else m["high"]
    return f"""
QFrame#buaTabBar {{
    background: {track_bg};
    border: 1px solid {m['ov']};
    border-radius: 10px;
}}
QPushButton[buaTab="true"] {{
    background: transparent;
    color: {m['onv']};
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 8px 14px;
    font-size: 13px;
    font-weight: 500;
    min-height: 18px;
}}
QPushButton[buaTab="true"]:hover {{
    color: {m['on']};
    background: {tab_hover};
}}
QPushButton[buaTab="true"]:checked {{
    background: {m['con']};
    color: {m['on']};
    border: 1px solid {tab_checked_border};
    font-weight: 600;
}}
QFrame#buaCard {{
    background: {m['con']};
    border: 1px solid {m['ov']};
    border-radius: 14px;
}}
QFrame#buaCard QLineEdit {{
    min-height: 22px;
    padding: 7px 12px;
}}
QLabel#buaCardTitle {{
    font-size: 15px;
    font-weight: 600;
    color: {m['on']};
}}
QLabel#buaFieldLabel {{
    font-size: 12px;
    font-weight: 500;
    color: {m['onv']};
}}
QPushButton[buaPill="true"] {{
    background: {m['high']};
    color: {m['onv']};
    border: 1px solid {m['ov']};
    border-radius: 8px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 500;
    min-height: 18px;
}}
QPushButton[buaPill="true"]:hover {{
    color: {m['on']};
    background: {tab_hover};
    border-color: {m['outline']};
}}
QPushButton[buaPill="true"]:checked {{
    background: {m['sc']};
    color: {m['on_sc']};
    border: 1px solid {m['primary']};
    font-weight: 600;
}}
QPushButton[buaModelChip="true"] {{
    background: {m['high']};
    color: {m['onv']};
    border: 1px solid {m['ov']};
    border-radius: 7px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 500;
    min-height: 16px;
}}
QPushButton[buaModelChip="true"]:hover {{
    color: {m['on']};
    background: {tab_hover};
    border-color: {m['outline']};
}}
QPushButton[buaModelChip="true"]:checked {{
    background: {m['sc']};
    color: {m['on_sc']};
    border: 1px solid {m['primary']};
    font-weight: 600;
}}
QFrame#buaSegTrack {{
    background: {track_bg};
    border: 1px solid {m['ov']};
    border-radius: 8px;
}}
QPushButton[buaSeg="true"] {{
    background: transparent;
    color: {m['onv']};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 6px 14px;
    font-size: 12px;
    font-weight: 500;
    min-height: 18px;
}}
QPushButton[buaSeg="true"]:hover {{
    color: {m['on']};
    background: {tab_hover};
}}
QPushButton[buaSeg="true"]:checked {{
    background: {seg_checked_bg};
    color: {m['on']};
    border: 1px solid {seg_checked_border};
    font-weight: 600;
}}
QPushButton[buaAction="outline"] {{
    background: {action_outline_bg};
    color: {m['on']};
    border: 1px solid {m['ov']};
    border-radius: 9px;
    padding: 7px 14px;
    font-size: 13px;
    font-weight: 600;
    min-height: 18px;
}}
QPushButton[buaAction="outline"]:hover {{
    background: {action_outline_hover};
    border-color: {m['outline']};
}}
QPushButton[buaAction="solid"] {{
    background: {m['primary']};
    color: {m['on_primary']};
    border: none;
    border-radius: 9px;
    padding: 7px 18px;
    font-size: 13px;
    font-weight: 600;
    min-height: 18px;
}}
QPushButton[buaAction="solid"]:hover {{
    background: {solid_hover};
}}
QPushButton[buaAction="solid"]:pressed {{
    background: {solid_pressed};
}}
QFrame#buaBannerFrame[buaBanner="info"] {{
    background: {m['high']};
    border: 1px solid {m['ov']};
    border-radius: 8px;
}}
QFrame#buaBannerFrame[buaBanner="ok"] {{
    background: {m['green_c']};
    border: 1px solid {m['green']};
    border-radius: 8px;
}}
QFrame#buaBannerFrame[buaBanner="info"] QLabel {{
    color: {m['on']};
    font-size: 12px;
    background: transparent;
    border: none;
}}
QFrame#buaBannerFrame[buaBanner="ok"] QLabel {{
    color: {m['green']};
    font-size: 12px;
    background: transparent;
    border: none;
}}
"""


def _button(text: str, variant: str = "", icon: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setCursor(Qt.PointingHandCursor)
    if variant:
        button.setProperty("variant", variant)
    if icon:
        color = M["on_primary"] if variant == "primary" else M["primary"] if variant == "text" else M["on_sc"]
        button.setIcon(glyph_icon(icon, color, 16))
    return button


def _bua_action_button(text: str, kind: str) -> QPushButton:
    btn = QPushButton(text)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setProperty("buaAction", kind)
    btn.setProperty("pill", True)  # prevent ui_material._restyle from forcing pill radius
    return btn


def _field_row(icon: str, tone: str, title: str, field: QWidget, *extra: QWidget) -> Row:
    row = Row(icon, tone, title)
    field.setMinimumWidth(240)
    row.trail(field)
    for widget in extra:
        row.trail(widget)
    return row


def _progress() -> QProgressBar:
    bar = QProgressBar()
    bar.setTextVisible(False)
    bar.setFixedHeight(8)
    bar.setVisible(False)
    return bar


def _box(layout) -> QWidget:
    holder = QWidget()
    layout.setContentsMargins(0, 0, 0, 0)
    holder.setLayout(layout)
    return holder


def _header(win) -> QWidget:
    bar = QWidget()
    line = QHBoxLayout(bar)
    line.setContentsMargins(2, 0, 2, 0)
    line.setSpacing(12)

    win._hub_overview_lbl = QLabel("Choose how Nikki works on this computer.")
    win._hub_overview_lbl.setObjectName("rowSub")
    win._hub_overview_lbl.setWordWrap(True)
    line.addWidget(win._hub_overview_lbl, 1, Qt.AlignVCenter)

    win._refresh_models_btn = _bua_action_button("Refresh models", "outline")
    win._refresh_models_btn.setToolTip("Refresh installed local models, CLI provider status, and component checks")
    win._refresh_models_btn.clicked.connect(win._on_refresh_models_and_providers)
    line.addWidget(win._refresh_models_btn, 0, Qt.AlignVCenter)

    win._save_llm_btn = _bua_action_button("Save", "solid")
    win._save_llm_btn.setToolTip("Save model, provider, reasoning effort, and key settings")
    win._save_llm_btn.clicked.connect(win._on_save_llm_config)
    line.addWidget(win._save_llm_btn, 0, Qt.AlignVCenter)
    return bar


def _tab_bar(win, stack: QStackedWidget) -> QFrame:
    frame = QFrame()
    frame.setObjectName("buaTabBar")
    line = QHBoxLayout(frame)
    line.setContentsMargins(3, 3, 3, 3)
    line.setSpacing(2)
    win._brain_subtab_group = QButtonGroup(frame)
    win._brain_subtab_group.setExclusive(True)
    win._brain_subtab_buttons = {}
    for idx, label in enumerate(SUB_TABS):
        btn = QPushButton(label)
        btn.setCheckable(True)
        btn.setProperty("buaTab", "true")
        btn.setProperty("pill", True)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        btn.clicked.connect(lambda _=False, i=idx: stack.setCurrentIndex(i))
        win._brain_subtab_group.addButton(btn, idx)
        win._brain_subtab_buttons[label.lower()] = btn
        line.addWidget(btn, 1)
    win._brain_subtab_buttons["model"].setChecked(True)
    stack.currentChanged.connect(
        lambda i: win._brain_subtab_group.button(i).setChecked(True)
        if win._brain_subtab_group.button(i) is not None else None
    )
    return frame


def _ollama_card(win) -> QFrame:
    card = QFrame()
    card.setObjectName("card")
    col = QVBoxLayout(card)
    col.setContentsMargins(20, 16, 20, 18)
    col.setSpacing(12)
    top = QHBoxLayout()
    top.setSpacing(12)
    top.addWidget(IconBadge("flash", "green", 40))
    win._ollama_status_lbl = QLabel("Ollama: checking…")
    win._ollama_status_lbl.setObjectName("rowTitle")
    win._ollama_status_lbl.setWordWrap(True)
    top.addWidget(win._ollama_status_lbl, 1)
    col.addLayout(top)
    hint = QLabel("You run Ollama yourself: open its app to start it, and add models there.")
    hint.setObjectName("rowSub")
    hint.setWordWrap(True)
    col.addWidget(hint)
    return card


def populate_quick_models(win, slug: str, current_model: str = "") -> None:
    """Rebuild the quick-pick model pills directly below Model ID for `slug`."""
    holder = getattr(win, "_quick_models_holder", None)
    layout = getattr(win, "_quick_models_layout", None)
    if holder is None or layout is None:
        return
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
    win._quick_model_buttons = {}
    spec = bp.SPECS_BY_SLUG.get(slug)
    models = spec.quick_models if spec is not None else ()
    if not models:
        holder.setVisible(False)
        return
    active_model = (current_model or win._llm_model_input.text()).strip().lower()
    btn_group = QButtonGroup(holder)
    btn_group.setExclusive(True)
    for qm in models:
        chip = QPushButton(qm.label)
        chip.setCheckable(True)
        chip.setProperty("buaModelChip", "true")
        chip.setProperty("pill", True)
        chip.setCursor(Qt.PointingHandCursor)
        chip.setToolTip(qm.model_id)
        if qm.model_id.lower() == active_model:
            chip.setChecked(True)
        chip.clicked.connect(lambda _=False, mid=qm.model_id: win._on_quick_model_selected(mid))
        btn_group.addButton(chip)
        win._quick_model_buttons[qm.model_id] = chip
        layout.addWidget(chip)
    win._quick_models_btn_group = btn_group
    layout.invalidate()
    layout.activate()
    holder.updateGeometry()
    holder.setVisible(True)


def _model_card(win) -> QFrame:
    card = QFrame()
    card.setObjectName("buaCard")
    col = QVBoxLayout(card)
    col.setContentsMargins(18, 16, 18, 18)
    col.setSpacing(14)

    title = QLabel("Model")
    title.setObjectName("buaCardTitle")
    col.addWidget(title)

    # Provider pills split into easiest choices first and apps/developer tools below.
    popular_order = ("gemini", "openai", "anthropic", "ollama", "builtin")
    popular_set = set(popular_order)
    popular_specs = [bp.SPECS_BY_SLUG[s] for s in popular_order if s in bp.SPECS_BY_SLUG]
    other_specs = [spec for spec in bp.PROVIDER_SPECS if spec.slug not in popular_set]

    win._provider_pill_group = QButtonGroup(card)
    win._provider_pill_group.setExclusive(True)
    win._provider_pill_buttons = {}

    def _add_pill(spec, flow: _FlowLayout) -> None:
        pill = QPushButton(spec.label)
        pill.setCheckable(True)
        pill.setProperty("buaPill", "true")
        pill.setProperty("pill", True)
        pill.setCursor(Qt.PointingHandCursor)
        pill.setToolTip(spec.transport_note or spec.label)
        pill.clicked.connect(lambda _=False, s=spec.slug: win._on_provider_pill_clicked(s))
        win._provider_pill_group.addButton(pill)
        win._provider_pill_buttons[spec.slug] = pill
        flow.addWidget(pill)

    pop_lbl = QLabel("Popular (easiest)")
    pop_lbl.setObjectName("buaFieldLabel")
    col.addWidget(pop_lbl)
    popular_flow = _FlowLayout(hspacing=6, vspacing=6)
    for spec in popular_specs:
        _add_pill(spec, popular_flow)
    col.addLayout(popular_flow)

    more_lbl = QLabel("Apps & developer tools")
    more_lbl.setStyleSheet(f"font-size: 11px; font-weight: 500; color: {M['outline']};")
    col.addWidget(more_lbl)
    other_flow = _FlowLayout(hspacing=6, vspacing=6)
    for spec in other_specs:
        _add_pill(spec, other_flow)
    col.addLayout(other_flow)

    # Model + Thinking depth row
    fields_row = QHBoxLayout()
    fields_row.setSpacing(14)

    model_col = QVBoxLayout()
    model_col.setSpacing(6)
    model_lbl = QLabel("Model")
    model_lbl.setObjectName("buaFieldLabel")
    model_col.addWidget(model_lbl)
    model_input_line = QHBoxLayout()
    model_input_line.setSpacing(8)
    win._llm_model_input = QLineEdit()
    win._llm_model_input.setPlaceholderText("Pick one below, or type a name")
    win._llm_model_input.textChanged.connect(win._on_model_id_edited)
    model_input_line.addWidget(win._llm_model_input, 1)
    win._detect_models_btn = _button("Pick", "text", "search")
    win._detect_models_btn.setToolTip("Find the models installed in Ollama or LM Studio")
    win._detect_models_btn.clicked.connect(win._on_fetch_local_models)
    model_input_line.addWidget(win._detect_models_btn)
    model_col.addLayout(model_input_line)
    fields_row.addLayout(model_col, 1)

    effort_col = QVBoxLayout()
    effort_col.setSpacing(6)
    effort_lbl = QLabel("Thinking depth")
    effort_lbl.setObjectName("buaFieldLabel")
    effort_lbl.setToolTip("Higher thinks longer for harder questions on supported cloud AIs")
    effort_col.addWidget(effort_lbl)
    seg_track = QFrame()
    seg_track.setObjectName("buaSegTrack")
    seg_line = QHBoxLayout(seg_track)
    seg_line.setContentsMargins(3, 3, 3, 3)
    seg_line.setSpacing(2)
    win._effort_buttons = {}
    for key, label in bp.REASONING_EFFORTS:
        seg = QPushButton(label)
        seg.setCheckable(True)
        seg.setProperty("buaSeg", "true")
        seg.setProperty("pill", True)
        seg.setCursor(Qt.PointingHandCursor)
        seg.setToolTip(f"Set thinking depth to {label} (higher thinks longer for harder questions)")
        seg.clicked.connect(lambda _checked=False, k=key: win._on_reasoning_effort_clicked(k))
        win._effort_buttons[key] = seg
        seg_line.addWidget(seg)
    effort_col.addWidget(seg_track)
    fields_row.addLayout(effort_col, 0)
    col.addLayout(fields_row)

    # Dynamic quick model pills directly below Model ID
    win._quick_models_holder = QWidget()
    win._quick_models_layout = _FlowLayout(win._quick_models_holder, hspacing=6, vspacing=6)
    col.addWidget(win._quick_models_holder)
    win._quick_model_buttons = {}

    # Auth / API key / CLI detection row
    win._provider_auth_row = QWidget()
    auth_line = QHBoxLayout(win._provider_auth_row)
    auth_line.setContentsMargins(0, 0, 0, 0)
    auth_line.setSpacing(8)
    win._api_key_input = QLineEdit()
    win._api_key_input.setEchoMode(QLineEdit.Password)
    win._api_key_input.setPlaceholderText("Not needed for Ollama")
    win._api_key_input.setMinimumWidth(220)
    win._api_key_input.textChanged.connect(lambda _t: win._refresh_key_status_ui())
    auth_line.addWidget(win._api_key_input, 1)
    win._get_key_btn = _button("Get a key", "text", "open")
    win._get_key_btn.setToolTip("Open the provider's API key page")
    win._get_key_btn.clicked.connect(win._on_open_provider_key_url)
    auth_line.addWidget(win._get_key_btn)
    win._clear_key_btn = _bua_action_button("Clear key", "outline")
    win._clear_key_btn.setToolTip("Remove the saved API key from Nikki's encrypted store")
    win._clear_key_btn.clicked.connect(win._on_clear_api_key)
    auth_line.addWidget(win._clear_key_btn)
    win._key_status_lbl = QLabel("")
    win._key_status_lbl.setObjectName("rowSub")
    auth_line.addWidget(win._key_status_lbl)
    col.addWidget(win._provider_auth_row)

    # CLI provider status banner (shown when user inspects Antigravity/Codex/Claude/Cursor/OpenCode/Grok/Kiro/Pi)
    win._cli_banner_holder = QWidget()
    cli_col = QVBoxLayout(win._cli_banner_holder)
    cli_col.setContentsMargins(0, 0, 0, 0)
    cli_col.setSpacing(8)
    cli_col.setSizeConstraint(QLayout.SetMinimumSize)
    cli_auth_line = QHBoxLayout()
    cli_auth_line.setContentsMargins(0, 0, 0, 0)
    cli_auth_line.setSpacing(10)
    win._cli_auth_chip = QLabel("Checking")
    win._cli_auth_chip.setProperty("chip", "off")
    cli_auth_line.addWidget(win._cli_auth_chip, 0, Qt.AlignVCenter)
    win._cli_auth_account_lbl = QLabel("")
    win._cli_auth_account_lbl.setObjectName("rowSub")
    win._cli_auth_account_lbl.setWordWrap(True)
    cli_auth_line.addWidget(win._cli_auth_account_lbl, 1, Qt.AlignVCenter)
    win._cli_check_login_btn = _bua_action_button("Check login", "outline")
    win._cli_check_login_btn.setToolTip("Run the CLI's read-only auth status command")
    win._cli_check_login_btn.clicked.connect(win._on_check_selected_cli_login)
    cli_auth_line.addWidget(win._cli_check_login_btn, 0, Qt.AlignVCenter)
    win._cli_sign_in_btn = _bua_action_button("Sign in", "outline")
    win._cli_sign_in_btn.setToolTip("Launch this CLI's official login command")
    win._cli_sign_in_btn.clicked.connect(lambda: win._on_cli_auth_action("login"))
    cli_auth_line.addWidget(win._cli_sign_in_btn, 0, Qt.AlignVCenter)
    win._cli_sign_out_btn = _bua_action_button("Sign out", "outline")
    win._cli_sign_out_btn.setToolTip("Sign out of this CLI after confirmation")
    win._cli_sign_out_btn.clicked.connect(lambda: win._on_cli_auth_action("logout"))
    cli_auth_line.addWidget(win._cli_sign_out_btn, 0, Qt.AlignVCenter)
    open_providers = _bua_action_button("View providers", "outline")
    open_providers.clicked.connect(lambda: win._brain_stack.setCurrentIndex(3))
    cli_auth_line.addWidget(open_providers, 0, Qt.AlignVCenter)
    cli_col.addLayout(cli_auth_line)
    win._cli_banner_frame = QFrame()
    win._cli_banner_frame.setObjectName("buaBannerFrame")
    win._cli_banner_frame.setProperty("buaBanner", "info")
    win._cli_banner_frame.setMinimumHeight(42)
    banner_line = QHBoxLayout(win._cli_banner_frame)
    banner_line.setContentsMargins(12, 8, 12, 8)
    win._cli_banner_lbl = QLabel("")
    win._cli_banner_lbl.setWordWrap(True)
    win._cli_banner_lbl.setMinimumHeight(24)
    banner_line.addWidget(win._cli_banner_lbl)
    cli_col.addWidget(win._cli_banner_frame)
    win._cli_banner_holder.setVisible(False)
    col.addWidget(win._cli_banner_holder)

    # Bottom status / test row inside card
    foot = QHBoxLayout()
    foot.setSpacing(10)
    win._llm_feedback_lbl = QLabel("Choose an AI above, then press Test connection and Save.")
    win._llm_feedback_lbl.setObjectName("rowSub")
    win._llm_feedback_lbl.setWordWrap(True)
    foot.addWidget(win._llm_feedback_lbl, 1)
    win._test_llm_btn = _button("Test connection", "", "sync")
    win._test_llm_btn.clicked.connect(win._on_test_llm_connection)
    foot.addWidget(win._test_llm_btn)
    col.addLayout(foot)

    return card


def _model_tab(win) -> QWidget:
    body = QWidget()
    col = QVBoxLayout(body)
    col.setContentsMargins(0, 0, 10, 16)
    col.setSpacing(10)

    col.addWidget(_model_card(win))

    win._ollama_card = _ollama_card(win)
    col.addWidget(win._ollama_card)

    # Keep the combo synchronized as the single source of truth for API/local providers.
    win._llm_provider_combo = QComboBox()
    for _idx, slug, label in bp.API_PROVIDER_COMBO_ITEMS:
        win._llm_provider_combo.addItem(label, slug)
    win._llm_provider_combo.currentIndexChanged.connect(win._on_llm_provider_changed)

    win._response_length_combo = QComboBox()
    win._response_length_combo.addItem("Short (1-2 sentences)", "short")
    win._response_length_combo.addItem("Medium", "balanced")
    win._response_length_combo.addItem("Detailed", "detailed")
    win._response_length_combo.activated.connect(
        lambda _i: win._persist_env_value("NIKKI_RESPONSE_LENGTH", win._response_length_combo.currentData() or "short"))

    win._llm_url_input = QLineEdit()
    win._llm_url_input.setPlaceholderText("http://127.0.0.1:11434/v1")

    win._llm_backend_combo = QComboBox()
    win._llm_backend_combo.addItem("Use the brain chosen above", "cloud")
    win._llm_backend_combo.addItem("Use the built-in brain", "local")
    win._llm_backend_combo.addItem("Brain above, built-in as backup", "hybrid")

    provider_row = _field_row("brain", "purple", "Active brain", win._llm_provider_combo)
    provider_row.sub.show()
    win._active_brain_row = provider_row
    label_other_brain(win, "")
    length_row = _field_row("note", "teal", "Reply length", win._response_length_combo)
    url_row = _field_row("open", "grey", "Server address", win._llm_url_input)
    backup_row = _field_row("shield", "grey", "Backup brain", win._llm_backend_combo)
    builtin_row = Row("flash", "pink", "Built-in brain", "Built-in brain: off")
    win._local_brain_status_lbl = builtin_row.sub
    win._toggle_local_brain_btn = builtin_row.trail(_button("Start"))
    win._toggle_local_brain_btn.clicked.connect(win._on_toggle_local_brain)
    win._advanced_chk = QCheckBox()
    advanced_row = SwitchRow("settings", "grey", "Advanced settings",
                             "Server address, backup brain and built-in brain", switch=win._advanced_chk)

    rows = [provider_row, length_row, url_row, backup_row, builtin_row, advanced_row]
    win._brain_rows = rows
    col.addWidget(section("Connection & preferences"))
    col.addLayout(group(rows))
    win._advanced_widgets = [url_row, win._llm_url_input, backup_row]
    win._builtin_brain_widgets = [builtin_row]

    col.addStretch()

    win._advanced_chk.toggled.connect(lambda _on: win._apply_advanced())
    win._llm_provider_combo.currentIndexChanged.connect(lambda _i: win._apply_advanced())
    return scroll_page(body)


def _status_row(icon: str, tone: str, title: str, status: str) -> Row:
    row = Row(icon, tone, title, status)
    row.sub.setAttribute(Qt.WA_TransparentForMouseEvents, False)
    return row


def _memory(win, col: QVBoxLayout) -> None:
    col.addWidget(section("Memory"))
    win._embed_recall_chk = QCheckBox()
    win._embed_recall_chk.setChecked(os.getenv("NIKKI_EMBED_RECALL", "false").strip().lower() == "true")
    win._embed_recall_chk.toggled.connect(lambda val: win._persist_env_toggle("NIKKI_EMBED_RECALL", val))
    recall = SwitchRow("history", "purple", "Recall past conversations",
                       "Runs privately on this PC", switch=win._embed_recall_chk)
    model = _status_row("download", "blue", "Memory model", "Checking…")
    win._embed_status_lbl = model.sub
    win._embed_download_btn = model.trail(_button("Download · 87 MB"))
    win._embed_download_btn.clicked.connect(win._on_download_embed_model)
    col.addLayout(group([recall, model]))


_STT_MODES = (
    ("whisper", "base.en", "cpu", "Local: base.en (CPU, fast)"),
    ("whisper", "small.en", "cpu", "Local: small.en (CPU, clearer)"),
    ("whisper", "small.en", "cuda", "Local: small.en (GPU, fast & clear)"),
    ("whisper", "medium.en", "cuda", "Local: medium.en (GPU, most accurate)"),
    ("google", "", "", "Cloud: Google Web Speech"),
)


def stt_mode_index() -> int:
    backend = os.getenv("NIKKI_STT_BACKEND", "google").strip().lower()
    model = os.getenv("NIKKI_STT_MODEL", "base.en").strip()
    device = os.getenv("NIKKI_STT_DEVICE", "cpu").strip().lower()
    if backend == "google":
        return len(_STT_MODES) - 1
    for i, (b, m, d, _l) in enumerate(_STT_MODES):
        if b == "whisper" and m == model and d == device:
            return i
    return 0


_STT_LANGUAGES = (
    ("en", "English"),
    ("en,hi", "English and Hindi"),
    ("en,te", "English and Telugu"),
    ("en,te,hi", "English, Telugu and Hindi"),
    ("auto", "Any language"),
)


def stt_language_index() -> int:
    current = os.getenv("NIKKI_STT_LANGUAGE", "").strip().lower().replace(" ", "") or "en"
    for i, (code, _label) in enumerate(_STT_LANGUAGES):
        if code == current:
            return i
    return -1


def stt_language_status() -> str:
    from nikki.core import language
    from nikki.interaction import stt

    wanted = language.listen_languages(stt.STT_LANGUAGE)
    if language.english_only(wanted):
        return "English only"
    heard = "any language" if wanted is None else ", ".join(language.name(code) for code in wanted)
    engine = "Google" if stt.STT_BACKEND == "google" else f"Whisper {stt.STT_MODEL}"
    return f"Listening for {heard} with {engine}; she answers in the language you use"


def _stt_languages(win) -> Row:
    row = _status_row("chat", "teal", "Languages she understands", stt_language_status())
    win._stt_language_lbl = row.sub
    win._stt_language_combo = QComboBox()
    for _code, label in _STT_LANGUAGES:
        win._stt_language_combo.addItem(label)
    index = stt_language_index()
    if index < 0:
        win._stt_language_combo.addItem(os.getenv("NIKKI_STT_LANGUAGE", "").strip())
        index = win._stt_language_combo.count() - 1
    win._stt_language_combo.setCurrentIndex(index)

    def _on_language(i: int) -> None:
        if i < 0 or i >= len(_STT_LANGUAGES):
            return
        persist = getattr(win, "_persist_env_value", None)
        if persist is not None:
            persist("NIKKI_STT_LANGUAGE", _STT_LANGUAGES[i][0])
        from nikki.interaction import stt

        stt.reload_config()
        row.sub.setText(stt_language_status())

    win._stt_language_combo.currentIndexChanged.connect(_on_language)
    row.trail(win._stt_language_combo)
    return row


def _voice(win, col: QVBoxLayout) -> None:
    col.addWidget(section("Speaking and listening"))
    voice = _status_row("speaker", "pink", "Nikki's voice", "Checking…")
    win._tts_status_lbl = voice.sub
    win._tts_download_btn = voice.trail(_button("Download"))
    win._tts_download_btn.clicked.connect(win._on_download_tts)
    win._tts_test_btn = voice.trail(_button("Test", "text", "speaker"))
    win._tts_test_btn.clicked.connect(win._on_test_voice)
    stt_row = _status_row("mic", "green", "Understanding your speech", "Checking…")
    win._stt_status_lbl = stt_row.sub
    win._stt_mode_combo = QComboBox()
    for _b, _m, _d, label in _STT_MODES:
        win._stt_mode_combo.addItem(label)
    win._stt_mode_combo.setCurrentIndex(stt_mode_index())

    def _on_stt_mode(i: int) -> None:
        if i < 0 or i >= len(_STT_MODES):
            return
        b, m, d, label = _STT_MODES[i]
        persist = getattr(win, "_persist_env_value", None)
        if persist is not None:
            persist("NIKKI_STT_BACKEND", b)
            if m:
                persist("NIKKI_STT_MODEL", m)
            if d:
                persist("NIKKI_STT_DEVICE", d)
        from nikki.interaction import stt

        stt.reload_config()
        sync = getattr(win, "_sync_stt_widgets", None)
        if callable(sync):
            sync()
        win._stt_status_lbl.setText(f"Switched to {label}")

    win._stt_mode_combo.currentIndexChanged.connect(_on_stt_mode)
    stt_row.trail(win._stt_mode_combo)
    win._stt_download_btn = stt_row.trail(_button("Download"))
    win._stt_download_btn.clicked.connect(win._on_download_stt)
    col.addLayout(group([voice, stt_row, _stt_languages(win)]))
    win._tts_progress = _progress()
    win._stt_progress = _progress()
    col.addWidget(win._tts_progress)
    col.addWidget(win._stt_progress)
    note = QLabel("Your voice is turned into text on this PC and never sent online. "
                  "Until her voice is downloaded, Nikki uses the Windows voice.")
    note.setObjectName("rowSub")
    note.setWordWrap(True)
    col.addWidget(note)


def _voice_tab(win) -> QWidget:
    body = QWidget()
    col = QVBoxLayout(body)
    col.setContentsMargins(0, 0, 10, 16)
    col.setSpacing(8)
    _voice(win, col)
    col.addSpacing(8)
    _memory(win, col)
    col.addStretch()
    return scroll_page(body)


def _extras(win, col: QVBoxLayout) -> QWidget:
    box = QVBoxLayout()
    box.setSpacing(8)
    box.addWidget(section("Extra components"))
    deps = _status_row("repair", "orange", "Missing components", "Ready")
    deps.sub.setText("Only needed if Nikki says something is missing. No typing commands.")
    win._deps_status_lbl = deps.sub
    install = deps.trail(_button("Install", "primary"))
    install.clicked.connect(win._on_run_bootstrapper)
    box.addLayout(group([deps]))
    win._deps_progress = _progress()
    box.addWidget(win._deps_progress)
    holder = _box(box)
    col.addWidget(holder)
    return holder


def _controls_tab(win) -> QWidget:
    body = QWidget()
    col = QVBoxLayout(body)
    col.setContentsMargins(0, 0, 10, 16)
    col.setSpacing(8)
    from nikki.ui import ui_hub_runtime

    ui_hub_runtime.add_section(win, col)
    col.addSpacing(8)
    from nikki.ui import ui_hub_routing

    ui_hub_routing.add_section(win, col)
    col.addSpacing(8)
    win._advanced_widgets.append(_extras(win, col))
    col.addStretch()
    return scroll_page(body)


def _providers_tab(win) -> QWidget:
    body = QWidget()
    col = QVBoxLayout(body)
    col.setContentsMargins(0, 0, 10, 16)
    col.setSpacing(8)

    head = QHBoxLayout()
    head.setContentsMargins(0, 0, 2, 0)
    head.addWidget(section("Direct AI connections"), 1)
    refresh = _bua_action_button("Check again", "outline")
    refresh.clicked.connect(lambda: win._refresh_cli_providers_status())
    head.addWidget(refresh)
    col.addLayout(head)

    api_rows = []
    win._provider_status_chips = {}
    win._provider_status_rows = {}
    for spec in bp.PROVIDER_SPECS:
        if spec.kind == "cli":
            continue
        row = Row("brain" if spec.kind == "local" else "open", "blue" if spec.kind == "api" else "green",
                  spec.label, spec.transport_note)
        chip = QLabel("Available")
        chip.setProperty("chip", "ok")
        row.trail(chip)
        win._provider_status_chips[spec.slug] = chip
        win._provider_status_rows[spec.slug] = row
        use_btn = _bua_action_button("Select", "outline")
        use_btn.clicked.connect(lambda _=False, s=spec.slug: _select_provider_from_tab(win, s))
        row.trail(use_btn)
        api_rows.append(row)
    col.addLayout(group(api_rows))

    col.addSpacing(8)
    col.addWidget(section("Apps on this computer"))
    cli_rows = []
    win._cli_provider_rows = {}
    for spec in bp.PROVIDER_SPECS:
        if spec.kind != "cli":
            continue
        row = Row("tasks", "grey", f"{spec.label} ({spec.cli_binary})", "Checking this computer…")
        chip = QLabel("Checking")
        chip.setProperty("chip", "off")
        row.trail(chip)
        sign_in_btn = _bua_action_button("Sign in", "outline")
        sign_in_btn.clicked.connect(lambda _=False, s=spec.slug: win._on_cli_auth_action("login", slug=s))
        sign_in_btn.hide()
        row.trail(sign_in_btn)
        inspect_btn = _bua_action_button("Select" if cli_brain.can_chat(spec.slug) else "Inspect", "outline")
        inspect_btn.clicked.connect(lambda _=False, s=spec.slug: _select_provider_from_tab(win, s))
        row.trail(inspect_btn)
        win._cli_provider_rows[spec.slug] = (row, chip)
        win._cli_provider_signin_btns = getattr(win, "_cli_provider_signin_btns", {})
        win._cli_provider_signin_btns[spec.slug] = sign_in_btn
        cli_rows.append(row)
    col.addLayout(group(cli_rows))
    note = QLabel(
        "Nikki can talk through Antigravity, Claude and Codex with the sign-in you already have. She runs their own "
        "program with its tools switched off and never reads its sign-in tokens. The others show sign-in status only."
    )
    note.setObjectName("rowSub")
    note.setWordWrap(True)
    col.addWidget(note)
    col.addStretch()
    return scroll_page(body)


def label_other_brain(win, signed_in_label: str) -> None:
    """The server and key settings belong to the second brain while a
    signed-in app does the talking."""
    row = getattr(win, "_active_brain_row", None)
    if row is None:
        return
    if signed_in_label:
        row.title.setText("Other brain")
        row.sub.setText(f"For computer control, and for replies when {signed_in_label} can't answer")
    else:
        row.title.setText("Active brain")
        row.sub.setText("Where Nikki sends requests: on this PC, or a cloud API with your key")


def _select_provider_from_tab(win, slug: str) -> None:
    if hasattr(win, "_brain_stack"):
        win._brain_stack.setCurrentIndex(0)
    win._on_provider_pill_clicked(slug)


def format_cli_auth_chip(status: bp.CliAuthStatus | None, installed_path: str | None) -> tuple[str, str, str]:
    """Return (chip_text, chip_level, account_summary) for a CLI provider."""
    if status is not None:
        if status.state == "signed_in":
            who = status.account or status.detail or "Active local CLI session"
            return "Signed in", "ok", who
        if status.state == "signed_out":
            return "Not signed in", "warn", status.detail or "Run the CLI's login command to sign in"
        if status.state == "timeout":
            return "Timed out", "warn", status.detail or "Auth status check timed out"
        if status.state == "error":
            return "Check failed", "warn", status.detail or "Auth status check failed"
        if status.state == "not_installed":
            return "Not found", "off", "Not installed on this computer"
        return "Installed", "off", status.detail or "Installed on this computer"
    if installed_path:
        return "Installed", "off", f"Found at {installed_path} · click Check login"
    return "Not found", "off", "Not installed on this computer"


def refresh_cli_rows(win, detected: dict[str, str | None], auth_map: dict[str, bp.CliAuthStatus] | None = None) -> None:
    rows = getattr(win, "_cli_provider_rows", None) or {}
    signin_btns = getattr(win, "_cli_provider_signin_btns", None) or {}
    auth_map = auth_map or getattr(win, "_last_cli_auth", None) or {}
    chosen = cli_brain.selected()
    in_use = chosen.slug if chosen is not None else ""
    for slug, (row, chip) in rows.items():
        path = detected.get(slug)
        spec = bp.SPECS_BY_SLUG[slug]
        status = auth_map.get(slug)
        chip_text, chip_level, summary = format_cli_auth_chip(status, path)
        if path or (status is not None and status.binary_path):
            resolved = path or (status.binary_path if status else "")
            row.sub.setText(f"{summary} · {resolved}")
        else:
            row.sub.setText(f"{spec.cli_binary} is not installed on this computer")
        chip.setText("In use" if slug == in_use and chip_level != "warn" else chip_text)
        chip.setProperty("chip", chip_level)
        repolish(chip)
        btn = signin_btns.get(slug)
        if btn is not None:
            can_login = bool(path and spec.login_args and (status is None or status.state != "signed_in"))
            btn.setVisible(can_login)


def refresh_api_provider_rows(win, active_slug: str, api_statuses: dict[str, bp.ProviderAuthStatus] | None = None) -> None:
    """Update API/local provider rows and chips with unified auth/readiness status."""
    chips = getattr(win, "_provider_status_chips", None) or {}
    rows = getattr(win, "_provider_status_rows", None) or {}
    for slug, chip in chips.items():
        spec = bp.SPECS_BY_SLUG.get(slug)
        status = (api_statuses or {}).get(slug)
        row = rows.get(slug)
        if row is not None and status is not None and status.detail:
            row.sub.setText(status.detail)
        elif row is not None and spec is not None:
            row.sub.setText(spec.transport_note)
        if slug == active_slug:
            chip.setText("Active")
            chip.setProperty("chip", "ok")
        elif status is not None and status.state in ("configured", "local_ready"):
            chip.setText("Ready" if status.state == "local_ready" else "Key set")
            chip.setProperty("chip", "ok")
        elif status is not None and status.state == "missing_key":
            chip.setText("No key")
            chip.setProperty("chip", "off")
        elif status is not None and status.state == "local_offline":
            chip.setText("Offline")
            chip.setProperty("chip", "off")
        else:
            chip.setText("Available")
            chip.setProperty("chip", "off")
        repolish(chip)


def _updates_tab(win) -> QWidget:
    from nikki.core import updater, version

    body = QWidget()
    col = QVBoxLayout(body)
    col.setContentsMargins(0, 0, 10, 16)
    col.setSpacing(10)

    col.addWidget(section("Application updates"))
    state = updater.load_state()
    last_checked = str(state.get("last_checked") or "Never")
    feed = os.getenv("NIKKI_UPDATE_URL", "").strip()
    sub = f"Current version {version.APP_VERSION} · Last checked: {last_checked}"
    row = Row("sync", "blue", f"{version.APP_NAME} v{version.APP_VERSION}", sub)
    win._update_status_lbl = row.sub
    win._check_updates_btn = _bua_action_button("Check for updates", "outline")
    win._check_updates_btn.clicked.connect(win._on_check_updates_clicked)
    row.trail(win._check_updates_btn)
    feed_row = Row(
        "open",
        "grey",
        "Update feed",
        feed if feed else "No NIKKI_UPDATE_URL configured — automatic update checks are off.",
    )
    win._update_feed_lbl = feed_row.sub
    col.addLayout(group([row, feed_row]))
    note = QLabel(
        "Updates are downloaded only over HTTPS and verified with SHA-256 (and Ed25519 when configured) "
        "before Nikki creates a pre-update data backup."
    )
    note.setObjectName("rowSub")
    note.setWordWrap(True)
    col.addWidget(note)
    col.addStretch()
    return scroll_page(body)


def build(win) -> QWidget:
    root = QWidget()
    root.setObjectName("buaSettingsRoot")
    root.setProperty("preserve_radius", True)
    root.setProperty("material_native", True)
    root.setStyleSheet(_bua_css())

    outer = QVBoxLayout(root)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(12)

    outer.addWidget(_header(win))

    stack = QStackedWidget()
    win._brain_stack = stack
    outer.addWidget(_tab_bar(win, stack))

    stack.addWidget(_model_tab(win))
    stack.addWidget(_voice_tab(win))
    stack.addWidget(_controls_tab(win))
    stack.addWidget(_providers_tab(win))
    stack.addWidget(_updates_tab(win))
    outer.addWidget(stack, 1)

    win._apply_advanced()
    return root


def regroup_rows(win) -> None:
    rows = getattr(win, "_brain_rows", None)
    if rows:
        regroup(rows)
