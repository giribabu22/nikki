"""Declarative intent definitions and registrations for Nikki commands (M4).
Wires each command handler to an Intent in REGISTRY with explicit risk and priority.
"""
from __future__ import annotations

import random
import re
import time
from datetime import datetime, timedelta
from typing import Any

from nikki.ai import llm, social_cues, talk_report, threads
from nikki.ai import memory_reconcile, preferences
from nikki.ai.semantic_memory import extract_passive_facts, parse_remember_command
from nikki.automation import app_launcher, calc, ui_intents, web_actions, web_goal
from nikki.companion import daily, games, info, interview, jokes, meetings, notes, reminders
from nikki.core import command_stance, config, guard, permissions, updater, version
from nikki.core.intents import ActionResult, Intent, REGISTRY, Risk
from nikki.interaction import face_auth, stt, system_control, tts
from nikki.mind import tasks, work_state
from nikki.perception import gesture_tuning, hand_play, presence, vision_games, win32_windows
from nikki.perception.camera import camera_turn


_SMALLTALK_WHAT_ARE_YOU = re.compile(r"\bwhat(?:'s| is| are)? (?:you|u) (?:doing|up to|thinking|working on|watching|listening)\b", re.IGNORECASE)


_ARE_YOU_NIKKI_RE = re.compile(
    r"\b(?:are you|r u|is (?:this|that|it)|you are|you're)(?: really| actually| the real)? "
    r"(?:nikki|nicky|niki|nicki|nikky|nikkei)\b(?!'s)",
    re.IGNORECASE,
)


_WHO_ARE_YOU_RE = re.compile(
    r"^(?:(?:hey|hi|ok|okay|so|but|nikki|tell me)[, ]+)*(?:who|what) (?:are|r) (?:you|u)(?: exactly| really| actually)?[ .!?]*$",
    re.IGNORECASE,
)


_ARE_YOU_A_BOT_RE = re.compile(
    r"\b(?:are|r) (?:you|u)(?: just| really| actually)? (?:a |an )?(?:real )?"
    r"(?:chat ?bot|bot|robot|ai|a\.i\.?|human|person|machine|program|computer|language model)\b",
    re.IGNORECASE,
)


def _asks_are_you_nikki(text: str) -> bool:
    return bool(
        _ARE_YOU_NIKKI_RE.search(text) or _WHO_ARE_YOU_RE.search(text.strip()) or _ARE_YOU_A_BOT_RE.search(text)
    )


def _asks_about_nikki(text: str) -> bool:
    lowered = text.lower()
    if _SMALLTALK_WHAT_ARE_YOU.search(lowered):
        return False
    if _asks_are_you_nikki(lowered):
        return True
    return any(p in lowered for p in ("who are you", "what are you", "tell me about yourself", "who made you", "who created you"))


_RPS_RE = re.compile(r"\b(?:rock|stone)[\s,-]*paper[\s,-]*scissors?\b|\brps\b", re.IGNORECASE)

_LEAD = r"^(?:(?:hey|ok|okay|please|nikki|and you|and|can you|could you|will you|would you|you can|just)[, ]+)*"
_DURATION_WORD_MAP = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10,
    "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
}
_DURATION_TAIL_RE = r"for (?:\d+|a|an|one|two|three|five|ten|fifteen|twenty|thirty|forty|fifty|sixty)\s*(?:sec(?:ond)?s?|min(?:ute)?s?|hours?|hrs?)"
_TAIL = (
    r"(?:,? nikki| please| now| for a (?:bit|while|second)| "
    + _DURATION_TAIL_RE
    + r"| around| everywhere| here| there)*[ .!?]*$"
)
_FOLLOW_ME_RE = re.compile(
    _LEAD + r"(?:follow me|follow my (?:cursor|mouse|pointer)|follow the (?:cursor|mouse|pointer)|"
    r"come (?:here|with me|to me|over here|along|over)|stay with me|walk with me)" + _TAIL,
    re.IGNORECASE,
)
_STOP_FOLLOW_RE = re.compile(
    _LEAD + r"(?:stop following(?: me)?|(?:do not|don'?t) follow me|no more following|stay (?:here|there|put)|stay where you are)" + _TAIL,
    re.IGNORECASE,
)
_SIT_WINDOW_RE = re.compile(
    _LEAD + r"(?:(?:come |go )?(?:sit|perch|hop|jump|climb)(?: up)? (?:on|onto|on top of|atop) (?:my |the |this |that )?(?:active |current )?window)" + _TAIL,
    re.IGNORECASE,
)
_GET_DOWN_RE = re.compile(
    _LEAD + r"(?:(?:get|come|jump|hop|climb) (?:down|off)(?: from)?(?: the| my| this)?(?: window)?|get off (?:my|the|this) window)" + _TAIL,
    re.IGNORECASE,
)
_SIT_CHAIR_RE = re.compile(
    _LEAD + r"(?:(?:take a |have a )?seat|sit(?: down)?(?: in| on)?(?: the| a| your)?(?: chair| stool)?|sit)" + _TAIL,
    re.IGNORECASE,
)
_STAND_UP_RE = re.compile(
    _LEAD + r"(?:stand(?: up)?|get up)" + _TAIL,
    re.IGNORECASE,
)
_PHONE_RE = re.compile(
    _LEAD + r"(?:(?:check|look at|open|use) (?:your |the )?phone|phone(?: time)?)" + _TAIL,
    re.IGNORECASE,
)
_BALL_RE = re.compile(
    _LEAD + r"(?:play(?: with)? (?:the |a |your )?ball|bounce (?:the |a )?ball|ball(?: time)?)" + _TAIL,
    re.IGNORECASE,
)
_DANCE_RE = re.compile(
    _LEAD + r"(?:(?:do|show me|start)(?: a)? dance|dance(?: for me| with me)?|dancing)" + _TAIL,
    re.IGNORECASE,
)
_MOVE_RIGHT_RE = re.compile(
    _LEAD + r"(?:move|go|walk|step|slide|shift)(?: over)?(?: to)?(?: the)? right(?: side)?" + _TAIL,
    re.IGNORECASE,
)
_MOVE_LEFT_RE = re.compile(
    _LEAD + r"(?:move|go|walk|step|slide|shift)(?: over)?(?: to)?(?: the)? left(?: side)?" + _TAIL,
    re.IGNORECASE,
)
_MOVE_CORNER_RE = re.compile(
    _LEAD
    + r"(?:(?:go|move|walk|sit)(?: there| over)?(?: in| to| at)?(?: the)?(?:[, ]+(?:top|bottom|left|right|side))*[, ]*corner)"
    + r"(?:[, ]+(?:the|top|bottom|left|right|side|corner))*"
    + _TAIL,
    re.IGNORECASE,
)
_WAIT_RE = re.compile(
    _LEAD + r"(?:wait(?: right)?(?: here| there)?(?: for me)?)" + _TAIL,
    re.IGNORECASE,
)
_SLEEP_RE = re.compile(
    _LEAD + r"(?:go to sleep|take a nap|sleep|nap)" + _TAIL,
    re.IGNORECASE,
)
_DURATION_EXTRACT_RE = re.compile(
    r"\bfor\s+(?P<n>\d+|a|an|one|two|three|five|ten|fifteen|twenty|thirty|forty|fifty|sixty)\s*(?P<unit>sec(?:ond)?s?|min(?:ute)?s?|hours?|hrs?)\b",
    re.IGNORECASE,
)


def _parse_duration_seconds(text: str) -> float | None:
    m = _DURATION_EXTRACT_RE.search(text or "")
    if not m:
        return None
    raw = m.group("n").lower()
    n = int(raw) if raw.isdigit() else _DURATION_WORD_MAP.get(raw, 1)
    unit = m.group("unit").lower()
    if unit.startswith("h"):
        return float(n * 3600)
    if unit.startswith("m"):
        return float(n * 60)
    return float(n)


def _extract_corner(text: str) -> str:
    lowered = (text or "").lower()
    horiz = "right" if "right" in lowered else "left"
    vert = "top" if "top" in lowered else "bottom"
    return f"{vert}_{horiz}"

_FOLLOW_LINES = ("Okay, I'm right behind you.", "Lead the way!", "On my way. I'll stick with you.")
_STAY_LINES = ("Okay, I'll stay right here.", "Got it, staying put.")
_SIT_LINES = ("Sure, hopping up!", "Up I go!")
_DOWN_LINES = ("Okay, coming down.", "Down I go!")

_LEARN_FACE_RE = re.compile(
    r"\b(?:learn|remember|retrain|relearn|update|rescan|scan)\s+my\s+face(?:\s+(?:again\s+)?as\s+(?P<name>[a-z][a-z ]{0,30}))?",
    re.IGNORECASE,
)


def learn_face_label(text: str, last_verified, user_name: str | None, enrolled: list[str]) -> str:
    """Whose enrollment "learn my face" adds to: a name they say ("learn
    my face as Giribabu"), else whoever the camera just recognized, else
    the name she calls them -- matched to an existing label ignoring case,
    so "Giribabu" doesn't become a second person next to "giribabu"."""
    match = _LEARN_FACE_RE.search(text or "")
    wanted = (match.group("name") or "").strip() if match else ""
    if not wanted and last_verified and last_verified[0] and last_verified[2] == "face":
        wanted = last_verified[0]
    if not wanted:
        wanted = user_name or ""
    by_lower = {name.lower(): name for name in enrolled}
    return by_lower.get(wanted.lower(), wanted.lower() or "owner")


_VISION_RE = re.compile(
    r"\b(?:look at|check|see|read|scan|analy[sz]e)\s+(?:my|the|this)\s+(?:screen|window|terminal|tab|tabs)\b"
    r"|\bwhat(?:'?s| is)\s+on\s+(?:my|the)\s+(?:screen|display)\b"
    r"|\bwhat\s+(?:tabs?|windows?)\s+(?:do i have|are)\s+open\b"
    r"|\bcan you see (?:this|my screen|the screen)\b"
    r"|\bwhat(?:'?s| is)\s+(?:this|that|the)\s+(?:error|issue)\b"
    r"|\b(?:check|explain|fix|look at)\s+(?:this|that|the)\s+(?:error|code|bug|exception|traceback|stack trace)\b"
    r"|\bhelp me (?:with|fix|debug) (?:this|my|the) (?:code|error|bug|function|script)\b"
    r"|\bwhat(?:'?s| is) wrong with (?:this|my|the) code\b",
    re.IGNORECASE,
)
_LOOKING_LINES = ("Let me take a look.", "Okay, looking.", "One sec, let me see.")

_LEAD_IN = (
    r"^(?:(?:ok(?:ay)?|hey|hi|nikki|niki|please|just|now|then|and|so|can you|could you|would you|will you|"
    r"i want you to|i need you to|go ahead and|let'?s|you can)[ ,]+)*"
)
_OPEN_RE = re.compile(_LEAD_IN + r"open\s+\S")
_CREATE_PROJECT_RE = re.compile(
    _LEAD_IN + r"(?:i(?:'d| would) like to |i want to )?(?:create|make|start|set up)\s+(?:a |an |the |my )?(?:new )?"
    r"(?:code |coding )?project\b"
)
_STOP_MUSIC_RE = re.compile(
    r"\bstop (?:the |that |this |my |playing |all )?(?:music|songs?|tracks?|playlist|playing)\b"
)
_SEARCH_THE_WEB_RE = re.compile(
    r"^(?:(?:on|in)\s+)?(?:(?:the\s+)?(?:web|internet|net)|google|online)\s+(?:for|about)\s+", re.IGNORECASE
)
_PLAY_AGAIN_RE = re.compile(
    r"^(?:please )?(?:play|unpause|(?:resume|unpause|continue) (?:the |my |this )?(?:music|song|video|track|playlist))(?: please)?\W*$"
)
_WEATHER_ASK_RE = re.compile(r"\b(?:what'?s|what is|how'?s|how is|check|today|outside|current|tell me)\b")
_PROJECT_NAME_RE = re.compile(r"\b(?:called|named|name it|for)\s+(?P<name>[\w][\w .-]{0,40})$", re.IGNORECASE)
_TIME_IN_RE = re.compile(r"\btime (?:is it |now |right now )?(?:in|at) (?!home\b)[a-z]")
_DOMAIN_RE = re.compile(r"\b(?:open|go to|visit)\s+(?:https?://)?(?:www\.)?[\w-]+\.(?:com|org|net|io|in|dev|ai|co|edu|gov|app)\b")
_DOMAIN_IN_TEXT_RE = re.compile(r"(?:https?://)?(?:www\.)?[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|io|in|dev|ai|co|edu|gov|app)\b(?:/\S*)?")
_CURRENCY_WORDS_RE = re.compile(r"\b(?:dollars?|rupees?|euros?|pounds?|yen|usd|eur|gbp|inr|jpy|aud|dirhams?|yuan)\b")
_FOCUS_RE = re.compile(
    r"\bfocus (?:mode|time|session|timer|for \d|for (?:a|an|one|two|half|ten|fifteen|twenty|thirty|forty|sixty))\b"
    r"|\b(?:do not disturb|dnd)\b"
    r"|^(?:(?:ok(?:ay)?|nikki|please)[, ]+)*(?:let me|i need to|i want to|help me|time to) focus\b"
)
_TIMER_RE = re.compile(r"\b(?:set|start|make)\b.*\b(?:timer|alarm)\b|\b(?:timer|alarm) (?:for|of)\b")


def register_all_intents(cmd_mod: Any) -> None:
    """Registers all commands into the global Intent REGISTRY."""

    def _delegate_conversational(
        state: Any,
        text: str,
        default_intent: str,
        emotion_hint: str | None = None,
        body_hint: str | None = None,
    ) -> ActionResult:
        """Delegate conversational response generation directly to dynamic LLM communication intelligence.
        Falls back to honest offline response if the model is unreachable."""
        handled = False
        offline_reply = False
        offline_speech: str | None = None
        bus = getattr(state, "bus", None)
        try:
            from nikki.ai import intelligence
            if hasattr(intelligence, "generate_conversational_response"):
                conv = getattr(state, "conversation", None)
                history_msgs = conv.build_history() if conv is not None else []
                res = intelligence.generate_conversational_response(state, text, history=history_msgs, stream=False)
                if res:
                    if isinstance(res, dict) and res.get("offline"):
                        offline_reply = True
                        speech_val = res.get("speech")
                        offline_speech = str(speech_val).strip() if speech_val else None
                    elif isinstance(res, dict):
                        speech = res.get("speech", "")
                        emotion = res.get("emotion") or emotion_hint or getattr(state, "mood", None)
                        if not emotion and speech:
                            emotion = llm.infer_emotion(speech)
                        body = res.get("body_action") or body_hint
                        if speech:
                            if bus is not None and emotion:
                                bus.publish("llm_emotion", emotion=emotion)
                            tts.perform(speech, emotion=emotion, body=body)
                            handled = True
                    elif isinstance(res, str) and res.strip():
                        emotion = emotion_hint or getattr(state, "mood", None) or llm.infer_emotion(res)
                        if bus is not None and emotion:
                            bus.publish("llm_emotion", emotion=emotion)
                        tts.perform(res, emotion=emotion, body=body_hint)
                        handled = True
                    elif res is True:
                        handled = True
        except Exception:
            handled = False

        if not handled and not offline_reply:
            conv = getattr(state, "conversation", None)
            if cmd_mod is not None and hasattr(cmd_mod, "_ai_reply"):
                handled = bool(cmd_mod._ai_reply(state, text, conv, tools=False))

        if handled:
            getattr(daily, "mark_chatted_today", lambda *a, **kw: None)(state)

        if not handled:
            if cmd_mod is not None and hasattr(cmd_mod, "_report_offline"):
                cmd_mod._report_offline(state, text)
            else:
                offline_msg = offline_speech
                if not offline_msg:
                    try:
                        from nikki.ai import intelligence
                        if hasattr(intelligence, "honest_offline_response"):
                            resp = intelligence.honest_offline_response(state)
                            offline_msg = getattr(resp, "speech", None) or (str(resp) if resp else None)
                    except Exception:
                        offline_msg = None
                if not offline_msg:
                    offline_msg = "My local brain is still initializing, give me a few moments to catch up!"
                tts.say(offline_msg)

        return ActionResult(intent=default_intent)

    def _handle_confirm(state, text, **_kw):
        active = state.threads.active() if getattr(state, "threads", None) else None
        if active and active.expects in ("yes_no", "done_or_later"):
            cmd_mod.handle("yes", None, state)
            return ActionResult(intent="CONFIRM", speech="")
        tts.perform("Sounds good!", "content")
        return ActionResult(intent="CONFIRM")

    def _handle_cancel(state, text, **_kw):
        active = state.threads.active() if getattr(state, "threads", None) else None
        if active and active.expects in ("yes_no", "done_or_later"):
            cmd_mod.handle("no", None, state)
            return ActionResult(intent="CANCEL", speech="")
        return ActionResult(intent="CANCEL", speech="Okay.")

    def _is_bare_confirm(t: str) -> bool:
        cleaned = t.strip().lower()
        words = cleaned.split()
        if len(words) > 3:
            return False
        if words and words[0].strip(",.!?") in ("and", "also", "but", "so", "then"):
            return False
        if any(w in cleaned for w in ("focus", "reminder", "guard", "hand play", "interview", "gesture", "music", "app", "game", "mode")):
            return False
        rest = " ".join(w for w in words if w.strip(",.!?") != "please")
        if rest and rest != cleaned and threads.parse_yes_no(rest) is not True and not all(
            w.strip(",.!?") in ("do", "it", "go", "ahead", "on", "nikki") for w in rest.split()
        ):
            return False
        if cleaned in ("yes", "yeah", "yep", "yup", "sure", "ok", "okay", "confirm", "proceed", "go ahead"):
            return True
        return threads.parse_yes_no(cleaned) is True

    def _is_bare_cancel(t: str) -> bool:
        cleaned = t.strip().lower()
        if len(cleaned.split()) > 3:
            return False
        if cleaned.startswith("nothing") and len(cleaned.split()) > 1:
            return False
        if any(w in cleaned for w in ("reminder", "guard", "hand play", "interview", "gesture", "music", "song", "track", "follow", "window", "disturb")):
            return False
        return threads.is_cancel(cleaned) or threads.parse_yes_no(cleaned) is False or cleaned in ("cancel", "stop", "abort", "no", "nope")

    REGISTRY.register(Intent(
        name="CONFIRM",
        description="Confirm an action or answer yes",
        risk=Risk.LOW,
        priority=90,
        category="Multimodal",
        matcher=_is_bare_confirm,
        handler=_handle_confirm,
    ))

    REGISTRY.register(Intent(
        name="CANCEL",
        description="Cancel an action or answer no",
        risk=Risk.LOW,
        priority=90,
        category="Multimodal",
        matcher=_is_bare_cancel,
        handler=_handle_cancel,
    ))

    def _handle_ask_nikki(state, text, **_kw):
        ask_question = cmd_mod._ask_question(text.lower(), text)
        if not ask_question:
            tts.say("Ask me anything! Say 'ask nikki' and then your question.")
        elif not llm.available():
            tts.say("Set NIKKI_LLM_API_KEY (or use NIKKI_LLM_BACKEND=local) so I can think that one through.")
        else:
            conv = getattr(state, "conversation", None)
            replied = cmd_mod._ai_reply(state, ask_question, conv, tools=False)
            if not replied:
                tts.say(cmd_mod._cant_answer_line(True))
        return ActionResult(intent="ASK_NIKKI")

    REGISTRY.register(Intent(
        name="ASK_NIKKI",
        description="Ask Nikki anything via LLM",
        risk=Risk.LOW,
        priority=95,
        category="Info & Web",
        matcher=lambda t: cmd_mod._ask_question(t, t) is not None,
        handler=_handle_ask_nikki,
    ))

    def _matches_system_time(t: str) -> bool:
        clean = t.lower().strip()
        if any(p in clean for p in ("what time is it", "current time", "what's the time", "what is the time", "tell me the time", "check the time", "time now", "tell me the current time", "time please")):
            return True
        if "time in" in clean or "time at" in clean:
            return False
        words = clean.split()
        return len(words) <= 4 and "time" in words and any(w in words for w in ("what", "tell", "current", "check", "the", "now", "is"))

    def _matches_system_date(t: str) -> bool:
        clean = t.lower().strip()
        return any(p in clean for p in (
            "what's the date", "today's date", "what day is it", "what is the date",
            "tell me the date", "what is today's date", "what day is today", "what's today's date",
            "current date", "tell me today's date", "date today", "date please"
        ))

    def _matches_full_system_report(t: str) -> bool:
        clean = t.lower().strip()
        if "full system report" in clean or "system report" in clean:
            return True
        has_cpu = any(w in clean for w in ("cpu", "processor"))
        has_ram = any(w in clean for w in ("ram", "memory"))
        has_batt = any(w in clean for w in ("battery", "charge"))
        has_disk = any(w in clean for w in ("disk", "storage"))
        has_net = any(w in clean for w in ("network", "wifi", "wi-fi", "internet"))
        count = sum(1 for flag in (has_cpu, has_ram, has_batt, has_disk, has_net) if flag)
        if count >= 3:
            return True
        if has_batt and (has_cpu or has_ram or has_disk):
            return True
        return False

    def _matches_system_battery(t: str) -> bool:
        clean = t.lower().strip()
        if any(w in clean for w in ("cpu", "ram", "memory", "disk", "storage", "network")):
            return False
        if "battery" in clean:
            return True
        return any(p in clean for p in (
            "how much charge", "charge level", "charge percentage", "power level",
            "how much power is left", "charge left", "battery status", "check charge"
        ))

    def _handle_time(state, text, **_kw):
        system_control.say_current_time()
        return ActionResult(intent="SYSTEM_TIME")

    def _handle_date(state, text, **_kw):
        system_control.say_current_date()
        return ActionResult(intent="SYSTEM_DATE")

    def _handle_battery(state, text, **_kw):
        system_control.say_battery_status()
        return ActionResult(intent="SYSTEM_BATTERY")

    def _handle_full_report(state, text, **_kw):
        system_control.say_full_status()
        return ActionResult(intent="SYSTEM_FULL_REPORT")

    def _handle_status(state, text, **_kw):
        system_control.say_system_status()
        return ActionResult(intent="SYSTEM_STATUS")

    def _handle_disk(state, text, **_kw):
        system_control.say_disk_status()
        return ActionResult(intent="SYSTEM_DISK")

    def _handle_network(state, text, **_kw):
        system_control.say_network_status()
        return ActionResult(intent="SYSTEM_NETWORK")

    def _handle_processes(state, text, **_kw):
        system_control.say_top_processes()
        return ActionResult(intent="SYSTEM_PROCESSES")

    def _handle_uptime(state, text, **_kw):
        system_control.say_uptime()
        return ActionResult(intent="SYSTEM_UPTIME")

    def _wants_lock(t):
        return bool(re.search(r"\block\b", t) and re.search(r"\b(?:screen|computer|pc|laptop)\b", t))

    def _handle_lock(state, text, **_kw):
        system_control.lock_screen()
        return ActionResult(intent="SYSTEM_LOCK", is_action=False, detail="screen")

    def _handle_screenshot(state, text, **_kw):
        return ActionResult(intent="SYSTEM_SCREENSHOT", ok=system_control.take_screenshot() is not False)

    def _handle_photo(state, text, **_kw):
        system_control.take_photo()
        return ActionResult(intent="SYSTEM_PHOTO")

    def _handle_record_start(state, text, **_kw):
        system_control.start_screen_recording()
        return ActionResult(intent="SYSTEM_RECORD_START")

    def _handle_record_stop(state, text, **_kw):
        system_control.stop_screen_recording()
        return ActionResult(intent="SYSTEM_RECORD_STOP")

    def _matches_vision_request(t: str) -> bool:
        return bool(_VISION_RE.search(t.lower()))

    def _handle_vision_screen(state, text, **_kw):
        """Look at the window they're working in and answer what they asked.
        The picture is taken first (before her bubble changes anything), the
        model is asked while she says she's looking, and her answer joins
        the conversation, so "how do I fix it?" carries on from it."""
        import threading as _threading
        from nikki.core import permissions
        if not permissions.is_granted("screen_inspection"):
            cmd_mod._say(state, "I don't have permission to inspect your screen. You can grant screen permission in the Nikki Hub.",
                         reason="I said that because screen inspection permission is not granted.")
            return ActionResult(intent="VISION_ANALYZE_SCREEN", ok=False)
        from nikki.perception import proactive_vision

        if not llm.available():
            cmd_mod._say(state, "I need my AI brain set up before I can look at your screen.",
                         reason="I explained that because seeing the screen needs a cloud AI key.")
            return ActionResult(intent="VISION_ANALYZE_SCREEN", ok=False)
        jpeg = proactive_vision.capture_screen_jpeg()
        if not jpeg:
            cmd_mod._say(state, "I couldn't get a picture of your screen just now.",
                         reason="I said that because the screen capture failed.")
            return ActionResult(intent="VISION_ANALYZE_SCREEN", ok=False)
        conv = getattr(state, "conversation", None)
        history_msgs = conv.build_history()[:-1] if conv is not None else []
        answer: list[str | None] = [None]

        def ask() -> None:
            answer[0] = proactive_vision.analyze_screen(text, history=history_msgs, jpeg=jpeg)

        worker = _threading.Thread(target=ask, name="nikki-vision-ask", daemon=True)
        worker.start()
        tts.say(random.choice(_LOOKING_LINES), record_as="")
        worker.join(timeout=45.0)
        if answer[0]:
            cmd_mod._say(state, answer[0], "curious",
                         reason=f"I answered from a picture of your screen because you asked: {text!r}.")
            return ActionResult(intent="VISION_ANALYZE_SCREEN")
        cmd_mod._say(state, "I looked, but I couldn't make sense of it -- my AI model might not be able to see pictures.",
                     reason="I said that because the vision model gave no answer.")
        return ActionResult(intent="VISION_ANALYZE_SCREEN", ok=False)

    def _handle_volume_up(state, text, **_kw):
        return ActionResult(intent="SYSTEM_VOLUME_UP", ok=system_control.volume_up() is not False)

    def _handle_volume_down(state, text, **_kw):
        return ActionResult(intent="SYSTEM_VOLUME_DOWN", ok=system_control.volume_down() is not False)

    def _handle_volume_mute(state, text, **_kw):
        return ActionResult(intent="SYSTEM_VOLUME_MUTE", ok=system_control.volume_mute_toggle() is not False)

    def _handle_media_next(state, text, **_kw):
        return ActionResult(intent="MEDIA_NEXT", ok=system_control.media_next() is not False)

    def _handle_media_previous(state, text, **_kw):
        return ActionResult(intent="MEDIA_PREVIOUS", ok=system_control.media_previous() is not False)

    def _handle_clipboard_read(state, text, **_kw):
        from nikki.core import permissions
        if not permissions.is_granted("personal_info"):
            cmd_mod._say(state, "I don't have permission to read your clipboard. You can grant personal info access in the Nikki Hub.",
                         reason="I said that because personal info permission is not granted.")
            return ActionResult(intent="CLIPBOARD_READ", ok=False)
        system_control.read_clipboard()
        return ActionResult(intent="CLIPBOARD_READ")

    def _handle_clipboard_copy(state, text, **_kw):
        phrase = text[len("copy ") :].strip()
        if phrase.lower().endswith("to clipboard"):
            phrase = phrase[: -len("to clipboard")].strip()
        system_control.copy_to_clipboard(phrase)
        return ActionResult(intent="CLIPBOARD_COPY")

    REGISTRY.register(Intent(name="SYSTEM_FULL_REPORT", description="Report CPU, RAM, disk, network, and battery status", risk=Risk.LOW, priority=80, category="System", matcher=_matches_full_system_report, handler=_handle_full_report))
    REGISTRY.register(Intent(name="SYSTEM_TIME", description="Current time", risk=Risk.LOW, priority=60, category="System", matcher=_matches_system_time, handler=_handle_time))
    REGISTRY.register(Intent(name="SYSTEM_DATE", description="Today's date", risk=Risk.LOW, priority=60, category="System", matcher=_matches_system_date, handler=_handle_date))
    REGISTRY.register(Intent(name="SYSTEM_BATTERY", description="Battery percentage", risk=Risk.LOW, priority=60, category="System", matcher=_matches_system_battery, handler=_handle_battery))
    REGISTRY.register(Intent(name="SYSTEM_STATUS", description="CPU and memory status", risk=Risk.LOW, priority=55, category="System", matcher=["cpu", "system status", "system usage", "how's my computer", "how is my computer"], handler=_handle_status))
    REGISTRY.register(Intent(name="SYSTEM_DISK", description="Disk space", risk=Risk.LOW, priority=60, category="System", matcher=lambda t: "disk" in t and any(w in t for w in ("space", "storage", "how much space", "free space")), handler=_handle_disk))
    REGISTRY.register(Intent(name="SYSTEM_NETWORK", description="Network connection status", risk=Risk.LOW, priority=60, category="System", matcher=lambda t: ("network" in t and any(w in t for w in ("status", "check", "connection"))) or any(p in t for p in ("am i online", "are we online", "connected to the internet", "internet connection", "is the internet working", "is my internet working", "internet down")), handler=_handle_network))
    REGISTRY.register(Intent(name="SYSTEM_PROCESSES", description="Running processes", risk=Risk.LOW, priority=60, category="System", matcher=["what's running", "top processes", "running processes", "what processes"], handler=_handle_processes))
    REGISTRY.register(Intent(name="SYSTEM_UPTIME", description="Computer uptime", risk=Risk.LOW, priority=60, category="System", matcher=lambda t: (("uptime" in t or ("how long" in t and any(w in t for w in ("computer", "pc", "system", "laptop")))) and "been on" in t) or ("uptime" in t and "how long" not in t), handler=_handle_uptime))
    REGISTRY.register(Intent(name="SYSTEM_LOCK", description="Lock the computer screen", risk=Risk.MEDIUM, priority=60, category="System", matcher=_wants_lock, handler=_handle_lock))
    REGISTRY.register(Intent(name="SYSTEM_SCREENSHOT", description="Take a screenshot", risk=Risk.LOW, priority=60, category="System", matcher=["screenshot"], handler=_handle_screenshot))
    REGISTRY.register(Intent(name="SYSTEM_PHOTO", description="Take a webcam photo or selfie", risk=Risk.LOW, priority=60, category="System", matcher=lambda t: bool(re.search(r"\b(?:take|snap|capture)\s+(?:a\s+)?(?:photo|selfie|webcam\s+(?:photo|picture))\b", t)) or t.strip() in ("take photo", "take selfie"), handler=_handle_photo))
    REGISTRY.register(Intent(name="SYSTEM_RECORD_START", description="Start recording the screen", risk=Risk.LOW, priority=65, category="System", matcher=lambda t: bool(re.search(r"\b(?:record\s+(?:my|the)\s+screen|start\s+(?:a\s+)?screen\s+recording)\b", t)) and "stop" not in t, handler=_handle_record_start))
    REGISTRY.register(Intent(name="SYSTEM_RECORD_STOP", description="Stop recording the screen", risk=Risk.LOW, priority=66, category="System", matcher=lambda t: bool(re.search(r"\b(?:stop|end|finish)\s+(?:the\s+|my\s+)?(?:screen\s+)?recording\b", t)), handler=_handle_record_stop))
    REGISTRY.register(Intent(name="VISION_ANALYZE_SCREEN", description="Look at your screen and answer about it", risk=Risk.LOW, priority=75, category="Vision", matcher=_matches_vision_request, handler=_handle_vision_screen))
    REGISTRY.register(Intent(name="SYSTEM_VOLUME_UP", description="Turn volume up", risk=Risk.LOW, priority=65, category="System", matcher=lambda t: "volume" in t and any(w in t for w in ("up", "increase", "louder")), handler=_handle_volume_up))
    REGISTRY.register(Intent(name="SYSTEM_VOLUME_DOWN", description="Turn volume down", risk=Risk.LOW, priority=65, category="System", matcher=lambda t: "volume" in t and any(w in t for w in ("down", "decrease", "lower", "quieter")), handler=_handle_volume_down))
    REGISTRY.register(Intent(name="SYSTEM_VOLUME_MUTE", description="Toggle volume mute", risk=Risk.LOW, priority=65, category="System", matcher=lambda t: "volume" in t and "mute" in t, handler=_handle_volume_mute))
    REGISTRY.register(Intent(name="MEDIA_NEXT", description="Skip to next track", risk=Risk.LOW, priority=60, category="Music & Media", matcher=["next track", "next song", "skip song", "skip this song", "skip track", "skip this track"], handler=_handle_media_next))
    REGISTRY.register(Intent(name="MEDIA_PREVIOUS", description="Play previous track", risk=Risk.LOW, priority=60, category="Music & Media", matcher=lambda t: "previous track" in t or "previous song" in t or "last track" in t or "last song" in t or ("go back" in t and "track" in t), handler=_handle_media_previous))
    REGISTRY.register(Intent(name="CLIPBOARD_READ", description="Read clipboard contents", risk=Risk.LOW, priority=60, category="System", matcher=lambda t: "clipboard" in t and any(w in t for w in ("read", "what's on", "what is on")), handler=_handle_clipboard_read))
    REGISTRY.register(Intent(name="CLIPBOARD_COPY", description="Copy text to clipboard", risk=Risk.LOW, priority=60, category="System", matcher=lambda t: t.startswith("copy "), handler=_handle_clipboard_copy))

    def _clean_mcp_output(raw: str) -> str:
        clean = re.sub(r"<tool_output[^>]*>", "", raw)
        return re.sub(r"</tool_output>", "", clean).strip()

    def _handle_mcp_wifi(state, text, **_kw):
        from nikki.core.mcp import MCPClient
        client = MCPClient.get_instance()
        res = client.call_tool_sync("get_wifi_details", {})
        speech = _clean_mcp_output(res)
        tts.say(speech)
        return ActionResult(intent="MCP_WIFI_STATUS", speech=speech)

    def _ask_before_mcp_tool(state, intent_name, tool, args, prompt, source):
        if not getattr(state, "threads", None):
            tts.say("I need your yes before I change that, and I can't ask right now.")
            return ActionResult(intent=intent_name, ok=False)
        state.threads.open(threads.CONFIRM, prompt, context={
            "pending_mcp_tool": tool, "args": args, "source": source
        })
        tts.say(prompt)
        return ActionResult(intent=intent_name, ok=True, speech=prompt)

    def _handle_mcp_flush_dns(state, text, **_kw):
        return _ask_before_mcp_tool(
            state, "MCP_FLUSH_DNS", "flush_dns_cache", {},
            "Flushing the DNS cache changes a system setting. Should I go ahead?", _kw.get("source", "voice"),
        )

    _PING_RE = re.compile(r"^ping\s+(?P<host>[a-zA-Z0-9.-]+)", re.IGNORECASE)
    def _handle_mcp_ping(state, text, **_kw):
        m = _PING_RE.search(text.strip())
        host = m.group("host") if m else "google.com"
        from nikki.core.mcp import MCPClient
        client = MCPClient.get_instance()
        res = client.call_tool_sync("ping_host", {"host": host})
        speech = _clean_mcp_output(res)
        tts.say(speech)
        return ActionResult(intent="MCP_PING", speech=speech)

    def _handle_mcp_health(state, text, **_kw):
        from nikki.core.mcp import MCPClient
        client = MCPClient.get_instance()
        res = client.call_tool_sync("detailed_system_summary", {})
        speech = _clean_mcp_output(res)
        tts.say(speech)
        return ActionResult(intent="MCP_SYSTEM_HEALTH", speech=speech)

    _BRIGHTNESS_RE = re.compile(r"\b(?:set\s+)?brightness(?:\s+to)?\s+(?P<level>\d+)\b", re.IGNORECASE)
    def _handle_mcp_brightness(state, text, **_kw):
        m = _BRIGHTNESS_RE.search(text)
        level = int(m.group("level")) if m else 50
        return _ask_before_mcp_tool(
            state, "MCP_BRIGHTNESS", "set_display_brightness", {"level": level},
            f"Should I set the screen brightness to {level} percent?", _kw.get("source", "voice"),
        )

    _SEARCH_FILES_RE = re.compile(r"\b(?:search|find)\s+files?(?:\s+for)?\s+(?P<pat>\S+)(?:\s+in\s+(?P<dir>\S+))?", re.IGNORECASE)
    def _handle_mcp_search_files(state, text, **_kw):
        m = _SEARCH_FILES_RE.search(text)
        pattern = m.group("pat") if m else "*.txt"
        directory = m.group("dir") or "Documents"
        from nikki.core.mcp import MCPClient
        client = MCPClient.get_instance()
        res = client.call_tool_sync("search_files", {"pattern": pattern, "directory": directory})
        speech = _clean_mcp_output(res)
        tts.say(speech)
        return ActionResult(intent="MCP_SEARCH_FILES", speech=speech)

    REGISTRY.register(Intent(
        name="MCP_WIFI_STATUS",
        description="Check WiFi network SSID and signal strength",
        risk=Risk.LOW,
        priority=68,
        category="System",
        matcher=lambda t: ("wifi" in t or "wi-fi" in t) and any(w in t for w in ("status", "signal", "strength", "details", "info", "network", "check", "connected")) or t in ("wifi", "wi-fi", "my wifi", "wifi status", "wifi signal"),
        handler=_handle_mcp_wifi,
    ))
    REGISTRY.register(Intent(
        name="MCP_FLUSH_DNS",
        description="Flush Windows DNS resolver cache",
        risk=Risk.MEDIUM,
        priority=70,
        category="System",
        matcher=lambda t: "dns" in t and any(w in t for w in ("flush", "clear", "reset")),
        handler=_handle_mcp_flush_dns,
    ))
    REGISTRY.register(Intent(
        name="MCP_PING",
        description="Ping a host or domain",
        risk=Risk.LOW,
        priority=70,
        category="System",
        matcher=lambda t: _PING_RE.search(t.strip()) is not None,
        handler=_handle_mcp_ping,
    ))
    REGISTRY.register(Intent(
        name="MCP_SYSTEM_HEALTH",
        description="Comprehensive system health check",
        risk=Risk.LOW,
        priority=70,
        category="System",
        matcher=["system health", "health check", "full health report", "diagnostics summary"],
        handler=_handle_mcp_health,
    ))
    REGISTRY.register(Intent(
        name="MCP_BRIGHTNESS",
        description="Set screen brightness",
        risk=Risk.MEDIUM,
        priority=70,
        category="System",
        matcher=lambda t: _BRIGHTNESS_RE.search(t) is not None,
        handler=_handle_mcp_brightness,
    ))
    _KILL_PID_RE = re.compile(r"\b(?:kill|terminate|stop)\s+(?:process\s+|pid\s+)(?P<pid>\d+)\b", re.IGNORECASE)
    def _handle_mcp_kill_pid(state, text, **_kw):
        m = _KILL_PID_RE.search(text)
        if not m:
            tts.say("Please specify the process ID to terminate.")
            return ActionResult(intent="MCP_KILL_PROCESS", ok=False)
        pid = int(m.group("pid"))
        prompt = f"Are you sure you want to terminate process ID {pid}?"
        if getattr(state, "threads", None):
            state.threads.open(threads.CONFIRM, prompt, context={
                "pending_mcp_tool": "kill_process", "args": {"pid": pid}, "source": "voice"
            })
        tts.say(prompt)
        return ActionResult(intent="MCP_KILL_PROCESS", ok=True, speech=prompt)

    _KILL_NAME_RE = re.compile(r"\b(?:kill|terminate|stop\s+hung)\s+(?:the\s+)?(?P<name>[a-zA-Z][a-zA-Z0-9._-]*)(?:\s+process)?\b", re.IGNORECASE)
    def _handle_mcp_kill_by_name(state, text, **_kw):
        m = _KILL_NAME_RE.search(text)
        if not m:
            tts.say("Which process would you like to terminate?")
            return ActionResult(intent="MCP_KILL_BY_NAME", ok=False)
        proc_name = m.group("name").lower()
        if proc_name in ("it", "this", "app", "window", "process", "me"):
            return ActionResult(intent="MCP_KILL_BY_NAME", ok=False)

        from nikki.core.mcp import MCPClient
        client = MCPClient.get_instance()
        raw_list = client.call_tool_sync("list_matching_processes", {"process_name": proc_name})
        clean = _clean_mcp_output(raw_list)

        pids = [int(p) for p in re.findall(r"PID\s+(\d+)", clean)]
        if not pids:
            msg = f"I didn't find any running processes matching '{proc_name}'."
            tts.say(msg)
            return ActionResult(intent="MCP_KILL_BY_NAME", ok=True, speech=msg)

        if len(pids) == 1:
            pid = pids[0]
            prompt = f"I found one {proc_name} process with PID {pid}. Are you sure you want to terminate it?"
            if getattr(state, "threads", None):
                state.threads.open(threads.CONFIRM, prompt, context={
                    "pending_mcp_tool": "kill_process", "args": {"pid": pid, "process_name": proc_name}, "source": "voice"
                })
            tts.say(prompt)
            return ActionResult(intent="MCP_KILL_BY_NAME", ok=True, speech=prompt)

        pid_preview = ", ".join(str(p) for p in pids[:3])
        prompt = f"I found {len(pids)} {proc_name} processes, including PID {pid_preview}. Which PID would you like to terminate?"
        if getattr(state, "threads", None):
            state.threads.open(threads.AI_QUESTION, prompt, context={"source": "kill_disambiguation", "target": proc_name})
        tts.say(prompt)
        return ActionResult(intent="MCP_KILL_BY_NAME", ok=True, speech=prompt)

    _BACKUP_RE = re.compile(r"\b(?:backup|back\s+up)\s+(?:my\s+)?(?P<folder>projects|documents|desktop|downloads)\b", re.IGNORECASE)
    def _handle_mcp_backup(state, text, **_kw):
        m = _BACKUP_RE.search(text)
        folder = m.group("folder") if m else "Documents"
        from nikki.core.mcp import MCPClient
        client = MCPClient.get_instance()
        res = client.call_tool_sync("create_folder_backup", {"source_dir": folder})
        speech = _clean_mcp_output(res)
        tts.say(speech)
        return ActionResult(intent="MCP_BACKUP_FOLDER", speech=speech)

    def _handle_mcp_organize(state, text, **_kw):
        from nikki.core.mcp import MCPClient
        client = MCPClient.get_instance()
        res = client.call_tool_sync("organize_downloads", {"dry_run": True})
        clean = _clean_mcp_output(res)
        prompt = "I checked your Downloads. Should I go ahead and group the files into categorized folders?"
        if getattr(state, "threads", None):
            state.threads.open(threads.CONFIRM, prompt, context={
                "pending_mcp_tool": "organize_downloads", "args": {"dry_run": False}, "source": "voice"
            })
        tts.say(prompt)
        return ActionResult(intent="MCP_ORGANIZE_DOWNLOADS", speech=clean)

    REGISTRY.register(Intent(
        name="MCP_SEARCH_FILES",
        description="Search for files in allowed folders",
        risk=Risk.LOW,
        priority=72,
        category="Files",
        matcher=lambda t: _SEARCH_FILES_RE.search(t) is not None,
        handler=_handle_mcp_search_files,
    ))
    REGISTRY.register(Intent(
        name="MCP_KILL_PROCESS",
        description="Terminate a process by PID",
        risk=Risk.HIGH,
        priority=75,
        category="System",
        matcher=lambda t: _KILL_PID_RE.search(t) is not None,
        handler=_handle_mcp_kill_pid,
    ))
    REGISTRY.register(Intent(
        name="MCP_KILL_BY_NAME",
        description="Disambiguate and terminate processes by name",
        risk=Risk.HIGH,
        priority=74,
        category="System",
        matcher=lambda t: _KILL_NAME_RE.search(t) is not None and _KILL_PID_RE.search(t) is None,
        handler=_handle_mcp_kill_by_name,
    ))
    REGISTRY.register(Intent(
        name="MCP_BACKUP_FOLDER",
        description="Create a backup zip of a folder",
        risk=Risk.LOW,
        priority=70,
        category="Files",
        matcher=lambda t: _BACKUP_RE.search(t) is not None,
        handler=_handle_mcp_backup,
    ))
    REGISTRY.register(Intent(
        name="MCP_ORGANIZE_DOWNLOADS",
        description="Organize files in Downloads folder",
        risk=Risk.MEDIUM,
        priority=70,
        category="Files",
        matcher=lambda t: "organize" in t and "download" in t,
        handler=_handle_mcp_organize,
    ))

    _GIT_STATUS_RE = re.compile(r"^(?:please\s+)?(?:what\s+is\s+my\s+|check\s+)?git\s+status[\s.?!]*$|^(?:please\s+)?check\s+git\s+branch[\s.?!]*$", re.IGNORECASE)
    def _handle_mcp_git_status(state, text, **_kw):
        from nikki.core.mcp import MCPClient
        client = MCPClient.get_instance()
        res = client.call_tool_sync("get_git_status", {})
        speech = _clean_mcp_output(res)
        tts.say(speech)
        return ActionResult(intent="MCP_GIT_STATUS", speech=speech)

    _RUN_TESTS_RE = re.compile(r"^(?:please\s+)?run\s+(?:the\s+)?(?:project\s+)?(?:tests|test\s+suite|pytest)[\s.?!]*$", re.IGNORECASE)
    def _test_prompt(text, info):
        from nikki.core.mcp.security.confirmation_manager import project_tests_prompt

        return project_tests_prompt({})

    def _handle_mcp_run_tests(state, text, approved_question=None, **_kw):
        from nikki.core.mcp import MCPClient

        if approved_question != _test_prompt(text, {}):
            return ActionResult(intent="MCP_RUN_TESTS", ok=False, speech="Please confirm running project code first.")
        client = MCPClient.get_instance()
        res = client.call_tool_sync("run_project_tests", {}, confirmed=True)
        speech = _clean_mcp_output(res)
        return ActionResult(intent="MCP_RUN_TESTS", ok=res.lstrip().startswith("<tool_output"), speech=speech)

    _DIAGNOSE_ERR_RE = re.compile(r"^(?:please\s+)?diagnose\s+(?:the\s+)?(?:last\s+|terminal\s+)?error[\s.?!]*$", re.IGNORECASE)
    def _handle_mcp_diagnose_error(state, text, **_kw):
        from nikki.core.mcp import MCPClient
        client = MCPClient.get_instance()
        res = client.call_tool_sync("diagnose_terminal_error", {})
        speech = _clean_mcp_output(res)
        tts.say(speech)
        return ActionResult(intent="MCP_DIAGNOSE_ERROR", speech=speech)

    REGISTRY.register(Intent(
        name="MCP_GIT_STATUS",
        description="Check git status and branch changes",
        risk=Risk.LOW,
        priority=72,
        category="Developer",
        matcher=lambda t: _GIT_STATUS_RE.search(t) is not None,
        handler=_handle_mcp_git_status,
    ))
    REGISTRY.register(Intent(
        name="MCP_RUN_TESTS",
        description="Run project tests",
        risk=Risk.MEDIUM,
        explicit_confirmation=True,
        confirm_prompt=_test_prompt,
        priority=74,
        category="Developer",
        matcher=lambda t: _RUN_TESTS_RE.search(t) is not None,
        handler=_handle_mcp_run_tests,
    ))
    REGISTRY.register(Intent(
        name="MCP_DIAGNOSE_ERROR",
        description="Diagnose errors in open terminal or active window",
        risk=Risk.LOW,
        priority=74,
        category="Developer",
        matcher=lambda t: _DIAGNOSE_ERR_RE.search(t) is not None,
        handler=_handle_mcp_diagnose_error,
    ))

    def _nothing_set(intent: str, reason: str) -> ActionResult:
        return ActionResult(intent=intent, ok=False, detail="", is_action=False, data={"for_model": reason})

    def _handle_remind_recurring(state, text, **_kw):
        parsed = reminders.parse_recurring_reminder(text)
        if parsed is None:
            tts.say("Say it like 'remind me every day to stretch'.")
            return _nothing_set("set_reminder", "No reminder was set: I couldn't tell what to repeat or how often.")
        what, interval = parsed
        options = {"calendar": False} if interval.days and not reminders.is_calendar_repeat(text) else {}
        rid = state.reminders.add_recurring(what, interval, request_id=_kw.get("request_id"), **options)
        if _kw.get("request_id"):
            previous = cmd_mod._saved_reminder_result(state.reminders.get(rid), "set_reminder")
            if previous is not None:
                return previous
        tts.say(f"Got it, I'll remind you to {what} on repeat.")
        cmd_mod._action_done(state, "set_reminder", f"{what} (repeating)")
        return ActionResult(intent="set_reminder", detail=f"{what} (repeating)", is_action=False)

    def _handle_remind_app(state, text, **_kw):
        parsed = reminders.parse_app_reminder(text)
        if parsed is None:
            tts.say("Say it like 'remind me when I open vs code to commit'.")
            return _nothing_set("set_reminder", "No reminder was set: I couldn't tell which app or what to remind about.")
        what, app = parsed
        rid = state.reminders.add_app_trigger(what, app, request_id=_kw.get("request_id"))
        if _kw.get("request_id"):
            previous = cmd_mod._saved_reminder_result(state.reminders.get(rid), "set_reminder")
            if previous is not None:
                return previous
        tts.say(f"Got it, next time you open {app} I'll remind you to {what}.")
        cmd_mod._action_done(state, "set_reminder", f"{what} (when {app} opens)")
        return ActionResult(intent="set_reminder", detail=f"{what} (when {app} opens)", is_action=False)

    def _handle_remind_oneshot(state, text, **_kw):
        parsed = reminders.parse_request(text)
        if parsed is None:
            tts.say("Say it like 'remind me in 10 minutes to stretch'.")
            return _nothing_set("set_reminder", "No reminder was set: I couldn't tell what to remind about.")
        what, when = parsed
        return cmd_mod._set_or_ask_reminder(state, what, when, request_id=_kw.get("request_id"))

    def _handle_timer_set(state, text, **_kw):
        due_in = reminders.parse_duration(text)
        if due_in is None:
            tts.say("For how long? Say it like 'set a timer for 10 minutes'.")
            return _nothing_set("set_timer", "No timer was set: I couldn't tell how long.")
        request_id = _kw.get("request_id")
        if request_id:
            rid = state.reminders.add("your timer is up", due_in, request_id=request_id)
        else:
            rid = state.reminders.add("your timer is up", due_in)
        if request_id:
            row = state.reminders.get(rid)
            previous = cmd_mod._saved_reminder_result(row, "set_timer")
            if previous is not None:
                return previous
            if row and row.get("due_at") is not None:
                due_in = timedelta(seconds=max(0, round(row["due_at"] - datetime.now().timestamp())))
        minutes = max(1, round(due_in.total_seconds() / 60)) if due_in.total_seconds() >= 60 else 0
        spoken = f"{minutes} minute{'s' if minutes != 1 else ''}" if minutes else f"{int(due_in.total_seconds())} seconds"
        tts.say(f"Timer set for {spoken}.")
        cmd_mod._action_done(state, "set_timer", spoken)
        return ActionResult(intent="set_timer", detail=spoken, is_action=False)

    def _handle_snooze(state, text, **_kw):
        minutes = reminders.parse_duration(text)
        minutes_f = (minutes.total_seconds() / 60) if minutes else 10.0
        what = state.reminders.snooze_last(minutes_f)
        if not what:
            tts.say("I don't have a recent reminder to snooze.")
            return _nothing_set("snooze_reminder", "No reminder was snoozed: I don't have a recent reminder to snooze.")
        tts.say(f"Alright, I'll remind you about {what} again in {int(minutes_f)} minutes.")
        cmd_mod._action_done(state, "snooze_reminder", what)
        return ActionResult(intent="snooze_reminder", detail=what, is_action=False)

    def _handle_cancel_reminder(state, text, **_kw):
        t_l = text.lower()
        marker = next((m for m in (" about ", " to ", " for ") if m in t_l), None)
        subject = text[t_l.find(marker) + len(marker) :].strip(" .,") if marker else ""
        if not subject:
            tts.say("Say it like 'cancel my reminder about stretching'.")
            return _nothing_set("cancel_reminder", "No reminder was cancelled: tell me which reminder to cancel.")
        if hasattr(state.reminders, "cancel_items"):
            cancelled_rows = state.reminders.cancel_items(subject)
            removed = [str(r["what"]) for r in cancelled_rows]
            cancelled_ids = [str(r["id"]) for r in cancelled_rows if r.get("id")]
            agenda_store = getattr(state, "agenda", None)
            if cancelled_ids and agenda_store is not None and hasattr(agenda_store, "remove_reminders"):
                agenda_store.remove_reminders(cancelled_ids)
        else:
            removed = state.reminders.cancel(subject)
        if not removed:
            tts.say(f"I couldn't find a pending reminder matching '{subject}'.")
            return _nothing_set("cancel_reminder", f"No reminder was cancelled: no pending reminder matched '{subject}'.")
        tts.say(f"Cancelled {len(removed)} reminder{'s' if len(removed) != 1 else ''}: {', '.join(removed)}.")
        cmd_mod._action_done(state, "cancel_reminder", ", ".join(removed))
        return ActionResult(intent="cancel_reminder", detail=", ".join(removed), is_action=False)

    def _handle_list_reminders(state, text, **_kw):
        now_dt = datetime.now()
        pending = state.reminders.pending(now_dt)
        if not pending:
            tts.say("You don't have any reminders pending.")
        else:
            items = ", ".join(
                f"{p['what']} {reminders.describe(p['due'], now_dt)}"
                for p in pending[:5]
            )
            more = f", and {len(pending) - 5} more" if len(pending) > 5 else ""
            tts.say(f"You've got {len(pending)} reminder{'s' if len(pending) != 1 else ''}: {items}{more}.")
        return ActionResult(intent="LIST_REMINDERS")

    REGISTRY.register(Intent(name="REMIND_RECURRING", description="Set a recurring reminder", risk=Risk.MEDIUM, priority=75, category="Reminders", matcher=lambda t: "remind me" in t and "every" in t, handler=_handle_remind_recurring))
    REGISTRY.register(Intent(name="REMIND_APP", description="Set a reminder when an app opens", risk=Risk.MEDIUM, priority=75, category="Reminders", matcher=lambda t: "remind me" in t and "when i open" in t, handler=_handle_remind_app))
    REGISTRY.register(Intent(name="TIMER_SET", description="Set a countdown timer", risk=Risk.LOW, priority=72, category="Reminders", matcher=lambda t: bool(_TIMER_RE.search(t)) and reminders.parse_duration(t) is not None, handler=_handle_timer_set))
    REGISTRY.register(Intent(name="REMIND_ONESHOT", description="Set a timed reminder", risk=Risk.MEDIUM, priority=70, category="Reminders", matcher=lambda t: "remind me" in t, handler=_handle_remind_oneshot))
    REGISTRY.register(Intent(name="SNOOZE_REMINDER", description="Snooze the last reminder", risk=Risk.MEDIUM, priority=65, category="Reminders", matcher=["snooze"], handler=_handle_snooze))
    REGISTRY.register(Intent(name="CANCEL_REMINDER", description="Cancel a pending reminder", risk=Risk.MEDIUM, priority=65, category="Reminders", matcher=lambda t: any(w in t for w in ("cancel", "delete", "remove")) and "reminder" in t, handler=_handle_cancel_reminder))
    REGISTRY.register(Intent(name="LIST_REMINDERS", description="List pending reminders", risk=Risk.LOW, priority=65, category="Reminders", matcher=lambda t: ("list" in t and "reminder" in t) or "what are my reminders" in t or "my reminders" in t, handler=_handle_list_reminders))

    def _handle_who_is(state, text, **_kw):
        idx = text.lower().find("who is")
        info.who_is(text[idx + 7 :].strip(" .,!?"))
        return ActionResult(intent="WHO_IS")

    def _handle_weather_location(state, text, **_kw):
        m = re.search(r"\bin\s+", text, re.IGNORECASE)
        place = text[m.end() :].strip(" .,!?") if m else ""
        info.weather(place)
        return ActionResult(intent="WEATHER_LOCATION")

    def _handle_weather_current(state, text, **_kw):
        remembered = cmd_mod._remembered_place(state)
        place = remembered or config.home_location()
        if place:
            info.weather(place)
        else:
            cmd_mod._ask(state, threads.WEATHER_PLACE, "Weather where? Tell me a city.")
        return ActionResult(intent="WEATHER_CURRENT")

    def _handle_time_in(state, text, **_kw):
        m = re.search(r"\bin\s+", text, re.IGNORECASE)
        place = text[m.end() :].strip(" .,!?") if m else ""
        info.time_in(place)
        return ActionResult(intent="TIME_IN")

    def _handle_time_at_home(state, text, **_kw):
        remembered = cmd_mod._remembered_place(state)
        place = remembered or config.home_location()
        if place:
            info.time_in(place)
        else:
            system_control.say_current_time()
        return ActionResult(intent="TIME_AT_HOME")

    def _handle_where_do_i_live(state, text, **_kw):
        remembered = cmd_mod._remembered_place(state)
        place = remembered or config.home_location()
        if place:
            tts.say(f"You live in {place.title()}.")
        else:
            tts.say("You haven't told me where you live yet. Say 'remember that I live in...' to tell me.")
        return ActionResult(intent="WHERE_DO_I_LIVE")

    def _handle_user_projects(state, text, **_kw):
        memory = getattr(state, "semantic_memory", None)
        works_with = memory.facts_for("works_with") if memory else []
        works_at = memory.facts_for("works_at") if memory else []
        works_on = memory.facts_for("works_on") if memory else []
        all_proj = list(dict.fromkeys(works_with + works_on + works_at))
        if all_proj:
            tts.say(f"You're working on {', '.join(all_proj)}.")
        else:
            tts.say("You haven't told me about your projects yet.")
        return ActionResult(intent="USER_PROJECTS")

    def _handle_news_today(state, text, **_kw):
        info.news_today()
        return ActionResult(intent="NEWS_TODAY")

    def _handle_translate(state, text, **_kw):
        idx = text.lower().find("translate")
        word = text[idx + 10 :].strip(" .,!?")
        info.translate(word)
        return ActionResult(intent="TRANSLATE")

    def _handle_define(state, text, **_kw):
        t_l = text.lower()
        idx = t_l.find("define")
        if idx != -1:
            word = text[idx + 7 :].strip(" .,!?")
        else:
            raw = text[t_l.find("what does") + 10 :]
            word = re.sub(r"\bmean\b", "", raw, flags=re.IGNORECASE).strip(" .,!?")
        info.define(word)
        return ActionResult(intent="DEFINE")

    def _handle_calculate(state, text, **_kw):
        t_l = text.lower()
        idx = t_l.find("calculate")
        if idx != -1:
            info_calc = text[idx + 10 :]
        else:
            info_calc = text[t_l.find("what is") + 8 :]
        calc.calculate(info_calc)
        return ActionResult(intent="CALCULATE")

    def _handle_currency(state, text, **_kw):
        words = text.upper().split()
        currencies = [w for w in words if len(w) == 3 and w.isalpha() and w not in ("THE", "FOR", "AND", "YOU", "ARE", "NOW")]
        if len(currencies) >= 2:
            info.currency_rate(currencies[0], currencies[1])
        elif len(currencies) == 1:
            info.currency_rate(currencies[0])
        else:
            tts.say("Say it like 'currency USD to INR' or 'what is one dollar in rupees'.")
        return ActionResult(intent="CURRENCY")

    def _handle_my_ip(state, text, **_kw):
        info.my_ip()
        return ActionResult(intent="MY_IP")

    def _handle_repeat_that(state, text, **_kw):
        if tts.last_said:
            tts.say(tts.last_said)
        else:
            tts.say("I haven't said anything yet.")
        return ActionResult(intent="REPEAT_THAT")

    def _handle_gold_dashboard(state, text, **_kw):
        info.open_gold_dashboard()
        return ActionResult(intent="GOLD_DASHBOARD")

    def _handle_gold_price(state, text, **_kw):
        import re
        t_l = text.lower()

        if "target" in t_l and any(c.isdigit() for c in t_l):
            m = re.search(r'(\d+(?:,\d+)*(?:\.\d+)?)', t_l)
            if m:
                val = float(m.group(1).replace(",", ""))
                info.set_gold_target_price(val)
                return ActionResult(intent="GOLD_PRICE", detail=f"target_{val}")

        if any(prefix in t_l for prefix in ("set gold city", "change gold city", "gold city to")):
            m = re.search(r'(?:gold city to|set gold city|change gold city)\s+([a-zA-Z\s]+)', t_l)
            if m:
                city = m.group(1).strip()
                info.set_gold_city(city)
                return ActionResult(intent="GOLD_PRICE", detail=f"city_{city}")

        carat = None
        if any(w in t_l for w in ("22k", "22 carat", "22 karat", "916")):
            carat = "22k"
        elif any(w in t_l for w in ("24k", "24 carat", "24 karat", "999")):
            carat = "24k"
        elif any(w in t_l for w in ("18k", "18 carat", "18 karat", "750")):
            carat = "18k"

        location = None
        for known_city in ("hyderabad", "mumbai", "delhi", "bangalore", "bengaluru", "chennai", "kolkata", "kerala", "dubai", "ahmedabad", "pune", "jaipur"):
            if known_city in t_l:
                location = known_city.title()
                break

        weight_grams = None
        if "tola" in t_l:
            weight_grams = 10.0
        elif "pavan" in t_l or "sovereign" in t_l:
            weight_grams = 8.0
        else:
            m_g = re.search(r'(\d+(?:\.\d+)?)\s*(?:g|gram|grams)', t_l)
            if m_g:
                weight_grams = float(m_g.group(1))

        if weight_grams is not None:
            info.gold_calculate_cost(weight_grams=weight_grams, carat=carat or "22k", location=location)
        else:
            info.gold_opportunity(location=location, carat=carat)

        return ActionResult(intent="GOLD_PRICE")

    def _handle_open_website(state, text, **_kw):
        domain = _DOMAIN_IN_TEXT_RE.search(text.lower())
        if domain:
            target = domain.group(0)
        else:
            low = web_goal.clean(text)
            target = re.sub(r"\b(?:open|go to|visit|the|website|site|web ?page|page)\b", " ", low)
            target = re.sub(r"\s+", " ", target).strip()
        opened = None
        if web_actions.in_open_browser():
            opened = web_actions.browse_open(target if "." in target or not target else f"{target.replace(' ', '')}.com")
        else:
            info.open_website(target)
        if opened == "":
            return ActionResult(intent="open_website", detail=target, ok=False, is_action=False)
        cmd_mod._action_done(state, "open_website", target)
        return ActionResult(intent="open_website", detail=target, is_action=False)

    def _handle_web_search(state, text, **_kw):
        t_l = text.lower()
        idx = t_l.find("search")
        if idx != -1:
            query = text[idx + 7 :]
        elif t_l.startswith("google"):
            query = text[len("google") :]
        else:
            query = text
        query = _SEARCH_THE_WEB_RE.sub("", query.strip()).removeprefix("for ").strip()
        query, site = info.split_site(query)
        if site:
            if web_actions.in_open_browser():
                if not web_actions.search_allowed() or web_actions.browse_open(info.site_search_url(site, query)) == "":
                    return ActionResult(intent="web_search", detail=f"{query} on {site}", ok=False, is_action=False)
            else:
                info.open_site_search(query, site)
            if site == "wikipedia":
                info.who_is(query)
            cmd_mod._action_done(state, "web_search", f"{query} on {site}")
            return ActionResult(intent="web_search", detail=f"{query} on {site}", is_action=False)
        if web_actions.in_open_browser():
            if web_actions.browse_search(query) == "":
                return ActionResult(intent="web_search", detail=query, ok=False, is_action=False)
        else:
            info.open_search(query)
        cmd_mod._action_done(state, "web_search", query)
        return ActionResult(intent="web_search", detail=query, is_action=False)

    def _handle_browse_open(state, text, **_kw):
        low = text.lower()
        target = text
        for prefix in ("browse to ", "open page ", "go to website ", "browse "):
            if prefix in low:
                target = text[low.find(prefix) + len(prefix) :].strip()
                break
        web_actions.browse_open(target)
        cmd_mod._action_done(state, "browse_open", target)
        return ActionResult(intent="browse_open", detail=target, is_action=False)

    def _handle_browse_scroll(state, text, **_kw):
        low = text.lower()
        if "top" in low:
            direction = "top"
        elif "bottom" in low:
            direction = "bottom"
        elif "up" in low:
            direction = "up"
        else:
            direction = "down"
        web_actions.browse_scroll(direction)
        return ActionResult(intent="BROWSE_SCROLL", detail=direction)

    def _handle_browse_click(state, text, **_kw):
        low = text.lower()
        target = text
        for prefix in ("click link ", "open link ", "click result ", "open result ", "click on ", "click ", "open "):
            if low.startswith(prefix):
                target = text[len(prefix) :].strip()
                break
        clicked = web_actions.browse_click(target)
        return ActionResult(intent="browse_click", detail=clicked or target, ok=clicked is not None)

    def _handle_browse_back(state, text, **_kw):
        ok = web_actions.browse_back()
        return ActionResult(intent="BROWSE_BACK", ok=ok)

    def _wants_browser_back(t: str) -> bool:
        if not any(phrase in t for phrase in ("go back", "browser back", "previous page")):
            return False
        place = re.search(r"\bgo back to\s+(.+)", t)
        return place is None or bool(re.search(r"\b(?:page|site|website|results?)\b", place.group(1)))

    def _handle_browse_forward(state, text, **_kw):
        ok = web_actions.browse_forward()
        return ActionResult(intent="BROWSE_FORWARD", ok=ok)

    def _handle_browse_read(state, text, **_kw):
        web_actions.browse_read()
        return ActionResult(intent="BROWSE_READ")

    def _handle_open_email(state, text, **_kw):
        if not app_launcher.open_app("outlook"):
            import webbrowser
            tts.say("Opening Gmail.")
            webbrowser.open("https://mail.google.com")
        cmd_mod._action_done(state, "open_email")
        return ActionResult(intent="open_email", is_action=False)

    REGISTRY.register(Intent(name="WEATHER_LOCATION", description="Weather forecast for a city", risk=Risk.LOW, priority=70, category="Info & Web", matcher=lambda t: "weather" in t and "in" in t, handler=_handle_weather_location))
    REGISTRY.register(Intent(name="WEATHER_CURRENT", description="Current weather in your city", risk=Risk.LOW, priority=65, category="Info & Web", matcher=lambda t: "weather" in t and not t.startswith(("why", "what for")) and bool(_WEATHER_ASK_RE.search(t)), handler=_handle_weather_current))
    REGISTRY.register(Intent(name="WHO_IS", description="Search wikipedia for a person", risk=Risk.LOW, priority=60, category="Info & Web", matcher=lambda t: "who is" in t, handler=_handle_who_is))
    REGISTRY.register(Intent(name="TIME_IN", description="Time in another timezone", risk=Risk.LOW, priority=65, category="Info & Web", matcher=lambda t: "time in" in t or bool(_TIME_IN_RE.search(t)), handler=_handle_time_in))
    REGISTRY.register(Intent(name="TIME_AT_HOME", description="Time in your home location", risk=Risk.LOW, priority=70, category="Info & Web", matcher=["time at home", "time in home", "what time is it at home"], handler=_handle_time_at_home))
    REGISTRY.register(Intent(name="WHERE_DO_I_LIVE", description="Remind you where you live", risk=Risk.LOW, priority=70, category="Info & Web", matcher=["where do i live", "what's my city", "what is my city", "where am i from"], handler=_handle_where_do_i_live))
    REGISTRY.register(Intent(name="USER_PROJECTS", description="Remind you what projects you're working on", risk=Risk.LOW, priority=70, category="Info & Web", matcher=["my projects", "what are my projects", "what am i working on"], handler=_handle_user_projects))
    REGISTRY.register(Intent(name="NEWS_TODAY", description="Top news headlines", risk=Risk.LOW, priority=60, category="Info & Web", matcher=["news today", "today's news"], handler=_handle_news_today))
    REGISTRY.register(Intent(name="TRANSLATE", description="Translate words into English", risk=Risk.LOW, priority=62, category="Info & Web", matcher=lambda t: "translate" in t, handler=_handle_translate))
    REGISTRY.register(Intent(name="DEFINE", description="Dictionary definition of a word", risk=Risk.LOW, priority=60, category="Info & Web", matcher=lambda t: "define" in t or ("what does" in t and "mean" in t), handler=_handle_define))
    REGISTRY.register(Intent(name="CALCULATE", description="Math calculation", risk=Risk.LOW, priority=60, category="Info & Web", matcher=lambda t: "calculate" in t or ("what is" in t and any(op in t for op in ("+", "-", "times", "divided", "percent"))), handler=_handle_calculate))
    REGISTRY.register(Intent(name="CURRENCY", description="Currency conversion rate", risk=Risk.LOW, priority=60, category="Info & Web", matcher=lambda t: "currency" in t or "exchange rate" in t or ("convert" in t and bool(_CURRENCY_WORDS_RE.search(t))), handler=_handle_currency))
    REGISTRY.register(Intent(name="MY_IP", description="Find your external IP address", risk=Risk.LOW, priority=60, category="Info & Web", matcher=["what's my ip", "my ip address", "what is my ip"], handler=_handle_my_ip))
    REGISTRY.register(Intent(name="REPEAT_THAT", description="Repeat the last line Nikki spoke", risk=Risk.LOW, priority=60, category="Info & Web", matcher=["repeat that", "say that again", "what did you say"], handler=_handle_repeat_that))
    REGISTRY.register(Intent(name="GOLD_DASHBOARD", description="Open gold buying dashboard", risk=Risk.LOW, priority=70, category="Info & Web", matcher=lambda t: "gold" in t and any(w in t for w in ("dashboard", "chart", "ui", "page")), handler=_handle_gold_dashboard))
    REGISTRY.register(Intent(name="GOLD_PRICE", description="Current gold price, buy signals and purchase calculation", risk=Risk.LOW, priority=65, category="Info & Web", matcher=lambda t: "gold" in t and any(w in t for w in ("price", "buy", "opportunity", "score", "check", "rate", "cost", "calculate", "target", "city", "gram", "pavan", "tola")), handler=_handle_gold_price))
    REGISTRY.register(Intent(name="BROWSE_OPEN", description="Open a site in Nikki's hands-free browser", risk=Risk.LOW, priority=72, category="Accessibility", matcher=lambda t: t.startswith(("browse to ", "browse ", "open page ", "go to website ")), handler=_handle_browse_open))
    REGISTRY.register(Intent(name="BROWSE_SCROLL", description="Scroll the current page hands-free", risk=Risk.LOW, priority=78, category="Accessibility", matcher=lambda t: any(p in t for p in ("scroll down", "scroll up", "scroll to top", "scroll to bottom")), handler=_handle_browse_scroll))
    REGISTRY.register(Intent(name="BROWSE_BACK", description="Go back to the previous web page", risk=Risk.LOW, priority=78, category="Accessibility", matcher=_wants_browser_back, handler=_handle_browse_back))
    REGISTRY.register(Intent(name="BROWSE_FORWARD", description="Go forward to the next web page", risk=Risk.LOW, priority=78, category="Accessibility", matcher=["go forward", "browser forward", "next page"], handler=_handle_browse_forward))
    REGISTRY.register(Intent(name="BROWSE_READ", description="Read the current page title and clickable links", risk=Risk.LOW, priority=78, category="Accessibility", matcher=["read this page", "read the page", "read the links", "what's on this page", "list links"], handler=_handle_browse_read))
    REGISTRY.register(Intent(name="BROWSE_CLICK", description="Click a link or result on the active browser page", risk=Risk.LOW, priority=74, category="Accessibility", matcher=lambda t: t.startswith(("click link ", "open link ", "click result ", "open result ")) or any(p in t for p in ("first link", "second link", "third link", "first result", "second result", "third result")), handler=_handle_browse_click))
    REGISTRY.register(Intent(name="OPEN_WEBSITE", description="Open a specific website", risk=Risk.LOW, priority=65, category="Info & Web", matcher=lambda t: "website" in t or bool(_DOMAIN_RE.search(t)), handler=_handle_open_website))
    REGISTRY.register(Intent(name="WEB_SEARCH", description="Search Google or web", risk=Risk.LOW, priority=55, category="Info & Web", matcher=lambda t: "search" in t or "google" in t, handler=_handle_web_search))
    REGISTRY.register(Intent(name="OPEN_EMAIL", description="Open your email client", risk=Risk.MEDIUM, priority=65, category="Info & Web", matcher=lambda t: "open" in t and any(w in t for w in ("email", "mail", "gmail", "outlook")), handler=_handle_open_email))

    def _track_app_session(target: str, win: Any = None, *, action: str = "", step: str = "", closed: bool = False) -> None:
        try:
            from nikki.agent import session_tracker

            tracker = session_tracker.shared()
            if closed:
                tracker.mark_closed(target, hwnd=int(getattr(win, "hwnd", 0) or 0))
                return
            tracker.record_window(
                target or getattr(win, "process", "") or getattr(win, "title", ""),
                hwnd=int(getattr(win, "hwnd", 0) or 0),
                pid=int(getattr(win, "pid", 0) or 0),
                title=str(getattr(win, "title", "") or ""),
                process=str(getattr(win, "process", "") or ""),
                action=action,
                step=step,
            )
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.command_intents:1328", _nikki_exc)

    def _handle_open_app(state, text, **_kw):
        t_l = text.lower()
        target = text[t_l.find("open ") + 5 :].strip()
        if app_launcher.open_common_folder(target):
            tts.say(f"Opening your {target} folder.")
            cmd_mod._action_done(state, "open_folder", target)
            return ActionResult(intent="open_app", detail=target, is_action=False, ok=True)
        from nikki.agent import drivers

        opened = False
        if drivers.native_selected():
            try:
                drv = drivers.get_driver()
                if getattr(drv, "name", "") != "rust":
                    raise RuntimeError("Native Rust driver is not active.")
                drv.open_app(target)
                opened = True
            except Exception as exc:
                tts.say(f"I couldn't open {target} with the native engine ({exc}).")
                cmd_mod._action_done(state, "open_app", target, ok=False)
                return ActionResult(intent="open_app", detail=target, is_action=False, ok=False)
        else:
            opened = bool(app_launcher.open_app(target))
        if opened:
            from nikki.perception import win32_windows

            win = None
            try:
                matches = win32_windows.find_windows(target)
                win = matches[0] if matches else None
            except Exception:
                win = None
            _track_app_session(target, win, action="open", step=f"Opened {target}")
            if win is not None:
                tts.say(f"Opening {target}.")
                cmd_mod._action_done(state, "open_app", target)
                return ActionResult(
                    intent="open_app",
                    detail=target,
                    is_action=False,
                    ok=True,
                    data={"verified": True, "window_ready": True, "title": win.title, "hwnd": win.hwnd},
                )
            tts.say(f"I asked Windows to open {target}, though I haven't seen its window yet.")
            cmd_mod._action_done(state, "open_app", target)
            return ActionResult(
                intent="open_app",
                detail=target,
                is_action=False,
                ok=True,
                data={"verified": None, "window_ready": False},
            )
        else:
            tts.say(f"I couldn't find an app or folder called {target}.")
            cmd_mod._action_done(state, "open_app", target, ok=False)
            return ActionResult(intent="open_app", detail=target, is_action=False, ok=False)

    def _handle_create_project(state, text, **_kw):
        named = _PROJECT_NAME_RE.search(text)
        name = named.group("name").strip(" .!?") if named else ""
        if not name:
            tts.say("What should I call the project?")
            name = (stt.listen(6) or "").strip(" .!?")
        if not name:
            tts.say("I didn't catch a name, so I haven't created anything. Say 'create a project called' and the name.")
            return ActionResult(intent="create_project", ok=False)
        cmd_mod._create_project(name)
        cmd_mod._action_done(state, "create_project", name)
        return ActionResult(intent="create_project", detail=name, is_action=False)

    def _handle_open_routine(state, text, **_kw):
        cmd_mod._open_routine_apps()
        cmd_mod._action_done(state, "open_routine")
        return ActionResult(intent="open_routine", is_action=False)

    _WINDOW_FOCUS_CMD_RE = re.compile(
        r"^(?:please\s+)?(?:switch\s+to|focus(?:\s+on)?|bring\s+up|go\s+to)\s+(?P<target>.+?)[\s.?!]*$",
        re.IGNORECASE,
    )
    _BRING_FRONT_RE = re.compile(
        r"^(?:please\s+)?bring\s+(?P<target>.+?)\s+to\s+(?:the\s+)?front[\s.?!]*$",
        re.IGNORECASE,
    )

    def _match_window_focus(text: str) -> dict[str, Any] | None:
        cleaned = text.strip().lower()
        if any(p in cleaned for p in ("sleep", "bed", "work", "routine", "focus mode", "disturb")):
            return None
        from nikki.agent import session_tracker

        ret = session_tracker.parse_return_request(cleaned)
        if ret is not None and not ret.get("followup"):
            return {"target": ret["display_name"] if ret["kind"] == "app" else "__previous__"}
        m = _WINDOW_FOCUS_CMD_RE.match(cleaned) or _BRING_FRONT_RE.match(cleaned)
        if not m:
            return None
        target = m.group("target").strip()
        if not target or target in ("this", "that", "this window", "that window", "this app", "that app", "it", "mode"):
            return None
        if target.startswith("mode") or target.startswith("volume") or "volume" in target:
            return None
        if _DOMAIN_IN_TEXT_RE.search(target):
            return None
        return {"target": target}

    _CLOSE_RE = re.compile(
        r"^(?:please\s+)?(?:close|kill|terminate|exit)\s+(?:the\s+|this\s+|current\s+)?(?P<target>.+?)[\s.?!]*$",
        re.IGNORECASE,
    )
    _CLOSE_WINDOW_BARE_RE = re.compile(
        r"^(?:please\s+)?(?:close|exit)\s+(?:the\s+|this\s+|current\s+)?window[\s.?!]*$",
        re.IGNORECASE,
    )

    def _match_window_close(text: str) -> dict[str, Any] | None:
        cleaned = text.strip().lower()
        if any(p in cleaned for p in ("how close", "close friend", "close to", "close are we")):
            return None
        if cleaned in ("close app", "close nikki", "exit nikki", "quit nikki", "exit app"):
            return None
        if _CLOSE_WINDOW_BARE_RE.match(cleaned):
            return {"target": "window"}
        m = _CLOSE_RE.match(cleaned)
        if not m:
            return None
        target = m.group("target").strip()
        if not target or target in ("nikki", "app", "assistant", "pet"):
            return None
        return {"target": target}

    _MINIMIZE_RE = re.compile(
        r"^(?:please\s+)?(?:minimize|hide)\s+(?:the\s+|this\s+|current\s+)?(?P<target>.+?)[\s.?!]*$",
        re.IGNORECASE,
    )
    _MINIMIZE_WINDOW_BARE_RE = re.compile(
        r"^(?:please\s+)?(?:minimize|hide)\s+(?:the\s+|this\s+|current\s+)?window[\s.?!]*$",
        re.IGNORECASE,
    )

    def _match_window_minimize(text: str) -> dict[str, Any] | None:
        cleaned = text.strip().lower()
        if any(h in cleaned for h in ("hide and seek", "hide n seek", "hide-and-seek")):
            return None
        if _MINIMIZE_WINDOW_BARE_RE.match(cleaned):
            return {"target": "window"}
        m = _MINIMIZE_RE.match(cleaned)
        if not m:
            return None
        target = m.group("target").strip()
        if not target:
            return None
        return {"target": target}

    def _handle_window_focus(state, text, match_info=None, **_kw):
        target = (match_info or {}).get("target") or ""
        if not target:
            m = _match_window_focus(text)
            target = m.get("target") if m else ""
        if not target:
            tts.say("Which app would you like me to switch to?")
            return ActionResult(intent="WINDOW_FOCUS", ok=False)
        from nikki.agent import session_tracker
        from nikki.automation import window_controller

        tracker = session_tracker.shared()
        if target == "__previous__":
            session, status = tracker.resolve_previous()
            if session is None:
                msg = "I don't have a previous application to switch back to."
                tts.say(msg)
                return ActionResult(intent="WINDOW_FOCUS", ok=False, speech=msg)
            if status == "closed":
                msg = f"{session.display_name} appears to be closed. Say 'open {session.display_name}' if you want me to reopen it."
                tts.say(msg)
                return ActionResult(intent="WINDOW_FOCUS", detail=session.display_name, ok=False, speech=msg)
            ok = window_controller.focus_handle(session.hwnd) if session.hwnd else False
            if not ok:
                ok, msg = window_controller.focus_target(session.display_name)
            else:
                msg = f"Switched back to {session.display_name}."
            if ok:
                _track_app_session(session.display_name, session, action="return", step=f"Returned to {session.display_name}")
                tts.say(msg)
                cmd_mod._action_done(state, "focus_window", session.display_name)
                return ActionResult(intent="WINDOW_FOCUS", detail=session.display_name, is_action=True, ok=True, speech=msg)
            tts.say(msg)
            return ActionResult(intent="WINDOW_FOCUS", detail=session.display_name, is_action=True, ok=False, speech=msg)

        # Prefer tracked window handle when available and still live.
        session, _status = tracker.resolve_window(target)
        if session is not None and session.hwnd and session.status != "closed":
            ok = window_controller.focus_handle(session.hwnd)
            msg = f"Switched to {session.display_name}." if ok else f"I couldn't bring {session.display_name} to the front."
            if ok:
                _track_app_session(session.display_name, session, action="focus", step=f"Switched to {session.display_name}")
                tts.say(msg)
                cmd_mod._action_done(state, "focus_window", session.display_name)
                return ActionResult(intent="WINDOW_FOCUS", detail=session.display_name, is_action=True, ok=True, speech=msg)

        ok, msg = window_controller.focus_target(target)
        if ok:
            wins = win32_windows.find_windows(target)
            _track_app_session(target, wins[0] if wins else None, action="focus", step=f"Switched to {target}")
            tts.say(msg)
            cmd_mod._action_done(state, "focus_window", target)
            return ActionResult(intent="WINDOW_FOCUS", detail=target, is_action=True, ok=True, speech=msg)
        tts.say(msg)
        return ActionResult(intent="WINDOW_FOCUS", detail=target, is_action=True, ok=False, speech=msg)

    def _handle_window_close(state, text, match_info=None, **_kw):
        target = (match_info or {}).get("target") or ""
        if not target:
            m = _match_window_close(text)
            target = m.get("target") if m else ""
        from nikki.automation import window_controller

        if target in ("window", "this window", "current window", "the window", "active window"):
            try:
                import win32gui
                hwnd = win32gui.GetForegroundWindow()
                if hwnd and win32_windows.close_window(hwnd):
                    tts.say("Closed the window.")
                    cmd_mod._action_done(state, "close_window", "window")
                    return ActionResult(intent="WINDOW_CLOSE", detail="window", is_action=True, ok=True)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("automation.command_intents:1555", _nikki_exc)
            tts.say("I couldn't close the current window.")
            return ActionResult(intent="WINDOW_CLOSE", ok=False)
        ok, msg = window_controller.close_target(target)
        if ok:
            _track_app_session(target, closed=True)
            tts.say(msg)
            cmd_mod._action_done(state, "close_window", target)
            return ActionResult(intent="WINDOW_CLOSE", detail=target, is_action=True, ok=True, speech=msg)
        tts.say(msg)
        return ActionResult(intent="WINDOW_CLOSE", detail=target, is_action=True, ok=False, speech=msg)

    def _handle_window_minimize(state, text, match_info=None, **_kw):
        target = (match_info or {}).get("target") or ""
        if not target:
            m = _match_window_minimize(text)
            target = m.get("target") if m else ""
        from nikki.automation import window_controller

        if target in ("window", "this window", "current window", "the window", "active window"):
            try:
                import win32gui
                hwnd = win32gui.GetForegroundWindow()
                if hwnd and win32_windows.minimize_window(hwnd):
                    tts.say("Minimized the window.")
                    cmd_mod._action_done(state, "minimize_window", "window")
                    return ActionResult(intent="WINDOW_MINIMIZE", detail="window", is_action=True, ok=True)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("automation.command_intents:1583", _nikki_exc)
            tts.say("I couldn't minimize the current window.")
            return ActionResult(intent="WINDOW_MINIMIZE", ok=False)
        ok, msg = window_controller.minimize_target(target)
        if ok:
            tts.say(msg)
            cmd_mod._action_done(state, "minimize_window", target)
            return ActionResult(intent="WINDOW_MINIMIZE", detail=target, is_action=True, ok=True, speech=msg)
        tts.say(msg)
        return ActionResult(intent="WINDOW_MINIMIZE", detail=target, is_action=True, ok=False, speech=msg)

    REGISTRY.register(Intent(name="OPEN_APP", description="Open an installed app or common folder", risk=Risk.MEDIUM, priority=40, category="Apps", matcher=lambda t: bool(_OPEN_RE.match(t)) and "youtube" not in t and "book" not in t and not any(w in t for w in ("email", "mail", "gmail", "outlook")), handler=_handle_open_app))
    REGISTRY.register(Intent(name="CREATE_PROJECT", description="Create a new code project folder", risk=Risk.MEDIUM, priority=65, category="Apps", matcher=lambda t: bool(_CREATE_PROJECT_RE.match(t)), handler=_handle_create_project))
    REGISTRY.register(Intent(name="OPEN_ROUTINE", description="Open your routine working apps", risk=Risk.MEDIUM, priority=65, category="Apps", matcher=["one more last time", "start my routine", "open my apps"], handler=_handle_open_routine))
    _SESSION_RECAP_RE = re.compile(
        r"^(?:(?:hey|nikki|please)[,\s]+)*(?:what\s+(?:apps?\s+)?(?:did\s+you|have\s+you)\s+(?:open|opened|do|done)(?:\s+so\s+far)?|"
        r"what\s+apps?\s+have\s+we\s+(?:used|opened)|what\s+are\s+we\s+(?:working\s+on|doing)(?:\s+right\s+now)?|"
        r"where\s+did\s+we\s+leave\s+off)[\s.?!]*$",
        re.IGNORECASE,
    )

    def _match_open_and_continue(text: str) -> dict[str, Any] | None:
        from nikki.agent import session_tracker

        return session_tracker.parse_open_and_continue(text)

    def _handle_open_and_continue(state, text, match_info=None, **_kw):
        from nikki.agent import drivers, session_tracker
        from nikki.automation import window_controller

        parsed = match_info or session_tracker.parse_open_and_continue(text) or {}
        tracker = session_tracker.shared()
        kind = parsed.get("kind") or "app"
        label = str(parsed.get("display_name") or "").strip()

        if kind == "previous":
            session, status = tracker.resolve_previous()
            if session is None:
                msg = "I don't have a previous app session to continue yet."
                tts.say(msg)
                return ActionResult(intent="OPEN_AND_CONTINUE", ok=False, speech=msg)
            label = session.display_name
        elif kind == "browser":
            session = next(
                (s for s in tracker.all_sessions() if s.app_key in ("chrome", "edge", "firefox", "brave") and s.status != "closed"),
                None,
            )
            if session is not None:
                session, status = tracker.resolve_window(session.app_key)
                label = session.display_name if session else "Chrome"
            else:
                session, status = tracker.resolve_window("Chrome")
                label = "Chrome"
        else:
            session, status = tracker.resolve_window(label)

        if session is not None and status in ("alive", "rebound") and session.hwnd:
            if drivers.native_selected():
                ok = window_controller.focus_handle(session.hwnd)
            else:
                ok = bool(win32_windows.focus_window(session.hwnd))
            if ok:
                _track_app_session(session.display_name, session, action="continue", step=f"Returned to {session.display_name}")
                last_info = (
                    f" Last step: {session.steps[-1]}." if session.steps
                    else (f" Last task: {session.last_task}." if session.last_task else "")
                )
                msg = f"Switched back to {session.display_name} without opening a duplicate.{last_info} Ready to continue."
                tts.say(msg)
                cmd_mod._action_done(state, "open_and_continue", session.display_name)
                return ActionResult(intent="OPEN_AND_CONTINUE", detail=session.display_name, is_action=True, ok=True, speech=msg)

        # App is closed or not open yet — open cleanly via the selected backend.
        opened = False
        if drivers.native_selected():
            try:
                drv = drivers.get_driver()
                if getattr(drv, "name", "") != "rust":
                    raise RuntimeError("Native Rust driver is not active.")
                drv.open_app(label)
                opened = True
            except Exception as exc:
                msg = f"I couldn't open {label} with the native engine ({exc})."
                tts.say(msg)
                return ActionResult(intent="OPEN_AND_CONTINUE", detail=label, ok=False, speech=msg)
        else:
            opened = bool(app_launcher.open_app(label))
        if not opened:
            msg = f"I couldn't find or open {label}."
            tts.say(msg)
            return ActionResult(intent="OPEN_AND_CONTINUE", detail=label, ok=False, speech=msg)
        wins = []
        try:
            wins = win32_windows.find_windows(label)
        except Exception:
            wins = []
        _track_app_session(label, wins[0] if wins else None, action="reopen", step=f"Opened {label}")
        prev_note = f" Previously: {session.steps[-1]}." if (session and session.steps) else ""
        msg = f"Opened {label}.{prev_note} Tell me what you'd like to do next."
        tts.say(msg)
        cmd_mod._action_done(state, "open_and_continue", label)
        return ActionResult(intent="OPEN_AND_CONTINUE", detail=label, is_action=True, ok=True, speech=msg)

    def _handle_session_recap(state, text, **_kw):
        from nikki.agent import session_tracker

        msg = session_tracker.shared().describe_history()
        tts.say(msg)
        return ActionResult(intent="SESSION_RECAP", ok=True, speech=msg, data={"for_model": msg})

    REGISTRY.register(Intent(name="OPEN_AND_CONTINUE", description="Open or return to an app/browser and continue the previous task", risk=Risk.LOW, priority=82, category="Apps", matcher=_match_open_and_continue, handler=_handle_open_and_continue))
    REGISTRY.register(Intent(name="SESSION_RECAP", description="Summarize what apps Nikki opened and what actions it performed", risk=Risk.LOW, priority=82, category="Apps", matcher=lambda t: bool(_SESSION_RECAP_RE.match(t.strip())), handler=_handle_session_recap))
    REGISTRY.register(Intent(name="WINDOW_FOCUS", description="Switch to or focus an open application window", risk=Risk.LOW, priority=70, category="Apps", matcher=_match_window_focus, handler=_handle_window_focus))
    REGISTRY.register(Intent(name="WINDOW_CLOSE", description="Close an application window or the active window", risk=Risk.MEDIUM, priority=70, category="Apps", matcher=_match_window_close, handler=_handle_window_close, confirm_prompt=lambda t, m: f"Should I close {m.get('target', 'the window')}?"))
    REGISTRY.register(Intent(name="WINDOW_MINIMIZE", description="Minimize an application window or the active window", risk=Risk.LOW, priority=70, category="Apps", matcher=_match_window_minimize, handler=_handle_window_minimize))

    _MAXIMIZE_RE = re.compile(
        r"^(?:please\s+)?(?:maximize|make\s+full\s+screen)\s*(?:the\s+|this\s+|current\s+)?(?P<target>.*?)[\s.?!]*$",
        re.IGNORECASE,
    )
    _RESTORE_RE = re.compile(
        r"^(?:please\s+)?(?:restore|un-?minimize)\s*(?:the\s+|this\s+|current\s+)?(?P<target>.*?)[\s.?!]*$",
        re.IGNORECASE,
    )
    _SNAP_RE = re.compile(
        r"^(?:(?:ok(?:ay)?|hey|nikki|niki)[,\s]+)*"
        r"(?:(?:can|could|would)\s+you\s+|please\s+)?"
        r"(?:snap|move|put|tile|place)\s+(?:the\s+|my\s+)?(?P<target>.+?)"
        r"(?:\s+window)?\s+(?:over\s+)?to\s+(?:the\s+)?(?P<side>left|right)"
        r"(?:\s+(?:side|half)(?:\s+of\s+(?:the\s+)?screen)?)?[\s.?!]*$",
        re.IGNORECASE,
    )
    _SAVE_RE = re.compile(
        r"^(?:please\s+)?save(?:\s+the)?\s+(?:file|document|changes|work)(?:\s+in\s+(?P<target>.+?))?[\s.?!]*$|"
        r"^(?:please\s+)?save\s+in\s+(?P<target2>.+?)[\s.?!]*$",
        re.IGNORECASE,
    )
    _TERMINAL_RUN_RE = re.compile(
        r"^(?:please\s+)?(?:in\s+(?:the\s+)?terminal\s+run|run\s+in\s+terminal|execute\s+in\s+terminal)\s+(?P<cmd>.+)$|"
        r"^(?:please\s+)?run\s+(?P<cmd2>.+?)\s+in\s+(?:the\s+)?(?:terminal|powershell|cmd)[\s.?!]*$",
        re.IGNORECASE,
    )
    _TERMINAL_INTERRUPT_RE = re.compile(
        r"^(?:please\s+)?(?:stop|cancel|interrupt)\s+(?:the\s+)?(?:command\s+in\s+)?terminal[\s.?!]*$|"
        r"^(?:please\s+)?send\s+ctrl\s+c\s+to\s+(?:the\s+)?terminal[\s.?!]*$",
        re.IGNORECASE,
    )

    def _match_window_maximize(text: str) -> dict[str, Any] | None:
        cleaned = text.strip().lower()
        m = _MAXIMIZE_RE.match(cleaned)
        if not m:
            return None
        target = m.group("target").strip() or "window"
        return {"target": target}

    def _match_window_restore(text: str) -> dict[str, Any] | None:
        cleaned = text.strip().lower()
        m = _RESTORE_RE.match(cleaned)
        if not m:
            return None
        target = m.group("target").strip() or "window"
        return {"target": target}

    def _match_window_snap(text: str) -> dict[str, Any] | None:
        m = _SNAP_RE.match(text.strip().lower())
        if not m:
            return None
        return {"target": m.group("target").strip(), "side": m.group("side").strip().lower()}

    def _match_window_save(text: str) -> dict[str, Any] | None:
        m = _SAVE_RE.match(text.strip().lower())
        if not m:
            return None
        target = (m.group("target") or m.group("target2") or "").strip()
        return {"target": target}

    def _match_terminal_run(text: str) -> dict[str, Any] | None:
        m = _TERMINAL_RUN_RE.match(text.strip())
        if not m:
            return None
        cmd = (m.group("cmd") or m.group("cmd2") or "").strip()
        return {"command": cmd} if cmd else None

    def _match_terminal_interrupt(text: str) -> bool:
        return bool(_TERMINAL_INTERRUPT_RE.match(text.strip().lower()))

    def _deny_if_missing(perm: str, intent_name: str, msg: str) -> ActionResult | None:
        if permissions.is_granted(perm):
            return None
        tts.say(msg)
        return ActionResult(intent=intent_name, ok=False, speech=msg)

    def _handle_window_maximize(state, text, match_info=None, **_kw):
        if denied := _deny_if_missing("win_control", "WINDOW_MAXIMIZE", "Window control permission is disabled."):
            return denied
        target = (match_info or {}).get("target") or ""
        if not target:
            m = _match_window_maximize(text)
            target = m.get("target") if m else "window"
        from nikki.automation import window_controller

        if target in ("window", "this window", "current window", "the window", "active window", ""):
            try:
                import win32gui
                hwnd = win32gui.GetForegroundWindow()
                if hwnd and win32_windows.maximize_window(hwnd):
                    tts.say("Maximized the window.")
                    cmd_mod._action_done(state, "maximize_window", "window")
                    return ActionResult(intent="WINDOW_MAXIMIZE", detail="window", is_action=True, ok=True)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("automation.command_intents:1794", _nikki_exc)
            tts.say("I couldn't maximize the current window.")
            return ActionResult(intent="WINDOW_MAXIMIZE", ok=False)
        ok, msg = window_controller.maximize_target(target)
        if ok:
            wins = win32_windows.find_windows(target)
            _track_app_session(target, wins[0] if wins else None, action="maximize", step=f"Maximized {target}")
            tts.say(msg)
            cmd_mod._action_done(state, "maximize_window", target)
            return ActionResult(intent="WINDOW_MAXIMIZE", detail=target, is_action=True, ok=True, speech=msg)
        tts.say(msg)
        return ActionResult(intent="WINDOW_MAXIMIZE", detail=target, is_action=True, ok=False, speech=msg)

    def _handle_window_restore(state, text, match_info=None, **_kw):
        if denied := _deny_if_missing("win_control", "WINDOW_RESTORE", "Window control permission is disabled."):
            return denied
        target = (match_info or {}).get("target") or ""
        if not target:
            m = _match_window_restore(text)
            target = m.get("target") if m else "window"
        from nikki.automation import window_controller

        ok, msg = window_controller.restore_target(target)
        if ok:
            wins = win32_windows.find_windows(target) if target != "window" else []
            if wins:
                _track_app_session(target, wins[0], action="restore", step=f"Restored {target}")
            tts.say(msg)
            cmd_mod._action_done(state, "restore_window", target)
            return ActionResult(intent="WINDOW_RESTORE", detail=target, is_action=True, ok=True, speech=msg)
        tts.say(msg)
        return ActionResult(intent="WINDOW_RESTORE", detail=target, is_action=True, ok=False, speech=msg)

    def _handle_window_snap(state, text, match_info=None, **_kw):
        if denied := _deny_if_missing("win_control", "WINDOW_SNAP", "Window control permission is disabled."):
            return denied
        info = match_info or _match_window_snap(text) or {}
        target = info.get("target", "")
        side = info.get("side", "left")
        from nikki.automation import window_controller

        ok, msg = window_controller.snap_target(target, side=side)
        if ok:
            wins = win32_windows.find_windows(target)
            _track_app_session(target, wins[0] if wins else None, action=f"snap_{side}", step=f"Snapped {target} {side}")
            tts.say(msg)
            cmd_mod._action_done(state, "snap_window", f"{target}_{side}")
            return ActionResult(intent="WINDOW_SNAP", detail=f"{target}:{side}", is_action=True, ok=True, data={"for_model": msg})
        tts.say(msg)
        return ActionResult(intent="WINDOW_SNAP", detail=target, is_action=True, ok=False, data={"for_model": msg})

    def _handle_window_save(state, text, match_info=None, **_kw):
        if denied := _deny_if_missing("win_control", "WINDOW_SAVE", "Window control permission is disabled."):
            return denied
        info = match_info or _match_window_save(text) or {}
        target = info.get("target", "")
        if system_control.save_file(target):
            cmd_mod._action_done(state, "save_file", target or "current")
            return ActionResult(intent="WINDOW_SAVE", detail=target, is_action=True, ok=True)
        return ActionResult(intent="WINDOW_SAVE", ok=False)

    def _terminal_window():
        for app in ("powershell", "pwsh", "windowsterminal", "cmd"):
            for win in win32_windows.find_windows(app):
                process = win.process.lower().removesuffix(".exe")
                if process == app or (process == "conhost" and win.class_name == "ConsoleWindowClass"):
                    return win
        return None

    def _terminal_request(text):
        from nikki.agent import policy
        from nikki.agent.schemas import AgentAction

        # Registry matching lowercases text. Classify and send the original spelling.
        cmd = (_match_terminal_run(text) or {}).get("command", "")
        if not cmd or not cmd.isprintable() or not cmd.isascii():
            return cmd, None
        return cmd, policy.classify(AgentAction("shell", "shell_exec", {"command": cmd}))

    def _terminal_question(cmd, win):
        target = f"the {win.process} terminal" if win else "the open terminal"
        return f"Run '{cmd}' in {target}?"

    def _terminal_prompt(text, info):
        cmd, decision = _terminal_request(text)
        if not decision or not decision.allowed or not decision.needs_approval:
            return None
        win = _terminal_window()
        info["command"] = cmd
        info["terminal"] = (win.hwnd, win.pid) if win else None
        return _terminal_question(cmd, win)

    def _handle_terminal_execute(state, text, match_info=None, approved_question=None, **_kw):
        if denied := _deny_if_missing("win_control", "TERMINAL_EXECUTE", "Window control permission is disabled."):
            return denied
        cmd, decision = _terminal_request(text)
        if not decision or not decision.allowed:
            reason = decision.reason if decision else "I can't safely type that command in the terminal."
            return ActionResult(intent="TERMINAL_EXECUTE", ok=False, speech=reason)
        win = _terminal_window()
        if not win:
            return ActionResult(intent="TERMINAL_EXECUTE", ok=False, speech="I couldn't find an open terminal.")
        info = match_info or {}
        # A pending system command stays bound even if the new text would be read-only.
        if (decision.needs_approval or "terminal" in info) and (
            approved_question != _terminal_question(cmd, win)
            or info.get("command") != cmd
            or info.get("terminal") != (win.hwnd, win.pid)
        ):
            return ActionResult(intent="TERMINAL_EXECUTE", ok=False, speech="Please confirm this command and terminal first.")
        if system_control.send_keys_to_target(win.process, cmd, press_enter=True, expected_window=win):
            tts.say(f"Sent '{cmd}' to the terminal.")
            cmd_mod._action_done(state, "terminal_execute", cmd)
            return ActionResult(intent="TERMINAL_EXECUTE", detail=cmd, is_action=True, ok=True)
        tts.say("I couldn't find an open terminal window to run that command.")
        return ActionResult(intent="TERMINAL_EXECUTE", detail=cmd, is_action=True, ok=False)

    def _handle_terminal_interrupt(state, text, **_kw):
        if denied := _deny_if_missing("win_control", "TERMINAL_INTERRUPT", "Window control permission is disabled."):
            return denied
        terminal_target = "powershell" if win32_windows.find_windows("powershell") else ("windowsterminal" if win32_windows.find_windows("windowsterminal") else "cmd")
        if system_control.send_hotkey(terminal_target, ["ctrl", "c"]):
            tts.say("Sent Ctrl C to terminal.")
            cmd_mod._action_done(state, "terminal_interrupt", "ctrl+c")
            return ActionResult(intent="TERMINAL_INTERRUPT", is_action=True, ok=True)
        tts.say("I couldn't find an open terminal window to stop.")
        return ActionResult(intent="TERMINAL_INTERRUPT", ok=False)

    REGISTRY.register(Intent(name="WINDOW_MAXIMIZE", description="Maximize an application window", risk=Risk.LOW, priority=70, category="Apps", matcher=_match_window_maximize, handler=_handle_window_maximize))
    REGISTRY.register(Intent(name="WINDOW_RESTORE", description="Restore a minimized application window", risk=Risk.LOW, priority=70, category="Apps", matcher=_match_window_restore, handler=_handle_window_restore))
    REGISTRY.register(Intent(name="WINDOW_SNAP", description="Snap a window to the left or right side of the screen", risk=Risk.LOW, priority=70, category="Apps", matcher=_match_window_snap, handler=_handle_window_snap))
    REGISTRY.register(Intent(name="WINDOW_SAVE", description="Save active document or file via Ctrl+S", risk=Risk.LOW, priority=70, category="Apps", matcher=_match_window_save, handler=_handle_window_save))
    REGISTRY.register(Intent(
        name="TERMINAL_EXECUTE", description="Run a command in the active or open terminal",
        risk=Risk.MEDIUM, priority=72, category="Apps", matcher=_match_terminal_run,
        handler=_handle_terminal_execute, confirm_voice=True, explicit_confirmation=True, confirm_prompt=_terminal_prompt,
    ))
    REGISTRY.register(Intent(name="TERMINAL_INTERRUPT", description="Send Ctrl+C to cancel a running command in terminal", risk=Risk.LOW, priority=72, category="Apps", matcher=_match_terminal_interrupt, handler=_handle_terminal_interrupt))

    _DESKTOP_TAB_RE = re.compile(
        r"^(?:please\s+)?(?:switch\s+to\s+(?:the\s+)?(?P<tab>.+?)\s+tab(?:\s+in\s+(?P<b1>.+?))?|open\s+tab\s+(?P<tab2>.+?))[\s.?!]*$",
        re.IGNORECASE,
    )
    _DESKTOP_NEW_TAB_RE = re.compile(
        r"^(?:please\s+)?open\s+(?:a\s+)?new\s+tab(?:\s+in\s+(?P<b>.+?))?(?:\s+(?:for|to|with)\s+(?P<url>.+?))?[\s.?!]*$|"
        r"^(?:please\s+)?new\s+tab[\s.?!]*$",
        re.IGNORECASE,
    )
    _DESKTOP_CLOSE_TAB_RE = re.compile(
        r"^(?:please\s+)?close\s+(?:the\s+|this\s+)?(?:browser\s+)?tab(?:\s+in\s+(?P<b>.+?))?[\s.?!]*$",
        re.IGNORECASE,
    )
    _DESKTOP_REFRESH_RE = re.compile(
        r"^(?:please\s+)?(?:refresh|reload)\s+(?:the\s+)?(?:page|tab|browser|chrome|edge)[\s.?!]*$",
        re.IGNORECASE,
    )
    _DESKTOP_LIST_TABS_RE = re.compile(
        r"^(?:please\s+)?(?:list|show|what\s+are)\s+(?:all\s+)?(?:the\s+)?(?:open\s+)?(?:browser\s+)?tabs(?:\s+in\s+(?P<b>chrome|edge|brave|firefox|browser))?[\s.?!]*$|"
        r"^(?:please\s+)?what\s+tabs\s+(?:do\s+i\s+have\s+open|are\s+open)(?:\s+in\s+(?P<b2>chrome|edge|brave|firefox|browser))?[\s.?!]*$",
        re.IGNORECASE,
    )
    _DESKTOP_NEXT_TAB_RE = re.compile(
        r"^(?:please\s+)?(?:go\s+to\s+)?next\s+(?:browser\s+)?tab[\s.?!]*$",
        re.IGNORECASE,
    )
    _DESKTOP_PREV_TAB_RE = re.compile(
        r"^(?:please\s+)?(?:go\s+to\s+)?(?:previous|prev|prior)\s+(?:browser\s+)?tab[\s.?!]*$",
        re.IGNORECASE,
    )
    _DESKTOP_REOPEN_TAB_RE = re.compile(
        r"^(?:please\s+)?(?:reopen|restore|undo\s+close)\s+(?:the\s+)?(?:last\s+)?(?:closed\s+)?(?:browser\s+)?tab[\s.?!]*$",
        re.IGNORECASE,
    )
    _DESKTOP_ZOOM_RE = re.compile(
        r"^(?:please\s+)?(?:browser\s+)?zoom\s+(?P<dir>in|out|reset)(?:\s+in\s+browser)?[\s.?!]*$",
        re.IGNORECASE,
    )

    def _browser_for(state, text: str) -> str:
        try:
            found = preferences.for_state(state, text)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.command_intents:1976", _nikki_exc)
            return "chrome"
        return preferences.browser_app(found.value("browser")) or "chrome"

    def _match_desktop_browser_tab(text: str) -> dict[str, Any] | None:
        m = _DESKTOP_TAB_RE.match(text.strip())
        if not m:
            return None
        tab = (m.group("tab") or m.group("tab2") or "").strip()
        b = (m.group("b1") or "").strip()
        return {"tab": tab, "b1": b} if tab else None

    def _match_desktop_browser_new_tab(text: str) -> dict[str, Any] | None:
        m = _DESKTOP_NEW_TAB_RE.match(text.strip())
        if not m:
            return None
        b = (m.group("b") or "").strip()
        url = (m.group("url") or "").strip()
        return {"b": b, "url": url}

    def _match_desktop_browser_close_tab(text: str) -> dict[str, Any] | None:
        m = _DESKTOP_CLOSE_TAB_RE.match(text.strip())
        if not m:
            return None
        b = (m.group("b") or "").strip()
        return {"b": b}

    def _match_desktop_browser_refresh(text: str) -> bool:
        return bool(_DESKTOP_REFRESH_RE.match(text.strip().lower()))

    def _handle_desktop_browser_tab(state, text, match_info=None, **_kw):
        if denied := _deny_if_missing("browser_tabs", "DESKTOP_BROWSER_TAB", "Browser tab access is disabled."):
            return denied
        m = match_info or _match_desktop_browser_tab(text) or {}
        tab = m.get("tab") or m.get("tab2") or ""
        b = m.get("b1") or _browser_for(state, text)
        from nikki.automation import window_controller
        ok, msg = window_controller.switch_browser_tab(tab, browser_app=b)
        tts.say(msg)
        if ok:
            cmd_mod._action_done(state, "switch_browser_tab", tab)
        return ActionResult(intent="DESKTOP_BROWSER_TAB", detail=tab, is_action=True, ok=ok)

    def _handle_desktop_browser_new_tab(state, text, match_info=None, **_kw):
        if denied := _deny_if_missing("browser_tabs", "DESKTOP_BROWSER_NEW_TAB", "Browser tab access is disabled."):
            return denied
        m = match_info or _match_desktop_browser_new_tab(text) or {}
        b = m.get("b") or _browser_for(state, text)
        url = m.get("url") or ""
        from nikki.automation import window_controller
        ok, msg = window_controller.new_browser_tab(url=url, browser_app=b)
        tts.say(msg)
        if ok:
            cmd_mod._action_done(state, "new_browser_tab", url)
        return ActionResult(intent="DESKTOP_BROWSER_NEW_TAB", detail=url, is_action=True, ok=ok)

    def _handle_desktop_browser_close_tab(state, text, match_info=None, **_kw):
        if denied := _deny_if_missing("browser_tabs", "DESKTOP_BROWSER_CLOSE_TAB", "Browser tab access is disabled."):
            return denied
        m = match_info or _match_desktop_browser_close_tab(text) or {}
        b = m.get("b") or _browser_for(state, text)
        from nikki.automation import window_controller
        ok, msg = window_controller.close_browser_tab(browser_app=b)
        tts.say(msg)
        if ok:
            cmd_mod._action_done(state, "close_browser_tab", b)
        return ActionResult(intent="DESKTOP_BROWSER_CLOSE_TAB", detail=b, is_action=True, ok=ok)

    def _handle_desktop_browser_refresh(state, text, match_info=None, **_kw):
        if denied := _deny_if_missing("browser_tabs", "DESKTOP_BROWSER_REFRESH", "Browser tab access is disabled."):
            return denied
        from nikki.automation import window_controller
        named = re.search(r"\b(chrome|edge)\b", text.lower())
        ok, msg = window_controller.refresh_browser(browser_app=named.group(1) if named else _browser_for(state, text))
        tts.say(msg)
        if ok:
            cmd_mod._action_done(state, "refresh_browser", "page")
        return ActionResult(intent="DESKTOP_BROWSER_REFRESH", is_action=True, ok=ok)

    def _match_desktop_browser_list_tabs(text: str) -> dict[str, Any] | None:
        m = _DESKTOP_LIST_TABS_RE.match(text.strip())
        if not m:
            return None
        b = (m.group("b") or m.group("b2") or "").strip()
        return {"b": b}

    def _handle_desktop_browser_list_tabs(state, text, match_info=None, **_kw):
        if denied := _deny_if_missing("browser_tabs", "DESKTOP_BROWSER_LIST_TABS", "Browser tab access is disabled."):
            return denied
        m = match_info or _match_desktop_browser_list_tabs(text) or {}
        b = m.get("b") or _browser_for(state, text)
        from nikki.automation import window_controller
        ok, tabs, msg = window_controller.list_browser_tabs(browser_app=b)
        tts.say(msg)
        if ok:
            cmd_mod._action_done(state, "list_browser_tabs", f"{len(tabs)} tabs")
        return ActionResult(intent="DESKTOP_BROWSER_LIST_TABS", detail=str(tabs), is_action=True, ok=ok)

    def _match_desktop_browser_next_tab(text: str) -> bool:
        return bool(_DESKTOP_NEXT_TAB_RE.match(text.strip()))

    def _handle_desktop_browser_next_tab(state, text, match_info=None, **_kw):
        if denied := _deny_if_missing("browser_tabs", "DESKTOP_BROWSER_NEXT_TAB", "Browser tab access is disabled."):
            return denied
        from nikki.automation import window_controller
        ok, msg = window_controller.next_browser_tab()
        tts.say(msg)
        if ok:
            cmd_mod._action_done(state, "next_browser_tab", "next")
        return ActionResult(intent="DESKTOP_BROWSER_NEXT_TAB", is_action=True, ok=ok)

    def _match_desktop_browser_prev_tab(text: str) -> bool:
        return bool(_DESKTOP_PREV_TAB_RE.match(text.strip()))

    def _handle_desktop_browser_prev_tab(state, text, match_info=None, **_kw):
        if denied := _deny_if_missing("browser_tabs", "DESKTOP_BROWSER_PREV_TAB", "Browser tab access is disabled."):
            return denied
        from nikki.automation import window_controller
        ok, msg = window_controller.previous_browser_tab()
        tts.say(msg)
        if ok:
            cmd_mod._action_done(state, "previous_browser_tab", "previous")
        return ActionResult(intent="DESKTOP_BROWSER_PREV_TAB", is_action=True, ok=ok)

    def _match_desktop_browser_reopen_tab(text: str) -> bool:
        return bool(_DESKTOP_REOPEN_TAB_RE.match(text.strip()))

    def _handle_desktop_browser_reopen_tab(state, text, match_info=None, **_kw):
        if denied := _deny_if_missing("browser_tabs", "DESKTOP_BROWSER_REOPEN_TAB", "Browser tab access is disabled."):
            return denied
        from nikki.automation import window_controller
        ok, msg = window_controller.reopen_browser_tab()
        tts.say(msg)
        if ok:
            cmd_mod._action_done(state, "reopen_browser_tab", "reopen")
        return ActionResult(intent="DESKTOP_BROWSER_REOPEN_TAB", is_action=True, ok=ok)

    def _match_desktop_browser_zoom(text: str) -> dict[str, Any] | None:
        m = _DESKTOP_ZOOM_RE.match(text.strip())
        if not m:
            return None
        return {"dir": m.group("dir").lower()}

    def _handle_desktop_browser_zoom(state, text, match_info=None, **_kw):
        if denied := _deny_if_missing("browser_tabs", "DESKTOP_BROWSER_ZOOM", "Browser tab access is disabled."):
            return denied
        m = match_info or _match_desktop_browser_zoom(text) or {}
        direction = m.get("dir", "in")
        from nikki.automation import window_controller
        ok, msg = window_controller.zoom_browser(direction=direction)
        tts.say(msg)
        if ok:
            cmd_mod._action_done(state, "zoom_browser", direction)
        return ActionResult(intent="DESKTOP_BROWSER_ZOOM", detail=direction, is_action=True, ok=ok)

    REGISTRY.register(Intent(name="DESKTOP_BROWSER_TAB", description="Switch to a specific tab in the desktop browser", risk=Risk.LOW, priority=75, category="Browser & Web", matcher=_match_desktop_browser_tab, handler=_handle_desktop_browser_tab))
    REGISTRY.register(Intent(name="DESKTOP_BROWSER_NEW_TAB", description="Open a new tab in the desktop browser", risk=Risk.LOW, priority=75, category="Browser & Web", matcher=_match_desktop_browser_new_tab, handler=_handle_desktop_browser_new_tab))
    REGISTRY.register(Intent(name="DESKTOP_BROWSER_CLOSE_TAB", description="Close the current tab in the desktop browser", risk=Risk.LOW, priority=75, category="Browser & Web", matcher=_match_desktop_browser_close_tab, handler=_handle_desktop_browser_close_tab))
    REGISTRY.register(Intent(name="DESKTOP_BROWSER_REFRESH", description="Refresh or reload the current browser page", risk=Risk.LOW, priority=75, category="Browser & Web", matcher=_match_desktop_browser_refresh, handler=_handle_desktop_browser_refresh))
    REGISTRY.register(Intent(name="DESKTOP_BROWSER_LIST_TABS", description="List open tabs in the desktop browser", risk=Risk.LOW, priority=75, category="Browser & Web", matcher=_match_desktop_browser_list_tabs, handler=_handle_desktop_browser_list_tabs))
    REGISTRY.register(Intent(name="DESKTOP_BROWSER_NEXT_TAB", description="Switch to the next tab in the desktop browser", risk=Risk.LOW, priority=75, category="Browser & Web", matcher=_match_desktop_browser_next_tab, handler=_handle_desktop_browser_next_tab))
    REGISTRY.register(Intent(name="DESKTOP_BROWSER_PREV_TAB", description="Switch to the previous tab in the desktop browser", risk=Risk.LOW, priority=75, category="Browser & Web", matcher=_match_desktop_browser_prev_tab, handler=_handle_desktop_browser_prev_tab))
    REGISTRY.register(Intent(name="DESKTOP_BROWSER_REOPEN_TAB", description="Reopen the last closed tab in the desktop browser", risk=Risk.LOW, priority=75, category="Browser & Web", matcher=_match_desktop_browser_reopen_tab, handler=_handle_desktop_browser_reopen_tab))
    REGISTRY.register(Intent(name="DESKTOP_BROWSER_ZOOM", description="Zoom in or out in the desktop browser", risk=Risk.LOW, priority=75, category="Browser & Web", matcher=_match_desktop_browser_zoom, handler=_handle_desktop_browser_zoom))

    _CONTEXTUAL_SONG_RE = re.compile(
        r"\b(?:that|this|his|her|their)\s+(?:song|songs|track|tracks|music|album|albums)\b|"
        r"\b(?:that\s+song|that\s+track|that|it|him|her)\b|"
        r"\b(?:actor|singer|artist|composer|director|band)\b",
        re.IGNORECASE,
    )

    def _resolve_contextual_song(state: Any, text: str) -> str:
        conv = getattr(state, "conversation", None)
        if conv is None:
            return text
        history = conv.build_history() if hasattr(conv, "build_history") else []
        if not history:
            return text
        match = web_actions._SONG_PATTERN.search(text)
        song_candidate = (match.group(1) if match else text).strip(" .,;:!?")
        if _CONTEXTUAL_SONG_RE.search(song_candidate):
            try:
                from nikki.ai import llm
                if llm.available():
                    prompt = (
                        "From our conversation history, what specific artist, singer, actor, or song was just discussed "
                        f"that the user is referring to in: '{text}'? "
                        "Respond with ONLY the exact name of the artist, singer, or song to play on YouTube Music."
                    )
                    msgs = [
                        {"role": "system", "content": "You resolve references in music requests to exact artist or song names."},
                        *history,
                        {"role": "user", "content": prompt},
                    ]
                    resolved = llm.chat(msgs, max_tokens=25, temperature=0.1)
                    if resolved and len(resolved.strip()) > 1 and "sorry" not in resolved.lower():
                        clean_resolved = resolved.strip().strip('"\'')
                        return f"play {clean_resolved}"
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("automation.command_intents:2175", _nikki_exc)
        return text

    def _music_refused(intent, speech=""):
        return ActionResult(intent=intent, ok=False, speech=speech,
                            data={"error": "permission_denied", "permission": "network_lookup"})

    def _handle_play_music(state, text, **_kw):
        from nikki.agent.gateway import permission_speech

        if not info.lookup_allowed():
            return _music_refused("play_music", permission_speech("network_lookup"))
        effective_text = _resolve_contextual_song(state, text)
        if not web_actions.play_song(effective_text) and not info.lookup_allowed():
            return _music_refused("play_music")
        cmd_mod._action_done(state, "play_music", effective_text)
        return ActionResult(intent="play_music", detail=effective_text, is_action=False)

    def _handle_stop_music(state, text, **_kw):
        starts = re.search(r"\b(?:resume|unpause|continue|start|play)\b", text, re.I)
        stops = re.search(r"\b(?:pause|stop)\b", text, re.I)
        done = web_actions.toggle_playback("play" if starts and not stops else "pause" if stops else "toggle")
        return ActionResult(intent="STOP_MUSIC", ok=done is not False)

    def _handle_youtube_search(state, text, **_kw):
        from nikki.agent.skills import play_media

        goal = web_goal.parse(text)
        if goal is not None and goal.site == "youtube" and goal.query:
            query = goal.query
        else:
            low = web_goal.clean(text)
            query = re.sub(r"\b(?:on|in|from|at|open|go to|search|play|watch|for|and|the)\b|\byoutube\b", " ", low)
            query = re.sub(r"\s+", " ", query).strip()
        ok, speech, spoke = play_media.run("youtube", query)
        if not ok:
            return _music_refused("youtube_search", "" if spoke else speech)
        cmd_mod._action_done(state, "youtube_search", query)
        return ActionResult(intent="youtube_search", detail=query, is_action=False)

    def _handle_book_search(state, text, **_kw):
        t_l = text.lower()
        book = text[t_l.find("book") + 5 :].strip() or stt.listen(6) or ""
        if book:
            web_actions.open_book_search(book)
        return ActionResult(intent="BOOK_SEARCH")

    REGISTRY.register(Intent(name="PLAY_MUSIC", description="Play a song or music on YouTube Music", risk=Risk.LOW, priority=50, category="Music & Media", matcher=lambda t: "play" in t and any(w in t for w in ("music", "song", "youtube music")), handler=_handle_play_music))
    REGISTRY.register(Intent(name="STOP_MUSIC", description="Toggle or stop music playback", risk=Risk.LOW, priority=60, category="Music & Media", matcher=lambda t: bool(_STOP_MUSIC_RE.search(t)) or bool(_PLAY_AGAIN_RE.match(t)) or any(re.search(rf"\b{p}\b", t) for p in ("stop music", "playback", "pause")), handler=_handle_stop_music))
    REGISTRY.register(Intent(name="YOUTUBE_SEARCH", description="Search YouTube for videos", risk=Risk.LOW, priority=60, category="Music & Media", matcher=lambda t: "youtube" in t, handler=_handle_youtube_search))
    REGISTRY.register(Intent(name="BOOK_SEARCH", description="Search for a book", risk=Risk.LOW, priority=60, category="Music & Media", matcher=lambda t: " book " in f" {t} " and ("read" in t or "open" in t), handler=_handle_book_search))

    def _handle_stop_interview(state, text, **_kw):
        if hasattr(state, "interview_stop_event"):
            state.interview_stop_event.set()
        tts.say("Stopping the interview.")
        return ActionResult(intent="STOP_INTERVIEW")

    def _handle_interview_stats(state, text, **_kw):
        tts.say(interview.describe_stats(state.interviews))
        return ActionResult(intent="INTERVIEW_STATS")

    def _handle_interview_topics(state, text, **_kw):
        tts.say(interview.topics_line())
        return ActionResult(intent="INTERVIEW_TOPICS")

    def _handle_practice_weak(state, text, **_kw):
        topic = state.interviews.weakest_topic()
        if topic is None:
            tts.say("You don't have any interview history yet, so let's start with a general one.")
            topic = "general"
        config = interview.InterviewConfig(topic=topic, score_offline=True)
        recall_hint = state.interviews.recall_line(topic)
        interview.run_interview(
            config, cmd_mod._interview_listen(state), cmd_mod._interview_say, state.interviews, recall_hint,
            **cmd_mod.interview_hooks(state),
        )
        return ActionResult(intent="PRACTICE_WEAK_TOPIC")

    def _handle_revise_interview(state, text, **_kw):
        config = state.interviews.revision_config()
        if config is None:
            tts.say("You don't have a previous interview to revise yet -- say 'start interview' to begin one.")
        else:
            config.score_offline = True
            recall_hint = state.interviews.recall_line(config.topic)
            interview.run_interview(
                config, cmd_mod._interview_listen(state), cmd_mod._interview_say, state.interviews, recall_hint,
                **cmd_mod.interview_hooks(state),
            )
        return ActionResult(intent="REVISE_LAST_INTERVIEW")

    def _handle_start_interview(state, text, **_kw):
        config = interview.parse_config(text)
        config.score_offline = True
        recall_hint = state.interviews.recall_line(config.topic)
        interview.run_interview(
            config, cmd_mod._interview_listen(state), cmd_mod._interview_say, state.interviews, recall_hint,
            **cmd_mod.interview_hooks(state),
        )
        return ActionResult(intent="START_INTERVIEW")

    REGISTRY.register(Intent(name="STOP_INTERVIEW", description="Stop or cancel active interview", risk=Risk.LOW, priority=80, category="Interview Buddy", matcher=lambda t: "interview" in t and bool(re.search(r"\b(?:cancel|stop|end|exit|quit)\b", t)), handler=_handle_stop_interview))
    REGISTRY.register(Intent(name="INTERVIEW_STATS", description="Interview preparation progress and scores", risk=Risk.LOW, priority=75, category="Interview Buddy", matcher=lambda t: "interview" in t and any(w in t for w in ("stats", "progress", "how am i doing")), handler=_handle_interview_stats))
    REGISTRY.register(Intent(name="INTERVIEW_TOPICS", description="List the interview topics, levels and types Nikki can run", risk=Risk.LOW, priority=78, category="Interview Buddy", matcher=lambda t: "interview" in t and "topic" in t and any(w in t for w in ("what", "which", "list", "can i")) and "weak" not in t, handler=_handle_interview_topics))
    REGISTRY.register(Intent(name="PRACTICE_WEAK_TOPIC", description="Practice questions on your weakest topic", risk=Risk.MEDIUM, priority=75, category="Interview Buddy", matcher=["weak topic", "weakest topic"], handler=_handle_practice_weak))
    REGISTRY.register(Intent(name="REVISE_LAST_INTERVIEW", description="Quick 5-minute refresher on last topic", risk=Risk.MEDIUM, priority=75, category="Interview Buddy", matcher=lambda t: "interview" in t and any(w in t for w in ("revise", "review")) and any(w in t for w in ("last", "previous")), handler=_handle_revise_interview))
    REGISTRY.register(Intent(name="START_INTERVIEW", description="Start a mock technical interview", risk=Risk.MEDIUM, priority=70, category="Interview Buddy", matcher=lambda t: "interview" in t and any(w in t for w in ("start", "mock", "practice", "interview me")), handler=_handle_start_interview))

    def _handle_hide_and_seek(state, text, **_kw):
        def _play():
            if state.bus is not None:
                state.bus.publish("hide_and_seek_start")
            found = games.hide_and_seek(cmd_mod._game_listen(state), tts.say)
            if state.bus is not None:
                state.bus.publish("hide_and_seek_end", found=found)
            return found
        cmd_mod._play_gated_game(state, _play, "hide and seek")
        return ActionResult(intent="GAME_HIDE_AND_SEEK")

    def _handle_memory_cards(state, text, **_kw):
        cmd_mod._play_gated_game(state, lambda: games.memory_cards(cmd_mod._game_listen(state), tts.say) > 0, "memory cards")
        return ActionResult(intent="GAME_MEMORY_CARDS")

    def _handle_reaction_time(state, text, **_kw):
        threshold = 3.0 * state.personality.competitive_threshold_factor()
        cmd_mod._play_gated_game(state, lambda: games.reaction_time(cmd_mod._game_listen(state), tts.say, threshold=threshold), "reaction time")
        return ActionResult(intent="GAME_REACTION_TIME")

    def _handle_quick_draw(state, text, **_kw):
        window = (0.4, 2.0 * state.personality.competitive_threshold_factor())
        def _play():
            with cmd_mod._CameraPriority(state):
                won = games.target_shoot_camera(vision_games.watch_for_gesture, tts.say, window=window)
            if won and state.bus is not None:
                state.bus.publish("quick_draw_hit")
            return won
        cmd_mod._play_gated_game(state, _play, "quick draw")
        return ActionResult(intent="GAME_QUICK_DRAW")

    def _handle_guess_number(state, text, **_kw):
        cmd_mod._play_game(state, lambda: games.guess_the_number(cmd_mod._game_listen(state), tts.say), "guess the number")
        return ActionResult(intent="GAME_GUESS_NUMBER")

    def _handle_rps(state, text, **_kw):
        def _capture():
            with camera_turn(timeout=2.0) as free:
                return vision_games.read_gesture(timeout_s=3.0) if free else None

        def _play():
            with cmd_mod._CameraPriority(state):
                return games.rock_paper_scissors_match(_capture, cmd_mod._game_listen(state), tts.say)
        cmd_mod._play_game(state, _play, "rock paper scissors")
        return ActionResult(intent="GAME_RPS")

    def _handle_trivia(state, text, **_kw):
        cmd_mod._play_game(state, lambda: games.trivia(cmd_mod._game_listen(state), tts.say) > 0, "trivia")
        return ActionResult(intent="GAME_TRIVIA")

    def _handle_word_guess(state, text, **_kw):
        cmd_mod._play_game(state, lambda: games.word_guess(cmd_mod._game_listen(state), tts.say), "word guess")
        return ActionResult(intent="GAME_WORD_GUESS")

    REGISTRY.register(Intent(name="GAME_HIDE_AND_SEEK", description="Play hide and seek", risk=Risk.LOW, priority=70, category="Games", matcher=["hide and seek", "hide n seek", "hide-and-seek"], handler=_handle_hide_and_seek))
    REGISTRY.register(Intent(name="GAME_MEMORY_CARDS", description="Play Simon Says memory game", risk=Risk.LOW, priority=70, category="Games", matcher=["memory cards", "memory game", "simon says"], handler=_handle_memory_cards))
    REGISTRY.register(Intent(name="GAME_REACTION_TIME", description="Test your reaction speed", risk=Risk.LOW, priority=70, category="Games", matcher=["reaction time", "reaction game", "reaction test"], handler=_handle_reaction_time))
    REGISTRY.register(Intent(name="GAME_QUICK_DRAW", description="Point a finger-gun at camera to draw", risk=Risk.LOW, priority=70, category="Games", matcher=["quick draw", "target practice", "target shoot", "shooting game"], handler=_handle_quick_draw))
    REGISTRY.register(Intent(name="GAME_GUESS_NUMBER", description="Number guessing game", risk=Risk.LOW, priority=65, category="Games", matcher=lambda t: "guess the number" in t or "play a game" in t or ("game" in t and "play" in t), handler=_handle_guess_number))
    REGISTRY.register(Intent(name="GAME_RPS", description="Play rock paper scissors using camera", risk=Risk.LOW, priority=65, category="Games", matcher=lambda t: _RPS_RE.search(t) is not None, handler=_handle_rps))
    REGISTRY.register(Intent(name="GAME_TRIVIA", description="Play trivia quiz", risk=Risk.LOW, priority=65, category="Games", matcher=["trivia"], handler=_handle_trivia))
    REGISTRY.register(Intent(name="GAME_WORD_GUESS", description="Word guess or hangman", risk=Risk.LOW, priority=65, category="Games", matcher=["word guess", "guess the word", "hangman"], handler=_handle_word_guess))

    def _handle_log_water(state, text, **_kw):
        count = daily.log_water()
        tts.perform(f"Nice, that's {count} time{'s' if count != 1 else ''} today!", "happy")
        cmd_mod._action_done(state, "log_water", f"{count} today")
        return ActionResult(intent="log_water", detail=f"{count} today", is_action=False)

    def _handle_morning_briefing(state, text, **_kw):
        store = getattr(state, "threads", None)
        if store is not None:
            store.open(threads.PLAN_TODAY, "What are we starting with?")
        tts.say(daily.morning_briefing(state))
        cmd_mod._action_done(state, "briefing")
        return ActionResult(intent="briefing", is_action=False)

    def _handle_evening_recap(state, text, **_kw):
        tts.say(daily.evening_recap(state))
        cmd_mod._action_done(state, "recap")
        return ActionResult(intent="recap", is_action=False)

    def _handle_took_break(state, text, **_kw):
        state.needs.apply_event("took_break")
        state.session.reset()
        tts.say("Nice, glad you stepped away for a bit. Feel free to keep going!")
        cmd_mod._action_done(state, "took_break")
        return ActionResult(intent="took_break", is_action=False)

    def _handle_how_do_you_feel(state, text, **_kw):
        return _delegate_conversational(state, text, "HOW_DO_YOU_FEEL", emotion_hint=getattr(state, "mood", None))

    def _handle_affection(state, text, **_kw):
        return _delegate_conversational(state, text, "AFFECTION_STATUS")

    def _handle_relationship(state, text, **_kw):
        return _delegate_conversational(state, text, "RELATIONSHIP_STATUS")

    def _handle_praise(state, text, **_kw):
        if getattr(state, "affection", None):
            state.affection.record("praise")
        if state.bus is not None:
            state.bus.publish("praise")
        return _delegate_conversational(state, text, "PRAISE", emotion_hint="grateful")

    def _handle_happy_birthday(state, text, **_kw):
        return _delegate_conversational(state, text, "HAPPY_BIRTHDAY")

    def _handle_meeting_join(state, text, **_kw):
        said_before = tts.last_said_at
        joined = meetings.check_and_join_due()
        if not joined and tts.last_said_at == said_before:
            tts.say("You don't have a meeting on right now. Add your meetings in data/meetings.json and I'll join them when they start.")
        return ActionResult(intent="MEETING_JOIN", detail=joined or "")

    def _handle_meeting_collect(state, text, **_kw):
        meetings.collect_from_google_meet()
        return ActionResult(intent="MEETING_COLLECT")

    def _handle_joke(state, text, **_kw):
        tts.perform(jokes.random_joke(), "silly")
        return ActionResult(intent="JOKE")

    REGISTRY.register(Intent(name="LOG_WATER", description="Log a glass of water", risk=Risk.LOW, priority=60, category="Daily", matcher=["drank water", "log water", "had some water"], handler=_handle_log_water))
    def _handle_note_add(state, text, **_kw):
        body = notes.parse_note_text(text)
        if not body:
            store = getattr(state, "threads", None)
            if store is not None:
                store.open(threads.NOTE_CAPTURE, "What would you like me to note down?")
            tts.say("What would you like me to note down?")
            return ActionResult(intent="NOTE_ADD", ok=True)
        entry = state.notes.add_note(body)
        tts.say(f"Noted: {entry['text']}.")
        cmd_mod._action_done(state, "add_note", entry["text"])
        return ActionResult(intent="add_note", detail=entry["text"], is_action=False)

    def _handle_todo_add(state, text, **_kw):
        body = notes.parse_todo_text(text)
        if not body:
            store = getattr(state, "threads", None)
            if store is not None:
                store.open(threads.TODO_CAPTURE, "What should I add to your to-do list?")
            tts.say("What should I add to your to-do list?")
            return ActionResult(intent="TODO_ADD", ok=True)
        clean, attrs = tasks.parse_attributes(body)
        entry = state.notes.add_todo(clean or body, **attrs)
        tts.say(f"Added to your to-do list: {tasks.describe(tasks.Task.from_item(entry)) if attrs else entry['text']}.")
        cmd_mod._action_done(state, "add_todo", entry["text"])
        return ActionResult(intent="add_todo", detail=entry["text"], is_action=False)

    def _handle_todo_done(state, text, **_kw):
        target = notes.parse_complete_todo(text)
        if not target:
            tts.say("Which to-do should I mark as done?")
            return ActionResult(intent="TODO_DONE", ok=False)
        done = state.notes.complete_todo(target)
        if done is None:
            step_result = _work_step_done(state, target, quiet_if_none=True)
            if step_result is not None:
                return step_result
            digests = getattr(state, "digests", None)
            claim = notes.parse_finished_claim(text)
            if claim and digests is not None:
                digests.add_accomplishment(claim)
                tts.perform(f"I didn't have a to-do for that, so I've noted that you finished {claim}. Well done.", "happy")
                return ActionResult(intent="ACCOMPLISHMENT", detail=claim, is_action=False)
            tts.say(f"I didn't find an open to-do matching {target}.")
            return ActionResult(intent="TODO_DONE", ok=False)
        tts.perform(f"Checked off: {done['text']}.", "happy")
        cmd_mod._action_done(state, "complete_todo", done["text"])
        return ActionResult(intent="complete_todo", detail=done["text"], is_action=False)

    def _handle_day_view(state, text, **_kw):
        bus = getattr(state, "bus", None)
        if bus is not None:
            bus.publish("open_day_view")
        pending = state.notes.pending_todos() if hasattr(state, "notes") else []
        saved_notes = state.notes.notes() if hasattr(state, "notes") else []
        agenda = meetings.today_agenda()
        parts = []
        if agenda:
            parts.append(f"{len(agenda)} meeting{'s' if len(agenda) != 1 else ''} left today")
        if pending:
            top = ", ".join(t["text"] for t in pending[:3])
            parts.append(f"{len(pending)} to-do{'s' if len(pending) != 1 else ''}: {top}")
        if saved_notes:
            parts.append(f"{len(saved_notes)} note{'s' if len(saved_notes) != 1 else ''} saved (latest: {saved_notes[-1]['text']})")
        summary = ". ".join(parts) + "." if parts else "Your day view is open -- no meetings, to-dos, or notes yet."
        tts.say(summary)
        return ActionResult(intent="DAY_VIEW_SHOW")

    _DAY_VIEW_PHRASES = (
        "show my notes", "read my notes", "my notes",
        "show my to-do list", "show my todo list", "to-do list", "todo list",
        "what's on my list", "whats on my list",
        "open day view", "show day view", "show my day",
    )
    REGISTRY.register(Intent(name="NOTE_ADD", description="Capture a quick note", risk=Risk.LOW, priority=76, category="Daily", matcher=lambda t: notes.parse_note_text(t) is not None, handler=_handle_note_add))
    REGISTRY.register(Intent(name="TODO_ADD", description="Add an item to your to-do list", risk=Risk.LOW, priority=76, category="Daily", matcher=lambda t: notes.parse_todo_text(t) is not None, handler=_handle_todo_add))
    REGISTRY.register(Intent(name="TODO_DONE", description="Mark a to-do item complete", risk=Risk.LOW, priority=76, category="Daily", matcher=lambda t: notes.parse_complete_todo(t) is not None, handler=_handle_todo_done))
    REGISTRY.register(Intent(name="DAY_VIEW_SHOW", description="Open the Day View and list notes and to-dos", risk=Risk.LOW, priority=75, category="Daily", matcher=lambda t: any(p in t for p in _DAY_VIEW_PHRASES), handler=_handle_day_view))
    REGISTRY.register(Intent(name="MORNING_BRIEFING", description="Listen to morning briefing", risk=Risk.LOW, priority=60, category="Daily", matcher=["brief me", "morning briefing", "daily briefing"], handler=_handle_morning_briefing))
    REGISTRY.register(Intent(name="EVENING_RECAP", description="Listen to evening recap", risk=Risk.LOW, priority=60, category="Daily", matcher=["recap my day", "evening recap", "how was my day", "end of day", "end-of-day"], handler=_handle_evening_recap))
    REGISTRY.register(Intent(name="TOOK_BREAK", description="Tell Nikki you stepped away for a break", risk=Risk.LOW, priority=60, category="Daily", matcher=["took a break", "taking a break", "i stretched", "back from a break"], handler=_handle_took_break))
    REGISTRY.register(Intent(name="HOW_DO_YOU_FEEL", description="Ask Nikki how she's feeling", risk=Risk.LOW, priority=60, category="Companion", matcher=["how do you feel", "what's your mood", "how are you feeling", "how are you"], handler=_handle_how_do_you_feel))
    REGISTRY.register(Intent(name="AFFECTION_STATUS", description="Check how much Nikki likes you", risk=Risk.LOW, priority=60, category="Companion", matcher=["do you love me", "how much do you like me", "do you like me", "are we friends"], handler=_handle_affection))
    REGISTRY.register(Intent(name="RELATIONSHIP_STATUS", description="Relationship tier and nickname readout", risk=Risk.LOW, priority=60, category="Companion", matcher=["how close are we", "how is our relationship", "what level are we", "relationship status", "where do we stand"], handler=_handle_relationship))
    REGISTRY.register(Intent(name="PRAISE", description="Praise Nikki", risk=Risk.LOW, priority=60, category="Companion", matcher=["good job", "well done", "proud of you"], handler=_handle_praise))
    REGISTRY.register(Intent(name="HAPPY_BIRTHDAY", description="Wish Nikki happy birthday", risk=Risk.LOW, priority=60, category="Companion", matcher=["happy birthday"], handler=_handle_happy_birthday))
    REGISTRY.register(Intent(name="MEETING_JOIN", description="Join due Google Meet meeting", risk=Risk.LOW, priority=65, category="Companion", matcher=lambda t: "meeting" in t and ("join" in t or "create" in t), handler=_handle_meeting_join))
    REGISTRY.register(Intent(name="MEETING_COLLECT", description="Collect meeting details from browser", risk=Risk.LOW, priority=65, category="Companion", matcher=lambda t: "collect" in t and "meeting" in t, handler=_handle_meeting_collect))
    REGISTRY.register(Intent(name="JOKE", description="Tell a random joke", risk=Risk.LOW, priority=60, category="Companion", matcher=["joke"], handler=_handle_joke))

    def _ask_memory_conflict(state, memory, resolution) -> None:
        old_value = resolution.previous[0]
        older = next((f for f in memory.facts() if f.get("id") == resolution.conflict_id), None)
        old_predicate = older["predicate"] if older else resolution.predicate
        new_value = resolution.value
        if resolution.predicate == "note":
            new_value = memory_reconcile.shape("note", resolution.value).core or resolution.value
        cmd_mod._ask(
            state,
            threads.MEMORY_CONFLICT,
            f"Earlier you told me {_FACT_PHRASES.get(old_predicate, '{}').format(old_value)}. "
            f"Is it {new_value} now, or both?",
            {
                "fact_id": resolution.fact_id,
                "old_key": memory_reconcile.key_term(old_predicate, old_value),
                "new_key": memory_reconcile.key_term(resolution.predicate, resolution.value),
            },
        )

    def _handle_remember(state, text, **_kw):
        from nikki.core import permissions
        if not permissions.is_granted("personal_info"):
            tts.say("I don't have permission to record personal memory facts. You can grant access in the Nikki Hub.")
            return ActionResult(intent="remember_fact", ok=False)
        from nikki.core import redact
        kind = redact.sensitive_kind(text)
        if kind:
            tts.say(
                f"I won't save that, it looks like a {kind}. I never store passwords, PINs, "
                "one-time codes, or card or account numbers. A password manager is the safe place for those."
            )
            return ActionResult(intent="remember_fact", ok=False, detail="refused sensitive", is_action=False)
        t_l = text.lower()
        parsed = parse_remember_command(text)
        if parsed is None:
            tts.say("Remember what, exactly? Try \"remember that I like...\".")
            return ActionResult(intent="remember_fact")
        predicate, value = parsed
        memory = state.semantic_memory
        learn = getattr(memory, "learn", None)
        try:
            resolution = learn(predicate, value, said=text) if callable(learn) else None
            if resolution is None:
                memory.remember(predicate, value)
            told = text[t_l.find("remember that") + len("remember that") :]
            outcomes = [resolution]
            for fact_predicate, fact_value in extract_passive_facts(told):
                if callable(learn):
                    outcomes.append(learn(fact_predicate, fact_value))
                else:
                    memory.remember(fact_predicate, fact_value)
        except Exception:
            tts.say("I couldn't save that memory right now.")
            return ActionResult(intent="remember_fact", ok=False)
        ranked = sorted((r for r in outcomes if r is not None), key=lambda r: r.predicate == "note")
        resolution = next((r for r in ranked if r.outcome == "ambiguous"), None) or next(
            (r for r in ranked if r.outcome not in ("added", "duplicate", "blank", "kept_existing")), resolution
        )
        if resolution is not None and resolution.outcome == "blank":
            tts.say("Remember what, exactly? Try \"remember that I like...\".")
            return ActionResult(intent="remember_fact")
        if resolution is not None and resolution.outcome == "ambiguous":
            _ask_memory_conflict(state, memory, resolution)
        else:
            tts.say(_remember_reply(resolution))
        cmd_mod._action_done(state, "remember_fact", f"{predicate} {value}")
        return ActionResult(intent="remember_fact", detail=f"{predicate} {value}", is_action=False)

    def _handle_describe_memory(state, text, **_kw):
        tts.say(state.semantic_memory.describe())
        return ActionResult(intent="DESCRIBE_MEMORY")

    _FORGET_ALL_QUESTION = (
        "Permanently delete everything I've learned or logged about you? That's your facts, memories, habits, "
        "goals, learning, plans, past work and workflows, our conversations, my email and job application drafts, "
        "and old copies of all that. I'll keep your notes, reminders, meetings, profile, interview history and "
        "settings. This cannot be undone. Say yes to confirm or no to cancel."
    )

    def _left_behind(result: dict) -> str:
        failed = result.get("failed") or []
        note = (f" I couldn't clear these: {', '.join(failed)}. Close anything that has my data folder open, "
                "then ask me again.") if failed else ""
        if result.get("kept_task"):
            note += " I kept the task I'm working on now; ask me again once it's finished."
        if result.get("undated"):
            note += f" I can't tell which of your {' or '.join(result['undated'])} are from today, so I kept them."
        if result.get("old_backups"):
            note += " An older backup copy in my data folder may still contain it."
        return note

    def _handle_forget_all(state, text, approved_question=None, **_kw):
        if approved_question != _FORGET_ALL_QUESTION:
            return ActionResult(intent="FORGET_ALL_MEMORY", ok=False, speech="I haven't cleared any memories.")
        from nikki.mind import forgetting

        result: dict = {}
        forgetting.forget_all(state, result)
        tts.say(
            ("I cleared most of it." if result.get("failed") else
             "Done -- I've cleared everything I'd learned or logged: facts, memories, milestones, habits, goals, "
             "learning, plans, past work, our conversations and my drafts.")
            + _left_behind(result) + " Your notes, reminders, meetings, profile, interview history and "
            "settings are still there."
        )
        return ActionResult(intent="FORGET_ALL_MEMORY")

    _CANNOT_UNDO = " This cannot be undone. Say yes to confirm or no to cancel."
    _FORGET_THIS_QUESTION = (
        "Delete the most recent fact I saved about you? Only that one fact is removed. "
        "Say yes to confirm or no to cancel."
    )
    _FORGET_TODAY_QUESTION = (
        "Permanently delete everything from today: today's memories, facts, habits, goals, learning, plan, work "
        "and drafts, journal entries, daily summary, beliefs and suggestions, plus today's conversation and session "
        "log?" + _CANNOT_UNDO
    )
    _CLEAR_RELATIONSHIP_QUESTION = "Permanently delete all of our relationship milestones?" + _CANNOT_UNDO
    _CLEAR_HABITS_QUESTION = (
        "Permanently delete everything I've learned about your habits, including your app and activity history?"
        + _CANNOT_UNDO
    )

    def _not_deleted(intent_name: str) -> ActionResult:
        return ActionResult(intent=intent_name, ok=False, speech="I haven't deleted anything.")

    def _handle_forget_this(state, text, approved_question=None, **_kw):
        if approved_question != _FORGET_THIS_QUESTION:
            return _not_deleted("FORGET_THIS")
        removed = state.semantic_memory.forget_last()
        if removed:
            tts.say(f"Okay, forgetting that you {removed}.")
        else:
            tts.say("I don't have anything recent to forget.")
        return ActionResult(intent="FORGET_THIS")

    def _handle_forget_today(state, text, approved_question=None, **_kw):
        if approved_question != _FORGET_TODAY_QUESTION:
            return _not_deleted("FORGET_TODAY")
        from nikki.mind import forgetting

        result: dict = {}
        removed, logged = forgetting.forget_today(state, result)
        if removed:
            tts.say(f"Cleared {removed} thing{'s' if removed != 1 else ''} from today." + _left_behind(result))
        elif logged:
            tts.say("Cleared today's session log." + _left_behind(result))
        elif result.get("failed") or result.get("kept_task"):
            tts.say("I couldn't clear everything from today." + _left_behind(result))
        else:
            tts.say("There's nothing from today to clear.")
        return ActionResult(intent="FORGET_TODAY")

    def _handle_clear_relationship(state, text, approved_question=None, **_kw):
        if approved_question != _CLEAR_RELATIONSHIP_QUESTION:
            return _not_deleted("CLEAR_RELATIONSHIP")
        removed = state.relationship_memory.forget_all()
        if removed:
            tts.say("Cleared our relationship milestones.")
        else:
            tts.say("There's no relationship history to clear yet.")
        return ActionResult(intent="CLEAR_RELATIONSHIP")

    def _handle_clear_habits(state, text, approved_question=None, **_kw):
        if approved_question != _CLEAR_HABITS_QUESTION:
            return _not_deleted("CLEAR_HABITS")
        from nikki.mind import forgetting

        result: dict = {}
        forgetting.forget_habits(state, result)
        tts.say("Cleared everything I'd learned about your habits." + _left_behind(result))
        return ActionResult(intent="CLEAR_HABITS")

    def _handle_episodic_summary(state, text, **_kw):
        tts.say(state.episodic_memory.recent_summary(days=2.0))
        return ActionResult(intent="EPISODIC_SUMMARY")

    _FACT_PHRASES = {"prefers": "you prefer {}", "decision": "the decision was {}", "works_with": "you work with {}"}

    def _remember_reply(resolution) -> str:
        if resolution is None or resolution.outcome in ("added", "kept_existing"):
            return "Got it, I'll remember that."
        if resolution.outcome == "blank":
            return "Remember what, exactly? Try \"remember that I like...\"."
        if resolution.outcome == "duplicate":
            return "Got it, I already knew that."
        if resolution.outcome == "temporary":
            until = memory_reconcile.describe_when(resolution.expires_at)
            return f"Got it, {resolution.value} until {until}. After that I'll go back to what you usually use."
        if resolution.outcome == "retracted":
            return f"Got it, you no longer {resolution.value}. I'll keep the old one as history."
        value, earlier = resolution.value, resolution.previous
        if resolution.predicate == "note":
            value = memory_reconcile.shape("note", value).core or value
            earlier = tuple(memory_reconcile.shape("note", v).core or v for v in earlier)
        previous = ", ".join(earlier)
        if resolution.reason == "correction":
            return f"Got it, I've corrected {previous} to {value}."
        return f"Got it, {value} from now on. I'll keep {previous} as history."

    REGISTRY.register(Intent(name="REMEMBER_FACT", description="Explicitly store a fact about yourself",
                             risk=Risk.MEDIUM, priority=70, category="Memory",
                             matcher=command_stance.match_remember_fact, handler=_handle_remember))

    _RECALL_PREF_RE = re.compile(
        r"^(?:(?:so|and|nikki|hey nikki|ok|okay)[, ]+)*(?:"
        r"(?:which|what)\s+(?:(?P<cat>[a-z][\w -]{1,30}?)\s+)?(?:do|did|should|would)\s+i\s+"
        r"(?:usually\s+|normally\s+|currently\s+|generally\s+|really\s+)?"
        r"(?:prefer|like to use|use|want|go with|work with)"
        r"|what\s+(?:are\s+)?my\s+preferences"
        r"|what(?:'s| is| are)\s+my\s+(?P<fav>favou?rite\s+)?(?:preferred\s+|default\s+|usual\s+|go-to\s+)?"
        r"(?P<cat2>[a-z][\w -]{1,30}?)(?:\s+preferences?)?"
        r"|what\s+do\s+i\s+prefer"
        r")(?:\s+(?:for|in|on|with)\s+(?:the\s+)?(?P<proj>[\w.#+' -]{2,40}?)(?:\s+project)?)?"
        r"(?:\s+(?:now|these days|again|right now|today))?\s*[?.!]*$",
        re.IGNORECASE,
    )
    _EXPLAIN_PREF_RE = re.compile(
        r"^(?:(?:so|but|and|nikki|hey nikki|ok|okay)[, ]+)*why\s+(?:did|do|are|were|would|have)\s+you\s+"
        r"(?:chose|choose|choosing|chosen|pick|picked|picking|use|used|using|go with|going with|went with|gone with|"
        r"suggest|suggested|suggesting|recommend|recommended|recommending|open|opened|opening)\s+"
        r"(?P<term>[\w.#+' -]{2,40}?)(?:\s+(?:for|in|on|with)\s+(?:the\s+)?(?P<proj>[\w.#+' -]{2,40}?))?"
        r"(?:\s+(?:here|there|again|this time|now|instead))?\s*[?.!]*$"
        r"|^(?:which|what)\s+(?:of my\s+)?preferences?\s+(?:did|are|were|have)\s+you\s+"
        r"(?:use|used|using|apply|applied|applying|follow|followed|following)\b.*$",
        re.IGNORECASE,
    )
    _PRONOUN_TERMS = frozenset({"that", "this", "it", "them", "those", "these"})

    def _match_recall_preference(text: str) -> dict[str, Any] | None:
        m = _RECALL_PREF_RE.match(text.strip())
        if not m:
            return None
        word = (m.group("cat") or m.group("cat2") or "").strip()
        favorite = bool(m.group("fav"))
        if word and favorite:
            return {"cats": preferences.categories_for(word) or (memory_reconcile.norm(word),),
                    "proj": (m.group("proj") or "").strip()}
        cats = preferences.categories_for(word) if word else ()
        if word and not cats:
            return None
        return {"cats": cats, "proj": (m.group("proj") or "").strip()}

    def _match_explain_preference(text: str) -> dict[str, Any] | None:
        m = _EXPLAIN_PREF_RE.match(text.strip())
        if not m:
            return None
        return {"term": (m.groupdict().get("term") or "").strip(), "proj": (m.groupdict().get("proj") or "").strip()}

    def _handle_recall_preference(state, text, match_info=None, **_kw):
        info = _match_recall_preference(text) or match_info or {}
        memory = getattr(state, "semantic_memory", None)
        try:
            facts = memory.facts() if memory is not None else []
        except Exception:
            tts.say("I couldn't read your preferences right now.")
            return ActionResult(intent="RECALL_PREFERENCE", ok=False)
        found = preferences.answer(facts, info.get("cats") or (), info.get("proj") or "")
        if found.dispute is not None:
            fact_id, old_value, new_value = found.dispute
            cmd_mod._ask(
                state,
                threads.MEMORY_CONFLICT,
                found.text,
                {
                    "fact_id": fact_id,
                    "old_key": memory_reconcile.key_term("prefers", old_value),
                    "new_key": memory_reconcile.key_term("prefers", new_value),
                },
            )
        else:
            tts.say(found.text)
        return ActionResult(intent="RECALL_PREFERENCE", detail=found.text, is_action=False)

    def _handle_explain_preference(state, text, match_info=None, **_kw):
        info = _match_explain_preference(text) or match_info or {}
        term = info.get("term") or ""
        last = getattr(state, "last_preferences", None)
        if not term or term.lower() in _PRONOUN_TERMS:
            line = preferences.describe_applied(last) or "I didn't use any of your remembered preferences for that."
            tts.say(line)
            return ActionResult(intent="EXPLAIN_PREFERENCE", detail=line, is_action=False)
        memory = getattr(state, "semantic_memory", None)
        try:
            facts = memory.facts() if memory is not None else []
            history = memory.history() if callable(getattr(memory, "history", None)) else []
        except Exception:
            tts.say("I couldn't read your preferences right now.")
            return ActionResult(intent="EXPLAIN_PREFERENCE", ok=False)
        line = preferences.explain(term, facts, last=last, history=history) or (
            f"{term} didn't come from a preference you gave me. It was my default, or something in your request."
        )
        tts.say(line)
        return ActionResult(intent="EXPLAIN_PREFERENCE", detail=line, is_action=False)

    def _current_project(state, text: str) -> str:
        memory = getattr(state, "semantic_memory", None)
        known = set(preferences.project_names(state))
        try:
            known |= {f["scope"] for f in memory.facts() if f.get("scope")} if memory is not None else set()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.command_intents:2799", _nikki_exc)
        conv = getattr(state, "conversation", None)
        recent = conv.recent_user_text(8) if conv is not None and hasattr(conv, "recent_user_text") else []
        for said in reversed([t for t in recent if t.strip() != text.strip()]):
            name = preferences.detect_project(said, known)
            if name:
                shown = re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", said, re.I)
                return shown.group(0) if shown else name
        last = getattr(state, "last_preferences", None)
        return getattr(last, "project", "") or ""

    def _preference_reply(statement, resolution) -> str:
        core = statement.core
        if resolution.outcome == "temporary":
            until = memory_reconcile.describe_when(resolution.expires_at)
            if statement.predicate == "dislikes":
                return f"Okay, no {core} until {until}. After that I'll go back to your usual way."
            return f"Okay, {resolution.value} until {until}. After that I'll go back to your usual one."
        if resolution.outcome not in ("added", "kept_existing"):
            return _remember_reply(resolution)
        where = f" for {statement.project}" if statement.project else ""
        if statement.predicate == "dislikes":
            return f"Got it, I'll avoid {core}{where}."
        if core.lower().startswith("asking before "):
            return f"Got it, I'll always ask before {core[len('asking before '):]}."
        return f"Got it, {core}{where} from now on."

    def _handle_preference_statement(state, text, **_kw):
        from nikki.core import permissions

        statement = preferences.parse_statement(text)
        if statement is None:
            tts.say("Tell me the preference like: I prefer short explanations.")
            return ActionResult(intent="PREFERENCE_STATEMENT", ok=False)
        if statement.kind == "relax_approval":
            tts.say(
                "I'll keep asking before I act, because that's a safety setting rather than a preference. "
                "You can change it in the Hub under Tasks, Safety."
            )
            return ActionResult(intent="PREFERENCE_STATEMENT", detail="approval unchanged", is_action=False)
        if not permissions.is_granted("personal_info"):
            tts.say("I don't have permission to remember your preferences. You can grant access in the Nikki Hub.")
            return ActionResult(intent="PREFERENCE_STATEMENT", ok=False)
        memory = state.semantic_memory
        try:
            if statement.kind == "demote":
                ended = memory.end_latest_preference() if callable(getattr(memory, "end_latest_preference", None)) else None
                if not ended:
                    tts.say("I don't have a recent preference to limit to that task.")
                    return ActionResult(intent="PREFERENCE_STATEMENT", ok=False)
                value, restored = ended
                shown = memory_reconcile.shape("prefers", value).core or value
                line = f"Okay, {shown} was only for that task, so I've stopped using it."
                if restored:
                    back = ", ".join(memory_reconcile.shape("prefers", v).core or v for v in restored)
                    line += f" Back to {back}."
                tts.say(line)
                cmd_mod._action_done(state, "end_preference", value)
                return ActionResult(intent="PREFERENCE_STATEMENT", detail=f"ended {value}", is_action=False)
            if statement.kind == "retract":
                using = [
                    f for f in memory.facts()
                    if f["predicate"] in memory_reconcile.USE_FAMILY
                    and memory_reconcile.mentions(memory_reconcile.shape(f["predicate"], f["value"]).core, statement.core)
                ]
                if not using:
                    tts.say(f"I wasn't using {statement.core} as one of your preferences.")
                    return ActionResult(intent="PREFERENCE_STATEMENT", ok=False)
                memory.learn(statement.predicate, statement.value, said=text)
                tts.say(f"Okay, I'll stop using {statement.core}. I'll keep it as history.")
                cmd_mod._action_done(state, "retract_preference", statement.core)
                return ActionResult(intent="PREFERENCE_STATEMENT", detail=f"retracted {statement.core}", is_action=False)
            if statement.kind == "this_project":
                project = _current_project(state, text)
                if not project:
                    tts.say("Which project should that apply to? Say it like: for AccessHub, use MongoDB.")
                    return ActionResult(intent="PREFERENCE_STATEMENT", ok=False)
                statement = statement.with_project(project)
            resolution = memory.learn(statement.predicate, statement.value, said=text)
        except Exception:
            tts.say("I couldn't save that preference right now.")
            return ActionResult(intent="PREFERENCE_STATEMENT", ok=False)
        if resolution.outcome == "blank":
            tts.say("Tell me the preference like: I prefer short explanations.")
            return ActionResult(intent="PREFERENCE_STATEMENT", ok=False)
        if resolution.outcome == "ambiguous":
            _ask_memory_conflict(state, memory, resolution)
        else:
            tts.say(_preference_reply(statement, resolution))
        cmd_mod._action_done(state, "remember_preference", f"{statement.predicate} {statement.value}")
        return ActionResult(intent="PREFERENCE_STATEMENT", detail=f"{statement.predicate} {statement.value}", is_action=False)

    REGISTRY.register(Intent(name="PREFERENCE_STATEMENT", description="Tell Nikki a preference to follow", risk=Risk.MEDIUM, priority=74, category="Memory", matcher=lambda t: preferences.parse_statement(t) is not None, handler=_handle_preference_statement))
    REGISTRY.register(Intent(name="RECALL_PREFERENCE", description="Ask which option you prefer", risk=Risk.LOW, priority=68, category="Memory", matcher=_match_recall_preference, handler=_handle_recall_preference))
    REGISTRY.register(Intent(name="EXPLAIN_PREFERENCE", description="Ask why Nikki chose something", risk=Risk.LOW, priority=68, category="Memory", matcher=_match_explain_preference, handler=_handle_explain_preference))

    def _match_reference_repeat(text: str) -> dict[str, Any] | None:
        from nikki.ai import references

        kind = references.repeat_request(text)
        return None if kind is None else {"kind": kind}

    def _handle_reference_repeat(state, text, match_info=None, browser=None, **_kw):
        from nikki.ai import references

        info = match_info if isinstance(match_info, dict) else (_match_reference_repeat(text) or {})
        found = references.last_action(state, info.get("kind") or "")
        if found.status == references.RESOLVED:
            risk = str(found.metadata.get("risk") or "low")
            result = cmd_mod._repeat_action(state, found.value, risk, browser=browser)
            ok = bool(result is not None and getattr(result, "ok", False))
            return ActionResult(intent="REFERENCE_REPEAT", ok=ok, detail=found.value, is_action=False)
        if found.status == references.BLOCKED:
            line = (f'That was "{found.value}". I won\'t repeat that automatically. '
                    "Say it again in full if you want me to do it.")
        elif found.status == references.AMBIGUOUS:
            choices = list(found.candidates)
            question = f"Which one should I run again: {' or '.join(choices[:2]) if len(choices) <= 2 else ', '.join(choices[:-1]) + ', or ' + choices[-1]}?"
            risks = {r.text: r.risk for r in references.actions(state)}
            cmd_mod._ask(state, threads.REFERENCE_CHOICE, question,
                         {"kind": "action", "candidates": choices, "risks": {c: risks.get(c, "medium") for c in choices}})
            return ActionResult(intent="REFERENCE_REPEAT", ok=True, detail="asked which", is_action=False)
        elif found.status == references.EXPIRED and found.candidates:
            line = (f'The last thing I did was a while ago: "{found.candidates[-1]}". '
                    "Say it again in full if you still want it.")
        else:
            line = "I haven't done anything in this conversation that I can repeat."
        tts.say(line)
        return ActionResult(intent="REFERENCE_REPEAT", ok=False, detail=line, is_action=False)

    def _continue_special(state, store, task_id, intent):
        ws = work_state.load(store, task_id)
        if ws is None:
            return None
        if ws.is_work:
            ok, line = work_state.resume_work(store, task_id)
            if ok:
                line += work_state.preference_note(state, ws)
            tts.say(line)
            return ActionResult(intent=intent, ok=ok, detail=task_id, is_action=False)
        if ws.needs_confirmation:
            cmd_mod._ask(state, threads.REFERENCE_CHOICE, work_state.confirm_question(ws), {
                "kind": "task", "candidates": [ws.title], "task_ids": {ws.title: task_id}, "expired": True,
                "confirm": True})
            return ActionResult(intent=intent, ok=True, detail="asked to confirm", is_action=False)
        return None

    def _ask_which_task(state, tasks, intent):
        goals = [t.goal for t in tasks]
        question = "Which task should I continue: " + (
            " or ".join(goals) if len(goals) == 2 else ", ".join(goals[:-1]) + ", or " + goals[-1]) + "?"
        cmd_mod._ask(state, threads.REFERENCE_CHOICE, question,
                     {"kind": "task", "candidates": goals, "task_ids": {t.goal: t.task_id for t in tasks}})
        return ActionResult(intent=intent, ok=True, detail="asked which", is_action=False)

    def _handle_reference_continue(state, text, match_info=None, **_kw):
        from nikki.agent import control
        from nikki.ai import references

        info = match_info if isinstance(match_info, dict) else (references.continue_request(text) or {})
        runner = control.active_runner()
        if runner is not None and not info.get("project") and not info.get("when"):
            ok, line = control.resume()
            if not ok and "isn't paused" in line:
                line = f"I'm still working on '{runner.goal}'."
            tts.say(line)
            return ActionResult(intent="REFERENCE_CONTINUE_TASK", ok=ok, detail=line, is_action=ok)
        try:
            store = control._runner().store
        except Exception:
            store = None
        if store is None:
            tts.say("I couldn't read your task history right now.")
            return ActionResult(intent="REFERENCE_CONTINUE_TASK", ok=False)
        status, tasks = references.unfinished_tasks(store, {**info, "session": work_state.session_of(state)})
        if status == references.RESOLVED:
            task = tasks[0]
            special = _continue_special(state, store, task.task_id, "REFERENCE_CONTINUE_TASK")
            if special is not None:
                return special
            ok, line = control.resume_task(task.task_id, state)
            if ok and task.last_step:
                line += f" The last step I finished was: {task.last_step}."
            tts.say(line)
            return ActionResult(intent="REFERENCE_CONTINUE_TASK", ok=ok, detail=task.task_id, is_action=ok)
        if status == references.AMBIGUOUS:
            goals = [t.goal for t in tasks]
            question = "Which task should I continue: " + (
                " or ".join(goals) if len(goals) == 2 else ", ".join(goals[:-1]) + ", or " + goals[-1]) + "?"
            cmd_mod._ask(state, threads.REFERENCE_CHOICE, question,
                         {"kind": "task", "candidates": goals, "task_ids": {t.goal: t.task_id for t in tasks}})
            return ActionResult(intent="REFERENCE_CONTINUE_TASK", ok=True, detail="asked which", is_action=False)
        if status == references.EXPIRED:
            old = tasks[0]
            line = (f"The last unfinished task, '{old.goal}', is from {memory_reconcile.describe_day(old.updated_at)}. "
                    "That's too old to pick up safely, so start it again if you still need it.")
        elif status == references.UNAVAILABLE:
            line = "I couldn't read your task history right now."
        else:
            scope = f" for {info['project']}" if info.get("project") else ""
            when = f" from {info['when']}" if info.get("when") else ""
            line = f"There's no unfinished task{scope}{when} to continue."
        tts.say(line)
        return ActionResult(intent="REFERENCE_CONTINUE_TASK", ok=False, detail=line, is_action=False)

    def _match_reference_continue(text: str) -> dict[str, Any] | None:
        from nikki.ai import references

        return references.continue_request(text)

    REGISTRY.register(Intent(name="REFERENCE_REPEAT", description="Run the previous command again", risk=Risk.LOW, priority=80, category="Memory", matcher=_match_reference_repeat, handler=_handle_reference_repeat))
    REGISTRY.register(Intent(name="REFERENCE_CONTINUE_TASK", description="Continue an unfinished task", risk=Risk.LOW, priority=98, category="Memory", matcher=_match_reference_continue, handler=_handle_reference_continue))

    def _say_work(line, intent, ok=True, detail=""):
        tts.say(line)
        return ActionResult(intent=intent, ok=ok, detail=detail or line, is_action=False)

    def _store_or_say(state, intent):
        store = work_state.store_for(state)
        if store is None:
            tts.say("I couldn't read your task history right now.")
        return store

    def _names(items):
        titles = [w.title for w in items[:3]]
        return " or ".join(titles) if len(titles) <= 2 else ", ".join(titles[:-1]) + ", or " + titles[-1]

    def _handle_work_start(state, text, match_info=None, **_kw):
        info = match_info if isinstance(match_info, dict) else (work_state.parse_start(text) or {})
        store = _store_or_say(state, "WORK_START")
        if store is None or not info.get("title"):
            return ActionResult(intent="WORK_START", ok=False)
        project = work_state.project_of(state, text)
        try:
            ws, created = work_state.start_work(store, info["title"], info.get("steps") or (), project=project,
                                                session_id=work_state.session_of(state), description=text)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.command_intents:3036", _nikki_exc)
            return _say_work("I couldn't save that task right now.", "WORK_START", ok=False)
        if not created:
            return _say_work("We already have that one open. Picking up " + work_state.describe(ws, brief=True),
                             "WORK_START", detail=ws.task_id)
        where = f" for {project}" if project and project.lower() not in ws.title.lower() else ""
        line = f"Okay, I'm keeping track of '{ws.title}'{where}."
        if ws.steps:
            line += f" {len(ws.steps)} steps; first up: {ws.next_step}. Tell me as each one is done."
        else:
            line += " Tell me the steps, or what's done as you go."
        return _say_work(line, "WORK_START", detail=ws.task_id)

    def _work_step_done(state, step_text, *, quiet_if_none=False, failed=False, why=""):
        intent = "WORK_PROGRESS"
        store = work_state.store_for(state)
        if store is None:
            return None if quiet_if_none else _say_work("I couldn't read your task history right now.", intent, ok=False)
        pool = [w for w in work_state.candidates(store, only_work=True, session_id=work_state.session_of(state))
                if w.status not in ("completed", "cancelled")]
        hits = [(w, work_state.find_step(w, step_text)) for w in pool]
        hits = [(w, st) for w, st in hits if st is not None]
        if len(hits) > 1:
            return _say_work(f"That step is in more than one task: {_names([w for w, _ in hits])}. "
                             "Say which task it belongs to.", intent, ok=False)
        if not hits:
            if quiet_if_none or not pool:
                if quiet_if_none:
                    return None
                return _say_work("I'm not keeping track of any work right now. Say 'I'm working on' and the task, "
                                 "and I'll follow along.", intent, ok=False)
            if len(pool) > 1:
                return _say_work(f"Which task was that for: {_names(pool)}?", intent, ok=False)
            ws = work_state.add_steps(store, pool[0], [step_text])
        else:
            ws = hits[0][0]
        try:
            ws = work_state.to_running(store, ws, "you reported progress")
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.command_intents:3074", _nikki_exc)
        if failed:
            step = work_state.fail_step(store, ws, step_text, why)
            if step is None:
                return _say_work("I couldn't find that step.", intent, ok=False)
            return _say_work(f"Noted: {step.brief} failed. We'll start from there when we continue.", intent,
                             detail=ws.task_id)
        before = work_state.find_step(ws, step_text)
        already = before is not None and before.status == work_state.STEP_DONE
        step = work_state.complete_step(store, ws, step_text, evidence="user")
        if step is None:
            return _say_work("I couldn't find that step.", intent, ok=False)
        if already:
            return _say_work(f"I already have {step.brief} as done.", intent, detail=ws.task_id)
        nxt = ws.next_step
        tail = f" Next: {nxt}." if nxt else f" That was the last step I know of for '{ws.title}'."
        cmd_mod._action_done(state, "work_step_done", step.brief)
        return _say_work(f"Got it, {step.brief} is done.{tail}", intent, detail=ws.task_id)

    def _handle_work_progress(state, text, match_info=None, **_kw):
        info = match_info if isinstance(match_info, dict) else (work_state.parse_progress(text) or {})
        if info.get("kind") == "task_done":
            store = _store_or_say(state, "WORK_PROGRESS")
            if store is None:
                return ActionResult(intent="WORK_PROGRESS", ok=False)
            pool = work_state.candidates(store, query=info.get("task") or "", only_work=True,
                                         session_id=work_state.session_of(state))
            if not pool:
                return _say_work("I don't have an open task by that name.", "WORK_PROGRESS", ok=False)
            if len(pool) > 1:
                return _say_work(f"Which one is finished: {_names(pool)}?", "WORK_PROGRESS", ok=False)
            pending = [st.brief for st in pool[0].pending]
            try:
                ws = work_state.complete_task(store, pool[0], evidence="user")
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("automation.command_intents:3109", _nikki_exc)
                return _say_work("I couldn't mark that finished right now.", "WORK_PROGRESS", ok=False)
            tail = f" These steps were never confirmed, so I left them unchecked: {', '.join(pending)}." if pending else ""
            cmd_mod._action_done(state, "work_done", ws.title)
            return _say_work(f"Marked '{ws.title}' as finished.{tail}", "WORK_PROGRESS", detail=ws.task_id)
        if not info.get("step"):
            return _say_work("Which step do you mean?", "WORK_PROGRESS", ok=False)
        return _work_step_done(state, info["step"], failed=info.get("kind") == "failed", why=info.get("why") or "")

    def _handle_work_pause(state, text, match_info=None, **_kw):
        info = match_info if isinstance(match_info, dict) else (work_state.parse_pause(text) or {})
        store = _store_or_say(state, "WORK_PAUSE")
        if store is None:
            return ActionResult(intent="WORK_PAUSE", ok=False)
        pool = [w for w in work_state.candidates(store, query=info.get("what") or "", only_work=True,
                                                 session_id=work_state.session_of(state))
                if w.status not in ("paused",)]
        if not pool:
            return _say_work("There's no work in progress to pause.", "WORK_PAUSE", ok=False)
        if len(pool) > 1:
            return _say_work(f"Which one should I pause: {_names(pool)}?", "WORK_PAUSE", ok=False)
        ws = pool[0]
        if info.get("step"):
            work_state.set_active_step(store, ws, info["step"])
        try:
            ws = work_state.pause(store, ws)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.command_intents:3135", _nikki_exc)
            return _say_work("I couldn't pause that right now.", "WORK_PAUSE", ok=False)
        nxt = f" Next time we start with {ws.next_step}." if ws.next_step else ""
        return _say_work(f"Paused '{ws.title}'.{nxt}", "WORK_PAUSE", detail=ws.task_id)

    def _handle_work_cancel(state, text, match_info=None, **_kw):
        from nikki.agent import control

        info = match_info if isinstance(match_info, dict) else (work_state.parse_cancel(text) or {})
        store = _store_or_say(state, "WORK_CANCEL")
        if store is None:
            return ActionResult(intent="WORK_CANCEL", ok=False)
        pool = work_state.candidates(store, query=info.get("what") or "")
        if not pool:
            return _say_work(f"I don't have an open task called {info.get('what') or 'that'}.", "WORK_CANCEL", ok=False)
        if len(pool) > 1:
            return _say_work(f"Which one should I drop: {_names(pool)}?", "WORK_CANCEL", ok=False)
        ws = pool[0]
        runner = control.active_runner()
        if runner is not None and getattr(runner, "task_id", "") == ws.task_id:
            control.stop(state)
            return _say_work(f"Stopping '{ws.title}'.", "WORK_CANCEL", detail=ws.task_id)
        try:
            work_state.cancel(store, ws)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.command_intents:3159", _nikki_exc)
            return _say_work("I couldn't cancel that right now.", "WORK_CANCEL", ok=False)
        return _say_work(f"Dropped '{ws.title}'. I've kept its history.", "WORK_CANCEL", detail=ws.task_id)

    def _handle_work_status(state, text, match_info=None, **_kw):
        info = match_info if isinstance(match_info, dict) else (work_state.parse_status(text) or {})
        store = _store_or_say(state, "WORK_STATUS")
        if store is None:
            return ActionResult(intent="WORK_STATUS", ok=False)
        mode, scope, topic = info.get("mode") or "where", info.get("scope") or "", info.get("topic") or ""
        project = work_state.project_of(state, scope) if scope else ""
        query = topic if mode == "happened" else ("" if project else scope)
        pool = work_state.candidates(store, query=query, project=project, session_id=work_state.session_of(state))
        if mode == "happened" and not pool:
            try:
                rows = store.list_tasks(limit=20)
            except Exception:
                rows = []
            done = [work_state.from_row(store, r) for r in rows]
            words = set(work_state._norm(topic).split()) - work_state._FILLER
            done = [w for w in done if words and work_state.overlap(words, set(work_state._norm(w.title).split()))]
            if done:
                return _say_work(work_state.describe(done[0]), "WORK_STATUS", detail=done[0].task_id)
        if not pool:
            scope_txt = f" for {project or scope}" if (project or scope) else ""
            return _say_work(f"You don't have any unfinished work with me{scope_txt}.", "WORK_STATUS")
        if mode == "list" or (len(pool) > 1 and mode != "happened"):
            line = work_state.describe_many(pool)
            if mode == "where" and len(pool) > 1:
                line += " Which one should we pick up?"
                refs = [_task_ref_for(w) for w in pool[:3]]
                cmd_mod._ask(state, threads.REFERENCE_CHOICE, line,
                             {"kind": "task", "candidates": [r.goal for r in refs], "task_ids": {r.goal: r.task_id for r in refs}})
                return ActionResult(intent="WORK_STATUS", ok=True, detail="asked which", is_action=False)
            return _say_work(line, "WORK_STATUS")
        return _say_work(work_state.describe(pool[0]), "WORK_STATUS", detail=pool[0].task_id)

    def _task_ref_for(ws):
        from nikki.ai import references

        return references.TaskRef(task_id=ws.task_id, goal=ws.title, status=ws.status, updated_at=ws.last_activity)

    def _handle_work_continue(state, text, match_info=None, **_kw):
        from nikki.agent import control
        from nikki.ai import references
        from nikki.mind import recall

        info = match_info if isinstance(match_info, dict) else (work_state.parse_continue(text) or {})
        runner = control.active_runner()
        if runner is not None and not info.get("when"):
            ok, line = control.resume()
            if not ok and "isn't paused" in line:
                line = f"I'm still working on '{runner.goal}'."
            return _say_work(line, "WORK_CONTINUE", ok=ok)
        store = _store_or_say(state, "WORK_CONTINUE")
        if store is None:
            return ActionResult(intent="WORK_CONTINUE", ok=False)
        status, found = references.unfinished_tasks(store, {"when": info.get("when") or "",
                                                            "session": work_state.session_of(state)})
        if info.get("failed") and found:
            def _has_failure(t):
                ws = work_state.load(store, t.task_id)
                return t.status == "failed" or (ws is not None and bool(ws.failed))

            found = [t for t in found if _has_failure(t)] or found
            status = references.RESOLVED if len(found) == 1 else status
        if status == references.RESOLVED or (status == references.AMBIGUOUS and len(found) == 1):
            task = found[0]
            special = _continue_special(state, store, task.task_id, "WORK_CONTINUE")
            if special is not None:
                return special
            ws = work_state.load(store, task.task_id)
            ok, line = control.resume_task(task.task_id, state)
            if ok and ws is not None and ws.last_success:
                line += f" The last confirmed step was {ws.last_success}."
            return _say_work(line, "WORK_CONTINUE", ok=ok, detail=task.task_id)
        if status == references.AMBIGUOUS:
            return _ask_which_task(state, found, "WORK_CONTINUE")
        if status == references.EXPIRED and found:
            old = found[0]
            return _say_work(f"The last unfinished task, '{old.goal}', is from {memory_reconcile.describe_day(old.updated_at)}. "
                             "That's too old to pick up safely, so start it again if you still need it.", "WORK_CONTINUE", ok=False)
        if status == references.UNAVAILABLE:
            return _say_work("I couldn't read your task history right now.", "WORK_CONTINUE", ok=False)
        now = time.time()
        line = recall.describe_continuation(recall.continue_from(state, now), datetime.fromtimestamp(now).date())
        return _say_work(line, "WORK_CONTINUE", ok=False)

    def _work_matcher(parse, exclude_bare=False):
        def match(text):
            found = parse(text)
            if not found or (exclude_bare and found.get("bare")):
                return None
            return found
        return match

    REGISTRY.register(Intent(name="WORK_START", description="Start keeping track of a piece of work", risk=Risk.LOW, priority=58, category="Memory", matcher=_work_matcher(work_state.parse_start), handler=_handle_work_start))
    REGISTRY.register(Intent(name="WORK_PROGRESS", description="Record a finished or failed step of your work", risk=Risk.LOW, priority=77, category="Memory", matcher=_work_matcher(work_state.parse_progress), handler=_handle_work_progress))
    REGISTRY.register(Intent(name="WORK_PAUSE", description="Pause the work you're doing", risk=Risk.LOW, priority=74, category="Memory", matcher=_work_matcher(work_state.parse_pause), handler=_handle_work_pause))
    REGISTRY.register(Intent(name="WORK_CANCEL", description="Drop a piece of work you're tracking", risk=Risk.LOW, priority=74, category="Memory", matcher=_work_matcher(work_state.parse_cancel), handler=_handle_work_cancel))
    REGISTRY.register(Intent(name="WORK_STATUS", description="Where you were, what's done and what's left", risk=Risk.LOW, priority=72, category="Memory", matcher=_work_matcher(work_state.parse_status), handler=_handle_work_status))
    REGISTRY.register(Intent(name="WORK_CONTINUE", description="Continue where you stopped", risk=Risk.LOW, priority=97, category="Memory", matcher=_work_matcher(work_state.parse_continue, exclude_bare=True), handler=_handle_work_continue))
    def _handle_what_did_i_do(state, text, **_kw):
        from datetime import timedelta

        from nikki.ai import context as context_module
        from nikki.mind import day_recap

        now = time.time()
        today = datetime.fromtimestamp(now).date()
        day = today - timedelta(days=1) if "yesterday" in (text or "").lower() else today
        facts = day_recap.gather(state, day, now)
        line = day_recap.describe(facts, today)
        if day == today and not facts.app_minutes and not context_module.app_awareness_enabled():
            line += " Turn on app awareness and I can tell you how your day is going."
        tts.say(line)
        return ActionResult(intent="WHAT_DID_I_DO")

    def _handle_what_am_i_doing(state, text, **_kw):
        from nikki.ai import context as context_module
        from nikki.mind import situation

        journal = getattr(state, "journal", None)
        if journal is None or not context_module.activity_insights_enabled():
            tts.say("I only look at what you're working on if you turn on app awareness and the daily activity summary in Setup.")
            return ActionResult(intent="WHAT_AM_I_DOING")
        availability = getattr(state, "availability", None)
        current = situation.assess(
            journal.since(7200.0), time.time(),
            away=bool(availability and availability.away), idle=bool(availability and availability.idle),
            beliefs=getattr(state, "beliefs", None),
        )
        tts.say(situation.describe(current))
        return ActionResult(intent="WHAT_AM_I_DOING")

    def _topic(match_info: dict) -> str:
        return re.sub(r"[^\w' -]+", "", (match_info.get("topic") or "")).strip()[:60]

    def _handle_continue(state, text, **_kw):
        from nikki.mind import recall

        now = time.time()
        found = recall.continue_from(state, now, work_store=work_state.store_for(state))
        tts.say(recall.describe_continuation(found, datetime.fromtimestamp(now).date()))
        bus = getattr(state, "bus", None)
        if bus is not None:
            bus.publish("open_day_view")
        return ActionResult(intent="CONTINUE_FROM_YESTERDAY")

    def _match_recall_about(text):
        from nikki.mind.recall import topic_request

        return topic_request(text)

    def _handle_recall_about(state, text, match_info=None, **_kw):
        from nikki.mind import recall

        info = match_info or _match_recall_about(text) or {}
        topic = info.get("topic", "")[:512]
        if info.get("last_task"):
            store = work_state.store_for(state)
            try:
                rows = store.list_tasks(limit=50) if store else []
            except Exception:
                rows = []
            for row in rows:
                if re.search(r"\bimplement(?:ation|ing|ed)?\b", row.get("user_request") or "", re.I):
                    tts.say(work_state.describe(work_state.from_row(store, row)))
                    return ActionResult(intent="RECALL_ABOUT")
        found = recall.recall(state, info.get("query", topic), limit=20) if topic else []
        tts.say(recall.describe_recollections(topic, found) if topic else "About what?")
        return ActionResult(intent="RECALL_ABOUT")

    def _handle_correct_last(state, text, match_info=None, **_kw):
        said = re.search(r"(?:it's|it is|i meant|wrong|correction)[,:]?\s+(?:it's |it is |i meant )?(?P<v>.+)$", text, re.I)
        value = re.sub(r"[^\w' .,-]+", "", said.group("v") if said else "").strip(" .")[:80]
        memory = state.semantic_memory
        stated = extract_passive_facts(value) if value else []
        parsed = parse_remember_command(f"remember that {value}") if value else None
        if not stated and parsed is not None:
            if parsed[0] != "note" or memory_reconcile.shape("note", parsed[1]).slot:
                stated = [parsed]
        if stated and callable(getattr(memory, "correct", None)):
            fact_predicate, fact_value = stated[0]
            try:
                resolution = memory.correct(fact_predicate, fact_value, said=text)
            except Exception:
                tts.say("I couldn't save that memory correction right now.")
                return ActionResult(intent="CORRECT_LAST_FACT", ok=False)
            label = fact_predicate.replace("_", " ")
            if resolution.previous:
                tts.say(f"Fixed. I had {label} {resolution.previous[0]}; now it's {resolution.value}.")
            else:
                tts.say(f"I didn't have that before, so I've noted it: {label} {resolution.value}.")
            return ActionResult(intent="CORRECT_LAST_FACT")
        try:
            fixed = memory.correct_last(value) if value else None
        except Exception:
            tts.say("I couldn't save that memory correction right now.")
            return ActionResult(intent="CORRECT_LAST_FACT", ok=False)
        if fixed is None:
            tts.say("I don't have anything recent to correct.")
        else:
            tts.say(f"Fixed. I had {fixed[0].replace('_', ' ')} {fixed[1]}; now it's {value}.")
        return ActionResult(intent="CORRECT_LAST_FACT")

    def _forget_about_question(text, info):
        topic = _topic(info or {})
        if not topic:
            return None
        return (f"Permanently delete every fact, memory and guess I have about {topic}, and the conversations, "
                "logs, drafts, workflows and past work that mention it?" + _CANNOT_UNDO)

    def _handle_forget_about(state, text, match_info=None, approved_question=None, **_kw):
        from nikki.mind import forgetting

        topic = _topic(match_info or {})
        if not topic:
            tts.say("Forget what, exactly?")
            return ActionResult(intent="FORGET_ABOUT")
        if approved_question != _forget_about_question(text, match_info):
            return _not_deleted("FORGET_ABOUT")
        from nikki.core import audit as audit_mod

        result: dict = {}
        counts, residue = forgetting.forget_topic(state, topic, result)
        kept = forgetting.kept_mentions(topic)
        note = f" Your {' and '.join(kept)} still mention it; those are yours to edit." if kept else ""
        total = sum(counts.values())
        cleared = sum(residue.values())
        unfinished = bool(result.get("failed") or result.get("kept_task"))
        if total or cleared or unfinished:
            note += _left_behind(result)
        if total:
            tts.say(
                f"Done. I forgot {counts['facts']} fact{'s' if counts['facts'] != 1 else ''}, "
                f"{counts['memories']} memor{'ies' if counts['memories'] != 1 else 'y'} and "
                f"{counts['guesses']} guess{'es' if counts['guesses'] != 1 else ''} about that, "
                "and cleared it from my logs, transcripts and search index." + note
            )
        elif cleared:
            tts.say("I had no saved memory about that, but I cleared it from my other records." + note)
        elif unfinished:
            tts.say("I couldn't clear everything about that." + note)
        else:
            tts.say("I didn't have anything stored about that." + note)
        return ActionResult(intent="FORGET_ABOUT", data={"audit_text": f"forget about {audit_mod.FORGOTTEN}"})

    REGISTRY.register(Intent(name="CONTINUE_FROM_YESTERDAY", description="Pick up where you left off", risk=Risk.LOW, priority=66, category="Memory", matcher=["continue from yesterday", "continue the work from yesterday", "continue where i left off", "pick up where i left off", "pick up where we left off", "where did i leave off", "where was i"], handler=_handle_continue))
    REGISTRY.register(Intent(name="RECALL_ABOUT", description="Say what Nikki remembers about a topic", risk=Risk.LOW, priority=67, category="Memory", matcher=_match_recall_about, handler=_handle_recall_about))
    REGISTRY.register(Intent(name="CORRECT_LAST_FACT", description="Correct the last thing I remembered", risk=Risk.MEDIUM, priority=72, category="Memory", matcher=re.compile(r"^(?:no,? )?(?:that's wrong|that is wrong|correction)[,:]? (?:it's |it is |i meant )?(?P<value>.+)$"), handler=_handle_correct_last))
    REGISTRY.register(Intent(
        name="FORGET_ABOUT", description="Forget everything about a topic", risk=Risk.MEDIUM, priority=71,
        category="Memory", explicit_confirmation=True, confirm_prompt=_forget_about_question,
        matcher=command_stance.guarded(
            re.compile(r"\bforget (?:everything|all|what you know) about (?P<topic>(?!me\b|myself\b)[\w' -]+)"),
            tail_words=frozenset(),
        ),
        handler=_handle_forget_about,
    ))
    REGISTRY.register(Intent(name="WHAT_AM_I_DOING", description="Say what Nikki can see and guess about your work", risk=Risk.LOW, priority=66, category="Memory", matcher=["what do you think i'm working on", "what am i doing right now", "what am i doing", "what am i up to"], handler=_handle_what_am_i_doing))
    REGISTRY.register(Intent(name="WHAT_DID_I_DO", description="Summarise today's activity", risk=Risk.LOW, priority=65, category="Memory", matcher=["what did i do today", "what have i done today", "what have i been doing", "how has my day been", "what did i do yesterday", "what did we do today", "what have we done today", "what did we do yesterday", "what did i work on", "what did we work on", "summarize my day", "summarise my day", "time on each project", "how much time did i spend", "how long did i work"], handler=_handle_what_did_i_do))
    REGISTRY.register(Intent(name="DESCRIBE_MEMORY", description="What Nikki knows about you", risk=Risk.LOW, priority=65, category="Memory", matcher=["what do you remember about me", "what do you know about me"], handler=_handle_describe_memory))
    REGISTRY.register(Intent(
        name="FORGET_ALL_MEMORY", description="Clear all stored memories and logs", risk=Risk.HIGH,
        priority=85, category="Memory", explicit_confirmation=True,
        matcher=command_stance.guarded(
            ["clear all nikki memory", "clear all memory", "forget what you know about me", "forget everything about me",
             "forget everything"],
            tail_words=command_stance.TAIL_FILLERS,
        ),
        confirm_prompt=lambda text, info: _FORGET_ALL_QUESTION, handler=_handle_forget_all,
    ))
    for name, description, phrases, tail_words, question, handler in (
        ("FORGET_THIS", "Forget the last remembered fact", ["forget this"],
         command_stance.TAIL_FILLERS | {"fact", "one", "memory", "last"}, _FORGET_THIS_QUESTION, _handle_forget_this),
        ("FORGET_TODAY", "Clear today's episodic memory and journal", ["forget today"],
         command_stance.TAIL_FILLERS | {"memories", "memory", "conversation", "conversations", "log", "logs",
                                        "session", "sessions", "stuff", "things", "data", "chat", "chats",
                                        "history", "journal", "entries", "events", "from"},
         _FORGET_TODAY_QUESTION, _handle_forget_today),
        ("CLEAR_RELATIONSHIP", "Clear relationship milestone history", ["clear relationship history"],
         command_stance.TAIL_FILLERS, _CLEAR_RELATIONSHIP_QUESTION, _handle_clear_relationship),
        ("CLEAR_HABITS", "Clear learned habits and event history", ["clear habit history"],
         command_stance.TAIL_FILLERS, _CLEAR_HABITS_QUESTION, _handle_clear_habits),
    ):
        REGISTRY.register(Intent(
            name=name, description=description, risk=Risk.MEDIUM, priority=70, category="Memory",
            explicit_confirmation=True, confirm_prompt=lambda text, info, q=question: q,
            matcher=command_stance.guarded(phrases, tail_words=tail_words), handler=handler,
        ))
    REGISTRY.register(Intent(name="EPISODIC_SUMMARY", description="Summary of recent past activities", risk=Risk.LOW, priority=60, category="Memory", matcher=["what have we done", "what did we do", "what have we been up to"], handler=_handle_episodic_summary))

    def _handle_focus_mode(state, text, **_kw):
        duration = reminders.parse_duration(text)
        if duration is None:
            tts.say("Say it like 'focus mode for 30 minutes'.")
            return ActionResult(intent="focus_mode")
        state.muted = True
        state.focus_until = datetime.now() + duration
        minutes = int(duration.total_seconds() / 60)
        tts.say(f"Focus mode on for {minutes} minutes. I'll stay quiet until then -- call my name to end it early.")
        cmd_mod._action_done(state, "focus_mode", f"{minutes} minutes")
        return ActionResult(intent="focus_mode", detail=f"{minutes} minutes", is_action=False)

    def _handle_guard_on(state, text, **_kw):
        if not presence.enabled():
            tts.say("Guard mode needs the presence camera scan turned on first -- set NIKKI_PRESENCE_SCAN=true in your .env and restart me.")
            return ActionResult(intent="guard_mode")
        state.guard_mode = True
        tts.say("Guard mode on, I'll keep an eye on things.")
        cmd_mod._action_done(state, "guard_mode", "on")
        return ActionResult(intent="guard_mode", detail="on", is_action=False)

    def _handle_guard_off(state, text, **_kw):
        state.guard_mode = False
        tts.say("Guard mode off.")
        cmd_mod._action_done(state, "guard_mode", "off")
        return ActionResult(intent="guard_mode", detail="off", is_action=False)

    def _handle_guard_log(state, text, **_kw):
        alerts = guard.recent_alerts()
        if not alerts:
            tts.say("No one's been spotted.")
        else:
            last = datetime.fromisoformat(alerts[-1]).strftime("%I:%M %p")
            tts.say(f"{len(alerts)} alert{'s' if len(alerts) != 1 else ''} logged, most recently at {last}.")
        return ActionResult(intent="GUARD_LOG")

    def _handle_hand_play(state, text, **_kw):
        cmd_mod._handle_hand_play(text.lower(), state)
        return ActionResult(intent="HAND_PLAY")

    def _gesture_off_hint(text):
        """A short command for a gesture feature while gesture control is off
        gets told why nothing happened; a longer sentence that merely
        contains the word ("the precision of this model") falls through."""
        if len(text.split()) > 5:
            return None
        tts.say("Gesture control isn't on right now. Say 'turn on gesture control' first.")
        return ActionResult(intent="GESTURE_OFF_HINT", ok=False)

    def _handle_gesture_recenter(state, text, **_kw):
        if not cmd_mod._gesture_control_running(state):
            return _gesture_off_hint(text)
        state.gestures.recenter()
        tts.say("Recentered. Wherever you're facing now is the middle.")
        return ActionResult(intent="GESTURE_RECENTER")

    def _handle_gesture_precision(state, text, **_kw):
        if not cmd_mod._gesture_control_running(state):
            return _gesture_off_hint(text)
        t_l = text.lower()
        precise = not any(word in t_l for word in ("off", "stop", "normal"))
        state.gestures.set_precision(precise)
        tts.say("Precision mode on, the cursor's slower now." if precise else "Precision mode off.")
        return ActionResult(intent="GESTURE_PRECISION")

    def _handle_gesture_control(state, text, **_kw):
        t_l = text.lower()
        if "dwell" in t_l:
            on = "on" in t_l or "enable" in t_l or "start" in t_l
            if hasattr(state, "gestures"):
                state.gestures.aircursor_settings.dwell_click_enabled = on
            tts.say("Dwell click enabled." if on else "Dwell click disabled.")
            return ActionResult(intent="GESTURE_DWELL", detail="on" if on else "off")
        if "stop" in t_l or "off" in t_l or "pause" in t_l:
            state.gestures.stop()
            tts.say("AirCursor gesture control off.")
            cmd_mod._action_done(state, "gesture_control", "off")
            return ActionResult(intent="gesture_control", detail="off", is_action=False)
        elif "start" in t_l or "on" in t_l:
            if state.gestures.running:
                tts.say("AirCursor gesture control is already on.")
            else:
                state.hand_play.stop()
                state.gestures.start()
                cmd_mod._action_done(state, "gesture_control", "on")
                tts.say(
                    "AirCursor hands-free control on. Turn your head to steer the cursor. Hold steady to dwell click, "
                    "or wink your right eye to click, left eye to right click, and double blink to double click. "
                    "Tilt your head up or down to scroll. Shake your head to pause or resume."
                )
            return ActionResult(intent="gesture_control", detail="on", is_action=False)
        return ActionResult(intent="GESTURE_CONTROL")

    REGISTRY.register(Intent(name="FOCUS_MODE", description="Enable Do Not Disturb focus mode", risk=Risk.MEDIUM, priority=70, category="Controls", matcher=_FOCUS_RE, handler=_handle_focus_mode))
    REGISTRY.register(Intent(name="GUARD_MODE_ON", description="Enable desk presence watch guard mode", risk=Risk.MEDIUM, priority=70, category="Controls", matcher=["guard mode on", "watch my desk", "keep guard", "start guarding"], handler=_handle_guard_on))
    REGISTRY.register(Intent(name="GUARD_MODE_OFF", description="Disable desk guard mode", risk=Risk.MEDIUM, priority=70, category="Controls", matcher=["guard mode off", "stop guarding", "stand down"], handler=_handle_guard_off))
    REGISTRY.register(Intent(name="GUARD_LOG", description="Read recent presence guard alerts", risk=Risk.LOW, priority=65, category="Controls", matcher=["guard log", "anyone come by", "did anyone come by"], handler=_handle_guard_log))
    REGISTRY.register(Intent(name="HAND_PLAY", description="Pinch and interact with Nikki using your hand", risk=Risk.MEDIUM, priority=75, category="Hand Play", matcher=lambda t: "hand play" in t or hand_play.mode_for_phrase(t) is not None, handler=_handle_hand_play))
    REGISTRY.register(Intent(name="GESTURE_RECENTER", description="Recenter head-steered cursor joystick", risk=Risk.LOW, priority=75, category="Gesture Control", matcher=lambda t: any(p in t for p in ("recenter", "re-center", "center the cursor", "centre the cursor")), handler=_handle_gesture_recenter))
    REGISTRY.register(Intent(name="GESTURE_PRECISION", description="Toggle precision slow cursor speed", risk=Risk.LOW, priority=75, category="Gesture Control", matcher=lambda t: "precision" in t, handler=_handle_gesture_precision))
    def _handle_calibrate_gaze(state, text, **_kw):
        if not cmd_mod._gesture_control_running(state):
            tts.say("Eye calibration uses the camera through gesture control. "
                    "Say 'start gesture control' first, then ask me again.")
            return ActionResult(intent="CALIBRATE_GAZE", ok=False)
        tts.say("Let's calibrate your eyes. Keep your head still and look at each orange dot until it moves.")
        state.gestures.start_gaze_calibration()
        return ActionResult(intent="CALIBRATE_GAZE")

    def _handle_gesture_tune(state, text, **_kw):
        line = state.gestures.tune(gesture_tuning.change_for(text))
        if not cmd_mod._gesture_control_running(state):
            line += " It'll apply when gesture control is on."
        tts.say(line)
        return ActionResult(intent="GESTURE_TUNE", detail=gesture_tuning.change_for(text) or "", is_action=True)

    def _handle_talk_report(state, text, **_kw):
        journal = getattr(state, "journal", None)
        rows = talk_report.report(journal) if journal is not None else []
        tts.say(talk_report.describe(rows))
        return ActionResult(intent="TALK_REPORT")

    def _handle_why_said_that(state, text, **_kw):
        orchestrator = getattr(state, "orchestrator", None)
        if orchestrator is not None and hasattr(orchestrator, "explain_last_utterance"):
            answer = orchestrator.explain_last_utterance()
        else:
            answer = "I don't have a speech trace attached right now to check what I just said."
        return ActionResult(intent="WHY_SAID_THAT", speech=answer)

    _WHY_SAID_RE = re.compile(
        r"\b(why (?:did|would|were) you (?:just )?(?:say|speak|talk|mention|suggest|offer)|"
        r"why'd you (?:just )?(?:say|speak|mention)|"
        r"what made you (?:say|speak|mention)|"
        r"why are you talking)\b"
    )
    REGISTRY.register(Intent(name="GESTURE_TUNE", description="Adjust head-cursor speed or steadiness", risk=Risk.LOW, priority=77, category="Gesture Control", matcher=lambda t: gesture_tuning.change_for(t) is not None, handler=_handle_gesture_tune))
    def _handle_check_updates(state, text, **_kw):
        info_upd = updater.check_for_update()
        if info_upd is None:
            if not updater.UPDATE_URL:
                tts.say(f"You're running Nikki {version.APP_VERSION}, and no automatic update feed is set.")
            else:
                tts.say(f"You're up to date on Nikki {version.APP_VERSION}.")
            return ActionResult(intent="CHECK_UPDATES")
        tts.say(f"Nikki {info_upd.version} is available. Open Check for Updates from my menu to install it.")
        return ActionResult(intent="CHECK_UPDATES")

    def _handle_download_models(state, text, **_kw):
        bus = getattr(state, "bus", None)
        if bus is not None:
            bus.publish("open_model_downloader")
        tts.say("Opening the voice and speech model downloader.")
        return ActionResult(intent="DOWNLOAD_MODELS")

    REGISTRY.register(Intent(name="CHECK_UPDATES", description="Check if a newer Nikki version is available", risk=Risk.LOW, priority=70, category="General", matcher=["check for updates", "check updates", "any updates"], handler=_handle_check_updates))
    REGISTRY.register(Intent(name="DOWNLOAD_MODELS", description="Open the GUI model downloader", risk=Risk.LOW, priority=70, category="General", matcher=["download models", "download voice models", "model downloader"], handler=_handle_download_models))
    REGISTRY.register(Intent(name="TALK_REPORT", description="How often Nikki spoke up on her own", risk=Risk.LOW, priority=70, category="Just Talking", matcher=lambda t: any(p in t for p in ("how chatty", "how much have you talked", "how much do you talk", "talking too much", "talk report")), handler=_handle_talk_report))
    REGISTRY.register(Intent(name="WHY_SAID_THAT", description="Explain the true reason Nikki spoke her previous line", risk=Risk.LOW, priority=85, category="Just Talking", matcher=_WHY_SAID_RE, handler=_handle_why_said_that))

    def _gaze_point_or_explain(state):
        """Where the user is looking, or None after saying what's missing."""
        g = getattr(state, "gestures", None)
        if g is None or not g.running:
            tts.say("That needs gesture control on -- it's how I see your eyes.")
            return None
        if not config.GAZE_TRACKING:
            tts.say("Eye tracking is off. Set NIKKI_GAZE_TRACKING to true in my settings, then calibrate my eyes.")
            return None
        if not g.gaze_calibrated:
            tts.say("I need to calibrate your eyes first. Say 'calibrate my eyes'.")
            return None
        point = g.gaze_point()
        if point is None:
            tts.say("I'm not sure where you're looking. Hold your eyes on it for a moment and ask again.")
        return point

    def _short(title: str) -> str:
        return title if len(title) <= 40 else title[:37] + "..."

    def _handle_gaze_click(state, text, **_kw):
        point = _gaze_point_or_explain(state)
        if point is not None and state.gestures.click_at(point):
            tts.say("Clicked.")
            return ActionResult(intent="gaze_click", detail=f"{point[0]},{point[1]}", is_action=True)
        return ActionResult(intent="GAZE_CLICK", ok=False)

    def _handle_gaze_move(state, text, **_kw):
        point = _gaze_point_or_explain(state)
        if point is not None and state.gestures.move_cursor_to(point):
            tts.say("There.")
            return ActionResult(intent="GAZE_MOVE")
        return ActionResult(intent="GAZE_MOVE", ok=False)

    def _handle_gaze_focus(state, text, **_kw):
        point = _gaze_point_or_explain(state)
        if point is None:
            return ActionResult(intent="GAZE_FOCUS", ok=False)
        window = win32_windows.window_at_point(*point)
        if window is None:
            tts.say("I don't see a window there.")
            return ActionResult(intent="GAZE_FOCUS", ok=False)
        hwnd, title = window
        from nikki.automation import window_controller

        if window_controller.focus_handle(hwnd):
            tts.say(f"Switched to {_short(title)}.")
            return ActionResult(intent="focus_window", detail=title, is_action=True)
        tts.say(f"Windows wouldn't let me bring {_short(title)} to the front.")
        return ActionResult(intent="GAZE_FOCUS", ok=False)

    def _handle_gaze_what(state, text, **_kw):
        point = _gaze_point_or_explain(state)
        if point is None:
            return ActionResult(intent="GAZE_WHAT", ok=False)
        window = win32_windows.window_at_point(*point)
        tts.say(f"That's {_short(window[1])}." if window else "Just the desktop, I think.")
        return ActionResult(intent="GAZE_WHAT")

    _GAZE_CLICK = re.compile(r"\bclick (on )?(this|that|here|there)\b")
    _GAZE_MOVE = re.compile(r"\b(move|put) the (cursor|mouse|pointer) (here|there)\b")
    _GAZE_FOCUS = re.compile(r"\b(switch to|focus( on)?|bring up|go to) (this|that)( window| app)?\b")
    REGISTRY.register(Intent(name="GAZE_CLICK", description="Click where you're looking", risk=Risk.LOW, priority=78, category="Eyes", matcher=_GAZE_CLICK, handler=_handle_gaze_click))
    REGISTRY.register(Intent(name="GAZE_MOVE", description="Move the cursor to where you're looking", risk=Risk.LOW, priority=78, category="Eyes", matcher=_GAZE_MOVE, handler=_handle_gaze_move))
    REGISTRY.register(Intent(name="GAZE_FOCUS", description="Bring the window you're looking at to the front", risk=Risk.LOW, priority=78, category="Eyes", matcher=_GAZE_FOCUS, handler=_handle_gaze_focus))
    REGISTRY.register(Intent(name="GAZE_WHAT", description="Name the window you're looking at", risk=Risk.LOW, priority=78, category="Eyes", matcher=lambda t: any(p in t for p in ("what am i looking at", "what window is this", "what's this window")), handler=_handle_gaze_what))
    def _handle_accessibility_on(state, text, **_kw):
        a11y = getattr(state, "accessibility", None)
        if a11y is not None:
            a11y.enable(large_target=True)
        g = getattr(state, "gestures", None)
        if g is not None:
            g.set_large_target(True)
        tts.say("Accessibility mode and large targets are on. Say 'calibration wizard' anytime to tune cursor or gaze.")
        return ActionResult(intent="accessibility_mode", detail="on", is_action=False)

    def _handle_accessibility_off(state, text, **_kw):
        a11y = getattr(state, "accessibility", None)
        if a11y is not None:
            a11y.disable()
        g = getattr(state, "gestures", None)
        if g is not None:
            g.set_large_target(False)
        tts.say("Accessibility mode is off.")
        return ActionResult(intent="accessibility_mode", detail="off", is_action=False)

    def _handle_large_target_on(state, text, **_kw):
        a11y = getattr(state, "accessibility", None)
        if a11y is not None:
            a11y.set_large_target(True)
        g = getattr(state, "gestures", None)
        if g is not None:
            g.set_large_target(True)
        tts.say("Large-target mode is on.")
        return ActionResult(intent="large_target_mode", detail="on", is_action=False)

    def _handle_large_target_off(state, text, **_kw):
        a11y = getattr(state, "accessibility", None)
        if a11y is not None:
            a11y.set_large_target(False)
        g = getattr(state, "gestures", None)
        if g is not None:
            g.set_large_target(False)
        tts.say("Large-target mode is off.")
        return ActionResult(intent="large_target_mode", detail="off", is_action=False)

    def _handle_accessibility_wizard(state, text, **_kw):
        bus = getattr(state, "bus", None)
        if bus is not None:
            bus.publish("open_accessibility_wizard")
        tts.say("Opening the Accessibility Calibration Wizard.")
        return ActionResult(intent="ACCESSIBILITY_WIZARD")

    REGISTRY.register(Intent(name="ACCESSIBILITY_ON", description="Turn on Accessibility Mode and Large-Target Mode", risk=Risk.LOW, priority=79, category="Accessibility", matcher=["accessibility mode on", "turn on accessibility mode", "enable accessibility mode", "accessibility on"], handler=_handle_accessibility_on))
    REGISTRY.register(Intent(name="ACCESSIBILITY_OFF", description="Turn off Accessibility Mode", risk=Risk.LOW, priority=79, category="Accessibility", matcher=["accessibility mode off", "turn off accessibility mode", "disable accessibility mode", "accessibility off"], handler=_handle_accessibility_off))
    REGISTRY.register(Intent(name="LARGE_TARGET_ON", description="Turn on Large-Target Mode", risk=Risk.LOW, priority=79, category="Accessibility", matcher=["large target mode on", "large targets on", "enable large targets", "turn on large targets"], handler=_handle_large_target_on))
    REGISTRY.register(Intent(name="LARGE_TARGET_OFF", description="Turn off Large-Target Mode", risk=Risk.LOW, priority=79, category="Accessibility", matcher=["large target mode off", "large targets off", "disable large targets", "turn off large targets"], handler=_handle_large_target_off))
    REGISTRY.register(Intent(name="ACCESSIBILITY_WIZARD", description="Open the Accessibility Calibration Wizard", risk=Risk.LOW, priority=79, category="Accessibility", matcher=["accessibility wizard", "calibration wizard", "start accessibility wizard", "accessibility setup"], handler=_handle_accessibility_wizard))
    REGISTRY.register(Intent(name="CALIBRATE_GAZE", description="Calibrate eye tracking with five on-screen dots", risk=Risk.LOW, priority=76, category="Gesture Control", matcher=lambda t: "calibrat" in t and any(w in t for w in ("eye", "gaze")), handler=_handle_calibrate_gaze))
    REGISTRY.register(Intent(name="GESTURE_CONTROL", description="Toggle hands-free head, eye and gesture control", risk=Risk.MEDIUM, priority=65, category="Gesture Control", matcher=["gesture", "air cursor", "aircursor", "hands-free cursor", "hands free mouse", "dwell click"], handler=_handle_gesture_control))

    ui_intents.register_ui_intents()

    def _handle_thank_you(state, text, **_kw):
        if getattr(state, "affection", None):
            state.affection.record("conversation")
        return _delegate_conversational(state, text, "THANK_YOU", emotion_hint="grateful", body_hint="jump")

    def _handle_apology(state, text, **_kw):
        return _delegate_conversational(state, text, "APOLOGY", emotion_hint="content")

    def _handle_user_empathy(state, text, **_kw):
        return _delegate_conversational(state, text, "USER_EMPATHY")

    def _handle_about_nikki(state, text, **_kw):
        if _ARE_YOU_NIKKI_RE.search(text):
            tts.perform("Yes, I'm Nikki! I live right here on your desktop, and I'm ready to help.", "happy")
            return ActionResult(intent="ABOUT_NIKKI")
        if _ARE_YOU_A_BOT_RE.search(text):
            tts.perform("I'm Nikki! I live on your desktop and I'm here with you, so no boring chatbot talk.", "playful")
            return ActionResult(intent="ABOUT_NIKKI")
        if _asks_are_you_nikki(text):
            tts.perform(
                "I'm Nikki, your desktop buddy. I chat with you, keep your reminders and notes, open apps, "
                "play music, and help with whatever's on your screen.",
                "happy",
            )
            return ActionResult(intent="ABOUT_NIKKI")
        return _delegate_conversational(state, text, "ABOUT_NIKKI", emotion_hint="happy", body_hint="jump")

    def _handle_what_can_you_do(state, text, **_kw):
        line = (
            "I can handle system controls like checking your battery, CPU, RAM, disk space, volume, and locking your PC; "
            "manage reminders, alarms, timers, notes, and to-do lists; "
            "open apps, search YouTube, and play songs; "
            "analyze your screen and debug code; "
            "check weather, look up Wikipedia, and calculate math; "
            "and conduct mock interviews or play games. "
            "If you want to just chat, my AI brain is always ready too!"
        )
        tts.perform(line, "happy")
        return ActionResult(intent="WHAT_CAN_YOU_DO")

    def _handle_fun_fact(state, text, **_kw):
        return _delegate_conversational(state, text, "FUN_FACT", emotion_hint="curious")

    def _handle_how_is_your_day(state, text, **_kw):
        return _delegate_conversational(state, text, "HOW_IS_YOUR_DAY", emotion_hint="happy")

    def _handle_ok(state, text, **_kw):
        return _delegate_conversational(state, text, "CONVERSATIONAL_OK", emotion_hint="content")

    def _handle_name(state, text, **_kw):
        return _delegate_conversational(state, text, "NAME_TELL")

    def _handle_learn_face(state, text, **_kw):
        """"Learn my face": a few seconds of automatic photos added to your
        enrollment, so the camera check keeps up with your lighting and
        look. Only right after she has verified you (face, passphrase or a
        Windows unlock), so nobody can teach her a stranger's face."""
        if config.AUTH_REQUIRED and not face_auth.recently_verified():
            tts.say("I can only learn your face right after I've checked it's you. "
                    "Unlock the laptop, then ask me again.")
            return ActionResult(intent="FACE_LEARN", ok=False)
        label = learn_face_label(text, face_auth.last_verified, cmd_mod._user_name(state), face_auth.enrolled_names())
        tts.say("Okay, look at me for a few seconds.")
        added, reason = face_auth.learn_face(label)
        if not added:
            tts.say(face_auth.failure_line(reason))
            return ActionResult(intent="FACE_LEARN", ok=False)
        tts.perform(f"Got it, {face_auth.display_name(label)}. I took {added} new pictures, "
                    "so I should know you better now.", "happy")
        return ActionResult(intent="FACE_LEARN", is_action=True, detail=label)

    def _handle_follow_me(state, text, **_kw):
        tts.say(random.choice(_FOLLOW_LINES))
        state.bus.publish("companion_request", mode="follow")
        return ActionResult(intent="PET_FOLLOW_ME", is_action=True, detail="follow")

    def _handle_stop_follow(state, text, **_kw):
        tts.say(random.choice(_STAY_LINES))
        state.bus.publish("companion_request", mode="stop")
        return ActionResult(intent="PET_STOP_FOLLOW", is_action=True, detail="stop")

    def _handle_sit_on_window(state, text, **_kw):
        context = getattr(state, "context", None)
        if getattr(context, "current_window_rect", None) is None:
            tts.say("I can't see a window to sit on. Turn on app awareness in Setup, then try again.")
            return ActionResult(intent="PET_SIT_ON_WINDOW", ok=False)
        tts.say(random.choice(_SIT_LINES))
        state.bus.publish("companion_request", mode="sit_window")
        return ActionResult(intent="PET_SIT_ON_WINDOW", is_action=True, detail="window")

    def _handle_get_down(state, text, **_kw):
        tts.say(random.choice(_DOWN_LINES))
        state.bus.publish("companion_request", mode="get_down")
        return ActionResult(intent="PET_GET_DOWN", is_action=True, detail="down")

    def _handle_sit_chair(state, text, **_kw):
        tts.say("Taking a seat in my chair.")
        state.bus.publish("companion_request", mode="sit")
        return ActionResult(intent="PET_SIT_CHAIR", is_action=True, detail="sit")

    def _handle_stand_up(state, text, **_kw):
        tts.say("Standing back up.")
        state.bus.publish("companion_request", mode="stand")
        return ActionResult(intent="PET_STAND_UP", is_action=True, detail="stand")

    def _handle_phone(state, text, **_kw):
        tts.say("Checking my phone.")
        state.bus.publish("companion_request", mode="phone")
        return ActionResult(intent="PET_PHONE", is_action=True, detail="phone")

    def _handle_ball(state, text, **_kw):
        tts.say("Playing with my ball!")
        state.bus.publish("companion_request", mode="ball")
        return ActionResult(intent="PET_BALL", is_action=True, detail="ball")

    def _handle_dance(state, text, **_kw):
        dur = _parse_duration_seconds(text)
        tts.say("Dance time!")
        state.bus.publish("companion_request", mode="dance", duration_s=dur)
        return ActionResult(intent="PET_DANCE", is_action=True, detail="dance")

    def _handle_move_right(state, text, **_kw):
        dur = _parse_duration_seconds(text)
        tts.say("Moving to the right side.")
        state.bus.publish("companion_request", mode="move_right", duration_s=dur)
        return ActionResult(intent="PET_MOVE_RIGHT", is_action=True, detail="right")

    def _handle_move_left(state, text, **_kw):
        dur = _parse_duration_seconds(text)
        tts.say("Moving to the left side.")
        state.bus.publish("companion_request", mode="move_left", duration_s=dur)
        return ActionResult(intent="PET_MOVE_LEFT", is_action=True, detail="left")

    def _handle_move_corner(state, text, **_kw):
        dur = _parse_duration_seconds(text)
        corner = _extract_corner(text)
        sit = "sit" in (text or "").lower()
        tts.say("Okay, heading to the corner.")
        state.bus.publish("companion_request", mode="move_corner", corner=corner, sit=sit, duration_s=dur)
        return ActionResult(intent="PET_MOVE_CORNER", is_action=True, detail=corner)

    def _handle_wait(state, text, **_kw):
        dur = _parse_duration_seconds(text)
        tts.say("Okay, I'll wait right here for you.")
        state.bus.publish("companion_request", mode="wait", duration_s=dur)
        return ActionResult(intent="PET_WAIT", is_action=True, detail="wait")

    def _handle_sleep(state, text, **_kw):
        dur = _parse_duration_seconds(text)
        tts.say("Time for a nap.")
        state.bus.publish("companion_request", mode="sleep", duration_s=dur)
        return ActionResult(intent="PET_SLEEP", is_action=True, detail="sleep")

    def _handle_user_name(state, text, **_kw):
        tts.say(f"You're {cmd_mod._user_name(state)}.")
        return ActionResult(intent="USER_NAME_TELL")

    def _handle_hello(state, text, **_kw):
        return _delegate_conversational(state, text, "GREETING_HELLO", emotion_hint="happy")

    def _handle_time_greeting(state, text, **_kw):
        return _delegate_conversational(state, text, "GREETING_TIME_OF_DAY", emotion_hint="happy")

    def _handle_help(state, text, **_kw):
        tts.say(
            "Here's a taste: play a song, tell a joke, play trivia or another game, "
            "set a reminder, check the weather, or ask me anything. "
            "For the full list, right-click me and open Help."
        )
        return ActionResult(intent="HELP")

    def _handle_bye(state, text, **_kw):
        tts.perform(f"Bye {cmd_mod._user_name(state)}, talk soon.", "happy", body="wave")
        state.muted = True
        if getattr(state, "threads", None) is not None:
            state.threads.clear()
        return ActionResult(intent="BYE")

    def _handle_goodnight(state, text, **_kw):
        state.muted = True
        if getattr(state, "threads", None) is not None:
            state.threads.clear()
        if getattr(state, "bus", None) is not None:
            state.bus.publish("companion_request", mode="routine_night")
        return _delegate_conversational(state, text, "GOODNIGHT", emotion_hint="sleepy")

    def _handle_routine_phase(state, phase: str, intent_name: str):
        from nikki.ai import routine as routine_mod
        from nikki.companion import daily as daily_mod

        plan = routine_mod.routine_plan_for(phase)
        if getattr(state, "bus", None) is not None:
            state.bus.publish("companion_request", mode=f"routine_{plan.phase}")
        line = daily_mod.phase_checkin_message(state, plan.phase)
        tts.perform(line, plan.mood, body="stretch" if plan.phase != "evening" else "happy")
        return ActionResult(intent=intent_name, is_action=True, detail=plan.phase)

    def _handle_routine_morning(state, text, **_kw):
        return _handle_routine_phase(state, "morning", "ROUTINE_MORNING")

    def _handle_routine_lunch(state, text, **_kw):
        return _handle_routine_phase(state, "lunch", "ROUTINE_LUNCH")

    def _handle_routine_evening(state, text, **_kw):
        return _handle_routine_phase(state, "evening", "ROUTINE_EVENING")

    def _handle_routine_night(state, text, **_kw):
        return _handle_routine_phase(state, "night", "ROUTINE_NIGHT")

    def _handle_routine_day_tour(state, text, **_kw):
        if getattr(state, "bus", None) is not None:
            state.bus.publish("companion_request", mode="routine_day_tour")
        tts.perform(
            "Starting my full-day routine simulation: morning stretch and wave, lunch break and balance, evening unwind dance, and peaceful night sleep!",
            "happy",
            body="happy",
        )
        return ActionResult(intent="ROUTINE_DAY_TOUR", is_action=True, detail="day_tour")

    def _handle_quit(state, text, **_kw):
        if state.on_quit:
            state.on_quit()
            return ActionResult(intent="QUIT", speech=f"Shutting down. Bye {cmd_mod._user_name(state)}.", emotion="happy")
        tts.say("Actually, I don't have a way to shut myself down right now.")
        return ActionResult(intent="QUIT")

    REGISTRY.register(Intent(name="NAME_TELL", description="Tell Nikki's name", risk=Risk.LOW, priority=60, category="General", matcher=["what is your name", "your name"], handler=_handle_name))
    REGISTRY.register(Intent(name="PET_FOLLOW_ME", description="Ask Nikki to follow your cursor", risk=Risk.LOW, priority=76, category="Pet", matcher=lambda t: _FOLLOW_ME_RE.search(t) is not None, handler=_handle_follow_me))
    REGISTRY.register(Intent(name="PET_STOP_FOLLOW", description="Ask Nikki to stop following and stay where she is", risk=Risk.LOW, priority=77, category="Pet", matcher=lambda t: _STOP_FOLLOW_RE.search(t) is not None, handler=_handle_stop_follow))
    REGISTRY.register(Intent(name="PET_SIT_ON_WINDOW", description="Ask Nikki to sit on top of your window", risk=Risk.LOW, priority=76, category="Pet", matcher=lambda t: _SIT_WINDOW_RE.search(t) is not None, handler=_handle_sit_on_window))
    REGISTRY.register(Intent(name="PET_GET_DOWN", description="Ask Nikki to get down from the window", risk=Risk.LOW, priority=77, category="Pet", matcher=lambda t: _GET_DOWN_RE.search(t) is not None, handler=_handle_get_down))
    REGISTRY.register(Intent(name="PET_SIT_CHAIR", description="Ask Nikki to sit down in her chair", risk=Risk.LOW, priority=76, category="Pet", matcher=lambda t: _SIT_CHAIR_RE.search(t) is not None, handler=_handle_sit_chair))
    REGISTRY.register(Intent(name="PET_STAND_UP", description="Ask Nikki to stand up", risk=Risk.LOW, priority=76, category="Pet", matcher=lambda t: _STAND_UP_RE.search(t) is not None, handler=_handle_stand_up))
    REGISTRY.register(Intent(name="PET_PHONE", description="Ask Nikki to check her phone", risk=Risk.LOW, priority=76, category="Pet", matcher=lambda t: _PHONE_RE.search(t) is not None, handler=_handle_phone))
    REGISTRY.register(Intent(name="PET_BALL", description="Ask Nikki to play with her ball", risk=Risk.LOW, priority=76, category="Pet", matcher=lambda t: _BALL_RE.search(t) is not None, handler=_handle_ball))
    REGISTRY.register(Intent(name="PET_DANCE", description="Ask Nikki to dance", risk=Risk.LOW, priority=76, category="Pet", matcher=lambda t: _DANCE_RE.search(t) is not None, handler=_handle_dance))
    REGISTRY.register(Intent(name="PET_MOVE_RIGHT", description="Ask Nikki to move to the right side of the screen", risk=Risk.LOW, priority=76, category="Pet", matcher=lambda t: _MOVE_RIGHT_RE.search(t) is not None, handler=_handle_move_right))
    REGISTRY.register(Intent(name="PET_MOVE_LEFT", description="Ask Nikki to move to the left side of the screen", risk=Risk.LOW, priority=76, category="Pet", matcher=lambda t: _MOVE_LEFT_RE.search(t) is not None, handler=_handle_move_left))
    REGISTRY.register(Intent(name="PET_MOVE_CORNER", description="Ask Nikki to move to or sit in a corner of the screen", risk=Risk.LOW, priority=77, category="Pet", matcher=lambda t: _MOVE_CORNER_RE.search(t) is not None, handler=_handle_move_corner))
    REGISTRY.register(Intent(name="PET_WAIT", description="Ask Nikki to wait here for you", risk=Risk.LOW, priority=76, category="Pet", matcher=lambda t: _WAIT_RE.search(t) is not None, handler=_handle_wait))
    REGISTRY.register(Intent(name="PET_SLEEP", description="Ask Nikki to sleep or take a nap", risk=Risk.LOW, priority=76, category="Pet", matcher=lambda t: _SLEEP_RE.search(t) is not None, handler=_handle_sleep))
    REGISTRY.register(Intent(name="ROUTINE_MORNING", description="Run Nikki's morning routine simulation", risk=Risk.LOW, priority=77, category="Pet", matcher=["morning routine", "simulate morning routine", "start morning routine", "run morning routine"], handler=_handle_routine_morning))
    REGISTRY.register(Intent(name="ROUTINE_LUNCH", description="Run Nikki's lunch routine simulation", risk=Risk.LOW, priority=77, category="Pet", matcher=["lunch routine", "lunchtime routine", "simulate lunch routine", "start lunch routine", "run lunch routine"], handler=_handle_routine_lunch))
    REGISTRY.register(Intent(name="ROUTINE_EVENING", description="Run Nikki's evening routine simulation", risk=Risk.LOW, priority=77, category="Pet", matcher=["evening routine", "simulate evening routine", "start evening routine", "run evening routine"], handler=_handle_routine_evening))
    REGISTRY.register(Intent(name="ROUTINE_NIGHT", description="Run Nikki's night sleep routine simulation", risk=Risk.LOW, priority=77, category="Pet", matcher=["night routine", "sleep routine", "simulate night routine", "start night routine", "run night routine"], handler=_handle_routine_night))
    REGISTRY.register(Intent(name="ROUTINE_DAY_TOUR", description="Simulate Nikki's full daily routine tour", risk=Risk.LOW, priority=78, category="Pet", matcher=["simulate daily routine", "simulate full day", "show your daily routine", "run full day simulation"], handler=_handle_routine_day_tour))
    REGISTRY.register(Intent(name="FACE_LEARN", description="Take new photos to recognize the user's face better", risk=Risk.LOW, priority=75, category="General", matcher=lambda t: _LEARN_FACE_RE.search(t) is not None, handler=_handle_learn_face))
    REGISTRY.register(Intent(name="USER_NAME_TELL", description="Tell the user's name", risk=Risk.LOW, priority=60, category="General", matcher=["what is my name", "what's my name", "who am i"], handler=_handle_user_name))
    def _match_hello(t: str) -> bool:
        t_clean = t.strip().lower()
        if t_clean in ("hello", "hi", "hey", "heya", "hiya", "howdy", "yo", "greetings", "hello nikki", "hi nikki", "hey nikki", "hey there", "hi there", "hello there"):
            return True
        words = t_clean.split()
        if len(words) <= 3 and any(w in ("hello", "hi", "hey", "heya", "hiya", "howdy", "yo") for w in words):
            return True
        return False

    def _match_empathy(t: str) -> bool:
        clean = t.strip().lower()
        return len(clean.split()) <= 7 and any(w in clean for w in ("tired", "exhausted", "sleepy", "stressed", "overwhelmed", "anxious", "unhappy", "depressed", "feeling down", "feeling sad", "feeling blue", "feeling lonely", "feeling great", "feeling happy"))

    REGISTRY.register(Intent(name="GREETING_HELLO", description="Say hello", risk=Risk.LOW, priority=60, category="General", matcher=_match_hello, handler=_handle_hello))
    REGISTRY.register(Intent(name="THANK_YOU", description="Respond to user's thanks with warm appreciation", risk=Risk.LOW, priority=65, category="Companion", matcher=lambda t: len(t.split()) <= 6 and any(w in t.lower() for w in ("thank you", "thanks", "thank u", "thx", "appreciate it", "appreciate you")), handler=_handle_thank_you))
    REGISTRY.register(Intent(name="APOLOGY", description="Respond to user's apology with kindness", risk=Risk.LOW, priority=65, category="Companion", matcher=lambda t: len(t.split()) <= 6 and any(w in t.lower() for w in ("sorry", "my bad", "i apologize", "excuse me", "pardon me")), handler=_handle_apology))
    REGISTRY.register(Intent(name="USER_EMPATHY", description="Support the user when they share how they are feeling", risk=Risk.LOW, priority=64, category="Companion", matcher=_match_empathy, handler=_handle_user_empathy))
    REGISTRY.register(Intent(name="ABOUT_NIKKI", description="Tell the user who Nikki is and what she can do", risk=Risk.LOW, priority=62, category="General", matcher=lambda t: _asks_about_nikki(t), handler=_handle_about_nikki))
    def _matches_what_can_you_do(t: str) -> bool:
        clean = t.lower().strip()
        phrases = (
            "what can you do", "what are your skills", "how can you help", "what do you do",
            "what else can you do", "what kind of things can you do", "what things can you do",
            "what all can you do", "what can nikki do", "things nikki can do", "overall things nikki can do",
            "what are all the things you can do", "tell me what you can do", "show what you can do",
            "what can you do based on", "things you can do", "show your capabilities", "your capabilities",
            "how can i use you", "how do i use you", "how should i use you", "your use cases", "use cases"
        )
        if any(p in clean for p in phrases):
            return True
        return bool(re.search(r"\b(what|things|list|show)\b.*\b(nikki|you)\b.*\b(can do|capabilities|skills)\b", clean))

    REGISTRY.register(Intent(name="WHAT_CAN_YOU_DO", description="Explain Nikki's capabilities based on conditions and tools", risk=Risk.LOW, priority=62, category="General", matcher=_matches_what_can_you_do, handler=_handle_what_can_you_do))
    REGISTRY.register(Intent(name="FUN_FACT", description="Share a curious or interesting fun fact", risk=Risk.LOW, priority=60, category="Companion", matcher=["tell me a fact", "fun fact", "tell me something interesting", "random fact", "interesting fact"], handler=_handle_fun_fact))
    REGISTRY.register(Intent(name="HOW_IS_YOUR_DAY", description="Check in on Nikki's day and activities", risk=Risk.LOW, priority=61, category="Companion", matcher=["how is your day", "how's your day", "how has your day been", "how was your day", "how's it going", "how are things"], handler=_handle_how_is_your_day))
    REGISTRY.register(Intent(name="CONVERSATIONAL_OK", description="Acknowledge conversational affirmative remarks", risk=Risk.LOW, priority=55, category="Companion", matcher=lambda t: t.strip().lower() in ("ok", "okay", "cool", "awesome", "great", "nice", "sounds good", "sweet", "perfect"), handler=_handle_ok))
    REGISTRY.register(Intent(name="GREETING_TIME_OF_DAY", description="Time of day greeting", risk=Risk.LOW, priority=60, category="General", matcher=["good morning", "good evening", "good afternoon"], handler=_handle_time_greeting))
    REGISTRY.register(Intent(name="HELP", description="Show or speak available commands", risk=Risk.LOW, priority=60, category="General", matcher=["help"], handler=_handle_help))
    REGISTRY.register(Intent(name="BYE", description="Say goodbye and sleep", risk=Risk.LOW, priority=60, category="General", matcher=["bye"], handler=_handle_bye))
    REGISTRY.register(Intent(name="GOODNIGHT", description="Say good night and sleep", risk=Risk.LOW, priority=61, category="General", matcher=lambda t: len(t.split()) <= 6 and social_cues.classify(t) == "user_said_goodnight", handler=_handle_goodnight))
    def _match_quit(t: str) -> bool:
        clean = t.strip().lower()
        if clean in ("quit", "exit", "shutdown", "shut down", "exit now", "quit now", "exit app", "quit app", "close app", "close nikki", "exit nikki", "quit nikki", "please exit", "please quit"):
            return True
        words = clean.split()
        if len(words) <= 3 and any(w in ("quit", "exit", "shutdown") for w in words):
            return True
        return False

    REGISTRY.register(Intent(name="QUIT", description="Shut down Nikki desktop app", risk=Risk.LOW, priority=90, category="General", matcher=_match_quit, handler=_handle_quit))

    from nikki.automation import native_dispatch

    native_dispatch.register(REGISTRY)
