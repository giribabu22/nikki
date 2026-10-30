"""Intent dispatch -- the cross-platform, Playwright-based replacement for
service/alg.py's NikkiCondition. Same trigger phrases as the original where
practical."""
from __future__ import annotations

import difflib
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from urllib.parse import quote_plus

from nikki.ai import history, llm, threads
from nikki.automation import app_launcher, calc, web_actions
from nikki.companion import daily, games, info, interview, jokes, meetings, reminders
from nikki.core import guard
from nikki.interaction import stt, system_control, tts
from nikki.perception import hand_play, presence, vision_games
from nikki.ai.conversation import ConversationContext
from nikki.ai.affection import describe_score
from nikki.automation.browser import Browser
from nikki.core.config import PROJECTS_DIR, OWNER_NAME
from nikki.ai.mood_weighting import describe_context
from nikki.ai.needs import describe_needs
from nikki.ai.semantic_memory import extract_passive_facts, parse_remember_command, passive_memory_enabled
from nikki.core.state import NikkiState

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
    ("Interview Buddy", [
        "start interview <topic>",
        "mock interview / practice interview",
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
        "good morning / afternoon / evening",
        "repeat that",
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
        "Show/Hide -- toggle Nikki's visibility",
        "Type to Nikki... -- type instead of speaking",
        "Mute -- stop Nikki listening/speaking",
        "Help -- this window",
        "Feature Status -- see which optional features are configured on",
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


def _closest_command(text: str) -> str | None:
    """The closest known command phrase to an unmatched utterance, or None
    if nothing's close enough to be a confident guess. cutoff=0.65 was
    picked empirically: it catches realistic mishears/typos ("play trivial"
    -> "play trivia") while producing zero false positives against genuine
    unrelated fallback phrases ("I'm feeling tired today", "blah blah
    unknown") -- see tests/test_commands_help.py."""
    matches = difflib.get_close_matches(text, _KNOWN_PHRASES, n=1, cutoff=0.65)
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


def _interview_ask(text: str) -> None:
    """A touch more engaged/attentive pacing for the question itself
    (nikki/voice_delivery.py's "curious" mood, ~5% quicker) -- distinct from
    the opener/closing's default pace and from _interview_react's, so a
    session doesn't sound identically paced start to finish the way a flat
    text-to-speech readout would."""
    tts.say(text, mood="curious")


def _interview_react(text: str) -> None:
    """A slightly more measured, considered pace for feedback/reactions
    (nikki/voice_delivery.py's "grateful" mood, ~5% slower) -- reacting to
    an answer reads differently than asking a fresh question."""
    tts.say(text, mood="grateful")


def _interview_extend_check(state: NikkiState):
    """Wraps state.interview_extend_event into the check-and-clear callable
    run_interview expects as extend_check_fn -- clearing on read so a click
    only extends the answer it was meant for, not every answer after it.
    Also clears the event right here, once per new session dispatch, so a
    stale click that arrived too late for a just-ended session (e.g. a
    race against the dashboard disabling the button) can't spuriously
    auto-extend the very first answer of the next one."""
    state.interview_extend_event.clear()

    def _check() -> bool:
        if state.interview_extend_event.is_set():
            state.interview_extend_event.clear()
            return True
        return False

    return _check


def _interview_listen(state: NikkiState):
    """A listen_fn for interview answers -- a considered spoken answer runs
    much longer than a game turn's short reply, so this gets a longer
    phrase limit/timeout than both the default quick-command listen and
    _game_listen above. pause_threshold is also raised well past the
    library default (~0.8s) so a natural mid-thought pause doesn't read as
    "done" -- run_interview's own trailing-cue/extension check
    (_wants_to_continue) is the second layer on top of this for when the
    speaker really does trail off wanting to add more. Same
    listening/thinking status-flip behavior as before."""
    bus = state.bus
    level_meter = getattr(state, "level_meter", None)

    def _listen():
        if bus is not None:
            bus.publish("state_changed", status="listening")
        if level_meter is not None:
            level_meter.start()
        try:
            return stt.listen(phrase_time_limit=45, timeout=15, pause_threshold=1.6)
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


def _say(state: NikkiState, text: str, emotion: str | None = None) -> None:
    """Speak a line. Recording it in the conversation history happens at
    the voice layer (NikkiState.record_spoken), like every other line."""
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
_THREAD_ANSWERS = {
    threads.WEATHER_PLACE: _answer_weather_place,
    threads.BREAK_OFFER: _answer_break_offer,
    threads.PLAN_TODAY: _answer_plan_today,
    threads.REMINDER_ACK: _answer_reminder_ack,
    threads.MEETING_CHECKIN: _answer_meeting_checkin,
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
        tts.say("Okay, never mind.")
        return True
    outcome = _THREAD_ANSWERS[thread.kind](spoken_text, text, thread, state)
    store.finish(thread, outcome or "ignored")
    return outcome is not None


def _stream_ai_reply(state: NikkiState, prompt: str, history_msgs: list[dict]) -> bool:
    """Helper to stream an AI response sentence-by-sentence to TTS."""
    if state.bus is not None:
        state.bus.publish("state_changed", status="thinking")

    full_speech = []
    final_emotion = None

    try:
        generator = llm.stream_complete_with_history(prompt, llm.build_context(state), history_msgs)
        if generator is None:
            return False

        for sentence, emotion in generator:
            if sentence:
                target_emotion = emotion or getattr(state, "mood", None)
                if target_emotion:
                    tts.perform(sentence, emotion=target_emotion)
                else:
                    tts.say(sentence)
                full_speech.append(sentence)
            if emotion:
                final_emotion = emotion
    except Exception:
        return False

    if full_speech:
        # Each sentence already reached the conversation history as it was
        # spoken (NikkiState.record_spoken merges them into one turn).
        if final_emotion and state.bus is not None:
            state.bus.publish("llm_emotion", emotion=final_emotion)
        return True

    return False


def handle(spoken_text: str | None, browser: Browser, state: NikkiState) -> None:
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

    text = spoken_text.lower()

    # --- Clarification resolution (highest priority) -------------------
    # If Nikki asked a clarifying question on the previous turn, treat
    # this utterance as the answer before doing anything else.  This
    # runs AFTER mute/unmute so "unmute" always works even mid-flow.
    if state.muted:
        if "unmute" in text or "wake up" in text:
            state.muted = False
            state.focus_until = None
            _say(state, "I'm back, Boss.", "happy")
            _action_done(state, "unmute")
        return

    if ("mute" in text or "go to sleep" in text) and "volume" not in text:
        state.muted = True
        tts.say("Muted, call my name to wake me.")
        _action_done(state, "mute")
        return

    if _resolve_open_thread(spoken_text, state):
        return

    # EMO-style focus/DND mode: a TIMED mute, checked before the plain "mute"
    # branch above would ever apply since neither phrase contains "mute" --
    # placed here anyway so the intent is easy to find next to it.
    elif "focus" in text or "do not disturb" in text or "dnd" in text:
        duration = reminders.parse_duration(spoken_text)
        if duration is None:
            tts.say("Say it like 'focus mode for 30 minutes'.")
        else:
            state.muted = True
            state.focus_until = datetime.now() + duration
            minutes = int(duration.total_seconds() / 60)
            tts.say(f"Focus mode on for {minutes} minutes. I'll stay quiet until then -- call my name to end it early.")
            _action_done(state, "focus_mode", f"{minutes} minutes")

    # EMO-style guard/watch mode: builds on the existing opt-in presence
    # scan (never starts the camera itself -- see guard.py's docstring).
    # Phrase lists (not "guard" in text and ...) so phrases that don't
    # literally contain the word "guard" (like "watch my desk") still match.
    elif any(p in text for p in ("guard mode on", "watch my desk", "keep guard", "start guarding")):
        if not presence.enabled():
            tts.say(
                "Guard mode needs the presence camera scan turned on first -- "
                "set NIKKI_PRESENCE_SCAN=true in your .env and restart me."
            )
        else:
            state.guard_mode = True
            tts.say("Guard mode on, I'll keep an eye on things.")
            _action_done(state, "guard_mode", "on")

    elif any(p in text for p in ("guard mode off", "stop guarding", "stand down")):
        state.guard_mode = False
        tts.say("Guard mode off.")
        _action_done(state, "guard_mode", "off")

    # Hand play (hand_play.py): the hand becomes the mouse, and pinches on
    # Nikki move/turn/resize/pose her. Checked this early because "play"
    # also appears in the music and game branches below.
    elif "hand play" in text or hand_play.mode_for_phrase(text) is not None:
        _handle_hand_play(text, state)

    # Gesture control (gestures.py) adjustments while it runs: recenter the
    # head joystick when posture has drifted and the cursor creeps, or slow
    # the cursor down for small targets. Gated on it running, so the same
    # words mean nothing otherwise.
    elif _gesture_control_running(state) and any(p in text for p in ("recenter", "re-center", "center the cursor", "centre the cursor")):
        state.gestures.recenter()
        tts.say("Recentered. Wherever you're facing now is the middle.")

    elif _gesture_control_running(state) and "precision" in text:
        precise = not any(word in text for word in ("off", "stop", "normal"))
        state.gestures.set_precision(precise)
        tts.say("Precision mode on, the cursor's slower now." if precise else "Precision mode off.")

    elif "guard log" in text or "anyone come by" in text or "did anyone come by" in text:
        alerts = guard.recent_alerts()
        if not alerts:
            tts.say("No one's been spotted.")
        else:
            last = datetime.fromisoformat(alerts[-1]).strftime("%I:%M %p")
            tts.say(f"{len(alerts)} alert{'s' if len(alerts) != 1 else ''} logged, most recently at {last}.")

    # "drank"/"had some" (past tense) rather than a bare "drink water" --
    # the latter would also match inside "remind me ... to drink water" and
    # steal that phrase from the recurring-reminder branch further down.
    elif "drank water" in text or "log water" in text or "had some water" in text:
        count = daily.log_water()
        tts.perform(f"Nice, that's {count} time{'s' if count != 1 else ''} today!", "happy")
        _action_done(state, "log_water", f"{count} today")

    elif (ask_question := _ask_question(text, spoken_text)) is not None:
        # Phase 11 extension: an EXPLICIT "ask nikki <anything>" intent.
        # Unlike the unmatched-input fallback (which only fires for phrases
        # no intent catches), this forces an AI reply on purpose -- even for
        # phrases a matched intent would otherwise handle, which is the
        # whole point of the explicit form: say the phrase WITHOUT "ask
        # nikki" to keep its normal fast path. Placed first in the chain so
        # it wins. Same graceful degradation as the fallback: no key or a
        # silent model -> a short in-character line, never a crash.
        if not ask_question:
            tts.say("Ask me anything! Say 'ask nikki' and then your question.")
        elif not llm.available():
            tts.say("I'd love to think that one through, but my AI brain isn't switched on. Set NIKKI_LLM_API_KEY and I'll answer!")
        else:
            history_msgs = conv.build_history() if conv is not None else []
            if not _stream_ai_reply(state, ask_question, history_msgs):
                tts.say("I'm still learning that one.")

    elif "who is" in text:
        info.who_is(spoken_text[spoken_text.lower().find("who is") + 7:])

    # "weather" without a location → clarify
    elif "weather" in text and "in" in text:
        place = spoken_text[text.find("in") + 3:]
        info.weather(place)

    elif "weather" in text and ("what's" in text or "today" in text or "outside" in text or "current" in text):
        from nikki.core.config import HOME_LOCATION
        place = HOME_LOCATION or _remembered_place(state)
        if place:
            info.weather(place)
        else:
            _ask(state, threads.WEATHER_PLACE, "Weather where? Tell me a city.")

    elif "time in" in text:
        place = spoken_text[text.find("in") + 3:]
        info.time_in(place)

    elif "news today" in text or "today's news" in text:
        info.news_today()

    elif "translate" in text:
        word = spoken_text[text.find("translate") + 10:]
        info.translate(word)

    elif "define" in text or "what does" in text and "mean" in text:
        idx = text.find("define")
        if idx != -1:
            word = spoken_text[idx + 7:]
        else:
            word = spoken_text[text.find("what does") + 10:].replace("mean", "").strip()
        info.define(word)

    elif "calculate" in text or "what is" in text and any(op in text for op in ("+", "-", "times", "divided", "percent")):
        idx = text.find("calculate")
        if idx != -1:
            info_calc = spoken_text[idx + 10:]
        else:
            info_calc = spoken_text[text.find("what is") + 8:]
        calc.calculate(info_calc)

    elif "currency" in text or ("exchange rate" in text) or ("convert" in text and any(c in text.upper() for c in ("USD", "EUR", "GBP", "INR", "JPY", "AUD"))):
        # Parse "currency USD to INR" or "USD to INR" or "exchange rate USD"
        words = text.upper().split()
        currencies = [w for w in words if len(w) == 3 and w.isalpha() and w not in ("THE", "FOR", "AND", "YOU", "ARE", "NOW")]
        if len(currencies) >= 2:
            info.currency_rate(currencies[0], currencies[1])
        elif len(currencies) == 1:
            info.currency_rate(currencies[0])
        else:
            tts.say("Say it like 'currency USD to INR' or 'what is one dollar in rupees'.")

    elif "what's my ip" in text or "my ip address" in text or "what is my ip" in text:
        info.my_ip()

    elif "repeat that" in text or "say that again" in text or "what did you say" in text:
        if tts.last_said:
            tts.say(tts.last_said)
        else:
            tts.say("I haven't said anything yet.")

    elif "what time is it" in text or "current time" in text or "what's the time" in text:
        system_control.say_current_time()

    elif "what's the date" in text or "today's date" in text or "what day is it" in text:
        system_control.say_current_date()

    elif "battery" in text:
        system_control.say_battery_status()

    elif "full system report" in text or "system report" in text:
        # Comprehensive one-shot status: CPU + RAM + disk + network + battery.
        # Checked BEFORE the individual CPU/disk/network branches so the
        # specific combined phrase always wins over its component keywords.
        system_control.say_full_status()

    elif "cpu" in text or "system status" in text or "system usage" in text or "how's my computer" in text or "how is my computer" in text:
        system_control.say_system_status()

    elif "disk" in text and ("space" in text or "storage" in text or "how much space" in text or "free space" in text):
        system_control.say_disk_status()

    elif "network" in text and ("status" in text or "check" in text or "connection" in text) or "am i online" in text or "are we online" in text:
        system_control.say_network_status()

    elif "what's running" in text or "top processes" in text or "running processes" in text or "what processes" in text:
        system_control.say_top_processes()

    elif ("uptime" in text or ("how long" in text and ("computer" in text or "pc" in text or "system" in text or "laptop" in text))) and "been on" in text or "uptime" in text and "how long" not in text:
        system_control.say_uptime()

    elif "lock" in text and ("screen" in text or "computer" in text or "pc" in text):
        system_control.lock_screen()

    elif "screenshot" in text:
        system_control.take_screenshot()

    elif "volume" in text and ("up" in text or "increase" in text or "louder" in text):
        system_control.volume_up()

    elif "volume" in text and ("down" in text or "decrease" in text or "lower" in text or "quieter" in text):
        system_control.volume_down()

    elif "volume" in text and "mute" in text:
        system_control.volume_mute_toggle()

    elif "next track" in text or "skip song" in text or "skip track" in text:
        system_control.media_next()

    elif "previous track" in text or "last track" in text or "last song" in text or "go back" in text and "track" in text:
        system_control.media_previous()

    elif "open" in text and ("email" in text or "mail" in text or "gmail" in text or "outlook" in text):
        # Smart email open: Outlook if installed, otherwise Gmail in browser.
        if not app_launcher.open_app("outlook"):
            import webbrowser
            tts.say("Opening Gmail.")
            webbrowser.open("https://mail.google.com")
        _action_done(state, "open_email")

    elif "website" in text:
        idx = text.find("website")
        info.open_website(spoken_text[idx + 8 :])
        _action_done(state, "open_website", spoken_text[idx + 8 :].strip())

    elif "search" in text or "google" in text:
        idx = text.find("search")
        if idx != -1:
            query = spoken_text[idx + 7 :]
        elif text.startswith("google"):
            query = spoken_text[len("google") :]
        else:
            query = spoken_text
        query = query.removeprefix("for ").strip()  # "search for X" -> "X"
        info.open_search(query)
        _action_done(state, "web_search", query)

    elif "play" in text and ("music" in text or "song" in text or "youtube music" in text):
        web_actions.play_song(browser, spoken_text)
        _action_done(state, "play_music", spoken_text)

    elif "stop music" in text or "playback" in text or "pause" in text:
        web_actions.toggle_playback(browser)

    elif "youtube" in text:
        idx = text.find("youtube")
        query = spoken_text[idx + 8 :]
        web_actions.open_youtube_search(browser, query)
        _action_done(state, "youtube_search", query.strip())

    elif " book " in f" {text} " and ("read" in text or "open" in text):
        # word-boundary check: "book" must stand alone, not be a substring of
        # "facebook"/"bookmarks" -- "open facebook" should reach the app launcher.
        book = spoken_text[text.find("book") + 5 :].strip() or stt.listen(6) or ""
        if book:
            web_actions.open_book_search(browser, book)

    elif "meeting" in text and ("join" in text or "create" in text):
        meetings.check_and_join_due(browser)

    elif "collect" in text and "meeting" in text:
        meetings.collect_from_google_meet(browser)

    elif "joke" in text:
        tts.perform(jokes.random_joke(), "silly")

    # Interview Buddy -- placed before the games block since "practice
    # interview"/"mock interview" would otherwise fall into the generic
    # "play a game" catch-all further down. Stats/progress checked first so
    # "interview stats" doesn't get swallowed by the start-interview branch
    # (neither phrase overlaps the other's keywords, but keeping the more
    # specific check first is the same ordering discipline used everywhere
    # else in this dispatcher).
    elif "interview" in text and ("cancel" in text or "stop" in text or "end" in text or "exit" in text):
        tts.say("Got it, stopping any active interview right now!")

    elif "interview" in text and ("stats" in text or "progress" in text or "how am i doing" in text):
        tts.say(interview.describe_stats(state.interviews))

    # "Practice my weak topic" -- doesn't contain the word "interview" so it
    # can't collide with the config-driven branch below; picks whichever
    # practiced topic has the lowest average score and starts a normal
    # session on it (falling back to "general" the first time, before any
    # history exists).
    elif "weak topic" in text or "weakest topic" in text:
        topic = state.interviews.weakest_topic()
        if topic is None:
            tts.say("You don't have any interview history yet, so let's start with a general one.")
            topic = "general"
        config = interview.InterviewConfig(topic=topic)
        recall_hint = state.interviews.recall_line(topic)
        interview.run_interview(
            config, _interview_listen(state), tts.say, state.interviews, recall_hint,
            bus=state.bus, extend_check_fn=_interview_extend_check(state),
            ask_fn=_interview_ask, react_fn=_interview_react,
        )

    # "Revise/review my last interview" -- replays the topic/level/type of
    # the most recent session (any topic) as a short 5-minute refresher.
    # Checked before the generic start/mock/practice branch below even
    # though the keyword sets don't overlap, so the more specific intent
    # always reads first, matching this dispatcher's usual ordering rule.
    elif "interview" in text and ("revise" in text or "review" in text) and ("last" in text or "previous" in text):
        config = state.interviews.revision_config()
        if config is None:
            tts.say("You don't have a previous interview to revise yet -- say 'start interview' to begin one.")
        else:
            recall_hint = state.interviews.recall_line(config.topic)
            interview.run_interview(
                config, _interview_listen(state), tts.say, state.interviews, recall_hint,
                bus=state.bus, extend_check_fn=_interview_extend_check(state),
                ask_fn=_interview_ask, react_fn=_interview_react,
            )

    elif "interview" in text and (
        "start" in text or "mock" in text or "practice" in text or "interview me" in text
    ):
        config = interview.parse_config(spoken_text)
        recall_hint = state.interviews.recall_line(config.topic)
        interview.run_interview(
            config, _interview_listen(state), tts.say, state.interviews, recall_hint,
            bus=state.bus, extend_check_fn=_interview_extend_check(state),
            ask_fn=_interview_ask, react_fn=_interview_react,
        )

    # Phase 10 games -- gated at Close Friend, and placed BEFORE the generic
    # "play a game" catch-all below so "play memory game" / "play hide and
    # seek" reach the specific handler.
    elif "hide and seek" in text or "hide n seek" in text or "hide-and-seek" in text:
        # The pet actually disappears from the desktop for the duration (see
        # ui_reactions.py's _on_hide_and_seek_start/_end) -- hide_and_seek()
        # itself is still the pure voice/timer game logic (games.py), these
        # two bus events just bracket it with the visual.
        def _play_hide_and_seek():
            if state.bus is not None:
                state.bus.publish("hide_and_seek_start")
            found = games.hide_and_seek(_game_listen(state), tts.say)
            if state.bus is not None:
                state.bus.publish("hide_and_seek_end", found=found)
            return found

        _play_gated_game(state, _play_hide_and_seek, "hide and seek")

    elif "memory cards" in text or "memory game" in text or "simon says" in text:
        _play_gated_game(state, lambda: games.memory_cards(_game_listen(state), tts.say) > 0, "memory cards")

    elif "reaction time" in text or "reaction game" in text or "reaction test" in text:
        # Competitive pets (personality.py) run a tighter threshold -- down
        # to half the default at max Competitive, same knob-multiplier
        # pattern as the other traits.
        threshold = 3.0 * state.personality.competitive_threshold_factor()
        _play_gated_game(state, lambda: games.reaction_time(_game_listen(state), tts.say, threshold=threshold), "reaction time")

    elif "quick draw" in text or "target practice" in text or "target shoot" in text or "shooting game" in text:
        # Camera-based: point a finger-gun at the webcam within the timing
        # window instead of saying "shoot". Same Competitive scaling as
        # reaction time -- a tighter upper window bound, harder to land the
        # shot in time. A landed shot ALSO publishes "quick_draw_hit" (on
        # top of the usual game_win/affection bookkeeping _play_gated_game
        # already does) -- that's what triggers ui.py's death/revive
        # animation.
        window = (0.4, 2.0 * state.personality.competitive_threshold_factor())

        def _play_quick_draw():
            with _CameraPriority(state):
                won = games.target_shoot_camera(vision_games.watch_for_gesture, tts.say, window=window)
            if won and state.bus is not None:
                state.bus.publish("quick_draw_hit")
            return won

        _play_gated_game(state, _play_quick_draw, "quick draw")

    elif "guess the number" in text or "play a game" in text or ("game" in text and "play" in text):
        _play_game(state, lambda: games.guess_the_number(_game_listen(state), tts.say), "guess the number")

    elif "rock paper scissors" in text:
        # Camera-based: shows your hand shape to the webcam instead of
        # saying the word.
        def _play_rps():
            with _CameraPriority(state):
                return games.rock_paper_scissors_camera(vision_games.read_gesture, tts.say)

        _play_game(state, _play_rps, "rock paper scissors")

    elif "trivia" in text:
        _play_game(state, lambda: games.trivia(_game_listen(state), tts.say) > 0, "trivia")

    elif "word guess" in text or "guess the word" in text or "hangman" in text:
        _play_game(state, lambda: games.word_guess(_game_listen(state), tts.say), "word guess")

    # Smarter reminders: recurring and app-triggered forms are checked
    # BEFORE the plain one-shot "remind me" below, since both phrasings
    # also contain "remind me" and would otherwise be swallowed by it.
    elif "remind me" in text and "every" in text:
        parsed = reminders.parse_recurring_reminder(spoken_text)
        if parsed is None:
            tts.say("Say it like 'remind me every day to stretch'.")
        else:
            what, interval = parsed
            state.reminders.add_recurring(what, interval)
            tts.say(f"Got it, I'll remind you to {what} on repeat.")
            _action_done(state, "set_reminder", f"{what} (repeating)")

    elif "remind me" in text and "when i open" in text:
        parsed = reminders.parse_app_reminder(spoken_text)
        if parsed is None:
            tts.say("Say it like 'remind me when I open vs code to commit'.")
        else:
            what, app = parsed
            state.reminders.add_app_trigger(what, app)
            tts.say(f"Got it, next time you open {app} I'll remind you to {what}.")
            _action_done(state, "set_reminder", f"{what} (when {app} opens)")

    elif "remind me" in text:
        parsed = reminders.parse_reminder(spoken_text)
        if parsed is None:
            tts.say("Say it like 'remind me in 10 minutes to stretch'.")
        else:
            what, due_in = parsed
            state.reminders.add(what, due_in)
            tts.say(f"Got it, I'll remind you to {what}.")
            _action_done(state, "set_reminder", what)

    elif "snooze" in text:
        minutes = reminders.parse_duration(spoken_text)
        minutes = (minutes.total_seconds() / 60) if minutes else 10.0
        what = state.reminders.snooze_last(minutes)
        if what:
            tts.say(f"Alright, I'll remind you about {what} again in {int(minutes)} minutes.")
            _action_done(state, "snooze_reminder", what)
        else:
            tts.say("I don't have a recent reminder to snooze.")

    elif ("cancel" in text or "delete" in text or "remove" in text) and "reminder" in text:
        marker = next((m for m in (" about ", " to ", " for ") if m in text), None)
        subject = spoken_text[text.find(marker) + len(marker) :].strip(" .,") if marker else ""
        if not subject:
            tts.say("Say it like 'cancel my reminder about stretching'.")
        else:
            removed = state.reminders.cancel(subject)
            if removed:
                tts.say(f"Cancelled {len(removed)} reminder{'s' if len(removed) != 1 else ''}: {', '.join(removed)}.")
                _action_done(state, "cancel_reminder", ", ".join(removed))
            else:
                tts.say(f"I couldn't find a pending reminder matching '{subject}'.")

    elif "list" in text and "reminder" in text or "what are my reminders" in text or "my reminders" in text:
        pending = state.reminders.pending()
        if not pending:
            tts.say("You don't have any reminders pending.")
        else:
            items = ", ".join(f"{p['what']} at {p['due'].strftime('%H:%M')}" for p in pending[:5])
            more = f", and {len(pending) - 5} more" if len(pending) > 5 else ""
            tts.say(f"You've got {len(pending)} reminder{'s' if len(pending) != 1 else ''}: {items}{more}.")

    elif "brief me" in text or "morning briefing" in text or "daily briefing" in text:
        # The briefing ends by asking "What are we starting with?" -- the
        # next tap answers it (see _answer_plan_today).
        store = getattr(state, "threads", None)
        if store is not None:
            store.open(threads.PLAN_TODAY, "What are we starting with?")
        tts.say(daily.morning_briefing(state))
        _action_done(state, "briefing")

    elif "recap my day" in text or "how was my day" in text or "end of day" in text or "end-of-day" in text:
        tts.say(daily.evening_recap(state))
        _action_done(state, "recap")

    elif "gold" in text and ("dashboard" in text or "chart" in text or "ui" in text or "page" in text):
        info.open_gold_dashboard()

    elif "gold" in text and ("price" in text or "buy" in text or "opportunity" in text or "score" in text or "check" in text or "rate" in text):
        info.gold_opportunity()



    elif "took a break" in text or "taking a break" in text or "i stretched" in text or "back from a break" in text:
        state.needs.apply_event("took_break")
        state.session.reset()
        tts.say("Nice, glad you stepped away for a bit. Feel free to keep going!")
        _action_done(state, "took_break")

    elif "clipboard" in text and ("read" in text or "what's on" in text or "what is on" in text):
        system_control.read_clipboard()

    elif text.startswith("copy "):
        phrase = spoken_text[len("copy ") :].strip()
        if phrase.lower().endswith("to clipboard"):
            phrase = phrase[: -len("to clipboard")].strip()
        system_control.copy_to_clipboard(phrase)

    elif "how do you feel" in text or "what's your mood" in text or "how are you feeling" in text:
        line = f"{describe_needs(state.needs)} {describe_score(state.affection)}"
        context = describe_context(state.recent_events)
        if context:
            line += f" {context.capitalize()}."
        tts.say(line)

    elif "do you love me" in text or "how much do you like me" in text or "are we friends" in text:
        tts.say(describe_score(state.affection))

    elif "how close are we" in text or "what level are we" in text or "relationship status" in text or "where do we stand" in text:
        # Phase 6: an exact relationship-status readout (level name, plus
        # the Best-Friend nickname when earned) -- the precise tier the
        # manual threshold test crosses 20/40/60/80 to confirm.
        affection = state.affection
        line = f"Relationship level: {affection.level}."
        nick = affection.nickname()
        if nick:
            line = f"{line} I've even got a nickname for you: {nick}."
        tts.say(line)

    elif "good job" in text or "well done" in text or "proud of you" in text:
        state.affection.record("praise")
        if state.bus is not None:
            state.bus.publish("praise")  # Character 2.0 Phase 2: mood-bias only, affection is scored above
        tts.perform("Aw, thank you! That means a lot to me.", "grateful")

    elif "happy birthday" in text:
        from nikki.companion.special_days import BIRTHDAY_MMDD

        if BIRTHDAY_MMDD:
            tts.say(f"Happy birthday to you too, {OWNER_NAME}!")
        else:
            tts.say("It's not my birthday, but thanks for thinking of me!")

    elif "remember that" in text:
        # Character 2.0 Phase 6: semantic memory -- a fact explicitly told
        # to Nikki, not inferred. parse_remember_command always returns a
        # (predicate, value) once "remember that" is present, even for a
        # verb it doesn't specifically recognize (falls back to "note"), so
        # this branch never silently drops a genuine request.
        parsed = parse_remember_command(spoken_text)
        if parsed is None:
            tts.say("Remember what, exactly? Try \"remember that I like...\".")
        else:
            predicate, value = parsed
            state.semantic_memory.remember(predicate, value)
            # Plus the structured facts the passive extractor knows (lives_in,
            # job, name, ...), since the user explicitly asked: "remember that
            # I live in Hyderabad" is what lets "what's the weather" skip
            # asking where.
            told = spoken_text[text.find("remember that") + len("remember that") :]
            for fact_predicate, fact_value in extract_passive_facts(told):
                state.semantic_memory.remember(fact_predicate, fact_value)
            tts.say("Got it, I'll remember that.")
            _action_done(state, "remember_fact", f"{predicate} {value}")

    elif "what do you remember about me" in text or "what do you know about me" in text:
        tts.say(state.semantic_memory.describe())

    elif "forget what you know about me" in text or "forget everything about me" in text:
        state.semantic_memory.forget_all()
        tts.say("Okay, I've cleared everything I knew about you.")

    # Section 21 (Privacy) gap-fill: the plan's remaining four
    # forget/clear phrases, each mapped onto the specific memory store it
    # actually names -- "forget this" (semantic, last fact only),
    # "forget today's memories" (episodic, calendar-day), "clear
    # relationship history" (milestones only, not affection.py's score),
    # "clear habit history" (memory.py's promoted habits + raw event log),
    # and "clear all Nikki memory" (all four stores at once).
    elif "forget this" in text:
        removed = state.semantic_memory.forget_last()
        if removed:
            tts.say(f"Okay, forgetting that you {removed}.")
        else:
            tts.say("I don't have anything recent to forget.")

    elif "forget today" in text:
        removed = state.episodic_memory.forget_today()
        journal = getattr(state, "journal", None)
        logged = journal.forget_today() if journal is not None else 0
        if removed:
            tts.say(f"Cleared {removed} thing{'s' if removed != 1 else ''} from today.")
        elif logged:
            tts.say("Cleared today's session log.")
        else:
            tts.say("There's nothing from today to clear.")

    elif "clear relationship history" in text:
        removed = state.relationship_memory.forget_all()
        if removed:
            tts.say("Cleared our relationship milestones.")
        else:
            tts.say("There's no relationship history to clear yet.")

    elif "clear habit history" in text:
        state.memory.forget_all()
        tts.say("Cleared everything I'd learned about your habits.")

    elif "clear all nikki memory" in text or "clear all memory" in text:
        state.semantic_memory.forget_all()
        state.episodic_memory.forget_all()
        state.relationship_memory.forget_all()
        state.memory.forget_all()
        journal = getattr(state, "journal", None)
        if journal is not None:
            journal.forget_all()
        tts.say("Done -- I've cleared everything I remembered: facts, memories, milestones, habits, and our session log.")

    elif "what have we done" in text or "what did we do" in text or "what have we been up to" in text:
        tts.say(state.episodic_memory.recent_summary(days=2.0))

    elif "create" in text and "project" in text:
        name = stt.listen(6)
        if name:
            _create_project(name)
            _action_done(state, "create_project", name)

    elif "one more last time" in text or "start my routine" in text or "open my apps" in text:
        _open_routine_apps()
        _action_done(state, "open_routine")

    elif "gesture" in text:
        # stop/off must be checked first: "on" is a substring of "control",
        # so "stop gesture control" would otherwise land in the start branch
        # and gestures could never be switched off by voice.
        if "stop" in text or "off" in text:
            state.gestures.stop()
            tts.say("Gesture control off.")
            _action_done(state, "gesture_control", "off")
        elif "start" in text or "on" in text:
            if state.gestures.running:
                tts.say("Gesture control is already on.")
            else:
                state.hand_play.stop()  # both need the camera -- see hand_play.py
                state.gestures.start()
                _action_done(state, "gesture_control", "on")
                tts.say(
                    "Gesture control on. Turn your head to steer the cursor, further for faster, and "
                    "face the screen to stop. Pinch thumb and index to click, or hold the pinch to drag. "
                    "Thumb and middle finger right-clicks. Hold two fingers together and raise or lower "
                    "your hand to scroll, and an open palm pauses your hand gestures. Say recenter if "
                    "the cursor drifts. Your regular mouse still works, and the corner of the screen aborts."
                )

    elif "open " in text and "youtube" not in text:
        target = spoken_text[text.find("open ") + 5 :].strip()
        if app_launcher.open_common_folder(target):
            tts.say(f"Opening your {target} folder.")
            _action_done(state, "open_folder", target)
        elif app_launcher.open_app(target):
            tts.say(f"Opening {target}.")
            _action_done(state, "open_app", target)
        else:
            tts.say(f"I couldn't find an app or folder called {target}.")
            _action_done(state, "open_app", target, ok=False)

    elif "how are you" in text or "how do you feel" in text or "what's your mood" in text or "how are you feeling" in text:
        # Read the ACTUAL mood and needs state rather than a static canned line.
        mood = getattr(state, "mood", None)
        mood_str = f"I'm feeling {mood}" if mood else "I'm doing well"
        line = f"{mood_str}. {describe_needs(state.needs)} {describe_score(state.affection)}"
        context = describe_context(state.recent_events)
        if context:
            line += f" {context.capitalize()}."
        tts.perform(line, mood)

    elif "what is your name" in text or "your name" in text:
        tts.say("My name is Nikki.")

    elif "good morning" in text or "good evening" in text or "good afternoon" in text:
        hour = datetime.now().hour
        greeting = "good morning" if hour < 12 else "good afternoon" if hour < 16 else "good evening"
        tts.perform(greeting, "happy")

    elif "help" in text:
        # Short by design -- the full, categorized list (games, music, info,
        # system, reminders, ...) lives in HELP_SECTIONS above and is what
        # ui.py's right-click menu "Help" action shows as a readable window,
        # a better format for a long reference list than one spoken run-on.
        tts.say(
            "Here's a taste: play a song, tell a joke, play trivia or another game, "
            "set a reminder, check the weather, or ask me anything. "
            "For the full list, right-click me and open Help."
        )

    elif "bye" in text:
        tts.perform(f"Bye {OWNER_NAME}, talk soon.", "happy", body="wave")
        state.muted = True
        # Clear the conversation window so the next session starts fresh.
        if conv is not None:
            conv.clear()
        if getattr(state, "threads", None) is not None:
            state.threads.clear()

    elif "quit" in text or "exit" in text or "shut down" in text or "shutdown" in text:
        tts.perform(f"Shutting down. Bye {OWNER_NAME}.", "happy", body="wave")
        if conv is not None:
            conv.clear()
        if state.on_quit:
            state.on_quit()
        else:
            tts.say("Actually, I don't have a way to shut myself down right now.")

    else:
        # A near-miss on a real command (mishear/typo) is more useful to
        # name directly than to hand off to the AI -- checked before the
        # LLM path, and short-circuits it, so a fixable "did you mean" case
        # never quietly becomes a plausible-sounding but unrelated AI reply.
        suggestion = _closest_command(text)
        if suggestion is not None:
            tts.say(f'I didn\'t catch a command for that -- did you mean "{suggestion}"? Say "help" to see everything I can do.')
            return
        # Phase 11 + multi-turn: the unmatched-input fallback now uses
        # complete_with_history() so the model can see what was said
        # before and give a contextually-aware reply.
        if llm.available():
            history_msgs = conv.build_history() if conv is not None else []
            if _stream_ai_reply(state, spoken_text, history_msgs):
                return
        tts.say("I'm still learning that one.")
