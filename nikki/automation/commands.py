"""Intent dispatch -- the cross-platform, Playwright-based replacement for
service/alg.py's NikkiCondition. Same trigger phrases as the original where
practical."""
from __future__ import annotations

import contextlib
import sys
import difflib
import random
import threading
import time
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote_plus

from nikki.ai import history, llm, local_brain, smalltalk, social_cues, threads
from nikki.automation import app_launcher, calc, quiet, web_actions
from nikki.companion import daily, games, info, interview, jokes, meetings, reminders
from nikki.core import debug_log, guard, speech_arbiter
from nikki.interaction import stt, system_control, tts
from nikki.perception import hand_play, presence, vision_games
from nikki.ai.conversation import ConversationContext
from nikki.ai.planner import AIPlanner
from nikki.ai.affection import describe_score
from nikki.automation.browser import Browser
from nikki.core.config import AI_TOOLS, PROJECTS_DIR, HOME_LOCATION, OWNER_NAME
from nikki.ai.mood_weighting import describe_context
from nikki.ai.needs import describe_needs
from nikki.ai.semantic_memory import extract_passive_facts, parse_remember_command, passive_memory_enabled
from nikki.core.state import NikkiState
from nikki.core.intents import REGISTRY, ActionResult, respond, Risk
from nikki.automation import command_intents, learning_intents, planning_intents

# Phase 0: the pet's state lives in nikki/state.py now (one object holding
# the existing stores). `State` is kept as an alias so any existing call
# site importing it keeps working.
State = NikkiState


_ASK_MARKERS = ("ask nikki", "ask niki")

# Grouped example phrases for the Help window (ui.py's right-click menu) and
# the spoken "help" command below -- one source of truth so the two never
# drift apart. Games marked * are gated at the Close Friend relationship
# tier (see _play_gated_game); Nikki explains that in person if you try one
# early, this just gives you a heads-up.
HELP_SECTIONS: list[tuple[str, list[str]]] = [
    ("Screen & Vision", [
        "look at my screen / what's on my screen",
        "what is this error / explain this error",
        "help me with this code / fix this code",
        "can you see my screen",
    ]),
    ("Interview Buddy", [
        "start interview <topic>  (e.g. 'start a 30 minute senior system design interview')",
        "mock interview / practice interview",
        "what interview topics can I practice",
        "practice my weak topic",
        "revise my last interview",
        "interview stats / my interview progress",
    ]),
    ("Games", [
        "play trivia",
        "word guess / hangman",
        "guess the number",
        "rock paper scissors",
        "hide and seek *",
        "memory cards / simon says *",
        "reaction time *",
        "quick draw / target practice *",
    ]),
    ("Inside Apps (NIKKI_UI_AUTOMATION)", [
        "what can I click in notepad",
        "read the address bar in explorer",
        "click save in notepad",
        "type hello into notepad",
        "replace the text in notepad with hello",
        "inside apps report",
    ]),
    ("Accessibility Mode", [
        "accessibility mode on / off",
        "large target mode on / off",
        "calibration wizard / accessibility wizard",
        "browse to <site> / search <query>",
        "read this page / scroll down / scroll up",
        "click link <name> / open first result / go back",
    ]),
    ("Gesture Control", [
        "start gesture control / stop gesture control",
        "recenter (when the head-steered cursor drifts)",
        "precision mode / precision mode off",
    ]),
    ("Hand Play", [
        "start hand play / stop hand play",
        "drag mode / rotate mode / scale mode / animate mode",
    ]),
    ("Music & Media", [
        "play <song>",
        "stop music / pause",
        "next track / previous track",
        "open youtube <search>",
    ]),
    ("Info & Web", [
        "who is <name>",
        "weather in <place> / what's the weather",
        "time in <place>",
        "news today",
        "gold opportunity / gold price / should I buy gold",
        "translate <word>",
        "define <word>",
        "calculate <sum>",
        "currency <CODE> to <CODE> (e.g. USD to INR)",
        "what's my IP",
        "search <query>",
        "ask nikki <anything>",
    ]),

    ("Automation & System (MCP)", [
        "wifi status / what's my wifi signal",
        "ping <host> (e.g. ping google.com)",
        "flush dns",
        "system health / health check",
        "search files <pattern> in <directory>",
        "set brightness to <level>",
        "organize downloads",
        "backup <folder>",
    ]),
    ("System", [
        "what time is it / what's the date",
        "battery",
        "cpu or system status",
        "disk space / storage",
        "network status / am I online",
        "what's running / top processes",
        "how long has my computer been on / uptime",
        "full system report",
        "lock the screen",
        "screenshot",
        "volume up / down / mute",
        "read my clipboard",
        "copy <text>",
        "open my email",
    ]),
    ("Apps & Files", [
        "open <app or website>",
        "open downloads / documents / desktop",
        "start my routine",
    ]),
    ("Reminders & Routine", [
        "remind me in <time> to <thing>",
        "remind me every <interval> to <thing>",
        "remind me when I open <app> to <thing>",
        "snooze",
        "my reminders",
        "cancel my reminder about <thing>",
        "I drank water",
    ]),
    ("Daily Help", [
        "brief me (morning briefing)",
        "note this down <text>",
        "add <task> to my to-do list",
        "mark <task> done",
        "show my notes / show my to-do list / open day view",
        "recap my day (evening recap)",
        "took a break",
    ]),
    ("Mood & Privacy", [
        "mute / go to sleep",
        "unmute / wake up",
        "focus mode for <time>",
        "guard mode on / off",
        "guard log",
    ]),
    ("Memory", [
        "remember that I like <thing>",
        "what do you remember about me",
        "forget what you know about me",
        "what have we done recently",
        "forget this",
        "forget today's memories",
        "clear relationship history",
        "clear habit history",
        "clear all Nikki memory",
    ]),
    ("Just Talking", [
        "how are you",
        "what is your name",
        "why did you say that",
        "good morning / afternoon / evening",
        "repeat that",
        "that's all / stop listening",
        "bye",
        "quit / exit",
    ]),
]

# Menu-only features -- things Nikki can do that are picked from the
# right-click/tray menu rather than spoken, so they never belong in
# HELP_SECTIONS (that list doubles as the "did you mean...?" spoken-phrase
# dictionary above; menu labels like "Sit" or "Small" are too short and
# too generic to feed difflib without causing false-positive suggestions
# on unrelated speech). Kept here, next to HELP_SECTIONS, purely so the
# Help window (ui_menu.py's _show_help / ui_help.py's HelpDialog) has one
# place to read both halves of "everything Nikki can do" from.
MENU_HELP_SECTIONS: list[tuple[str, list[str]]] = [
    ("Talking to Nikki", [
        "Show/Hide -- toggle Nikki's visibility on desktop",
        "Chat with Nikki (Type)... -- double-click Nikki or click here to type messages",
        "Look at My Screen -- inspect active window (code, errors, questions)",
        "Mute -- stop Nikki listening/speaking",
        "Ctrl+Alt+N, from any app -- talk without tapping her, or cut her off mid-sentence "
        "(change it with NIKKI_TALK_HOTKEY)",
        "Keep listening after I answer -- after she replies, the mic stays open a few seconds for your "
        "next sentence, so one tap carries a back-and-forth; stay quiet or say \"that's all\" to end it. "
        "When she asks you something herself (a reminder, a break), she listens for your answer too",
        "Help -- this searchable guide of everything Nikki can do",
        "Day View & Notes... -- today's calendar meetings, to-dos, notes, and what Nikki noticed",
        "Setup & API Keys... -- your name, home city, calendar (.ics), AI key, vision model, and privacy switches",
        "Feature Status -- see which optional features are configured on",
    ]),
    ("Inside Apps", [
        "Inside Apps submenu -- see what you can click in Notepad, File Explorer or VS Code, "
        "have Notepad read aloud, or hear how it's gone, with one click",
        "Click or type something... -- opens the typing bar for \"click save in notepad\" or "
        "\"type hello into notepad\"; she always asks before clicking or typing, even when you say it",
        "Off by default -- turn it on with the \"Work inside ...\" box in Setup..., then restart Nikki",
        "Never: passwords, browsers, sign-in or admin prompts, a window's own Close button, "
        "typing over existing text (say \"replace\"), or Delete-type buttons you didn't name exactly",
    ]),
    ("Accessibility Mode", [
        "Accessibility Mode submenu -- enable Accessibility Mode, toggle Large-Target Mode, or open Calibration Wizard...",
        "Calibration Wizard... -- guided 4-step head-cursor recenter, sensitivity presets, large-target test, and eye calibration",
    ]),
    ("Camera & Gestures", [
        "Start/Stop gesture control -- turn your head to steer the cursor, pinch to click/drag, two fingers to scroll",
        "Start/Stop hand play -- your hand is the mouse (pinch = click); pinch on Nikki to drag, turn, resize, or pose her",
        "Hand play mode -- pick drag / rotate / scale / animate (or hold a peace sign to switch)",
        "Hand play shapes (hold still) -- open palm: she waves, fist: cheers, thumbs up: happy, point: a random trick",
        "Re-enroll face -- redo face-auth enrollment",
        "Follow cursor -- Nikki walks toward the mouse",
        "Sit on windows -- Nikki perches on your active window's title bar",
    ]),
    ("Games", [
        "Games submenu -- start any game with one click instead of saying it",
        "(same games as the Games voice section above, Close-Friend ones marked *)",
    ]),
    ("Interview Buddy", [
        "Interview Buddy submenu -- pick a quick/standard interview, a topic, "
        "experience level, or type without speaking",
        "Open Interview Dashboard -- live view of the current/last session",
    ]),
    ("Gold Buying Opportunity", [
        "Open Gold Dashboard -- rates, trend and buy/wait score in a window",
        "Check Gold Price & Score",
        "Hyderabad Gold Rates (24K / 22K)",
        "Check Target Price alert",
        "Run Hourly Gold Check",
    ]),
    ("Appearance", [
        "Avatar -- switch Nikki's skin",
        "Outfit -- hat, bowtie or none",
        "Size -- small, normal or large",
        "Walking Speed -- slow, normal or fast",
    ]),
    ("Behavior", [
        "Quiet Nikki / Balanced Nikki / Playful Nikki / Very Social Nikki -- "
        "how chatty and proactive Nikki is, without changing her personality",
    ]),
    ("Hold a Pose (5-10 min)", [
        "Sit / Dance / Sleep / Bow -- freeze Nikki in one pose for a while",
        "Back to normal -- cancel early",
    ]),
]

_PLACEHOLDER_RE = re.compile(r"<[^>]+>")


def _canonical_phrases() -> list[str]:
    """Flattens HELP_SECTIONS into plain matchable phrases (placeholders
    like "<name>" and the Close-Friend "*" marker stripped) -- the same
    list a human reads in the Help window doubles as the "did you mean"
    dictionary below, so the two can never drift apart."""
    phrases = []
    for _section, items in HELP_SECTIONS:
        for item in items:
            cleaned = re.sub(r"\s+", " ", _PLACEHOLDER_RE.sub("", item).replace("*", "")).strip()
            if cleaned:
                phrases.append(cleaned)
    return phrases


_KNOWN_PHRASES = _canonical_phrases()


def _closest_command(text: str, cutoff: float = 0.65) -> str | None:
    """The closest known command phrase to an unmatched utterance, or None
    if nothing's close enough to be a confident guess. cutoff=0.65 was
    picked empirically: it catches realistic mishears/typos ("play trivial"
    -> "play trivia") while producing zero false positives against genuine
    unrelated fallback phrases ("I'm feeling tired today", "blah blah
    unknown") -- see tests/test_commands_help.py. A higher `cutoff` is for
    when Nikki can just answer instead (see handle)."""
    matches = difflib.get_close_matches(text, _KNOWN_PHRASES, n=1, cutoff=cutoff)
    return matches[0] if matches else None


def _ask_question(text: str, spoken_text: str) -> str | None:
    """Extract the question from an explicit 'ask nikki <question>' intent.

    Returns None when the phrase isn't an ask. Word-boundary guarded on the
    character AFTER the marker so real names like "ask nikita" or "ask
    nikhil" (which contain "ask niki" as a substring) don't false-match
    into an LLM call with a mangled question."""
    for marker in _ASK_MARKERS:
        idx = text.find(marker)
        while idx != -1:
            before = text[idx - 1] if idx > 0 else ""
            after = text[idx + len(marker) : idx + len(marker) + 1]
            # Word boundaries on BOTH sides: the before-check keeps a phrase
            # like "task nikki" (marker embedded in another word) from
            # claiming the intent, the after-check keeps "ask nikita" out.
            if (not before or not before.isalnum()) and (not after or not after.isalnum()):
                return spoken_text[idx + len(marker) :].strip(" ,.!?")
            idx = text.find(marker, idx + len(marker))
    return None


def _publish_game_win(state: NikkiState, game: str | None = None) -> None:
    """Publish the game_win event on the shared bus, so later phases (needs,
    moods, ...) can react without commands.py having to know about them.
    `game` names which one, for episodic memory and the session journal."""
    if state.bus is not None:
        state.bus.publish("game_win", game=game)


def _publish_game_loss(state: NikkiState, game: str | None = None) -> None:
    """Publish game_loss on a loss/tie -- mirrors _publish_game_win, drives
    the celebrate-on-win / troll-on-loss reactions in reactions.py."""
    if state.bus is not None:
        state.bus.publish("game_loss", game=game)


def _play_game(state: NikkiState, play, game: str | None = None) -> None:
    """Run a game's play callable; record affection + publish game_win/
    game_loss depending on the outcome. Shared by all seven games so the
    win/loss path stays identical."""
    if play():
        state.affection.record("game_win")
        _publish_game_win(state, game)
    else:
        _publish_game_loss(state, game)


def _game_listen(state: NikkiState):
    """A listen_fn for game turns -- longer timeout/phrase limit than the
    default quick-command listen (stt.listen's 4s/5s defaults are tuned for
    a short tap-to-talk command, not a considered spoken answer like a
    trivia sentence or a "one, three, one, four" memory-cards sequence, and
    were cutting real answers off). Also flips the pet's status to
    "listening" (mic-waveform glow) for the duration and back to "thinking"
    once done, so it visibly signals whose turn it is instead of sitting in
    one static "thinking" pose for an entire multi-question game."""
    bus = state.bus
    level_meter = getattr(state, "level_meter", None)

    def _listen():
        if bus is not None:
            bus.publish("state_changed", status="listening")
        if level_meter is not None:
            level_meter.start()
        try:
            reply = stt.listen(phrase_time_limit=8, timeout=8)
            if reply is None and stt.last_status == "unclear":
                # Words were heard but not made out -- ask once more rather
                # than scoring a garbled answer as a wrong one. (Silence
                # isn't retried: not answering is a legitimate move.)
                tts.say("Sorry, say that again?")
                reply = stt.listen(phrase_time_limit=8, timeout=8)
            return reply
        finally:
            if level_meter is not None:
                level_meter.stop()
            if bus is not None:
                bus.publish("state_changed", status="thinking")

    return _listen


def _interview_say(text: str) -> None:
    """Welcomes/concludes with an animated greeting performance and lip-sync."""
    tts.perform(text, "happy")


def _interview_ask(text: str) -> None:
    """Engaged, attentive pacing and avatar gesture for asking questions."""
    tts.perform(text, "curious")


def _interview_react(text: str) -> None:
    """Thoughtful acknowledgment with matching facial reaction and gesture."""
    tts.perform(text, "thoughtful")


def _interview_extend_check(state: NikkiState):
    """Wraps state.interview_extend_event into the check-and-clear callable
    run_interview expects as extend_check_fn -- clearing on read so a click
    only extends the answer it was meant for, not every answer after it.
    Also clears the event right here, once per new session dispatch, so a
    stale click that arrived too late for a just-ended session (e.g. a
    race against the dashboard disabling the button) can't spuriously
    auto-extend the very first answer of the next one."""
    if hasattr(state, "interview_extend_event"):
        state.interview_extend_event.clear()

    def _check() -> bool:
        if hasattr(state, "interview_extend_event") and state.interview_extend_event.is_set():
            state.interview_extend_event.clear()
            return True
        return False

    return _check


def _interview_stop_check(state: NikkiState):
    """M3: Wraps state.interview_stop_event into the check-and-clear callable
    run_interview expects as stop_check_fn -- lets external cancellation
    (voice interrupt, dashboard button, cancel intent) stop the running session."""
    if hasattr(state, "interview_stop_event"):
        state.interview_stop_event.clear()

    def _check() -> bool:
        if hasattr(state, "interview_stop_event") and state.interview_stop_event.is_set():
            state.interview_stop_event.clear()
            return True
        return False

    return _check


def _interview_repeat_check(state: NikkiState):
    """Wraps state.interview_repeat_event into a check-and-clear callable."""
    if hasattr(state, "interview_repeat_event"):
        state.interview_repeat_event.clear()

    def _check() -> bool:
        if hasattr(state, "interview_repeat_event") and state.interview_repeat_event.is_set():
            state.interview_repeat_event.clear()
            return True
        return False

    return _check


def _interview_done_check(state: NikkiState):
    """Wraps state.interview_done_event into a check-and-clear callable."""
    if hasattr(state, "interview_done_event"):
        state.interview_done_event.clear()

    def _check() -> bool:
        if hasattr(state, "interview_done_event") and state.interview_done_event.is_set():
            state.interview_done_event.clear()
            return True
        return False

    return _check


def _interview_listen(state: NikkiState):
    """A listen_fn for interview answers -- gives a generous phrase limit (120s)
    and an extended pause_threshold (3.2s) so a candidate can naturally pause,
    breathe, or formulate their thoughts without being cut off mid-answer."""
    bus = state.bus
    level_meter = getattr(state, "level_meter", None)

    def _listen():
        if bus is not None:
            bus.publish("state_changed", status="listening")
        if level_meter is not None:
            level_meter.start()
        try:
            return stt.listen(phrase_time_limit=120, timeout=25, pause_threshold=3.2)
        finally:
            if level_meter is not None:
                level_meter.stop()
            if bus is not None:
                bus.publish("state_changed", status="thinking")

    return _listen


def _play_gated_game(state: NikkiState, play, game: str | None = None) -> None:
    """Phase 10: the three new games unlock at Close Friend (Phase 6 tier
    gate). Below that threshold the pet declines playfully and explains
    why -- the gate is flavor, never a hard lock, matching the affection
    module's own "flavor not access control" contract."""
    if not state.affection.unlocked_for("close friend"):
        tts.say("That one's for closer friends. Keep chatting with me and it'll unlock!")
        return
    _play_game(state, play, game)


class _CameraPriority:
    """Camera-based games (rock_paper_scissors_camera/target_shoot_camera)
    take priority over gesture-control mouse, which otherwise holds the
    webcam continuously -- pauses it for the game turn and restarts it
    afterward, but ONLY if it was actually running before, so this never
    turns gesture control on for someone who had it off, and never leaves
    it off for someone who had it on."""

    def __init__(self, state: NikkiState) -> None:
        self._state = state
        self._was_running = False
        self._hand_play_mode: str | None = None

    def __enter__(self) -> "_CameraPriority":
        gestures = getattr(self._state, "gestures", None)
        self._was_running = bool(gestures and gestures.running)
        if self._was_running:
            gestures.stop()
        # Hand play holds the camera the same way; it comes back in the mode
        # it was in.
        hand = getattr(self._state, "hand_play", None)
        self._hand_play_mode = hand.mode if hand is not None and hand.running else None
        if self._hand_play_mode is not None:
            hand.stop()
        return self

    def __exit__(self, *exc_info) -> None:
        if self._was_running:
            self._state.gestures.start()
        if self._hand_play_mode is not None:
            self._state.hand_play.start(self._hand_play_mode)


def _gesture_control_running(state: NikkiState) -> bool:
    gestures = getattr(state, "gestures", None)
    return bool(gestures and gestures.running)


def _handle_hand_play(text: str, state: NikkiState) -> None:
    """"start/stop hand play", or a mode phrase ("rotate mode", ...), which
    also starts hand play if it's off. The mode instructions themselves are
    spoken by the pet (ui_hand_play.py) once the camera is actually open,
    so a failed camera never tells anyone to start pinching."""
    hand = state.hand_play
    mode = hand_play.mode_for_phrase(text)
    # stop/off first, same reason as the gesture branch: "on" is a
    # substring of words like "rotation".
    if mode is None and ("stop" in text or "off" in text):
        if hand.running:
            hand.stop()
            tts.say("Hand play off.")
        else:
            tts.say("Hand play isn't on.")
        return
    if hand.running:
        if mode is None:
            tts.say("Hand play is already on. Say drag, rotate, scale, or animate mode to switch.")
        else:
            hand.set_mode(mode)
        return
    if state.gestures.running:
        # Both need the camera, and both drive the real cursor.
        state.gestures.stop()
        tts.say("Turning gesture control off so we can play.")
    hand.start(mode)


_ROUTINE_APPS = ["code", "edge", "sticky notes", "slack"]


def _open_routine_apps() -> None:
    opened, missing = [], []
    for app in _ROUTINE_APPS:
        (opened if app_launcher.open_app(app) else missing).append(app)
    if opened:
        tts.say(f"Opening {', '.join(opened)}.")
    if missing:
        tts.say(f"Couldn't find {', '.join(missing)}.")


def _sanitize_project_name(name: str) -> str:
    """Turns spoken/AI-derived text into a single safe path segment.
    `name` reaches _create_project's folder path unsanitized otherwise --
    a transcribed/AI-generated name containing ".."  or a path separator
    (e.g. "../../Windows/Temp/x") could then create a directory outside
    PROJECTS_DIR. Splitting on path separators and dropping ".."/"."
    segments means the result can only ever join into a single path
    component directly inside PROJECTS_DIR."""
    parts = re.split(r"[\\/\s]+", name.strip())
    safe_parts = [p for p in parts if p and p not in ("..", ".")]
    return "_".join(safe_parts) or "project"


def _create_project(name: str) -> None:
    folder = PROJECTS_DIR / _sanitize_project_name(name)
    folder.mkdir(parents=True, exist_ok=True)
    tts.say(f"Created the {name} project folder.")
    code = shutil.which("code")
    if code:
        subprocess.Popen([code, str(folder)])
    else:
        tts.say("VS Code's 'code' command isn't on PATH, so I can't open it automatically.")


def _apply_passive_memory(spoken_text: str, state: NikkiState) -> None:
    """Character 2.0 Phase 6 gap-fill: silently learns a small set of
    stable self-disclosure facts (name/job/location/pet) from ordinary
    conversation, not just the explicit "remember that..." command. Never
    speaks, never affects dispatch -- runs on every utterance (opt-in via
    passive_memory_enabled()) purely as a side effect, tagged source=
    "inferred" so it stays distinguishable from what the user explicitly
    asked to be remembered."""
    if not passive_memory_enabled():
        return
    for predicate, value in extract_passive_facts(spoken_text):
        state.semantic_memory.remember(predicate, value, source="inferred", confidence=0.7)


def _trace_scope(state: NikkiState, reason: str, source: str = "command"):
    orchestrator = getattr(state, "orchestrator", None)
    trace = getattr(orchestrator, "trace", None)
    return trace.reason_scope(reason, source=source) if trace is not None else contextlib.nullcontext()


def _say(state: NikkiState, text: str, emotion: str | None = None, *, reason: str | None = None, source: str = "reply") -> None:
    """Speak a line. Recording it in the conversation history happens at
    the voice layer (NikkiState.record_spoken), like every other line.
    Through the Orchestrator's speech gateway when state carries one
    (BrowserWorker wires this); plain tts otherwise, exactly as before."""
    orchestrator = getattr(state, "orchestrator", None)
    if orchestrator is not None:
        trace = getattr(orchestrator, "trace", None)
        if reason and trace is not None and hasattr(trace, "expect_reason"):
            trace.expect_reason(text, reason, source)
        if emotion:
            orchestrator.perform(text, emotion)
        else:
            orchestrator.say(text)
    else:
        if emotion:
            tts.perform(text, emotion)
        else:
            tts.say(text)


def _action_done(state: NikkiState, intent: str, detail: str = "", ok: bool = True) -> None:
    """Announce what Nikki just did (session journal now, the brain loop
    later). Tagged on actions with a lasting effect -- reminders, apps,
    music, memory, modes; plain lookups are already captured by what she
    said about them."""
    bus = getattr(state, "bus", None)
    if bus is not None:
        bus.publish("action_done", intent=intent, detail=detail, ok=ok)


def _remembered_place(state: NikkiState) -> str | None:
    """Where the user lives, if they've told Nikki (semantic memory's
    lives_in fact) -- so "what's the weather" doesn't ask a question she
    already knows the answer to."""
    memory = getattr(state, "semantic_memory", None)
    places = memory.facts_for("lives_in") if memory is not None else []
    return places[-1] if places else None


def _user_name(state: NikkiState) -> str:
    """What to call the user: the name they told Nikki ("my name is ...",
    semantic memory) wins over the NIKKI_OWNER_NAME default (M3)."""
    memory = getattr(state, "semantic_memory", None)
    names = memory.facts_for("name") if memory is not None else []
    return names[-1] if names else OWNER_NAME


def _ask(state: NikkiState, kind: str, question: str, context: dict | None = None) -> None:
    """Ask a question the next tap answers: opened as a thread
    (nikki/ai/threads.py) *before* speaking, so even an instant reply finds
    it waiting."""
    store = getattr(state, "threads", None)
    if store is not None:
        store.open(kind, question, context)
    tts.say(question)


_COMMAND_STARTS = (
    "open ", "play ", "start ", "stop ", "search ", "remind ", "set ", "tell ",
    "show ", "turn ", "what", "who ", "how ", "why ", "when ", "ask ",
)


def _looks_like_command(text: str) -> bool:
    """An utterance that's evidently a new request rather than an answer to
    the question Nikki asked -- so a tap that moves on isn't swallowed."""
    return text.startswith(_COMMAND_STARTS) or len(text.split()) > 6 or _closest_command(text) is not None


def _answer_weather_place(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    if _looks_like_command(text):
        return None
    info.weather(spoken_text.strip(" .,!?"))
    return "answered"


def _answer_break_offer(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    answer = threads.parse_yes_no(text)
    if answer is None:
        return None
    if not answer:
        tts.say("Okay, I'll check in again later.")
        return "no"
    state.needs.apply_event("took_break")
    state.session.reset()
    tts.perform("Good call. Go stretch, I'll be right here.", "happy")
    _action_done(state, "took_break")
    # Welcome them back -- but only once they've actually stepped away and
    # returned (agenda's after_away), never while they're still sitting here.
    agenda = getattr(state, "agenda", None)
    if agenda is not None:
        agenda.propose("break_return", "Welcome back. Hope that break helped.", 0.4, 3600.0, after_away=True)
    return "yes"


def _answer_plan_today(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    if _looks_like_command(text):
        return None  # "open VS Code" -- just do it
    _action_done(state, "plan_today", spoken_text.strip(" .,!?"))
    tts.perform("Got it, that's the plan. Let's get going.", "happy")
    return "answered"


def _answer_reminder_ack(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    what = thread.context.get("what", "")
    verdict = threads.parse_done_or_later(text)
    if verdict == "later":
        duration = reminders.parse_duration(spoken_text)
        minutes = max(1, int(duration.total_seconds() // 60)) if duration else 10
        state.reminders.add(what, timedelta(minutes=minutes))
        tts.say(f"Okay, I'll remind you to {what} again in {minutes} minutes.")
        _action_done(state, "snooze_reminder", what)
        return "later"
    if verdict == "done":
        tts.perform("Nice, that's done.", "happy")
        _action_done(state, "reminder_done", what)
        return "done"
    return None


def _answer_meeting_checkin(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    if _looks_like_command(text):
        return None
    meeting = thread.context.get("meeting") or "the meeting"
    answer = spoken_text.strip(" .,!?")
    memory = getattr(state, "episodic_memory", None)
    if memory is not None:
        memory.record("meeting", f"after {meeting} you said: {answer}", importance=0.5)
    _action_done(state, "meeting_checkin", f"{meeting}: {answer}")
    tts.say("Got it, thanks for telling me.")
    return "answered"


# thread kind -> answer handler. A handler returns the outcome it reached,
# or None when the utterance isn't an answer at all.
def _answer_practice_offer(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    answer = threads.parse_yes_no(text)
    if answer is None:
        return None
    topic = thread.context.get("topic") or "general"
    if not answer:
        tts.say(f"Okay, we can practice {topic} another time.")
        return "no"
    tts.say(f"Awesome! Let's practice {topic}.")
    config = interview.InterviewConfig(topic=topic, score_offline=True)
    recall_hint = state.interviews.recall_line(topic) if hasattr(state, "interviews") and state.interviews else None
    interview.run_interview(
        config,
        _interview_listen(state),
        _interview_say,
        state.interviews,
        recall_hint=recall_hint,
        bus=state.bus,
        extend_check_fn=_interview_extend_check(state),
        stop_check_fn=_interview_stop_check(state),
        repeat_check_fn=_interview_repeat_check(state),
        done_check_fn=_interview_done_check(state),
        ask_fn=_interview_ask,
        react_fn=_interview_react,
    )
    return "yes"


def _answer_note_capture(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    if _looks_like_command(text):
        return None
    body = spoken_text.strip(" .")
    if not body:
        return None
    entry = state.notes.add_note(body)
    _say(state, f"Noted: {entry['text']}.", reason="I saved your note because you answered my prompt.")
    _action_done(state, "add_note", entry["text"])
    return "captured"


def _answer_todo_capture(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    if _looks_like_command(text):
        return None
    body = spoken_text.strip(" .")
    if not body:
        return None
    from nikki.mind import tasks

    clean, attrs = tasks.parse_attributes(body)
    entry = state.notes.add_todo(clean or body, **attrs)
    spoken = tasks.describe(tasks.Task.from_item(entry)) if attrs else entry["text"]
    _say(state, f"Added to your to-do list: {spoken}.", reason="I added your to-do because you answered my prompt.")
    _action_done(state, "add_todo", entry["text"])
    return "captured"


def _answer_confirm(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    yes = threads.parse_yes_no(text)
    if yes is True:
        pending_mcp_tool = thread.context.get("pending_mcp_tool")
        if pending_mcp_tool:
            from nikki.core.mcp import MCPClient
            args = thread.context.get("args", {})
            client = MCPClient.get_instance()
            result_str = client.call_tool_sync(pending_mcp_tool, args, confirmed=True)
            clean = re.sub(r"<tool_output[^>]*>", "", result_str)
            clean = re.sub(r"</tool_output>", "", clean).strip()
            tts.perform(clean or "Done!", "happy")
            return "yes"

        pending_intent_name = thread.context.get("pending_intent")
        if pending_intent_name:
            intent = REGISTRY.get(pending_intent_name)
            if intent and intent.handler:
                orig_text = thread.context.get("text", "")
                match_info = thread.context.get("match_info", {})
                source = thread.context.get("source", "voice")
                browser = thread.context.get("browser", None)
                res = intent.handler(state, orig_text, browser=browser, match_info=match_info, source=source)
                if res:
                    respond(state, res, source=source)
        else:
            tts.perform("Confirmed!", "happy")
        return "yes"
    elif yes is False:
        tts.say("Cancelled.")
        return "no"
    return None


def _run_suggested(state: NikkiState, command_text: str) -> None:
    """Carry out what a suggestion offered, through the same registry and risk
    tiers as any other command: low risk runs, medium asks first, high refuses."""
    matched = REGISTRY.match(command_text)
    if matched is None:
        return
    intent, info = matched
    if intent.risk == Risk.HIGH:
        _say(state, "I can't do that one myself.", reason="I said that because the suggested action is restricted.")
        return
    if intent.risk == Risk.MEDIUM and getattr(state, "threads", None) is not None:
        question = REGISTRY.confirm_question(intent, command_text, info) or f"Should I {intent.description or intent.name.lower().replace('_', ' ')}?"
        state.threads.open(threads.CONFIRM, question, context={
            "pending_intent": intent.name, "text": command_text, "source": "suggestion", "match_info": info})
        _say(state, question, reason="I asked first because that action needs your OK.")
        return
    REGISTRY.dispatch(state, command_text, source="suggestion")


def _answer_suggestion(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    """yes runs the offer, "later" snoozes it (neutral for restraint), no declines it."""
    from nikki.mind import triggers

    if threads._has_any(text, threads._LATER):
        _say(state, "Okay, I'll hold off.", reason="I said that because you put my suggestion off.")
        return "later"
    yes = threads.parse_yes_no(text)
    if yes is None:
        return None
    if not yes:
        _say(state, "Okay.", reason="I said that because you turned my suggestion down.")
        return "no"
    kind, context = thread.context.get("kind", ""), thread.context
    with _trace_scope(state, f"I did that because you accepted my {kind.replace('_', ' ')} suggestion.", source=f"suggestion:{kind}"):
        if kind == "meeting_prep":
            _say(state, triggers.prep_text(state, context.get("meeting", "your meeting"), context.get("project") or None),
                 reason="I said that because you wanted a prep for your meeting.")
        else:
            command = triggers.command_for(kind, context)
            if command:
                _run_suggested(state, command)
    return "yes"


def _answer_task_strike(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    """A task slipped three days running: drop it, halve its estimate, or keep it."""
    from nikki.mind import day_plan

    notes, task_id = getattr(state, "notes", None), thread.context.get("task")
    choice = day_plan.parse_strike_answer(text)
    item = next((i for i in notes.list_items("todo", include_done=False) if i["id"] == task_id), None) if notes else None
    if item is None or choice is None:
        return None
    if choice == "drop":
        notes.remove(task_id)
        _say(state, f"Okay, I dropped {item['text']}.", reason="I said that because you told me to drop the task that kept slipping.")
    elif choice == "shrink":
        smaller = max(15, int(item.get("estimate_min") or 30) // 2)
        notes.update_todo(task_id, estimate_min=smaller, carried_over=0)
        _say(state, f"Okay, I cut {item['text']} down to {smaller} minutes.", reason="I said that because you asked me to shrink the task that kept slipping.")
    else:
        notes.update_todo(task_id, carried_over=0)
        _say(state, f"Okay, I'll keep {item['text']} and stop counting.", reason="I said that because you chose to keep the task that kept slipping.")
    return choice


def _answer_confirm_situation(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    """"Is that right?" about a guess at what you're working on: a yes is the
    only way an inference becomes a confirmed belief; a no retires it for good."""
    store = getattr(state, "beliefs", None)
    belief_id = thread.context.get("belief")
    yes = threads.parse_yes_no(text)
    if store is None or not belief_id or yes is None:
        return None
    if yes:
        store.confirm(belief_id)
        _say(state, "Good, I'll remember that.", reason="I said that because you confirmed my guess about what you're working on.")
        return "yes"
    store.retire(belief_id)
    _say(state, "Okay, I won't assume that.", reason="I said that because you told me my guess about your work was wrong.")
    return "no"


_THREAD_ANSWERS = {
    threads.CONFIRM_SITUATION: _answer_confirm_situation,
    threads.TASK_STRIKE: _answer_task_strike,
    threads.SUGGESTION: _answer_suggestion,
    threads.WEATHER_PLACE: _answer_weather_place,
    threads.BREAK_OFFER: _answer_break_offer,
    threads.PLAN_TODAY: _answer_plan_today,
    threads.REMINDER_ACK: _answer_reminder_ack,
    threads.MEETING_CHECKIN: _answer_meeting_checkin,
    threads.PRACTICE_OFFER: _answer_practice_offer,
    threads.NOTE_CAPTURE: _answer_note_capture,
    threads.TODO_CAPTURE: _answer_todo_capture,
    threads.CONFIRM: _answer_confirm,
    # The planner's ask_user: the answer isn't a command of its own, so it
    # goes through normal dispatch -- an unmatched reply reaches the LLM with
    # the question already in the conversation history.
    threads.AI_QUESTION: lambda *_args: None,
}


def _resolve_open_thread(spoken_text: str, state: NikkiState) -> bool:
    """If Nikki is waiting on an answer (nikki/ai/threads.py), treat this
    utterance as it and return True. One that isn't an answer still closes
    the thread -- the user moved on -- and returns False, so normal
    dispatch handles it."""
    store = getattr(state, "threads", None)
    thread = store.take() if store is not None else None
    if thread is None:
        return False
    text = spoken_text.lower().strip()
    if threads.is_cancel(text):
        store.finish(thread, "cancelled")
        _say(state, "Okay, never mind.", reason=f"I said that because you cancelled my {thread.kind.replace('_', ' ')} question.")
        return True
    with _trace_scope(state, f"I said that because you answered my {thread.kind.replace('_', ' ')} question.", source=f"thread:{thread.kind}"):
        outcome = _THREAD_ANSWERS[thread.kind](spoken_text, text, thread, state)
    store.finish(thread, outcome or "ignored")
    return outcome is not None


def _plan_with_tools(
    state: NikkiState,
    prompt: str,
    history_msgs: list[dict],
    browser: Browser | None = None,
) -> bool:
    """M6: lets the AI act -- play music, set a reminder, open an app, search the web,
    start an interview -- through the intent registry's safety tiers (ai/planner.py)
    with multi-turn conversational context and entity resolution.
    Returns False when the planner couldn't run (no tool support, network error),
    so the caller falls back to the plain streamed reply."""
    bus = getattr(state, "bus", None)
    if bus is not None:
        bus.publish("state_changed", status="thinking")
    result = AIPlanner(state, browser=browser).plan_and_run(prompt, history_msgs)
    if not result.ok:
        return False
    if result.final_speech:
        from nikki.ai import intelligence
        speech, stage_body = intelligence.clean_for_conversation_ux(result.final_speech)
        if speech:
            has_music = any(s.tool_name == "play_music" for s in result.steps)
            emotion = "happy" if has_music else "content"
            body = stage_body or ("dance" if has_music else None)
            tts.perform(speech, emotion=emotion, body=body)
            conv = getattr(state, "conversation", None)
            if conv is not None:
                conv.add_spoken(speech)
    return bool(result.steps or result.final_speech)


# A reply that hasn't started this long after the model was asked gets a
# short thinking sound, so the silence doesn't read as "she didn't hear me".
# NIKKI_THINKING_SOUNDS=false turns it off.
_THINKING_AFTER_S = 2.5
_THINKING_LINES = ("Hmm.", "Hmm, let me think.", "Okay, one sec.", "Let me think.", "Mm, good question.")
_last_thinking_line: str | None = None


def _thinking_sounds_on() -> bool:
    import os

    return os.getenv("NIKKI_THINKING_SOUNDS", "true").strip().lower() != "false"


def _say_thinking() -> None:
    """The slow-reply filler: never over something she's already saying,
    never after an interruption, never the same one twice running, and
    kept out of the conversation history (record_as="") so the model
    doesn't learn to open every reply with it."""
    global _last_thinking_line
    if tts.interrupted() or tts.is_busy():
        return
    line = random.choice([l for l in _THINKING_LINES if l != _last_thinking_line])
    _last_thinking_line = line
    tts.say(line, record_as="", wait=False)


def _stream_ai_reply(state: NikkiState, prompt: str, history_msgs: list[dict]) -> bool:
    """Stream an AI reply to the voice sentence by sentence.

    The reply's emotion usually arrives first (llm's emotion-first JSON):
    it's published straight away, so her face changes as she starts
    talking rather than after she's finished, and every sentence is voiced
    in it. Each sentence is queued while the one before it is playing, so
    the next one synthesizes during playback instead of in a silent gap
    after it -- one ahead only, so an interruption leaves at most one
    queued sentence behind."""
    if state.bus is not None:
        state.bus.publish("state_changed", status="thinking")

    spoke = False
    reply_emotion = None
    queued: list = []
    thinking = threading.Timer(_THINKING_AFTER_S, _say_thinking) if _thinking_sounds_on() else None

    try:
        generator = None
        try:
            from nikki.ai import intelligence
            if hasattr(intelligence, "generate_conversational_response"):
                generator = intelligence.generate_conversational_response(
                    state, prompt, history=history_msgs, stream=True
                )
        except Exception as exc:
            debug_log.log("intelligence", action="stream_gen", status="error", error=type(exc).__name__)
            generator = None

        if generator is None:
            generator = llm.stream_complete_with_history(prompt, llm.build_context(state, query=prompt), history_msgs)
        if generator is None:
            return False

        if thinking is not None:
            thinking.daemon = True
            thinking.start()
        for item in generator:
            sentence = ""
            emotion = None
            body = None
            if isinstance(item, tuple):
                sentence, emotion = item
            elif isinstance(item, dict) and item.get("offline"):
                # The model gave nothing: not a reply. Returning False lets the
                # caller fall back (canned handlers, smalltalk, _report_offline).
                continue
            elif isinstance(item, dict):
                sentence = item.get("speech", "")
                emotion = item.get("emotion")
                body = item.get("body_action")
            elif hasattr(item, "speech"):
                sentence = getattr(item, "speech", "")
                emotion = getattr(item, "emotion", None)
                body = getattr(item, "body_action", None)
            else:
                sentence = str(item)

            if sentence and thinking is not None:
                thinking.cancel()
            if tts.interrupted():
                # Talked over or tapped: stop generating the rest of the
                # reply instead of voicing it after the cut.
                break
            if emotion and reply_emotion is None:
                reply_emotion = emotion
                if state.bus is not None:
                    state.bus.publish("llm_emotion", emotion=emotion)
            if sentence:
                spoke = True
                queued.append(tts.perform(sentence, emotion=reply_emotion or getattr(state, "mood", None), body=body, wait=False))
                if len(queued) > 1:
                    _wait_spoken(queued.pop(0))
    except Exception as exc:
        debug_log.log("llm", action="stream_reply", status="error", error=type(exc).__name__)
    finally:
        if thinking is not None:
            thinking.cancel()
        for done in queued:
            _wait_spoken(done)

    # Each sentence already reached the conversation history as it was
    # queued (NikkiState.record_spoken merges them into one turn).
    return spoke


def _wait_spoken(done) -> None:
    """Block until a sentence queued with wait=False has been played (or
    dropped). None: there was nothing to wait for."""
    if done is not None:
        done.wait()


# With an AI key these are conversation, not commands: their canned handlers
# answer "how are you" with a status readout ("I'm feeling curious. I'm
# getting sleepy. We're basically best friends.") where a person would just
# talk back -- and the model already has the mood/affection behind it.
_CHAT_INTENTS = frozenset({
    "HOW_DO_YOU_FEEL", "AFFECTION_STATUS", "RELATIONSHIP_STATUS", "NAME_TELL",
    "GREETING_HELLO", "GREETING_TIME_OF_DAY", "HAPPY_BIRTHDAY",
    "THANK_YOU", "APOLOGY", "USER_EMPATHY", "ABOUT_NIKKI",
    "FUN_FACT", "HOW_IS_YOUR_DAY", "CONVERSATIONAL_OK", "PRAISE",
})

# One-keyword matchers that only mean the command in a short utterance
# (max words): "help" is the help menu, "I need help picking a laptop
# for college" is a conversation; "quit" closes Nikki, "should I quit my
# job" must not. Longer than this, the keyword is never run as the command.
_SHORT_ONLY_INTENTS = {"HELP": 4, "BYE": 5, "QUIT": 4, "JOKE": 10, "PRAISE": 6, "SYSTEM_STATUS": 8, "GESTURE_CONTROL": 9}

# "mute" / "go to sleep" said *to her* -- not "my commute was brutal", "the
# mutex deadlocked" or "I couldn't go to sleep last night", which all used
# to silence her until "unmute".
_MUTE_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|hey|nikki|niki|please|just|now|you can|can you|could you)[ ,]+)*"
    r"(?:mute|go to sleep)(?:[ ,]+(?:now|nikki|niki|please|yourself|for a (?:bit|while)))*[ .!]*$"
)
# What wakes her while muted. Muting tells the user "call my name to wake
# me", so her name has to -- it used to take "unmute" or "wake up", and
# "hey nikki, why aren't you answering" went unanswered with no hint why.
_WAKE_RE = re.compile(r"\b(?:unmute|wake up|nikki|niki|nicki|nicky|nikky)\b")

# Asking her to carry on after cutting her off ("sorry, go on", "you were
# saying?"). Only means that while something is actually cut off.
_RESUME_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|sorry|yeah|yes|right|haan|acha|nikki)[,.!]*\s+)*"
    r"(?:go on|go ahead|continue|keep going|carry on|what were you saying|you were saying"
    r"|finish what you were saying|finish your sentence|sorry,? go ahead)"
    r"(?:[,\s]+(?:nikki|please|sorry))*[.!?]*$"
)


def _resume_cut_off(state: NikkiState, spoken_text: str, conv) -> bool:
    """Carry on from where they cut her off. With the AI, the model gets
    the cut-off line in its context and continues it; without, she says
    the lines that never got played. False when nothing is cut off."""
    lines, at = tts.cut_off_record()
    if not lines:
        return False
    reason = "I picked my point back up because you asked me to go on after cutting me off."
    if llm.available():
        with _trace_scope(state, reason, source="llm"):
            if _ai_reply(state, spoken_text, conv, tools=False):
                tts.forget_cut_off(at)
                return True
    tts.forget_cut_off(at)
    _say(state, "As I was saying: " + " ".join(lines), reason=reason)
    return True

_AI_DID_YOU_MEAN_CUTOFF = 0.8

# Bare yes/no intents: with no question pending they answer on their own
# ("Sounds good!"); right after she asked something, the answer belongs to
# that conversation.
_ANSWER_INTENTS = frozenset({"CONFIRM", "CANCEL"})

# What the planner's tools can do (ai/planner.py TOOL_DEFINITIONS), plus
# the ways people ask for something. Anything else -- "ugh, long day",
# "do you like jazz" -- is conversation: it streams straight back without a
# tool-calling round trip, so she starts talking sooner, the reply keeps
# its emotion, and the tool schema isn't sent for a chat.
_ACTION_RE = re.compile(
    r"\b(remind|reminders?|timer|alarm|schedule|open|launch|start|play|pause|search|google|look ?up|find|"
    r"weather|forecast|temperature|rain(ing)?|music|song|playlist|interview|practi[cs]e|remember|note|"
    r"focus|disturb|cpu|battery|charge|power|disk|system|time|date|screenshot|lock|click|type|window|notepad|app|set|turn (on|off)|check|"
    r"switch|close|minimize|restore|maximize|snap|save|terminal|powershell|cmd|browser|tab|tabs|reload|refresh|navigate|zoom|"
    r"volume|mute|unmute|"
    r"show|list|later|tomorrow|tonight|minutes?|hours?|o'?clock|\d{1,2}(:\d\d)? ?(am|pm)|"
    r"can you|could you|would you|will you|please|i want you to|i need you to|help me|capabilities|skills|what can you do|things you can do)\b"
)


def _wants_action(text: str) -> bool:
    """Might this need one of the planner's tools? Generous on purpose: a
    false positive only costs the streamed reply, a false negative a task
    she could have done."""
    return bool(_ACTION_RE.search(text))


def _answers_her_question(text: str, conv) -> bool:
    """A bare "yeah" / "nope" right after Nikki asked something."""
    if conv is None or not conv.answering_question():
        return False
    matched = REGISTRY.match(text)
    return matched is not None and matched[0].name in _ANSWER_INTENTS


# "Not gesture control", "don't turn on focus mode": the command's keywords,
# negated. These used to switch the very thing on.
_NEGATED_RE = re.compile(r"^(?:no,?\s+|nope,?\s+)?(?:not|don'?t|do not|never|no need (?:to|for))\b(?! disturb)")
# Intents whose job is to stop/undo something: a negation is how they're said.
_NEGATION_OK = {"CANCEL", "CANCEL_REMINDER", "STOP_MUSIC", "STOP_INTERVIEW", "PET_STOP_FOLLOW", "GUARD_MODE_OFF",
                "ACCESSIBILITY_OFF", "LARGE_TARGET_OFF", "STOP_SUGGESTING", "STOP_ALL_SUGGESTIONS", "FORGET_THIS",
                "FORGET_ABOUT", "FORGET_TODAY", "FORGET_ALL_MEMORY", "CORRECT_LAST_FACT", "APOLOGY", "USER_EMPATHY"}


def _keyword_overreach(text: str) -> bool:
    """A one-keyword command matched inside a longer sentence, or a command
    the sentence negates."""
    matched = REGISTRY.match(text)
    if matched is None:
        return False
    name = matched[0].name
    if name not in _NEGATION_OK and _NEGATED_RE.match(text.lower().strip()):
        return True
    limit = _SHORT_ONLY_INTENTS.get(name)
    return limit is not None and len(text.split()) > limit


def _is_conversation(text: str) -> bool:
    """Should this go directly to Nikki's communication intelligence rather than tool dispatch?

    A feeling, greeting, thought, question, or chit-chat with no action/tool request in it
    is conversation. A command like 'open notepad' or 'set a timer' is an action."""
    matched = REGISTRY.match(text)
    if matched is None:
        return not _wants_action(text)
    # Pronoun queries like 'who is he', 'who is she' matched to WHO_IS are conversational
    if matched[0].name == "WHO_IS" and any(p in text.lower().split() for p in ("he", "she", "him", "her", "they", "them", "that", "this", "it")):
        return True
    return matched[0].name in _CHAT_INTENTS or _keyword_overreach(text)


_CONTEXTUAL_PRONOUNS_RE = re.compile(
    r"\b(that|this|it|him|his|her|hers|their|them|there)\b",
    re.IGNORECASE,
)

_CONTEXTUAL_RETROSPECTIVE_RE = re.compile(
    r"\b(we\s+(?:talked|spoke|were\s+talking|discussed)|you\s+(?:mentioned|said)|earlier|just\s+now|above|previous(?:ly)?)\b",
    re.IGNORECASE,
)

_CONTEXTUAL_ENTITY_RE = re.compile(
    r"\b(?:the|that|this)\s+(?:actor|actress|singer|artist|composer|musician|band|director|movie|film|song|track|album|video|show|character|person|guy|girl|author|book|game|app|place|city)\b",
    re.IGNORECASE,
)

_CONTEXTUAL_ACTION_PATTERNS = [
    re.compile(
        r"\b(?:play|listen\s+to|stream)\b.*?\b(?:that|this|it|him|her|them|his|their|the\s+(?:actor|actress|singer|artist|composer|musician|band|director|movie|film|song|track))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:his|her|their|that|this)\s+(?:[a-zA-Z]+\s+)*(?:song|songs|track|tracks|music|album|albums|work)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:remind|reminder)\b.*?\b(?:about|of|for|to)\s+(?:that|this|it)\b",
        re.IGNORECASE,
    ),
    # look that up, look up that, search for that, google that, look him up
    re.compile(
        r"\b(?:search|look(?:\s+up)?|google)\b.*?\b(?:that|this|it|him|her|them|there)(?:\s+up)?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:open|launch)\s+(?:that|it|the\s+app)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:weather|temperature)\b.*?\b(?:there|in\s+that\s+city|in\s+that\s+place)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:who\s+is|who\s+was|what\s+about|tell\s+me\s+about)\s+(?:he|she|him|her|they|them|that|it)\b",
        re.IGNORECASE,
    ),
]


def _is_contextual_action(text: str, conv: Any) -> bool:
    """Checks whether an action or question depends on entities/context from recent conversation.

    When conversation context is present (turns in history), queries like 'play his new song',
    'play that song', 'remind me about that', 'who is he', or 'look that up' should be resolved
    by the LLM with multi-turn context rather than dispatched as literal raw keyword strings.
    """
    if conv is None:
        return False
    history = getattr(conv, "turns", None)
    if not history and hasattr(conv, "build_history"):
        history = conv.build_history()
    if not history or len(history) < 1:
        return False

    cleaned = text.strip().lower()

    if _CONTEXTUAL_RETROSPECTIVE_RE.search(cleaned):
        return True

    for pat in _CONTEXTUAL_ACTION_PATTERNS:
        if pat.search(cleaned):
            return True

    if _CONTEXTUAL_ENTITY_RE.search(cleaned) and _wants_action(cleaned):
        return True

    return False


_AI_DOWN_LINES = (
    "Sorry, my thinking brain isn't answering right now -- give me a moment and ask me again?",
    "Hmm, I can't think that one through right now. Try me again in a bit?",
    "My head's a little foggy at the moment -- ask me that again in a minute?",
    "My local brain is still initializing, give me a few moments to catch up!",
    "Just warming up my local model — give me a few seconds and I'll be right with you!",
    "Still waking up my local brain! Give me just a moment to catch up.",
    "My on-device brain is loading into memory right now. Hang tight for a few seconds!",
    "My local brain is offline right now, so I can't think through that just yet.",
    "I'm running in offline mode and my local model isn't active right now.",
    "My brain engine is resting right now. Let's get the local model started so we can chat!",
)
_NO_AI_LINES = (
    "I'm still learning that one.",
    "I don't know how to do that yet -- say \"help\" to see what I can do.",
    "My local brain is still initializing, give me a few moments to catch up!",
    "Just warming up my local model — give me a few seconds and I'll be right with you!",
    "Still waking up my local brain! Give me just a moment to catch up.",
    "My on-device brain is loading into memory right now. Hang tight for a few seconds!",
    "My local brain is offline right now, so I can't think through that just yet.",
    "I'm running in offline mode and my local model isn't active right now.",
    "My brain engine is resting right now. Let's get the local model started so we can chat!",
)
_last_cant_answer: str | None = None


def _cant_answer_line(ai: bool) -> str:
    global _last_cant_answer
    pool = [line for line in (_AI_DOWN_LINES if ai else _NO_AI_LINES) if line != _last_cant_answer]
    _last_cant_answer = random.choice(pool)
    return _last_cant_answer


def _report_offline(state: NikkiState, spoken_text: str | None = None) -> None:
    """The brain is offline or unreachable. Everyday chat ("what are you
    doing", "I'm bored") still gets a real answer from smalltalk; anything
    else gets an honest "can't think right now" line."""
    if local_brain.enabled() and not local_brain.ready():
        # The on-device model is still loading: say so, rather than a canned
        # line that hides why she can't think yet.
        from nikki.ai import intelligence

        _say(state, intelligence.honest_offline_response(state).speech,
             reason="I said that because my on-device brain is still loading.")
        return
    if spoken_text:
        casual = smalltalk.reply(spoken_text, datetime.now().hour, history=getattr(state, "dialogue_history", None))
        if casual is not None:
            _say(state, casual, reason=f"I answered {speech_arbiter.quote_snippet(spoken_text)} myself because my AI brain couldn't be reached.")
            return
    if llm.available():
        line = _cant_answer_line(True)  # a brain is configured but didn't answer
    else:
        from nikki.ai import intelligence

        line = intelligence.honest_offline_response(state).speech  # no brain at all: say so
    reason = "I reported my status honestly because my AI brain is unreachable right now."
    _say(state, line, reason=reason)


def _ai_reply(state: NikkiState, spoken_text: str, conv, tools: bool = True, browser: Browser | None = None) -> bool:
    """Answer through the model -- acting through safe tools when that's
    what's asked, else just talking -- then let the reflector learn from
    the exchange. False if the model couldn't be reached."""
    history_msgs = conv.build_history() if conv is not None else []
    use_tools = tools and AI_TOOLS and _wants_action(spoken_text.lower())
    replied = (use_tools and _plan_with_tools(state, spoken_text, history_msgs, browser=browser)) or _stream_ai_reply(
        state, spoken_text, history_msgs
    )
    reflector = getattr(state, "reflector", None)
    if replied and reflector is not None:
        reflector.note_exchange()
    return replied


def _feel_social_cue(spoken_text: str, state: NikkiState) -> None:
    """Greeting, thanks, praise, teasing, asking for help, finishing
    something, saying good night (nikki/ai/social_cues.py) -> the emotion
    engine, which weighs it against context and the relationship."""
    engine = getattr(state, "emotion", None)
    cue = social_cues.classify(spoken_text)
    if cue:
        state.last_user_cue = cue
        state.last_user_cue_at = time.monotonic()
    if cue and engine is not None:
        engine.feel(cue)


def handle(spoken_text: str | None, browser: Browser, state: NikkiState, source: str = "voice") -> None:
    if not spoken_text:
        return
    history.record(spoken_text)
    _apply_passive_memory(spoken_text, state)

    # Record the user's turn BEFORE dispatch so the conversation window
    # is up-to-date whether or not we reach the LLM path.
    conv = getattr(state, "conversation", None)
    if conv is not None:
        conv.add_user(spoken_text)
    bus = getattr(state, "bus", None)
    if bus is not None:
        bus.publish("user_said", text=spoken_text)

    text = spoken_text.lower().strip()

    # --- Mute / Unmute (highest priority) ------------------------------
    if state.muted:
        if _WAKE_RE.search(text):
            state.muted = False
            state.focus_until = None
            _say(state, "I'm back, Boss.", "happy", reason="I woke back up because you called my name while I was muted.")
            _action_done(state, "unmute")
        elif _muted_reminder_due():
            # Talked to while muted: silence would read as ignoring you.
            _say(state, _MUTED_REMINDER, reason="I reminded you I was muted because you spoke without waking me first.")
        return

    wants_quiet, quiet_for = quiet.quiet_request(text)
    if _MUTE_RE.match(text) or wants_quiet:
        global _last_muted_reminder
        state.muted = True
        _last_muted_reminder = float("-inf")  # a fresh mute gets its one reminder
        if quiet_for is not None:
            # Expires on its own (bubble.py's tick unmutes at focus_until).
            state.focus_until = datetime.now() + quiet_for
            minutes = int(quiet_for.total_seconds() // 60)
            line = f"Okay, quiet for {minutes} minutes. Call my name if you need me sooner."
        else:
            line = "Okay, I'll be quiet. Call my name when you want me back."
        _say(state, line, reason="I went quiet because you asked me to.")
        _action_done(state, "mute", f"{int(quiet_for.total_seconds() // 60)} minutes" if quiet_for else "")
        return

    # --- How she feels about what you said ------------------------------
    # Decided here, synchronously, before any reply is voiced -- so the
    # reply, her face and her body all start from the same feeling (the
    # emotion engine's listeners carry it to the avatar).
    _feel_social_cue(spoken_text, state)

    # --- Clarification & Thread resolution -----------------------------
    if _resolve_open_thread(spoken_text, state):
        return

    # --- "Go on": pick up the reply they cut off ---------------------------
    if _RESUME_RE.match(text) and _resume_cut_off(state, spoken_text, conv):
        return

    # --- Context-dependent Task / Action Execution mid-conversation
    # If the user asks an action referencing prior talk (e.g. "play his new song",
    # "play that song", "remind me about that", "look that up"), let the LLM
    # planner resolve the pronouns/entities from conversation history and act safely!
    if _is_contextual_action(text, conv) and llm.available() and AI_TOOLS:
        history_msgs = conv.build_history() if conv is not None else []
        with _trace_scope(state, f"I resolved and executed your contextual action for {speech_arbiter.quote_snippet(spoken_text)}.", source="llm_planner"):
            if _plan_with_tools(state, spoken_text, history_msgs, browser=browser):
                return

    # --- Conversational Utterances, Questions, Thoughts, Empathy, Chit-chat, Greetings
    # Route directly to LLM Communication Intelligence
    # With no brain, or one that doesn't answer, fall through: the canned
    # handlers below (greetings, thanks) and smalltalk still give a real reply.
    tried_ai = False
    if llm.available() and (_is_conversation(text) or _answers_her_question(text, conv)):
        tried_ai = True
        with _trace_scope(state, f"I replied conversationally because you said {speech_arbiter.quote_snippet(spoken_text)}.", source="llm"):
            if _ai_reply(state, spoken_text, conv, tools=False, browser=browser):
                return

    # --- Intent Registry dispatch (Tool / Action commands) -----------
    if not _keyword_overreach(text):
        res = REGISTRY.dispatch(state, spoken_text, browser=browser, source=source)
        if res is not None:
            return

    # --- Near-miss did-you-mean fallback (only for close matches to explicit actions)
    ai = llm.available()
    suggestion = _closest_command(text, cutoff=_AI_DID_YOU_MEAN_CUTOFF if ai else 0.65)
    if suggestion is not None and not social_cues.classify(text) and _wants_action(text):
        _say(
            state,
            f'I didn\'t catch a command for that -- did you mean "{suggestion}"? Say "help" to see everything I can do.',
            reason=f"I suggested '{suggestion}' because {speech_arbiter.quote_snippet(spoken_text)} sounded close to that command.",
        )
        return

    # --- LLM Communication Intelligence fallback for any other utterances/queries
    # (acts through safe tools if user asked for an action, else converses dynamically)
    # (not a second time if the conversational attempt above just failed)
    if not tried_ai:
        with _trace_scope(state, f"I replied using my AI brain because you asked {speech_arbiter.quote_snippet(spoken_text)}.", source="llm"):
            if _ai_reply(state, spoken_text, conv, tools=_wants_action(text), browser=browser):
                return

    # If the model is offline or unreachable, report status honestly
    _report_offline(state, spoken_text)


# Talked to while muted: one gentle reminder per mute, then quiet. It used
# to repeat every minute, so a TV or video in the room (which the mic hears
# as talk) made her speak again and again after being asked to be quiet.
_MUTED_REMINDER = "I'm on mute right now -- say \"unmute\" or my name and I'm back."
_MUTED_REMINDER_GAP_S = 30 * 60.0
_last_muted_reminder = float("-inf")


def _muted_reminder_due() -> bool:
    global _last_muted_reminder
    now = time.monotonic()
    if now - _last_muted_reminder < _MUTED_REMINDER_GAP_S:
        return False
    _last_muted_reminder = now
    return True


# Register all intents into REGISTRY at import time
command_intents.register_all_intents(sys.modules[__name__])
planning_intents.register(sys.modules[__name__])
learning_intents.register(sys.modules[__name__])
