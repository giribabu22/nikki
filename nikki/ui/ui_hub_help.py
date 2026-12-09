from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from nikki.ui.ui_rows import ExpandRow, LinkRow, Row, phrase_label, regroup, search_field, section

TRY_SAYING = (
    ("screen", "blue", "Look at my screen and tell me what you see",
     "She reads the active window, browser tab or terminal."),
    ("flash", "green", "Check my CPU load, RAM usage, and battery", "A quick report on how your PC is doing."),
    ("tasks", "teal", "Check my WiFi status and ping google.com", "Tests your internet and finds Windows problems."),
    ("folder", "orange", "Organize my Downloads folder", "Sorts files into folders, after asking you first."),
    ("tasks", "blue", "Research the best budget earbuds, then open the second link",
     "She reads real pages, cites them, and takes follow-ups. Hub › Tasks shows every link."),
    ("calendar", "blue", "What's the weather today?", "The forecast for your home city."),
    ("music", "pink", "Play chill lo-fi study beats on YouTube", "Music, hands-free."),
    ("timer", "teal", "Set a timer for 15 minutes", "She speaks up when time is up."),
    ("moves", "purple", "Sit down in your chair", "She can sit, stand, check her phone or play with her ball."),
    ("emoji", "orange", "Tell me a funny joke", "Light company while you work."),
    ("person", "purple", "Let's do a practice interview for a software job", "Questions, answers and feedback."),
)

_SECTION_ICONS = {
    "screen": ("screen", "blue"), "interview": ("person", "purple"), "games": ("games", "orange"),
    "inside apps": ("window", "teal"), "accessibility": ("access", "green"), "gesture": ("hand", "pink"),
    "hand play": ("hand", "orange"), "music": ("music", "pink"), "info": ("tasks", "blue"),
    "pc checks": ("flash", "green"), "system": ("settings", "grey"), "apps": ("folder", "orange"),
    "reminders": ("timer", "teal"), "daily": ("calendar", "blue"), "mood": ("shield", "purple"),
    "memory": ("brain", "pink"), "just talking": ("chat", "teal"), "talking to": ("chat", "blue"),
    "camera": ("camera", "orange"), "gold": ("star", "orange"), "appearance": ("palette", "pink"),
    "behavior": ("emoji", "purple"), "moves": ("moves", "teal"), "web tasks": ("tasks", "teal"),
}

_TALK_ICONS = {
    "Click Nikki": ("person", "purple"), "Talk hotkey": ("keyboard", "blue"), "Type instead": ("chat", "teal"),
    "Ask for help": ("help", "green"), "Right-click Nikki": ("list", "orange"),
}

_PRIVACY = (
    ("mic", "green", "Microphone", "Only opens after you click Nikki or press the hotkey."),
    ("speaker", "teal", "Speaker", "Choose where her voice plays on the Devices page."),
    ("camera", "orange", "Camera", "Off until you allow it. Frames stay on this PC and are never saved."),
    ("window", "blue", "Windows, browser, calendar and screen", "Each one is a separate permission you can switch off."),
)


def section_icon(title: str) -> tuple[str, str]:
    low = title.lower()
    for key, icon in _SECTION_ICONS.items():
        if low.startswith(key) or key in low:
            return icon
    return "list", "grey"


def split_phrase(text: str) -> tuple[str, str]:
    if " -- " in text:
        phrase, note = text.split(" -- ", 1)
        return phrase.strip(), note.strip()
    return text.strip(), ""


class _Block:
    def __init__(self, title: str, layout: QVBoxLayout, always: bool = False) -> None:
        self.label = section(title)
        self.box = QVBoxLayout()
        self.box.setSpacing(1)
        self.rows: list[tuple[QWidget, str, list[tuple[QLabel, str]]]] = []
        self.always = always
        layout.addSpacing(8)
        layout.addWidget(self.label)
        layout.addLayout(self.box)

    def add(self, widget: QWidget, text: str, phrases: list[tuple[QLabel, str]] | None = None) -> QWidget:
        self.box.addWidget(widget)
        self.rows.append((widget, text.lower(), phrases or []))
        return widget

    def filter(self, query: str) -> int:
        shown = 0
        for widget, text, phrases in self.rows:
            if not query:
                for label, _ in phrases:
                    label.show()
                widget.setVisible(True)
                if isinstance(widget, ExpandRow):
                    widget.set_open(False)
                shown += 1
                continue
            if self.always:
                widget.setVisible(False)
                continue
            title_hit = query in text
            hits = [query in p for _, p in phrases]
            for (label, _), hit in zip(phrases, hits):
                label.setVisible(title_hit or hit)
            visible = title_hit or any(hits)
            widget.setVisible(visible)
            if isinstance(widget, ExpandRow):
                widget.set_open(visible)
            shown += visible
        self.label.setVisible(shown > 0)
        regroup([w for w, _, _ in self.rows])
        return shown


def _expand(icon: str, tone: str, title: str, lines: list[str], count_word: str) -> tuple[ExpandRow, list]:
    sub = f"{len(lines)} {count_word}" if count_word else ""
    row = ExpandRow(icon, tone, title, sub)
    phrases = []
    for line in lines:
        phrase, note = split_phrase(line)
        label = phrase_label(phrase, note)
        row.body_layout.addWidget(label)
        phrases.append((label, f"{phrase} {note}".lower()))
    return row, phrases


def build(win) -> QWidget:
    from nikki.automation.commands import HELP_SECTIONS, MENU_HELP_SECTIONS
    from nikki.core import settings
    from nikki.ui import ui_onboarding
    from nikki.ui.ui_rows import scroll_page

    body = QWidget()
    layout = QVBoxLayout(body)
    layout.setContentsMargins(0, 0, 10, 16)
    layout.setSpacing(6)

    search = search_field("Search what Nikki can do")
    layout.addWidget(search)
    blocks: list[_Block] = []

    start = _Block("Get started", layout, always=True)
    setup = LinkRow("restart", "purple", "Run the setup again", "Mic, speaker, camera and access, step by step")
    setup.clicked.connect(win.run_onboarding)
    start.add(setup, "")
    for _emoji, title, desc in ui_onboarding.HOW_TO_TALK:
        icon, tone = _TALK_ICONS.get(title, ("help", "grey"))
        start.add(Row(icon, tone, title, desc.format(hotkey=win._talk_hotkey_label())), "")
    blocks.append(start)

    tries = _Block("Try saying", layout)
    for icon, tone, prompt, note in TRY_SAYING:
        row = Row(icon, tone, f"“{prompt}”", note)
        go = QPushButton("Try")
        go.setProperty("variant", "text")
        go.setCursor(Qt.PointingHandCursor)
        go.setAccessibleName(f"Try: {prompt}")
        go.clicked.connect(lambda _=False, p=prompt: win._execute_guide_prompt(p))
        row.trail(go)
        tries.add(row, f"{prompt} {note}")
    blocks.append(tries)

    voice = _Block("Things you can say", layout)
    for title, lines in HELP_SECTIONS:
        icon, tone = section_icon(title)
        row, phrases = _expand(icon, tone, title, lines, "things to say" if len(lines) != 1 else "thing to say")
        voice.add(row, title, phrases)
    blocks.append(voice)

    menu = _Block("In the right-click menu", layout)
    gold_on = "NIKKI_GOLD_FEATURES" in settings.SETTINGS and settings.get_bool("NIKKI_GOLD_FEATURES")
    for title, lines in MENU_HELP_SECTIONS:
        if title.startswith("Gold") and not gold_on:
            continue
        icon, tone = section_icon(title)
        row, phrases = _expand(icon, tone, title, lines, "")
        menu.add(row, title, phrases)
    blocks.append(menu)

    brain = _Block("Without an AI brain", layout)
    works, works_p = _expand("check", "green", "Works without a brain",
                             [f"{t} -- {d}" for _i, t, d in ui_onboarding.WORKS_WITHOUT_BRAIN], "")
    works.sub.setText("Every command works. Anything else gets an honest “my brain is offline”.")
    works.sub.show()
    brain.add(works, "works without a brain basic mode offline", works_p)
    needs, needs_p = _expand("lock", "orange", "Unlocks with a brain",
                             [f"{t} -- {d}" for _i, t, d in ui_onboarding.NEEDS_BRAIN], "")
    brain.add(needs, "unlocks with a brain", needs_p)
    connect = LinkRow("brain", "pink", "Connect a brain", "Ollama on this PC, or a cloud key")
    connect.clicked.connect(lambda: win.tabs.setCurrentIndex(2))
    brain.add(connect, "connect a brain ollama cloud key")
    blocks.append(brain)

    privacy = _Block("Privacy", layout)
    for icon, tone, title, desc in _PRIVACY:
        privacy.add(Row(icon, tone, title, desc), f"{title} {desc}")
    access = LinkRow("shield", "blue", "What Nikki can access", "Turn each permission on or off")
    access.clicked.connect(lambda: win.tabs.setCurrentIndex(3))
    privacy.add(access, "what nikki can access permissions")
    blocks.append(privacy)

    empty = QLabel()
    empty.setObjectName("emptyState")
    empty.setAlignment(Qt.AlignCenter)
    empty.setWordWrap(True)
    empty.hide()
    layout.addWidget(empty)
    layout.addStretch()

    def on_search(text: str) -> None:
        query = text.strip().lower()
        shown = sum(b.filter(query) for b in blocks)
        empty.setText(f"Nothing matches “{text.strip()}”. You can also ask Nikki: “what can you do?”")
        empty.setVisible(bool(query) and shown == 0)

    search.textChanged.connect(on_search)
    on_search("")
    win._help_search = search
    return scroll_page(body)
