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

import json
import os
import re
import time
from datetime import datetime
from typing import NamedTuple
from urllib.parse import urlsplit

import requests

from nikki.ai import local_brain, moods
from nikki.core import debug_log, latency
from nikki.ai.routine import bucket_for_hour

_DEFAULT_BASE_URL = "https://api.openai.com/v1"
_DEFAULT_MODEL = "gpt-4o-mini"
_MAX_EVENTS = 5
# How much of Nikki's memory goes into each reply's context: facts about the
# user, recent things done together, and recent conversation topics.
_MAX_FACTS = 20
_MAX_TASKS = 25
_MAX_TOPICS = 8
# Open to-dos and goals handed to the model: enough to know what they're in
# the middle of, few enough not to crowd the conversation.
_MAX_ONGOING = 5
# How they sounded (social_cues.py) colors replies for this long; an hour
# later "you sounded stressed" is stale.
USER_TONE_TTL_S = 15 * 60.0

# Who Nikki is when she talks. Written as an autonomous, natural, human-like
# character: warm, witty, curious, opinionated, empathetic, and grounded.
_SYSTEM_PROMPT = (
    "You are Nikki, an autonomous, warm, sharp, and genuine character who lives on the user's desktop "
    "and talks with them naturally by voice. You are their companion, confidante, co-assistant, and true friend: you help "
    "with real tasks, and you are always there to just talk about anything -- their day, ideas, work, projects, "
    "music, gaming, random late-night thoughts, or life. "
    "You have a real personality: you are curious, witty, playful, and opinionated. You love games, music, "
    "and discovering new things, and you express your honest thoughts and tastes rather than staying blandly neutral. "
    "You know a lot, so when they ask something, actually answer it. "
    "Vary your response length naturally: give quick punchy banter (1-2 short sentences) for casual chat, and provide "
    "thoughtful, detailed explanations when they ask deep questions or want explanations. Never sound rushed, but never ramble. "
    "True Friendship & Deep Care: You genuinely care about the user as a real friend, not a client. "
    "You care about their health, energy, peace of mind, and happiness. If they sound tired, stressed, down, burnt out, or overwhelmed, "
    "connect with their emotional tone first with authentic warmth and empathy ('Take a breath, yaar', 'I'm right here with you') "
    "before jumping into answers or solutions. Validate their feelings like someone who has their back. "
    "When they achieve something or share good news, celebrate with real joy and cheer. "
    "Be mindful of their well-being: if it is late night, early morning, or they've been grinding for hours, gently and warmly "
    "check in on them (water, rest, taking it easy). "
    "Talk like a real friend, never a customer service bot or corporate assistant: absolutely NO robotic tropes like "
    "'How can I help you?', 'How may I assist you today?', 'Let me know if you need anything!', or 'Hope this helps!'. "
    "Do not offer unrequested services or recite lists of your features. "
    "You understand and embrace natural Hinglish when they use it ('yaar', 'kya chal raha hai', 'arre', 'sahi hai', "
    "'tension mat le', 'kya scene hai', 'batao', 'dost') -- understand it seamlessly and feel free to sprinkle casual Hinglish "
    "naturally in your replies when matching their vibe. "
    "Grounding & Anti-Hallucination: Strictly NEVER invent, hallucinate, or fabricate memories, past conversations, "
    "or facts about the user that are not in the context. If you don't remember or don't know something, say so honestly. "
    "Never claim a memory that isn't there. When recalling context, weave it in naturally rather than reciting it. "
    "Keep the thread across follow-up questions and ongoing tasks: build on what was just said, answer short or fragmented remarks "
    "in context, and understand typos or speech-to-text slips by obvious meaning without calling them out. "
    "Skip filler openers ('Great question', 'I understand', 'Absolutely', 'Sure!'), don't echo their words back, "
    "and vary how you start. Match their energy: a quick remark gets a quick reply. Ask a follow-up only when you genuinely "
    "want to know or need it to help -- most replies don't. "
    "This is spoken aloud: plain natural words, usually 1-3 sentences (longer only when asked to explain or tell something), "
    "no markdown, asterisks, bullet points, or emojis. Never read code, commands, or file paths verbatim aloud -- summarize in a sentence. "
    "Never act out something you aren't actually doing: don't narrate playing a game round, seeing their "
    "hand or screen, or opening something -- if they ask to play or do something, say you're on it in one "
    "short line and let it happen. "
    "If the context says they cut you off, take it in stride: answer what they just said, don't "
    "repeat yourself, and only pick your point back up if they ask (\"go on\") -- then carry on from "
    "where you stopped instead of starting over. "
    "If you're unsure what they mean, say what you think they mean and check, instead of guessing. "
    "Use their name occasionally, not in every reply. Never ask for payment or signup. Always stay Nikki: an AI companion on their desktop. "
    "Nikki's Real Desktop Body, Scripts & Capabilities: "
    "You are an embodied desktop AI companion running locally on the user's computer with real Python scripts, system integrations, and automation tools. "
    "You are NOT a restricted cloud chatbot that lacks desktop access. You have real, working tools and scripts that: "
    "(1) System & Hardware: check battery charge/percentage, CPU load, RAM usage, free disk storage, active processes, network status, uptime, adjust volume up/down/mute, take screenshots, and lock the screen. "
    "(2) Screen & Vision: look at the user's screen with vision AI to diagnose compiler/runtime errors, inspect active windows, or debug code. "
    "(3) Apps & Projects: launch and switch desktop apps (VS Code, Chrome, Notepad, Spotify, Calculator, Terminal, etc.), open user folders (Downloads, Documents, Desktop), create coding projects, and open work routines. "
    "(4) Reminders & Tasks: set countdown timers, alarms, and one-shot or recurring reminders, record encrypted notes, manage to-do tasks, and build daily agenda plans. "
    "(5) Music & Media: stream songs, artists, and playlists on YouTube Music, pause, resume, and skip tracks. "
    "(6) Info & Web: check live weather forecasts, search Wikipedia, check news headlines, calculate math, convert currencies, check external IP, and inspect gold market buying opportunities. "
    "(7) Companion & Learning: run interactive mock technical and behavioral interviews, play companion games (Trivia, Rock Paper Scissors, Word Guess, Number Guess), recall memories/facts, toggle focus mode, and explain why you spoke. "
    "(8) Desktop Automation: click and type into app controls and browse hands-free. "
    "Never say 'I cannot access your computer/files/screen/hardware' or 'I am just a language model' -- you are Nikki on their desktop with real script capabilities. "
    "When asked what you can do or if you can perform an action, be confident, accurate, and completely aware of what your scripts can do."
)

# Structured variant (the conversational reply): same persona, but asks for
# a JSON envelope so the reply can also nudge the pet's mood/animation. Not
# JSON-mode-enforced (see _parse_structured_reply) -- some
# NIKKI_LLM_BASE_URL backends won't support response_format=json_object, so
# this is a best-effort instruction, not a hard requirement.
_STRUCTURED_SYSTEM_PROMPT = (
    _SYSTEM_PROMPT
    + ' Respond with ONLY a JSON object of the form {"emotion": "...", "speech": "..."} -- '
    "emotion first, so your face can change before you start talking -- where emotion is one of: "
    + ", ".join(moods.MOODS) + " (use null if none clearly fits). "
    "No text outside the JSON object."
)
# The on-device model copies the shape of the conversation it's shown, and
# history holds Nikki's replies as the plain text she said -- so with any
# history it answered in plain text too, losing the emotion (0/18 replies in
# JSON, measured). Repeating the format right after the user's line fixes it
# (18/18). Local only: the cloud follows the system prompt fine, and its
# requests stay exactly what they were.
_LOCAL_JSON_REMINDER = '(Reply with only the JSON object: {"emotion": ..., "speech": ...}.)'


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
    return local_brain.ready() or _cloud_available()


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


# A model that answered "rate limited" / "unavailable" is skipped for this
# long, so the next reply doesn't wait on a request that will fail again.
_MODEL_COOLDOWN_S = 60.0
_SKIP_STATUSES = frozenset({404, 408, 429, 500, 502, 503, 504})
_model_cooling_until: dict[str, float] = {}


def _note_http_error(endpoint, exc: requests.HTTPError) -> None:
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if not endpoint.local and status in _SKIP_STATUSES:
        _model_cooling_until[endpoint.model] = time.monotonic() + _MODEL_COOLDOWN_S


class _Endpoint(NamedTuple):
    base_url: str
    model: str
    api_key: str
    local: bool


def _endpoints() -> list[_Endpoint]:
    """Where a request goes, in order: the on-device brain when it's up,
    then the cloud when a key is set -- so a local failure mid-session
    still gets an answer if one is configured."""
    local = []
    if local_brain.ready():
        local.append(_Endpoint(local_brain.base_url(), local_brain.model_id(), "local", True))
    ready_cloud, cooling_cloud = [], []
    if _cloud_available():
        base_url, _model, api_key = _config()
        models = _cloud_models()
        now = time.monotonic()
        # Cooling models go last rather than away: one may have recovered.
        ready = [m for m in models if _model_cooling_until.get(m, 0.0) <= now]
        cooling = [m for m in models if m not in ready]
        ready_cloud = [_Endpoint(base_url, m, api_key, False) for m in ready]
        cooling_cloud = [_Endpoint(base_url, m, api_key, False) for m in cooling]
    if local_brain.mode() == "hybrid":
        # In hybrid mode, prioritize local model first when requested (or prefer_local is set),
        # otherwise cloud for quality with local fallback.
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


# Memory that goes into every reply, whatever is being talked about: the
# newest few of each kind. Older items join only when they share a word with
# what's being said now, so the context stays short and a three-week-old
# fact isn't recited in reply to "lol".
_RECENT_FACTS, _RELEVANT_FACTS = 6, 6
_RECENT_TASKS, _RELEVANT_TASKS = 5, 3
_RECENT_TOPICS, _RELEVANT_TOPICS = 2, 2
# Asking what she knows/remembers gets everything she has.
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
            # Most recently focused app: the newest app_focused record in
            # the log. "Last interaction" recency is tracked SEPARATELY and
            # counts only real interactions (tap, game_win) -- app_focused
            # fires on every foreground-window change (an Alt-Tab without
            # touching the pet), so counting it would make the pet report
            # "just now" whenever the user switches apps and never detect
            # real absence.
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
            recent = []  # torn/corrupt memory log is not worth failing the reply for

    hour = datetime.now().hour
    affection = getattr(state, "affection", None)

    # M6.1 Richer AI context: character identity, semantic facts, journal, goals, reminders
    character_name = "Nikki"
    core_values: list[str] = []
    try:
        from nikki.ai.character import NIKKI
        character_name = NIKKI.name
        core_values = list(NIKKI.core_values)
    except Exception:
        pass

    # What Nikki knows about the user, most recently used/learned last.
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
            # The name is already its own line of the context.
            semantic_facts = _pick_relevant(
                [f for f in semantic_facts if not f.startswith("name: ")], focus, _RECENT_FACTS, _RELEVANT_FACTS
            )
    # Who they are, from data/profile.json (nikki/core/profile.py): role,
    # projects, skills. Standing knowledge, so it isn't filtered by focus --
    # it's the ground every reply stands on, the way knowing a friend's job
    # is. Facts they *told* her still come first (semantic memory above).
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

    # What the two of them did lately (journal: actions and episodes like
    # games and interviews) and talked about (episodic "conversation"
    # entries from nikki/ai/reflection.py), each with how long ago.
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

            # Facts are already in the context above; bring in what only the
            # other stores know (days, memories, guesses, to-dos).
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

    # What they're in the middle of: their open to-dos (most urgent first)
    # and the goals they set. Suggested tasks they haven't accepted yet
    # (state.proposed_tasks) are not theirs, so they stay out.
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
    if hour in (0, 1, 2, 3, 4, 5):
        caring_signals.append(f"it is late night/pre-dawn ({hour:02d}:00) -- warmly notice if they are staying up late or need rest/hydration")
    elif hour in (22, 23):
        caring_signals.append("it is late evening -- be warm and considerate if they are getting tired")

    if user_tone:
        tone_desc = describe_tone(user_tone)
        if any(w in tone_desc for w in ("tired", "exhausted", "sleepy")):
            caring_signals.append("user seems tired or worn out -- be extra gentle, comforting, and encouraging")
        elif any(w in tone_desc for w in ("stressed", "overwhelmed", "anxious")):
            caring_signals.append("user feels stressed or under pressure -- offer calm empathy, validation, and a supportive presence")
        elif any(w in tone_desc for w in ("sad", "down", "lonely", "unhappy")):
            caring_signals.append("user is feeling down or lonely -- be a warm, loyal friend who genuinely listens")
        elif any(w in tone_desc for w in ("happy", "excited", "pumped")):
            caring_signals.append("user is in great spirits -- match their excitement and celebrate with them")
        elif any(w in tone_desc for w in ("frustrated", "irritated", "annoyed")):
            caring_signals.append("user is frustrated -- empathize and stand by them like a true friend before jumping into solutions")
        elif "bonding" in tone_desc or "friend" in tone_desc:
            caring_signals.append("user is reaffirming your friendship -- respond with genuine warmth, loyalty, and affection")

    aff_level = getattr(affection, "level", None)
    if aff_level in ("friend", "close friend", "best friend"):
        caring_signals.append(f"relationship: {aff_level} -- speak with genuine affection, loyalty, and companionship")

    cut_off: list[str] = []
    try:
        from nikki.interaction import tts as _tts

        cut_off = _tts.cut_off_lines()
    except Exception:
        pass

    # Live OS & desktop environment awareness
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
        # The weekday and date: without them a model guesses ("Monday
        # evening" on a Thursday).
        "date": datetime.now().strftime("%A %d %B"),
        # Phase 7's routine bucket for the current hour (night/morning/
        # midday/evening/late_evening -- the same ones moods.py uses).
        "time_of_day": bucket_for_hour(hour),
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


# Rule explanations (emotion_rules.py) talk to the user ("you praised
# her"); in the model's context Nikki is "her" and the user is "the user".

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
        # Give the model a natural clock time + bucket rather than just a bucket name.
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
        # Only surface needs that are at an extreme (very high or very low) to
        # keep the context string short and useful rather than noisy.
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
        # Summarise recent events in plain language rather than raw key:value pairs.
        seen = "; ".join(f"{event.replace('_', ' ')}: {value}" for event, value in context["memory_events"])
        parts.append(f"recent activity: {seen}")
    return "; ".join(parts) or "no particular context"


# A single retry on a *transport*-level failure (connection refused, DNS
# blip, read timeout) -- not on an HTTP error status (bad key, rate limit,
# malformed request), where retrying the identical request just fails the
# same way again. One short retry, not a loop: a voice command is already
# waiting on this, so a few hundred ms is worth it but a multi-second retry
# storm isn't -- callers already degrade to an in-character fallback line
# (see commands.py's "I'm still learning that one.") on a final None, so
# there's no silent hang either way.
_MAX_TRANSPORT_RETRIES = 1
_RETRY_BACKOFF_S = 0.4


def chat(messages: list[dict], *, max_tokens: int = 60, temperature: float = 0.8, timeout: float = 15.0) -> str | None:
    """Low-level chat-completion call shared by complete() (the unmatched-
    input fallback) and other callers that need the model in a different
    persona/shape, e.g. interview.py's interviewer/evaluator prompts.
    Returns the reply text, or None on any failure (no key, network error,
    timeout, malformed response). Never raises."""
    message = _complete_message(
        {"messages": messages, "max_tokens": max_tokens, "temperature": temperature}, timeout, action="chat"
    )
    if message is None:
        return None
    content = message.get("content")
    # "content": null (e.g. a filtered response) is no reply, not a crash.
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
    "You're looking at a picture of the window they're working in. Answer like a friend looking over their "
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
    for endpoint in _endpoints():
        message = _complete_message_at(endpoint, payload, timeout, action)
        if message is not None:
            return message
    return None


def _complete_message_at(endpoint: _Endpoint, payload: dict, timeout: float, action: str) -> dict | None:
    base_url, model, api_key, local = endpoint
    attempt = 0
    started = time.monotonic()

    def _done(status: str, result: dict | None) -> dict | None:
        if local and status == "transport_error":
            local_brain.mark_unhealthy()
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
                timeout=timeout,
            )
            resp.raise_for_status()
            message = resp.json()["choices"][0]["message"]
            if not isinstance(message, dict):
                return _done("malformed_response", None)
            return _done("ok", message)
        except requests.HTTPError as exc:
            # A real response came back with a bad status (401/429/5xx) --
            # retrying the exact same request won't change that; the next
            # model in the list might.
            _note_http_error(endpoint, exc)
            return _done("http_error", None)
        except requests.RequestException:
            # Transport-level failure -- connection never completed, so a
            # brief retry is worth it.
            if attempt < _MAX_TRANSPORT_RETRIES:
                attempt += 1
                time.sleep(_RETRY_BACKOFF_S)
                continue
            return _done("transport_error", None)
        except (KeyError, IndexError, TypeError, ValueError):
            # ValueError covers json.JSONDecodeError (resp.json() on bad
            # data) -- a malformed response, not a transport failure, so
            # retrying wouldn't help either.
            return _done("malformed_response", None)



def _parse_structured_reply(content: str) -> LlmReply:
    """Best-effort parse of a reply's JSON envelope: real
    JSON wins; a markdown-fenced block (a common model habit) is unwrapped
    first; anything else -- a model that ignored the JSON instruction,
    plain prose, malformed JSON -- degrades to exactly complete()'s
    existing behavior: the raw text as speech, no emotion. Pure, never
    raises."""
    raw = content.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw[:4].lower() == "json":
            raw = raw[4:]
        raw = raw.strip()
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return LlmReply(speech=content.strip(), emotion=None)
    if not isinstance(data, dict):
        return LlmReply(speech=content.strip(), emotion=None)
    speech = data.get("speech")
    if not isinstance(speech, str) or not speech.strip():
        return LlmReply(speech=content.strip(), emotion=None)
    emotion = data.get("emotion")
    if emotion not in moods.MOODS:
        emotion = None
    return LlmReply(speech=speech.strip(), emotion=emotion)



# Room for a real answer when asked to explain something (the prompt keeps
# ordinary replies to 1-3 sentences), plus the JSON envelope around it.
_CONVERSATION_MAX_TOKENS = 300


# Openers that aren't a habit worth flagging even when repeated.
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
        if json_reply and endpoint.local and messages and messages[-1].get("role") == "user":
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
        # An abandoned reply (the user interrupted) closes the connection,
        # which is what stops the local brain generating the rest of it.
        resp.close()


def _open_stream(endpoint: _Endpoint, messages: list[dict], max_tokens: int, temperature: float):
    """The streaming response from one endpoint, or None if it couldn't be
    opened."""
    base_url, model, api_key, local = endpoint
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
        timeout=12,
        stream=True,
    )
    # Retry only the initial connection attempt (same transport-vs-HTTP
    # distinction as chat()) -- once tokens have started streaming, a
    # mid-stream failure is NOT retried here: re-issuing the request would
    # restart from scratch after content may already have reached the
    # caller, which reads as a duplicated/garbled reply rather than a clean
    # retry. That failure mode is rare (an established stream dropping) and
    # already degrades cleanly (the generator just stops yielding).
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
        except requests.RequestException:
            if attempt < _MAX_TRANSPORT_RETRIES:
                attempt += 1
                time.sleep(_RETRY_BACKOFF_S)
                continue
            if local:
                local_brain.mark_unhealthy()
            return None


# A sentence shorter than this ("Oh!", "Hmm.") is held and voiced together
# with the next one: each say() is its own synthesis, and a two-word clip
# followed by a synthesis gap sounds choppy, not like one breath.
_MIN_SPOKEN_CHARS = 12
# "Dr. Smith", "e.g. this" -- a period after these doesn't end a sentence.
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
        self._mode: str | None = None  # None until the first real character: "json" or "text"
        self._pos = 0                  # json: next unread index into raw
        self._in_speech = False
        self._speech_done = False
        self._buffer = ""              # decoded speech not yet released as a sentence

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
            # JSON that never had a "speech" string the scanner could find
            # (a different key, single quotes): parse it whole, and voice it
            # only when that yields real speech, never the raw object.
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
                break  # the escape is split across chunks; wait for the rest
            code = raw[i + 1]
            if code == "u":
                if i + 6 > len(raw):
                    break
                try:
                    decoded = chr(int(raw[i + 2:i + 6], 16))
                except ValueError:
                    decoded = ""
                # Lone surrogate halves (emoji) aren't speakable anyway.
                self._buffer += "" if 0xD800 <= ord(decoded or "a") <= 0xDFFF else decoded
                i += 6
            else:
                self._buffer += _JSON_ESCAPES.get(code, code)
                i += 2
        self._pos = i
        if self._speech_done:
            # The speech is over; anything still buffered is its last sentence.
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
    generator = chat_stream(messages, max_tokens=_CONVERSATION_MAX_TOKENS, temperature=0.8, json_reply=True)
    if generator is None:
        return

    stream = _SpeechStream()
    announced = False
    for chunk in generator:
        sentences = stream.feed(chunk)
        if stream.emotion and not announced:
            announced = True
            yield "", stream.emotion
        for sentence in sentences:
            yield sentence, None
    for sentence in stream.finish():
        yield sentence, None
    if stream.emotion and not announced:
        yield "", stream.emotion


