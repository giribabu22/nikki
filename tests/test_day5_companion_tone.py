"""Tests for Day 5: Companion Tone, Streaming Anti-Repetition, ReplyGuard, Hinglish & Empathy."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from nikki.ai import emotion_rules, intelligence, llm, moods, reply_guard, smalltalk
from nikki.ai.conversation import ConversationContext
from nikki.ai.dialogue_quality import CommunicationQualityEvaluator
from nikki.automation import commands
from nikki.avatar import performance
from nikki.core.state import NikkiState


# ---------------------------------------------------------------------------
# D5.1: Streaming anti-repetition, evaluator thresholds, smalltalk templates
# ---------------------------------------------------------------------------


def test_evaluator_preserves_first_repeat_opener_and_one_time_question_closer():
    ev = CommunicationQualityEvaluator()
    ev.record("Hey, that sounds like a solid idea.", role="assistant", now=100.0)

    # 1 prior use of "Hey" and 1-time friendly question closer should NOT be stripped
    refined, res = ev.evaluate_and_refine("Hey, let's check the logs. What do you think?", now=105.0)
    assert refined == "Hey, let's check the logs. What do you think?"
    assert res.repeated_openers == []
    assert res.repeated_closers == []

    # 2 prior uses of "Hey" -> stripped
    ev.record("Hey, we can try that next.", role="assistant", now=110.0)
    refined2, res2 = ev.evaluate_and_refine("Hey, here is the fix.", now=115.0)
    assert refined2 == "Here is the fix."
    assert res2.repeated_openers == []


def test_streaming_conversational_response_strips_repeated_opener_and_bot_closer(monkeypatch):
    ev = CommunicationQualityEvaluator()
    ev.record("Sure, I can look at that.", role="assistant")
    ev.record("Sure, let's check it together.", role="assistant")

    state = SimpleNamespace(
        mood="content",
        dialogue_quality=ev,
        conversation=None,
    )
    monkeypatch.setattr(llm, "build_context", lambda st, query=None: {})
    monkeypatch.setattr(
        llm,
        "stream_complete_with_history",
        lambda *a, **k: iter([
            ("Sure, here is what I found.", "happy"),
            ("The parser missed a comma.", None),
            ("Let me know if you need anything else!", None),
        ]),
    )

    chunks = list(intelligence.generate_conversational_response(state, "check it", stream=True))
    texts = [c.speech for c in chunks]
    assert texts == ["Here is what I found.", "The parser missed a comma."]


def test_evaluator_prompt_guidance_includes_ngrams_and_seeds_from_conversation():
    conv = ConversationContext()
    conv.add_user("how is the build?")
    conv.add_spoken("The server pipeline is running cleanly right now.")
    conv.add_user("and the tests?")
    conv.add_spoken("The server pipeline is running smoothly today.")

    ev = CommunicationQualityEvaluator()
    ev.seed_from_conversation(conv)
    assert any(t.role == "user" for t in ev._history)
    guidance = ev.build_prompt_guidance()
    assert "server pipeline" in guidance


def test_evaluator_recognizes_hinglish_and_casual_openers():
    ev = CommunicationQualityEvaluator()
    for _ in range(2):
        ev.record("Arre, chill karo.", role="assistant")
    refined, _ = ev.evaluate_and_refine("Arre, sab theek ho jayega.")
    assert refined == "Sab theek ho jayega."


def test_smalltalk_formats_templates_before_recording_history():
    ev = CommunicationQualityEvaluator()
    out = smalltalk.reply("how are you", hour=14, history=ev)
    assert out is not None
    assert "{part}" not in out
    recorded = [t.text for t in ev._history]
    assert all("{part}" not in t and "{thing}" not in t for t in recorded)

    replies = {smalltalk.reply("thanks", hour=14) for _ in range(20)}
    assert "Happy to help." not in replies


# ---------------------------------------------------------------------------
# D5.2: ReplyGuard precision & recall
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("line", [
    "All set! Good luck!",
    "Done! You got this.",
    "Done! You earned a break.",
    "I'll handle this stress one step at a time.",
    "Dr. Patel is great. Check e.g. Python docs.",
])
def test_reply_guard_preserves_encouraging_chat_and_abbreviations(line):
    assert reply_guard.clean(line) == line


@pytest.mark.parametrize("ooc", [
    "I'm a virtual companion designed to chat.",
    "As a large language model, I process text.",
    "I don't have personal feelings about that.",
    "My developers wrote that feature.",
    "I'm just software running on your computer.",
])
def test_reply_guard_catches_expanded_out_of_character(ooc):
    assert reply_guard.is_out_of_character(ooc) is True


def test_reply_guard_catches_long_and_new_filler():
    long_filler = (
        "I am always happy to help you whenever you are working through tricky debugging tasks "
        "or long projects late at night."
    )
    assert reply_guard.is_filler(long_filler) is True
    assert reply_guard.clean(f"Here is the answer. {long_filler}") == "Here is the answer."


# ---------------------------------------------------------------------------
# D5.3: Empathy mood mapping (no smile when user is sad/stressed/tired/frustrated)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("cue", [
    "user_expressed_sad",
    "user_expressed_stressed",
    "user_expressed_tired",
    "user_expressed_frustrated",
])
def test_empathy_cues_never_render_smile_mouth(cue):
    rule = emotion_rules.rule_for(cue)
    assert rule is not None
    assert rule.reaction != "content"
    assert moods.FACE_MOUTH.get(rule.reaction) != "smile"


def test_empathetic_performance_spec_does_not_smile():
    assert performance.EMOTION_SPECS["empathetic"]["expression"] != "smile"
    assert moods.FACE_MOUTH["empathetic"] != "smile"
    assert moods.FACE_MOUTH["concerned"] == "frown"


# ---------------------------------------------------------------------------
# D5.4: Affection style, distress detection & offline handling, late-night care
# ---------------------------------------------------------------------------


def test_build_context_injects_relationship_style_and_best_friend_nickname(monkeypatch):
    state = NikkiState()
    state.affection.score = 85.0
    monkeypatch.setattr(state.affection, "nickname", lambda: "champ")

    ctx = llm.build_context(state, query="hey")
    assert ctx["relationship_style"]["formality"] == "warm"
    assert ctx["pet_nickname"] == "champ"

    formatted = llm._format_context(ctx)
    assert "relationship style: warm" in formatted
    assert "champ" in formatted


@pytest.mark.parametrize("phrase,expected", [
    ("i wanna die", "crisis"),
    ("i don't wanna live anymore", "crisis"),
    ("feeling suicidal tonight", "crisis"),
    ("i can't take it anymore", "crisis"),
    ("jeena nahi hai mujhe", "crisis"),
    ("mar jana chahta hoon", "crisis"),
    ("sab khatam ho gaya", "distress"),
    ("bohot akela feel ho raha hai", "distress"),
    ("nobody understands me", "distress"),
])
def test_detect_distress_english_variants_and_hinglish(phrase, expected):
    assert llm.detect_distress(phrase) == expected


def test_offline_distress_replies_empathetically_without_offline_error(monkeypatch):
    said = []
    monkeypatch.setattr(commands.llm, "available", lambda: False)
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "perform", lambda text, emotion=None, **_k: said.append((text, emotion)))
    monkeypatch.setattr(commands.tts, "say", lambda text, **_k: said.append((text, None)))

    state = NikkiState()
    commands.handle("nobody cares about me", None, state)
    assert len(said) == 1
    reply_text, emotion = said[0]
    assert "offline" not in reply_text.lower()
    assert "local brain" not in reply_text.lower()
    assert emotion == "empathetic"


def test_late_night_caring_signals_include_water_and_work_duration_without_sleeping_claim(monkeypatch):
    from nikki.companion import daily

    state = NikkiState()
    state.session._ticks = 90

    class MockDatetime:
        @classmethod
        def now(cls):
            return datetime(2026, 12, 14, 2, 30)

    monkeypatch.setattr(llm, "datetime", MockDatetime)
    monkeypatch.setattr(daily, "water_count_today", lambda now=None: 3)

    ctx = llm.build_context(state, query="still debugging")
    caring = " ".join(ctx["caring_signals"])
    assert "sleeps quietly" not in caring
    assert "water logged today: 3" in caring
    assert "90 min" in caring
