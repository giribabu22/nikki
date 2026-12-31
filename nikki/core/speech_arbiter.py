"""Unified Speak-or-Not Arbiter (Phase 3): one decision engine and one
reason string for every spoken line.

Previously, whether Nikki could speak was checked across overlapping gates:
  - state_machine tiers (_ambient_gate_open)
  - social_awareness (allows_chatter / allows_ambient)
  - BehaviorDirector (director.may_quip)
  - ui_speech.py (_maybe_quip / _say_ambient / AMBIENT_SPEECH_GAP_S)
  - ui_reactions.py (_chatter_allowed / _dispatch_reaction)
  - character_brain.hold_reason (14 agenda hold conditions)

This module collapses those speak-or-not decisions into one pure arbiter
(`SpeechArbiter.evaluate`) returning a `SpeechVerdict(allow, code, reason)`
where `reason` is always one true English sentence explaining why Nikki spoke
or why she stayed quiet. When attached to `CompanionOrchestrator.trace`, every
approved line also registers its reason so "Why did you say that?" can answer
truthfully without guessing.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass

from nikki.core import config

URGENT = 0.8
IMPORTANT = 0.6
MIN_BEAT_GAP_S = 20.0
CONVERSATION_HOLD_S = 60.0
TYPING_PAUSE_S = 2.5
_QUIET_FOCUS_MODES = ("fullscreen", "video")
_GOAL_SUPPORT_FOCUS = "SUPPORT_FOCUS"


def one_sentence(text: str) -> str:
    """Normalize an explanation into a single clean sentence."""
    cleaned = " ".join(str(text or "").split()).strip()
    if not cleaned:
        return "I spoke without a recorded reason."
    if cleaned[-1] not in ".!?":
        cleaned += "."
    return cleaned


def quote_snippet(text: str, limit: int = 60) -> str:
    """Quote user/item text safely inside a single sentence."""
    cleaned = " ".join(str(text or "").split()).strip().rstrip(".!?")
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 3].rstrip() + "..."
    cleaned = cleaned.replace('"', "'")
    return f'"{cleaned}"'


@dataclass(frozen=True)
class SpeechSignals:
    """Snapshot of every speak-or-not condition for one evaluation."""

    now: float = 0.0
    tier_ok: bool = True
    performing: bool = False
    visible: bool = True
    away: bool = False
    idle: bool = False
    in_meeting: bool = False
    focus_mode: str = "normal"
    music_playing: bool = False
    since_unprompted_s: float = 1e9
    speech_factor: float = 1.0
    goal: str | None = None
    last_return_at: float = 0.0
    chatter_ok: bool = True
    director_may_quip: bool = True
    muted: bool = False
    question_pending: bool = False
    input_quiet_s: float | None = None
    deep_focus: bool = False
    ambient_gap_s: float | None = None
    min_beat_gap_s: float = MIN_BEAT_GAP_S
    typing_pause_s: float = TYPING_PAUSE_S
    since_user_spoke_s: float = 1e9


@dataclass(frozen=True)
class SpeechRequest:
    """What wants to be spoken right now and why."""

    kind: str
    text: str = ""
    source: str = ""
    cause: str = ""
    urgency: float = 0.0
    requires_presence: bool = True
    not_before: float = 0.0
    created_at: float = 0.0
    after_away: bool = False
    has_thread: bool = False
    allow_during_focus: bool = False


@dataclass(frozen=True)
class SpeechVerdict:
    """Single speak-or-not decision with one code and one-sentence reason."""

    allow: bool
    code: str
    reason: str


def since_user_spoke(state) -> float:
    conv = getattr(state, "conversation", None)
    reader = getattr(conv, "seconds_since_user", None)
    try:
        return float(reader()) if callable(reader) else 1e9
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.speech_arbiter:114", _nikki_exc)
        return 1e9


def hold_reason(request: SpeechRequest, signals: SpeechSignals) -> tuple[str, str] | None:
    """Return (code, one-sentence reason) if an agenda proposal must wait, or None."""
    if not signals.tier_ok:
        return "busy", "I held that because I was busy with something else."
    if request.not_before > signals.now:
        return "scheduled", "I held that because it isn't scheduled to run yet."
    if request.after_away and signals.last_return_at <= request.created_at:
        return "waiting_for_return", "I held that until you step away and come back."
    if request.requires_presence and signals.away:
        return "away", "I stayed quiet because you appear to be away."
    if request.requires_presence and signals.idle and request.urgency < URGENT:
        return "idle", "I stayed quiet because you seem idle right now."
    if signals.in_meeting:
        return "meeting", "I stayed quiet because you are in a meeting."
    if signals.muted and request.urgency < URGENT:
        return "muted", "I stayed quiet because I am muted."
    if signals.focus_mode in _QUIET_FOCUS_MODES:
        return "fullscreen", "I stayed quiet because you are in fullscreen or watching video."
    if (
        (signals.goal == _GOAL_SUPPORT_FOCUS or signals.deep_focus)
        and not request.allow_during_focus
        and request.urgency < URGENT
    ):
        return "user_focused", "I stayed quiet because you are focused."
    if (
        request.urgency < URGENT
        and signals.input_quiet_s is not None
        and signals.input_quiet_s < signals.typing_pause_s
    ):
        return "mid_typing", "I waited because you were actively typing or clicking."
    if request.urgency < IMPORTANT and signals.since_user_spoke_s < CONVERSATION_HOLD_S:
        return "in_conversation", "I held that because we were in the middle of talking."
    if signals.since_unprompted_s < signals.min_beat_gap_s:
        return "spacing", "I waited so I wouldn't speak too closely after my last remark."
    if request.has_thread and signals.question_pending:
        return "question_pending", "I held that question because I'm still waiting on an answer to my previous one."
    if request.urgency < IMPORTANT and not signals.chatter_ok:
        return "user_working", "I stayed quiet because you are busy working."
    gap_s = config.ambient_speech_gap_s() if signals.ambient_gap_s is None else signals.ambient_gap_s
    if (
        request.urgency < IMPORTANT
        and signals.since_unprompted_s < gap_s * signals.speech_factor
    ):
        return "chatter_gap", "I stayed quiet to keep space between unprompted remarks."
    return None


def agenda_cause(proposals: list, now: float, returned_at: float = 0.0) -> str:
    """Build a truthful one-sentence reason for a delivered agenda group."""
    if not proposals:
        return "I spoke because an item on my agenda was ready."
    first = proposals[0]
    source = getattr(first, "source", "") or "agenda"
    data = getattr(first, "data", {}) or {}
    if data.get("suggestion") and data.get("evidence"):
        return one_sentence(f"I suggested that because {data['evidence']}")
    if source == "reminder":
        whats = [getattr(p, "data", {}).get("what") or getattr(p, "text", "") for p in proposals]
        label = quote_snippet(whats[0]) if len(whats) == 1 else f"{len(whats)} reminders"
        oldest = min(getattr(p, "created_at", now) for p in proposals)
        if returned_at > oldest and now - oldest >= 90.0:
            return one_sentence(f"I brought up your reminder {label} because it fell due while you were away and you just returned")
        return one_sentence(f"I reminded you about {label} because that reminder was due")
    if source == "briefing":
        return "I gave your morning briefing because it was due for today."
    if source == "recap":
        return "I gave your evening recap because it was time to wrap up the day."
    if source == "break_offer":
        return "I suggested a break because you had been working continuously for a while."
    if source == "long_session":
        return "I suggested a break because your laptop had been on for several hours."
    if source == "meeting_checkin":
        return "I asked how your meeting went because it had just ended."
    if source == "welcome_back":
        return "I mentioned what you were doing earlier because you stepped away and just came back."
    if source == "break_return":
        return "I welcomed you back because you returned after taking a break."
    if source == "habit":
        return "I brought up that routine because you usually do it around this time of day."
    if source == "routine":
        return "I said that because the time of day transitioned to a new routine window."
    if source == "milestone":
        return "I celebrated that milestone because our relationship just reached a new tier."
    if source == "practice_offer":
        topic = data.get("topic")
        if topic:
            return one_sentence(f"I offered {topic} practice because that came up as a topic to review")
    return one_sentence(f"I spoke because a {source.replace('_', ' ')} item on my agenda was ready")


def _format_allow_reason(request: SpeechRequest) -> str:
    if request.cause:
        return one_sentence(request.cause)
    if request.kind == "reply":
        return "I replied because you just spoke to me."
    if request.kind == "direct_reaction":
        label = request.source.replace("_", " ") if request.source else "an event"
        return one_sentence(f"I spoke because {label} just happened")
    if request.kind == "quip":
        return "I made a casual remark because we were hanging out with nothing else going on."
    if request.source:
        return one_sentence(f"I spoke in response to {request.source.replace('_', ' ')}")
    return "I made an ambient remark because it was a quiet moment."


class SpeechArbiter:
    """Single speak-or-not arbiter with one reason string per decision."""

    def __init__(self, trace=None) -> None:
        self._trace = trace
        self._lock = threading.Lock()
        self.last_verdict: SpeechVerdict | None = None

    def check(self, request: SpeechRequest, signals: SpeechSignals) -> SpeechVerdict:
        """Pure gate check without registering an expected utterance reason."""
        return self._decide(request, signals)

    def evaluate(self, request: SpeechRequest, signals: SpeechSignals) -> SpeechVerdict:
        verdict = self._decide(request, signals)
        with self._lock:
            self.last_verdict = verdict
        if verdict.allow and self._trace is not None and request.text:
            self._trace.expect_reason(request.text, verdict.reason, request.source or request.kind)
        elif not verdict.allow and request.kind == "agenda":
            from nikki.core import debug_log

            debug_log.log(
                "speech_arbiter",
                action="agenda_held",
                source=request.source or "agenda",
                urgency=request.urgency,
                reason=verdict.reason,
            )
        return verdict

    def _decide(self, request: SpeechRequest, signals: SpeechSignals) -> SpeechVerdict:
        if not request.text or not request.text.strip():
            return SpeechVerdict(False, "empty", "I stayed quiet because there was nothing to say.")

        if request.kind in ("reply", "direct_reaction"):
            return SpeechVerdict(True, "ok", _format_allow_reason(request))

        if request.kind == "agenda":
            held = hold_reason(request, signals)
            if held is not None:
                return SpeechVerdict(False, held[0], held[1])
            return SpeechVerdict(True, "ok", _format_allow_reason(request))

        if request.kind == "quip":
            if not signals.tier_ok:
                return SpeechVerdict(False, "busy", "I stayed quiet because I was busy with something else.")
            if signals.performing:
                return SpeechVerdict(False, "performing", "I stayed quiet because I'm in the middle of an animation.")
            if not signals.visible:
                return SpeechVerdict(False, "hidden", "I stayed quiet because I'm hidden right now.")
            if signals.away:
                return SpeechVerdict(False, "away", "I stayed quiet because you appear to be away.")
            if signals.in_meeting:
                return SpeechVerdict(False, "meeting", "I stayed quiet because you are in a meeting.")
            if signals.muted:
                return SpeechVerdict(False, "muted", "I stayed quiet because I am muted.")
            if signals.focus_mode in _QUIET_FOCUS_MODES:
                return SpeechVerdict(False, "fullscreen", "I stayed quiet because you are in fullscreen or watching video.")
            if signals.since_user_spoke_s < CONVERSATION_HOLD_S:
                return SpeechVerdict(False, "in_conversation", "I held that because we were in the middle of talking.")
            if signals.music_playing:
                return SpeechVerdict(False, "music_playing", "I stayed quiet because music is playing.")
            if not signals.director_may_quip:
                return SpeechVerdict(False, "director_mode", "I stayed quiet because it doesn't fit what I'm doing right now.")
            if signals.deep_focus:
                return SpeechVerdict(False, "user_focused", "I stayed quiet because you are focused.")
            if not signals.chatter_ok:
                return SpeechVerdict(False, "user_working", "I stayed quiet because you are busy working.")
            if signals.input_quiet_s is not None and signals.input_quiet_s < signals.typing_pause_s:
                return SpeechVerdict(False, "mid_typing", "I waited because you were actively typing or clicking.")
            if signals.since_unprompted_s < (config.ambient_speech_gap_s() if signals.ambient_gap_s is None else signals.ambient_gap_s):
                return SpeechVerdict(False, "ambient_gap", "I stayed quiet because I just spoke unprompted a moment ago.")
            return SpeechVerdict(True, "ok", _format_allow_reason(request))

        if signals.in_meeting:
            return SpeechVerdict(False, "meeting", "I stayed quiet because you are in a meeting.")
        if signals.muted:
            return SpeechVerdict(False, "muted", "I stayed quiet because I am muted.")
        if signals.since_user_spoke_s < CONVERSATION_HOLD_S:
            return SpeechVerdict(False, "in_conversation", "I held that because we were in the middle of talking.")
        if signals.since_unprompted_s < (config.ambient_speech_gap_s() if signals.ambient_gap_s is None else signals.ambient_gap_s):
            return SpeechVerdict(False, "ambient_gap", "I stayed quiet because I just spoke unprompted a moment ago.")
        return SpeechVerdict(True, "ok", _format_allow_reason(request))
