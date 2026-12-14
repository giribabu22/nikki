"""Comprehensive tests for nikki/ai/intelligence.py.

Covers generate_conversational_response (streaming and synchronous),
evaluate_proactive_opportunity (silence vs speaking), honest_offline_response,
anti-repetition integration, and memory context gathering.
"""
from types import SimpleNamespace

from nikki.ai import intelligence, llm, local_brain, moods
from nikki.ai.dialogue_quality import CommunicationQualityEvaluator


class DummyConversation:
    def __init__(self):
        self.history = []
        self.spoken = []

    def build_history(self):
        return list(self.history)

    def add_user(self, text):
        self.history.append({"role": "user", "content": text})

    def add_spoken(self, text):
        self.spoken.append(text)
        self.history.append({"role": "assistant", "content": text})


class DummyState:
    def __init__(self, mood="curious", muted=False):
        self.mood = mood
        self.muted = muted
        self.conversation = DummyConversation()
        self.affection = SimpleNamespace(level="close friend")
        self.needs = SimpleNamespace(snapshot=lambda: {"energy": 70, "stress": 20, "curiosity": 85})
        self.memory = SimpleNamespace(events_since=lambda _ts: [("tap", "", 1.0), ("app_focused", "vscode", 2.0)])
        self.dialogue_quality = CommunicationQualityEvaluator()
        self.bus = SimpleNamespace(publish=lambda *a, **k: None)


def test_honest_offline_response_when_initializing(monkeypatch):
    monkeypatch.setattr(local_brain, "enabled", lambda: True)
    monkeypatch.setattr(local_brain, "ready", lambda: False)

    state = DummyState()
    res = intelligence.honest_offline_response(state)

    assert isinstance(res, intelligence.ConversationalResponse)
    assert isinstance(res.speech, str) and len(res.speech) > 0
    assert "initializing" in res.speech.lower() or "loading" in res.speech.lower() or "warming" in res.speech.lower() or "waking" in res.speech.lower()
    assert res.emotion in moods.MOODS
    assert res.body_action in intelligence.VALID_BODY_ACTIONS
    assert str(res) == res.speech
    assert res["speech"] == res.speech


def test_honest_offline_response_when_disabled(monkeypatch):
    monkeypatch.setattr(local_brain, "enabled", lambda: False)
    monkeypatch.setattr(local_brain, "ready", lambda: False)

    state = DummyState()
    res = intelligence.honest_offline_response(state)

    assert isinstance(res, intelligence.ConversationalResponse)
    assert "offline" in res.speech.lower() or "resting" in res.speech.lower()
    assert res.emotion in moods.MOODS
    assert res.body_action in intelligence.VALID_BODY_ACTIONS


def test_generate_conversational_response_offline_fallback(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: False)
    monkeypatch.setattr(local_brain, "enabled", lambda: True)
    monkeypatch.setattr(local_brain, "ready", lambda: False)

    state = DummyState()
    res = intelligence.generate_conversational_response(state, "hello there")

    assert isinstance(res, intelligence.ConversationalResponse)
    assert res.speech
    assert res.emotion
    assert res.body_action


def test_generate_conversational_response_sync_success(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)

    def fake_chat(messages, **kwargs):
        return '{"speech": "Hey! Doing great today.", "emotion": "happy", "body_action": "jump"}'

    monkeypatch.setattr(llm, "chat", fake_chat)

    state = DummyState()
    res = intelligence.generate_conversational_response(state, "how are you?", stream=False)

    assert isinstance(res, intelligence.ConversationalResponse)
    assert res.speech == "Hey! Doing great today."
    assert res.emotion == "happy"
    assert res.body_action == "jump"
    assert res["speech"] == "Hey! Doing great today."
    assert str(res) == "Hey! Doing great today."
    assert state.conversation.spoken == []


def test_generate_conversational_response_refines_repetition(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)

    def fake_chat(messages, **kwargs):
        return '{"speech": "The weather is lovely outside. Let me know if you need anything!", "emotion": "happy"}'

    monkeypatch.setattr(llm, "chat", fake_chat)

    state = DummyState()
    state.dialogue_quality.record("First turn. Let me know if you need anything!")

    res = intelligence.generate_conversational_response(state, "how is the weather?", stream=False)

    assert "Let me know if you need anything" not in res.speech
    assert "weather is lovely outside" in res.speech
    assert res.emotion == "happy"
    assert res.body_action == "jump"


def test_generate_conversational_response_stream(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)

    def fake_stream(spoken_text, context, history, evaluator=None):
        yield "", "excited"
        yield "I just found a great song!", None
        yield "You should check it out.", None

    monkeypatch.setattr(llm, "stream_complete_with_history", fake_stream)

    state = DummyState()
    generator = intelligence.generate_conversational_response(state, "what music is good?", stream=True)

    chunks = list(generator)
    assert len(chunks) == 2

    c0 = chunks[0]
    assert isinstance(c0, intelligence.ConversationalChunk)
    assert c0.speech == "I just found a great song!"
    assert c0.emotion == "excited"
    assert c0.body_action == "cheer"
    assert c0["speech"] == "I just found a great song!"

    sentence, emo = c0
    assert sentence == "I just found a great song!"
    assert emo == "excited"

    c1 = chunks[1]
    assert c1.speech == "You should check it out."
    assert c1.emotion == "excited"

    assert state.dialogue_quality.recently_said("I just found a great song! You should check it out.")


def test_generate_conversational_response_stream_offline(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: False)
    monkeypatch.setattr(local_brain, "enabled", lambda: False)

    state = DummyState()
    generator = intelligence.generate_conversational_response(state, "hi", stream=True)
    chunks = list(generator)

    assert len(chunks) == 1
    assert "offline" in chunks[0].speech.lower() or "resting" in chunks[0].speech.lower()


def test_evaluate_proactive_muted_returns_none():
    state = DummyState(muted=True)
    res = intelligence.evaluate_proactive_opportunity(state, "app_focused", {"app": "Spotify"})
    assert res is None


def test_evaluate_proactive_fullscreen_returns_none():
    state = DummyState()
    res = intelligence.evaluate_proactive_opportunity(state, "app_focused", {"app": "VLC", "focus_mode": "fullscreen"})
    assert res is None


def test_evaluate_proactive_in_meeting_returns_none():
    state = DummyState()
    res = intelligence.evaluate_proactive_opportunity(state, "calendar_beat", {"in_meeting": True})
    assert res is None


def test_evaluate_proactive_llm_chooses_silence(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)

    def fake_chat(messages, **kwargs):
        return '{"should_speak": false, "speech": "", "emotion": null}'

    monkeypatch.setattr(llm, "chat", fake_chat)

    state = DummyState()
    res = intelligence.evaluate_proactive_opportunity(state, "app_focused", {"app": "notepad"})
    assert res is None


def test_evaluate_proactive_llm_chooses_to_speak(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)

    def fake_chat(messages, **kwargs):
        return '{"should_speak": true, "speech": "Back to coding, nice!", "emotion": "happy", "body_action": "jump"}'

    monkeypatch.setattr(llm, "chat", fake_chat)

    state = DummyState()
    res = intelligence.evaluate_proactive_opportunity(state, "app_focused", {"app": "code", "cooldown_s": 0})

    assert res is not None
    assert isinstance(res, intelligence.ProactiveSpeech)
    assert res.speech == "Back to coding, nice!"
    assert res.emotion == "happy"
    assert res.body_action == "jump"
    assert str(res) == "Back to coding, nice!"
    assert res["speech"] == "Back to coding, nice!"
    assert res["emotion"] == "happy"
    assert res.get("body_action") == "jump"


def test_evaluate_proactive_suppresses_repetitive_comment(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)

    def fake_chat(messages, **kwargs):
        return '{"should_speak": true, "speech": "Working on code again!", "emotion": "curious"}'

    monkeypatch.setattr(llm, "chat", fake_chat)

    state = DummyState()
    state.dialogue_quality.record("Working on code again!")

    res = intelligence.evaluate_proactive_opportunity(state, "app_focused", {"app": "code", "cooldown_s": 0})
    assert res is None


def _state_with_real_conversation():
    from nikki.ai.conversation import ConversationContext

    state = DummyState()
    state.conversation = ConversationContext()
    state.conversation.add_user("I'm stuck on the login bug")
    state.conversation.add_spoken("Let's look at the token check first.")
    return state


def test_proactive_brain_sees_the_recent_conversation_and_speaks_as_herself(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)
    seen = []

    def fake_chat(messages, **kwargs):
        seen.extend(messages)
        return '{"should_speak": true, "speech": "Did the token fix work?", "emotion": "curious"}'

    monkeypatch.setattr(llm, "chat", fake_chat)
    res = intelligence.evaluate_proactive_opportunity(
        _state_with_real_conversation(), "app_focused", {"app": "code", "cooldown_s": 0}
    )
    assert res is not None and res.speech == "Did the token fix work?"
    system, user = seen[0]["content"], seen[1]["content"]
    assert llm.IDENTITY in system
    assert "Nikki's autonomous social brain" not in system
    assert "Them: I'm stuck on the login bug" in user
    assert "You: Let's look at the token check first." in user


def test_proactive_line_that_breaks_character_stays_silent(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(
        llm, "chat",
        lambda *_a, **_k: '{"should_speak": true, "speech": "As a chatbot for Nikki, I noticed VS Code.", "emotion": "happy"}',
    )
    state = DummyState()
    assert intelligence.evaluate_proactive_opportunity(state, "app_focused", {"app": "code", "cooldown_s": 0}) is None


def test_every_nikki_voice_carries_identity_capabilities_and_memory():
    assert llm.IDENTITY in llm._SYSTEM_PROMPT
    assert llm.CAPABILITIES in llm._SYSTEM_PROMPT
    assert llm.MEMORY_NOTE in llm._SYSTEM_PROMPT
    assert llm.IDENTITY in llm._STRUCTURED_SYSTEM_PROMPT
    assert llm.IDENTITY in llm._VISION_SYSTEM


def test_clean_for_conversation_ux_strips_emotion_first_json_and_resolves_nod():
    text1, _ = intelligence.clean_for_conversation_ux('{"emotion": "happy", "speech": "Hey friend!"}')
    assert text1 == "Hey friend!"

    text2, _ = intelligence.clean_for_conversation_ux(
        '{"emotion": "curious", "speech": "She said \\"hi\\"!", "body_action": "nod"}'
    )
    assert text2 == 'She said "hi"!'

    text3, _ = intelligence.clean_for_conversation_ux('{"emotion": "happy", "speech": ""}')
    assert text3 == ""

    text4, action4 = intelligence.clean_for_conversation_ux("*nods* Sounds like a plan!")
    assert text4 == "Sounds like a plan!"
    assert action4 == "agree"
    assert "agree" in intelligence.VALID_BODY_ACTIONS
    assert intelligence.resolve_body_action(None, "nod") == "agree"
    assert intelligence.resolve_body_action(None, "agree") == "agree"


def test_generate_conversational_response_maps_inferred_emotion_and_body_action(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(
        llm,
        "chat",
        lambda *_a, **_k: 'Sure: {"emotion": "empathetic", "speech": "I am right here with you.", "body_action": "nod"}',
    )
    state = DummyState()
    res = intelligence.generate_conversational_response(state, "rough day", stream=False)
    assert res.speech == "I am right here with you."
    assert res.emotion in moods.MOODS
    assert res.body_action == "agree"
