"""Live conversation check against the real models, microphone and Google.

    python scripts/conversation_live_check.py tokens
    python scripts/conversation_live_check.py abilities
    python scripts/conversation_live_check.py router
    python scripts/conversation_live_check.py converse --brain gemma
    python scripts/conversation_live_check.py converse --brain tiny
    python scripts/conversation_live_check.py converse --voice
    python scripts/conversation_live_check.py converse --voice --free 10

converse runs every turn through the real commands.handle: the configured
router model and its check, the chat model (Gemma, or SmolLM with --brain
tiny) and, with --voice, the real microphone and Google speech recognition.
What Nikki says is captured as text instead of played, and an ability that
would act on the PC is recorded instead of run (a dry run), so nothing opens,
closes or changes. Each turn is written to a JSONL file and summed up at the
end: what was said, what was heard, which way it went, what she answered,
and whether that matched what the speaker meant.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

CHAT = "chat"

CONVERSATIONS: list[tuple[str, list[tuple[str, Any]]]] = [
    ("AI talk with follow-ups", [
        ("can we talk about AI", CHAT),
        ("how does it actually work", CHAT),
        ("can you explain that more simply", CHAT),
        ("what about the models", CHAT),
        ("okay that makes sense, thanks", CHAT),
    ]),
    ("Casual chat", [
        ("hi nikki how are you", CHAT),
        ("can we just talk normally", CHAT),
        ("i had a really long day at work", CHAT),
        ("yeah", CHAT),
    ]),
    ("Learning, then a story", [
        ("I want to understand how AI works", CHAT),
        ("tell me the complete history of it like a story", CHAT),
        ("who started it", CHAT),
    ]),
    ("Apps and a correction", [
        ("can you open paint", {"OPEN_APP"}),
        ("actually never mind", CHAT),
        ("open notepad", {"OPEN_APP"}),
        ("no I meant calculator", {"OPEN_APP"}),
    ]),
    ("Topic switch to an action", [
        ("let's talk about cricket", CHAT),
        ("why do people love it so much", CHAT),
        ("play some music", {"PLAY_MUSIC"}),
        ("what's the weather in hyderabad", {"WEATHER_CURRENT", "WEATHER_LOCATION"}),
    ]),
    ("Reminder with a confirmation", [
        ("remind me in 10 minutes to stretch", {"REMIND_ONESHOT", "TIMER_SET"}),
        ("yes", {"REMIND_ONESHOT", "TIMER_SET", "CONFIRM"}),
        ("thanks", CHAT),
    ]),
    ("Misheard word in context", [
        ("can we talk about AI", CHAT),
        ("I said you something about AI Allah how it started", CHAT),
    ]),
    ("Abilities", [
        ("what can you do", {"WHAT_CAN_YOU_DO"}),
        ("can you take a screenshot", {"SYSTEM_SCREENSHOT"}),
        ("turn on accessibility mode", {"ACCESSIBILITY_ON"}),
        ("how much battery do I have", {"SYSTEM_BATTERY"}),
    ]),
]

ABILITY_CASES: list[tuple[str, Any]] = [
    ("can we just talk normally", CHAT),
    ("I want to understand how AI works", CHAT),
    ("i had a long day", CHAT),
    ("tell me a story about space", CHAT),
    ("what do you think about cricket", CHAT),
    ("can you open paint", {"OPEN_APP"}),
    ("fire up chrome for me", {"OPEN_APP"}),
    ("launch visual studio code", {"OPEN_APP"}),
    ("take a screenshot", {"SYSTEM_SCREENSHOT"}),
    ("grab a picture of my screen", {"SYSTEM_SCREENSHOT", "VISION_ANALYZE_SCREEN"}),
    ("lock my computer", {"SYSTEM_LOCK"}),
    ("I'm stepping away, secure the pc", {"SYSTEM_LOCK"}),
    ("how much battery is left", {"SYSTEM_BATTERY"}),
    ("is my laptop charging", {"SYSTEM_BATTERY"}),
    ("turn the volume up", {"SYSTEM_VOLUME_UP"}),
    ("it's too loud", {"SYSTEM_VOLUME_DOWN", "SYSTEM_VOLUME_MUTE"}),
    ("what's the weather in pune", {"WEATHER_CURRENT", "WEATHER_LOCATION"}),
    ("will it rain tomorrow", {"WEATHER_CURRENT", "WEATHER_LOCATION"}),
    ("remind me to call mom at 6", {"REMIND_ONESHOT"}),
    ("set a timer for 5 minutes", {"TIMER_SET"}),
    ("note that the gym closes at 9", {"NOTE_ADD"}),
    ("add buy milk to my to do list", {"TODO_ADD"}),
    ("play some lofi beats", {"PLAY_MUSIC"}),
    ("tell me a joke", {"JOKE"}),
    ("make it easier for me to see the screen", {"ACCESSIBILITY_ON", "ACCESSIBILITY_WIZARD", "LARGE_TARGET_ON"}),
    ("quiz me on system design", {"START_INTERVIEW"}),
    ("search wikipedia for black holes", {"WEB_SEARCH"}),
    ("what's on my screen", {"VISION_ANALYZE_SCREEN"}),
    ("close this window", {"WINDOW_CLOSE"}),
    ("put notepad on the left half", {"WINDOW_SNAP"}),
    ("what time is it", {"SYSTEM_TIME", "TIME_CHECK"}),
    ("let's play rock paper scissors", {"GAME_RPS"}),
]


def _quiet_dotenv() -> None:
    import logging

    logging.getLogger("dotenv.main").setLevel(logging.ERROR)


def _expect_ok(expect: Any, outcome: dict) -> bool:
    acted = set(outcome["acted"]) | set(outcome["asked"])
    if expect == CHAT:
        return not acted
    return bool(acted & set(expect))


def tokens(_args) -> None:
    import requests

    from nikki.ai import capabilities, llm, smol_brain

    capabilities.warm(block=True)
    said = "can you explain how neural networks learn"
    context = {"mood": "content", "time": "evening"}

    def prompt_tokens(model: str, messages: list[dict]) -> int:
        resp = requests.post("http://127.0.0.1:11434/api/chat", json={
            "model": model, "messages": messages, "stream": False, "options": {"num_predict": 1}}, timeout=300)
        resp.raise_for_status()
        return int(resp.json().get("prompt_eval_count") or 0)

    full = llm.conversation_messages(said, context, [])
    original_note = llm._abilities_note
    llm._abilities_note = lambda _text: ""
    try:
        bare = llm.conversation_messages(said, context, [])
    finally:
        llm._abilities_note = original_note
    gemma = os.getenv("NIKKI_LLM_MODEL", "gemma3:4b") or "gemma3:4b"
    tiny = smol_brain.model_tag()
    rows = [
        ("Gemma, before (no abilities)", gemma, bare),
        ("Gemma, full profile", gemma, full),
        ("Tiny, before (no abilities)", tiny, llm._for_small_model(bare)),
        ("Tiny, lite profile", tiny, llm._for_small_model(full)),
    ]
    print(f"{'prompt':34} {'model':32} {'system chars':>12} {'prompt tokens':>14}")
    for label, model, messages in rows:
        print(f"{label:34} {model:32} {len(messages[0]['content']):>12} {prompt_tokens(model, messages):>14}")


def abilities(_args) -> None:
    from nikki.ai import capabilities
    import nikki.automation.commands

    os.environ["NIKKI_EMBED_MODEL"] = "auto"
    capabilities.warm(block=True)
    if not capabilities.semantic_ready():
        print("The sentence model isn't cached: run scripts/fetch_embed_model.py")
    counts = {"semantic": [0, 0], "lexical": [0, 0]}
    print(f"{'message':48} {'expected':28} {'by meaning':30} {'by words':30}")
    for said, expect in ABILITY_CASES:
        ranked = capabilities.scored(said)
        offered = [a.name for a in capabilities.relevant(said)]
        top = f"{ranked[0][1].name} {ranked[0][0]:.2f}" if ranked else "-"
        lexical = [a.name for a in capabilities._lexical(said, 8)]
        if expect == CHAT:
            sem_ok = not ranked or ranked[0][0] < capabilities.SEMANTIC_SURE
            lex_ok = not lexical
            shown = "CHAT"
        else:
            sem_ok = bool(set(offered) & expect)
            lex_ok = bool(set(lexical) & expect)
            shown = "/".join(sorted(expect))[:27]
        counts["semantic"][0] += sem_ok
        counts["lexical"][0] += lex_ok
        counts["semantic"][1] += 1
        counts["lexical"][1] += 1
        print(f"{said[:47]:48} {shown:28} {('ok ' if sem_ok else 'MISS ') + top:30} "
              f"{('ok ' if lex_ok else 'MISS ') + (lexical[0] if lexical else '-'):30}")
    for name, (ok, total) in counts.items():
        print(f"{name}: {ok}/{total} ({100 * ok / total:.0f}%)")


def router(_args) -> None:
    from nikki.ai import capabilities
    from nikki.ai import request_router as rr
    import nikki.automation.commands
    from nikki.core.intents import REGISTRY

    os.environ["NIKKI_EMBED_MODEL"] = "auto"
    capabilities.warm(block=True)
    model = rr.router_model(refresh=True)
    print(f"router model: {model or 'none'}")
    if not model:
        return
    rr.warm(model).wait(120)
    good = 0
    for said, expect in ABILITY_CASES:
        decision = rr.decide(said, [], timeout=60)
        verdict = rr.verify_choice(said, decision, []) if decision and decision.kind == "tool" else None
        plans = rr.plan_all(said, decision) if decision else []
        intents = {p.intent for p in plans if p.action in ("run", "ask") and p.intent}
        if decision and decision.kind == "tool" and not intents:
            for p in plans:
                if p.command:
                    found = REGISTRY.match(p.command.lower())
                    if found:
                        intents.add(found[0].name)
        if verdict is False:
            intents = set()
        ok = not intents if expect == CHAT else bool(intents & expect)
        good += ok
        picked = "CHAT" if not decision or decision.kind == "chat" else " + ".join(t for t, _a in decision.steps())
        print(f"{'ok  ' if ok else 'MISS'} {said[:44]:45} model: {picked[:28]:29} check: {verdict!s:5} -> "
              f"{', '.join(sorted(intents)) or 'chat'} ({decision.latency_s if decision else 0:.1f}s)")
    print(f"router: {good}/{len(ABILITY_CASES)} ({100 * good / len(ABILITY_CASES):.0f}%)")


@dataclass
class Turn:
    said: str = ""
    heard: str = ""
    confidence: Any = None
    alternatives: list = field(default_factory=list)
    router: str = ""
    check: Any = None
    acted: list = field(default_factory=list)
    asked: list = field(default_factory=list)
    replies: list = field(default_factory=list)
    topic: str = ""
    seconds: float = 0.0


class _State(SimpleNamespace):
    def __getattr__(self, name):
        return None


def _session(brain: str):
    from nikki.ai import llm, router as brain_router, smol_brain
    from nikki.ai import request_router as rr
    from nikki.ai.conversation import ConversationContext
    from nikki.ai.threads import ThreadStore
    from nikki.automation import commands
    from nikki.core.bus import EventBus
    from nikki.core.intents import REGISTRY, ActionResult
    from nikki.interaction import tts

    current: dict[str, Turn] = {"turn": Turn()}
    real_intents = set(commands._CHAT_INTENTS) | set(commands._ANSWER_INTENTS)

    def capture(text, *a, **k):
        if text:
            current["turn"].replies.append(str(text))
            state.conversation.add_assistant(str(text))
        return None

    tts.say = capture
    tts.perform = lambda text, *a, **k: capture(text)
    tts.say_now = capture if hasattr(tts, "say_now") else None

    for name, intent in list(REGISTRY._intents.items()):
        if name in real_intents or intent.handler is None:
            continue

        def dry(state_, text, *a, _name=name, _desc=intent.description, **k):
            current["turn"].acted.append(_name)
            return ActionResult(intent=_name, ok=True, speech=f"(dry run) {_desc}")

        intent.handler = dry

    from nikki.agent import control

    def task(state_, goal, kind=None, **_k):
        current["turn"].acted.append(f"AGENT_TASK: {goal}")
        return True, f"(dry run) task: {goal}"

    control.start = task

    real_decide, real_verify = rr.decide, rr.verify_choice

    def decide(text, history=None, **kw):
        decision = real_decide(text, history, **kw)
        if decision is not None:
            current["turn"].router = "CHAT" if decision.kind == "chat" else " + ".join(
                f"{t}({', '.join(f'{k}={v}' for k, v in (a or {}).items())})" for t, a in decision.steps())
        return decision

    def verify(text, decision, history=None, **kw):
        verdict = real_verify(text, decision, history, **kw)
        current["turn"].check = verdict
        return verdict

    rr.decide, rr.verify_choice = decide, verify

    real_open = ThreadStore.open

    def open_thread(self, kind, question, context=None, *a, **k):
        pending = (context or {}).get("pending_intent") or ""
        current["turn"].asked.append(pending or kind)
        return real_open(self, kind, question, context, *a, **k)

    ThreadStore.open = open_thread

    if brain == "tiny":
        smol = brain_router.Endpoint(smol_brain.base_url(), smol_brain.model_id(), "ollama", True)
        llm._endpoints = lambda: [smol]
        llm._work_endpoints = lambda action: [smol]
        rr.enabled = lambda: False

    bus = EventBus()
    state = _State(muted=False, bus=bus, threads=ThreadStore(), conversation=ConversationContext(path=None),
                   journal=None, orchestrator=None)
    state.threads.attach_bus(bus)
    return state, current, commands


def converse(args) -> None:
    from nikki.ai import capabilities, topic
    from nikki.interaction import stt

    capabilities.warm(block=True)
    state, current, commands = _session(args.brain)
    out = Path(args.out or ROOT / "data" / f"conversation-check-{args.brain}{'-voice' if args.voice else ''}-"
               f"{time.strftime('%Y%m%d-%H%M%S')}.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    print(f"speech recognition: {stt.STT_BACKEND} ({stt._google_language() or 'default locale'})"
          if args.voice else "typed input")
    if args.voice:
        stt.calibrate()
    plan = [("Free conversation", [(None, None)] * args.free)] if args.free else CONVERSATIONS
    matched = total = 0
    with out.open("w", encoding="utf-8") as fh:
        for title, turns in plan:
            print(f"\n=== {title} ===")
            for said, expect in turns:
                current["turn"] = turn = Turn(said=said or "")
                if args.voice:
                    print(f"\nSay: {said}" if said else "\nSay anything:")
                    heard = stt.listen(phrase_time_limit=15, timeout=10, pause_threshold=1.2)
                    turn.heard, turn.confidence = heard or "", stt.last_confidence
                    turn.alternatives = list(getattr(stt, "last_alternatives", []) or [])
                    if not heard:
                        print(f"  (nothing recognised: {stt.last_status})")
                        fh.write(json.dumps({"title": title, **turn.__dict__, "status": stt.last_status}) + "\n")
                        continue
                    text = heard
                else:
                    text = said
                started = time.monotonic()
                commands.handle(text, None, state, source="voice" if args.voice else "typed")
                turn.seconds = round(time.monotonic() - started, 1)
                turn.topic = topic.current(state.conversation.recent_user_text(4))
                outcome = {"acted": turn.acted, "asked": turn.asked}
                ok = None if expect is None else _expect_ok(expect, outcome)
                if ok is not None:
                    total += 1
                    matched += ok
                print(f"You: {said or ''}" + (f"\n  heard: {turn.heard} (confidence {turn.confidence})" if args.voice else ""))
                print(f"  router: {turn.router or '-'}  check: {turn.check}")
                print(f"  acted: {', '.join(turn.acted) or '-'}  asked: {', '.join(turn.asked) or '-'}  topic: {turn.topic or '-'}")
                print(f"  Nikki ({turn.seconds}s): {' '.join(turn.replies)[:400]}")
                if ok is not None:
                    print(f"  {'MATCHED' if ok else 'DID NOT MATCH'} what was meant ({'chat' if expect == CHAT else '/'.join(sorted(expect))})")
                fh.write(json.dumps({"title": title, "expected": None if expect is None else (
                    expect if expect == CHAT else sorted(expect)), "matched": ok, **turn.__dict__}) + "\n")
    if total:
        print(f"\nmatched what was meant: {matched}/{total} ({100 * matched / total:.0f}%)")
    print(f"turn log: {out}")


def main() -> None:
    _quiet_dotenv()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("tokens")
    sub.add_parser("abilities")
    sub.add_parser("router")
    conv = sub.add_parser("converse")
    conv.add_argument("--brain", choices=("gemma", "tiny"), default="gemma")
    conv.add_argument("--voice", action="store_true")
    conv.add_argument("--free", type=int, default=0)
    conv.add_argument("--out")
    args = parser.parse_args()
    {"tokens": tokens, "abilities": abilities, "router": router, "converse": converse}[args.cmd](args)


if __name__ == "__main__":
    main()
