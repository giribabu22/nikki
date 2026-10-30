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
import re
import time
from datetime import datetime
from typing import NamedTuple

import requests

from nikki.ai import moods
from nikki.core import debug_log
from nikki.ai.routine import bucket_for_hour

_DEFAULT_BASE_URL = "https://api.openai.com/v1"
_DEFAULT_MODEL = "gpt-4o-mini"
_MAX_EVENTS = 5

_SYSTEM_PROMPT = (
    "You are Nikki, an intelligent desktop assistant — sharp, observant, and genuinely "
    "warm. You combine the capability of JARVIS with a real personality. "
    "The user said something outside your command set; give a helpful, direct spoken reply. "
    "Rules: (1) Be useful first, warm second. (2) Reply in 1-3 natural spoken sentences — "
    "never cut off mid-thought. (3) Reference the context below only when it adds value. "
    "(4) Never say 'I cannot' — say what you CAN do. (5) Never output markdown, asterisks, "
    "bullet points, or headers. (6) Never ask for payment or signup. (7) Stay in character always."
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

    # M6.1 Richer AI context: character identity, semantic facts, journal, goals, reminders
    character_name = "Nikki"
    core_values: list[str] = []
    try:
        from nikki.ai.character import NIKKI
        character_name = NIKKI.name
        core_values = list(NIKKI.core_values)
    except Exception:
        pass

    semantic_facts: list[str] = []
    try:
        from nikki.ai.semantic_memory import recall
        facts = recall(limit=5)
        semantic_facts = [f"{f.predicate}: {f.value}" for f in facts]
    except Exception:
        pass

    journal_recent: list[str] = []
    plan_today: str | None = None
    journal = getattr(state, "journal", None)
    if journal:
        try:
            if hasattr(journal, "today_summary"):
                summary = journal.today_summary()
                plan_today = summary.get("plan")
            if hasattr(journal, "tail"):
                entries = journal.tail(limit=8)
                journal_recent = [f"{e.get('action')}: {e.get('text') or e.get('app') or ''}" for e in entries if isinstance(e, dict)]
        except Exception:
            pass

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
        "character_name": character_name,
        "core_values": core_values,
        "semantic_facts": semantic_facts,
        "journal_recent": journal_recent,
        "plan_today": plan_today,
        "open_thread": open_thread_q,
        "current_goal": current_goal,
        "pending_reminders": pending_reminders,
    }


def _format_context(context: dict) -> str:
    parts = []
    if context.get("character_name"):
        vals = ", ".join(context.get("core_values", []))
        parts.append(f"assistant: {context['character_name']} ({vals})")
    now_hour = context.get("hour")
    if context.get("time_of_day") and now_hour is not None:
        # Give the model a natural clock time + bucket rather than just a bucket name.
        hour_str = f"{now_hour % 12 or 12}{'am' if now_hour < 12 else 'pm'}"
        parts.append(f"time: {hour_str} ({context['time_of_day']})")
    elif context.get("time_of_day"):
        parts.append(f"time of day: {context['time_of_day']}")
    if context.get("mood"):
        parts.append(f"Nikki's mood: {context['mood']}")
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
    if context.get("last_interaction_s") is not None:
        parts.append(f"last talked: {_humanize_seconds(context['last_interaction_s'])}")
    if context.get("affection"):
        parts.append(f"relationship tier: {context['affection']}")
    if context.get("semantic_facts"):
        facts_str = "; ".join(context["semantic_facts"][:4])
        parts.append(f"known facts: {facts_str}")
    if context.get("plan_today"):
        parts.append(f"today's plan: {context['plan_today']}")
    if context.get("open_thread"):
        parts.append(f"waiting on question: '{context['open_thread']}'")
    if context.get("current_goal"):
        parts.append(f"current goal: {context['current_goal']}")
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


def chat(messages: list[dict], *, max_tokens: int = 60, temperature: float = 0.8) -> str | None:
    """Low-level chat-completion call shared by complete() (the unmatched-
    input fallback) and other callers that need the model in a different
    persona/shape, e.g. interview.py's interviewer/evaluator prompts.
    Returns the reply text, or None on any failure (no key, network error,
    timeout, malformed response). Never raises."""
    if not available():
        return None
    base_url, model, api_key = _config()
    attempt = 0
    started = time.monotonic()

    def _done(status: str, result: str | None) -> str | None:
        debug_log.log(
            "llm", action="chat", status=status, attempts=attempt + 1, duration_s=round(time.monotonic() - started, 3)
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
            return _done("ok", content.strip() or None if content else None)
        except requests.HTTPError:
            # A real response came back with a bad status (401/429/5xx) --
            # retrying the exact same request won't change that.
            return _done("http_error", None)
        except requests.RequestException:
            # Transport-level failure -- connection never completed, so a
            # brief retry is worth it. AttributeError isn't needed for the
            # parsing exceptions below since `content` is checked for
            # truthiness before .strip() is ever called on it.
            if attempt < _MAX_TRANSPORT_RETRIES:
                attempt += 1
                time.sleep(_RETRY_BACKOFF_S)
                continue
            return _done("transport_error", None)
        except (KeyError, IndexError, TypeError, ValueError):
            # ValueError covers json.JSONDecodeError (resp.json() on bad
            # data) -- a malformed response, not a transport failure, so
            # retrying wouldn't help either. A provider returning
            # "content": null (e.g. a filtered response) used to raise
            # AttributeError straight past the old except clause and crash
            # the whole voice-command job with no spoken feedback at all;
            # covered by the truthiness check above, not this clause.
            return _done("malformed_response", None)


def complete(spoken_text: str, context: dict) -> str | None:
    """One chat-completion call for the unmatched-input fallback. Returns
    the model's reply text, or None on any failure (no key, network error,
    timeout, malformed response) so the caller falls back to the canned
    line. Never raises."""
    user_prompt = (
        f"[context] {_format_context(context)}\n"
        f"The user said: {spoken_text}\n"
        "Reply as Nikki — helpful and direct, 1-3 complete spoken sentences."
    )
    return chat(
        [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=120,
        temperature=0.75,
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
        "Reply as Nikki — helpful and direct, as the JSON object described. "
        "Complete the full thought; do not truncate the speech field."
    )
    content = chat(
        [
            {"role": "system", "content": _STRUCTURED_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=120,
        temperature=0.75,
    )
    if content is None:
        return None
    return _parse_structured_reply(content)


def complete_with_history(
    spoken_text: str,
    context: dict,
    history: list[dict],
) -> LlmReply | None:
    """Like complete_with_emotion() but also injects real conversation
    history so the model sees what was said before this turn.

    `history` is a list of {"role": ..., "content": ...} dicts produced
    by ConversationContext.build_history().  It is spliced between the
    system prompt and the current user prompt, giving the model true
    multi-turn memory without increasing the number of API calls.

    Falls back gracefully to complete_with_emotion()-style behaviour
    when history is empty (first turn, or after a clear()).

    Returns None only on network / API failure; a model that replies
    with plain text instead of JSON still yields an LlmReply.
    """
    user_prompt = (
        f"[context] {_format_context(context)}\n"
        f"The user said: {spoken_text}\n"
        "Reply as Nikki — helpful and direct, as the JSON object described. "
        "Consider the conversation history above when crafting your reply. "
        "Complete the full thought; do not truncate the speech field."
    )
    messages: list[dict] = [
        {"role": "system", "content": _STRUCTURED_SYSTEM_PROMPT},
    ]
    # Inject real conversation turns so the model actually sees the
    # exchange rather than just reading a summary.  History entries are
    # already in {"role": ..., "content": ...} form from build_history().
    messages.extend(history)
    messages.append({"role": "user", "content": user_prompt})

    content = chat(
        messages,
        max_tokens=150,   # slightly larger: follow-up replies often need more room
        temperature=0.75,
    )
    if content is None:
        return None
    return _parse_structured_reply(content)


def chat_stream(messages: list[dict], *, max_tokens: int = 150, temperature: float = 0.75):
    """Token-by-token streaming chat completions request.
    Yields string text chunks as they arrive from the API."""
    if not available():
        return
    base_url, model, api_key = _config()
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
            break
        except requests.HTTPError:
            return
        except requests.RequestException:
            if attempt < _MAX_TRANSPORT_RETRIES:
                attempt += 1
                time.sleep(_RETRY_BACKOFF_S)
                continue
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
                        yield content
                except (ValueError, KeyError, IndexError):
                    pass
    except Exception:
        return


def stream_complete_with_history(
    spoken_text: str,
    context: dict,
    history: list[dict],
):
    """Like complete_with_history() but streams sentences as they are
    synthesized by the LLM on-the-fly.

    Yields tuples of (sentence_text, emotion) where:
    - sentence_text: string containing a completed sentence, or None.
    - emotion: string representing the final parsed mood (yielded once resolved).
    """
    user_prompt = (
        f"[context] {_format_context(context)}\n"
        f"The user said: {spoken_text}\n"
        "Reply as Nikki — helpful and direct, as the JSON object described. "
        "Consider the conversation history above when crafting your reply. "
        "Complete the full thought; do not truncate the speech field."
    )
    messages: list[dict] = [
        {"role": "system", "content": _STRUCTURED_SYSTEM_PROMPT},
    ]
    messages.extend(history)
    messages.append({"role": "user", "content": user_prompt})

    generator = chat_stream(messages, max_tokens=150, temperature=0.75)
    if generator is None:
        return

    accumulated = ""
    is_json = None
    in_speech_val = False
    speech_accumulated = ""
    escaped = False
    emotion = None
    sentence_buffer = ""

    def yield_sentences(text_to_add, finalize=False):
        nonlocal sentence_buffer
        sentence_buffer += text_to_add
        sentences = []
        start = 0
        for i, char in enumerate(sentence_buffer):
            if char in ('.', '!', '?'):
                # Check sentence boundaries
                if i + 1 == len(sentence_buffer) or sentence_buffer[i+1].isspace() or sentence_buffer[i+1] == '"':
                    sentences.append(sentence_buffer[start:i+1].strip())
                    start = i + 1
        if start > 0:
            sentence_buffer = sentence_buffer[start:]
        for s in sentences:
            if s:
                yield s
        if finalize and sentence_buffer.strip():
            yield sentence_buffer.strip()
            sentence_buffer = ""

    for chunk in generator:
        accumulated += chunk

        if is_json is None:
            stripped = accumulated.strip()
            if stripped:
                is_json = stripped.startswith("{")

        if is_json:
            if not in_speech_val:
                match = re.search(r'"speech"\s*:\s*"', accumulated)
                if match:
                    in_speech_val = True
                    remaining = accumulated[match.end():]
                    accumulated_speech_part = remaining
                else:
                    continue
            else:
                accumulated_speech_part = chunk

            if in_speech_val:
                for char in accumulated_speech_part:
                    if escaped:
                        speech_accumulated += char
                        escaped = False
                    elif char == "\\":
                        escaped = True
                    elif char == '"':
                        in_speech_val = False
                        for s in yield_sentences(speech_accumulated, finalize=True):
                            yield s, None
                        speech_accumulated = ""
                        break
                    else:
                        speech_accumulated += char

                if speech_accumulated:
                    for s in yield_sentences("", finalize=False):
                        yield s, None
        else:
            for s in yield_sentences(chunk, finalize=False):
                yield s, None

    if is_json:
        if speech_accumulated:
            for s in yield_sentences(speech_accumulated, finalize=True):
                yield s, None
        # Extract final emotion
        match_emo = re.search(r'"emotion"\s*:\s*"([^"]+)"', accumulated)
        if match_emo:
            emotion = match_emo.group(1)
            if emotion not in moods.MOODS:
                emotion = None
    else:
        for s in yield_sentences("", finalize=True):
            yield s, None

    if emotion:
        yield "", emotion


