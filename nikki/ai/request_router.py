from __future__ import annotations

import collections
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import requests

from nikki.core import debug_log, settings

OLLAMA_URL = "http://127.0.0.1:11434"
BUDGET_S = 3.0
KEEP_ALIVE = "30m"
GPU_PREFERRED = ("qwen2.5:7b-instruct", "qwen2.5:7b")
CPU_FALLBACK = ("qwen2.5:3b", "qwen2.5:3b-instruct")
GPU_FREE_NEEDED_MB = 5500
_MODEL_TTL_S = 300.0
_HISTORY_TURNS = 4

_EXCLUDED_TOOLS = frozenset({"ask_user", "propose_later"})
_REFERS_RE = re.compile(r"\b(?:that|this|these|those|him|his|her|hers|them|their|there|same)\b", re.IGNORECASE)

SYSTEM_PROMPT = (
    "You decide what Nikki, a Windows desktop assistant, should do with the user's message. "
    "If the message asks Nikki to do something one of the tools can do, call that tool with arguments. "
    "If it asks for several things, call one tool for each thing, in the order asked, at most three. "
    "Never add an action the user did not ask for. "
    "Phrasing does not matter: indirect requests, hints and complaints count ('it's too dark in here' style). "
    "If the message is conversation, a feeling, a story about the user's life, an opinion, or a question you can "
    "answer from general knowledge, call no tool and reply with the single word CHAT. "
    "A message that only mentions a topic (music, weather, an app) without asking for it is CHAT. "
    "A message that says not to do something is CHAT. "
    "Use run_task for jobs with several steps on websites or files: booking, ordering, comparing prices, "
    "researching and summarizing, sorting or renaming many files. "
    "Use web_search when the user asks to search or look something up, or for news, current events, prices, "
    "sports results and recent facts about real people or products. Timeless general knowledge (science, "
    "definitions, how things work, history basics) is CHAT.\n"
    "Examples:\n"
    "'put on some chill music' -> play_music(query='chill music')\n"
    "'fire up chrome' -> open_app(app_name='chrome')\n"
    "'is it going to rain in pune' -> get_weather(city='pune')\n"
    "'it's too quiet' -> control_volume(action='up')\n"
    "'give me a shout at 5 about the report' -> set_reminder(text='the report at 5 pm')\n"
    "'what's lined up for me' -> plan_today()\n"
    "'find me a hotel in manali under 3000 a night' -> run_task(goal='find a hotel in manali under 3000 a night')\n"
    "'move my old pdfs into an archive folder' -> run_task(goal='move my old pdfs into an archive folder')\n"
    "'who is the prime minister of japan' -> web_search(query='prime minister of japan')\n"
    "'open notepad and put it on the right' -> open_app(app_name='notepad'), snap_window(app_name='notepad', side='right')\n"
    "'start some jazz and remind me in an hour to eat' -> play_music(query='jazz'), set_reminder(text='eat in an hour')\n"
    "'jot down that the gym shuts at 9 and put buy shoes on my list' -> add_note(text='the gym shuts at 9'), "
    "add_todo(text='buy shoes')\n"
    "'pull up slack' -> open_app(app_name='slack')\n"
    "'why do cats purr' -> CHAT\n"
    "'i had a long day' -> CHAT\n"
    "'make me laugh' -> CHAT\n"
    "'how do you spell necessary' -> CHAT\n"
    "'my cousin started a bakery' -> CHAT\n"
    "'i don't need any reminders today' -> CHAT"
)


@dataclass
class Decision:
    kind: str
    tool: str = ""
    args: dict = field(default_factory=dict)
    model: str = ""
    latency_s: float = 0.0
    text: str = ""
    calls: list = field(default_factory=list)

    def steps(self) -> list[tuple[str, dict]]:
        return list(self.calls) or ([(self.tool, self.args)] if self.kind == "tool" else [])


_lock = threading.Lock()
_model_cache: tuple[float, str] = (0.0, "")
_warming: set[str] = set()
_recent: collections.deque = collections.deque(maxlen=40)


def enabled() -> bool:
    return settings.get_bool("NIKKI_AI_FIRST")


def route_tools() -> list[dict]:
    from nikki.agent import control as agent_control
    from nikki.ai import planner

    tools = [t for t in planner.TOOL_DEFINITIONS if t["function"]["name"] not in _EXCLUDED_TOOLS]
    tools.append(agent_control.RUN_TASK_TOOL)
    return planner._permitted(tools)


def _installed_models() -> list[str]:
    from nikki.ai import ollama_manager

    return [m.get("name", "") for m in ollama_manager.list_models_detailed()]


def loaded_models() -> list[str]:
    try:
        resp = requests.get(f"{OLLAMA_URL}/api/ps", timeout=1.0)
        resp.raise_for_status()
        return [m.get("name", "") for m in resp.json().get("models", [])]
    except Exception:
        return []


def gpu_free_mb() -> int:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return 0
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        out = subprocess.run(
            [exe, "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, creationflags=flags,
        ).stdout
        return max(int(line.strip()) for line in out.splitlines() if line.strip())
    except Exception:
        return 0


def _same(a: str, b: str) -> bool:
    a, b = a.lower(), b.lower()
    return a == b or a == f"{b}:latest" or b == f"{a}:latest"


def pick_model(installed: list[str], loaded: list[str], free_mb: int) -> str:
    forced = settings.get_str("NIKKI_ROUTER_MODEL")
    if forced:
        return "" if forced.lower() in ("off", "none", "0") else forced
    for name in GPU_PREFERRED:
        if any(_same(name, i) for i in installed):
            if any(_same(name, m) for m in loaded) or free_mb >= GPU_FREE_NEEDED_MB:
                return name
    if settings.get_bool("NIKKI_AI_FIRST_SMALL"):
        for name in CPU_FALLBACK:
            if any(_same(name, i) for i in installed):
                return name
    return ""


def router_model(refresh: bool = False) -> str:
    global _model_cache
    with _lock:
        stamp, cached = _model_cache
        if not refresh and time.monotonic() - stamp < _MODEL_TTL_S:
            return cached
    try:
        loaded = loaded_models()
        name = pick_model(_installed_models(), loaded, 0 if loaded and _preferred_loaded(loaded) else gpu_free_mb())
    except Exception:
        name = ""
    with _lock:
        _model_cache = (time.monotonic(), name)
    return name


def _preferred_loaded(loaded: list[str]) -> bool:
    return any(_same(p, m) for p in GPU_PREFERRED for m in loaded)


def warm(model: str | None = None) -> None:
    name = model or router_model()
    if not name:
        return
    with _lock:
        if name in _warming:
            return
        _warming.add(name)

    def _run() -> None:
        try:
            requests.post(f"{OLLAMA_URL}/api/generate", json={"model": name, "keep_alive": KEEP_ALIVE}, timeout=120)
            debug_log.log("ai_router", action="warmed", model=name)
        except Exception as exc:
            debug_log.log("ai_router", action="warm_failed", model=name, error=str(exc))
        finally:
            with _lock:
                _warming.discard(name)

    threading.Thread(target=_run, name="ai-router-warm", daemon=True).start()


def _messages(text: str, history: Optional[list[dict]]) -> list[dict]:
    if not _REFERS_RE.search(text):
        history = None
    turns = []
    for msg in (history or [])[-(_HISTORY_TURNS + 1):]:
        role, content = msg.get("role"), msg.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            turns.append((role, " ".join(content.split())[:200]))
    if turns and turns[-1][0] == "user" and turns[-1][1].lower() == " ".join(text.split()).lower():
        turns.pop()
    if not turns:
        return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": text}]
    lines = "\n".join(f"{'User' if role == 'user' else 'Nikki'}: {content}" for role, content in turns)
    content = (
        "Earlier conversation, already handled. Use it only to resolve words like it, that, him, her or there "
        f"in the new message; never act on it:\n{lines}\n\nNew message, decide only about this: {text}"
    )
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": content}]


def _ollama_chat(model: str, messages: list[dict], tools: list[dict], timeout: float) -> dict:
    resp = requests.post(
        f"{OLLAMA_URL}/api/chat",
        json={
            "model": model, "messages": messages, "tools": tools, "stream": False, "keep_alive": KEEP_ALIVE,
            "options": {"temperature": 0, "num_predict": 120},
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    return resp.json().get("message") or {}


def parse_all(message: dict, names: set[str]) -> list[tuple[str, dict]]:
    from nikki.ai import planner

    calls = message.get("tool_calls") or []
    if not calls and message.get("content"):
        calls, _ = planner._extract_embedded_tool_calls(str(message["content"]), names)
    picked = []
    for call in calls:
        fn = call.get("function") or {}
        picked.append((str(fn.get("name", "")), planner._parse_tool_args(fn.get("arguments"))))
    return picked


def parse(message: dict, names: set[str]) -> Optional[tuple[str, dict]]:
    picked = parse_all(message, names)
    return picked[0] if picked else None


def decide(
    text: str,
    history: Optional[list[dict]] = None,
    *,
    model: Optional[str] = None,
    timeout: float = BUDGET_S,
    chat_fn: Callable[[str, list[dict], list[dict], float], dict] = _ollama_chat,
    require_loaded: bool = True,
) -> Optional[Decision]:
    name = model if model is not None else router_model()
    if not name:
        return None
    if require_loaded and chat_fn is _ollama_chat and not any(_same(name, m) for m in loaded_models()):
        warm(name)
        _note(text, "not_loaded", "", 0.0, name)
        return None
    tools = route_tools()
    names = {t["function"]["name"] for t in tools}
    started = time.monotonic()
    try:
        message = chat_fn(name, _messages(text, history), tools, timeout)
    except Exception as exc:
        debug_log.log("ai_router", action="error", model=name, error=type(exc).__name__)
        _note(text, "error", "", time.monotonic() - started, name)
        return None
    latency = time.monotonic() - started
    picked = parse_all(message, names)
    known = [(tool, args) for tool, args in picked if tool in names]
    if not picked:
        decision = Decision("chat", model=name, latency_s=latency, text=text)
    elif not known:
        _note(text, "unknown_tool", picked[0][0], latency, name)
        return None
    else:
        decision = Decision("tool", known[0][0], known[0][1], name, latency, text, calls=known[:3])
    tools_label = " + ".join(tool for tool, _args in decision.calls) or decision.tool
    _note(text, decision.kind, tools_label, latency, name, decision.args)
    return decision


def _note(text: str, kind: str, tool: str, latency: float, model: str, args: Optional[dict] = None) -> None:
    entry = {"at": time.time(), "text": text[:120], "kind": kind, "tool": tool, "args": args or {},
             "ms": int(latency * 1000), "model": model, "outcome": ""}
    with _lock:
        _recent.append(entry)
    debug_log.log("ai_router", action="decision", kind=kind, tool=tool, ms=entry["ms"], model=model)


def _mark_outcome(text: str, outcome: str) -> None:
    with _lock:
        for entry in reversed(_recent):
            if entry["text"] == text[:120]:
                entry["outcome"] = outcome
                return


def recent() -> list[dict]:
    with _lock:
        return [dict(e) for e in reversed(_recent)]


def pre_route(lowered: str) -> Optional[str]:
    from nikki.agent import goals
    from nikki.ai import social_cues
    from nikki.automation import commands
    from nikki.core.intents import REGISTRY

    matched = REGISTRY.match(lowered)
    if matched is not None and not commands._keyword_overreach(lowered):
        name = matched[0].name
        if name not in commands._CHAT_INTENTS and (
            len(lowered.split()) <= 3 or commands._closest_command(lowered, cutoff=0.9) is not None
        ):
            return "fast"
    if social_cues.classify(lowered) and not goals.wants_action(lowered):
        return "social"
    return None


ASK_FIRST = frozenset({
    "REMIND_ONESHOT", "REMIND_RECURRING", "TIMER_SET", "NOTE_ADD", "TODO_ADD", "REMEMBER_FACT", "SET_USER_GOAL",
    "AGENT_TASK", "WEB_GOAL", "TERMINAL_EXECUTE", "START_INTERVIEW", "PRACTICE_WEAK_TOPIC", "SYSTEM_LOCK",
    "WINDOW_CLOSE", "DESKTOP_BROWSER_CLOSE_TAB", "FOCUS_MODE",
})
RUN_WITHOUT_ASK = frozenset({"OPEN_APP"})
_ASK_WORDING = {
    "REMEMBER_FACT": "remember that",
    "AGENT_TASK": "start that as a task",
    "WEB_GOAL": "start that as a task",
    "TERMINAL_EXECUTE": "run that in the terminal",
}


@dataclass(frozen=True)
class Plan:
    action: str
    intent: str = ""
    command: str = ""


def command_for(tool: str, args: dict) -> str:
    from nikki.ai.planner import AIPlanner

    return AIPlanner(state=None)._map_tool_to_command(tool, args)


def intent_for(tool: str, args: dict) -> Optional[str]:
    from nikki.core.intents import REGISTRY

    command = command_for(tool, args)
    matched = REGISTRY.match(command) if command else None
    return matched[0].name if matched else None


def _keywords_agree(spoken_text: str, intent_name: str) -> bool:
    from nikki.automation import commands
    from nikki.core.intents import REGISTRY

    lowered = spoken_text.lower().strip()
    matched = REGISTRY.match(lowered)
    return matched is not None and matched[0].name == intent_name and not commands._keyword_overreach(lowered)


_TIME_ONLY_RE = re.compile(
    r"\b(?:today|tomorrow(?:'s)?|tonight|later|time|date|minutes?|hours?|o'?clock|\d{1,2}(?::\d\d)? ?(?:am|pm))\b")


_REMINDER_CUE_RE = re.compile(
    r"\b(?:don'?t let me forget|nudge me|ping me|wake me|heads.?up|count ?down|give me a shout|"
    r"(?:tell|let) me (?:know )?(?:at|in|when|on)|alert me|buzz me)\b")
_REMINDER_INTENTS = frozenset({"REMIND_ONESHOT", "REMIND_RECURRING", "TIMER_SET"})
_LIST_CUE_RE = re.compile(
    r"^(?:please |can you |could you )?(?:add|put|jot|note|write down|save|stick|remember that)\b")
_LIST_INTENTS = frozenset({"NOTE_ADD", "TODO_ADD", "REMEMBER_FACT"})
_ABOUT_SOMEONE_ELSE_RE = re.compile(
    r"^(?:my|his|her|their|our) (?:\w+ ){1,2}(?:keeps?|kept|always|never|is|was|were|has|had|used to)\b")


def asked_to_act(lowered: str, intent_name: str = "") -> bool:
    from nikki.agent import goals

    if _ABOUT_SOMEONE_ELSE_RE.search(lowered.strip()):
        return False
    if intent_name in _REMINDER_INTENTS and _REMINDER_CUE_RE.search(lowered):
        return True
    if intent_name in _LIST_INTENTS and _LIST_CUE_RE.search(lowered.strip()):
        return True
    return goals.wants_action(_TIME_ONLY_RE.sub(" ", lowered))


def needs_asking(intent: Any) -> bool:
    from nikki.core.intents import Risk

    return intent.name in ASK_FIRST or (intent.risk != Risk.LOW and intent.name not in RUN_WITHOUT_ASK)


_CLAUSE_RE = re.compile(r",|;|\band then\b|\bthen\b|\band\b|\bafter\b")


def _named_in_a_clause(spoken_text: str, intent_name: str) -> bool:
    return any(_keywords_agree(part.strip(), intent_name) for part in _CLAUSE_RE.split(spoken_text.lower()) if part.strip())


def plan(spoken_text: str, decision: Decision) -> Plan:
    from nikki.core.intents import REGISTRY, Risk

    if decision.kind != "tool":
        return Plan("chat")
    command = command_for(decision.tool, decision.args)
    matched = REGISTRY.match(command) if command else None
    if matched is None:
        return Plan("unmapped", command=command)
    intent = matched[0]
    if intent.risk == Risk.HIGH:
        return Plan("high_risk", intent.name, command)
    if needs_asking(intent) and not asked_to_act(spoken_text.lower(), intent.name) and not _keywords_agree(spoken_text, intent.name):
        return Plan("ask", intent.name, command)
    return Plan("run", intent.name, command)


def ask_question(intent: Any) -> str:
    wording = _ASK_WORDING.get(intent.name)
    if wording is None:
        desc = (intent.description or intent.name.replace("_", " ")).strip().rstrip(".")
        wording = desc[:1].lower() + desc[1:]
    return f"Do you want me to {wording}?"


def _ask_first(state: Any, plan_: Plan, browser: Any, source: str) -> None:
    from nikki.ai import threads
    from nikki.core.intents import REGISTRY
    from nikki.interaction import tts

    intent = REGISTRY.get(plan_.intent)
    matched = REGISTRY.match(plan_.command)
    question = ask_question(intent)
    store = getattr(state, "threads", None)
    if store is not None:
        store.open(threads.CONFIRM, question, context={
            "pending_intent": plan_.intent, "text": plan_.command, "source": source,
            "match_info": matched[1] if matched else {}, "browser": browser,
        })
    tts.say(question)


def plan_all(spoken_text: str, decision: Decision) -> list[Plan]:
    if decision.kind != "tool":
        return [Plan("chat")]
    from nikki.core.intents import REGISTRY

    plans, seen = [], set()
    for i, (tool, args) in enumerate(decision.steps()):
        step = plan(spoken_text, Decision("tool", tool, args))
        if i and step.action == "run" and needs_asking(REGISTRY.get(step.intent)) \
                and not _named_in_a_clause(spoken_text, step.intent):
            step = Plan("ask", step.intent, step.command)
        key = (step.action, step.command)
        if key not in seen:
            seen.add(key)
            plans.append(step)
    return plans


def route(state: Any, spoken_text: str, history: Optional[list[dict]] = None, browser: Any = None,
          source: str = "voice") -> bool:
    if not enabled():
        return False
    lowered = spoken_text.lower().strip()
    if pre_route(lowered) is not None:
        return False
    decision = decide(spoken_text, history)
    if decision is None:
        return False
    plans = plan_all(spoken_text, decision)
    if any(p.action == "high_risk" for p in plans):
        _mark_outcome(spoken_text, "high_risk")
        return False
    plans = [p for p in plans if p.action in ("run", "ask")]
    if not plans:
        _mark_outcome(spoken_text, "chat" if decision.kind == "chat" else "unmapped")
        return False
    if plans[0].action == "ask":
        _mark_outcome(spoken_text, "ask")
        _ask_first(state, plans[0], browser, source)
        return True
    runnable = []
    for p in plans:
        if p.action != "run":
            break
        runnable.append(p)
    later_ask = plans[len(runnable)] if len(runnable) < len(plans) else None
    from nikki.agent import everyday

    results = everyday.run_steps(state, [(p.intent, p.command) for p in runnable], browser=browser, source=source)
    if not results or (len(runnable) == 1 and results[0].detail == "no command matched"):
        _mark_outcome(spoken_text, "no_match")
        return False
    _mark_outcome(spoken_text, " + ".join(r.status for r in results))
    if later_ask is not None and all(r.status in ("ok", "unknown", "unchecked", "retried") for r in results):
        _ask_first(state, later_ask, browser, source)
    journal = getattr(state, "journal", None)
    if journal is not None:
        journal.record("action", f"ai router {decision.tool}", {
            "intent": "ai_router", "tools": [t for t, _a in decision.steps()],
            "commands": [p.command for p in runnable], "results": [r.status for r in results],
            "ms": int(decision.latency_s * 1000)})
    return True
