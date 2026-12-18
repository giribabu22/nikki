"""Every registered intent, exercised: a natural phrase reaches it, and its
handler runs to completion and answers.

docs/NIKKI_SCORECARD.md is scored from this file. For each of the intents
in the registry:

  * PHRASES has at least one way a person would actually say it, and
    test_phrase_reaches_its_intent checks the router sends it there (not to
    small talk, not to a neighbouring intent);
  * test_handler_runs_and_answers runs the real handler through
    REGISTRY.dispatch in a sandbox -- the network is offline, and nothing
    touches the OS (no screen lock, app launch, key press, volume change,
    browser or camera) -- and checks it neither raises nor goes silent.
    Offline is on purpose: a weather/news/translate request with no network
    must still tell the user something.

A new intent without a phrase here fails test_every_intent_has_a_phrase.
"""
from __future__ import annotations

import subprocess
import threading
import webbrowser
from types import SimpleNamespace

import pytest
import requests

from nikki.automation import commands, route_preview
from nikki.core.intents import REGISTRY
from nikki.interaction import tts

PHRASES: dict[str, list[str]] = {
    "ABOUT_NIKKI": ["tell me about yourself"],
    "ACCESSIBILITY_OFF": ["turn off accessibility mode"],
    "ACCESSIBILITY_ON": ["turn on accessibility mode"],
    "ACCESSIBILITY_WIZARD": ["accessibility setup"],
    "ACTIVE_FIND": ["search this page for wireless earbuds"],
    "AFFECTION_STATUS": ["do you like me"],
    "AGENT_GO_BACK": ["go back in the web task"],
    "AGENT_LIST_LINKS": ["what links did your web research find"],
    "AGENT_NEXT_TASK": ["after that research the best laptops under 50000"],
    "AGENT_OPEN_LINK": ["open the second link from your research"],
    "AGENT_PAUSE": ["pause the web task"],
    "AGENT_RESUME": ["resume the web task"],
    "AGENT_STATUS": ["what's the web task status"],
    "AGENT_STEER": ["tell the web task to click the reviews tab"],
    "AGENT_STOP": ["stop the web task"],
    "STOP_EVERYTHING": ["nikki, stop everything", "emergency stop"],
    "AGENT_TAKE_CONTROL": ["take control of the web task"],
    "AGENT_TASK": ["research the best budget headphones"],
    "APOLOGY": ["sorry nikki"],
    "ASK_NIKKI": ["ask nikki why is the sky blue"],
    "BOOK_SEARCH": ["open the book atomic habits"],
    "BROWSE_BACK": ["go back"],
    "BROWSE_CLICK": ["click the first link"],
    "BROWSE_FORWARD": ["go forward"],
    "BROWSE_OPEN": ["browse to wikipedia.org"],
    "BROWSE_READ": ["read this page"],
    "BROWSE_SCROLL": ["scroll down"],
    "BYE": ["bye"],
    "CALCULATE": ["what is 12 times 7"],
    "CALIBRATE_GAZE": ["calibrate my eyes"],
    "CANCEL": ["never mind"],
    "CANCEL_REMINDER": ["cancel my reminder about stretching"],
    "CHECK_UPDATES": ["check for updates"],
    "CLEAR_HABITS": ["clear habit history"],
    "CLEAR_RELATIONSHIP": ["clear relationship history"],
    "CLIPBOARD_COPY": ["copy hello world to clipboard"],
    "CLIPBOARD_READ": ["read my clipboard"],
    "CONFIRM": ["yes"],
    "CONTINUE_FROM_YESTERDAY": ["continue from yesterday"],
    "CONVERSATIONAL_OK": ["cool"],
    "CORRECT_LAST_FACT": ["that's wrong it's blue"],
    "CREATE_PROJECT": ["create a new project called demo"],
    "CURRENCY": ["convert 100 dollars to rupees"],
    "DAY_VIEW_SHOW": ["show my day"],
    "DEFINE": ["define serendipity"],
    "DESCRIBE_MEMORY": ["what do you remember about me"],
    "DOWNLOAD_MODELS": ["download models"],
    "EPISODIC_SUMMARY": ["what have we done"],
    "EVENING_RECAP": ["evening recap"],
    "FACE_LEARN": ["learn my face"],
    "FILE_TIDY": ["tidy my downloads"],
    "FOCUS_MODE": ["focus mode for 30 minutes", "do not disturb"],
    "FORGET_ABOUT": ["forget everything about python"],
    "FORGET_ALL_MEMORY": ["clear all memory"],
    "FORGET_THIS": ["forget this"],
    "FORGET_TODAY": ["forget today"],
    "FUN_FACT": ["tell me a fun fact"],
    "GAME_GUESS_NUMBER": ["let's play guess the number"],
    "GAME_HIDE_AND_SEEK": ["play hide and seek"],
    "GAME_MEMORY_CARDS": ["play memory cards"],
    "GAME_QUICK_DRAW": ["play quick draw"],
    "GAME_REACTION_TIME": ["test my reaction time"],
    "GAME_RPS": ["play rock paper scissors", "stone paper scissors"],
    "GAME_TRIVIA": ["play trivia"],
    "GAME_WORD_GUESS": ["play word guess"],
    "GAZE_CLICK": ["click here"],
    "GAZE_FOCUS": ["switch to this window"],
    "GAZE_MOVE": ["move the cursor here"],
    "GAZE_WHAT": ["what am i looking at"],
    "GESTURE_CONTROL": ["turn on gesture control"],
    "GESTURE_PRECISION": ["precision mode"],
    "GESTURE_RECENTER": ["recenter the cursor"],
    "GESTURE_TUNE": ["make the cursor faster"],
    "GOLD_DASHBOARD": ["show the gold dashboard"],
    "GOLD_PRICE": ["what is the gold price"],
    "GOODNIGHT": ["good night nikki"],
    "GREETING_HELLO": ["hello nikki"],
    "GREETING_TIME_OF_DAY": ["good morning"],
    "GUARD_LOG": ["guard log"],
    "GUARD_MODE_OFF": ["guard mode off"],
    "GUARD_MODE_ON": ["guard mode on"],
    "HAND_PLAY": ["hand play"],
    "HAPPY_BIRTHDAY": ["happy birthday nikki"],
    "HELP": ["help"],
    "HOW_DO_YOU_FEEL": ["how do you feel"],
    "HOW_IS_YOUR_DAY": ["how is your day"],
    "INTERVIEW_STATS": ["show my interview stats"],
    "INTERVIEW_TOPICS": ["what interview topics do you have"],
    "JOKE": ["tell me a joke"],
    "LARGE_TARGET_OFF": ["large target mode off"],
    "LARGE_TARGET_ON": ["large target mode on"],
    "LIST_REMINDERS": ["what are my reminders"],
    "LOG_WATER": ["i drank water"],
    "MEDIA_NEXT": ["next song"],
    "MEDIA_PREVIOUS": ["previous song"],
    "MEETING_COLLECT": ["collect the meeting notes"],
    "MEETING_JOIN": ["join my meeting"],
    "MORNING_BRIEFING": ["morning briefing"],
    "MY_IP": ["what is my ip"],
    "NAME_TELL": ["what is your name"],
    "NEWS_TODAY": ["what's the news today"],
    "NOTE_ADD": ["take a note buy milk"],
    "OPEN_APP": ["open notepad"],
    "OPEN_EMAIL": ["open my email"],
    "OPEN_ROUTINE": ["start my routine"],
    "OPEN_WEBSITE": ["open github.com"],
    "PET_BALL": ["play ball"],
    "PET_DANCE": ["can you do dance, nikki?"],
    "PET_FOLLOW_ME": ["follow me"],
    "PET_GET_DOWN": ["get down"],
    "PET_MOVE_CORNER": ["sit in the left side corner for 40 minutes"],
    "PET_MOVE_LEFT": ["and you move left side"],
    "PET_MOVE_RIGHT": ["can you move right side?"],
    "PET_PHONE": ["use your phone"],
    "PET_SIT_CHAIR": ["sit on the chair"],
    "PET_SIT_ON_WINDOW": ["sit on the window"],
    "PET_SLEEP": ["can you sleep?"],
    "PET_STAND_UP": ["stand up"],
    "PET_STOP_FOLLOW": ["stop following me"],
    "PET_WAIT": ["can you wait for me?"],
    "PLAY_MUSIC": ["play some music", "can you play some telugu songs"],
    "PRACTICE_WEAK_TOPIC": ["practice my weak topic"],
    "PRAISE": ["good job"],
    "QUIT": ["quit"],
    "PREFERENCE_STATEMENT": ["i prefer short explanations", "for this task, don't use docker"],
    "RECALL_PREFERENCE": ["which database do i prefer", "what's my preferred browser"],
    "EXPLAIN_PREFERENCE": ["why did you choose postgresql", "which preferences did you use"],
    "REFERENCE_REPEAT": ["run that again", "repeat the previous command"],
    "REFERENCE_CONTINUE_TASK": ["continue the previous task", "continue the task we started yesterday"],
    "WORK_START": ["i'm working on the accesshub camera optimization", "let's implement authentication in nikki"],
    "WORK_PROGRESS": ["we finished the api design", "the backend step failed"],
    "WORK_PAUSE": ["let's stop here for today"],
    "WORK_CANCEL": ["drop the alms deployment task"],
    "WORK_STATUS": ["where were we", "what remains", "show my pending work"],
    "WORK_CONTINUE": ["continue where we stopped", "let's finish this", "start from where you failed"],
    "RECALL_ABOUT": ["what do you remember about python"],
    "RELATIONSHIP_STATUS": ["how is our relationship"],
    "REMEMBER_FACT": ["remember that my favourite colour is blue"],
    "REMIND_APP": ["remind me to stretch when i open chrome"],
    "REMIND_ONESHOT": ["remind me to call mom in 10 minutes"],
    "REMIND_RECURRING": ["remind me to drink water every hour"],
    "REPEAT_THAT": ["repeat that"],
    "REVISE_LAST_INTERVIEW": ["revise my last interview"],
    "SNOOZE_REMINDER": ["snooze"],
    "START_INTERVIEW": ["start a 5 minute interview"],
    "STOP_INTERVIEW": ["stop the interview"],
    "STOP_MUSIC": ["stop the music", "pause the music"],
    "SYSTEM_BATTERY": ["battery"],
    "SYSTEM_DATE": ["what's the date"],
    "SYSTEM_DISK": ["how much disk space do i have"],
    "SYSTEM_FULL_REPORT": ["full system report"],
    "SYSTEM_NETWORK": ["am i connected to the internet"],
    "SYSTEM_PHOTO": ["take a photo", "take a selfie"],
    "SYSTEM_PROCESSES": ["top processes"],
    "SYSTEM_RECORD_START": ["record my screen", "start screen recording"],
    "SYSTEM_RECORD_STOP": ["stop recording", "stop screen recording"],
    "SYSTEM_SCREENSHOT": ["take a screenshot"],
    "SYSTEM_STATUS": ["system status", "how is my cpu"],
    "SYSTEM_TIME": ["what time is it"],
    "SYSTEM_UPTIME": ["how long has my computer been on"],
    "SYSTEM_VOLUME_DOWN": ["volume down"],
    "SYSTEM_VOLUME_MUTE": ["mute the volume"],
    "SYSTEM_VOLUME_UP": ["volume up"],
    "TALK_REPORT": ["talk report"],
    "THANK_YOU": ["thank you"],
    "TIMER_SET": ["set a timer for ten minutes"],
    "TIME_AT_HOME": ["what time is it at home"],
    "TIME_IN": ["what time is it in tokyo"],
    "TODO_ADD": ["add buy milk to my todo list"],
    "TODO_DONE": ["mark buy milk as done"],
    "TOOK_BREAK": ["i took a break"],
    "TRANSLATE": ["translate hello to hindi"],
    "USER_EMPATHY": ["i'm feeling sad"],
    "USER_NAME_TELL": ["what is my name"],
    "USER_PROJECTS": ["what am i working on"],
    "VISION_ANALYZE_SCREEN": ["can you see my screen"],
    "WEATHER_CURRENT": ["what's the weather"],
    "WEATHER_LOCATION": ["what's the weather in london"],
    "WEB_GOAL": ["open amazon and search for wireless earbuds"],
    "WEB_SEARCH": ["search for python tutorials"],
    "WHAT_AM_I_DOING": ["what am i doing right now"],
    "WHAT_CAN_WE_DO_HERE": ["what can we do here"],
    "WHAT_CAN_YOU_DO": ["what can you do", "what kind of things can you do"],
    "WHAT_DID_I_DO": ["what did i do today"],
    "WHERE_DO_I_LIVE": ["where do i live"],
    "WHO_IS": ["who is elon musk"],
    "WHY_SAID_THAT": ["why did you say that"],
    "YOUTUBE_SEARCH": ["play believer on youtube"],
    "WINDOW_FOCUS": ["switch to notepad"],
    "WINDOW_CLOSE": ["close notepad"],
    "WINDOW_MINIMIZE": ["minimize notepad"],
    "WINDOW_MAXIMIZE": ["maximize notepad"],
    "WINDOW_RESTORE": ["restore notepad"],
    "WINDOW_SNAP": ["snap notepad to left"],
    "WINDOW_SAVE": ["save file in notepad"],
    "TERMINAL_EXECUTE": ["in terminal run pytest"],
    "TERMINAL_INTERRUPT": ["stop terminal"],
    "DESKTOP_BROWSER_TAB": ["switch to github tab in chrome"],
    "DESKTOP_BROWSER_NEW_TAB": ["open a new tab in chrome"],
    "DESKTOP_BROWSER_CLOSE_TAB": ["close this tab"],
    "DESKTOP_BROWSER_REFRESH": ["refresh chrome"],
    "DESKTOP_BROWSER_LIST_TABS": ["list browser tabs"],
    "DESKTOP_BROWSER_NEXT_TAB": ["next tab"],
    "DESKTOP_BROWSER_PREV_TAB": ["previous tab"],
    "DESKTOP_BROWSER_REOPEN_TAB": ["reopen tab"],
    "DESKTOP_BROWSER_ZOOM": ["browser zoom in"],
    "ADD_SUBTOPIC": ["add closures to my python roadmap"],
    "LEARNING_COVERED": ["i covered closures in python"],
    "LEARNING_COVERED_LAST": ["i finished the exercise"],
    "LEARNING_EXERCISE": ["give me an exercise"],
    "LEARNING_GAPS": ["what are my learning gaps"],
    "LEARNING_PROGRESS": ["how is my learning going"],
    "PAUSE_LEARNING": ["pause learning python"],
    "START_LEARNING": ["i want to learn python"],
    "ACCEPT_SUGGESTED_TASKS": ["accept the suggested tasks"],
    "ACHIEVE_GOAL": ["i achieved my goal of running 5k"],
    "CLEAR_SUGGESTED_TASKS": ["clear the suggested tasks"],
    "DAILY_REPORT": ["daily report"],
    "DROP_GOAL": ["drop my goal of running 5k"],
    "MONTHLY_REVIEW": ["monthly review"],
    "MOVE_TASK": ["move buy milk to tomorrow"],
    "PLAN_TODAY_NOW": ["help me plan today"],
    "PROJECT_STATUS": ["how is the nikki project going"],
    "RECOMMEND_NEXT": ["what should i do next"],
    "RESUME_SUGGESTIONS": ["resume suggestions"],
    "SET_BREAK_EVERY": ["i take a break every 50 minutes"],
    "SET_PROJECT_PHASE": ["nikki is in the testing phase"],
    "SET_USER_GOAL": ["my goal is to run 5k"],
    "SET_WORK_HOURS": ["i work from 9 to 6"],
    "SHOW_DASHBOARD": ["show my dashboard"],
    "STOP_ALL_SUGGESTIONS": ["stop all suggestions"],
    "STOP_SUGGESTING": ["stop suggesting that"],
    "SUGGESTED_TASKS": ["show suggested tasks"],
    "SUGGESTION_REPORT": ["how helpful are your suggestions"],
    "TIME_CHECK": ["am i spending too much time on this"],
    "TRACK_PROJECT": ["track project nikki"],
    "UNTRACK_PROJECT": ["untrack project nikki"],
    "USER_GOALS_STATUS": ["what are my goals"],
    "WEEKLY_REVIEW": ["weekly review"],
    "WORK_PREFS": ["what are my work preferences"],
    "UI_CLICK_CONTROL": ["click the save button in notepad"],
    "UI_LIST_CONTROLS": ["what buttons are in notepad"],
    "UI_READ_CONTROL": ["read the title in notepad"],
    "UI_REPORT": ["ui report"],
    "UI_TYPE_INTO": ["type hello into notepad"],
    "MCP_WIFI_STATUS": ["wifi status"],
    "MCP_FLUSH_DNS": ["flush dns"],
    "MCP_PING": ["ping google.com"],
    "MCP_SYSTEM_HEALTH": ["system health"],
    "MCP_BRIGHTNESS": ["set brightness to 80"],
    "MCP_SEARCH_FILES": ["search files *.txt in Documents"],
    "MCP_KILL_PROCESS": ["kill process 1234"],
    "MCP_KILL_BY_NAME": ["kill python"],
    "MCP_BACKUP_FOLDER": ["backup my documents"],
    "MCP_ORGANIZE_DOWNLOADS": ["organize my downloads"],
    "MCP_GIT_STATUS": ["git status"],
    "MCP_RUN_TESTS": ["run tests"],
    "MCP_DIAGNOSE_ERROR": ["diagnose error"],
    "ROUTINE_DAY_TOUR": ["simulate daily routine"],
    "ROUTINE_EVENING": ["evening routine"],
    "ROUTINE_LUNCH": ["lunch routine"],
    "ROUTINE_MORNING": ["morning routine"],
    "ROUTINE_NIGHT": ["night routine"],
}


@pytest.fixture(autouse=True)
def _fake_desktop(monkeypatch):
    """A Notepad window and a tracked "nikki" project that exist only here.
    The inside-apps intents match only when the named window is open, and
    must never reach the user's real Notepad (many unsaved tabs)."""
    from nikki.ai import context as context_module
    from nikki.automation import ui_automation
    from nikki.automation.ui_automation import UIResult
    from nikki.perception import win32_windows

    window = SimpleNamespace(hwnd=4242, title="notes.txt - Notepad", process="notepad.exe", pid=1)
    monkeypatch.setattr(win32_windows, "find_windows", lambda q: [window] if "notepad" in q.lower() else [])
    monkeypatch.setattr(win32_windows, "window_info", lambda hwnd: window if hwnd == 4242 else None)
    monkeypatch.setattr(ui_automation, "available", lambda: True)
    fake = UIResult(True, "done", True, {"controls": [{"name": "Save", "type": "Button"}], "text": "hello"})
    for fn in ("click_control", "type_into_control", "read_control", "list_controls"):
        monkeypatch.setattr(ui_automation, fn, lambda *a, **k: fake, raising=False)
    monkeypatch.setattr(context_module, "project_roots", lambda: ["nikki"])


def _all_cases():
    return [(name, phrase) for name, phrases in sorted(PHRASES.items()) for phrase in phrases]


NOT_EXECUTED = {"SYSTEM_LOCK"}


def test_every_intent_has_a_phrase():
    missing = sorted(set(REGISTRY._intents) - set(PHRASES) - NOT_EXECUTED)
    stale = sorted(set(PHRASES) - set(REGISTRY._intents))
    assert not missing, f"intents with no natural phrase in PHRASES: {missing}"
    assert not stale, f"PHRASES names intents that no longer exist: {stale}"


@pytest.mark.parametrize("name, phrase", _all_cases())
def test_phrase_reaches_its_intent(name, phrase):
    matched = REGISTRY.match(phrase)
    got = matched[0].name if matched else None
    assert got == name, f"{phrase!r} matched {got}, wanted {name}"
    assert not commands._keyword_overreach(phrase.lower()), f"{phrase!r} is dropped as keyword overreach"
    route = route_preview.preview(phrase, ai=False)
    assert route.stage == "intent" and route.detail == name, f"{phrase!r} routes to {route}"


class _Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append(args)
        return SimpleNamespace(returncode=0, stdout="", stderr="", pid=0, wait=lambda *a, **k: 0, poll=lambda: 0)


@pytest.fixture
def sandbox(monkeypatch, tmp_path):
    """Nothing reaches the OS or the network; every attempt is recorded."""
    rec = _Recorder()
    from nikki.core.mcp import MCPClient

    monkeypatch.setattr(MCPClient, "call_tool_sync", lambda self, name, arguments=None, confirmed=False: (rec(("mcp", name)), "")[1])
    monkeypatch.setattr(subprocess, "Popen", rec)
    monkeypatch.setattr(subprocess, "run", rec)
    monkeypatch.setattr(subprocess, "call", rec)
    monkeypatch.setattr(webbrowser, "open", rec)
    monkeypatch.setattr(webbrowser, "open_new_tab", rec)
    import os

    monkeypatch.setattr(os, "startfile", rec, raising=False)

    def _offline(self, method, url, *a, **k):
        raise requests.ConnectionError(f"sandbox offline: {url}")

    monkeypatch.setattr(requests.Session, "request", _offline)
    import pyautogui

    for fn in ("press", "hotkey", "click", "moveTo", "moveRel", "typewrite", "write", "scroll", "keyDown", "keyUp",
               "mouseDown", "mouseUp", "doubleClick", "rightClick", "dragTo", "screenshot"):
        monkeypatch.setattr(pyautogui, fn, rec, raising=False)
    from nikki.interaction import system_control

    for fn in ("lock_screen", "take_screenshot", "take_photo", "start_screen_recording",
               "stop_screen_recording", "volume_up", "volume_down", "volume_mute_toggle", "media_next",
               "media_previous"):
        monkeypatch.setattr(system_control, fn, lambda *a, _fn=fn, **k: (rec(_fn), tts.say(f"[{_fn}]"))[1])
    from nikki.perception import win32_windows

    for fn in ("focus_window", "close_window", "minimize_window", "focus_app", "close_app", "minimize_app"):
        monkeypatch.setattr(win32_windows, fn, lambda *a, _fn=fn, **k: (rec(_fn), True)[1], raising=False)
    import pyperclip

    monkeypatch.setattr(pyperclip, "copy", rec)
    monkeypatch.setattr(pyperclip, "paste", lambda: "clipboard text")
    from nikki.automation import app_launcher

    monkeypatch.setattr(app_launcher, "launch", lambda *a, **k: (rec(a), True)[1], raising=False)
    monkeypatch.setattr(threading.Thread, "start", lambda self: rec(("thread", self.name)))
    monkeypatch.setattr(commands.history, "record", lambda *a, **k: None)
    from nikki.agent import control as agent_control

    monkeypatch.setattr(agent_control, "enabled", lambda: False)
    from nikki.interaction import stt
    monkeypatch.setattr(stt, "listen", lambda *a, **k: "sandbox answer")
    monkeypatch.setattr(stt, "ready", lambda: True)
    from nikki.companion import games
    from nikki.interaction import tts
    monkeypatch.setattr(games, "guess_the_number", lambda listen_fn, say_fn, *a, **k: (say_fn("Guess the number game!"), True)[1])
    monkeypatch.setattr(games, "trivia", lambda listen_fn, say_fn, *a, **k: (say_fn("Trivia game!"), 3)[1])
    monkeypatch.setattr(games, "word_guess", lambda listen_fn, say_fn, *a, **k: (say_fn("Word guess game!"), True)[1])
    monkeypatch.setattr(games, "memory_cards", lambda listen_fn, say_fn, *a, **k: (say_fn("Memory cards game!"), 5)[1])
    monkeypatch.setattr(games, "reaction_time", lambda listen_fn, say_fn, *a, **k: (say_fn("Reaction time game!"), True)[1])
    monkeypatch.setattr(games, "target_shoot_camera", lambda *a, **k: (tts.say("Quick draw game!"), True)[1])
    monkeypatch.setattr(games, "hide_and_seek", lambda listen_fn, say_fn, *a, **k: (say_fn("Hide and seek game!"), True)[1])
    monkeypatch.setattr(games, "rock_paper_scissors_match", lambda *a, **k: (tts.say("Rock paper scissors game!"), True)[1])
    from nikki.perception import gesture_tuning, gestures
    monkeypatch.setattr(gesture_tuning, "GESTURE_TUNING_FILE", tmp_path / "gesture_tuning.json")
    monkeypatch.setattr(gestures, "_HEAD_MAX_SPEED", gestures._HEAD_MAX_SPEED)
    monkeypatch.setattr(gestures, "_HEAD_DEADZONE_DEG", gestures._HEAD_DEADZONE_DEG)
    import traceback

    from nikki.core import intents as intents_mod

    rec.errors = []
    real_log = intents_mod.debug_log.log

    def _log(kind, **fields):
        if fields.get("action") == "handler_failed":
            rec.errors.append(str(fields.get("error")) + " | " + traceback.format_exc(limit=-4))
        return real_log(kind, **fields)

    monkeypatch.setattr(intents_mod.debug_log, "log", _log)
    return rec


class _Browser:
    """A browser that is there but does nothing (web intents need one)."""

    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture
def live_state(tmp_path):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from nikki.core.state import NikkiState
    from nikki.perception.gesture_tuning import GestureTuning

    state = NikkiState()
    if hasattr(state, "gestures") and state.gestures is not None:
        state.gestures._tuning = GestureTuning(tmp_path / "gesture_tuning.json")
    return state


@pytest.mark.parametrize("name", sorted(PHRASES))
def test_handler_runs_and_answers(name, sandbox, live_state):
    phrase = PHRASES[name][0]
    spoken: list[str] = []
    listener = lambda text, mood=None, priority=None: spoken.append(text)
    tts._said_listeners.append(listener)
    try:
        result = REGISTRY.dispatch(live_state, phrase, browser=_Browser(), source="voice")
    finally:
        tts._said_listeners.remove(listener)
    assert result is not None, f"{phrase!r} matched nothing"
    answered = bool(spoken) or bool(getattr(result, "speech", "")) or result.follow_up is not None
    acted = bool(sandbox.calls) or getattr(result, "is_action", False) or bool(getattr(result, "detail", ""))
    _dump(name, phrase, spoken, result, sandbox)
    assert answered or acted, f"{name}: {phrase!r} ran but said and did nothing (result={result})"


def _dump(name, phrase, spoken, result, sandbox):
    """NIKKI_SCORECARD_DUMP=<file>: record what each intent said and did, as
    evidence for docs/NIKKI_SCORECARD.md. Off by default."""
    import json
    import os

    path = os.getenv("NIKKI_SCORECARD_DUMP")
    if not path:
        return
    row = {"intent": name, "phrase": phrase, "spoken": spoken, "speech": getattr(result, "speech", ""),
           "ok": getattr(result, "ok", None), "follow_up": bool(result.follow_up), "calls": [str(c)[:80] for c in sandbox.calls],
           "errors": sandbox.errors}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
