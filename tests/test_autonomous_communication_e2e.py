"""Comprehensive End-to-End Integration & Acceptance Test Suite for
Nikki Autonomous LLM Communication Intelligence Upgrade.

Covers ALL 7 verification criteria:
1. Local LLM as Primary Intelligence (dynamic generation, honest offline status, streaming)
2. Natural Human-Like Communication (varied vocabulary, casual style, Hinglish, no tropes)
3. Anti-Repetition & Quality Evaluation (CommunicationQualityEvaluator, openers, closers, n-grams, guidance, auto-refine)
4. Memory & Grounding (multi-turn context, semantic/episodic retrieval, anti-hallucination mandate)
5. Proactive Communication (autonomous reasoning, silence choice, SpeechArbiter focus gating)
6. Voice & Avatar Synchronization (Michelle, CloneX, Anime Nikki, Robot, 2D sprites, morph targets, mouth-bobbing, listening nods, auras)
7. Safety & Tool Execution (low risk execute, medium risk confirm, high risk blocked, no bypass)
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from nikki.ai import intelligence, llm, local_brain, moods, planner, threads
from nikki.ai.character_brain import BrainSignals, check_user_availability, decide_app_focus
from nikki.ai.dialogue_quality import CommunicationQualityEvaluator
from nikki.automation import commands, command_intents
from nikki.avatar import avatar_3d, expressions
from nikki.core.intents import REGISTRY, Risk
from nikki.core.state import NikkiState
from nikki.interaction import tts


# =========================================================================
# Fixtures and Test Helpers
# =========================================================================

class MockBus:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    def publish(self, name: str, **payload):
        self.events.append((name, payload))

    def named(self, name: str) -> list[dict]:
        return [payload for event, payload in self.events if event == name]

    def subscribe(self, *args, **kwargs):
        pass


class MockConversation:
    def __init__(self):
        self.history: list[dict] = []
        self.spoken: list[str] = []

    def build_history(self) -> list[dict]:
        return list(self.history)

    def add_user(self, text: str):
        self.history.append({"role": "user", "content": text})

    def add_spoken(self, text: str):
        self.spoken.append(text)
        self.history.append({"role": "assistant", "content": text})

    def answering_question(self) -> bool:
        return False


@pytest.fixture
def e2e_state(monkeypatch):
    command_intents.register_all_intents(commands)
    bus = MockBus()
    conv = MockConversation()
    evaluator = CommunicationQualityEvaluator()
    said: list[str] = []
    performed: list[tuple[str, str | None]] = []

    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, emotion=None, **kw: performed.append((text, emotion or kw.get("mood"))))
    monkeypatch.setattr(commands.tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, emotion=None, **kw: performed.append((text, emotion or kw.get("mood"))))
    monkeypatch.setattr(command_intents.tts, "say", lambda text, **kw: said.append(text))
    monkeypatch.setattr(command_intents.tts, "perform", lambda text, emotion=None, **kw: performed.append((text, emotion or kw.get("mood"))))

    threads_store = threads.ThreadStore()

    state = SimpleNamespace(
        muted=False,
        focus_until=None,
        bus=bus,
        state=None,
        mood="content",
        needs=SimpleNamespace(
            energy=80,
            curiosity=75,
            stress=15,
            apply_event=lambda *a: None,
            snapshot=lambda: {"energy": 80, "curiosity": 75, "stress": 15},
        ),
        affection=SimpleNamespace(
            record=lambda *a: None,
            level="close friend",
            nickname=lambda: "Boss",
            unlocked_for=lambda _tier: True,
        ),
        dialogue_quality=evaluator,
        dialogue_history=evaluator,
        conversation=conv,
        threads=threads_store,
        on_quit=None,
        last_proactive_at=0.0,
        memory=SimpleNamespace(events_since=lambda _ts: [("app_focused", "vscode", 10.0)]),
        said=said,
        performed=performed,
    )
    return state


# =========================================================================
# CRITERION 1: Verify Local LLM as Primary Intelligence
# =========================================================================

def test_c1_dynamic_response_generation_streaming_and_sync(e2e_state, monkeypatch):
    """Conversational prompts generate dynamic responses rather than hitting fixed sentence pools."""
    monkeypatch.setattr(llm, "available", lambda: True)

    # 1. Test synchronous conversational generation
    def fake_chat(messages, **kwargs):
        return '{"speech": "The universe is full of mysteries! What part fascinates you most?", "emotion": "curious", "body_action": "jump"}'

    monkeypatch.setattr(llm, "chat", fake_chat)

    sync_res = intelligence.generate_conversational_response(e2e_state, "tell me about the stars", stream=False)
    assert isinstance(sync_res, intelligence.ConversationalResponse)
    assert "mysteries" in sync_res.speech
    assert sync_res.emotion == "curious"
    assert sync_res.body_action in intelligence.VALID_BODY_ACTIONS

    # 2. Test streaming through pipeline commands.handle
    stream_calls = []

    def fake_stream(spoken_text, context, history, evaluator=None):
        stream_calls.append(spoken_text)
        yield "Catching up on some quiet thinking.", "thoughtful"

    monkeypatch.setattr(llm, "stream_complete_with_history", fake_stream)

    commands.handle("what are you up to", None, e2e_state)
    assert len(stream_calls) == 1
    assert "what are you up to" in stream_calls[0].lower()
    assert len(e2e_state.performed) >= 1
    assert "quiet thinking" in e2e_state.performed[-1][0]


def test_c1_honest_offline_response_when_initializing(e2e_state, monkeypatch):
    """When the local model is initializing, Nikki honestly reports her status instead of pretending."""
    monkeypatch.setattr(llm, "available", lambda: False)
    monkeypatch.setattr(local_brain, "enabled", lambda: True)
    monkeypatch.setattr(local_brain, "ready", lambda: False)

    commands.handle("hello nikki", None, e2e_state)
    all_spoken = e2e_state.said + [p[0] for p in e2e_state.performed]
    assert len(all_spoken) >= 1
    spoken = all_spoken[0].lower()
    assert any(w in spoken for w in ("initializing", "warming", "loading", "waking", "catch up"))


def test_c1_honest_offline_response_when_disabled(e2e_state, monkeypatch):
    """When the LLM backend is completely offline/disabled, Nikki honestly reports status."""
    monkeypatch.setattr(llm, "available", lambda: False)
    monkeypatch.setattr(local_brain, "enabled", lambda: False)
    monkeypatch.setattr(local_brain, "ready", lambda: False)

    commands.handle("what is your opinion on quantum computers?", None, e2e_state)
    all_spoken = e2e_state.said + [p[0] for p in e2e_state.performed]
    assert len(all_spoken) >= 1
    spoken = all_spoken[0].lower()
    assert any(w in spoken for w in ("offline", "resting", "isn't active"))


def test_c1_streaming_response_chunks_with_emotion_and_body(e2e_state, monkeypatch):
    """Streaming communication yields ConversationalChunk instances with speech, emotion, and body_action."""
    monkeypatch.setattr(llm, "available", lambda: True)

    def fake_stream(spoken_text, context, history, evaluator=None):
        yield "That's such a great puzzle.", "curious"
        yield "Let's figure it out step by step.", "excited"

    monkeypatch.setattr(llm, "stream_complete_with_history", fake_stream)

    gen = intelligence.generate_conversational_response(e2e_state, "can you help me solve this?", stream=True)
    chunks = list(gen)

    assert len(chunks) == 2
    for chunk in chunks:
        assert isinstance(chunk, intelligence.ConversationalChunk)
        assert chunk.speech
        assert chunk.emotion in moods.MOODS
        assert chunk.body_action in intelligence.VALID_BODY_ACTIONS
        # Backward compatibility unpack: sentence, emotion = chunk
        s, e = chunk
        assert s == chunk.speech
        assert e == chunk.emotion


# =========================================================================
# CRITERION 2: Verify Natural Human-Like Communication
# =========================================================================

def test_c2_natural_conversation_and_hinglish_understanding(e2e_state, monkeypatch):
    """Verifies natural communication, casual incomplete sentences, and Hinglish understanding."""
    stream_captured = []

    def mock_stream(spoken_text, context, history, evaluator=None):
        stream_captured.append(spoken_text)
        yield "Arre tension mat le yaar, we will get this sorted!", "happy"

    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "stream_complete_with_history", mock_stream)

    commands.handle("arre yaar kya scene hai, bahut stress ho raha hai", None, e2e_state)

    assert len(stream_captured) == 1
    assert "arre yaar" in stream_captured[0]

    # Verify Hinglish rules are configured in the system prompt
    assert "Hinglish" in llm._SYSTEM_PROMPT or "yaar" in llm._SYSTEM_PROMPT
    assert "tension mat le" in llm._SYSTEM_PROMPT or "kya chal raha hai" in llm._SYSTEM_PROMPT

    # Verify response was spoken
    all_spoken = e2e_state.said + [p[0] for p in e2e_state.performed]
    assert len(all_spoken) >= 1
    spoken_text = all_spoken[-1].lower()
    assert "tension mat le" in spoken_text


def test_c2_system_prompt_forbids_robotic_tropes():
    """Verify system prompt strictly bans corporate/customer service cliches."""
    prompt = llm._SYSTEM_PROMPT
    assert "How can I help you?" in prompt
    assert "Let me know if you need anything!" in prompt
    assert "NO robotic tropes" in prompt or "no robotic tropes" in prompt.lower()
    assert "warm, sharp, and genuine" in prompt or "autonomous" in prompt


# =========================================================================
# CRITERION 3: Verify Anti-Repetition & Quality Evaluation
# =========================================================================

def test_c3_anti_repetition_detects_openers_closers_and_ngrams():
    """Verify CommunicationQualityEvaluator detects repetitive openers, boilerplate closers, and n-grams."""
    evaluator = CommunicationQualityEvaluator()

    # Turn 1
    evaluator.record("Oh, I see what you mean.", role="assistant")
    # Turn 2
    evaluator.record("Oh, that sounds really exciting! Let me know if you need anything!", role="assistant")

    # Opener detection
    repeated = evaluator.get_repeated_openers(min_count=2)
    assert "Oh" in repeated

    # Closer detection
    closers = evaluator.get_recent_closers()
    assert len(closers) >= 1
    assert any("Let me know" in c for c in closers)

    # N-gram detection
    bigrams = evaluator.get_recent_ngrams(n=2)
    assert ("what", "you") in bigrams or ("sounds", "really") in bigrams

    # Evaluate a new repetitive candidate
    candidate = "Oh, that makes total sense. Let me know if you need anything!"
    res = evaluator.evaluate(candidate)
    assert res.is_repetitive is True
    assert res.score >= 0.4
    assert "repeated_opener" in res.issues
    assert "repeated_closer" in res.issues or "boilerplate_closer" in res.issues


def test_c3_anti_repetition_guidance_and_auto_refine():
    """Verify dynamic prompt guidance is generated and auto-refinement strips repetitive patterns."""
    evaluator = CommunicationQualityEvaluator()
    evaluator.record("Sure thing! We can write the test now. Hope this helps!", role="assistant")
    evaluator.record("Sure thing! Here is another piece of code. Let me know if you need anything!", role="assistant")

    guidance = evaluator.build_prompt_guidance()
    assert "Sure Thing" in guidance
    assert "Do NOT open your response with" in guidance or "started recent replies" in guidance

    # Auto-refinement test
    bad_reply = "Sure thing! The configuration has been updated. Hope this helps!"
    refined, eval_res = evaluator.evaluate_and_refine(bad_reply, auto_strip=True)
    assert not refined.lower().startswith("sure thing")
    assert not refined.lower().endswith("hope this helps!")
    assert "The configuration has been updated" in refined


# =========================================================================
# CRITERION 4: Verify Memory & Grounding
# =========================================================================

def test_c4_multiturn_conversation_context_preserved(e2e_state, monkeypatch):
    """Multi-turn conversation history is maintained and fed into subsequent LLM prompts."""
    stream_calls = []

    def mock_stream(spoken_text, context, history, evaluator=None):
        stream_calls.append({"text": spoken_text, "history": list(history)})
        yield "Got it, keeping that in mind!", "content"

    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "stream_complete_with_history", mock_stream)

    # Turn 1
    commands.handle("my favorite color is teal", None, e2e_state)
    # Record assistant turn in conversation
    e2e_state.conversation.add_spoken("Got it, keeping that in mind!")

    # Turn 2
    commands.handle("what was my favorite color again?", None, e2e_state)

    assert len(stream_calls) == 2
    second_call_history = stream_calls[1]["history"]

    # Verify conversation history from previous turns is preserved
    user_turns = [m["content"] for m in second_call_history if m.get("role") == "user"]
    assert any("favorite color is teal" in u for u in user_turns)


def test_c4_dynamic_memory_retrieval_and_anti_hallucination_mandate(e2e_state, monkeypatch):
    """Verifies semantic facts, episodic memories, and anti-hallucination mandate in the prompt."""
    monkeypatch.setattr(llm, "available", lambda: True)

    captured_prompt = []

    def mock_chat(messages, **kwargs):
        captured_prompt.append(messages[0]["content"])
        return '{"speech": "I am grounded.", "emotion": "neutral"}'

    monkeypatch.setattr(llm, "chat", mock_chat)

    # Setup rich context
    semantic_override = {
        "semantic_facts": ["user works as an AI researcher", "user has a golden retriever named Max"],
        "ongoing_tasks": ["finish e2e testing"],
        "current_goal": "deliver high-quality communication intelligence",
    }

    intelligence.generate_conversational_response(
        e2e_state,
        "who am I?",
        context=semantic_override,
    )

    assert len(captured_prompt) == 1
    sys_content = captured_prompt[0]

    # Semantic facts must be in the prompt
    assert "AI researcher" in sys_content
    assert "golden retriever named Max" in sys_content
    assert "finish e2e testing" in sys_content

    # Strict anti-hallucination mandate must be in the prompt
    assert "Strictly NEVER invent" in sys_content or "never invent, hallucinate, or fabricate" in sys_content.lower()
    assert "say you don't know" in sys_content.lower() or "say so honestly" in sys_content.lower()


# =========================================================================
# CRITERION 5: Verify Proactive Communication
# =========================================================================

def test_c5_proactive_opportunity_llm_chooses_silence(e2e_state, monkeypatch):
    """When the LLM decides to remain silent, None is returned without interrupting the user."""
    monkeypatch.setattr(llm, "available", lambda: True)

    # LLM decides should_speak: False
    def mock_chat(messages, **kwargs):
        return '{"should_speak": false, "speech": "", "emotion": null}'

    monkeypatch.setattr(llm, "chat", mock_chat)

    opp = intelligence.evaluate_proactive_opportunity(e2e_state, "app_focused", {"app": "spotify"})
    assert opp is None


def test_c5_proactive_opportunity_llm_chooses_to_speak(e2e_state, monkeypatch):
    """When the LLM decides to speak, it returns a dynamic ProactiveSpeech object."""
    monkeypatch.setattr(llm, "available", lambda: True)

    def mock_chat(messages, **kwargs):
        return '{"should_speak": true, "speech": "Ooh, great choice of tracks today!", "emotion": "happy", "body_action": "bounce"}'

    monkeypatch.setattr(llm, "chat", mock_chat)

    opp = intelligence.evaluate_proactive_opportunity(e2e_state, "app_focused", {"app": "spotify"})
    assert opp is not None
    assert "great choice" in opp.speech
    assert opp.emotion == "happy"
    assert opp.body_action in intelligence.VALID_BODY_ACTIONS


def test_c5_speech_arbiter_focus_gating_respects_meetings_gaming_and_typing():
    """Verify focus and availability gating: meetings, fullscreen gaming, rapid typing, and mute are respected."""
    # 1. In meeting
    sigs_meeting = BrainSignals(
        status="idle", dragging=False, focus_mode="coding", app="teams",
        affection_level="friend", curiosity=70.0, last_reaction_at=0.0,
        cooldown_s=60.0, now=1000.0, roll=0.0, current_goal=None,
        app_seen_recently=False, in_meeting=True, muted=False,
        input_quiet_s=None, away=False, idle=False, since_unprompted_s=1e9,
    )
    available, reason = check_user_availability(sigs_meeting)
    assert available is False
    assert reason == "in_meeting"
    assert decide_app_focus(sigs_meeting) is None

    # 2. Fullscreen gaming
    sigs_game = BrainSignals(
        status="idle", dragging=False, focus_mode="fullscreen", app="cyberpunk",
        affection_level="friend", curiosity=70.0, last_reaction_at=0.0,
        cooldown_s=60.0, now=1000.0, roll=0.0, current_goal=None,
        app_seen_recently=False, in_meeting=False, muted=False,
        input_quiet_s=None, away=False, idle=False, since_unprompted_s=1e9,
    )
    available, reason = check_user_availability(sigs_game)
    assert available is False
    assert "fullscreen" in reason
    assert decide_app_focus(sigs_game) is None

    # 3. Active typing (lull threshold is 2.5s; user typed 0.4s ago)
    sigs_typing = BrainSignals(
        status="idle", dragging=False, focus_mode="coding", app="vscode",
        affection_level="friend", curiosity=70.0, last_reaction_at=0.0,
        cooldown_s=60.0, now=1000.0, roll=0.0, current_goal=None,
        app_seen_recently=False, in_meeting=False, muted=False,
        input_quiet_s=0.4, away=False, idle=False, since_unprompted_s=1e9,
    )
    available, reason = check_user_availability(sigs_typing)
    assert available is False
    assert reason == "mid_typing"
    assert decide_app_focus(sigs_typing) is None

    # 4. Muted
    sigs_muted = BrainSignals(
        status="idle", dragging=False, focus_mode="normal", app="desktop",
        affection_level="friend", curiosity=70.0, last_reaction_at=0.0,
        cooldown_s=60.0, now=1000.0, roll=0.0, current_goal=None,
        app_seen_recently=False, in_meeting=False, muted=True,
        input_quiet_s=None, away=False, idle=False, since_unprompted_s=1e9,
    )
    available, reason = check_user_availability(sigs_muted)
    assert available is False
    assert reason == "muted"
    assert decide_app_focus(sigs_muted) is None


# =========================================================================
# CRITERION 6: Verify Voice & Avatar Synchronization
# =========================================================================

def test_c6_all_3d_avatars_and_2d_sprites_synchronize_intelligence():
    """Verify Michelle, CloneX, Anime Nikki, and Robot map dynamic LLM actions and emotions."""
    models = ["michelle", "human", "girl", "robot"]
    test_actions = [
        "nod", "agree", "disagree", "jump", "bounce", "celebrate",
        "sulk", "shrug", "tilt_head", "thoughtful", "wave", "cheer", "dance",
    ]

    for model_name in models:
        driver = avatar_3d.AvatarDriver(model_name)
        for act in test_actions:
            mapped_clip = driver.action_for(act)
            assert isinstance(mapped_clip, str) and len(mapped_clip) > 0
            assert mapped_clip != ""


def test_c6_facial_morph_targets_and_mood_posture():
    """Verify facial expressions, morph targets, and mood posture for all moods."""
    # Test Robot morph targets and posture
    driver_robot = avatar_3d.AvatarDriver("robot")
    for mood in moods.MOODS:
        props = driver_robot.frame(
            action="idle",
            status="idle",
            facing=1,
            tilt=0.0,
            hop=0.0,
            voice_live=False,
            mouth_open=False,
            playing="idle",
            now=100.0,
            mood=mood,
        )
        assert props.get("mood", "") == mood or props.get("tempo", 0.0) > 0.0

    # Test expressions morph properties
    props_surprised = expressions.scene_properties("surprised")
    assert "expressionSurprised" in props_surprised
    assert props_surprised["expressionSurprised"] > 0.0

    props_grumpy = expressions.scene_properties("grumpy")
    assert "expressionAngry" in props_grumpy
    assert props_grumpy["expressionAngry"] > 0.0


def test_c6_mouth_sync_and_listening_nods():
    """Verify audio loudness drives mouth bobbing and pauses trigger listening nods."""
    driver = avatar_3d.AvatarDriver("michelle")
    now = 100.0

    # User speaks loudly for 0.9s
    driver.frame(
        action="idle", status="listening", facing=1, tilt=0.0, hop=0.0,
        voice_live=False, mouth_open=False, playing="idle",
        mic_level=0.5, now=now,
    )
    driver.frame(
        action="idle", status="listening", facing=1, tilt=0.0, hop=0.0,
        voice_live=False, mouth_open=False, playing="idle",
        mic_level=0.5, now=now + 0.9,
    )
    # User pauses for 0.6s -> listening nod triggered!
    res_pause = driver.frame(
        action="idle", status="listening", facing=1, tilt=0.0, hop=0.0,
        voice_live=False, mouth_open=False, playing="idle",
        mic_level=0.0, now=now + 1.5,
    )
    assert driver._nods >= 1
    assert res_pause.get("nodCount", 0) >= 1

    # Speech loudness scaling
    res_speech = driver.frame(
        action="idle", status="speaking", facing=1, tilt=0.0, hop=0.0,
        voice_live=True, mouth_open=True, mouth_level=0.85, playing="idle",
        now=now + 2.0,
    )
    assert res_speech["avatarStatus"] == "idle"  # speech glows via voiceLevel, not a status
    assert res_speech["voiceLevel"] > 0.5
    assert res_speech["talkBob"] > 0.0


def test_c6_synchronized_auras_across_states():
    """Verify aura states across listening, thinking, and speaking."""
    driver = avatar_3d.AvatarDriver("michelle")
    now = 100.0

    # 1. Listening aura status
    res_listen = driver.frame(
        action="idle", status="listening", facing=1, tilt=0.0, hop=0.0,
        voice_live=False, mouth_open=False, playing="idle", now=now,
    )
    assert res_listen["avatarStatus"] == "listening"

    # 2. Thinking aura status
    res_think = driver.frame(
        action="idle", status="thinking", facing=1, tilt=0.0, hop=0.0,
        voice_live=False, mouth_open=False, playing="idle", now=now + 1.0,
    )
    assert res_think["avatarStatus"] == "thinking"

    # 3. Speaking aura status
    res_speak = driver.frame(
        action="idle", status="speaking", facing=1, tilt=0.0, hop=0.0,
        voice_live=True, mouth_open=True, playing="idle", now=now + 2.0,
    )
    assert res_speak["avatarStatus"] == "idle"  # speech glows via voiceLevel, not a status


# =========================================================================
# CRITERION 7: Verify Safety & Tool Execution
# =========================================================================

def test_c7_safe_tools_execute_properly(e2e_state, monkeypatch):
    """Low-risk safe tools execute directly via AI planner."""
    import requests

    class MockWttr:
        status_code = 200
        text = "London: +15°C"
        ok = True

        def raise_for_status(self):
            pass

    monkeypatch.setattr(requests, "get", lambda *a, **k: MockWttr())

    state = NikkiState()
    state.threads = threads.ThreadStore()
    planner_inst = planner.AIPlanner(state)

    result = planner_inst.execute_tool("get_weather", {"city": "London"})
    assert result.ok is True
    assert result.intent in ("WEATHER_LOCATION", "WEATHER_CURRENT")


def test_c7_medium_risk_tools_require_confirmation(e2e_state):
    """Medium-risk tools (e.g. open_app) open a confirmation thread and require explicit user approval."""
    state = NikkiState()
    threads_store = threads.ThreadStore()
    state.threads = threads_store

    planner_inst = planner.AIPlanner(state)
    result = planner_inst.execute_tool("open_app", {"app_name": "notepad"})

    assert result.intent == "CONFIRM_REQUIRED"
    assert result.ok is False
    assert threads_store.active() is not None
    assert threads_store.active().kind == threads.CONFIRM
    assert "notepad" in threads_store.active().question.lower() or "open" in threads_store.active().question.lower()


def test_c7_high_risk_actions_strictly_blocked():
    """High-risk dangerous actions are blocked outright and can never be executed autonomously."""
    state = NikkiState()
    planner_inst = planner.AIPlanner(state)

    with patch.object(planner_inst, "_map_tool_to_command", return_value="clear all memory"):
        res = planner_inst.execute_tool("forget_all", {})
        assert res.ok is False
        assert "restricted" in res.speech.lower()


def test_c7_autonomous_reasoning_never_bypasses_permission_checks():
    """Autonomous reasoning through planner strictly honors the Risk tier defined in the Intent Registry."""
    matched = REGISTRY.match("open chrome")
    assert matched is not None
    intent, _ = matched
    assert intent.risk in (Risk.LOW, Risk.MEDIUM)

    # Verify that dangerous high-risk actions are blocked by planner
    state = NikkiState()
    planner_inst = planner.AIPlanner(state)
    with patch.object(planner_inst, "_map_tool_to_command", return_value="clear all memory"):
        res = planner_inst.execute_tool("wipe_memory", {})
        assert res.ok is False
        assert "restricted" in res.speech.lower()
