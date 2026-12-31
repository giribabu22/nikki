"""Intent dispatch: routes what the user says or types to an intent handler,
a tool plan, or a conversational reply."""
from __future__ import annotations

import contextlib
import functools
import inspect
import queue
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

from nikki.ai import character, history, llm, local_brain, smalltalk, social_cues, threads
from nikki.automation import app_launcher, quiet, silent_mode
from nikki.companion import daily, games, info, interview, jokes, reminders
from nikki.core import command_stance, config, debug_log, speech_arbiter
from nikki.interaction import stt, stt_filter, system_control, tts
from nikki.perception import hand_play
from nikki.ai.planner import AIPlanner, PlanStep
from nikki.agent import everyday
from nikki.ai import request_router, dialogue_classifier_shadow
from nikki.core.config import AI_TOOLS, PROJECTS_DIR, OWNER_NAME

_INITIAL_AI_TOOLS = AI_TOOLS
_INITIAL_OWNER_NAME = OWNER_NAME


def _ai_tools_enabled() -> bool:
    if AI_TOOLS != _INITIAL_AI_TOOLS:
        return bool(AI_TOOLS)
    return config.ai_tools()


def _config_owner_name() -> str:
    if OWNER_NAME != _INITIAL_OWNER_NAME:
        return OWNER_NAME
    return config.owner_name()
from nikki.ai.semantic_memory import extract_passive_facts, passive_memory_enabled
from nikki.core.state import NikkiState
from nikki.core.intents import ActionResult, REGISTRY, _note_action, audit_intent, audited_text, outcome_of, permission_refusal, respond, Risk
from nikki.automation import active_context, command_intents, learning_intents, planning_intents, web_goal
from nikki.agent import intents as agent_intents


_ASK_MARKERS = ("ask nikki", "ask niki")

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
        "stop the interview",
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
    ("Inside Apps (Notepad, Explorer, VS Code)", [
        "what can I click in notepad",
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
        "make the cursor faster / make the cursor slower",
        "calibrate my eyes",
        "what am I looking at / switch to this window  (with eye tracking on)",
        "move the cursor here / click here  (with eye tracking on)",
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
        "open the book <title>",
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
        "what time is it at home",
        "where do I live / what am I working on",
    ]),

    ("Several Steps at Once (with “AI decides every request” on)", [
        "open notepad, then snap it to the right",
        "set a timer for 20 minutes and play some focus music",
        "add milk to my to-do list and remind me to buy it at 7 pm",
        "turn the volume down and play some jazz",
    ]),

    ("Web Tasks (in your open browser)", [
        "research <topic> / compare <this> and <that>",
        "go to <site> and <do something> / start a task: <goal>",
        "open the second link / read the other results",
        "what links did you find",
        "go back  (during or just after a web task)",
        "click <thing> / scroll down / search for <words> instead  (while a task runs)",
        "after that research <topic> / instead, research <topic>",
        "pause the task / resume the task / take control",
        "stop the task / what are you doing",
        "stop everything  (or Ctrl+Alt+Shift+X)",
    ]),

    ("Windows & Browser Tabs", [
        "what can we do here",
        "switch to <app> / close <app>",
        "minimize <app> / maximize <app> / restore <app>",
        "snap <app> to the left / right",
        "save the file in <app>",
        "list browser tabs / switch to the <name> tab",
        "open a new tab / close this tab / reopen tab",
        "next tab / previous tab",
        "refresh the page / browser zoom in / zoom out",
        "search this page for <words>",
    ]),

    ("PC Checks & Tools", [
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
        "take a photo / take a selfie",
        "record my screen / stop recording",
        "volume up / volume down / mute the volume",
        "check for updates / download models",
        "learn my face",
        "read my clipboard",
        "copy <text>",
        "open my email",
    ]),
    ("Apps & Files", [
        "open <app or website>",
        "open downloads / documents / desktop",
        "start my routine",
        "create a new project called <name>",
    ]),
    ("Developer", [
        "git status",
        "run tests",
        "diagnose error",
        "in terminal run <command>",
        "stop terminal",
        "kill <process name> / kill process <PID>",
    ]),
    ("Reminders & Routine", [
        "set a timer for <time>",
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
        "join my meeting / collect the meeting notes",
    ]),
    ("Plans & Goals", [
        "help me plan today",
        "what should I do next",
        "move <task> to tomorrow",
        "my goal is to <goal> / what are my goals / drop my goal of <goal>",
        "I work from 9 to 6 / I take a break every 50 minutes",
        "daily report / weekly review / monthly review",
        "show my dashboard",
        "show suggested tasks / clear the suggested tasks",
        "track project <name> / how is the <name> project going",
        "am I spending too much time on this",
        "stop suggesting that / stop all suggestions / resume suggestions",
    ]),
    ("Learning", [
        "I want to learn <topic>",
        "give me an exercise / I finished the exercise",
        "I covered <subtopic> in <topic>",
        "how is my learning going",
        "what are my learning gaps",
        "pause learning <topic>",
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
        "what do you remember about <topic>",
        "that's wrong, it's <fact>",
        "continue from yesterday",
        "what did I do today / what am I doing right now",
        "forget everything about <topic>",
        "forget what you know about me",
        "what have we done recently",
        "forget this",
        "forget today's memories",
        "clear relationship history",
        "clear habit history",
        "clear all Nikki memory",
    ]),
    ("Moving Nikki", [
        "follow me / stop following me",
        "sit on the window / get down",
        "sit on the chair / stand up",
        "play ball / use your phone",
        "morning routine / evening routine / simulate daily routine",
    ]),
    ("Just Talking", [
        "what can you do",
        "how are you",
        "how is your day",
        "tell me a joke / tell me a fun fact",
        "how is our relationship",
        "what is your name",
        "why did you say that",
        "good morning / afternoon / evening",
        "repeat that",
        "that's all / stop listening",
        "bye",
        "quit / exit",
    ]),
]

MENU_HELP_SECTIONS: list[tuple[str, list[str]]] = [
    ("Talking to Nikki", [
        "Open Nikki Hub -- status, chat, devices, AI brain, settings and this help, in one window",
        "Type to Nikki… -- double-click Nikki or click here to type messages",
        "Look at my screen -- inspect active window (code, errors, questions)",
        "In this window… -- quick actions for the app in front of you, like Notepad, a browser or VS Code",
        "Mute -- stop Nikki listening/speaking",
        "Stop all tasks -- stops every running task and waiting approval (Ctrl+Alt+Shift+X does the same)",
        "Ctrl+Alt+N, from any app -- talk without tapping her, or cut her off mid-sentence "
        "(change it with NIKKI_TALK_HOTKEY)",
        "Keep listening after I answer -- after she replies, the mic stays open a few seconds for your "
        "next sentence, so one tap carries a back-and-forth; stay quiet or say \"that's all\" to end it. "
        "When she asks you something herself (a reminder, a break), she listens for your answer too",
        "Help -- this page: everything Nikki can do, searchable",
        "Today > Day view and notes… -- today's calendar meetings, to-dos, notes, and what Nikki noticed",
        "Today > How the week went… / Conversation history… -- your week at a glance, and what you both said",
        "Settings switches -- keep listening, follow cursor, sit on windows and the Hub's switches stay "
        "as you set them after a restart",
        "Settings > Setup and API keys… -- your name, home city, calendar (.ics), AI key, vision model, "
        "and privacy switches",
        "Settings > Feature status… -- see which optional features are configured on",
    ]),
    ("Inside Apps", [
        "Inside Apps submenu -- see what you can click in Notepad, File Explorer or VS Code, "
        "have Notepad read aloud, or hear how it's gone, with one click",
        "Click or type something… -- opens the typing bar for \"click save in notepad\" or "
        "\"type hello into notepad\"; she always asks before clicking or typing, even when you say it",
        "Off by default -- turn it on with the \"Work inside ...\" switch in Setup…, then restart Nikki",
        "Never: passwords, browsers, sign-in or admin prompts, a window's own Close button, "
        "typing over existing text (say \"replace\"), or Delete-type buttons you didn't name exactly",
    ]),
    ("Accessibility Mode", [
        "Settings > Accessibility Mode -- switch it on, use large targets, or open the Calibration Wizard…",
        "Calibration Wizard… -- guided 4-step head-cursor recenter, sensitivity presets, large-target test, and eye calibration",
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
        "Activities > Games -- start any game with one click instead of saying it",
        "(same games as the Games voice section above, Close-Friend ones marked *)",
    ]),
    ("Interview Buddy", [
        "Activities > Interview Buddy -- pick a quick/standard interview, a topic, "
        "experience level, or type without speaking",
        "Interview page… -- the live session and your last one, in Nikki Hub",
    ]),
    ("Gold Buying Opportunity", [
        "Gold page… -- rates, trend, buy score and cost calculator in Nikki Hub",
        "Check gold price and score",
        "Live rates (24K / 22K / 18K)",
        "Check target price alert",
        "Run the hourly gold check",
    ]),
    ("Appearance", [
        "Hide from the desktop -- hide Nikki; show her again from here or from the Hub",
        "Avatar -- switch Nikki's skin",
        "Outfit -- hat, bowtie or none",
        "Size -- small, normal or large",
        "Walking speed -- slow, normal or fast",
    ]),
    ("Behavior", [
        "Quiet Nikki / Balanced Nikki / Playful Nikki / Very Social Nikki -- "
        "how chatty and proactive Nikki is, without changing her personality",
    ]),
    ("Moves", [
        "Sit in my chair / Check my phone / Dance / Sleep / Bow -- she holds the pose for 5 to 10 minutes",
        "Daily routine -- watch her morning, lunch, afternoon, evening or night, or the whole-day tour",
        "Physics moves -- jump, samba, stumble and recover, soft or hard landing, balance, turn",
        "Stand up -- back to normal early",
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
                tts.say("Sorry, say that again?")
                reply = stt.listen(phrase_time_limit=8, timeout=8)
            return reply
        finally:
            if level_meter is not None:
                level_meter.stop()
            if bus is not None:
                bus.publish("state_changed", status="thinking")

    return _listen


def _traits(state: NikkiState | None) -> dict[str, float] | None:
    pers = getattr(state, "personality", None)
    if pers is not None and callable(getattr(pers, "traits", None)):
        try:
            return pers.traits()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.commands:488", _nikki_exc)
            return None
    return None


def _accepts_kw(fn, name: str) -> bool:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())


def _interview_say(text: str, traits: dict[str, float] | None = None) -> None:
    """Welcomes/concludes with an animated greeting performance and lip-sync."""
    if traits is not None and _accepts_kw(tts.perform, "traits"):
        tts.perform(text, "happy", traits=traits)
    else:
        tts.perform(text, "happy")


def _interview_ask(text: str, traits: dict[str, float] | None = None) -> None:
    """Engaged, attentive pacing and avatar gesture for asking questions."""
    if traits is not None and _accepts_kw(tts.perform, "traits"):
        tts.perform(text, "curious", traits=traits)
    else:
        tts.perform(text, "curious")


def _interview_react(text: str, traits: dict[str, float] | None = None) -> None:
    """Thoughtful acknowledgment with matching facial reaction and gesture."""
    if traits is not None and _accepts_kw(tts.perform, "traits"):
        tts.perform(text, "thoughtful", traits=traits)
    else:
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


def _event_check(state: NikkiState, name: str):
    """Check-and-clear callable over state.<name> (a threading.Event), cleared
    once up front so a press left over from an earlier session can't fire."""
    event = getattr(state, name, None)
    if event is not None:
        event.clear()

    def _check() -> bool:
        if event is not None and event.is_set():
            event.clear()
            return True
        return False

    return _check


def _take_typed_answer(state: NikkiState) -> str | None:
    """An answer typed on the Interview page instead of spoken, if one is
    waiting (the page also cancels the open listen, so it arrives at once)."""
    typed = getattr(state, "interview_typed_answers", None)
    if typed is None:
        return None
    try:
        return typed.get_nowait().strip() or None
    except queue.Empty:
        return None


_CUE_WAV: bytes | None = None


def _your_turn_cue() -> None:
    """A soft two-note chime as the mic opens, so it's clear when to start
    talking without watching the screen. Quiet, 0.16 s, and synchronous so
    it finishes before recording starts. Windows only; silent when there is
    no voice output (tests, headless)."""
    global _CUE_WAV
    try:
        import winsound
    except ImportError:
        return
    if not tts.voice_available():
        return
    if _CUE_WAV is None:
        import io
        import math
        import struct
        import wave

        rate = 22050
        frames = bytearray()
        for hz, dur in ((660, 0.07), (880, 0.09)):
            count = int(rate * dur)
            for k in range(count):
                fade = min(1.0, k / 300, (count - k) / 300)
                frames += struct.pack("<h", int(2600 * fade * math.sin(2 * math.pi * hz * k / rate)))
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(rate)
            wav.writeframes(bytes(frames))
        _CUE_WAV = buf.getvalue()
    try:
        winsound.PlaySound(_CUE_WAV, winsound.SND_MEMORY)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.commands:654", _nikki_exc)


def _interview_listen(state: NikkiState):
    """A listen_fn for interview answers -- gives a generous phrase limit (120s)
    and an extended pause_threshold (3.2s) so a candidate can naturally pause,
    breathe, or formulate their thoughts without being cut off mid-answer.
    An answer typed on the Interview page takes the place of speech."""
    bus = state.bus
    level_meter = getattr(state, "level_meter", None)

    def _listen():
        typed = _take_typed_answer(state)
        if typed:
            return typed
        if bus is not None:
            bus.publish("state_changed", status="listening")
        _your_turn_cue()
        if level_meter is not None:
            level_meter.start()
        try:
            heard = stt.listen(phrase_time_limit=120, timeout=25, pause_threshold=3.2)
        finally:
            if level_meter is not None:
                level_meter.stop()
            if bus is not None:
                bus.publish("state_changed", status="thinking")
        return _take_typed_answer(state) or heard

    return _listen


def interview_hooks(state: NikkiState) -> dict:
    """Everything run_interview needs to talk, listen and take button presses
    on the real mic and Hub -- one place, so every way of starting an
    interview (voice, menu, weak topic, revise, practice offer) behaves the
    same."""
    while _take_typed_answer(state):  # nothing typed for an earlier session carries over
        pass
    traits = _traits(state)
    return dict(
        bus=state.bus,
        extend_check_fn=_interview_extend_check(state),
        stop_check_fn=_interview_stop_check(state),
        repeat_check_fn=_interview_repeat_check(state),
        done_check_fn=_interview_done_check(state),
        skip_check_fn=_event_check(state, "interview_skip_event"),
        hint_check_fn=_event_check(state, "interview_hint_event"),
        pause_check_fn=_event_check(state, "interview_pause_event"),
        ask_fn=(lambda text, _t=traits: _interview_ask(text, traits=_t)) if traits is not None else _interview_ask,
        react_fn=(lambda text, _t=traits: _interview_react(text, traits=_t)) if traits is not None else _interview_react,
    )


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
    (CommandWorker wires this); plain tts otherwise, exactly as before."""
    traits = _traits(state)
    orchestrator = getattr(state, "orchestrator", None)
    if orchestrator is not None:
        trace = getattr(orchestrator, "trace", None)
        if reason and trace is not None and hasattr(trace, "expect_reason"):
            trace.expect_reason(text, reason, source)
        fn = orchestrator.perform if emotion else orchestrator.say
        kw = {"traits": traits} if (traits is not None and _accepts_kw(fn, "traits")) else {}
        if emotion:
            orchestrator.perform(text, emotion, **kw)
        else:
            orchestrator.say(text, **kw)
    else:
        fn = tts.perform if emotion else tts.say
        kw = {"traits": traits} if (traits is not None and _accepts_kw(fn, "traits")) else {}
        if emotion:
            tts.perform(text, emotion, **kw)
        else:
            tts.say(text, **kw)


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
    if memory is None:
        return None
    current = getattr(memory, "current", None)
    if callable(current):
        found = current("lives_in")
        if found:
            return found
    places = memory.facts_for("lives_in")
    return places[-1] if places else None


def _user_name(state: NikkiState) -> str:
    """What to call the user: the name they told Nikki ("my name is ...",
    semantic memory) wins over the NIKKI_OWNER_NAME default (M3)."""
    memory = getattr(state, "semantic_memory", None)
    if memory is not None:
        current = getattr(memory, "current", None)
        if callable(current):
            found = current("name")
            if found:
                return found
        names = memory.facts_for("name")
        if names:
            return names[-1]
    return _config_owner_name()


def _ask(state: NikkiState, kind: str, question: str, context: dict | None = None) -> None:
    """Ask a question the next tap answers: opened as a thread
    (nikki/ai/threads.py) *before* speaking, so even an instant reply finds
    it waiting."""
    store = getattr(state, "threads", None)
    if store is not None:
        store.open(kind, question, context)
    tts.say(question)


_EXPLICIT_COMMAND_STARTS = (
    "open ", "play ", "stop ", "remind ", "turn ", "ask nikki", "ask niki",
)
_QUESTION_COMMAND_RE = re.compile(
    r"^(?:what(?:'s|s)?|who(?:'s|s)?|how|why|when)\s+"
    r"(?:is|are|was|were|am|do|does|did|can|could|will|would|should|time|date|weather)\b"
)


def _is_registry_command(text: str) -> bool:
    """True when `text` matches a non-chat, non-ack command intent with high confidence."""
    matched = REGISTRY.match(text)
    if matched is not None and not _keyword_overreach(text):
        name = matched[0].name
        if name not in _CHAT_INTENTS and name not in _ANSWER_INTENTS:
            if not (name == "TODO_DONE" and text.startswith(("finish ", "complete "))):
                return True
    return _closest_command(text, cutoff=0.8) is not None


def _looks_like_command(text: str) -> bool:
    """An utterance that's evidently a new request rather than an answer to
    the question Nikki asked -- so a tap that moves on isn't swallowed."""
    return (
        _is_registry_command(text)
        or text.startswith(_EXPLICIT_COMMAND_STARTS)
        or _QUESTION_COMMAND_RE.match(text) is not None
    )


def _is_bare_reply(text: str) -> bool:
    """A short yes, no or "go ahead" -- an answer to some other question, never
    the place, plan or note a free-text question was waiting for."""
    words = re.sub(r"[^a-z0-9' ]+", " ", text.lower()).split()
    return 0 < len(words) <= 4 and threads.parse_yes_no(text) is not None


def _answer_weather_place(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    if _is_bare_reply(text) or _looks_like_command(text):
        return None
    info.weather(spoken_text.strip(" .,!?"))
    return "answered"


def _answer_break_offer(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    if threads.parse_later(text):
        duration = reminders.parse_duration(spoken_text)
        minutes = max(1, int(duration.total_seconds() // 60)) if duration else 10
        reminders_store = getattr(state, "reminders", None)
        if reminders_store is not None:
            reminders_store.add("take a break", timedelta(minutes=minutes))
        _say(
            state,
            f"Okay, I'll check back about a break in {minutes} minutes.",
            reason="I snoozed your break reminder because you asked to take one later.",
        )
        _action_done(state, "snooze_break", f"{minutes} minutes")
        return "later"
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
    agenda = getattr(state, "agenda", None)
    if agenda is not None:
        agenda.propose("break_return", "Welcome back. Hope that break helped.", 0.4, 3600.0, after_away=True)
    return "yes"


def _answer_plan_today(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    if _is_bare_reply(text) or _looks_like_command(text):
        return None
    _action_done(state, "plan_today", spoken_text.strip(" .,!?"))
    tts.perform("Got it, that's the plan. Let's get going.", "happy")
    return "answered"


def _answer_reminder_ack(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    what = thread.context.get("what", "")
    reminder_ids: list[str] = []
    raw_ids = thread.context.get("reminder_ids")
    if isinstance(raw_ids, (list, tuple)):
        reminder_ids.extend(str(rid) for rid in raw_ids if rid)
    single_id = thread.context.get("reminder_id")
    if single_id and str(single_id) not in reminder_ids:
        reminder_ids.append(str(single_id))
    now = datetime.now()
    verdict = threads.parse_done_or_later(text)
    if verdict == "later":
        duration = reminders.parse_duration(spoken_text)
        minutes = max(1, int(duration.total_seconds() // 60)) if duration else 10
        snoozed_any = False
        if reminder_ids and hasattr(state.reminders, "snooze"):
            for rid in reminder_ids:
                try:
                    state.reminders.snooze(rid, minutes, now=now)
                    snoozed_any = True
                except (KeyError, ValueError):
                    pass
        if not snoozed_any and (not reminder_ids or not hasattr(state.reminders, "snooze")):
            state.reminders.add(what, timedelta(minutes=minutes))
        tts.say(f"Okay, I'll remind you to {what} again in {minutes} minutes.")
        _action_done(state, "snooze_reminder", what)
        return "later"
    if verdict == "done":
        if reminder_ids and hasattr(state.reminders, "acknowledge"):
            for rid in reminder_ids:
                try:
                    state.reminders.acknowledge(rid, now=now)
                except (KeyError, ValueError):
                    pass
        tts.perform("Nice, that's done.", "happy")
        _action_done(state, "reminder_done", what)
        return "done"
    return None


_REMINDER_TIME_QUESTION = "What time should I remind you?"
_LONE_CLOCK_RE = re.compile(r"\b\d{1,2}(?::\d{2})?\b")


def _reminder_phrase(what: str) -> str:
    return what if re.match(r"(?:about|that)\b", what, re.IGNORECASE) else f"to {what}"


def _ask_reminder_time(state: NikkiState, what: str, question: str, day=None, suggested: datetime | None = None,
                       *, request_id: str | None = None) -> ActionResult:
    context = {"what": what}
    if request_id is not None:
        context["request_id"] = request_id
    if day is not None:
        context["day"] = day.isoformat()
    if suggested is not None:
        context["suggested"] = suggested.isoformat()
    _ask(state, threads.REMINDER_TIME, question, context)
    return ActionResult(intent="ASK_USER", ok=True, detail=what)


def _saved_reminder_result(row, intent):
    """Report the durable result of a keyed request, including a replay after cancellation."""
    if not row or "status" not in row:  # Explicit legacy JSON mode
        return None
    status = row["status"]
    if status == reminders.STATUS_PENDING:
        return None
    message = f"That request was already processed. Its reminder is {status}."
    tts.say(message)
    return ActionResult(intent=intent, ok=False, data={"for_model": message})


def _set_or_ask_reminder(state: NikkiState, what: str, when, *, request_id: str | None = None) -> ActionResult:
    def ask(question, day=None, suggested=None):
        return _ask_reminder_time(state, what, question, day, suggested, request_id=request_id)

    if when is None:
        return ask("When should I remind you?")
    if when.status == reminders.EXACT:
        options = {"request_id": request_id} if request_id is not None else {}
        if when.delta is not None:
            rid = state.reminders.add(what, when.delta, **options)
        else:
            due = when.fixed_instant or when.due_at
            rid = state.reminders.add_at(what, due, **options)
        spoken = when.spoken
        if request_id is not None:
            row = state.reminders.get(rid)
            previous = _saved_reminder_result(row, "set_reminder")
            if previous is not None:
                return previous
            if row and row.get("due_at") is not None:
                spoken = reminders.describe(datetime.fromtimestamp(row["due_at"]), datetime.now())
        tts.say(f"Okay, {spoken} I'll remind you {_reminder_phrase(what)}.")
        _action_done(state, "set_reminder", what)
        return ActionResult(intent="set_reminder", detail=what, is_action=False)
    if when.status == reminders.CONFIRM:
        due = when.fixed_instant or when.due_at
        return ask(f"Should I remind you {when.spoken}?", when.day, due)
    if when.status == reminders.PAST:
        passed = f"{when.spoken[:1].upper()}{when.spoken[1:]} has already passed."
        return ask(f"{passed} {_REMINDER_TIME_QUESTION}")
    if when.status == reminders.INVALID:
        return ask(f"I couldn't work out that time. {_REMINDER_TIME_QUESTION}", when.day)
    return ask(_REMINDER_TIME_QUESTION, when.day)


def _answer_reminder_time(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    what = thread.context.get("what", "")
    answer = spoken_text.strip(" .,!?")
    now = datetime.now()
    if not what or reminders.parse_request(answer, now) is not None:
        return None
    day = datetime.fromisoformat(thread.context["day"]).date() if thread.context.get("day") else None
    when = reminders.parse_when(answer, now, day=day)
    lone = _LONE_CLOCK_RE.search(answer) if when is None and len(answer.split()) <= 3 else None
    if lone is not None:
        when = reminders.parse_when(f"at {lone.group(0)}", now, day=day)
    suggested = thread.context.get("suggested")
    if when is None and suggested:
        yes = threads.parse_yes_no(text)
        if yes is False:
            _ask_reminder_time(state, what, _REMINDER_TIME_QUESTION, day, request_id=thread.context.get("request_id"))
            return "no"
        if yes is True:
            due = datetime.fromisoformat(suggested)
            status = reminders.EXACT if due.timestamp() > now.timestamp() else reminders.PAST
            local = datetime.fromtimestamp(due.timestamp(), now.tzinfo)
            when = reminders.When(status, due_at=due, day=local.date(), spoken=reminders.describe(local, now),
                                  fixed_instant=due if due.tzinfo is not None else None)
    if when is None:
        return None
    request_id = thread.context.get("request_id")
    if request_id is None and when.status == reminders.EXACT and getattr(thread, "id", None):
        request_id = f"question:{thread.id}"
    result = _set_or_ask_reminder(state, what, when, request_id=request_id)
    return "answered" if result.intent == "set_reminder" else "asked"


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
        **interview_hooks(state),
    )
    return "yes"


def _answer_note_capture(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    if _is_bare_reply(text) or _looks_like_command(text):
        return None
    body = spoken_text.strip(" .")
    if not body:
        return None
    entry = state.notes.add_note(body)
    _say(state, f"Noted: {entry['text']}.", reason="I saved your note because you answered my prompt.")
    _action_done(state, "add_note", entry["text"])
    return "captured"


def _answer_todo_capture(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    if _is_bare_reply(text) or _looks_like_command(text):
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


def _clear_remaining_plan(thread) -> list[Any]:
    ctx = getattr(thread, "context", None)
    if not isinstance(ctx, dict):
        return []
    steps = list(ctx.pop("remaining_steps", None) or ctx.pop("plan_steps", None) or [])
    ctx.pop("pending_steps", None)
    ctx.pop("plan_prompt", None)
    return steps


def _is_router_step(item: Any) -> bool:
    if isinstance(item, (tuple, list)):
        return True
    if hasattr(item, "action") and hasattr(item, "command"):
        return True
    if isinstance(item, dict):
        return "action" in item or ("intent" in item and "command" in item and "tool_name" not in item)
    return False


def _attach_remaining_to_active(state: NikkiState, remaining_steps: list[Any], plan_prompt: str | None = None) -> bool:
    store = getattr(state, "threads", None)
    active = store.active() if store is not None else None
    if active is None or active.kind not in (threads.CONFIRM, threads.AI_QUESTION):
        return False
    existing = list(active.context.get("remaining_steps") or active.context.get("plan_steps") or [])
    serialized: list[Any] = []
    for item in remaining_steps:
        if _is_router_step(item):
            serialized.append(item)
        else:
            step = PlanStep.from_spec(item)
            serialized.append(step.to_dict() if step is not None else item)
    updates: dict[str, Any] = {"remaining_steps": existing + serialized}
    if plan_prompt and "plan_prompt" not in active.context:
        updates["plan_prompt"] = plan_prompt
    store.update_active_context(kind=active.kind, **updates)
    return True


def _resume_remaining_steps(state: NikkiState, remaining_steps: list[Any], context: dict[str, Any] | None = None) -> None:
    if not remaining_steps:
        return
    ctx = context or {}
    browser = ctx.get("browser", None)
    source = ctx.get("source", "voice")
    plan_prompt = ctx.get("plan_prompt")

    if any(_is_router_step(step) for step in remaining_steps):
        if hasattr(request_router, "continue_plan"):
            request_router.continue_plan(state, remaining_steps, browser=browser, source=source)
            return
        runnable: list[tuple[str, str]] = []
        for idx, step in enumerate(remaining_steps):
            if isinstance(step, (tuple, list)) and len(step) >= 2:
                runnable.append((str(step[0]), str(step[1])))
                continue
            if not isinstance(step, dict):
                continue
            action = step.get("action", "run")
            intent_name = str(step.get("intent") or "")
            cmd = str(step.get("command") or "")
            if action == "ask" and intent_name and cmd:
                if runnable:
                    results = everyday.run_steps(state, runnable, browser=browser, source=source)
                    runnable.clear()
                    if any(r.status in ("failed", "asked") for r in results):
                        return
                matched = REGISTRY.match(cmd)
                intent = REGISTRY.get(intent_name)
                if intent is not None:
                    q = REGISTRY.confirm_question(intent, cmd, matched[1] if matched else {})
                    if q is not None and getattr(state, "threads", None) is not None:
                        ask_ctx: dict[str, Any] = {
                            "pending_intent": intent_name,
                            "text": cmd,
                            "source": source,
                            "match_info": matched[1] if matched else {},
                            "browser": browser,
                        }
                        if step.get("tool"):
                            ask_ctx["tool"] = step["tool"]
                        if isinstance(step.get("args"), dict):
                            ask_ctx["args"] = dict(step["args"])
                        rest = remaining_steps[idx + 1:]
                        if rest:
                            ask_ctx["remaining_steps"] = rest
                        state.threads.open(threads.CONFIRM, q, context=ask_ctx)
                        tts.say(q)
                        return
            elif intent_name and cmd:
                runnable.append((intent_name, cmd))
        if runnable:
            everyday.run_steps(state, runnable, browser=browser, source=source)
        return

    AIPlanner(state, browser=browser).resume_steps(remaining_steps, plan_prompt=plan_prompt)


def _answer_confirm(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    yes = threads.parse_yes_no(text)
    if thread.context.get("approval_id"):
        from nikki.agent import approvals
        return approvals.answer_by_voice(thread.context["approval_id"], yes, state)
    pending = REGISTRY.get(thread.context.get("pending_intent"))
    explicit = pending is not None and pending.explicit_confirmation
    if pending is not None and pending.name in _MEMORY_DELETE_INTENTS:
        if re.search(r"\b(?:cancel|stop|keep it|do not|don't|never mind|nevermind)\b", command_stance.normalize(text)):
            _clear_remaining_plan(thread)
            tts.say("Cancelled.")
            return "no"
    if explicit or thread.context.get("pending_mcp_tool") == "run_project_tests":
        # Conversational yes/no parsing also accepts "please" inside another request.
        if yes is True and not re.fullmatch(r"(?:yes(?:,? please)?|go ahead)[.!]?", text):
            return None
    if yes is True:
        ctx = dict(thread.context or {})
        remaining_steps = _clear_remaining_plan(thread)
        browser = ctx.get("browser", None)
        source = ctx.get("source", "voice")

        pending_mcp_tool = ctx.get("pending_mcp_tool")
        if pending_mcp_tool:
            from nikki.core.mcp import MCPClient
            args = ctx.get("args", {})
            if pending_mcp_tool == "run_project_tests":
                from nikki.core.mcp.security.confirmation_manager import project_tests_prompt

                if thread.question != project_tests_prompt(args):
                    tts.say("The project test request changed. Please ask again.")
                    return "no"
            client = MCPClient.get_instance()
            result_str = client.call_tool_sync(pending_mcp_tool, args, confirmed=True)
            clean = re.sub(r"<tool_output[^>]*>", "", result_str)
            clean = re.sub(r"</tool_output>", "", clean).strip()
            tts.perform(clean or "Done!", "happy")
            if remaining_steps:
                _resume_remaining_steps(state, remaining_steps, ctx)
            return "yes"

        pending_intent_name = ctx.get("pending_intent")
        tool_name = ctx.get("tool")
        tool_args = ctx.get("args")
        confirmed_ok = True

        if tool_name in ("run_task", "run_web_task") and isinstance(tool_args, dict):
            from nikki.agent import control as agent_control
            goal = str(tool_args.get("goal") or ctx.get("text") or "").strip()
            kind = str(tool_args.get("kind") or "").strip() or None
            ok, speech = agent_control.start(state, goal, kind)
            confirmed_ok = ok
            intent = REGISTRY.get(pending_intent_name or "AGENT_TASK")
            res = ActionResult(
                intent=intent.name if intent else "AGENT_TASK",
                ok=ok,
                speech=speech,
                detail=goal,
                is_action=ok,
                data={"for_model": speech},
            )
            if intent is not None:
                audit_intent(intent, goal, source, outcome_of(res), confirmed=True)
            respond(state, res, source=source)
        elif pending_intent_name:
            intent = REGISTRY.get(pending_intent_name)
            if intent and intent.handler:
                orig_text = ctx.get("text", "")
                match_info = ctx.get("match_info", {})
                request = {"request_id": ctx["request_id"]} if "request_id" in ctx else {}
                if explicit:
                    matched = REGISTRY.match(orig_text)
                    if not matched or matched[0] is not intent:
                        tts.say("The request changed. Please ask again.")
                        return "no"
                    request["approved_question"] = thread.question
                refusal = permission_refusal(intent, orig_text, source, confirmed=True)
                if refusal is not None:
                    respond(state, refusal, source=source)
                    return "no"
                res = intent.handler(state, orig_text, browser=browser, match_info=match_info, source=source, **request)
                audit_intent(intent, audited_text(res, orig_text), source, outcome_of(res), confirmed=True)
                if intent.risk == Risk.HIGH:
                    # Keep "run that again" from repeating a confirmed destructive action.
                    _note_action(state, intent, orig_text, res, source)
                if res:
                    confirmed_ok = bool(getattr(res, "ok", True))
                    respond(state, res, source=source)
        else:
            tts.perform("Confirmed!", "happy")

        if confirmed_ok and remaining_steps:
            _resume_remaining_steps(state, remaining_steps, ctx)
        return "yes"
    elif yes is False:
        _clear_remaining_plan(thread)
        rest = threads.rest_after_no(spoken_text)
        if rest:
            return _REDIRECT_PREFIX + rest
        tts.say("Cancelled.")
        return "no"
    return None


def _answer_weekly_review(spoken_text: str, text: str, state: NikkiState) -> str | None:
    """Handle answers to Sunday's weekly review goal question (keep/change/drop)."""
    goals = getattr(state, "goals", None)
    if re.search(r"\b(drop|delete|remove|clear|scrap)\b", text):
        weekly = goals.active("week") if goals is not None else []
        for goal in weekly:
            goals.drop(goal.text)
        if weekly:
            _say(
                state,
                f"Okay, I dropped your weekly goal{'s' if len(weekly) != 1 else ''}.",
                reason="I dropped your weekly goals because you asked to drop them during the weekly review.",
            )
            _action_done(state, "drop_weekly_goals", ", ".join(g.text for g in weekly))
        else:
            _say(
                state,
                "You don't have any active weekly goals right now.",
                reason="I checked your weekly goals during the weekly review.",
            )
        return "answered"

    if re.search(r"\b(change|update|replace|switch|edit)\b", text):
        match = re.search(
            r"\b(?:change|update|replace|switch|edit)(?:\s+(?:it|them|my\s+goals?|this\s+week'?s\s+goals?))?\s+to\s+(?P<goal>.+)$",
            spoken_text,
            re.IGNORECASE,
        )
        new_goal = match.group("goal").strip(" .") if match else ""
        if new_goal and goals is not None:
            for goal in goals.active("week"):
                goals.drop(goal.text)
            saved = goals.set("week", new_goal)
            _say(
                state,
                f"Got it. Your goal this week is now: {saved.text}.",
                reason="I updated your weekly goal during the weekly review.",
            )
            _action_done(state, "set_goal", saved.text)
            return "answered"
        prompt = "What would you like your goal for this week to be?"
        store = getattr(state, "threads", None)
        if store is not None:
            store.open(threads.AI_QUESTION, prompt, {"source": "weekly_review_change"})
        _say(state, prompt, reason="I asked for your updated weekly goal.")
        return "answered"

    if re.search(r"\bkeep\b", text) or threads.parse_yes_no(text) is True:
        weekly = goals.active("week") if goals is not None else []
        if weekly:
            names = "; ".join(g.text for g in weekly)
            _say(
                state,
                f"Got it, keeping your weekly goal{'s' if len(weekly) != 1 else ''}: {names}.",
                reason="I kept your weekly goals because you chose to keep them.",
            )
        else:
            _say(
                state,
                "Okay, keeping your weekly goals as they are.",
                reason="I kept your weekly goals as you asked.",
            )
        _action_done(state, "keep_weekly_goals")
        return "answered"

    if threads.parse_yes_no(text) is False:
        _say(
            state,
            "Okay, I'll leave your weekly goals as they are.",
            reason="I left your weekly goals unchanged.",
        )
        return "no"

    return None


def _answer_ai_question(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    ctx = dict(thread.context or {})
    source = ctx.get("source")
    if source == "weekly_review":
        outcome = _answer_weekly_review(spoken_text, text, state)
        if outcome is not None:
            return outcome

    if _is_registry_command(text):
        _clear_remaining_plan(thread)
        return None

    if source == "weekly_review_change":
        if threads.parse_yes_no(text) is False:
            _say(
                state,
                "Okay, I'll leave your weekly goals as they are.",
                reason="I left your weekly goals unchanged.",
            )
            return "no"
        new_goal = re.sub(
            r"^(?:make\s+it|set\s+it\s+to|change\s+it\s+to)\s+",
            "",
            spoken_text.strip(" ."),
            flags=re.IGNORECASE,
        ).strip(" .")
        goals = getattr(state, "goals", None)
        if new_goal and goals is not None:
            for goal in goals.active("week"):
                goals.drop(goal.text)
            saved = goals.set("week", new_goal)
            _say(
                state,
                f"Got it. Your goal this week is now: {saved.text}.",
                reason="I updated your weekly goal during the weekly review.",
            )
            _action_done(state, "set_goal", saved.text)
            return "answered"

    if source == "kill_disambiguation":
        pid_match = re.search(r"\b(\d+)\b", text)
        if pid_match:
            pid = int(pid_match.group(1))
            proc_name = ctx.get("target") or "that"
            prompt = f"Are you sure you want to terminate {proc_name} process ID {pid}?"
            if getattr(state, "threads", None) is not None:
                state.threads.open(
                    threads.CONFIRM,
                    prompt,
                    context={"pending_mcp_tool": "kill_process", "args": {"pid": pid, "process_name": proc_name}, "source": "voice"},
                )
            _say(state, prompt, reason="I asked you to confirm before terminating that process.")
            return "answered"

    remaining_steps = _clear_remaining_plan(thread)
    browser = ctx.get("browser", None)
    conv = getattr(state, "conversation", None)
    history_msgs = conv.build_history() if conv is not None else []
    plan_prompt = ctx.get("plan_prompt")

    if llm.available():
        prompt = spoken_text if history_msgs else (f"{plan_prompt}: {spoken_text}" if plan_prompt else spoken_text)
        if _ai_tools_enabled() and (source == "ai_planner" or bool(remaining_steps) or _wants_action(text)):
            if _plan_with_tools(state, prompt, history_msgs, browser=browser):
                if remaining_steps and not _attach_remaining_to_active(state, remaining_steps, plan_prompt=plan_prompt):
                    _resume_remaining_steps(state, remaining_steps, ctx)
                return "answered"
        question = getattr(thread, "question", "") or ""
        reply_prompt = spoken_text if history_msgs else (f"{question}\nUser answered: {spoken_text}" if question else spoken_text)
        if _stream_ai_reply(state, reply_prompt, history_msgs):
            if remaining_steps:
                _resume_remaining_steps(state, remaining_steps, ctx)
            return "answered"

    if remaining_steps:
        _resume_remaining_steps(state, remaining_steps, ctx)
        return "answered"

    if spoken_text.strip():
        _action_done(state, "ai_question", spoken_text.strip(" .,!?"))
        _say(state, "Got it, thanks.", reason="I acknowledged your answer to my question.")
        return "answered"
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
        elif context.get("action_kind") in ("task", "steps") or context.get("steps"):
            triggers.execute_suggestion(state, kind, context, confirmed=True)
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


def _answer_memory_conflict(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    from nikki.ai import memory_reconcile

    memory = getattr(state, "semantic_memory", None)
    context = thread.context
    choice = memory_reconcile.parse_conflict_answer(text, context.get("old_key", ""), context.get("new_key", ""))
    if memory is None or choice is None or not callable(getattr(memory, "resolve_conflict", None)):
        return None
    try:
        settled = memory.resolve_conflict(context.get("fact_id", ""), choice)
    except Exception:
        _say(state, "I couldn't save that memory change right now, so I left it as it is.",
             reason="I said that because updating the memory store failed.")
        return "error"
    if settled is None:
        _say(state, "That one has already changed, so I left it as it is.",
             reason="I said that because the memory you answered about had already been updated.")
        return "stale"
    old, new = settled
    if choice == "new":
        line = f"Got it, {new} from now on. I'll keep {old} as history."
    elif choice == "old":
        line = f"Okay, I'll stick with {old}."
    else:
        line = f"Okay, I'll keep both {old} and {new}."
    _say(state, line, reason="I said that because you told me which of two memories is current.")
    return choice


def _answer_reference_choice(spoken_text: str, text: str, thread, state: NikkiState) -> str | None:
    from nikki.ai import references

    context = thread.context or {}
    candidates = [str(c) for c in context.get("candidates") or [] if str(c).strip()]
    choice = references.choose(spoken_text, candidates)
    if choice is None and context.get("expired") and candidates:
        yes = threads.parse_yes_no(text)
        if yes is False:
            _say(state, "Okay. Tell me which one you mean.", reason="I said that because you told me it wasn't the earlier one.")
            return "no"
        if yes:
            choice = candidates[0]
    if choice is None:
        return None
    kind = context.get("kind") or "reference"
    if kind == "task":
        from nikki.agent import control
        from nikki.mind import work_state

        task_id = (context.get("task_ids") or {}).get(choice, "")
        ok, message = (control.resume_task(task_id, state, confirmed=True) if context.get("confirm")
                       else control.resume_task(task_id, state))
        if not ok and not context.get("confirm") and work_state.is_confirm_question(message):
            _ask(state, threads.REFERENCE_CHOICE, message, {
                "kind": "task", "candidates": [choice], "task_ids": {choice: task_id}, "expired": True, "confirm": True})
            return "asked"
        _say(state, message, reason="I said that because you told me which unfinished task to continue.")
        return "resumed" if ok else "refused"
    if kind == "action":
        _repeat_action(state, choice, (context.get("risks") or {}).get(choice, "medium"))
        return "repeated"
    template = str(context.get("template") or "{}")
    try:
        rewritten = template.format(choice)
    except (IndexError, KeyError, ValueError):
        return None
    references.note_reading(state, references.Reading(text=str(context.get("original") or rewritten), rewritten=rewritten))
    handle(rewritten, None, state, source=str(context.get("source") or "voice"))
    return "chosen"


def _repeat_action(state: NikkiState, request: str, risk: str = "low", browser: Any = None):
    source = "voice" if risk == "low" else "reference"
    result = REGISTRY.dispatch(state, request, browser=browser, source=source)
    if result is None:
        _say(state, f"I couldn't run \"{request}\" again; it no longer matches a command.",
             reason="I said that because the earlier request no longer matches anything I can do.")
    return result


_REFERENCE_REWRITABLE = frozenset({
    "OPEN_APP", "OPEN_WEBSITE", "BROWSE_OPEN", "WEB_SEARCH", "YOUTUBE_SEARCH", "DEFINE", "WHO_IS", "BOOK_SEARCH",
    "MCP_SEARCH_FILES", "AGENT_TASK",
})


def _follow_up_references(state: NikkiState, spoken_text: str, text: str, source: str = "voice") -> str | None:
    from nikki.ai import references

    matched = REGISTRY.match(text)
    if matched is not None and matched[0].name not in _REFERENCE_REWRITABLE and matched[0].name not in _CHAT_INTENTS:
        return spoken_text
    name = references.entity_follow_up(spoken_text)
    if name:
        try:
            found = references.about(state, name)
        except Exception:
            found = []
        if found:
            _say(state, " ".join(found), reason=f"I said that because you asked about {name} and I found it in what you told me.")
            _action_done(state, "entity_follow_up", name)
            return None
    same = references.same_for(state, spoken_text)
    if same is not None:
        if same.status != references.RESOLVED:
            _say(state, "I'm not sure what you'd like me to do again. Tell me the whole request.",
                 reason="I said that because I couldn't find an earlier request to repeat.")
            return None
        references.note_reading(state, references.Reading(text=spoken_text, resolutions=[same], rewritten=same.value))
        return same.value
    if not references.has_reference(spoken_text):
        return spoken_text
    try:
        reading = references.read(state, spoken_text)
    except Exception:
        debug_log.log("references", action="resolve_failed")
        return spoken_text
    if not reading.resolutions:
        return spoken_text
    pending = reading.needs_answer
    if pending is None:
        references.note_reading(state, reading)
        return reading.rewritten or spoken_text
    question = references.clarify(pending)
    if pending.status in (references.AMBIGUOUS, references.EXPIRED) and pending.candidates and getattr(state, "threads", None):
        _ask(state, threads.REFERENCE_CHOICE, question, {
            "kind": "reference",
            "original": spoken_text,
            "template": references.template(spoken_text, pending, reading.resolutions),
            "candidates": list(pending.candidates),
            "expired": pending.status == references.EXPIRED,
            "source": source,
        })
        return None
    _say(state, question, reason=f"I asked because I couldn't tell what {speech_arbiter.quote_snippet(pending.expression)} refers to.")
    return None


_THREAD_ANSWERS = {
    threads.REFERENCE_CHOICE: _answer_reference_choice,
    threads.MEMORY_CONFLICT: _answer_memory_conflict,
    threads.CONFIRM_SITUATION: _answer_confirm_situation,
    threads.TASK_STRIKE: _answer_task_strike,
    threads.SUGGESTION: _answer_suggestion,
    threads.WEATHER_PLACE: _answer_weather_place,
    threads.BREAK_OFFER: _answer_break_offer,
    threads.PLAN_TODAY: _answer_plan_today,
    threads.REMINDER_ACK: _answer_reminder_ack,
    threads.REMINDER_TIME: _answer_reminder_time,
    threads.MEETING_CHECKIN: _answer_meeting_checkin,
    threads.PRACTICE_OFFER: _answer_practice_offer,
    threads.NOTE_CAPTURE: _answer_note_capture,
    threads.TODO_CAPTURE: _answer_todo_capture,
    threads.CONFIRM: _answer_confirm,
    threads.AI_QUESTION: _answer_ai_question,
}


_REDIRECT_PREFIX = "redirect:"


def _needs_local_ok(context: dict[str, Any]) -> bool:
    from nikki.agent import approvals, tool_registry

    if approvals.answer_channel() != "api":
        return False
    if context.get("approval_id"):
        return approvals.shared().needs_local(context["approval_id"])
    args = context.get("args") if isinstance(context.get("args"), dict) else {}
    tool = context.get("pending_mcp_tool")
    if tool:
        return tool_registry.tier(tool_registry.spec_for(tool), args) in ("high", "forbidden")
    if not context.get("pending_intent"):
        return False
    intent = REGISTRY.get(context["pending_intent"])
    if intent is None or intent.explicit_confirmation:
        return True
    return tool_registry.tier(tool_registry.intent_spec(intent), args) in ("high", "forbidden")


def _resolve_open_thread(spoken_text: str, state: NikkiState) -> bool | str:
    """If Nikki is waiting on an answer (nikki/ai/threads.py), treat this
    utterance as it and return True. One that isn't an answer still closes
    the thread -- the user moved on -- and returns False, so normal
    dispatch handles it."""
    store = getattr(state, "threads", None)
    thread = store.take() if store is not None else None
    if thread is None:
        return False
    text = spoken_text.lower().strip()
    cancel_requested = threads.is_cancel(text)
    if cancel_requested and thread.kind != threads.TASK_STRIKE:
        if thread.context.get("approval_id"):
            from nikki.agent import approvals
            approvals.answer_by_voice(thread.context["approval_id"], False, state, speak=False)
        _clear_remaining_plan(thread)
        store.finish(thread, "cancelled")
        _say(state, "Okay, never mind.", reason=f"I said that because you cancelled my {thread.kind.replace('_', ' ')} question.")
        return True
    if thread.kind == threads.CONFIRM and threads.parse_yes_no(text) is True and _needs_local_ok(thread.context):
        from nikki.agent import approvals

        store.open(thread.kind, thread.question, thread.context, now=thread.opened_at)
        _say(state, approvals.NEEDS_LOCAL, reason="I said that because a yes over the API can't approve this one.")
        return True
    with _trace_scope(state, f"I said that because you answered my {thread.kind.replace('_', ' ')} question.", source=f"thread:{thread.kind}"):
        outcome = _THREAD_ANSWERS[thread.kind](spoken_text, text, thread, state)
    if isinstance(outcome, str) and outcome.startswith(_REDIRECT_PREFIX):
        store.finish(thread, "no")
        return outcome[len(_REDIRECT_PREFIX):]
    if outcome is None and cancel_requested:
        _clear_remaining_plan(thread)
        store.finish(thread, "cancelled")
        _say(state, "Okay, never mind.", reason=f"I said that because you cancelled my {thread.kind.replace('_', ' ')} question.")
        return True
    if outcome is None and thread.kind == threads.CONFIRM:
        if not _looks_like_command(text) and not thread.context.get("reprompted"):
            store.open(thread.kind, thread.question, {**thread.context, "reprompted": True}, now=thread.opened_at)
            _say(state, thread.question, reason="I repeated the question because your answer was unclear.")
            return True
        _clear_remaining_plan(thread)
    store.finish(thread, outcome or "ignored")
    return outcome is not None


def _plan_with_tools(
    state: NikkiState,
    prompt: str,
    history_msgs: list[dict],
    browser: Any | None = None,
) -> bool:
    """M6: lets the AI act -- play music, set a reminder, open an app, search the web,
    start an interview -- through the intent registry's safety tiers (ai/planner.py)
    with multi-turn conversational context and entity resolution.
    Returns False when the planner couldn't run (no tool support, network error),
    so the caller falls back to the plain streamed reply."""
    bus = getattr(state, "bus", None)
    if bus is not None:
        bus.publish("state_changed", status="thinking")
    thinking = _start_thinking_timer()
    try:
        result = AIPlanner(state, browser=browser).plan_and_run(prompt, history_msgs)
    finally:
        if thinking is not None:
            thinking.cancel()
    if not result.ok:
        return False
    spoke = False
    if result.final_speech:
        from nikki.ai import intelligence, reply_guard

        speech, stage_body = intelligence.clean_for_conversation_ux(result.final_speech)
        if speech:
            cleaned = reply_guard.clean(speech, allow_claims=bool(result.steps))
            speech = cleaned if (cleaned or not result.steps) else speech
        if speech:
            has_music = any(s.tool_name == "play_music" for s in result.steps)
            any_failed = any(getattr(s, "ok", True) is False for s in result.steps)
            raw_emotion = getattr(result, "emotion", None)
            emotion = intelligence._normalize_emotion(raw_emotion) if raw_emotion else None
            if emotion is None:
                if has_music:
                    emotion = "happy"
                elif any_failed:
                    emotion = "concerned"
                else:
                    emotion = getattr(state, "mood", None) or "content"
            body = stage_body or ("dance" if has_music else None)
            traits = _traits(state)
            kw = {"traits": traits} if (traits is not None and _accepts_kw(tts.perform, "traits")) else {}
            tts.perform(speech, emotion=emotion, body=body, **kw)
            spoke = True
    return bool(result.steps or spoke)


_THINKING_AFTER_S = 2.5
_FALLBACK_THINKING_LINES = ("Hmm.", "Hmm, let me think.", "Okay, one sec.", "Let me think.", "Mm, good question.")
_last_thinking_line: str | None = None


def _thinking_lines() -> tuple[str, ...]:
    """Return Nikki's thinking signature phrases with a safe fallback."""
    try:
        lines = tuple(character.NIKKI.signature_phrases.get("thinking") or ())
        if lines:
            return lines
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.commands:1937", _nikki_exc)
    return _FALLBACK_THINKING_LINES


_THINKING_LINES = _thinking_lines()


def _thinking_sounds_on() -> bool:
    import os

    return os.getenv("NIKKI_THINKING_SOUNDS", "true").strip().lower() != "false"


def _start_thinking_timer() -> threading.Timer | None:
    if not _thinking_sounds_on():
        return None
    timer = threading.Timer(_THINKING_AFTER_S, _say_thinking)
    timer.daemon = True
    timer.start()
    return timer


def _say_thinking() -> None:
    """The slow-reply filler: never over something she's already saying,
    never after an interruption, never the same one twice running, and
    kept out of the conversation history (record_as="") so the model
    doesn't learn to open every reply with it."""
    global _last_thinking_line
    if tts.interrupted() or tts.is_busy() or tts.is_speaking():
        return
    pool = _thinking_lines()
    choices = [line for line in pool if line != _last_thinking_line] or list(pool)
    line = random.choice(choices)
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
    thinking = _start_thinking_timer()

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

        for item in generator:
            sentence = ""
            emotion = None
            body = None
            if isinstance(item, tuple):
                sentence, emotion = item
            elif isinstance(item, dict) and item.get("offline"):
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
                break
            if emotion and reply_emotion is None:
                reply_emotion = emotion
                if state.bus is not None:
                    state.bus.publish("llm_emotion", emotion=emotion)
            if sentence:
                if reply_emotion is None:
                    inferred = llm.infer_emotion(sentence)
                    if inferred:
                        reply_emotion = inferred
                        if state.bus is not None:
                            state.bus.publish("llm_emotion", emotion=inferred)
                spoke = True
                traits = _traits(state)
                kw = {"traits": traits} if (traits is not None and _accepts_kw(tts.perform, "traits")) else {}
                queued.append(tts.perform(sentence, emotion=reply_emotion or getattr(state, "mood", None), body=body, wait=False, **kw))
                if len(queued) > 1:
                    _wait_spoken(queued.pop(0))
    except Exception as exc:
        debug_log.log("llm", action="stream_reply", status="error", error=type(exc).__name__)
    finally:
        if thinking is not None:
            thinking.cancel()
        for done in queued:
            _wait_spoken(done)

    return spoke


def _wait_spoken(done) -> None:
    """Block until a sentence queued with wait=False has been played (or
    dropped). None: there was nothing to wait for."""
    if done is not None:
        done.wait()


_CHAT_INTENTS = frozenset({
    "HOW_DO_YOU_FEEL", "AFFECTION_STATUS", "RELATIONSHIP_STATUS", "NAME_TELL",
    "GREETING_HELLO", "GREETING_TIME_OF_DAY", "HAPPY_BIRTHDAY",
    "THANK_YOU", "APOLOGY", "USER_EMPATHY", "ABOUT_NIKKI",
    "FUN_FACT", "HOW_IS_YOUR_DAY", "CONVERSATIONAL_OK", "PRAISE",
})

_SHORT_ONLY_INTENTS = {"HELP": 4, "BYE": 5, "QUIT": 4, "JOKE": 10, "PRAISE": 6, "SYSTEM_STATUS": 8, "GESTURE_CONTROL": 9}

_MUTE_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|hey|nikki|niki|please|just|now|you can|can you|could you)[ ,]+)*"
    r"(?:mute(?:\s+(?:the\s+)?mic(?:rophone)?)?|go to sleep)(?:[ ,]+(?:now|nikki|niki|please|yourself|for a (?:bit|while)))*[ .!]*$"
)
_WAKE_RE = re.compile(r"\b(?:unmute|wake up|nikki|niki|nicki|nicky|nikky)\b")
_UNMUTE_TOGGLE_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|hey|nikki|niki|please|just|now)[ ,]+)*"
    r"(?:toggle\s+(?:the\s+)?(?:mic(?:rophone)?\s+)?mute|toggle\s+(?:the\s+)?mic(?:rophone)?|unmute(?:\s+(?:the\s+)?mic(?:rophone)?)?)\b"
)
_LIVE_AGENT_INTENTS = frozenset({
    "STOP_EVERYTHING",
    "AGENT_STOP",
    "AGENT_PAUSE",
    "AGENT_RESUME",
    "AGENT_TAKE_CONTROL",
    "AGENT_GO_BACK",
    "AGENT_STEER",
    "AGENT_NEXT_TASK",
})
_PREFERENCE_INTENTS = frozenset({"PREFERENCE_STATEMENT", "RECALL_PREFERENCE", "EXPLAIN_PREFERENCE",
                                 "REFERENCE_REPEAT", "REFERENCE_CONTINUE_TASK", "WORK_START", "WORK_PROGRESS",
                                 "WORK_PAUSE", "WORK_CANCEL", "WORK_STATUS", "WORK_CONTINUE"})
_IMMEDIATE_STREAM_INTENTS = frozenset({
    "STOP_EVERYTHING",
    "AGENT_STOP",
    "AGENT_PAUSE",
    "AGENT_RESUME",
    "AGENT_TAKE_CONTROL",
    "AGENT_GO_BACK",
})
_NON_TASK_STREAM_INTENTS = _CHAT_INTENTS | frozenset({
    "SYSTEM_TIME",
    "SYSTEM_DATE",
    "SYSTEM_BATTERY",
    "SYSTEM_STATUS",
    "WEATHER_CURRENT",
    "JOKE",
    "HELP",
    "BYE",
    "QUIT",
})

_RESUME_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|sorry|yeah|yes|right|haan|acha|nikki)[,.!]*\s+)*"
    r"(?:go on|go ahead|continue|keep going|carry on|what were you saying|you were saying"
    r"|finish what you were saying|finish your sentence|sorry,? go ahead)"
    r"(?:[,\s]+(?:nikki|please|sorry))*[.!?]*$"
)


def _work_in_open_app(state: NikkiState, spoken_text: str, text: str, source: str) -> bool:
    from nikki.agent import app_work, control, followup

    if app_work.current() is None or control.active_runner() is not None:
        return False
    if followup.declines(text):
        app_work.answered()
        _say(state, "Okay, I'll leave it.", reason="I dropped my question because you said no.")
        return True

    def taken(_said: str) -> bool:
        matched = REGISTRY.match(text)
        return matched is not None and matched[0].name not in _CHAT_INTENTS and matched[0].name != "AGENT_TASK"

    goal = followup.goal_for(spoken_text, taken_elsewhere=taken)
    if not goal:
        return False
    intent = REGISTRY.get("AGENT_TASK")
    refusal = permission_refusal(intent, spoken_text, source) if intent is not None else None
    if refusal is not None:
        respond(state, refusal, source=source)
        return True
    ok, speech = control.start(state, goal, "apps")
    _say(state, speech, reason=f"I took {speech_arbiter.quote_snippet(spoken_text)} as the next step in the app we're working in.")
    _action_done(state, "agent_task", spoken_text, ok=ok)
    return True


def _continue_open_work(state: NikkiState, spoken_text: str, text: str, browser: Any, source: str) -> bool:
    from nikki.agent import control
    from nikki.ai import references
    from nikki.mind import work_state

    found = work_state.parse_continue(text)
    if not found or not found.get("bare") or control.active_runner() is not None:
        return False
    store = work_state.store_for(state)
    if store is None:
        return False
    status, _tasks = references.unfinished_tasks(store, {"session": work_state.session_of(state)})
    if status not in (references.RESOLVED, references.AMBIGUOUS):
        return False
    intent = REGISTRY.get("WORK_CONTINUE")
    if intent is None:
        return False
    refusal = permission_refusal(intent, spoken_text, source)
    if refusal is not None:
        respond(state, refusal, source=source)
        return True
    with _trace_scope(state, f"I picked your work back up because you said {speech_arbiter.quote_snippet(spoken_text)}.",
                      source="work_state"):
        intent.handler(state, spoken_text, match_info=found, browser=browser, source=source)
    return True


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

_ANSWER_INTENTS = frozenset({"CONFIRM", "CANCEL"})

def _wants_action(text: str) -> bool:
    """Might this need one of the planner's tools? Excludes pure meta/chat requests
    like asking Nikki to give shorter answers or describing her capabilities."""
    from nikki.agent import goals

    return goals.wants_action(text)


def _answers_her_question(text: str, conv) -> bool:
    """A bare "yeah" / "nope" right after Nikki asked something."""
    if conv is None or not conv.answering_question():
        return False
    matched = REGISTRY.match(text)
    return matched is not None and matched[0].name in _ANSWER_INTENTS


_NEGATED_RE = re.compile(r"^(?:no,?\s+|nope,?\s+)?(?:not|don'?t|do not|never|no need (?:to|for))\b(?! disturb)")
_NEGATION_OK = {"CANCEL", "CANCEL_REMINDER", "STOP_MUSIC", "STOP_INTERVIEW", "PET_STOP_FOLLOW", "GUARD_MODE_OFF",
                "ACCESSIBILITY_OFF", "LARGE_TARGET_OFF", "STOP_SUGGESTING", "STOP_ALL_SUGGESTIONS", "FORGET_THIS",
                "FORGET_ABOUT", "FORGET_TODAY", "FORGET_ALL_MEMORY", "CORRECT_LAST_FACT", "APOLOGY", "USER_EMPATHY",
                "PREFERENCE_STATEMENT"}


def _keyword_overreach(text: str) -> bool:
    """A one-keyword command matched inside a longer sentence, or a command
    the sentence negates."""
    matched = REGISTRY.match(text)
    if matched is None:
        return False
    name = matched[0].name
    if name not in _NEGATION_OK and (
        _NEGATED_RE.match(text.lower().strip())
        or (matched[0].risk != Risk.LOW and command_stance.negated_request(text))
    ):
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
        line = _cant_answer_line(True)
    else:
        from nikki.ai import intelligence

        line = intelligence.honest_offline_response(state).speech
    reason = "I reported my status honestly because my AI brain is unreachable right now."
    _say(state, line, reason=reason)


def _ai_reply(state: NikkiState, spoken_text: str, conv, tools: bool = True, browser: Any | None = None) -> bool:
    """Answer through the model -- acting through safe tools when that's
    what's asked, else just talking -- then let the reflector learn from
    the exchange. False if the model couldn't be reached."""
    history_msgs = conv.build_history() if conv is not None else []
    use_tools = tools and _ai_tools_enabled() and _wants_action(spoken_text.lower())
    with llm.interactive_turn():
        replied = (use_tools and _plan_with_tools(state, spoken_text, history_msgs, browser=browser)) or _stream_ai_reply(
            state, spoken_text, history_msgs
        )
    reflector = getattr(state, "reflector", None)
    if replied and reflector is not None:
        reflector.note_exchange()
    if replied:
        getattr(daily, "mark_chatted_today", lambda *a, **kw: None)(state)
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


_CLARIFICATION_LINES = (
    "Sorry, I didn't quite catch that — could you say it again?",
    "I think I misheard that bit — could you repeat or confirm what you said?",
    "That came through a little unclear — mind saying it again?",
    "Wait, say that again? I didn't catch it clearly.",
)
_last_clarification_line: str | None = None


def _clarification_line() -> str:
    global _last_clarification_line
    choices = [line for line in _CLARIFICATION_LINES if line != _last_clarification_line] or list(_CLARIFICATION_LINES)
    _last_clarification_line = random.choice(choices)
    return _last_clarification_line


def _record_user_turn(spoken_text: str, state: NikkiState) -> None:
    history.record(spoken_text)
    _apply_passive_memory(spoken_text, state)
    conv = getattr(state, "conversation", None)
    if conv is not None:
        conv.add_user(spoken_text)
        _refresh_topic_hint(conv)
    bus = getattr(state, "bus", None)
    if bus is not None:
        bus.publish("user_said", text=spoken_text)


def _refresh_topic_hint(conv: Any) -> None:
    from nikki.ai import topic

    try:
        stt.set_context_hint(topic.current(conv.recent_user_text(4)))
    except Exception:
        debug_log.log("stt", action="topic_hint", status="error")


def _dispatch_intent(state: NikkiState, spoken_text: str, browser: Any | None, source: str,
                     require_confirmation: bool = False):
    if require_confirmation:
        if everyday.enabled():
            return everyday.dispatch_checked(
                state, spoken_text, browser=browser, source=source,
                dispatch=functools.partial(REGISTRY.dispatch, require_confirmation=True),
            )
        return REGISTRY.dispatch(state, spoken_text, browser=browser, source=source, require_confirmation=True)
    if everyday.enabled():
        return everyday.dispatch_checked(state, spoken_text, browser=browser, source=source)
    return REGISTRY.dispatch(state, spoken_text, browser=browser, source=source)


def _has_active_task() -> bool:
    try:
        from nikki.agent import control as agent_control

        return agent_control.active_runner() is not None
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.commands:2449", _nikki_exc)
        return False


def _try_early_start(state: NikkiState, spoken_text: str, *, finalize: bool, source: str) -> tuple[bool, bool, str]:
    """Invoke control.early_start_or_append defensively when streaming clauses arrive.

    Returns (handled, ok, speech).
    """
    try:
        from nikki.agent import control as agent_control
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.commands:2460", _nikki_exc)
        return False, False, ""

    prewarm = getattr(agent_control, "prewarm", None)
    if callable(prewarm) and not finalize:
        try:
            prewarm(state) if _accepts_kw(prewarm, "state") or inspect.signature(prewarm).parameters else prewarm()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.commands:2467", _nikki_exc)

    fn = getattr(agent_control, "early_start_or_append", None)
    if not callable(fn):
        return False, False, ""

    try:
        sig = inspect.signature(fn)
        params = sig.parameters
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        kw: dict[str, Any] = {}
        if has_varkw or "finalize" in params:
            kw["finalize"] = finalize
        if has_varkw or "source" in params:
            kw["source"] = source
        result = fn(state, spoken_text, **kw)
    except TypeError:
        try:
            result = fn(state, spoken_text)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.commands:2487", _nikki_exc)
            return False, False, ""
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.commands:2489", _nikki_exc)
        return False, False, ""

    if isinstance(result, tuple) and len(result) >= 2:
        ok, speech = bool(result[0]), str(result[1] or "")
    else:
        ok, speech = bool(result), ""
    if ok or speech:
        return True, ok, speech
    return False, False, ""


def needs_complete_memory_turn(state, text: str) -> bool:
    """Clause listeners lack the full negation, target and confirmation context."""
    if _mentions_memory_deletion(text):
        return True
    store = getattr(state, "threads", None)
    pending = store.active() if store is not None else None
    return bool(pending and pending.context.get("pending_intent") in _MEMORY_DELETE_INTENTS)


def _mentions_memory_deletion(text: str) -> bool:
    return any(trigger.search(text.lower()) for trigger in _MEMORY_DELETE_INTENTS.values())


def handle(
    spoken_text: str | None,
    browser: Any,
    state: NikkiState,
    source: str = "voice",
    *,
    streaming_clause: bool = False,
    finalize: bool = False,
) -> None:
    if not spoken_text:
        if streaming_clause and finalize and _has_active_task():
            _try_early_start(state, "", finalize=True, source=source)
        return
    text = spoken_text.lower().strip()
    if not text:
        if streaming_clause and finalize and _has_active_task():
            _try_early_start(state, "", finalize=True, source=source)
        return

    bus = getattr(state, "bus", None)

    if streaming_clause and needs_complete_memory_turn(state, text):
        return

    if state.muted:
        if muted_reply(text) is None:
            _record_user_turn(spoken_text, state)
            state.muted = False
            state.focus_until = None
            if bus is not None:
                bus.publish("mute_changed", muted=False)
                bus.publish("companion_request", mode="wake_up")
            owner = _config_owner_name()
            wake_line = f"I'm back, {owner}." if owner and owner != "Boss" else "I'm back."
            _say(state, wake_line, "happy", reason="I woke back up because you called my name while I was muted.")
            _action_done(state, "unmute")
        elif source == "voice" and (stt.is_low_confidence() or stt_filter.is_stray_noise(spoken_text)):
            return
        elif _muted_reminder_due():
            _say(state, _MUTED_REMINDER, reason="I reminded you I was muted because you spoke without waking me first.")
        return

    distress_level = llm.detect_distress(spoken_text)
    if distress_level == "crisis":
        _record_user_turn(spoken_text, state)
        _feel_social_cue(spoken_text, state)
        if getattr(state, "journal", None) is not None:
            state.journal.record("feeling", "user shared acute distress", {"mood": "nervous", "cause": "user_crisis"})
        with _trace_scope(state, "I stayed supportive and shared crisis helpline resources because you sounded in deep distress.", source="care"):
            _say(
                state,
                "I'm really glad you told me, and you don't have to carry this alone. "
                "Please reach out to someone you trust right now, or contact your local crisis helpline "
                "(such as 988 in the US/Canada, 111 in the UK, Tele-MANAS at 14416 in India, or findahelpline.com) for free 24/7 support.",
                emotion="content",
                reason="I offered calm crisis support because your message signaled acute distress.",
            )
        return

    if source == "voice" and (stt.is_low_confidence() or stt_filter.is_stray_noise(spoken_text)):
        debug_log.log(
            "stt",
            action="clarification_guard",
            confidence=getattr(stt, "last_confidence", None),
            avg_logprob=getattr(stt, "last_avg_logprob", None),
            stray=stt_filter.is_stray_noise(spoken_text),
        )
        with _trace_scope(state, "I asked you to repeat that because the audio was unclear or low confidence.", source="stt_clarify"):
            _say(
                state,
                _clarification_line(),
                emotion="curious",
                reason="I asked for clarification because I wasn't sure I heard you clearly.",
            )
        return

    _record_user_turn(spoken_text, state)
    conv = getattr(state, "conversation", None)

    if _handle_silent_mode(state, text):
        return

    wants_quiet, quiet_for = quiet.quiet_request(text)
    if _MUTE_RE.match(text) or wants_quiet:
        global _last_muted_reminder
        state.muted = True
        _last_muted_reminder = float("-inf")
        if bus is not None:
            bus.publish("mute_changed", muted=True)
        if quiet_for is not None:
            state.focus_until = datetime.now() + quiet_for
            minutes = int(quiet_for.total_seconds() // 60)
            line = f"Okay, quiet for {minutes} minutes. Call my name if you need me sooner."
        else:
            line = "Okay, I'll be quiet. Call my name when you want me back."
            if bus is not None and "sleep" in text:
                bus.publish("companion_request", mode="sleep")
        _say(state, line, reason="I went quiet because you asked me to.")
        _action_done(state, "mute", f"{int(quiet_for.total_seconds() // 60)} minutes" if quiet_for else "")
        return

    _feel_social_cue(spoken_text, state)

    resolved = _resolve_open_thread(spoken_text, state)
    if isinstance(resolved, str):
        spoken_text, text = resolved, resolved.lower().strip()
    elif resolved:
        return

    memory_deletion_mentioned = _mentions_memory_deletion(text)
    if memory_deletion_mentioned and REGISTRY.match(text) is None:
        if not llm.available() or not _ai_reply(state, spoken_text, conv, tools=False, browser=browser):
            line = "I've kept your memories."
            if command_stance.memory_intention(text) == command_stance.REMEMBER:
                line += " To save a fact, say 'remember that' followed by the fact."
            _say(state, line)
        return

    quick_match = agent_intents.match_quick_control(text)
    if quick_match is not None:
        res = agent_intents.handle_quick_control(state, spoken_text, quick_match)
        if res is not None:
            _action_done(state, res.intent.lower(), res.detail or spoken_text, ok=res.ok)
            return

    if not streaming_clause and source != "reference" and _work_in_open_app(state, spoken_text, text, source):
        return

    if not streaming_clause and source != "reference":
        followed = _follow_up_references(state, spoken_text, text, source)
        if followed is None:
            return
        if followed != spoken_text:
            spoken_text = followed
            text = followed.lower().strip()

    matched_live = REGISTRY.match(text)
    live_name = matched_live[0].name if (matched_live is not None and not _keyword_overreach(text)) else ""
    if live_name:
        from nikki.agent import tool_registry

        if (tool_registry.intent_permission(live_name) == "network_lookup"
                or live_name in tool_registry.ONLINE_SEARCH_TOOLS):
            refusal = permission_refusal(matched_live[0], spoken_text, source)
            if refusal is not None:
                respond(state, refusal, source=source)
                return
        paint_task = live_name == "AGENT_TASK" and (matched_live[1] or {}).get("kind") == "nuace"
        if (not streaming_clause and paint_task) or (streaming_clause and live_name in _IMMEDIATE_STREAM_INTENTS) or (
            not streaming_clause and (live_name in _LIVE_AGENT_INTENTS or live_name in _PREFERENCE_INTENTS)
        ):
            if _dispatch_intent(state, spoken_text, browser, source) is not None:
                return

    if streaming_clause and (live_name not in _NON_TASK_STREAM_INTENTS or _has_active_task()):
        handled, ok, speech = _try_early_start(state, spoken_text, finalize=finalize, source=source)
        if handled:
            if ok:
                _action_done(state, "streaming_clause", spoken_text)
            if speech and (finalize or not ok):
                _say(state, speech, reason=f"I handled {speech_arbiter.quote_snippet(spoken_text)}.")
            return

    if distress_level == "distress":
        if getattr(state, "journal", None) is not None:
            state.journal.record("feeling", "user sounded overwhelmed", {"mood": "nervous", "cause": "user_distress"})
        with _trace_scope(state, f"I replied gently because you sounded overwhelmed in {speech_arbiter.quote_snippet(spoken_text)}.", source="care"):
            if llm.available() and _ai_reply(state, spoken_text, conv, tools=False, browser=browser):
                return
            _say(
                state,
                smalltalk.distress_reply(history=getattr(state, "dialogue_history", None)),
                emotion="empathetic",
                reason="I stayed supportive offline because your message sounded deeply distressed.",
            )
            return

    if _RESUME_RE.match(text) and _resume_cut_off(state, spoken_text, conv):
        return

    if _continue_open_work(state, spoken_text, text, browser, source):
        return

    if not memory_deletion_mentioned and _is_contextual_action(text, conv) and llm.available() and _ai_tools_enabled():
        history_msgs = conv.build_history() if conv is not None else []
        with _trace_scope(state, f"I resolved and executed your contextual action for {speech_arbiter.quote_snippet(spoken_text)}.", source="llm_planner"):
            if _plan_with_tools(state, spoken_text, history_msgs, browser=browser):
                return

    dialogue_classifier_shadow.observe(spoken_text, conv, source=source)

    routed = request_router.SKIPPED
    if request_router.enabled():
        history_msgs = conv.build_history() if conv is not None else None
        with _trace_scope(state, f"My local model chose what to do with {speech_arbiter.quote_snippet(spoken_text)}.", source="ai_router"):
            try:
                routed = request_router.route_outcome(state, spoken_text, history_msgs, browser=browser, source=source)
            except Exception as exc:
                debug_log.log("ai_router", action="route_error", error=type(exc).__name__)
                _say(state, "I couldn't verify how that request finished.")
                return
            if routed == request_router.HANDLED:
                return
    model_chose_chat = routed == request_router.CHAT

    tried_ai = False
    if llm.available() and (model_chose_chat or _is_conversation(text) or _answers_her_question(text, conv)):
        tried_ai = True
        with _trace_scope(state, f"I replied conversationally because you said {speech_arbiter.quote_snippet(spoken_text)}.", source="llm"):
            if _ai_reply(state, spoken_text, conv, tools=False, browser=browser):
                return

    if model_chose_chat:
        debug_log.log("ai_router", action="keyword_fallback_skipped", reason="model_chose_chat")
        _report_offline(state, spoken_text)
        return

    if not _keyword_overreach(text):
        if routed in (request_router.FAILED, request_router.HIGH_RISK):
            res = _dispatch_intent(state, spoken_text, browser, source, require_confirmation=True)
        else:
            res = _dispatch_intent(state, spoken_text, browser, source)
        if res is not None:
            return

    ai = llm.available()
    suggestion = _closest_command(text, cutoff=_AI_DID_YOU_MEAN_CUTOFF if ai else 0.65)
    if suggestion is not None and not social_cues.classify(text) and _wants_action(text):
        _say(
            state,
            f'I didn\'t catch a command for that -- did you mean "{suggestion}"? Say "help" to see everything I can do.',
            reason=f"I suggested '{suggestion}' because {speech_arbiter.quote_snippet(spoken_text)} sounded close to that command.",
        )
        return

    if not tried_ai:
        with _trace_scope(state, f"I replied using my AI brain because you asked {speech_arbiter.quote_snippet(spoken_text)}.", source="llm"):
            if _ai_reply(state, spoken_text, conv, tools=routed == request_router.SKIPPED and _wants_action(text),
                         browser=browser):
                return

    _report_offline(state, spoken_text)


SILENT_ON_LINE = "Silent mode on. I'll keep doing what you ask and answer in text. Say \"speak again\" to hear me."
SILENT_ALREADY_LINE = "I'm already in silent mode. Say \"speak again\" to hear me."
SILENT_OFF_LINE = "Okay, I'm talking again."
SILENT_NOT_ON_LINE = "Silent mode is already off."


def _handle_silent_mode(state: NikkiState, text: str) -> bool:
    request = silent_mode.silent_request(text)
    if request is None:
        return False
    was_silent = tts.silent()
    if request == "off" and not was_silent and " mode" not in f" {text}":
        return False
    turn_on = request == "on"
    if turn_on != was_silent:
        tts.set_silent(turn_on)
        bus = getattr(state, "bus", None)
        if bus is not None:
            bus.publish("silent_mode_changed", on=turn_on)
        _action_done(state, "silent_mode", "on" if turn_on else "off")
    if turn_on:
        line = SILENT_ALREADY_LINE if was_silent else SILENT_ON_LINE
    else:
        line = SILENT_OFF_LINE if was_silent else SILENT_NOT_ON_LINE
    _say(state, line, reason="I changed silent mode because you asked me to.")
    return True


_MUTED_REMINDER = "I'm on mute right now -- say \"unmute\" or my name and I'm back."
_MUTED_REMINDER_GAP_S = 30 * 60.0
_last_muted_reminder = float("-inf")


def muted_reply(text: str) -> str | None:
    low = str(text or "").lower().strip()
    return None if _WAKE_RE.search(low) or _UNMUTE_TOGGLE_RE.match(low) else _MUTED_REMINDER


def _muted_reminder_due() -> bool:
    global _last_muted_reminder
    now = time.monotonic()
    if now - _last_muted_reminder < _MUTED_REMINDER_GAP_S:
        return False
    _last_muted_reminder = now
    return True


command_intents.register_all_intents(sys.modules[__name__])
_MEMORY_DELETE_INTENTS = {
    intent.name: intent.matcher.trigger for intent in REGISTRY._get_sorted_intents()
    if intent.category == "Memory" and intent.explicit_confirmation
}
planning_intents.register(sys.modules[__name__])
learning_intents.register(sys.modules[__name__])
agent_intents.register(sys.modules[__name__])
web_goal.register(sys.modules[__name__])
active_context.register(sys.modules[__name__])
