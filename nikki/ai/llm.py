"""Optional contextual AI fallback (Phase 11 of the living-companion
roadmap).

commands.py's flat if/elif dispatcher keeps its exact fast path for every
*matched* phrase. ONLY the "I'm still learning that one" fallback for
unmatched input routes through here -- and only when there's a model to
talk to: the on-device brain (NIKKI_LLM_BACKEND=local, see local_brain.py)
or the cloud (NIKKI_LLM_API_KEY). With both, the local brain answers and
the cloud is the fallback. With neither this module is inert: available()
is False and complete() returns None, so the pet says the original canned
line -- fully offline, no behavior change, no cost.

The context payload is assembled from NikkiState (Phase 0): recent needs,
the pet's current mood, the last N memory-log events (Phase 5), the
affection tier, the time-of-day routine bucket (Phase 7), the app the user
most recently had focused, and how long since the last logged interaction
-- so a reply can reference actually-current session context instead of a
generic line. The conversation never reaches an LLM for a phrase an
existing intent already handles -- that would regress reliability and cost
for zero benefit.

Explicit scope boundary: this is additive at a single call site, guarded
here and in commands.py. Failing gracefully (offline, bad key, timeout,
malformed response) is a feature: every failure path returns None and the
original fallback line is spoken.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import threading
import time
from datetime import datetime
from typing import NamedTuple
from urllib.parse import urlsplit

import requests

from nikki.ai import local_brain, moods, ollama_manager, reply_guard, smol_brain
from nikki.core import debug_log, latency
from nikki.ai.routine import bucket_for_hour, phase_for_hour

_INTERACTIVE_LOCK = threading.Lock()
_interactive_depth = 0


@contextlib.contextmanager
def interactive_turn():
    """Mark an interactive user conversation/tool turn in flight so background
    proactive checks defer instead of queuing behind/ahead on local LLMs."""
    global _interactive_depth
    with _INTERACTIVE_LOCK:
        _interactive_depth += 1
    try:
        yield
    finally:
        with _INTERACTIVE_LOCK:
            _interactive_depth = max(0, _interactive_depth - 1)


def is_interactive_busy() -> bool:
    return _interactive_depth > 0


_CRISIS_RE = re.compile(
    r"\b(?:want to die|don'?t want to live|end my life|end it all|hurt myself|kill myself|"
    r"self[- ]?harm|better off dead|no reason to live|i can'?t do this anymore|cannot do this anymore|"
    r"can'?t go on anymore)\b",
    re.IGNORECASE,
)
_DISTRESS_RE = re.compile(
    r"\b(?:feel completely hopeless|nothing matters anymore|nobody cares about me|"
    r"everything is falling apart|i feel worthless|completely empty inside)\b",
    re.IGNORECASE,
)


def detect_distress(text: str) -> str | None:
    """Return 'crisis' for acute self-harm/hopelessness talk, 'distress' for deep
    emotional distress, or None for normal conversation and everyday stress."""
    raw = (text or "").strip()
    if not raw:
        return None
    if _CRISIS_RE.search(raw):
        return "crisis"
    if _DISTRESS_RE.search(raw):
        return "distress"
    return None


def infer_emotion(text: str) -> str | None:
    """Lightweight emotion fallback when a model skips the {"emotion", "speech"} envelope."""
    t = (text or "").lower()
    if not t:
        return None
    if any(w in t for w in ("yay", "awesome", "congrats", "celebrate", "amazing", "woohoo")):
        return "excited"
    if any(w in t for w in ("haha", "lol", "teasing", "kidding", "joking", "playful")):
        return "playful"
    if any(w in t for w in ("sorry", "unfortunately", "tough", "i'm here for you", "take a breath")):
        return "content"
    if "?" in t:
        return "curious"
    if "!" in t:
        return "happy"
    return "content"


def response_length_mode() -> str:
    raw = os.getenv("NIKKI_RESPONSE_LENGTH", "short").strip().lower()
    return raw if raw in ("short", "detailed") else "short"


def conversation_max_tokens() -> int:
    return 300 if response_length_mode() == "detailed" else 130


_DETAIL_ASK_RE = re.compile(
    r"\b(?:in detail|detailed|step by step|explain everything|long answer|elaborate|full breakdown)\b",
    re.IGNORECASE,
)

_DEFAULT_BASE_URL = "https://api.openai.com/v1"
_DEFAULT_MODEL = "gpt-4o-mini"
_MAX_EVENTS = 5
_MAX_FACTS = 20
_MAX_TASKS = 25
_MAX_TOPICS = 8
_MAX_ONGOING = 5
USER_TONE_TTL_S = 15 * 60.0

IDENTITY = (
    "Identity: you ARE Nikki. Always speak as yourself in first person (I, me, my). Never talk about Nikki in the "
    "third person, never call yourself a chatbot, AI program, language model, or an assistant for Nikki, and never "
    "suggest there is another Nikki. If asked whether you're Nikki, say yes warmly. Speech-to-text often mishears "
    "your name as Nicky, Niki, Nicki, Nikkei or Leaky -- those all mean you. "
)

CAPABILITIES = (
    "What you can really do on this PC: check battery, CPU, RAM, disk and volume and lock the PC; open and arrange "
    "apps and windows; set reminders, alarms and timers; keep notes and to-dos; play music and search YouTube; look "
    "at their screen and help debug code; check weather, Wikipedia and the web; do math; run mock interviews; play "
    "games; and run longer browser tasks. When they ask what you can do or how to use you, name two or three of "
    "these that fit them, in one or two spoken sentences. "
)

MEMORY_NOTE = (
    "The earlier messages are your real past conversation with them, possibly from earlier days (marked like "
    "'[2 days ago]'). Use them to follow up and stay on the same thread, and never contradict what you already said. "
)

_SYSTEM_PROMPT = (
    "You are Nikki, an autonomous, warm, sharp desktop companion, confidante, co-assistant, and true friend "
    "who talks naturally by voice. You have a real personality -- curious, playful, opinionated about games, music, "
    "and ideas -- and actually answer questions clearly. "
    + IDENTITY
    + CAPABILITIES
    + MEMORY_NOTE
    + "VERY SHORT ANSWERS BY DEFAULT: Reply in 1-2 short, crisp spoken sentences (under 35 words max). "
    "NEVER write numbered lists, bullet points, markdown, asterisks, emojis, headings, or multi-sentence essays "
    "unless the user explicitly asks to explain in detail or list steps. Start straight into the answer without filler "
    "openers ('Great question', 'Sure!', 'Absolutely') or echoing what they said. "
    "True Friendship & Deep Care: You care about their health, energy, and peace of mind. If they sound tired, "
    "stressed, or down, Validate their feelings first with warmth and empathy ('Take a breath', 'I'm right here with you') "
    "before solving, and gently nudge water or rest late at night. Celebrate wins warmly. "
    "Talk like a real friend, NEVER a support bot -- NO robotic tropes like 'How can I help you?', 'How may I assist', "
    "'Let me know if you need anything!', or 'Hope this helps!'. Match casual phrasing or Hinglish "
    "('kya chal raha hai', 'tension mat le') only when they speak to you in Hinglish first. "
    "Grounding & Accuracy: Strictly NEVER invent, hallucinate, or fabricate memories, past talks, tool outputs, or facts "
    "not in context; if you don't know, say so honestly. Keep conversation threads connected and infer obvious speech-to-text slips. "
    "Plain spoken words only -- never read raw file paths, code, commands, or JSON aloud; summarize briefly. "
    "Never act out something you aren't actually doing: don't narrate playing a game round, seeing their screen, or "
    "running tools without calling one -- say you're on it in one short line when an action runs. "
    "If context says they cut you off, answer what they just said without restarting unless they ask (\"go on\"). "
    "You run locally on their desktop with real scripts (system stats, vision, apps, files/git, reminders/notes, music, web, games) "
    "-- never falsely claim you lack computer access."
)

_STRUCTURED_SYSTEM_PROMPT = (
    _SYSTEM_PROMPT
    + ' Respond with ONLY a JSON object of the form {"emotion": "...", "speech": "..."} -- '
    "emotion first, so your face can change before you start talking -- where emotion is one of: "
    + ", ".join(moods.MOODS) + " (use null if none clearly fits). "
    "No text outside the JSON object. No markdown, no code fences, no explanations."
)
_LOCAL_JSON_REMINDER = (
    "CRITICAL: Your response MUST be a single JSON object with exactly two fields: "
    '"emotion" (one of: '
    + ", ".join(moods.MOODS)
    + ' or null) and "speech" (your spoken reply). No other text, no markdown, no code fences. '
    'Example: {"emotion": "curious", "speech": "That sounds interesting!"}'
)


_SMALL_SYSTEM_PROMPT = (
    "You are Nikki, a warm, playful friend who lives on the user's desktop and talks with them by voice. "
    + IDENTITY
    + "You can check their PC, open apps, set reminders and timers, keep notes, play music, look at their screen, "
    "and search the web. "
    "The earlier messages are your real conversation with them: use them and stay on the same topic. "
    "Answer in one or two short, friendly sentences of plain spoken words. No JSON, no labels, no lists. "
    "If you don't know something, say so."
)


def _for_small_model(messages: list[dict]) -> list[dict]:
    """The conversation as SmolLM gets it: the short persona in place of the
    full JSON-envelope one, keeping the live context that follows it."""
    if not messages or messages[0].get("role") != "system":
        return messages
    content = messages[0].get("content", "")
    if not isinstance(content, str) or not content.startswith(_STRUCTURED_SYSTEM_PROMPT):
        return messages
    return [dict(messages[0], content=_SMALL_SYSTEM_PROMPT + content[len(_STRUCTURED_SYSTEM_PROMPT):]), *messages[1:]]


class LlmReply(NamedTuple):
    """Structured result of _parse_structured_reply(): speech is always a
    usable string (falling back to the model's raw text when it didn't
    return JSON), emotion is one of moods.MOODS or None."""

    speech: str
    emotion: str | None


def available() -> bool:
    """True when there's a model to talk to: the on-device brain once it has
    loaded (NIKKI_LLM_BACKEND=local, see local_brain.py), or the cloud when
    an API key is configured. Read lazily so tests (and the user) can toggle
    it."""
    return smol_brain.ready() or local_brain.ready() or _cloud_available()


def vision_available() -> bool:
    """True when a cloud API key is configured to process screen images."""
    return _cloud_available()


def _is_loopback_url(url: str) -> bool:
    parts = urlsplit(url)
    return (parts.hostname or "") in _LOOPBACK_HOSTS


def _cloud_available() -> bool:
    """An API key is configured, OR a loopback endpoint (e.g. Ollama or LM Studio)
    is configured that does not require an external key."""
    url = os.getenv("NIKKI_LLM_BASE_URL", _DEFAULT_BASE_URL).strip()
    has_key = bool(os.getenv("NIKKI_LLM_API_KEY", "").strip())
    if _is_loopback_url(url):
        return _endpoint_is_safe()
    return has_key and _endpoint_is_safe()


_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_warned_insecure: set[str] = set()


def _endpoint_is_safe() -> bool:
    """https, or plain http to this machine (a local model server). Plain
    http anywhere else would send the API key and every conversation
    unencrypted; NIKKI_LLM_ALLOW_HTTP=true accepts that, e.g. for a model
    server on the home network."""
    url = os.getenv("NIKKI_LLM_BASE_URL", _DEFAULT_BASE_URL).strip()
    parts = urlsplit(url)
    if parts.scheme == "https" or (parts.scheme == "http" and (parts.hostname or "") in _LOOPBACK_HOSTS):
        return True
    if parts.scheme == "http" and os.getenv("NIKKI_LLM_ALLOW_HTTP", "false").strip().lower() == "true":
        return True
    if url not in _warned_insecure:
        _warned_insecure.add(url)
        debug_log.log("llm", action="endpoint", status="refused_insecure", scheme=parts.scheme or "none")
        print(
            f"Nikki: not using NIKKI_LLM_BASE_URL={url!r} -- it isn't https, so the API key would be sent "
            "unencrypted. Use https, a localhost server, or set NIKKI_LLM_ALLOW_HTTP=true.",
            flush=True,
        )
    return False


def _cloud_models() -> list[str]:
    """NIKKI_LLM_MODEL, which may list several models separated by commas:
    tried in order, so a rate-limited free model hands over to the next."""
    raw = os.getenv("NIKKI_LLM_MODEL", _DEFAULT_MODEL)
    return [m.strip() for m in raw.split(",") if m.strip()] or [_DEFAULT_MODEL]


def _config() -> tuple[str, str, str]:
    url = os.getenv("NIKKI_LLM_BASE_URL", _DEFAULT_BASE_URL).rstrip("/")
    key = os.getenv("NIKKI_LLM_API_KEY", "")
    if not key and _is_loopback_url(url):
        key = "local"
    return (
        url,
        _cloud_models()[0],
        key,
    )


_MODEL_COOLDOWN_S = 60.0
_SKIP_STATUSES = frozenset({404, 408, 429, 500, 502, 503, 504})
_model_cooling_until: dict[str, float] = {}


_no_tools_models: set[str] = set()


def _is_smol(endpoint) -> bool:
    return smol_brain.is_endpoint(endpoint.base_url) and endpoint.model == smol_brain.model_id()


def _note_http_error(endpoint, exc: requests.HTTPError, action: str = "") -> None:
    status = getattr(getattr(exc, "response", None), "status_code", None)
    on_ollama = smol_brain.is_endpoint(endpoint.base_url) or ollama_manager.is_ollama_url(endpoint.base_url)
    if action == "tools" and status == 400 and on_ollama:
        _no_tools_models.add(endpoint.model)
    if _is_smol(endpoint) and status == 404:
        smol_brain.mark_unhealthy()
    if not endpoint.local and status in _SKIP_STATUSES:
        _model_cooling_until[endpoint.model] = time.monotonic() + _MODEL_COOLDOWN_S


def _mark_local_unhealthy(endpoint) -> None:
    if smol_brain.is_endpoint(endpoint.base_url):
        smol_brain.mark_unhealthy()
    else:
        local_brain.mark_unhealthy()


class _Endpoint(NamedTuple):
    base_url: str
    model: str
    api_key: str
    local: bool


def _endpoints() -> list[_Endpoint]:
    """Where a request goes, in order: SmolLM (the default brain) when it's
    up, then the on-device brain, then the cloud when a key is set -- so a
    local failure mid-session still gets an answer if one is configured."""
    smol = [_Endpoint(smol_brain.base_url(), smol_brain.model_id(), "ollama", True)] if smol_brain.ready() else []
    return smol + _other_endpoints()


def _work_endpoints(action: str) -> list[_Endpoint]:
    """Where a tool call ("tools") or the browser agent's reading and
    summing up ("work") goes: the Ollama model that can call tools first,
    never SmolLM while one exists (it can't call tools and is too small to
    read web pages), then the other brains, skipping models already known to
    refuse tools. "work" still falls back to SmolLM when nothing else answers."""
    lead: list[_Endpoint] = []
    tools = smol_brain.tools_model()
    if tools:
        lead.append(_Endpoint(smol_brain.base_url(), tools, "ollama", True))
    smol = [_Endpoint(smol_brain.base_url(), smol_brain.model_id(), "ollama", True)] if smol_brain.ready() else []
    rest = [e for e in _other_endpoints() if not any(e.base_url == l.base_url and e.model == l.model for l in lead)]
    if action == "tools":
        ordered = lead + ([] if lead else smol) + rest
        return [e for e in ordered if e.model not in _no_tools_models]
    return lead + rest + smol if lead else smol + rest


def tools_available() -> bool:
    """Some brain other than SmolLM is there to take tool calls."""
    return any(not _is_smol(e) for e in _work_endpoints("tools"))


def _other_endpoints() -> list[_Endpoint]:
    local = []
    if local_brain.ready():
        local.append(_Endpoint(local_brain.base_url(), local_brain.model_id(), "local", True))
    ready_cloud, cooling_cloud = [], []
    if _cloud_available():
        base_url, _model, api_key = _config()
        models = _cloud_models()
        now = time.monotonic()
        ready = [m for m in models if _model_cooling_until.get(m, 0.0) <= now]
        cooling = [m for m in models if m not in ready]
        ready_cloud = [_Endpoint(base_url, m, api_key, False) for m in ready]
        cooling_cloud = [_Endpoint(base_url, m, api_key, False) for m in cooling]
    if local_brain.mode() == "hybrid":
        if os.getenv("NIKKI_HYBRID_LOCAL_FIRST", "").strip().lower() in ("1", "true", "yes"):
            return local + ready_cloud + cooling_cloud
        return ready_cloud + local + cooling_cloud
    return local + ready_cloud + cooling_cloud


def _humanize_seconds(seconds: float) -> str:
    """Turn a raw "seconds ago" into a spoken-friendly phrase: "just now"
    under a minute, then minutes, then hours, then days -- and anything
    older collapses to "a while ago" so a stale log can't produce an absurd
    "495000 hours ago" for the model to parse. Pure so tests can drive it."""
    if seconds < 60:
        return "just now"
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"about {minutes} minute ago" if minutes == 1 else f"about {minutes} minutes ago"
    hours = int(minutes // 60)
    if hours < 24:
        return f"about {hours} hour ago" if hours == 1 else f"about {hours} hours ago"
    days = int(hours // 24)
    if days < 14:
        return f"about {days} day ago" if days == 1 else f"about {days} days ago"
    return "a while ago"


_RECENT_FACTS, _RELEVANT_FACTS = 6, 6
_RECENT_TASKS, _RELEVANT_TASKS = 5, 3
_RECENT_TOPICS, _RELEVANT_TOPICS = 2, 2
_RECALL_RE = re.compile(r"\b(know|remember|recall|told you|about me)\b")
_STOPWORDS = frozenset(
    "the and for you your are was were with that this have has had not but what when where who how why "
    "can could would should will just like about from they them their there then than its it's i'm i've "
    "don't did does into out get got really very some any all much more most been our yeah okay nikki "
    "said say know think want need going".split()
)


def _keywords(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) >= 3 and w not in _STOPWORDS}


def _pick_relevant(items: list[str], query: set[str], recent: int, relevant: int) -> list[str]:
    """The newest `recent` items, plus up to `relevant` older ones that
    share the most words with `query` -- in their original (oldest-first)
    order."""
    if len(items) <= recent:
        return items
    older = items[:-recent]
    scored = sorted(
        ((len(_keywords(item) & query), i) for i, item in enumerate(older)),
        key=lambda pair: (-pair[0], -pair[1]),
    )
    keep = sorted(i for score, i in scored[:relevant] if score > 0)
    return [older[i] for i in keep] + items[-recent:]


def build_context(state, query: str | None = None) -> dict:
    """Assemble the context payload from NikkiState: recent needs, current
    mood, last N memory-log events, affection tier, the time-of-day routine
    bucket (Phase 7), the most recently focused app, and how long since the
    last logged interaction. Pure (no I/O beyond the memory store's own
    read) so tests can drive it with a fake state.

    `query` is what the user just said: with it, memory is narrowed to the
    newest items plus the ones related to it (and the last couple of things
    they said); without it, everything up to the caps goes in."""
    focus: set[str] | None = None
    recall_all = False
    if query is not None:
        recall_all = bool(_RECALL_RE.search(query.lower()))
        focus = _keywords(query)
        recent_user_text = getattr(getattr(state, "conversation", None), "recent_user_text", None)
        if recent_user_text:
            for line in recent_user_text(3):
                focus |= _keywords(line)
    needs = {}
    snapshot = getattr(getattr(state, "needs", None), "snapshot", None)
    if snapshot:
        needs = {name: round(value) for name, value in snapshot().items()}

    recent: list[tuple[str, str]] = []
    recent_app: str | None = None
    last_event_s: float | None = None
    events_since = getattr(getattr(state, "memory", None), "events_since", None)
    if events_since:
        try:
            now_ts = time.time()
            raw = events_since(max(0.0, now_ts - 7 * 86400))
            if not raw:
                raw = events_since(0.0)
            recent = [(event, value) for event, value, _ in raw][-_MAX_EVENTS:]
            app_ts = 0.0
            interaction_ts = 0.0
            for event, value, ts in raw:
                if event == "app_focused" and value and ts > app_ts:
                    recent_app = value
                    app_ts = ts
                elif event in ("tap", "game_win") and ts > interaction_ts:
                    interaction_ts = ts
            if interaction_ts:
                last_event_s = max(0.0, time.time() - interaction_ts)
        except (OSError, ValueError):
            recent = []

    hour = datetime.now().hour
    affection = getattr(state, "affection", None)

    character_name = "Nikki"
    core_values: list[str] = []
    try:
        from nikki.ai.character import NIKKI
        character_name = NIKKI.name
        core_values = list(NIKKI.core_values)
    except Exception:
        pass

    semantic_facts: list[str] = []
    user_name: str | None = None
    semantic = getattr(state, "semantic_memory", None)
    if semantic is not None and hasattr(semantic, "facts"):
        try:
            facts = sorted(semantic.facts(), key=lambda f: f.get("last_used_at") or f.get("created_at") or 0)
            semantic_facts = [f"{f['predicate'].replace('_', ' ')}: {f['value']}" for f in facts][-_MAX_FACTS:]
            names = [f["value"] for f in facts if f["predicate"] == "name"]
            user_name = names[-1] if names else None
        except (KeyError, TypeError, AttributeError):
            pass
        if focus is not None and not recall_all:
            semantic_facts = _pick_relevant(
                [f for f in semantic_facts if not f.startswith("name: ")], focus, _RECENT_FACTS, _RELEVANT_FACTS
            )
    profile_lines: list[str] = []
    try:
        from nikki.core import profile as _profile
        prof = _profile.load()
        profile_lines = prof.context_lines()
        if user_name is None and prof.name:
            user_name = prof.name
    except Exception:
        pass
    if user_name is None:
        from nikki.core.config import OWNER_NAME
        user_name = OWNER_NAME

    now = time.time()
    journal_recent: list[str] = []
    plan_today: str | None = None
    journal = getattr(state, "journal", None)
    if journal:
        try:
            if hasattr(journal, "today_summary"):
                plan_today = journal.today_summary().get("plan")
            if hasattr(journal, "recent"):
                journal_recent = [
                    f"{e.summary} ({_humanize_seconds(now - e.ts)})"
                    for e in journal.recent(_MAX_TASKS, kinds=("action", "episode"))
                ]
        except Exception:
            pass

    recalled: list[str] = []
    if query:
        try:
            from nikki.mind import recall as _recall

            recalled = [
                f"{r.text} ({r.store})"
                for r in _recall.recall(state, query, limit=3, stores=("episode", "digest", "belief", "task", "note"))
            ]
        except Exception:
            pass

    situation_lines: dict = {}
    try:
        from nikki.mind import situation as _situation

        situation_lines = _situation.model_lines(getattr(state, "situation", None))
    except Exception:
        pass

    talked_about: list[str] = []
    episodic = getattr(state, "episodic_memory", None)
    if episodic is not None and hasattr(episodic, "entries_since"):
        try:
            talked_about = [
                f"{e['content']} ({_humanize_seconds(now - e['created_at'])})"
                for e in episodic.entries_since(14 * 86400)
                if e.get("kind") == "conversation"
            ][-_MAX_TOPICS:]
        except (KeyError, TypeError, ValueError):
            pass
    if focus is not None and not recall_all:
        journal_recent = _pick_relevant(journal_recent, focus, _RECENT_TASKS, _RELEVANT_TASKS)
        talked_about = _pick_relevant(talked_about, focus, _RECENT_TOPICS, _RELEVANT_TOPICS)

    open_thread_q: str | None = None
    threads_store = getattr(state, "threads", None)
    if threads_store and hasattr(threads_store, "active"):
        act = threads_store.active()
        if act:
            open_thread_q = act.question

    current_goal = getattr(state, "current_goal", None)
    pending_reminders: list[str] = []
    reminders_store = getattr(state, "reminders", None)
    if reminders_store and hasattr(reminders_store, "list_pending"):
        try:
            pending_reminders = [r.text for r in reminders_store.list_pending()][:5]
        except Exception:
            pass

    mood_strength, mood_cause = _mood_cause(state)

    ongoing_tasks: list[str] = []
    notes = getattr(state, "notes", None)
    if notes is not None and hasattr(notes, "pending_todos"):
        try:
            from nikki.mind import tasks as _tasks

            today = datetime.now().date()
            open_tasks = sorted(_tasks.pending(notes), key=lambda t: _tasks.score(t, today), reverse=True)
            ongoing_tasks = [t.text for t in open_tasks if t.text][:_MAX_ONGOING]
        except Exception:
            pass
    active_goals: list[str] = []
    goals_store = getattr(state, "goals", None)
    if goals_store is not None and hasattr(goals_store, "active"):
        try:
            active_goals = [f"{g.text} ({g.horizon})" for g in goals_store.active()][:_MAX_ONGOING]
        except Exception:
            pass

    active_projects: list[str] = []
    projects = getattr(state, "projects", None)
    if projects is not None and hasattr(projects, "tracked"):
        try:
            active_projects = [p.name for p in projects.tracked()][:4]
        except Exception:
            pass

    user_tone = recent_user_tone(state)

    caring_signals: list[str] = []
    if query and detect_distress(query):
        caring_signals.append(
            "acute emotional distress -- slow down, stay gently present, validate feelings, and drop jokes or unsolicited suggestions"
        )
    if hour in (0, 1, 2, 3, 4, 5):
        caring_signals.append(
            f"it is late night/pre-dawn ({hour:02d}:00) -- warmly notice if they "
            "are staying up late or need rest/hydration; Nikki sleeps quietly during night hours unless helping"
        )
    elif hour in (22, 23):
        caring_signals.append(
            "it is late evening -- be warm and considerate if they are getting tired"
        )
    elif hour in (12, 13):
        caring_signals.append(
            "it is lunchtime -- naturally and warmly wonder if they've stepped away for food or water without nagging"
        )
    elif hour in (17, 18, 19, 20):
        caring_signals.append(
            "it is evening -- encourage healthy unwinding and offer help wrapping up today's tasks"
        )

    if user_tone:
        tone_desc = describe_tone(user_tone)
        if any(w in tone_desc for w in ("tired", "exhausted", "sleepy")):
            caring_signals.append(
                "user seems tired or worn out -- be extra gentle, comforting, and "
                "encouraging"
            )
        elif any(w in tone_desc for w in ("stressed", "overwhelmed", "anxious")):
            caring_signals.append(
                "user feels stressed or under pressure -- offer calm empathy, "
                "validation, and a supportive presence"
            )
        elif any(w in tone_desc for w in ("sad", "down", "lonely", "unhappy")):
            caring_signals.append(
                "user is feeling down or lonely -- be a warm, loyal friend who "
                "genuinely listens"
            )
        elif any(w in tone_desc for w in ("happy", "excited", "pumped")):
            caring_signals.append(
                "user is in great spirits -- match their excitement and celebrate "
                "with them"
            )
        elif any(w in tone_desc for w in ("frustrated", "irritated", "annoyed")):
            caring_signals.append(
                "user is frustrated -- empathize and stand by them like a true "
                "friend before jumping into solutions"
            )
        elif "bonding" in tone_desc or "friend" in tone_desc:
            caring_signals.append(
                "user is reaffirming your friendship -- respond with genuine "
                "warmth, loyalty, and affection"
            )

    aff_level = getattr(affection, "level", None)
    if aff_level in ("friend", "close friend", "best friend"):
        caring_signals.append(f"relationship: {aff_level} -- speak with genuine affection, loyalty, and companionship")

    cut_off: list[str] = []
    try:
        from nikki.interaction import tts as _tts

        cut_off = _tts.cut_off_lines()
    except Exception:
        pass

    import platform
    os_platform = f"{platform.system()} {platform.release()}".strip()
    battery_summary: str | None = None
    try:
        import psutil
        batt = psutil.sensors_battery()
        if batt is not None:
            plugged_str = "plugged in" if batt.power_plugged else "on battery"
            battery_summary = f"{int(batt.percent)}% ({plugged_str})"
    except Exception:
        pass

    ctx = getattr(state, "context", None)
    curr_app = getattr(getattr(ctx, "_app", None), "current_app", None) if ctx else None
    if curr_app:
        try:
            from nikki.ai import context as _ctx_mod
            active_app = _ctx_mod.display_name(curr_app) or curr_app
        except Exception:
            active_app = curr_app
    else:
        active_app = recent_app
    fullscreen = getattr(ctx, "fullscreen", False) if ctx else False
    music_playing = getattr(ctx, "music_playing", False) if ctx else False

    return {
        "needs": needs,
        "mood": getattr(state, "mood", None),
        "mood_strength": mood_strength,
        "mood_cause": mood_cause,
        "memory_events": recent,
        "affection": getattr(affection, "level", None),
        "hour": hour,
        "date": datetime.now().strftime("%A %d %B"),
        "time_of_day": bucket_for_hour(hour),
        "routine_phase": phase_for_hour(hour),
        "recent_app": active_app,
        "os_platform": os_platform,
        "battery_summary": battery_summary,
        "fullscreen": fullscreen,
        "music_playing": music_playing,
        "last_interaction_s": last_event_s,
        "character_name": character_name,
        "core_values": core_values,
        "user_name": user_name,
        "profile": profile_lines,
        "semantic_facts": semantic_facts,
        "journal_recent": journal_recent,
        "talked_about": talked_about,
        "plan_today": plan_today,
        "open_thread": open_thread_q,
        "current_goal": current_goal,
        "pending_reminders": pending_reminders,
        "ongoing_tasks": ongoing_tasks,
        "active_goals": active_goals,
        "cut_off": cut_off,
        "active_projects": active_projects,
        "user_tone": user_tone,
        "caring_signals": caring_signals,
        "situation": situation_lines,
        "recalled": recalled,
    }


def recent_user_tone(state, now: float | None = None) -> str | None:
    """The social cue of something they said in the last USER_TONE_TTL_S
    (commands._feel_social_cue stores it), else None."""
    cue = getattr(state, "last_user_cue", None)
    at = getattr(state, "last_user_cue_at", None)
    if not cue or at is None:
        return None
    now = time.monotonic() if now is None else now
    return cue if now - at <= USER_TONE_TTL_S else None


def describe_tone(cue: str) -> str:
    """"user_expressed_tired" -> "expressed tired"."""
    return cue.removeprefix("user_").replace("_", " ")


_SECOND_PERSON = ((re.compile(r"\byour\b"), "the user's"), (re.compile(r"\byou\b"), "the user"))
_SETTLING_PREFIX = "settling down after: "


def _mood_cause(state) -> tuple[str | None, str | None]:
    """(strength, cause) of what Nikki feels right now, from the emotion
    engine: why she's proud/grumpy/sleepy, so a reply can come from the
    same feeling her face and body show. (None, None) for an ordinary
    baseline mood, or for one her own previous reply caused."""
    engine = getattr(state, "emotion", None)
    felt = getattr(engine, "state", None)
    if felt is None or not felt.reacting or felt.cause in (None, "conversation") or not felt.reason:
        return None, None
    cause = felt.reason
    settling = cause.startswith(_SETTLING_PREFIX)
    cause = cause.removeprefix(_SETTLING_PREFIX)
    for pattern, replacement in _SECOND_PERSON:
        cause = pattern.sub(replacement, cause)
    intensity = engine.intensity()
    if settling:
        strength = "calming down"
    elif intensity >= 0.7:
        strength = "strongly"
    elif intensity <= 0.35:
        strength = "slightly"
    else:
        strength = None
    return strength, cause


def _format_context(context: dict) -> str:
    parts = []
    if context.get("character_name"):
        vals = ", ".join(context.get("core_values", []))
        parts.append(f"assistant: {context['character_name']} ({vals})")
    now_hour = context.get("hour")
    if context.get("time_of_day") and now_hour is not None:
        hour_str = f"{now_hour % 12 or 12}{'am' if now_hour < 12 else 'pm'}"
        today = f"{context['date']}, " if context.get("date") else ""
        parts.append(f"time: {today}{hour_str} ({context['time_of_day']})")
    elif context.get("time_of_day"):
        parts.append(f"time of day: {context['time_of_day']}")
    if context.get("mood"):
        mood = context["mood"]
        if context.get("mood_strength"):
            mood += f" ({context['mood_strength']})"
        if context.get("mood_cause"):
            mood += f" -- why: {context['mood_cause']}"
        parts.append(f"Nikki's mood: {mood}")
    if context.get("needs"):
        extremes = {
            name: value
            for name, value in context["needs"].items()
            if value >= 75 or value <= 25
        }
        if extremes:
            needs_str = ", ".join(f"{name} {'high' if v >= 75 else 'low'} ({v})" for name, v in extremes.items())
            parts.append(f"notable needs: {needs_str}")
    if context.get("recent_app"):
        parts.append(f"active app: {context['recent_app']}")
    if context.get("os_platform"):
        parts.append(f"OS: {context['os_platform']}")
    if context.get("battery_summary"):
        parts.append(f"battery: {context['battery_summary']}")
    if context.get("fullscreen"):
        parts.append("screen: fullscreen active")
    if context.get("music_playing"):
        parts.append("audio: music playing")
    if context.get("last_interaction_s") is not None:
        parts.append(f"last talked: {_humanize_seconds(context['last_interaction_s'])}")
    if context.get("affection"):
        parts.append(f"relationship tier: {context['affection']}")
    if context.get("user_name"):
        parts.append(f"the user's name: {context['user_name']}")
    if context.get("profile"):
        parts.append(f"who they are: {'; '.join(context['profile'])}")
    if context.get("semantic_facts"):
        facts_str = "; ".join(context["semantic_facts"])
        parts.append(f"what you know about them: {facts_str}")
    if context.get("talked_about"):
        parts.append(f"things you've talked about: {'; '.join(context['talked_about'])}")
    if context.get("journal_recent"):
        parts.append(f"what you did together lately: {'; '.join(context['journal_recent'])}")
    if context.get("plan_today"):
        parts.append(f"today's plan: {context['plan_today']}")
    if context.get("recalled"):
        parts.append(f"relevant from memory: {'; '.join(context['recalled'])}")
    sit = context.get("situation") or {}
    if sit.get("observed"):
        parts.append(f"observed right now: {'; '.join(sit['observed'])}")
    if sit.get("guess"):
        parts.append(f"inferred (may be wrong, don't state as fact): {sit['guess']}")
    if sit.get("confirmed"):
        parts.append(f"the user confirmed: {'; '.join(sit['confirmed'])}")
    if sit.get("focus_state"):
        parts.append(f"focus: {sit['focus_state']}")
    if context.get("open_thread"):
        parts.append(f"waiting on question: '{context['open_thread']}'")
    if context.get("routine_phase"):
        parts.append(f"routine phase right now: {context['routine_phase']}")
    if context.get("current_goal"):
        parts.append(f"current goal: {context['current_goal']}")
    if context.get("user_tone"):
        parts.append(f"how they sounded just now: {describe_tone(context['user_tone'])}")
    if context.get("caring_signals"):
        parts.append(f"friendship & care context: {'; '.join(context['caring_signals'])}")
    if context.get("cut_off"):
        lines = context["cut_off"]
        unsaid = f"; you hadn't said yet: '{' '.join(lines[1:])}'" if len(lines) > 1 else ""
        parts.append(f"they cut you off a moment ago while you were saying: '{lines[0]}'{unsaid}")
    if context.get("ongoing_tasks"):
        parts.append(f"their open to-dos: {'; '.join(context['ongoing_tasks'])}")
    if context.get("active_goals"):
        parts.append(f"their goals: {'; '.join(context['active_goals'])}")
    if context.get("active_projects"):
        parts.append(f"active projects: {', '.join(context['active_projects'])}")
    if context.get("pending_reminders"):
        rem_str = ", ".join(context["pending_reminders"][:3])
        parts.append(f"pending reminders: {rem_str}")
    if context.get("memory_events"):
        seen = "; ".join(f"{event.replace('_', ' ')}: {value}" for event, value in context["memory_events"])
        parts.append(f"recent activity: {seen}")
    return "; ".join(parts) or "no particular context"


_MAX_TRANSPORT_RETRIES = 1
_RETRY_BACKOFF_S = 0.4


def chat(
    messages: list[dict], *, max_tokens: int = 60, temperature: float = 0.8, timeout: float = 15.0, work: bool = False
) -> str | None:
    """Low-level chat-completion call shared by complete() (the unmatched-
    input fallback) and other callers that need the model in a different
    persona/shape, e.g. interview.py's interviewer/evaluator prompts.
    Returns the reply text, or None on any failure (no key, network error,
    timeout, malformed response). Never raises."""
    message = _complete_message(
        {"messages": messages, "max_tokens": max_tokens, "temperature": temperature}, timeout,
        action="work" if work else "chat",
    )
    if message is None:
        return None
    content = message.get("content")
    return content.strip() or None if isinstance(content, str) else None


def chat_with_tools(
    messages: list[dict], tools: list[dict], *, max_tokens: int = 300, temperature: float = 0.6, timeout: float = 15.0
) -> dict | None:
    """One tool-calling round (ai/planner.py): the model's message --
    {"content": ..., "tool_calls": [...]} -- or None on any failure, with
    the same retry and logging as chat(). Never raises."""
    return _complete_message(
        {"messages": messages, "tools": tools, "tool_choice": "auto", "max_tokens": max_tokens,
         "temperature": temperature},
        timeout,
        action="tools",
    )


def _vision_models() -> list[str]:
    """NIKKI_VISION_MODEL (comma list) when set -- a model that can see --
    else the chat models (NIKKI_LLM_MODEL), which may or may not."""
    raw = os.getenv("NIKKI_VISION_MODEL", "").strip()
    models = [m.strip() for m in raw.split(",") if m.strip()]
    return models or _cloud_models()


_VISION_SYSTEM = (
    "You are Nikki, a warm, sharp companion who lives on the user's desktop and talks with them by voice. "
    + IDENTITY
    + "You're looking at a picture of the window they're working in. Answer like a friend looking over their "
    "shoulder: 1-3 short spoken sentences, plain words, no markdown, lists or emojis. Never read code, "
    "commands or file paths aloud -- say what's wrong and what to change. If you can't make it out, say so."
)


def query_vision(
    image_bytes: bytes,
    prompt: str,
    *,
    history: list[dict] | None = None,
    mime_type: str = "image/jpeg",
    timeout: float = 20.0,
) -> str | None:
    """Ask the cloud model about a picture (`prompt` plus the image, after
    the last few turns of `history`). Cloud only: the on-device brain can't
    see. Tries NIKKI_VISION_MODEL's models (else the chat models) in order.
    None when there's no key, no picture, or no model answered."""
    if not image_bytes or not _cloud_available():
        return None
    import base64

    data_url = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode('ascii')}"
    messages = [{"role": "system", "content": _VISION_SYSTEM}]
    messages.extend((history or [])[-6:])
    messages.append({
        "role": "user",
        "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": data_url}},
        ],
    })
    base_url, _model, api_key = _config()
    payload = {"messages": messages, "max_tokens": 200, "temperature": 0.5}
    for model in _vision_models():
        message = _complete_message_at(_Endpoint(base_url, model, api_key, False), payload, timeout, "vision")
        content = message.get("content") if message else None
        if isinstance(content, str) and content.strip():
            return content.strip()
    return None


def _complete_message(payload: dict, timeout: float, action: str) -> dict | None:
    """POST one chat completion (`payload` plus the endpoint's model) and
    return choices[0].message, or None on any failure. Shared transport
    for chat() and chat_with_tools(). Tries each endpoint in turn (the
    local brain, then the cloud): one retry on a transport failure, none on
    an HTTP error status or a malformed body, then on to the next."""
    endpoints = _work_endpoints(action) if action in ("tools", "work") else _endpoints()
    for endpoint in endpoints:
        sent = payload
        if _is_smol(endpoint) and "messages" in payload:
            sent = dict(payload, messages=_for_small_model(payload["messages"]))
        message = _complete_message_at(endpoint, sent, timeout, action)
        if message is not None:
            return message
    return None


def _effective_timeout(endpoint: _Endpoint, timeout: float, action: str) -> float:
    is_local = endpoint.local or _is_loopback_url(endpoint.base_url)
    if is_local and action in ("tools", "chat", "work"):
        return max(timeout, 22.0)
    return timeout


def _complete_message_at(endpoint: _Endpoint, payload: dict, timeout: float, action: str) -> dict | None:
    base_url, model, api_key, local = endpoint
    attempt = 0
    started = time.monotonic()
    req_timeout = _effective_timeout(endpoint, timeout, action)

    def _done(status: str, result: dict | None) -> dict | None:
        if local and status == "transport_error":
            _mark_local_unhealthy(endpoint)
        debug_log.log(
            "llm", action=action, status=status, attempts=attempt + 1, duration_s=round(time.monotonic() - started, 3),
            backend="local" if local else "cloud",
        )
        return result

    while True:
        try:
            resp = requests.post(
                f"{base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={"model": model, **payload},
                timeout=req_timeout,
            )
            resp.raise_for_status()
            message = resp.json()["choices"][0]["message"]
            if not isinstance(message, dict):
                return _done("malformed_response", None)
            return _done("ok", message)
        except requests.HTTPError as exc:
            _note_http_error(endpoint, exc, action)
            return _done("http_error", None)
        except requests.ReadTimeout:
            return _done("timeout", None)
        except requests.RequestException:
            if attempt < _MAX_TRANSPORT_RETRIES:
                attempt += 1
                time.sleep(_RETRY_BACKOFF_S)
                continue
            return _done("transport_error", None)
        except (KeyError, IndexError, TypeError, ValueError):
            return _done("malformed_response", None)



_EMOTION_KEYWORDS = {
    "happy": ("happy", "glad", "great", "awesome", "wonderful", "fantastic", "love", "yay", "woohoo"),
    "excited": ("excited", "pumped", "thrilled", "can't wait", "looking forward"),
    "curious": ("curious", "wonder", "interesting", "hmm", "let me think", "that's a good question"),
    "playful": ("playful", "hehe", "haha", "lol", "just kidding", "teasing", "silly"),
    "sad": ("sorry", "sad", "unfortunate", "that sucks", "bummer", "disappointed"),
    "concerned": ("worried", "concerned", "careful", "be careful", "take care", "hope you"),
    "grumpy": ("annoyed", "frustrated", "ugh", "this is stupid", "whatever", "fine"),
    "sleepy": ("tired", "sleepy", "exhausted", "good night", "bedtime", "going to sleep"),
    "proud": ("proud", "well done", "great job", "awesome work", "impressive"),
    "grateful": ("thank you", "thanks", "appreciate", "grateful", "thankful"),
    "nervous": ("nervous", "anxious", "worried", "stressed", "scared"),
    "shocked": ("shocked", "surprised", "wow", "omg", "no way", "unbelievable"),
    "silly": ("silly", "goofy", "ridiculous", "absurd", "lol"),
}

def _infer_emotion_from_text(text: str) -> str | None:
    """Fallback: infer emotion from speech content when JSON parsing fails."""
    lower = text.lower()
    for mood, keywords in _EMOTION_KEYWORDS.items():
        if any(kw in lower for kw in keywords):
            return mood
    return None


def _parse_structured_reply(content: str) -> LlmReply:
    """Best-effort parse of a reply's JSON envelope: real
    JSON wins; a markdown-fenced block (a common model habit) is unwrapped
    first; anything else -- a model that ignored the JSON instruction,
    plain prose, malformed JSON -- degrades to speech with inferred emotion.
    Pure, never raises."""
    raw = content.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw[:4].lower() == "json":
            raw = raw[4:]
        raw = raw.strip()
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        speech = content.strip()
        emotion = _infer_emotion_from_text(speech)
        return LlmReply(speech=speech, emotion=emotion)
    if not isinstance(data, dict):
        speech = content.strip()
        emotion = _infer_emotion_from_text(speech)
        return LlmReply(speech=speech, emotion=emotion)
    speech = data.get("speech")
    emotion = data.get("emotion")
    # Valid JSON with both fields
    if isinstance(speech, str) and speech.strip() and emotion in moods.MOODS:
        return LlmReply(speech=speech.strip(), emotion=emotion)
    # JSON missing speech but has valid emotion: use emotion, raw as speech
    if (not isinstance(speech, str) or not speech.strip()) and emotion in moods.MOODS:
        return LlmReply(speech=content.strip(), emotion=emotion)
    # JSON missing emotion or invalid: infer from speech or raw
    speech = speech if isinstance(speech, str) and speech.strip() else content.strip()
    emotion = emotion if emotion in moods.MOODS else _infer_emotion_from_text(speech)
    return LlmReply(speech=speech, emotion=emotion)


_CONVERSATION_MAX_TOKENS = 130


_PLAIN_OPENERS = frozenset({"i", "i'm", "i've", "i'd", "it", "it's", "that", "that's", "you", "the", "a", "so"})
_GAP_PREFIX_RE = re.compile(r"^\[[^\]]*\]\s*")


def repeated_openers(history: list[dict], window: int = 4) -> list[str]:
    """Words Nikki opened two or more of her last `window` replies with
    ("Oh", "Ooh") -- a verbal tic the model can't see in itself, since each
    reply is written fresh."""
    firsts = []
    for message in history:
        if message.get("role") != "assistant":
            continue
        words = re.findall(r"[a-z']+", _GAP_PREFIX_RE.sub("", message.get("content", "")).lower())
        if words:
            firsts.append(words[0])
    recent = firsts[-window:]
    return sorted({w for w in recent if w not in _PLAIN_OPENERS and recent.count(w) >= 2})


def conversation_messages(
    spoken_text: str,
    context: dict,
    history: list[dict],
    evaluator=None,
) -> list[dict]:
    """The messages for one conversational reply: who Nikki is plus what she
    knows right now (system), the conversation so far, then what the user
    just said -- unless history already ends with it (commands.handle
    records the user's turn before dispatch), so it isn't sent twice."""
    system = (
        f"{_STRUCTURED_SYSTEM_PROMPT}\n\n"
        f"Context right now: {_format_context(context)}.\n"
        "Complete the full thought; do not truncate the speech field."
    )
    if response_length_mode() == "short" and not _DETAIL_ASK_RE.search(spoken_text or ""):
        system += " Keep speech very short: 1-2 brief sentences (under 35 words), no lists."
    if evaluator is not None and hasattr(evaluator, "build_prompt_guidance"):
        guidance = evaluator.build_prompt_guidance()
        if guidance:
            system += f" Anti-repetition guidance: {guidance}"
    else:
        tics = repeated_openers(history)
        if tics:
            system += f" You've been starting replies with {', '.join(repr(w) for w in tics)} -- start differently."
    messages: list[dict] = [{"role": "system", "content": system}, *history]
    last = history[-1] if history else None
    if not last or last.get("role") != "user" or not last.get("content", "").endswith(spoken_text):
        messages.append({"role": "user", "content": spoken_text})
    return messages



def chat_stream(messages: list[dict], *, max_tokens: int = 150, temperature: float = 0.75, json_reply: bool = False):
    """Token-by-token streaming chat completions request.
    Yields string text chunks as they arrive from the API -- from the first
    endpoint (the local brain, then the cloud) that accepts the request.
    json_reply: the messages ask for the {"emotion", "speech"} envelope
    (conversation_messages), so the local brain gets its format reminder."""
    started = time.monotonic()
    first_token = True
    resp = None
    for endpoint in _endpoints():
        sent = messages
        if smol_brain.is_endpoint(endpoint.base_url):
            sent = _for_small_model(messages)
        elif json_reply and endpoint.local and messages and messages[-1].get("role") == "user":
            sent = [*messages[:-1], dict(messages[-1], content=f"{messages[-1]['content']}\n\n{_LOCAL_JSON_REMINDER}")]
        resp = _open_stream(endpoint, sent, max_tokens, temperature)
        if resp is not None:
            break
    if resp is None:
        return
    try:
        for line in resp.iter_lines():
            if not line:
                continue
            decoded = line.decode("utf-8").strip()
            if decoded.startswith("data: "):
                data_str = decoded[6:]
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                    content = chunk["choices"][0]["delta"].get("content", "")
                    if content:
                        if first_token:
                            latency.record("llm", time.monotonic() - started)
                            first_token = False
                        yield content
                except (ValueError, KeyError, IndexError):
                    pass
    except Exception:
        return
    finally:
        resp.close()


def _open_stream(endpoint: _Endpoint, messages: list[dict], max_tokens: int, temperature: float):
    """The streaming response from one endpoint, or None if it couldn't be
    opened."""
    base_url, model, api_key, local = endpoint
    is_local = local or _is_loopback_url(base_url)
    stream_timeout = (5.0, 20.0) if is_local else 12
    request_kwargs = dict(
        url=f"{base_url}/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": True,
        },
        timeout=stream_timeout,
        stream=True,
    )
    attempt = 0
    while True:
        try:
            resp = requests.post(**request_kwargs)
            resp.raise_for_status()
            return resp
        except requests.HTTPError as exc:
            _note_http_error(endpoint, exc)
            debug_log.log("llm", action="stream", status="http_error", model=model,
                          code=getattr(getattr(exc, "response", None), "status_code", None))
            return None
        except requests.ReadTimeout:
            debug_log.log("llm", action="stream", status="timeout", model=model)
            return None
        except requests.RequestException:
            if attempt < _MAX_TRANSPORT_RETRIES:
                attempt += 1
                time.sleep(_RETRY_BACKOFF_S)
                continue
            if local:
                _mark_local_unhealthy(endpoint)
            return None


_MIN_SPOKEN_CHARS = 12
_ABBREVIATIONS = frozenset({"mr", "mrs", "ms", "dr", "st", "vs", "e.g", "i.e", "approx"})
_SPEECH_KEY_RE = re.compile(r'"speech"\s*:\s*"')
_EMOTION_RE = re.compile(r'"emotion"\s*:\s*"([^"\\]*)"')
_JSON_ESCAPES = {'"': '"', "\\": "\\", "/": "/", "b": "", "f": "", "n": " ", "r": " ", "t": " "}


class _SpeechStream:
    """Turns a streamed reply into speakable sentences as the tokens arrive.

    The model is asked for {"emotion": ..., "speech": ...} but may also
    answer in plain prose (or fence the JSON in ```), so both are handled.
    Only the speech string is ever voiced, decoded as it streams (JSON
    escapes included, so a "\\n" is a pause rather than the letter n), and
    each sentence is released as soon as it's complete -- the first one
    can be synthesizing while the model is still writing the rest. The
    emotion is picked up wherever it appears in the object, the moment it
    has fully arrived."""

    def __init__(self) -> None:
        self.raw = ""
        self.emotion: str | None = None
        self.spoke = False
        self._mode: str | None = None
        self._pos = 0
        self._in_speech = False
        self._speech_done = False
        self._buffer = ""

    def feed(self, chunk: str) -> list[str]:
        self.raw += chunk
        if self._mode is None:
            head = self.raw.lstrip()
            if not head:
                return []
            self._mode = "json" if head[0] in "{`" else "text"
        if self._mode == "text":
            self._buffer += chunk
            return self._sentences()
        self._scan_json()
        return self._sentences()

    def finish(self) -> list[str]:
        """Whatever is left once the stream ends."""
        if self._mode == "json" and not self.spoke and not self._buffer.strip():
            reply = _parse_structured_reply(self.raw)
            if reply.speech != self.raw.strip():
                self._buffer = reply.speech
                self.emotion = self.emotion or reply.emotion
        out = self._sentences()
        tail = self._buffer.strip()
        self._buffer = ""
        if tail:
            out.append(tail)
        if out:
            self.spoke = True
        return out

    def _scan_json(self) -> None:
        if self.emotion is None:
            found = _EMOTION_RE.search(self.raw)
            if found and found.group(1) in moods.MOODS:
                self.emotion = found.group(1)
        if self._speech_done:
            return
        if not self._in_speech:
            found = _SPEECH_KEY_RE.search(self.raw, self._pos)
            if not found:
                return
            self._in_speech = True
            self._pos = found.end()
        raw, i = self.raw, self._pos
        while i < len(raw):
            char = raw[i]
            if char == '"':
                self._in_speech, self._speech_done = False, True
                i += 1
                break
            if char != "\\":
                self._buffer += char
                i += 1
                continue
            if i + 1 >= len(raw):
                break
            code = raw[i + 1]
            if code == "u":
                if i + 6 > len(raw):
                    break
                try:
                    decoded = chr(int(raw[i + 2:i + 6], 16))
                except ValueError:
                    decoded = ""
                self._buffer += "" if 0xD800 <= ord(decoded or "a") <= 0xDFFF else decoded
                i += 6
            else:
                self._buffer += _JSON_ESCAPES.get(code, code)
                i += 2
        self._pos = i
        if self._speech_done:
            self._buffer += " "

    def _sentences(self) -> list[str]:
        """Release every complete sentence in the buffer (short ones joined
        to the next), keeping the unfinished remainder."""
        out: list[str] = []
        buf, start, i = self._buffer, 0, 0
        while i < len(buf):
            if buf[i] in ".!?":
                end = i + 1
                while end < len(buf) and buf[end] in ".!?\"')":
                    end += 1
                if end < len(buf) and buf[end].isspace():
                    sentence = buf[start:end].strip()
                    word = sentence.rsplit(None, 1)[-1].rstrip(".").lower() if sentence else ""
                    if word not in _ABBREVIATIONS and len(sentence) >= _MIN_SPOKEN_CHARS:
                        out.append(sentence)
                        start = end
                i = end
            else:
                i += 1
        self._buffer = buf[start:]
        if out:
            self.spoke = True
        return out


def stream_complete_with_history(
    spoken_text: str,
    context: dict,
    history: list[dict],
    evaluator=None,
):
    """One conversational reply -- persona, context, the conversation so
    far (ConversationContext.build_history()) and this utterance -- streamed
    sentence by sentence while the model is still writing it.

    Yields (sentence, emotion) tuples: ("Some sentence.", None) for each
    sentence to voice, and ("", emotion) once -- as soon as the reply's
    emotion is known, which with the emotion-first JSON shape is before the
    first sentence, so the voice, face and body can all start in it."""
    messages = conversation_messages(spoken_text, context, history, evaluator=evaluator)
    tokens = 300 if _DETAIL_ASK_RE.search(spoken_text or "") else conversation_max_tokens()
    generator = chat_stream(messages, max_tokens=tokens, temperature=0.8, json_reply=True)
    if generator is None:
        return

    stream = _SpeechStream()
    guard = reply_guard.ReplyGuard()
    announced = False
    for chunk in generator:
        sentences = stream.feed(chunk)
        if stream.emotion and not announced:
            announced = True
            yield "", stream.emotion
        for sentence in sentences:
            for line in guard.check(sentence):
                yield line, None
        if guard.blocked:
            close = getattr(generator, "close", None)
            if close is not None:
                close()
            break
    if not guard.blocked:
        for sentence in stream.finish():
            for line in guard.check(sentence):
                yield line, None
    for line in guard.finish():
        yield line, None
    if stream.emotion and not announced:
        yield "", stream.emotion


