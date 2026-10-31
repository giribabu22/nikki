"""Tests for nikki/automation/ui_intents.py (M9 Phases 3-5): parsing, routing
next to the existing intents, confirm-by-voice for clicking and typing
(through the real REGISTRY, confirm thread and commands.handle("yes")), the
off switch, policy refusals reaching speech, the audit trail, and the
confirm_voice / confirm_prompt additions to IntentRegistry.dispatch."""
from types import SimpleNamespace

import pytest

from nikki.ai.threads import ThreadStore
from nikki.automation import commands, ui_automation, ui_intents
from nikki.automation.ui_automation import UIResult
from nikki.core.intents import REGISTRY, ActionResult, Intent, IntentRegistry, Risk
from nikki.interaction import tts
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo

NOTEPAD = WindowInfo(101, "*card pin 1234 - Notepad", "notepad.exe", 4242, "Notepad", False)
PAINT = WindowInfo(102, "untitled - Paint", "mspaint.exe", 4243, "MSPaintApp", False)
REAL_CLICK = ui_automation.click_control  # captured before any test replaces it


class _Bus:
    def __init__(self):
        self.events = []

    def publish(self, name, **payload):
        self.events.append((name, payload))


class _Journal:
    def __init__(self):
        self.entries = []

    def record(self, kind, summary, data=None, now=None):
        self.entries.append((kind, summary, dict(data or {})))


@pytest.fixture
def desk(monkeypatch):
    """Feature on, a Notepad and a Paint window open, speech captured, and the
    four ui_automation actions replaced by recorders."""
    monkeypatch.setenv("NIKKI_UI_AUTOMATION", "true")
    monkeypatch.delenv("NIKKI_UI_APPS", raising=False)
    monkeypatch.setattr(ui_automation, "available", lambda: True)
    windows = {"notepad": [NOTEPAD], "paint": [PAINT]}
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: windows.get(q.lower(), []))
    live = {w.hwnd: w for ws in windows.values() for w in ws}  # what's on screen now, by handle
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: live.get(hwnd))
    spoken = []
    monkeypatch.setattr(tts, "say", lambda text, **_kw: spoken.append(text))
    calls = []

    def recorder(name, result):
        def fake(*args, **kwargs):
            calls.append((name, args, kwargs))
            return result
        return fake

    control = {"name": "Save", "control_type": "MenuItem"}
    monkeypatch.setattr(ui_automation, "click_control",
                        recorder("click", UIResult(True, "Clicked Save.", True, {"control": control})))
    monkeypatch.setattr(ui_automation, "type_into_control",
                        recorder("type", UIResult(True, "Typed it into Text editor.", True,
                                                  {"control": {"name": "Text editor", "control_type": "Document"},
                                                   "chars": 11})))
    monkeypatch.setattr(ui_automation, "read_control",
                        recorder("read", UIResult(True, "Read Text editor.", True, {"value": "buy milk"})))
    monkeypatch.setattr(ui_automation, "list_controls", recorder("list", UIResult(True, "", True, {"controls": [
        {"name": "card pin 1234. Modified.", "control_type": "TabItem"},
        {"name": "File", "control_type": "MenuItem"},
        {"name": "Edit", "control_type": "MenuItem"},
        {"name": "Settings", "control_type": "Button"},
    ], "truncated": False})))
    bus = _Bus()
    thread_store = ThreadStore()
    thread_store.attach_bus(bus)
    state = SimpleNamespace(bus=bus, threads=thread_store, muted=False, journal=_Journal())
    return SimpleNamespace(state=state, spoken=spoken, calls=calls, bus=bus, live=live)


def _say(desk, text):
    commands.handle(text, None, desk.state)


# -- Parsing -----------------------------------------------------------------


@pytest.mark.parametrize("text, expected", [
    ("Click Save in Notepad.", {"target": "Save", "window": "Notepad"}),
    ("click the save button in notepad", {"target": "save", "window": "notepad"}),
    ("press on Close Tab in VS Code", {"target": "Close Tab", "window": "VS Code"}),
    ("click this in notepad", None),
    ("click save", None),
])
def test_parse_click(text, expected):
    assert ui_intents.parse_click(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("type Hello World into notepad", ("Hello World", None, "notepad", False)),
    ('type "I live in Delhi" into the search box in file explorer', ("I live in Delhi", "search box", "file explorer", False)),
    ("type see you at 5 in notepad", ("see you at 5", None, "notepad", False)),
    ("replace the text in notepad with Dear team, hi", ("Dear team, hi", None, "notepad", True)),
])
def test_parse_type(text, expected):
    parsed = ui_intents.parse_type(text)
    assert (parsed["text"], parsed["target"], parsed["window"], parsed["replace"]) == expected


def test_parse_read_main_text_and_named_field():
    assert ui_intents.parse_read("read what's in notepad") == {"target": None, "window": "notepad"}
    assert ui_intents.parse_read("read the address bar in explorer") == {"target": "address bar", "window": "explorer"}


@pytest.mark.parametrize("text, intent", [
    ("what can I click in notepad", "UI_LIST_CONTROLS"),
    ("read the address bar in explorer", "UI_READ_CONTROL"),
    ("click save in notepad", "UI_CLICK_CONTROL"),
    ("type hello into notepad", "UI_TYPE_INTO"),
    ("replace the text in notepad with hello", "UI_TYPE_INTO"),
    ("click this", "GAZE_CLICK"),
    ("read clipboard", "CLIPBOARD_READ"),
    ("open notepad", "OPEN_APP"),
])
def test_routing_next_to_existing_intents(desk, text, intent):
    assert REGISTRY.match(text)[0].name == intent


def test_unknown_app_phrase_is_not_claimed(desk):
    match = REGISTRY.match("read the news in hindi")
    assert match is None or not match[0].name.startswith("UI_")


# -- Clicking: asks first, even by voice -------------------------------------


def test_click_by_voice_asks_first_then_clicks_on_yes(desk):
    _say(desk, "click save in notepad")
    assert desk.calls == []
    assert desk.spoken[-1] == "Should I click save in Notepad?"
    _say(desk, "yes")
    assert [c[0] for c in desk.calls] == ["click"]
    _name, args, kwargs = desk.calls[0]
    assert args[0] == NOTEPAD and args[1] == "save" and kwargs["allow_destructive"] is False
    assert desk.spoken[-1] == "Clicked Save."
    done = [p for e, p in desk.bus.events if e == "action_done"]
    assert done and done[-1]["intent"] == "ui_click" and done[-1]["detail"] == "Save in Notepad"


def test_click_cancelled_by_no_never_clicks(desk):
    _say(desk, "click save in notepad")
    _say(desk, "no")
    assert desk.calls == []


def test_destructive_click_warns_and_allows_only_what_was_said(desk):
    _say(desk, "click close tab in notepad")
    assert desk.spoken[-1] == "Should I click close tab in Notepad? That one might not be undoable."
    _say(desk, "yes")
    assert desk.calls[0][2]["allow_destructive"] is True


# -- Typing --------------------------------------------------------------------


def test_type_asks_with_the_text_and_keeps_its_case(desk):
    _say(desk, "type Hello World into notepad")
    assert desk.spoken[-1] == 'Should I type "Hello World" into Notepad?'
    _say(desk, "yes")
    _name, args, kwargs = desk.calls[0]
    assert args[1:] == (None, "Hello World") and kwargs["replace"] is False


def test_replace_says_so_in_the_question(desk):
    _say(desk, "replace the text in notepad with Dear team")
    assert desk.spoken[-1] == 'Should I replace everything in Notepad with "Dear team"?'
    _say(desk, "yes")
    assert desk.calls[0][2]["replace"] is True


def test_audit_trail_records_length_not_text(desk):
    _say(desk, "type Hello World into notepad")
    _say(desk, "yes")
    kind, summary, data = desk.state.journal.entries[-1]
    assert kind == "action" and summary == "ui_type_into in Notepad"
    assert data["chars"] == 11 and data["app"] == "notepad.exe" and data["ok"] is True
    assert "Hello World" not in repr(data) and "card pin" not in repr(data)


# -- Reading and listing (LOW: no question) -------------------------------------


def test_list_runs_without_asking_and_never_speaks_notepad_tab_names(desk):
    _say(desk, "what can I click in notepad")
    assert [c[0] for c in desk.calls] == ["list"]
    assert desk.spoken[-1] == "I can see 4 things in Notepad, like Settings, File, Edit."
    assert "card pin" not in desk.spoken[-1]


def test_read_speaks_the_value(desk):
    _say(desk, "read what's in notepad")
    assert desk.calls[0][1][1] is None
    assert desk.spoken[-1] == "Notepad says: buy milk"


# -- Off switch and policy -------------------------------------------------------


def test_feature_off_explains_instead_of_asking(desk, monkeypatch):
    monkeypatch.setenv("NIKKI_UI_AUTOMATION", "false")
    _say(desk, "click save in notepad")
    assert desk.spoken[-1] == ui_intents.OFF_MESSAGE
    assert desk.calls == []
    assert desk.state.threads.active() is None


def test_unlisted_app_is_refused_without_a_question(desk, monkeypatch):
    # The real click_control, so the refusal comes from the policy check.
    monkeypatch.setattr(ui_automation, "click_control", REAL_CLICK)
    _say(desk, "click brush in paint")
    assert "not set up to work inside Mspaint" in desk.spoken[-1]
    assert desk.state.threads.active() is None


def test_window_not_open(desk):
    _say(desk, "what can I click in vs code")
    assert desk.spoken[-1] == "I don't see vs code open."


# -- IntentRegistry: confirm_voice / confirm_prompt -----------------------------


def _registry(**intent_kwargs):
    ran = []
    registry = IntentRegistry()
    registry.register(Intent(name="X", risk=Risk.MEDIUM, matcher=["do x"],
                             handler=lambda *a, **k: ran.append(1) or ActionResult(intent="X"),
                             **intent_kwargs))
    state = SimpleNamespace(bus=None, threads=None)
    return registry, state, ran


def test_plain_medium_intent_still_runs_by_voice_without_asking(desk):
    registry, state, ran = _registry()
    assert registry.dispatch(state, "do x", source="voice").intent == "X"
    assert ran == [1]


def test_confirm_voice_asks_by_voice(desk):
    registry, state, ran = _registry(confirm_voice=True)
    assert registry.dispatch(state, "do x", source="voice").intent == "CONFIRM_REQUIRED"
    assert ran == []


def test_confirm_prompt_none_skips_the_question(desk):
    registry, state, ran = _registry(confirm_voice=True, confirm_prompt=lambda t, m: None)
    assert registry.dispatch(state, "do x", source="voice").intent == "X"


def test_failing_confirm_prompt_still_asks(desk):
    def broken(_t, _m):
        raise RuntimeError("boom")

    registry, state, ran = _registry(confirm_voice=True, confirm_prompt=broken)
    res = registry.dispatch(state, "do x", source="voice")
    assert res.intent == "CONFIRM_REQUIRED" and ran == []



# -- Audit fixes (2026-10-31) -----------------------------------------------------

REAL_SAY = tts.say  # the real say, with the no-voice-model path conftest sets up


def test_read_aloud_value_never_enters_conversation_history(desk, monkeypatch):
    monkeypatch.setattr(tts, "say", REAL_SAY)
    recorded = []
    listener = lambda text, mood=None, priority=None: recorded.append(text)  # noqa: E731
    tts.add_said_listener(listener)
    try:
        _say(desk, "read what's in notepad")
    finally:
        tts.remove_said_listener(listener)
    assert tts.last_said == "Notepad says: buy milk"  # spoken in full...
    assert recorded == ["(read the text in Notepad aloud)"]  # ...recorded without the value


def test_unverified_click_is_not_reported_as_success(desk, monkeypatch):
    monkeypatch.setattr(ui_automation, "click_control", lambda *a, **k: UIResult(
        True, "I clicked Save, but I couldn't see anything change.", False,
        {"control": {"name": "Save", "control_type": "Button"}}))
    _say(desk, "click save in notepad")
    _say(desk, "yes")
    assert desk.spoken[-1] == "I clicked Save, but I couldn't see anything change."
    assert not [p for e, p in desk.bus.events if e == "action_done"]
    _kind, _summary, data = desk.state.journal.entries[-1]
    assert data["ok"] is True and data["verified"] is False  # audit keeps both facts


def test_window_that_changed_before_yes_is_not_acted_on(desk):
    _say(desk, "type Hello into notepad")
    desk.live[NOTEPAD.hwnd] = WindowInfo(NOTEPAD.hwnd, "*my other note - Notepad", "notepad.exe",
                                         NOTEPAD.pid, "Notepad", False)  # switched tabs
    _say(desk, "yes")
    assert desk.calls == []
    assert desk.spoken[-1].startswith("Notepad changed since I asked")


def test_window_that_closed_before_yes_is_not_acted_on(desk):
    _say(desk, "click save in notepad")
    del desk.live[NOTEPAD.hwnd]
    _say(desk, "yes")
    assert desk.calls == []
    assert desk.spoken[-1] == "That window closed since I asked, so I didn't do anything."


def test_question_says_which_window_when_several_are_open(desk, monkeypatch):
    second = WindowInfo(103, "b.txt - Notepad", "notepad.exe", 4250, "Notepad", False)
    monkeypatch.setattr(win32_windows, "find_windows",
                        lambda q: [NOTEPAD, second] if q.lower() == "notepad" else [])
    desk.live[second.hwnd] = second
    _say(desk, "click save in notepad")
    assert desk.spoken[-1] == "Should I click save in the Notepad window in front?"
    _say(desk, "yes")
    assert desk.calls[0][1][0] == NOTEPAD  # the front one, as asked


def test_nod_confirms_a_ui_action_like_a_spoken_yes(desk):
    _say(desk, "click save in notepad")
    REGISTRY.get("CONFIRM").handler(desk.state, "")  # what GESTURE_NOD maps to
    assert [c[0] for c in desk.calls] == ["click"]


def test_shake_cancels_a_ui_action(desk):
    _say(desk, "click save in notepad")
    REGISTRY.get("CANCEL").handler(desk.state, "")  # what GESTURE_SHAKE maps to
    assert desk.calls == []


def test_spoken_listing_leaves_out_the_folder_path_and_title(desk, monkeypatch):
    explorer = WindowInfo(110, "Taxes 2026 - File Explorer", "explorer.exe", 4260, "CabinetWClass", False)
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [explorer] if "explorer" in q.lower() else [])
    desk.live[explorer.hwnd] = explorer
    crumb = "FileExplorerExtensions.BreadcrumbBarItemControl"
    monkeypatch.setattr(ui_automation, "list_controls", lambda *a, **k: UIResult(True, "", True, {
        "window": explorer.title, "truncated": False, "controls": [
            {"name": "prem", "control_type": "SplitButton", "class_name": crumb},
            {"name": "Taxes 2026", "control_type": "SplitButton", "class_name": crumb},
            {"name": 'Refresh "Taxes 2026" (F5)', "control_type": "Button"},
            {"name": "Back", "control_type": "Button"},
        ]}))
    _say(desk, "what can I click in file explorer")
    assert "prem" not in desk.spoken[-1] and "Taxes" not in desk.spoken[-1]
    assert "Back" in desk.spoken[-1]
