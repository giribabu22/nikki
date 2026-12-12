"""Unified Communication Intelligence Layer for Nikki.

Provides primary conversational intelligence via local/cloud LLM, dynamic
anti-repetition evaluation and guidance, rich contextual memory retrieval,
grounded anti-hallucination prompting, honest offline status reporting,
and autonomous proactive opportunity evaluation.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Generator

from nikki.ai import llm, local_brain, moods, reply_guard
from nikki.ai.dialogue_quality import CommunicationQualityEvaluator
from nikki.avatar import performance
from nikki.core import debug_log

VALID_BODY_ACTIONS = frozenset({
    "jump",
    "cheer",
    "tease",
    "turn",
    "thank_you",
    "sad",
    "stretch",
    "bow",
    "wave",
    "dance",
    "celebrate",
    "sulk",
    "slide",
    "surprised",
    "die",
    "spin",
})

_OFFLINE_STARTING_LINES = [
    "My local brain is still initializing, give me a few moments to catch up!",
    "Just warming up my local model — give me a few seconds and I'll be right with you!",
    "Still waking up my local brain! Give me just a moment to catch up.",
    "My on-device brain is loading into memory right now. Hang tight for a few seconds!",
]

_OFFLINE_DISABLED_LINES = [
    "My local brain is offline right now, so I can't think through that just yet.",
    "I'm running in offline mode and my local model isn't active right now.",
    "My brain engine is resting right now. Let's get the local model started so we can chat!",
]

_GROUNDING_MANDATE = (
    "CRITICAL GROUNDING & ANTI-HALLUCINATION RULES:\n"
    "1. Strictly NEVER invent or fabricate facts about the user, past events, "
    "meetings, or shared experiences not present in context.\n"
    "2. If asked about something you do not know or do not remember, "
    "be completely honest: say you don't know or don't remember yet.\n"
    "3. Do not assume or guess personal information (name, job, location, "
    "preferences) unless it is in the context.\n"
    "4. Absolutely no customer-service tropes ('How can I help you?', "
    "'Let me know if you need anything!')."
)

_global_evaluator: CommunicationQualityEvaluator | None = None


def get_quality_evaluator(state: Any = None) -> CommunicationQualityEvaluator:
    """Retrieve or create the CommunicationQualityEvaluator for the current session."""
    global _global_evaluator
    if state is not None:
        for attr in ("dialogue_quality", "quality_evaluator", "dialogue_history"):
            evaluator = getattr(state, attr, None)
            if isinstance(evaluator, CommunicationQualityEvaluator):
                return evaluator
    if _global_evaluator is None:
        _global_evaluator = CommunicationQualityEvaluator()
    return _global_evaluator


_STAGE_ACTION_MAP = {
    "wave": "wave",
    "waves": "wave",
    "waving": "wave",
    "smile": "jump",
    "smiles": "jump",
    "smiling": "jump",
    "laugh": "cheer",
    "laughs": "cheer",
    "laughing": "cheer",
    "chuckle": "tease",
    "chuckles": "tease",
    "giggle": "tease",
    "giggles": "tease",
    "cheer": "cheer",
    "cheers": "cheer",
    "stretch": "stretch",
    "stretches": "stretch",
    "yawn": "stretch",
    "yawns": "stretch",
    "dance": "dance",
    "dances": "dance",
    "dancing": "dance",
    "bow": "bow",
    "bows": "bow",
    "nod": "agree",
    "nods": "agree",
    "shrug": "turn",
    "shrugs": "turn",
    "sigh": "sad",
    "sighs": "sad",
    "sulk": "sulk",
    "sulks": "sulk",
    "bounce": "jump",
    "bounces": "jump",
    "jump": "jump",
    "jumps": "jump",
    "celebrate": "celebrate",
}


def clean_for_conversation_ux(text: str) -> tuple[str, str | None]:
    """Sanitize conversational speech for natural listening and viewing.

    - Strips stage directions like *smiles*, *waves*, *laughs* and maps them to body actions.
    - Strips markdown asterisks, bolding, hashes, and backticks.
    - Strips emojis and pictographs that sound robotic when read aloud.
    - Strips accidentally leaked JSON wrappers.
    """
    if not text:
        return "", None

    clean = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)

    extracted_action = None
    stage_match = re.search(r"\*([a-zA-Z\s]{2,30})\*", clean)
    if stage_match:
        direction = stage_match.group(1).strip().lower()
        for word in direction.split():
            if word in _STAGE_ACTION_MAP:
                extracted_action = _STAGE_ACTION_MAP[word]
                break
        clean = re.sub(r"\*[a-zA-Z\s]{2,30}\*\s*", "", clean).strip()

    clean = re.sub(r"\*([^*]+)\*", r"\1", clean)
    clean = re.sub(r"`([^`]+)`", r"\1", clean)
    clean = re.sub(r"^#+\s*", "", clean, flags=re.MULTILINE)
    clean = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", clean)

    clean = re.sub(
        r"[\U0001f300-\U0001faff\U00002600-\U000027bf\U0001f1e6-\U0001f1ff\U0000fe00-\U0000fe0f]+",
        "",
        clean,
    )

    clean = re.sub(r"<tool_call>[\s\S]*?</tool_call>", "", clean, flags=re.IGNORECASE)
    clean = re.sub(
        r"\bjson\s*\{\s*\"name\"\s*:[^}]*\}(?:\s*\})*",
        "",
        clean,
        flags=re.IGNORECASE,
    )
    clean = re.sub(
        r'\{\s*"name"\s*:\s*"[^"]+"\s*,\s*"arguments"\s*:\s*(?:\{[^}]*\}|"[^"]*")\s*\}',
        "",
        clean,
    )
    clean = re.sub(r'^\s*\{\s*"speech"\s*:\s*"([^"]+)"[^}]*\}\s*$', r"\1", clean)

    clean = re.sub(r"\s+", " ", clean).strip()
    return clean, extracted_action


def resolve_body_action(emotion: str | None, candidate: str | None = None) -> str | None:
    """Validate and resolve an appropriate body action for avatar animation."""
    if candidate:
        clean = candidate.strip().lower()
        if clean in VALID_BODY_ACTIONS:
            return clean
        if clean in _STAGE_ACTION_MAP:
            return _STAGE_ACTION_MAP[clean]
    if emotion:
        try:
            return performance.body_for(emotion)
        except Exception:
            pass
    return None


class ConversationalResponse(dict):
    """Structured conversational response with dict access, properties, and string representation."""

    def __init__(
        self,
        speech: str,
        emotion: str | None = None,
        body_action: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(speech=speech, emotion=emotion, body_action=body_action, **kwargs)

    @property
    def speech(self) -> str:
        return self.get("speech", "")

    @property
    def emotion(self) -> str | None:
        return self.get("emotion")

    @property
    def body_action(self) -> str | None:
        return self.get("body_action")

    def __str__(self) -> str:
        return self.speech


class ConversationalChunk(dict):
    """Structured chunk yielded during streaming, supporting dict indexing, properties, and tuple unpacking."""

    def __init__(
        self,
        speech: str,
        emotion: str | None = None,
        body_action: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(speech=speech, emotion=emotion, body_action=body_action, **kwargs)

    @property
    def speech(self) -> str:
        return self.get("speech", "")

    @property
    def emotion(self) -> str | None:
        return self.get("emotion")

    @property
    def body_action(self) -> str | None:
        return self.get("body_action")

    def __str__(self) -> str:
        return self.speech

    def __iter__(self):
        return iter((self.speech, self.emotion))


class ProactiveSpeech(str):
    """Proactive speech result that behaves seamlessly as a string, dict, or object."""

    speech: str
    emotion: str | None
    body_action: str | None

    def __new__(cls, speech: str, emotion: str | None = None, body_action: str | None = None):
        obj = super().__new__(cls, speech)
        obj.speech = speech
        obj.emotion = emotion
        obj.body_action = body_action
        return obj

    def __getitem__(self, key: Any) -> Any:
        if key == "speech":
            return self.speech
        if key == "emotion":
            return self.emotion
        if key == "body_action":
            return self.body_action
        return super().__getitem__(key)

    def get(self, key: str, default: Any = None) -> Any:
        if key == "speech":
            return self.speech
        if key == "emotion":
            return self.emotion
        if key == "body_action":
            return self.body_action
        return default


def honest_offline_response(state: Any = None) -> ConversationalResponse:
    """Generate an honest, natural offline status response instead of canned fake smalltalk."""
    evaluator = get_quality_evaluator(state)
    is_starting = local_brain.enabled() and not local_brain.ready()
    pool = _OFFLINE_STARTING_LINES if is_starting else _OFFLINE_DISABLED_LINES
    speech = evaluator.pick_fresh(pool)
    emotion = "curious" if is_starting else "sleepy"
    body = "stretch" if is_starting else "turn"
    return ConversationalResponse(speech=speech, emotion=emotion, body_action=body, offline=True)


def _gather_full_context(state: Any, spoken_text: str, override_context: dict | None = None) -> dict:
    """Gather dynamic memory context including semantic facts, episodic recall, goals, tasks, and tone."""
    base_context = llm.build_context(state, query=spoken_text)
    if override_context:
        base_context.update(override_context)
    return base_context


def generate_conversational_response(
    state: Any,
    spoken_text: str,
    context: dict | None = None,
    history: list[dict] | None = None,
    stream: bool = False,
) -> ConversationalResponse | Generator[ConversationalChunk, None, None]:
    """Unified conversational intelligence engine.

    Uses the local LLM as the primary intelligence (with cloud fallback),
    integrates CommunicationQualityEvaluator to inject dynamic anti-repetition guidance,
    dynamically retrieves rich memory context, strictly grounds against hallucinations,
    and returns or streams structured output: {"emotion": ..., "speech": ..., "body_action": ...}.
    """
    evaluator = get_quality_evaluator(state)
    full_context = _gather_full_context(state, spoken_text, context)

    if history is None:
        conv = getattr(state, "conversation", None)
        history = conv.build_history() if conv is not None and hasattr(conv, "build_history") else []

    if stream:
        return _stream_conversational_response(state, spoken_text, full_context, history, evaluator)

    if not llm.available():
        return honest_offline_response(state)

    return _complete_conversational_response(state, spoken_text, full_context, history, evaluator)


def _complete_conversational_response(
    state: Any,
    spoken_text: str,
    context: dict,
    history: list[dict],
    evaluator: CommunicationQualityEvaluator,
) -> ConversationalResponse:
    """Non-streaming conversational completion with anti-repetition refinement."""
    try:
        messages = llm.conversation_messages(spoken_text, context, history, evaluator=evaluator)
    except TypeError:
        messages = llm.conversation_messages(spoken_text, context, history)
    raw = llm.chat(messages, max_tokens=llm.conversation_max_tokens(), temperature=0.75)

    if not raw:
        return honest_offline_response(state)

    parsed = llm._parse_structured_reply(raw)
    speech = parsed.speech.strip()
    if not speech:
        return honest_offline_response(state)

    clean_speech, extracted_action = clean_for_conversation_ux(speech)
    if not clean_speech:
        clean_speech = speech
    clean_speech = reply_guard.clean(clean_speech) or clean_speech

    emotion = parsed.emotion if parsed.emotion in moods.MOODS else getattr(state, "mood", None)
    body_action = resolve_body_action(emotion, getattr(parsed, "body_action", None) or extracted_action)

    refined_speech, _ = evaluator.evaluate_and_refine(clean_speech, auto_strip=True)
    if not refined_speech:
        refined_speech = clean_speech

    evaluator.record(refined_speech, role="assistant")

    return ConversationalResponse(speech=refined_speech, emotion=emotion, body_action=body_action)


def _stream_conversational_response(
    state: Any,
    spoken_text: str,
    context: dict,
    history: list[dict],
    evaluator: CommunicationQualityEvaluator,
) -> Generator[ConversationalChunk, None, None]:
    """Streaming conversational generator yielding sentence chunks with synchronized emotion & body action."""
    try:
        generator = llm.stream_complete_with_history(spoken_text, context, history, evaluator=evaluator)
    except TypeError:
        generator = llm.stream_complete_with_history(spoken_text, context, history)
    if generator is None:
        offline = honest_offline_response(state)
        yield ConversationalChunk(
            speech=offline.speech,
            emotion=offline.emotion,
            body_action=offline.body_action,
            offline=True,
        )
        return

    detected_emotion: str | None = None
    spoken_sentences: list[str] = []
    stream_active = False

    try:
        for sentence, emotion in generator:
            if emotion and detected_emotion is None:
                detected_emotion = emotion

            if sentence:
                clean_sent, extracted_action = clean_for_conversation_ux(sentence)
                if not clean_sent:
                    clean_sent = sentence
                stream_active = True
                active_emotion = detected_emotion or getattr(state, "mood", None)
                body = resolve_body_action(active_emotion, extracted_action)
                spoken_sentences.append(clean_sent)
                yield ConversationalChunk(speech=clean_sent, emotion=active_emotion, body_action=body)

        if not stream_active:
            offline = honest_offline_response(state)
            yield ConversationalChunk(
                speech=offline.speech,
                emotion=offline.emotion,
                body_action=offline.body_action,
                offline=True,
            )
        else:
            full_speech = " ".join(spoken_sentences).strip()
            if full_speech:
                evaluator.record(full_speech, role="assistant")
    except Exception as exc:
        debug_log.log("intelligence", action="stream", status="error", error=type(exc).__name__)
        if not stream_active:
            offline = honest_offline_response(state)
            yield ConversationalChunk(
                speech=offline.speech,
                emotion=offline.emotion,
                body_action=offline.body_action,
                offline=True,
            )


_PROACTIVE_HISTORY_TURNS = 6
_PROACTIVE_HISTORY_CHARS = 1200


def _recent_conversation(state: Any) -> str:
    conv = getattr(state, "conversation", None)
    if conv is None or not hasattr(conv, "build_history"):
        return ""
    speaker = {"user": "Them", "assistant": "You"}
    try:
        turns = conv.build_history(max_turns=_PROACTIVE_HISTORY_TURNS, max_chars=_PROACTIVE_HISTORY_CHARS)
        if not isinstance(turns, list):
            return ""
        return "\n".join(
            f"{speaker.get(t['role'], t['role'])}: {t['content']}" for t in turns if isinstance(t, dict) and t.get("content")
        )
    except Exception:
        return ""


def evaluate_proactive_opportunity(
    state: Any,
    event_type: str,
    context: dict | None = None,
) -> ProactiveSpeech | None:
    """Evaluate whether an ambient trigger warrants speaking up or remaining silent.

    Asks the LLM to decide: {"should_speak": true/false, "speech": "...", "emotion": "..."}.
    If silence is chosen, returns None with zero disruption.
    If speaking, returns the dynamic natural contextual ProactiveSpeech object.
    """
    if getattr(state, "muted", False):
        return None

    ctx = context or {}
    focus_mode = ctx.get("focus_mode") or getattr(state, "focus_mode", None)
    if focus_mode in ("fullscreen", "dnd", "meeting"):
        return None
    if ctx.get("in_meeting") or getattr(state, "in_meeting", False):
        return None

    if llm.is_interactive_busy():
        return None

    if not llm.available():
        return None

    now = time.time()
    last_spoken = getattr(state, "last_proactive_at", 0.0)
    cooldown = float(ctx.get("cooldown_s", 60.0))
    if (now - last_spoken) < cooldown:
        return None

    evaluator = get_quality_evaluator(state)
    anti_rep_guidance = evaluator.build_prompt_guidance(window_turns=4)

    mood = getattr(state, "mood", "curious")
    affection = getattr(getattr(state, "affection", None), "level", "friend")
    active_app = ctx.get("app") or ctx.get("recent_app") or ""

    system_instruction = (
        "You are Nikki, the user's caring desktop companion. " + llm.IDENTITY + "\n"
        "Something just happened on their PC. Decide whether you should say something "
        "aloud or stay completely silent.\n\n"
        "RULES:\n"
        "- If you speak, it is you talking to them directly, in first person, "
        "and it should fit what you two were just talking about.\n"
        "- Default to SILENCE (should_speak: false) ~80% of the time. "
        "Only speak if you have a genuinely witty, observant, empathetic, "
        "caring, or helpful line.\n"
        "- Care like a genuine friend: notice if it is late night, pre-dawn, "
        "or if they have been working intensely, and offer a short, warm, "
        "caring check-in (rest, water, encouragement).\n"
        "- Do not be annoying or chatter incessantly. Never sound like a "
        "nagging parent or a robotic corporate assistant.\n"
        "- If speaking, keep speech to 1 short, natural sentence. "
        "No robotic help desk tropes.\n"
        f"- Anti-repetition: {anti_rep_guidance}\n"
        f"- {_GROUNDING_MANDATE }\n\n"
        'Respond with ONLY a JSON object: {"should_speak": true/false, '
        '"speech": "...", "emotion": "...", "body_action": "..."}'
    )

    user_event_desc = (
        f"Event: {event_type}\n"
        f"Details: {json.dumps(ctx, default=str)}\n"
        f"Your mood: {mood}, Affection: {affection}, Active app: {active_app}"
    )

    recent = _recent_conversation(state)
    if recent:
        user_event_desc = f"What you two said recently:\n{recent}\n\n{user_event_desc}"

    messages = [
        {"role": "system", "content": system_instruction},
        {"role": "user", "content": user_event_desc},
    ]

    try:
        reply_raw = llm.chat(messages, max_tokens=110, temperature=0.6, timeout=8.0)
        if not reply_raw:
            return None

        clean_json = reply_raw.strip()
        if clean_json.startswith("```"):
            clean_json = clean_json.strip("`")
            if clean_json[:4].lower() == "json":
                clean_json = clean_json[4:]
            clean_json = clean_json.strip()

        data = json.loads(clean_json)
        if not isinstance(data, dict):
            return None

        should_speak = bool(data.get("should_speak", False))
        speech = str(data.get("speech", "")).strip()

        if not should_speak or not speech:
            return None
        if reply_guard.is_out_of_character(speech):
            debug_log.log("intelligence", action="evaluate_proactive", status="out_of_character")
            return None

        raw_emotion = data.get("emotion")
        emotion = raw_emotion if raw_emotion in moods.MOODS else mood
        body = resolve_body_action(emotion, data.get("body_action"))

        refined_speech, eval_res = evaluator.evaluate_and_refine(speech, auto_strip=True)
        if eval_res.is_repetitive and eval_res.score >= 0.65:
            return None

        if not refined_speech:
            return None

        evaluator.record(refined_speech, role="assistant")
        setattr(state, "last_proactive_at", now)

        return ProactiveSpeech(refined_speech, emotion=emotion, body_action=body)
    except Exception as exc:
        debug_log.log("intelligence", action="evaluate_proactive", status="error", error=type(exc).__name__)
        return None
