from __future__ import annotations

import collections
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import requests

from nikki.ai import ollama_client
from nikki.core import debug_log, resources, settings
from nikki.core.child_env import child_env

OLLAMA_URL = "http://127.0.0.1:11434"
BUDGET_S = 3.0
KEEP_ALIVE = "5m"
GPU_PREFERRED = ("qwen2.5:7b-instruct", "qwen2.5:7b")
CPU_FALLBACK = ("qwen2.5:3b", "qwen2.5:3b-instruct")
GPU_FREE_NEEDED_MB = 5500
_MODEL_TTL_S = 300.0
_HISTORY_TURNS = 4
_NUM_PREDICT = 120
_MIN_NUM_CTX = 1024
_CONTEXT_WARN_RATIO = 0.85
_BUDGET_MARGIN_TOKENS = 128

_EXCLUDED_TOOLS = frozenset({"ask_user", "propose_later"})
_REFERS_RE = re.compile(r"\b(?:it|that|this|these|those|him|his|her|hers|them|their|there|same)\b", re.IGNORECASE)
_SHORTLIST_DEFAULT_LIMIT = 12
_SHORTLIST_MIN_LIMIT = 4
_SHORTLIST_FALSE = frozenset({"0", "false", "no", "off"})
_SHORTLIST_PINNED = frozenset({"use_skill", "run_task", "run_web_task"})
_SHORTLIST_TOKEN_RE = re.compile(r"[a-z0-9]+")
_CLAUSE_SPLIT_RE = re.compile(r"\s*(?:[,;]|\band then\b|\bafter that\b|\bthen\b|\band\b|\balso\b|\bplus\b)\s*", re.IGNORECASE)


def request_clauses(text: str) -> list[str]:
    """The separate asks in one message ("open x and remind me y" is two)."""
    return [part for part in _CLAUSE_SPLIT_RE.split(text or "") if part and part.strip()]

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
    "Use use_skill for any other Nikki ability listed in its description: pick the ability by name and word the "
    "command like that ability's example. Only call it when the user asks for that ability. "
    "Use web_search when the user asks to search or look something up, or for news, current events, prices, "
    "sports results and recent facts about real people or products. Timeless general knowledge (science, "
    "definitions, how things work, history basics) is CHAT.\n"
    "Examples:\n"
    "'put on some chill music' -> play_music(query='chill music')\n"
    "'fire up chrome' -> open_app(app_name='chrome')\n"
    "'is it going to rain in pune' -> get_weather(city='pune')\n"
    "'it's too quiet' -> control_volume(action='up')\n"
    "'give me a shout at 5 about the report' -> set_reminder(text='about the report', when='at 5')\n"
    "'remind me to call rahul tomorrow about accesshub' -> set_reminder(text='call rahul about accesshub', when='tomorrow')\n"
    "'what's lined up for me' -> plan_today()\n"
    "'find me a hotel in manali under 3000 a night' -> run_task(goal='find a hotel in manali under 3000 a night')\n"
    "'move my old pdfs into an archive folder' -> run_task(goal='move my old pdfs into an archive folder')\n"
    "'who is the prime minister of japan' -> web_search(query='prime minister of japan')\n"
    "'open notepad and put it on the right' -> open_app(app_name='notepad'), snap_window(app_name='notepad', side='right')\n"
    "'start some jazz and remind me in an hour to eat' -> play_music(query='jazz'), set_reminder(text='eat', when='in an hour')\n"
    "'jot down that the gym shuts at 9 and put buy shoes on my list' -> add_note(text='the gym shuts at 9'), "
    "add_todo(text='buy shoes')\n"
    "'pull up slack' -> open_app(app_name='slack')\n"
    "'can you open calculator' -> open_app(app_name='calculator')\n"
    "'quiz me on react hooks' -> start_interview(topic='react hooks')\n"
    "'will it be sunny this weekend' -> get_weather(city='')\n"
    "'make a note that the gym shuts at 9' -> add_note(text='the gym shuts at 9')\n"
    "'i had a rough day at work' -> CHAT\n"
    "'why do cats purr' -> CHAT\n"
    "'i had a long day' -> CHAT\n"
    "'make me laugh' -> CHAT\n"
    "'how do you spell necessary' -> CHAT\n"
    "'my cousin started a bakery' -> CHAT\n"
    "'i don't need any reminders today' -> CHAT\n"
    "'give me some options and i will pick the topic' -> CHAT\n"
    "'can we just talk about something' -> CHAT\n"
    "'tell me the complete history of ai like a story' -> CHAT\n"
    "'check in the wikipedia about black holes' -> web_search(query='black holes', site='wikipedia')\n"
    "The message comes from speech recognition. If a word in it makes no sense next to the conversation topic, "
    "it was probably misheard: use the topic's meaning in tool arguments."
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
_warming: dict[str, "WarmJob"] = {}
_seen_loaded: tuple[float, Optional[list[str]]] = (0.0, None)
_recent: collections.deque = collections.deque(maxlen=40)


def enabled() -> bool:
    return settings.get_bool("NIKKI_AI_FIRST")


def route_tools() -> list[dict]:
    from nikki.agent import control as agent_control
    from nikki.ai import planner

    tools = [t for t in planner.TOOL_DEFINITIONS if t["function"]["name"] not in _EXCLUDED_TOOLS]
    tools.append(agent_control.RUN_TASK_TOOL)
    return planner._permitted(tools)


def _shortlist_enabled() -> bool:
    raw = os.getenv("NIKKI_ROUTER_SHORTLIST", "").strip().lower()
    if not raw:
        return True
    return raw not in _SHORTLIST_FALSE


def _shortlist_limit(limit: int | None) -> int:
    if limit is not None:
        return max(_SHORTLIST_MIN_LIMIT, int(limit))
    raw = os.getenv("NIKKI_ROUTER_SHORTLIST_LIMIT", "").strip()
    if raw:
        try:
            parsed = int(raw)
            if parsed >= _SHORTLIST_MIN_LIMIT:
                return parsed
        except ValueError:
            pass
    return _SHORTLIST_DEFAULT_LIMIT


def _shortlist_tokens(text: str) -> set[str]:
    from nikki.ai import topic

    return {
        tok for tok in _SHORTLIST_TOKEN_RE.findall((text or "").lower())
        if len(tok) > 1 and tok not in topic._STOP
    }


def _param_text(schema: Any) -> str:
    if not isinstance(schema, dict):
        return ""
    parts: list[str] = []
    props = schema.get("properties")
    if isinstance(props, dict):
        for key, prop in props.items():
            parts.append(str(key).replace("_", " "))
            if isinstance(prop, dict):
                enum_vals = prop.get("enum")
                if isinstance(enum_vals, list):
                    parts.extend(str(v) for v in enum_vals if v is not None)
                if "properties" in prop or "items" in prop:
                    parts.append(_param_text(prop))
    items = schema.get("items")
    if isinstance(items, dict):
        parts.append(_param_text(items))
    return " ".join(parts)


def _semantic_abilities(text: str, context: str) -> list[tuple[float, set[str]]]:
    try:
        from nikki.ai import capabilities

        if not capabilities.semantic_ready():
            return []
        ranked = capabilities.scored(text, context)
        offer = capabilities.SEMANTIC_OFFER
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.request_router:194", _nikki_exc)
        return []
    out: list[tuple[float, set[str]]] = []
    for score, ability in ranked[:8]:
        if score < offer:
            break
        label = f"{ability.name.replace('_', ' ')} {ability.description}"
        tokens = _shortlist_tokens(label)
        if tokens:
            out.append((float(score), tokens))
    return out


def _score_tool(
    tool: dict,
    q_tokens: set[str],
    sem_abilities: list[tuple[float, set[str]]],
) -> float:
    fn = tool.get("function") if isinstance(tool, dict) else None
    if not isinstance(fn, dict):
        return 0.0
    name_text = str(fn.get("name") or "").replace("_", " ").lower()
    desc_text = str(fn.get("description") or "").lower()
    param_text = _param_text(fn.get("parameters")).lower()
    name_tokens = _shortlist_tokens(name_text)
    desc_tokens = _shortlist_tokens(desc_text)
    param_tokens = _shortlist_tokens(param_text)

    score = 0.0
    for tok in q_tokens:
        if tok in name_tokens:
            score += 6.0
        elif len(tok) >= 4 and tok in name_text:
            score += 4.0
        if tok in param_tokens:
            score += 3.0
        elif len(tok) >= 4 and tok in param_text:
            score += 1.0
        if tok in desc_tokens:
            score += 2.0
        elif len(tok) >= 4 and tok in desc_text:
            score += 1.0

    if sem_abilities:
        best_sem = 0.0
        for ab_score, ab_tokens in sem_abilities:
            name_hits = len(ab_tokens & name_tokens)
            desc_hits = len(ab_tokens & desc_tokens)
            if name_hits or desc_hits:
                bonus = ab_score * (2.0 * name_hits + 0.5 * desc_hits)
                if bonus > best_sem:
                    best_sem = bonus
        score += min(5.0, best_sem)

    return score


def _names_tool(tool: dict, q_tokens: set[str]) -> bool:
    fn = tool.get("function") if isinstance(tool, dict) else None
    if not isinstance(fn, dict):
        return False
    name_text = str(fn.get("name") or "").replace("_", " ").lower()
    name_tokens = _shortlist_tokens(name_text)
    param_tokens = _shortlist_tokens(_param_text(fn.get("parameters")).lower())
    return any(
        tok in name_tokens or tok in param_tokens or (len(tok) >= 4 and tok in name_text)
        for tok in q_tokens
    )


_RARE_WORD_TOOLS = 2


def _rare_description_words(tools: list[dict]) -> set[str]:
    seen: dict[str, int] = {}
    for tool in tools:
        fn = tool.get("function") if isinstance(tool, dict) else None
        for tok in _shortlist_tokens(str((fn or {}).get("description") or "")):
            seen[tok] = seen.get(tok, 0) + 1
    return {tok for tok, count in seen.items() if count <= _RARE_WORD_TOOLS and len(tok) >= 3}


def _every_clause_named(text: str, tools: list[dict]) -> bool:
    pinned = [t for t in tools if str(((t.get("function") or {}) if isinstance(t, dict) else {}).get("name") or "")
              in _SHORTLIST_PINNED]
    rare = _rare_description_words(tools)
    for clause in request_clauses(text):
        tokens = _shortlist_tokens(clause)
        if not tokens:
            continue
        if tokens & rare:
            continue
        if any(_names_tool(tool, tokens) for tool in tools):
            continue
        if any(_score_tool(tool, tokens, []) > 0 for tool in pinned):
            continue
        return False
    return True


def shortlist_tools(
    text: str,
    tools: list[dict],
    *,
    context: str = "",
    limit: int | None = None,
) -> list[dict]:
    """Deterministically narrow router tools while keeping original order and recall safety."""
    if not _shortlist_enabled():
        return tools
    cap = _shortlist_limit(limit)
    if not tools or len(tools) <= cap:
        return tools
    cleaned = (text or "").strip()
    if not cleaned:
        return tools
    if (context or "").strip() and _REFERS_RE.search(cleaned):
        return tools
    q_tokens = _shortlist_tokens(cleaned)
    sem_abilities = _semantic_abilities(cleaned, context)
    if not q_tokens and not sem_abilities:
        return tools

    pinned: list[int] = []
    scored: list[tuple[float, int]] = []
    best = 0.0
    for idx, tool in enumerate(tools):
        fn = tool.get("function") if isinstance(tool, dict) else None
        name = str((fn or {}).get("name") or "")
        score = _score_tool(tool, q_tokens, sem_abilities)
        best = max(best, score)
        if name in _SHORTLIST_PINNED:
            pinned.append(idx)
            continue
        scored.append((score, idx))

    if not scored or best <= 0.0:
        return tools
    if not _every_clause_named(cleaned, tools):
        return tools

    keep = set(pinned[:cap])
    remaining = max(0, cap - len(keep))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    for _s, idx in scored[:remaining]:
        keep.add(idx)
    return [tools[idx] for idx in sorted(keep)]


def _installed_models() -> list[str]:
    return [m.get("name", "") for m in ollama_client.list_models_detailed()]


def loaded_models() -> list[str]:
    try:
        resp = requests.get(f"{OLLAMA_URL}/api/ps", timeout=1.0)
        resp.raise_for_status()
        return [m.get("name", "") for m in resp.json().get("models", [])]
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.request_router:352", _nikki_exc)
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
            env=child_env(nikki_settings=False),
        ).stdout
        return max(int(line.strip()) for line in out.splitlines() if line.strip())
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.request_router:368", _nikki_exc)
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
    global _seen_loaded
    loaded: Optional[list[str]] = None
    try:
        loaded = loaded_models()
        name = pick_model(_installed_models(), loaded, 0 if loaded and _preferred_loaded(loaded) else gpu_free_mb())
    except Exception:
        name = ""
    with _lock:
        _model_cache = (time.monotonic(), name)
        if loaded is not None:
            _seen_loaded = (time.monotonic(), list(loaded))
    return name


def _preferred_loaded(loaded: list[str]) -> bool:
    return any(_same(p, m) for p in GPU_PREFERRED for m in loaded)


def keep_alive() -> str:
    """Ollama keep_alive duration for the request router (override or profile)."""
    raw = os.getenv("NIKKI_ROUTER_KEEP_ALIVE", "").strip()
    if raw:
        return raw
    return resources.execution_profile().router_keep_alive


def evict(model: Optional[str] = None, *, timeout: float = 3.0) -> bool:
    """Safely ask Ollama to unload a router model immediately. Never raises."""
    try:
        name = (model if model is not None else router_model()).strip()
    except Exception as exc:
        debug_log.log("ai_router", action="evict_failed", model=model or "", error=type(exc).__name__)
        return False
    if not name:
        return False
    try:
        resp = requests.post(
            f"{OLLAMA_URL}/api/generate",
            json={"model": name, "keep_alive": 0},
            timeout=timeout,
        )
        resp.raise_for_status()
        debug_log.log("ai_router", action="evicted", model=name)
        return True
    except Exception as exc:
        debug_log.log("ai_router", action="evict_failed", model=name, error=type(exc).__name__)
        return False


WARM_TIMEOUT_S = 120.0
MIN_WARM_HOLD = "1m"
_ZERO_DURATION_RE = re.compile(r"0+(?:\.0+)?(?:ms|s|m|h)?")


class WarmJob(threading.Event):
    """One router warm-up: set when it ends; ok and reason say how it ended."""

    def __init__(self, model: str, forced: bool) -> None:
        super().__init__()
        self.model = model
        self.forced = forced
        self.ok: Optional[bool] = None
        self.reason = ""
        self.keep_alive = ""

    def finish(self, ok: bool, reason: str) -> None:
        if self.is_set():
            return
        self.ok, self.reason = ok, reason
        self.set()


def warm_hold() -> str:
    """How long a warmed router stays loaded: the profile's keep-alive, or a
    short hold when that is zero, since loading for zero time loads nothing."""
    ka = keep_alive()
    return MIN_WARM_HOLD if _ZERO_DURATION_RE.fullmatch(ka.strip().lower()) else ka


def _startup_warm_blocker(name: str) -> str:
    """Why a startup warm-up should not load `name`, or "" when it fits.

    router_model() picks a GPU model only when it is loaded or the card has
    room (pick_model), so any other pick (the CPU fallback, a forced model)
    loads on first use instead. The loaded list is the one router_model()
    just read, so the check costs no extra request."""
    if not any(_same(name, p) for p in GPU_PREFERRED):
        return "no room for the router on the graphics card; it loads on first use"
    with _lock:
        stamp, seen = _seen_loaded
    if seen is None or time.monotonic() - stamp > _MODEL_TTL_S:
        return ""
    loaded = [m for m in seen if m]
    if any(_same(name, m) for m in loaded):
        return "already loaded"
    if loaded and len(loaded) >= max(1, int(resources.execution_profile().max_loaded_models)):
        return f"would unload {loaded[0]}"
    return ""


def _load_failure(exc: BaseException) -> str:
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "Ollama is not running"
    if isinstance(exc, requests.exceptions.Timeout):
        return f"Ollama did not finish loading within {int(WARM_TIMEOUT_S)} s"
    if isinstance(exc, requests.exceptions.HTTPError):
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status == 404:
            return "the model is not installed in Ollama"
        return f"Ollama answered {status}" if status else "Ollama refused the request"
    return str(exc) or type(exc).__name__


def _run_warm(job: WarmJob, key: str) -> None:
    try:
        try:
            from nikki.ai import capabilities

            capabilities.warm()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("ai.request_router:517", _nikki_exc)
        name = job.model or router_model()
        job.model = name
        if not name:
            job.finish(False, "no router model fits this PC yet")
            debug_log.log("ai_router", action="warm", status="no_model", forced=job.forced)
            return
        if not job.forced:
            blocker = _startup_warm_blocker(name)
            if blocker == "already loaded":
                job.finish(True, blocker)
                debug_log.log("ai_router", action="warm", status="already_loaded", model=name)
                return
            if blocker:
                job.finish(False, blocker)
                debug_log.log("ai_router", action="warm", status="skipped", model=name, reason=blocker)
                return
        hold = warm_hold()
        job.keep_alive = hold
        ollama_client.note_used(OLLAMA_URL, name)
        try:
            resp = requests.post(
                f"{OLLAMA_URL}/api/generate", json={"model": name, "keep_alive": hold}, timeout=WARM_TIMEOUT_S,
            )
            resp.raise_for_status()
            try:
                body = resp.json()
            except Exception:
                body = None
            if isinstance(body, dict) and body.get("error"):
                raise RuntimeError(str(body["error"]))
        except Exception as exc:
            reason = _load_failure(exc)
            job.finish(False, reason)
            debug_log.log("ai_router", action="warm", status="failed", model=name, reason=reason, forced=job.forced)
            return
        job.finish(True, f"loaded, kept for {hold}")
        debug_log.log("ai_router", action="warm", status="loaded", model=name, keep_alive=hold, forced=job.forced)
    except Exception as exc:
        job.finish(False, type(exc).__name__)
        debug_log.log("ai_router", action="warm", status="failed", model=job.model, reason=type(exc).__name__)
    finally:
        job.finish(False, "warm-up stopped")
        with _lock:
            if _warming.get(key) is job:
                del _warming[key]


def warm(model: str | None = None, *, force: bool = False) -> WarmJob | None:
    """Load the router model in Ollama on a background thread.

    Startup calls (force=False) follow the profile's warm_router_on_startup
    and load only a GPU-picked model that does not unload another one.
    force=True is an explicit request (the Hub's Load now, a decision that
    needs the model) and always tries. Returns None when the profile
    defers the warm-up, else the WarmJob; it never blocks the caller."""
    if not force:
        profile = resources.execution_profile()
        if not profile.warm_router_on_startup:
            debug_log.log("ai_router", action="warm", status="deferred", model=model or "", profile=profile.name)
            return None
    name = (model or "").strip()
    key = name or "*"
    with _lock:
        running = _warming.get(key)
        if running is not None and not running.is_set() and (running.forced or not force):
            return running
        job = WarmJob(name, force)
        _warming[key] = job
    threading.Thread(target=_run_warm, args=(job, key), name="ai-router-warm", daemon=True).start()
    return job


def context_tokens() -> int:
    """Explicit Ollama context window for the router (profile-aware)."""
    raw = os.getenv("NIKKI_ROUTER_NUM_CTX", "").strip()
    if raw:
        try:
            parsed = int(raw)
            if parsed >= _MIN_NUM_CTX:
                return parsed
        except ValueError:
            pass
    return resources.execution_profile().router_num_ctx


def _estimate_tokens(value: Any) -> int:
    """Conservative char-based token estimate (no tokenizer dependency)."""
    if value is None:
        return 0
    if isinstance(value, str):
        chars = len(value)
    else:
        chars = len(json.dumps(value, ensure_ascii=False))
    return math.ceil(chars / 4)


def _build_messages(text: str, topic_line: str, turns: list[tuple[str, str]]) -> list[dict]:
    if not turns:
        content = f"{topic_line}New message, decide only about this: {text}" if topic_line else text
        return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": content}]
    lines = "\n".join(f"{'User' if role == 'user' else 'Nikki'}: {content}" for role, content in turns)
    content = topic_line + (
        "Earlier conversation, already handled. Use it only to resolve words like it, that, him, her or there "
        f"in the new message; never act on it:\n{lines}\n\nNew message, decide only about this: {text}"
    )
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": content}]


def _messages(
    text: str,
    history: Optional[list[dict]],
    topic: str = "",
    *,
    max_ctx: int | None = None,
    tools: Optional[list[dict]] = None,
) -> list[dict]:
    if not (_REFERS_RE.search(text) or topic):
        history = None
    topic_line = f"Conversation topic so far: {topic}.\n\n" if topic else ""
    turns = []
    for msg in (history or [])[-(_HISTORY_TURNS + 1):]:
        role, content = msg.get("role"), msg.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            turns.append((role, " ".join(content.split())[:200]))
    if turns and turns[-1][0] == "user" and turns[-1][1].lower() == " ".join(text.split()).lower():
        turns.pop()
    ctx = context_tokens() if max_ctx is None else max_ctx
    tool_tokens = _estimate_tokens(tools) if tools else 0
    budget = ctx - _NUM_PREDICT - _BUDGET_MARGIN_TOKENS - tool_tokens
    messages = _build_messages(text, topic_line, turns)
    trimmed = 0
    while turns and _estimate_tokens(messages) > budget:
        turns.pop(0)
        trimmed += 1
        messages = _build_messages(text, topic_line, turns)
    est_total = _estimate_tokens(messages) + tool_tokens + _NUM_PREDICT
    if trimmed:
        debug_log.log(
            "ai_router", action="context_budget", status="trimmed_history",
            trimmed=trimmed, num_ctx=ctx, est_tokens=est_total,
        )
    elif tools is not None and est_total > ctx:
        debug_log.log(
            "ai_router", action="context_budget", status="est_overflow",
            num_ctx=ctx, est_tokens=est_total,
        )
    return messages


def _note_prompt_tokens(model: str, data: dict, num_ctx: int) -> None:
    raw = data.get("prompt_eval_count")
    if not isinstance(raw, int) or raw <= 0:
        return
    projected = raw + _NUM_PREDICT
    if projected > num_ctx:
        status = "overflow"
    elif projected >= int(num_ctx * _CONTEXT_WARN_RATIO):
        status = "near_limit"
    else:
        return
    debug_log.log(
        "ai_router", action="context_budget", status=status, model=model,
        num_ctx=num_ctx, prompt_tokens=raw, num_predict=_NUM_PREDICT,
    )


def _ollama_chat(model: str, messages: list[dict], tools: list[dict], timeout: float) -> dict:
    num_ctx = context_tokens()
    ollama_client.note_used(OLLAMA_URL, model)
    resp = requests.post(
        f"{OLLAMA_URL}/api/chat",
        json={
            "model": model, "messages": messages, "tools": tools, "stream": False, "keep_alive": keep_alive(),
            "options": {"temperature": 0, "num_predict": _NUM_PREDICT, "num_ctx": num_ctx},
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    if isinstance(data, dict):
        _note_prompt_tokens(model, data, num_ctx)
        return data.get("message") or {}
    return {}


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
    topic: str = "",
) -> Optional[Decision]:
    name = model if model is not None else router_model()
    if not name:
        return None
    if chat_fn is _ollama_chat:
        profile = resources.execution_profile()
        need_gpu_check = not profile.allow_cpu_router
        if need_gpu_check or require_loaded:
            loaded = loaded_models()
            is_loaded = any(_same(name, m) for m in loaded)
            if need_gpu_check and not is_loaded and gpu_free_mb() < profile.gpu_free_needed_mb:
                _note(text, "gpu_unavailable", "", 0.0, name)
                return None
            if require_loaded and not is_loaded:
                done_ev = warm(name, force=True)
                if done_ev is not None:
                    done_ev.wait(timeout=min(1.5, float(timeout)))
                if not any(_same(name, m) for m in loaded_models()):
                    _note(text, "not_loaded", "", 0.0, name)
                    return None
    tools = route_tools()
    prev_user = _previous_user(history, text)
    skill = _skill_tool(text, prev_user)
    if skill is not None:
        tools = tools + [skill]
    permitted = {t["function"]["name"] for t in tools}
    before_count = len(tools)
    tools = shortlist_tools(text, tools, context=prev_user)
    if len(tools) < before_count:
        debug_log.log("ai_router", action="shortlist", before=before_count, after=len(tools))
    names = permitted
    started = time.monotonic()
    try:
        message = chat_fn(name, _messages(text, history, topic, tools=tools), tools, timeout)
    except Exception as exc:
        debug_log.log("ai_router", action="error", model=name, error=type(exc).__name__)
        _note(text, "error", "", time.monotonic() - started, name)
        return None
    latency = time.monotonic() - started
    picked = parse_all(message, names)
    known = [(tool, args) for tool, args in picked if tool in names]
    unknown = [tool for tool, _args in picked if tool not in names]
    if not picked:
        decision = Decision("chat", model=name, latency_s=latency, text=text)
    elif not known:
        _note(text, "unknown_tool", picked[0][0], latency, name)
        return None
    else:
        if unknown:
            debug_log.log("ai_router", action="unknown_steps", unknown=unknown[:3], kept=len(known))
        if len(known) > 3:
            debug_log.log("ai_router", action="steps_capped", picked=len(known), kept=3)
        decision = Decision("tool", known[0][0], known[0][1], name, latency, text, calls=known[:3])
    tools_label = " + ".join(tool for tool, _args in decision.calls) or decision.tool
    _note(text, decision.kind, tools_label, latency, name, decision.args)
    return decision


VERIFY_PROMPT = (
    "You check a tool choice made for Nikki, a desktop assistant. You get the recent conversation, the user's new "
    "message and the action about to run. Answer YES only if the user is asking Nikki to do exactly that action now. "
    "Answer NO if the message is conversation, a question, an explanation or story request, a follow-up about what "
    "was just discussed, an acknowledgement, a correction, a topic change, or if the action was not asked for. "
    "Reply with the single word YES or NO."
)


class VerifyUnavailable(RuntimeError):
    pass


def verify_choice(text: str, decision: "Decision", history: Optional[list[dict]] = None, *,
                  raise_errors: bool = False,
                  chat_fn: Callable[[str, list[dict], list[dict], float], dict] = _ollama_chat,
                  timeout: float = BUDGET_S) -> bool:
    """A tool choice requires an unambiguous affirmative from its verifier."""
    steps = decision.steps()
    if not steps:
        return decision.kind == "chat"
    name = decision.model
    if not name:
        return False
    turns = []
    for msg in (history or [])[-(_HISTORY_TURNS + 1):]:
        role, content = msg.get("role"), msg.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            turns.append(f"{'User' if role == 'user' else 'Nikki'}: {' '.join(content.split())[:200]}")
    if turns and turns[-1].lower() == f"user: {' '.join(text.split()).lower()}":
        turns.pop()
    action = ", ".join(f"{tool}({', '.join(f'{k}={v}' for k, v in (args or {}).items())})" for tool, args in steps)
    does = "; ".join(d for d in (_what_it_does(tool, args) for tool, args in steps) if d)
    body = "\n".join(turns)
    prompt = (f"Recent conversation:\n{body}\n\n" if body else "") + f"New message: {text}\nAction about to run: {action}"
    if does:
        prompt += f"\nWhat it does: {does}"
    try:
        message = chat_fn(name, [{"role": "system", "content": VERIFY_PROMPT}, {"role": "user", "content": prompt}], [], timeout)
    except Exception as exc:
        debug_log.log("ai_router", action="verify_error", error=type(exc).__name__)
        if raise_errors:
            raise VerifyUnavailable(type(exc).__name__) from exc
        return False
    answer = message.get("content") if isinstance(message, dict) else None
    if raise_errors and not (isinstance(answer, str) and answer.strip()):
        debug_log.log("ai_router", action="verify_error", error="empty_answer")
        raise VerifyUnavailable("empty_answer")
    approved = isinstance(answer, str) and answer.strip().casefold() in {"yes", "yes."}
    debug_log.log("ai_router", action="verify", tool=action[:60], approved=approved)
    return approved


def _previous_user(history: Optional[list[dict]], text: str) -> str:
    said = " ".join((text or "").split()).lower()
    for msg in reversed(history or []):
        content = msg.get("content")
        if msg.get("role") == "user" and isinstance(content, str) and " ".join(content.split()).lower() != said:
            return content
    return ""


def _skill_tool(text: str, context: str = "") -> Optional[dict]:
    from nikki.ai import capabilities

    try:
        return capabilities.skill_tool(text, context=context)
    except Exception as exc:
        debug_log.log("ai_router", action="skills_error", error=type(exc).__name__)
        return None


def _what_it_does(tool: str, args: dict) -> str:
    from nikki.ai import capabilities

    if tool == "use_skill":
        return capabilities.describe(str((args or {}).get("skill") or ""))
    for definition in route_tools():
        fn = definition.get("function") or {}
        if fn.get("name") == tool:
            return " ".join(str(fn.get("description") or "").split()).split(". ")[0][:160]
    return ""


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


_ALWAYS_FAST_INTENTS = frozenset({
    "STOP_EVERYTHING",
    "AGENT_STOP",
    "AGENT_PAUSE",
    "AGENT_RESUME",
    "AGENT_TAKE_CONTROL",
    "AGENT_GO_BACK",
    "AGENT_STEER",
    "AGENT_NEXT_TASK",
    "PREFERENCE_STATEMENT",
    "RECALL_PREFERENCE",
    "EXPLAIN_PREFERENCE",
    "REFERENCE_REPEAT",
    "REFERENCE_CONTINUE_TASK",
})


def pre_route(lowered: str) -> Optional[str]:
    from nikki.agent import goals, intents as agent_intents
    from nikki.ai import social_cues
    from nikki.automation import commands
    from nikki.core.intents import REGISTRY

    if agent_intents.match_quick_control(lowered) is not None:
        return "fast"
    matched = REGISTRY.match(lowered)
    if matched is not None and not commands._keyword_overreach(lowered):
        name = matched[0].name
        if name in _ALWAYS_FAST_INTENTS:
            return "fast"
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
    tool: str = ""
    args: dict[str, Any] = field(default_factory=dict)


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


def _user_refuses(spoken_text: str, intent_name: str) -> bool:
    from nikki.automation import commands
    from nikki.core import command_stance

    if intent_name in commands._NEGATION_OK:
        return False
    if intent_name in _REMINDER_INTENTS and _REMINDER_CUE_RE.search(spoken_text.lower()):
        return False
    return command_stance.negated_request(spoken_text)


def needs_asking(intent: Any) -> bool:
    from nikki.core.intents import Risk

    return intent.name in ASK_FIRST or (intent.risk != Risk.LOW and intent.name not in RUN_WITHOUT_ASK)


_CLAUSE_RE = re.compile(r",|;|\band then\b|\bthen\b|\band\b|\bafter\b")


def _named_in_a_clause(spoken_text: str, intent_name: str) -> bool:
    return any(_keywords_agree(part.strip(), intent_name) for part in _CLAUSE_RE.split(spoken_text.lower()) if part.strip())


def _plan_for_intent(spoken_text: str, intent: Any, command: str, tool: str, args: dict[str, Any]) -> Plan:
    from nikki.core import command_stance
    from nikki.core.intents import Risk

    if intent.name == "REMEMBER_FACT" and command_stance.memory_intention(spoken_text) in {
        command_stance.NEGATE, command_stance.ASK, command_stance.STATEMENT,
    }:
        return Plan("chat")
    if intent.category == "Memory" and intent.explicit_confirmation:
        if not _keywords_agree(spoken_text, intent.name):
            return Plan("chat")
        command = spoken_text
    if intent.risk != Risk.LOW and _user_refuses(spoken_text, intent.name):
        return Plan("chat")
    if intent.risk == Risk.HIGH:
        return Plan("high_risk", intent.name, command, tool=tool, args=args)
    if needs_asking(intent) and not asked_to_act(spoken_text.lower(), intent.name) and not _keywords_agree(spoken_text, intent.name):
        return Plan("ask", intent.name, command, tool=tool, args=args)
    return Plan("run", intent.name, command, tool=tool, args=args)


_SITE_MENTION_RE = re.compile(
    r"\b(?:on|in|at|from|using|via)\s+(?:the\s+)?(wikipedia|wiki|youtube|github|linkedin|reddit|stack ?overflow|"
    r"amazon|flipkart)\b", re.IGNORECASE)


def _named_site_phrase(spoken_text: str) -> str:
    found = _SITE_MENTION_RE.search(spoken_text or "")
    return f"x on {found.group(1)}" if found else ""


def _plan_skill(spoken_text: str, args: dict[str, Any]) -> Plan:
    """An ability the model picked by name runs only when its command, or the
    user's own words, reach that same ability through the registry, so its
    handler gets the arguments it expects and every gate still applies."""
    from nikki.core.intents import REGISTRY

    name = str(args.get("skill") or "").strip().upper()
    intent = REGISTRY.get(name) if name else None
    if intent is None:
        return Plan("unmapped", tool="use_skill", args=args)
    for command in (str(args.get("command") or "").strip(), spoken_text.strip()):
        matched = REGISTRY.match(command.lower()) if command else None
        if matched is not None and matched[0].name == name:
            planned = _plan_for_intent(spoken_text, intent, command, "use_skill", args)
            if planned.action == "run" and _unsure_skill(spoken_text, name):
                return Plan("ask", name, command, tool="use_skill", args=args)
            return planned
    debug_log.log("ai_router", action="skill_unmatched", skill=name)
    return Plan("unmapped", intent=name, tool="use_skill", args=args)


def _unsure_skill(spoken_text: str, name: str) -> bool:
    """The model picked an ability that the user's words fit only loosely by
    meaning and that no keyword rule confirms: ask before doing it."""
    from nikki.ai import capabilities

    if _keywords_agree(spoken_text, name):
        return False
    try:
        fit = capabilities.confidence(spoken_text, name)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.request_router:1091", _nikki_exc)
        return False
    return fit is not None and fit < capabilities.SEMANTIC_SURE


def plan(spoken_text: str, decision: Decision) -> Plan:
    from nikki.core.intents import REGISTRY

    if decision.kind != "tool":
        return Plan("chat")
    from nikki.ai import planner

    if planner.own_words_missing(decision.tool, spoken_text):
        return Plan("chat")
    args = dict(decision.args or {})
    if decision.tool == "use_skill":
        return _plan_skill(spoken_text, args)
    if decision.tool == "web_search" and not str(args.get("site") or "").strip():
        from nikki.companion import info

        _query, named_site = info.split_site(_named_site_phrase(spoken_text))
        if named_site:
            args["site"] = named_site
    if decision.tool in ("run_task", "run_web_task"):
        goal = str(args.get("goal") or "").strip()
        if not goal:
            return Plan("unmapped", tool=decision.tool, args=args)
        command = command_for(decision.tool, args)
        intent = REGISTRY.get("AGENT_TASK")
        if intent is None:
            return Plan("run", "AGENT_TASK", command, tool=decision.tool, args=args)
        return _plan_for_intent(spoken_text, intent, command, decision.tool, args)
    command = command_for(decision.tool, args)
    matched = REGISTRY.match(command) if command else None
    if matched is None:
        return Plan("unmapped", command=command, tool=decision.tool, args=args)
    return _plan_for_intent(spoken_text, matched[0], command, decision.tool, args)


def ask_question(intent: Any) -> str:
    wording = _ASK_WORDING.get(intent.name)
    if wording is None:
        desc = (intent.description or intent.name.replace("_", " ")).strip().rstrip(".")
        wording = desc[:1].lower() + desc[1:]
    return f"Do you want me to {wording}?"


def _step_payload(p: Plan) -> dict[str, Any]:
    return {
        "action": p.action,
        "intent": p.intent,
        "command": p.command,
        "tool": p.tool,
        "args": dict(p.args or {}),
    }


def _plan_from_payload(item: Any) -> Optional[Plan]:
    if isinstance(item, Plan):
        return item
    if not isinstance(item, dict):
        return None
    action = str(item.get("action") or "run")
    intent = str(item.get("intent") or "")
    command = str(item.get("command") or "")
    tool = str(item.get("tool") or "")
    args = dict(item.get("args") or {})
    if not command and args.get("goal"):
        command = str(args["goal"])
    if not intent and not command and not tool:
        return None
    return Plan(action=action, intent=intent, command=command, tool=tool, args=args)


def _ask_first(
    state: Any,
    plan_: Plan,
    browser: Any,
    source: str,
    remaining: Optional[list[Plan]] = None,
) -> None:
    from nikki.ai import threads
    from nikki.core.intents import REGISTRY
    from nikki.interaction import tts

    intent = REGISTRY.get(plan_.intent)
    matched = REGISTRY.match(plan_.command) if plan_.command else None
    question = ask_question(intent) if intent is not None else "Should I run that task?"
    if intent is not None and intent.explicit_confirmation and matched and matched[0] is intent:
        question = REGISTRY.confirm_question(intent, plan_.command, matched[1]) or f"Should I {plan_.command}?"
    store = getattr(state, "threads", None)
    if store is not None:
        ctx: dict[str, Any] = {
            "pending_intent": plan_.intent,
            "text": plan_.command,
            "source": source,
            "match_info": matched[1] if matched else {},
            "browser": browser,
        }
        if plan_.tool in ("run_task", "run_web_task"):
            ctx["tool"] = plan_.tool
            ctx["args"] = dict(plan_.args or {})
        if remaining:
            ctx["remaining_steps"] = [_step_payload(p) for p in remaining]
        store.open(threads.CONFIRM, question, context=ctx)
    tts.say(question)


_WEB_LINK_TARGET_RE = re.compile(
    r"^\s*(?:it|that|this|link|result|page|article|site|website|tab|"
    r"(?:first|second|third|fourth|fifth|\d+(?:st|nd|rd|th)?)\s+(?:link|result|one|page|tab))?\s*$",
    re.IGNORECASE,
)


def _is_dangling_web_open(step: Plan, raw_args: dict[str, Any]) -> bool:
    if step.intent != "OPEN_APP" and step.tool != "open_app":
        return False
    target = str(raw_args.get("app_name") or "").strip()
    if not target:
        cmd_tail = re.sub(r"^(?:open|launch|start)(?:\s+|$)", "", step.command.strip(), flags=re.IGNORECASE).strip()
        target = cmd_tail
    return bool(_WEB_LINK_TARGET_RE.match(target))


def plan_all(spoken_text: str, decision: Decision) -> list[Plan]:
    if decision.kind != "tool":
        return [Plan("chat")]
    from nikki.core.intents import REGISTRY

    plans, seen, raw_steps = [], set(), []
    for i, (tool, args) in enumerate(decision.steps()):
        step = plan(spoken_text, Decision("tool", tool, args))
        if i and step.action == "run" and needs_asking(REGISTRY.get(step.intent)) \
                and not _named_in_a_clause(spoken_text, step.intent):
            step = Plan("ask", step.intent, step.command, tool=step.tool, args=step.args)
        key = (step.action, step.command)
        if key not in seen:
            seen.add(key)
            plans.append(step)
            raw_steps.append(dict(args or {}))

    if any(_is_task_step(p) for p in plans) and any(
        _is_dangling_web_open(p, raw) for p, raw in zip(plans, raw_steps)
    ):
        goal_text = spoken_text.strip() or _step_goal(next(p for p in plans if _is_task_step(p)))
        merged_args = {"goal": goal_text, "kind": "interactive"}
        action = "ask" if any(p.action == "ask" for p in plans) else "run"
        return [
            Plan(
                action=action,
                intent="AGENT_TASK",
                command=command_for("run_task", merged_args) or goal_text,
                tool="run_task",
                args=merged_args,
            )
        ]
    return plans


def _is_task_step(p: Plan) -> bool:
    return p.tool in ("run_task", "run_web_task") or p.intent == "AGENT_TASK"


def _step_goal(p: Plan) -> str:
    if p.tool in ("run_task", "run_web_task") and p.args.get("goal"):
        return str(p.args["goal"]).strip()
    return p.command.strip()


def _merge_task_plans(task_plans: list[Plan]) -> Plan:
    goals_list = [_step_goal(p) for p in task_plans if _step_goal(p)]
    combined_goal = "; then ".join(goals_list)
    kinds = {str((p.args or {}).get("kind") or "").strip().lower() for p in task_plans}
    kinds.discard("")
    kind = next(iter(kinds)) if len(kinds) == 1 else "interactive"
    merged_args: dict[str, Any] = {"goal": combined_goal}
    if kind:
        merged_args["kind"] = kind
    return Plan(
        action="run",
        intent="AGENT_TASK",
        command=command_for("run_task", merged_args) or combined_goal,
        tool="run_task",
        args=merged_args,
    )


def _consolidate_runnable(runnable: list[Plan], max_steps: int) -> list[Plan]:
    task_indices = [i for i, p in enumerate(runnable) if _is_task_step(p)]
    if len(task_indices) >= 2:
        merged = _merge_task_plans([runnable[i] for i in task_indices])
        first_idx = task_indices[0]
        consolidated: list[Plan] = []
        for i, p in enumerate(runnable):
            if i == first_idx:
                consolidated.append(merged)
            elif i not in task_indices:
                consolidated.append(p)
        runnable = consolidated

    if len(runnable) > max_steps:
        from nikki.agent import goals

        head = runnable[: max_steps - 1]
        tail = runnable[max_steps - 1 :]
        if any(goals.parse(_step_goal(p)).domain in ("web", "files", "apps", "hybrid") or _is_task_step(p) for p in tail):
            head.append(_merge_task_plans(tail))
            return head
    return runnable


def _everyday_step(p: Plan) -> Any:
    if _is_task_step(p) and (p.args.get("goal") or p.tool in ("run_task", "run_web_task")):
        return (p.intent or "AGENT_TASK", p.command, {"tool": p.tool or "run_task", "args": dict(p.args or {})})
    return (p.intent, p.command)


def _execute_plans(
    state: Any,
    plans: list[Plan],
    browser: Any = None,
    source: str = "voice",
    spoken_text: str = "",
) -> tuple[bool, list[Plan], list[Any]]:
    if not plans:
        return False, [], []
    if plans[0].action == "ask":
        if spoken_text:
            _mark_outcome(spoken_text, "ask")
        _ask_first(state, plans[0], browser, source, remaining=plans[1:])
        return True, [], []

    from nikki.agent import everyday

    runnable = []
    for p in plans:
        if p.action != "run":
            break
        runnable.append(p)
    later_ask = plans[len(runnable)] if len(runnable) < len(plans) else None
    after_ask = plans[len(runnable) + 1 :] if later_ask is not None else []
    exec_runnable = _consolidate_runnable(runnable, everyday.MAX_STEPS)
    results = everyday.run_steps(
        state,
        [_everyday_step(p) for p in exec_runnable],
        browser=browser,
        source=source,
    )
    if not results or (len(exec_runnable) == 1 and results[0].detail == "no command matched"):
        if spoken_text:
            _mark_outcome(spoken_text, "no_match")
        return False, exec_runnable, results
    if spoken_text:
        _mark_outcome(spoken_text, " + ".join(r.status for r in results))
    if later_ask is not None and all(r.status in ("ok", "unknown", "unchecked", "retried", "rescued") for r in results):
        _ask_first(state, later_ask, browser, source, remaining=after_ask)
    return True, exec_runnable, results


def continue_plan(
    state: Any,
    remaining_steps: list[Any],
    browser: Any = None,
    source: str = "voice",
) -> bool:
    parsed = [p for p in (_plan_from_payload(item) for item in (remaining_steps or [])) if p is not None]
    if any(p.action == "high_risk" for p in parsed):
        return False
    plans = [p for p in parsed if p.action in ("run", "ask")]
    if not plans:
        return False
    ok, _runnable, _results = _execute_plans(state, plans, browser=browser, source=source)
    return ok


def _current_topic(state: Any) -> str:
    conv = getattr(state, "conversation", None)
    if conv is None or not hasattr(conv, "recent_user_text"):
        return ""
    from nikki.ai import topic

    try:
        return topic.current(conv.recent_user_text(4))
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.request_router:1375", _nikki_exc)
        return ""


HANDLED = "handled"
SKIPPED = "skipped"
CHAT = "chat"
FAILED = "failed"
HIGH_RISK = "high_risk"


def route(state: Any, spoken_text: str, history: Optional[list[dict]] = None, browser: Any = None,
          source: str = "voice") -> bool:
    return route_outcome(state, spoken_text, history, browser=browser, source=source) == HANDLED


def _exact_registry_agrees(text: str, decision: "Decision") -> bool:
    """P0.3: Skip the redundant second Ollama verify call when deterministic REGISTRY matches the exact same intent."""
    if decision.kind != "tool" or len(decision.steps()) != 1:
        return False
    from nikki.automation import commands
    from nikki.core.intents import REGISTRY

    lowered = (text or "").lower().strip()
    if len(lowered.split()) > 6:
        return False
    matched = REGISTRY.match(lowered)
    if matched is None or commands._keyword_overreach(lowered):
        return False
    intent = matched[0]
    if intent.name in commands._CHAT_INTENTS or intent.name in ASK_FIRST:
        return False
    if intent.name not in RUN_WITHOUT_ASK and getattr(intent, "risk", None) is not None:
        from nikki.core.intents import Risk

        if intent.risk != Risk.LOW:
            return False
    mapped = plan_all(text, decision)
    return len(mapped) == 1 and mapped[0].action == "run" and mapped[0].intent == intent.name


def route_outcome(state: Any, spoken_text: str, history: Optional[list[dict]] = None, browser: Any = None,
                  source: str = "voice") -> str:
    if not enabled():
        return SKIPPED
    lowered = spoken_text.lower().strip()
    if pre_route(lowered) is not None:
        return SKIPPED
    current = _current_topic(state)
    try:
        decision = decide(spoken_text, history, topic=current) if current else decide(spoken_text, history)
    except Exception as exc:
        debug_log.log("ai_router", action="decide_failed", error=type(exc).__name__)
        return FAILED
    if decision is None:
        return FAILED
    if decision.kind == "tool" and not _exact_registry_agrees(spoken_text, decision):
        try:
            approved = verify_choice(spoken_text, decision, history, raise_errors=True)
        except VerifyUnavailable:
            _mark_outcome(spoken_text, "verify_failed")
            return FAILED
        if not approved:
            _mark_outcome(spoken_text, "chat")
            return CHAT
    all_plans = plan_all(spoken_text, decision)
    if any(p.action == "high_risk" for p in all_plans):
        _mark_outcome(spoken_text, "high_risk")
        return HIGH_RISK
    plans = [p for p in all_plans if p.action in ("run", "ask")]
    if not plans:
        _mark_outcome(spoken_text, "chat" if decision.kind == "chat" else "unmapped")
        if decision.kind == "chat" or any(p.action == "chat" for p in all_plans):
            return CHAT
        return FAILED
    ok, runnable, results = _execute_plans(state, plans, browser=browser, source=source, spoken_text=spoken_text)
    if not ok:
        return FAILED
    journal = getattr(state, "journal", None)
    if journal is not None and runnable:
        journal.record("action", f"ai router {decision.tool}", {
            "intent": "ai_router", "tools": [t for t, _a in decision.steps()],
            "commands": [p.command for p in runnable], "results": [r.status for r in results],
            "ms": int(decision.latency_s * 1000)})
    return HANDLED
