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
    "If the message asks Nikki to do something one of the tools can do, call exactly one tool with arguments. "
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


def parse(message: dict, names: set[str]) -> Optional[tuple[str, dict]]:
    from nikki.ai import planner

    calls = message.get("tool_calls") or []
    if not calls and message.get("content"):
        calls, _ = planner._extract_embedded_tool_calls(str(message["content"]), names)
    if not calls:
        return None
    fn = calls[0].get("function") or {}
    return str(fn.get("name", "")), planner._parse_tool_args(fn.get("arguments"))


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
    picked = parse(message, names)
    if picked is None:
        decision = Decision("chat", model=name, latency_s=latency, text=text)
    elif picked[0] not in names:
        _note(text, "unknown_tool", picked[0], latency, name)
        return None
    else:
        decision = Decision("tool", picked[0], picked[1], name, latency, text)
    _note(text, decision.kind, decision.tool, latency, name, decision.args)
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


def plan(spoken_text: str, decision: Decision) -> Plan:
    from nikki.agent import goals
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
    needs_ask = intent.name in ASK_FIRST or (intent.risk != Risk.LOW and intent.name not in RUN_WITHOUT_ASK)
    if needs_ask and not goals.wants_action(spoken_text.lower()) and not _keywords_agree(spoken_text, intent.name):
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
    step = plan(spoken_text, decision)
    _mark_outcome(spoken_text, step.action)
    if step.action == "ask":
        _ask_first(state, step, browser, source)
        return True
    if step.action != "run":
        return False
    from nikki.core.intents import REGISTRY

    res = REGISTRY.dispatch(state, step.command, browser=browser, source=source)
    if res is None:
        _mark_outcome(spoken_text, "no_match")
        return False
    journal = getattr(state, "journal", None)
    if journal is not None:
        journal.record("action", f"ai router {decision.tool}", {"intent": "ai_router", "tool": decision.tool,
                                                               "command": step.command,
                                                               "ms": int(decision.latency_s * 1000)})
    return True

