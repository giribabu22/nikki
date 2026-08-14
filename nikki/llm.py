"""Optional contextual AI fallback (Phase 11 of the living-companion
roadmap).

commands.py's flat if/elif dispatcher keeps its exact fast path for every
*matched* phrase. ONLY the "I'm still learning that one" fallback for
unmatched input routes through here -- and only when an API key is
configured (NIKKI_LLM_API_KEY). Without a key this module is inert:
available() is False and complete() returns None, so the pet says the
original canned line -- fully offline, no behavior change, no cost.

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
import time
from datetime import datetime
from typing import NamedTuple

import requests

from . import moods
from .routine import bucket_for_hour

_DEFAULT_BASE_URL = "https://api.openai.com/v1"
_DEFAULT_MODEL = "gpt-4o-mini"
_MAX_EVENTS = 5

_SYSTEM_PROMPT = (
    "You are Nikki, a small friendly desktop companion pet. The user just "
    "said something you don't have a canned response for. Answer in one or "
    "two short, warm spoken sentences, in character, and mention the "
    "context below only when it naturally fits. Never break the pet persona, "
    "never output markdown, never ask for a payment or signup."
)

# Structured variant (complete_with_emotion): same persona, but asks for a
# JSON envelope so the reply can also nudge the pet's mood/animation. Not
# JSON-mode-enforced (see _parse_structured_reply) -- some
# NIKKI_LLM_BASE_URL backends won't support response_format=json_object, so
# this is a best-effort instruction, not a hard requirement.
_STRUCTURED_SYSTEM_PROMPT = (
    _SYSTEM_PROMPT
    + ' Respond with ONLY a JSON object of the form {"speech": "...", '
    '"emotion": "..."} where emotion is one of: ' + ", ".join(moods.MOODS) + " "
    "(omit the emotion field, or use null, if none clearly fits). "
    "No text outside the JSON object."
)


class LlmReply(NamedTuple):
    """Structured result of complete_with_emotion(): speech is always a
    usable string (falling back to the model's raw text when it didn't
    return JSON), emotion is one of moods.MOODS or None."""

    speech: str
    emotion: str | None


def available() -> bool:
    """True when an API key is configured -- the only gate between the pet
    and the cloud. Read lazily so tests (and the user) can toggle it."""
    return bool(os.getenv("NIKKI_LLM_API_KEY", "").strip())


def _config() -> tuple[str, str, str]:
    return (
        os.getenv("NIKKI_LLM_BASE_URL", _DEFAULT_BASE_URL).rstrip("/"),
        os.getenv("NIKKI_LLM_MODEL", _DEFAULT_MODEL),
        os.getenv("NIKKI_LLM_API_KEY", ""),
    )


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


def build_context(state) -> dict:
    """Assemble the context payload from NikkiState: recent needs, current
    mood, last N memory-log events, affection tier, the time-of-day routine
    bucket (Phase 7), the most recently focused app, and how long since the
    last logged interaction. Pure (no I/O beyond the memory store's own
    read) so tests can drive it with a fake state."""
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
    return {
        "needs": needs,
        "mood": getattr(state, "mood", None),
        "memory_events": recent,
        "affection": getattr(affection, "level", None),
        "hour": hour,
        # Phase 7's routine bucket for the current hour (night/morning/
        # midday/evening/late_evening -- the same ones moods.py uses).
        "time_of_day": bucket_for_hour(hour),
        "recent_app": recent_app,
        "last_interaction_s": last_event_s,
    }


def _format_context(context: dict) -> str:
    parts = []
    if context.get("time_of_day"):
        parts.append(f"time of day: {context['time_of_day']}")
    if context.get("mood"):
        parts.append(f"current mood: {context['mood']}")
    if context.get("needs"):
        needs = ", ".join(f"{name} {value}" for name, value in context["needs"].items())
        parts.append(f"recent needs: {needs}")
    if context.get("recent_app"):
        parts.append(f"user was last in: {context['recent_app']}")
    if context.get("last_interaction_s") is not None:
        parts.append(f"last interaction: {_humanize_seconds(context['last_interaction_s'])}")
    if context.get("affection"):
        parts.append(f"our relationship: {context['affection']}")
    if context.get("memory_events"):
        seen = "; ".join(f"{event}:{value}" for event, value in context["memory_events"])
        parts.append(f"recently noticed: {seen}")
    return "; ".join(parts) or "no particular context"


def chat(messages: list[dict], *, max_tokens: int = 60, temperature: float = 0.8) -> str | None:
    """Low-level chat-completion call shared by complete() (the unmatched-
    input fallback) and other callers that need the model in a different
    persona/shape, e.g. interview.py's interviewer/evaluator prompts.
    Returns the reply text, or None on any failure (no key, network error,
    timeout, malformed response). Never raises."""
    if not available():
        return None
    base_url, model, api_key = _config()
    try:
        resp = requests.post(
            f"{base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
            timeout=12,
        )
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return content.strip() or None if content else None
    except (requests.RequestException, KeyError, IndexError, TypeError, ValueError):
        # ValueError covers json.JSONDecodeError (resp.json() on bad data).
        # AttributeError isn't needed here since `content` is checked for
        # truthiness before .strip() is ever called on it -- a provider
        # returning "content": null (e.g. a filtered response) used to
        # raise AttributeError straight past this except clause and crash
        # the whole voice-command job, printing "that one didn't work"
        # with no spoken feedback at all.
        return None


def complete(spoken_text: str, context: dict) -> str | None:
    """One chat-completion call for the unmatched-input fallback. Returns
    the model's reply text, or None on any failure (no key, network error,
    timeout, malformed response) so the caller falls back to the canned
    line. Never raises."""
    user_prompt = (
        f"[context] {_format_context(context)}\n"
        f"The user said: {spoken_text}\n"
        "Reply as Nikki, in character, one or two short spoken sentences."
    )
    return chat(
        [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=60,
        temperature=0.8,
    )


def _parse_structured_reply(content: str) -> LlmReply:
    """Best-effort parse of complete_with_emotion()'s JSON envelope: real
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


def complete_with_emotion(spoken_text: str, context: dict) -> LlmReply | None:
    """Structured variant of complete() for call sites that should also
    drive mood/animation off the reply (see ui_reactions.py's
    _on_llm_emotion). Returns None only when chat() itself fails (no key,
    network error, malformed HTTP envelope) -- a model that replies with
    plain text instead of JSON still yields an LlmReply with emotion=None,
    never None, so callers keep exactly complete()'s graceful-degradation
    shape."""
    user_prompt = (
        f"[context] {_format_context(context)}\n"
        f"The user said: {spoken_text}\n"
        "Reply as Nikki, in character, as the JSON object described."
    )
    content = chat(
        [
            {"role": "system", "content": _STRUCTURED_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=60,
        temperature=0.8,
    )
    if content is None:
        return None
    return _parse_structured_reply(content)
