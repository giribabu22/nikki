from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from nikki.ui.ui_rows import ExpandRow, LinkRow, Row, phrase_label, regroup, search_field, section

TRY_SKYDIVE = (
    ("window", "blue", "Open Calculator", "Opens the app. Try the next two on it."),
    ("window", "teal", "Snap Calculator to the left", "Moves its window to the left half of the screen."),
    ("window", "teal", "Close Calculator", "Closes its window."),
    ("screen", "blue", "Take a screenshot", "Saves a picture of your screen."),
    ("speaker", "green", "Volume up", "Turns your PC's sound up a step. “Volume down” turns it down."),
    ("flash", "orange", "Set brightness to 60", "Changes your screen brightness."),
    ("palette", "teal", "Set overlay text color to yellow", "Changes the color of the hints she shows on screen."),
    ("flash", "green", "Set agent cursor speed to slow", "Her pointer moves slower during desktop tasks."),
    ("screen", "grey", "Clear the overlay", "Removes any hints she has drawn on screen."),
)


def _custom_try_path():
    from nikki.core.config import DATA_DIR

    return DATA_DIR / "custom_try_prompts.json"


def _custom_tries(win) -> QWidget:
    from nikki.core.save import load_json, save_json_atomic

    container = QWidget()
    layout = QVBoxLayout(container)
    controls = QHBoxLayout()
    win.custom_try_input = QLineEdit(placeholderText="Enter a prompt")
    win.custom_try_input.setMaxLength(500)
    try_now = QPushButton("Try Now")
    win.custom_try_save_btn = QPushButton("Save to My Tries")
    for widget in (win.custom_try_input, try_now, win.custom_try_save_btn):
        controls.addWidget(widget)
    layout.addLayout(controls)
    status = QLabel()
    layout.addWidget(status)
    saved_rows = QVBoxLayout()
    layout.addLayout(saved_rows)
    path = _custom_try_path()
    stored = load_json(path, [])
    prompts = [p for p in stored if isinstance(p, str) and p.strip()] if isinstance(stored, list) else []

    def update(items):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            save_json_atomic(path, items)
        except OSError:
            status.setText("Could not save your prompts.")
            return
        prompts[:] = items
        status.clear()
        render()

    def render():
        while saved_rows.count():
            saved_rows.takeAt(0).widget().deleteLater()
        for prompt in prompts:
            row = Row("tasks", "teal", prompt, "")
            run = _try_button("Try", prompt)
            run.clicked.connect(lambda _=False, p=prompt: win._execute_guide_prompt(p))
            remove = _try_button("Remove", prompt)
            remove.clicked.connect(lambda _=False, p=prompt: update([item for item in prompts if item != p]))
            row.trail(run)
            row.trail(remove)
            saved_rows.addWidget(row)

    def try_prompt():
        prompt = win.custom_try_input.text().strip()
        if prompt:
            win._execute_guide_prompt(prompt)

    def save_prompt():
        prompt = win.custom_try_input.text().strip()
        if prompt and prompt not in prompts:
            update([*prompts, prompt])

    try_now.clicked.connect(try_prompt)
    win.custom_try_input.returnPressed.connect(try_prompt)
    win.custom_try_save_btn.clicked.connect(save_prompt)
    render()
    return container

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

NEW_IN_NIKKI = (
    ("speaker", "orange", "Silent mode",
     "She keeps listening and doing what you ask, but answers in text instead of out loud. "
     "Say “speak again” to hear her. Also in the right-click menu and Settings."),
    ("chat", "teal", "నమస్కారం నిక్కీ, ఎలా ఉన్నావు?",
     "Talk in Telugu or Hindi too: she answers in your language. Choose what she listens for "
     "under “Languages she understands” (AI Brain)."),
    ("tasks", "purple", "Open Notepad, then snap it to the right",
     "Several steps in one sentence, with “AI decides every request” on (AI Brain). "
     "She checks each step really worked and tries once more if not."),
    ("list", "teal", "List browser tabs", "Switch, open, close and reopen tabs in your own browser by voice."),
    ("note", "orange", "Open the book Atomic Habits", "Finds the book on Google Books and opens it."),
    ("calendar", "teal", "Help me plan today", "A plan for the rest of today. Add goals with “my goal is to…”."),
    ("bulb", "orange", "How is my learning going?", "Start with “I want to learn Python” for exercises, progress and gaps."),
    ("moves", "pink", "Sit on the window", "Move her by voice: follow me, sit on the chair, get down."),
    ("warning", "orange", "Stop everything",
     "Stops every task and waiting approval at once. Ctrl+Alt+Shift+X does the same from any app."),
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
    "several": ("tasks", "purple"), "windows": ("window", "blue"), "developer": ("bug", "grey"),
    "plans": ("calendar", "teal"), "learning": ("bulb", "orange"), "moving": ("moves", "purple"),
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


def try_text(phrase: str) -> str:
    first = phrase.split(" / ")[0]
    first = re.sub(r"\(.*?\)", "", first).replace("*", "")
    return re.sub(r"\s+", " ", first).strip()


def prefill(win, phrase: str) -> None:
    text = try_text(phrase)
    win.tabs.setCurrentIndex(0)
    box = win._chat_input
    box.setText(text)
    box.setFocus()
    hole = re.search(r"<[^>]+>", text)
    if hole:
        box.setSelection(hole.start(), hole.end() - hole.start())
    else:
        box.end(False)


def _try_button(label: str, prompt: str, tip: str = "") -> QPushButton:
    go = QPushButton(label)
    go.setProperty("variant", "text")
    go.setCursor(Qt.PointingHandCursor)
    go.setAccessibleName(f"{label}: {prompt}")
    if tip:
        go.setToolTip(tip)
    return go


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
                    if label is not None:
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
            visible = title_hit or any(hits)
            if visible and hasattr(widget, "fill"):
                widget.fill()
            for (label, _), hit in zip(phrases, hits):
                if label is not None:
                    label.setVisible(title_hit or hit)
            widget.setVisible(visible)
            if isinstance(widget, ExpandRow):
                widget.set_open(visible)
            shown += visible
        self.label.setVisible(shown > 0)
        regroup([w for w, _, _ in self.rows])
        return shown


def _phrase_line(phrase: str, note: str, on_try, tip: str = "") -> QWidget:
    label = phrase_label(phrase, note)
    if on_try is None:
        return label
    box = QWidget()
    line = QHBoxLayout(box)
    line.setContentsMargins(0, 0, 0, 0)
    line.setSpacing(8)
    line.addWidget(label, 1)
    go = _try_button("Try", phrase, tip or "Puts it in the chat box. Fill in any <part>, then press Enter.")
    go.clicked.connect(lambda _=False, p=phrase: on_try(p))
    line.addWidget(go, 0, Qt.AlignTop)
    return box


def _expand(icon: str, tone: str, title: str, lines: list[str], count_word: str,
            on_try=None, tip: str = "") -> tuple[ExpandRow, list]:
    sub = f"{len(lines)} {count_word}" if count_word else ""
    row = ExpandRow(icon, tone, title, sub)
    entries = [split_phrase(line) for line in lines]
    phrases: list = [(None, f"{phrase} {note}".lower()) for phrase, note in entries]

    def fill() -> None:
        if row.body_layout.count():
            return
        for i, (phrase, note) in enumerate(entries):
            widget = _phrase_line(phrase, note, on_try, tip=tip)
            row.body_layout.addWidget(widget)
            phrases[i] = (widget, phrases[i][1])

    row.fill = fill
    row.toggled.connect(lambda on: fill() if on else None)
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
    setup = LinkRow("restart", "purple", "Run the setup again", "Permissions, microphone and downloads, step by step")
    setup.clicked.connect(win.run_onboarding)
    start.add(setup, "")
    for _emoji, title, desc in ui_onboarding.HOW_TO_TALK:
        icon, tone = _TALK_ICONS.get(title, ("help", "grey"))
        start.add(Row(icon, tone, title, desc.format(hotkey=win._talk_hotkey_label())), "")
    blocks.append(start)

    for heading, items in (("New in Nikki", NEW_IN_NIKKI), ("Try saying", TRY_SAYING),
                           ("Voice & desktop control examples", TRY_SKYDIVE)):
        tries = _Block(heading, layout)
        for icon, tone, prompt, note in items:
            row = Row(icon, tone, f"“{prompt}”", note)
            go = _try_button("Try", prompt, "Sends it to Nikki now")
            go.clicked.connect(lambda _=False, p=prompt: win._execute_guide_prompt(p))
            row.trail(go)
            tries.add(row, f"{prompt} {note}")
        blocks.append(tries)

    from nikki.ui.ui_hub_shell import SETTINGS_INDEX, TASKS_INDEX

    desktop = blocks[-1]
    for label, subtitle, index in (
        ("Voice & desktop controls", "Open voice controls, desktop actions, and allowed apps.", TASKS_INDEX),
        ("Overlay & task controls", "Configure the floating live bar and screen overlays.", SETTINGS_INDEX),
    ):
        link = LinkRow("screen", "teal", label, subtitle)
        link.clicked.connect(lambda _=False, page=index: win.tabs.setCurrentIndex(page))
        desktop.add(link, label)
    custom = _Block("Try & Add Your Own", layout)
    custom.add(_custom_tries(win), "try add your own custom prompts")
    blocks.append(custom)

    from nikki.ui.ui_agent_tasks import TASK_CATEGORIES

    categories = _Block("Computer-use examples", layout)
    for cat_title, (cat_desc, cat_examples) in TASK_CATEGORIES.items():
        icon, tone = section_icon(cat_title)
        row, phrases = _expand(
            icon,
            tone,
            cat_title,
            [f"{ex} -- {cat_desc}" if i == 0 else ex for i, ex in enumerate(cat_examples)],
            "examples" if len(cat_examples) != 1 else "example",
            on_try=lambda p: win._execute_guide_prompt(p),
            tip="Sends it directly to Nikki using the same route as chat and voice.",
        )
        categories.add(row, f"{cat_title} {cat_desc}", phrases)
    categories.add(
        Row(
            "shield",
            "orange",
            "What works & what asks first",
            "Web tasks work in the browser you have open, and desktop tasks in your open apps, both on Windows for now. "
            "Multi-step tasks need a smart AI connected in AI setup and matching permissions. Sensitive actions (payments, deletes, passwords, final submits) always ask you first.",
        ),
        "what works what asks first verified capabilities limits unsupported permissions",
    )
    blocks.append(categories)

    voice = _Block("Things you can say", layout)
    for title, lines in HELP_SECTIONS:
        icon, tone = section_icon(title)
        row, phrases = _expand(icon, tone, title, lines, "things to say" if len(lines) != 1 else "thing to say",
                               on_try=lambda p: prefill(win, p))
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

    brain = _Block("Without an AI connected", layout)
    works, works_p = _expand("check", "green", "Works right away",
                             [f"{t} -- {d}" for _i, t, d in ui_onboarding.WORKS_WITHOUT_BRAIN], "")
    works.sub.setText("Built-in commands work even offline. Open-ended questions let you know when AI is off.")
    works.sub.show()
    brain.add(works, "works right away without a brain basic mode offline", works_p)
    needs, needs_p = _expand("lock", "orange", "Extra features with an AI",
                             [f"{t} -- {d}" for _i, t, d in ui_onboarding.NEEDS_BRAIN], "")
    brain.add(needs, "extra features unlocks with a brain", needs_p)
    connect = LinkRow("brain", "pink", "Connect an AI", "Gemini, ChatGPT, Claude, or a free private AI on this PC")
    connect.clicked.connect(lambda: win.tabs.setCurrentIndex(2))
    brain.add(connect, "connect an ai brain gemini chatgpt claude ollama cloud key")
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
