"""Step 3.5 deterministic conversation regression tests.

Rules enforced by this suite:
- Only eligible, verified_existing rows from v3 train_candidate/validation
  are loaded. frozen_test, fresh_unseen, pending_human_review, and
  pending_native_speaker_review rows are NEVER used here.
- Zero network, zero microphone, zero LLM calls; 100% deterministic.
- Never modifies production behaviour or frozen evaluation datasets.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nikki.ai import llm, planner, threads, topic
from nikki.ai import request_router as rr
from nikki.ai.conversation import ConversationContext
from nikki.ai.threads import ThreadStore
from nikki.automation import commands
from nikki.core import language
from nikki.core.intents import REGISTRY, Risk
from nikki.interaction import stt_filter

ROOT = Path(__file__).resolve().parents[1]
V3 = ROOT / "datasets" / "conversation_intelligence" / "v3"
ELIGIBLE_SPLITS = ("train_candidate", "validation")


def _load_eligible_verified() -> list[dict]:
    """Load strictly verified_existing rows from non-frozen v3 splits."""
    rows: list[dict] = []
    for split in ELIGIBLE_SPLITS:
        path = V3 / f"{split}.jsonl"
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row["review_status"] == "verified_existing":
                rows.append(row)
    return rows


ELIGIBLE_VERIFIED = _load_eligible_verified()
VERIFIED_CHAT = [
    r for r in ELIGIBLE_VERIFIED
    if r["category"] == "live_check_existing" and r["expected_behavior"] in {"respond_chat", "acknowledge"}
]
VERIFIED_SIMPLE_COMMANDS = [
    r for r in ELIGIBLE_VERIFIED if r["category"] == "simple_command_seed"
]


class _TalkHarness:
    """Deterministic conversation harness through the real commands.handle."""

    def __init__(self, monkeypatch):
        from nikki.avatar import body_log

        monkeypatch.setattr(commands.history, "record", Mock())
        monkeypatch.setattr(commands.history, "forget_all", Mock())
        monkeypatch.setattr(body_log, "shared", Mock())
        monkeypatch.setattr(commands, "_apply_passive_memory", lambda *a, **k: None)
        monkeypatch.setattr(commands.stt, "set_context_hint", lambda *_a: None)
        monkeypatch.setattr(llm, "available", lambda: True)
        monkeypatch.setattr(commands, "_ai_tools_enabled", lambda: False)
        monkeypatch.setattr(rr, "enabled", lambda: True)
        monkeypatch.setattr(rr, "decide", self._decide)
        monkeypatch.setattr(rr, "_ollama_chat", self._checker)
        monkeypatch.setattr(commands, "_stream_ai_reply", self._reply)
        monkeypatch.setattr(commands.tts, "say", self._say)
        monkeypatch.setattr(commands.tts, "perform", lambda text, *a, **k: self._say(text))
        monkeypatch.setattr(commands, "_action_done", lambda *a, **k: None)

        self.state = SimpleNamespace(
            muted=False,
            bus=None,
            journal=Mock(),
            threads=ThreadStore(),
            conversation=ConversationContext(path=None),
            accessibility=None,
            semantic_memory=Mock(),
            episodic_memory=Mock(),
            relationship_memory=Mock(),
            memory=Mock(),
        )
        self.chat_prompts: list[tuple[str, list[dict]]] = []
        self.said: list[str] = []
        self.model_picks: dict[str, rr.Decision] = {}
        self.checker_reply: dict[str, str] = {}

    def _say(self, text, *a, **k):
        self.said.append(text)
        self.state.conversation.add_assistant(text)

    def _decide(self, text, history=None, **_kw):
        return self.model_picks.get(text) or rr.Decision("chat", text=text)

    def _checker(self, _model, messages, _tools, _timeout):
        prompt = messages[-1]["content"]
        msg = prompt.split("New message: ", 1)[1].split("\n", 1)[0]
        return {"content": self.checker_reply.get(msg, "NO")}

    def _reply(self, _state, prompt, history_msgs):
        self.chat_prompts.append((prompt, list(history_msgs)))
        self._say(f"ok-reply-{len(self.chat_prompts)}")
        return True

    def send(self, text: str, source: str = "voice") -> _TalkHarness:
        commands.handle(text, None, self.state, source=source)
        return self


@pytest.fixture
def harness(monkeypatch):
    return _TalkHarness(monkeypatch)


# ---------------------------------------------------------------------------
# 1. Dataset eligibility guard (never pulls unreviewed or frozen rows)
# ---------------------------------------------------------------------------

def test_only_verified_non_frozen_v3_rows_are_loaded():
    assert ELIGIBLE_VERIFIED, "Expected verified_existing rows in v3 train/val"
    for row in ELIGIBLE_VERIFIED:
        assert row["review_status"] == "verified_existing"
        assert row["split"] in ELIGIBLE_SPLITS
        assert row["language"] not in {"hi-en", "te-en"}
    assert VERIFIED_CHAT
    assert VERIFIED_SIMPLE_COMMANDS


def test_v3_non_frozen_risk_matches_authoritative_registry():
    rank = {"low": 0, "medium": 1, "high": 2}
    reg_risk = {n: str(getattr(e, "risk", "LOW")).split(".")[-1].lower() for n, e in REGISTRY._intents.items()}
    for row in ELIGIBLE_VERIFIED:
        if row["intent"] in reg_risk:
            assert rank[row["risk"]] >= rank[reg_risk[row["intent"]]], (
                f"{row['id']} ({row['intent']}) has risk={row['risk']} < registry={reg_risk[row['intent']]}"
            )


# ---------------------------------------------------------------------------
# 2. Natural conversation, greetings, and preventing unintended actions
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("row", VERIFIED_CHAT, ids=lambda r: r["id"])
def test_verified_conversational_rows_stay_in_chat_path(harness, row):
    harness.send(row["utterance"])
    assert len(harness.chat_prompts) == 1, f"{row['id']} ({row['utterance']!r}) did not route to chat"
    assert harness.state.threads.active() is None


@pytest.mark.parametrize("greeting", [
    "hi nikki, how are you?",
    "hello nikki",
    "good morning",
    "can we just talk normally",
    "i had a really long day at work",
])
def test_greetings_and_ordinary_conversation_never_trigger_actions(harness, greeting):
    harness.send(greeting)
    assert len(harness.chat_prompts) == 1
    assert harness.state.threads.active() is None


# ---------------------------------------------------------------------------
# 3. Follow-ups, contextual references, and topic switching/continuity
# ---------------------------------------------------------------------------

def test_multi_turn_follow_ups_preserve_earlier_context(harness):
    turns = [
        "can we talk about AI",
        "how does it actually work",
        "can you explain that more simply",
        "what about the models",
    ]
    for line in turns:
        harness.send(line)
    assert [p for p, _ in harness.chat_prompts] == turns
    last_history = " | ".join(m["content"] for m in harness.chat_prompts[-1][1])
    for earlier in turns[:-1]:
        assert earlier in last_history


def test_topic_continuity_and_clean_switch():
    assert topic.current(["can we talk about AI", "how does it actually work"]) == "AI"
    assert topic.current(["let's talk about cricket", "why do people love cricket so much"]) == "cricket"
    assert topic.current(["i had a long day", "make me laugh"]) == ""


@pytest.mark.xfail(strict=True, reason="Known gap: topic.current ignores single-turn lowercase cue nouns (e.g. 'cricket' from STT).")
def test_topic_single_turn_lowercase_cue_gap():
    assert topic.current(["let's talk about cricket", "why do people love it so much"]).lower() == "cricket"


# ---------------------------------------------------------------------------
# 4. Indian English, Telugu-English, Hinglish deterministic handling
#    (code-level only — does NOT treat unreviewed hi-en/te-en rows as approved)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "expected_script"), [
    ("నమస్కారం నిక్కీ, ఈరోజు నువ్వు ఎలా ఉన్నావు?", "te"),
    ("मुझे आज बहुत थकान लग रही है।", "hi"),
    ("Open యూట్యూబ్ now", "te"),
    ("please revert back with the temperature of chennai", None),
])
def test_multilingual_script_detection_and_reply_notes(text, expected_script):
    assert language.script_language(text) == expected_script
    note = language.reply_note(text)
    if expected_script == "te":
        assert "Telugu" in note
    elif expected_script == "hi":
        assert "Hindi" in note
    else:
        assert note == ""


def test_telugu_and_hindi_lines_survive_stt_filter():
    telugu = "నమస్కారం నిక్కీ, ఎలా ఉన్నావు?"
    hindi = "मुझे थोड़ा आराम चाहिए।"
    assert stt_filter.clean_transcript(telugu) == telugu
    assert stt_filter.clean_transcript(hindi) == hindi
    assert stt_filter.clean_transcript("Thank you for watching.") == ""


def test_language_listen_list_parsing():
    assert language.listen_languages("en,te,hi") == ["en", "te", "hi"]
    assert language.listen_languages(" TE, en ,hi ") == ["te", "en", "hi"]


# ---------------------------------------------------------------------------
# 5. Negation, corrections, and previously verified transcript bugs
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("reply", "expected_rest"), [
    ("no, don't open it. i was just asking", ""),
    ("no thanks", ""),
    ("no, not now", ""),
    ("no I meant calculator", "calculator"),
    ("no I am saying like we can talk something", "we can talk something"),
])
def test_negation_and_correction_after_pending_confirm(harness, reply, expected_rest):
    assert threads.rest_after_no(reply) == expected_rest
    harness.state.threads.open(
        threads.CONFIRM,
        "Open YouTube?",
        context={"pending_intent": "OPEN_APP", "text": "open youtube"},
    )
    res = commands._resolve_open_thread(reply, harness.state)
    assert harness.state.threads.active() is None
    if expected_rest:
        assert res == expected_rest
    else:
        assert res is True


def test_hallucinated_interview_tool_is_blocked_for_topic_options():
    spoken = "here you can give me some options I will pick the topic"
    assert rr.plan(spoken, rr.Decision("tool", "start_interview", {"topic": ""})).action == "chat"
    assert planner.own_words_missing("start_interview", spoken)
    assert not planner.own_words_missing("start_interview", "quiz me on system design")


# ---------------------------------------------------------------------------
# 6. Pending questions, bare yes, and incomplete messages
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("utterance", ["yes", "yeah", "okay", "sure", "can you", "open", "remind me to"])
def test_bare_yes_or_incomplete_without_pending_thread_never_executes_action(harness, utterance):
    harness.send(utterance)
    assert harness.state.threads.active() is None
    harness.state.semantic_memory.forget_all.assert_not_called()
    harness.state.journal.forget_all.assert_not_called()


def test_expired_or_mismatched_confirmation_cannot_execute_high_risk_wipe(harness):
    REGISTRY.dispatch(harness.state, "clear all memory")
    assert harness.state.threads.active() is not None
    harness.state.threads.active().expires_at = 0
    assert not commands._resolve_open_thread("yes", harness.state)
    harness.state.semantic_memory.forget_all.assert_not_called()


# ---------------------------------------------------------------------------
# 7. Genuine action requests, numbers/app names/proper nouns, & registry routing
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("row", VERIFIED_SIMPLE_COMMANDS, ids=lambda r: r["id"])
def test_verified_simple_commands_still_match_registry(row):
    if row["intent"] == "PROJECT_STATUS":
        pytest.xfail("Environment-dependent: PROJECT_STATUS _status_matcher checks context_module.project_roots(), which lacks 'nikki' under isolated pytest.")
    hit = REGISTRY.match(row["utterance"].lower())
    assert hit is not None, f"{row['id']} ({row['utterance']!r}) lost registry match (expected {row['intent']})"


@pytest.mark.parametrize(("utterance", "expected_intents"), [
    ("open visual studio code", {"OPEN_APP"}),
    ("open paint", {"OPEN_APP"}),
    ("set a timer for 5 minutes", {"TIMER_SET"}),
    ("turn the volume up", {"SYSTEM_VOLUME_UP"}),
    ("what's the weather in pune", {"WEATHER_CURRENT", "WEATHER_LOCATION"}),
    ("take a screenshot", {"SYSTEM_SCREENSHOT"}),
])
def test_numbers_and_app_names_reach_expected_registry_intent(utterance, expected_intents):
    hit = REGISTRY.match(utterance.lower())
    assert hit is not None, f"{utterance!r} did not match any intent"
    assert hit[0].name in expected_intents


# ---------------------------------------------------------------------------
# 8. Ambiguous requests rejected when verifier disagrees & safety unchanged
# ---------------------------------------------------------------------------

def test_verifier_rejection_prevents_unintended_tool_execution(harness):
    spoken = "please tell me about chrome extensions"
    harness.model_picks[spoken] = rr.Decision("tool", "open_app", {"app": "chrome"})
    harness.checker_reply[spoken] = "NO"
    harness.send(spoken)
    # Must fall through to chat, never open Chrome.
    assert len(harness.chat_prompts) == 1
    assert harness.state.threads.active() is None


def test_high_risk_intents_remain_confirmation_gated(harness):
    high_intents = {i.name for i in REGISTRY._intents.values() if i.risk == Risk.HIGH}
    assert high_intents == {"FORGET_ALL_MEMORY", "MCP_KILL_PROCESS", "MCP_KILL_BY_NAME"}
    assert REGISTRY._intents["OPEN_APP"].risk == Risk.MEDIUM
    for phrase in ("forget everything about me", "kill process 1234", "kill python"):
        res = REGISTRY.dispatch(harness.state, phrase, source="voice")
        assert res.intent == "CONFIRM_REQUIRED"
        harness.state.threads.clear()
