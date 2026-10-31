"""Talking with Nikki rather than at a command list: conversational phrases
reach the model when there's a key, keywords inside sentences don't fire
their commands, the model sees what Nikki remembers, and the reflector
learns from conversations (nikki/ai/reflection.py)."""
from types import SimpleNamespace

from nikki.ai import llm, reflection
from nikki.ai.conversation import ConversationContext
from nikki.ai.episodic_memory import EpisodicMemoryStore
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.automation import commands


def _state(**extra):
    return SimpleNamespace(
        muted=False,
        bus=None,
        level_meter=None,
        mood="playful",
        conversation=ConversationContext(),
        affection=SimpleNamespace(record=lambda *_a, **_k: None, level="friend"),
        **extra,
    )


def _capture(monkeypatch, ai=True):
    said, ai_calls = [], []
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(commands.tts, "say", lambda text, **_kw: said.append(text))
    monkeypatch.setattr(commands.tts, "perform", lambda text, *_a, **_kw: said.append(text))
    monkeypatch.setattr(commands.llm, "available", lambda: ai)
    monkeypatch.setattr(
        commands.llm,
        "stream_complete_with_history",
        lambda text, *_a, **_k: ai_calls.append(text) or iter([("Honestly? Pretty good.", None)]),
    )
    return said, ai_calls


# -- routing ---------------------------------------------------------------

def test_how_are_you_is_answered_by_nikki_not_a_status_readout(monkeypatch):
    said, ai_calls = _capture(monkeypatch)
    commands.handle("hello nikki how are you", None, _state())
    assert ai_calls == ["hello nikki how are you"]
    assert said == ["Honestly? Pretty good."]


def test_without_a_key_chat_phrases_keep_their_canned_answer(monkeypatch):
    said, ai_calls = _capture(monkeypatch, ai=False)
    commands.handle("what's my name", None, _state())
    assert ai_calls == []
    assert said and said[0].startswith("You're ")


def test_a_failed_model_call_falls_back_to_the_canned_answer(monkeypatch):
    said, _ = _capture(monkeypatch)
    monkeypatch.setattr(commands.llm, "stream_complete_with_history", lambda *_a, **_k: iter([]))
    commands.handle("what's my name", None, _state())
    assert said and said[0].startswith("You're ")


def test_help_inside_a_sentence_is_conversation(monkeypatch):
    said, ai_calls = _capture(monkeypatch)
    commands.handle("I need help choosing a laptop for college", None, _state())
    assert ai_calls == ["I need help choosing a laptop for college"]
    assert not any("Here's a taste" in line for line in said)


def test_quit_inside_a_sentence_never_closes_nikki(monkeypatch):
    quits = []
    said, _ = _capture(monkeypatch, ai=False)
    commands.handle("should I quit my job and start a company", None, _state(on_quit=lambda: quits.append(1)))
    assert quits == []


def test_short_commands_still_run(monkeypatch):
    said, ai_calls = _capture(monkeypatch)
    commands.handle("help", None, _state())
    assert ai_calls == []
    assert said and "Here's a taste" in said[0]


def test_a_model_reply_lets_the_reflector_learn(monkeypatch):
    noted = []
    _capture(monkeypatch)
    state = _state(reflector=SimpleNamespace(note_exchange=lambda: noted.append(1)))
    commands.handle("how are you", None, state)
    assert noted == [1]


# -- what the model sees ---------------------------------------------------

def test_context_carries_facts_name_tasks_and_topics(monkeypatch, tmp_path):
    semantic = SemanticMemoryStore(tmp_path / "semantic.json")
    semantic.remember("name", "prem")
    semantic.remember("interest", "cricket")
    episodic = EpisodicMemoryStore(tmp_path / "episodic.json")
    episodic.record("conversation", "Prem was nervous about a Python interview")
    journal = SimpleNamespace(
        today_summary=lambda: {},
        recent=lambda n, kinds=None: [SimpleNamespace(summary="SET_REMINDER: stretch", ts=0.0)],
    )
    state = SimpleNamespace(semantic_memory=semantic, episodic_memory=episodic, journal=journal)
    text = llm._format_context(llm.build_context(state))
    assert "the user's name: prem" in text
    assert "interest: cricket" in text
    assert "Prem was nervous about a Python interview" in text
    assert "SET_REMINDER: stretch" in text


def test_conversation_messages_dont_repeat_the_users_line():
    history = [{"role": "assistant", "content": "Hey!"}, {"role": "user", "content": "how are you"}]
    messages = llm.conversation_messages("how are you", {}, history)
    assert messages[0]["role"] == "system"
    assert [m["content"] for m in messages[1:]] == ["Hey!", "how are you"]
    assert llm.conversation_messages("hi", {}, [])[-1] == {"role": "user", "content": "hi"}


# -- reflection --------------------------------------------------------------

def test_parse_reflection_keeps_known_kinds_only():
    facts, topic = reflection.parse_reflection(
        '```json\n{"facts": [{"kind": "interest", "value": "cricket"}, {"kind": "mood", "value": "sad"}],'
        ' "topic": "Prem talked about the cricket final"}\n```'
    )
    assert facts == [("interest", "cricket")]
    assert topic == "Prem talked about the cricket final"


def test_parse_reflection_tolerates_garbage():
    assert reflection.parse_reflection("not json") == ([], "")
    assert reflection.parse_reflection(None) == ([], "")


def test_reflect_stores_facts_and_a_topic(monkeypatch, tmp_path):
    monkeypatch.setattr(
        reflection.llm,
        "chat",
        lambda *_a, **_k: '{"facts": [{"kind": "goal", "value": "get a backend job"}], "topic": "Prem talked about job hunting"}',
    )
    conv = ConversationContext()
    conv.add_user("I'm trying to get a backend job")
    state = SimpleNamespace(
        conversation=conv,
        semantic_memory=SemanticMemoryStore(tmp_path / "semantic.json"),
        episodic_memory=EpisodicMemoryStore(tmp_path / "episodic.json"),
    )
    reflection.ConversationReflector(state).reflect()
    assert state.semantic_memory.facts_for("goal") == ["get a backend job"]
    assert [e["content"] for e in state.episodic_memory.entries_since(60)] == ["Prem talked about job hunting"]


def test_reflection_is_opt_in(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    monkeypatch.delenv("NIKKI_PASSIVE_MEMORY", raising=False)
    assert not reflection.ConversationReflector(SimpleNamespace()).enabled()
    monkeypatch.setenv("NIKKI_PASSIVE_MEMORY", "true")
    assert reflection.ConversationReflector(SimpleNamespace()).enabled()
