"""Natural conversation: the streamed reply pipeline, routing casual speech
to Nikki instead of commands, memory relevance, and voice pipelining.

Each test pins a failure that used to happen with ordinary speech:
  * a token-by-token JSON reply was spoken several times over, and nothing
    was voiced until the whole reply had arrived;
  * "my commute was brutal" muted her;
  * "yeah" to her own question got a canned "Sounds good!";
  * a chat sentence got "did you mean ..." instead of an answer;
  * every chat line went through the non-streaming tool planner.
"""
from __future__ import annotations

import queue
import threading
import time

import numpy as np
import pytest

from nikki.ai import llm
from nikki.ai.conversation import ConversationContext
from nikki.automation import commands
from nikki.interaction import tts


def _stream(monkeypatch, reply: str, size: int):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    chunks = [reply[i:i + size] for i in range(0, len(reply), size)]
    monkeypatch.setattr(llm, "chat_stream", lambda *a, **kw: iter(chunks))
    return list(llm.stream_complete_with_history("hi", {}, []))


@pytest.mark.parametrize("size", [1, 3, 6, 17, 1000])
def test_json_reply_is_spoken_once_however_it_is_chunked(monkeypatch, size):
    reply = '{"speech": "Oh nice, you finished it! How did the demo go? I was rooting for you.", "emotion": "happy"}'
    results = _stream(monkeypatch, reply, size)
    assert [s for s, _ in results if s] == ["Oh nice, you finished it!", "How did the demo go?", "I was rooting for you."]
    assert [e for _, e in results if e] == ["happy"]


def test_first_sentence_is_released_before_the_reply_finishes(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "sk-test")
    reply = '{"emotion": "curious", "speech": "Wait, you actually built that yourself? Tell me everything about it."}'
    chunks = [reply[i:i + 4] for i in range(0, len(reply), 4)]
    seen: list[int] = []

    def chat_stream(*_a, **_k):
        for i, chunk in enumerate(chunks):
            seen.append(i)
            yield chunk

    monkeypatch.setattr(llm, "chat_stream", chat_stream)
    for sentence, _emotion in llm.stream_complete_with_history("hi", {}, []):
        if sentence:
            assert len(seen) < len(chunks)
            break


def test_emotion_first_is_announced_before_any_sentence(monkeypatch):
    results = _stream(monkeypatch, '{"emotion": "proud", "speech": "Look at you go, that is huge news."}', 5)
    assert results[0] == ("", "proud")
    assert [s for s, _ in results if s] == ["Look at you go, that is huge news."]


def test_json_escapes_are_decoded_not_spoken(monkeypatch):
    reply = r'{"speech": "She said \"no way\" and left.\nThat’s wild, right?", "emotion": null}'
    sentences = [s for s, _ in _stream(monkeypatch, reply, 2) if s]
    assert sentences == ['She said "no way" and left.', "That’s wild, right?"]


def test_fenced_json_and_plain_prose_both_work(monkeypatch):
    fenced = '```json\n{"speech": "Fenced replies still get spoken properly.", "emotion": "content"}\n```'
    assert [s for s, _ in _stream(monkeypatch, fenced, 7) if s] == ["Fenced replies still get spoken properly."]
    plain = "Honestly? I think rust is worth it. Go is faster to learn though."
    assert [s for s, _ in _stream(monkeypatch, plain, 5) if s] == [
        "Honestly? I think rust is worth it.", "Go is faster to learn though."
    ]


def test_abbreviations_and_decimals_dont_split_sentences(monkeypatch):
    plain = "Dr. Patel said version 3.5 is fine. You should be good to go now."
    assert [s for s, _ in _stream(monkeypatch, plain, 4) if s] == [
        "Dr. Patel said version 3.5 is fine.", "You should be good to go now."
    ]


def test_json_without_a_speech_key_is_never_read_out_raw(monkeypatch):
    assert [s for s, _ in _stream(monkeypatch, '{"text": "oops", "mood": 3}', 4) if s] == []


def test_short_preamble_before_json_is_not_spoken_and_emotion_normalizes(monkeypatch):
    reply = 'Sure: {"emotion": "thoughtful", "speech": "Let me think about that! That is an interesting angle."}'
    results = _stream(monkeypatch, reply, 5)
    assert [s for s, _ in results if s] == ["Let me think about that!", "That is an interesting angle."]
    assert [e for _, e in results if e] == ["curious"]


@pytest.mark.parametrize("phrase", [
    "my commute was brutal today",
    "the mutex keeps deadlocking",
    "i couldn't go to sleep last night",
    "unmute",
])
def test_everyday_sentences_dont_mute_her(phrase):
    assert not commands._MUTE_RE.match(phrase)


@pytest.mark.parametrize("phrase", ["mute", "go to sleep", "nikki go to sleep", "mute please", "okay mute yourself"])
def test_mute_commands_still_mute(phrase):
    assert commands._MUTE_RE.match(phrase)


class _Bus:
    def __init__(self):
        self.events = []

    def publish(self, event, **payload):
        self.events.append((event, payload))


class _State:
    def __init__(self):
        self.muted = False
        self.focus_until = None
        self.bus = _Bus()
        self.conversation = ConversationContext()
        self.threads = None
        self.emotion = None
        self.mood = "content"
        self.reflector = None


@pytest.fixture
def ai(monkeypatch):
    """AI on, with the planner and the stream both recorded instead of called."""
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(commands, "AI_TOOLS", True)
    monkeypatch.setattr(commands, "_apply_passive_memory", lambda *_a: None)
    monkeypatch.setattr(commands.history, "record", lambda *_a: None)
    calls = {"planner": [], "stream": [], "said": []}

    def plan(_state, prompt, _history, browser=None):
        calls["planner"].append(prompt)
        return False

    def stream(prompt, _ctx, history):
        calls["stream"].append((prompt, history))
        return iter([("Mm, tell me more about that.", None)])

    monkeypatch.setattr(commands, "_plan_with_tools", plan)
    monkeypatch.setattr(commands.llm, "stream_complete_with_history", stream)
    monkeypatch.setattr(commands.llm, "build_context", lambda _s, **_k: {})
    monkeypatch.setattr(tts, "say", lambda text, **_k: calls["said"].append(text))
    return calls


def test_yeah_to_her_question_goes_back_to_the_conversation(ai):
    state = _State()
    state.conversation.add_user("tell me something")
    state.conversation.add_spoken("Octopuses have three hearts. Want to hear a weirder one?")
    commands.handle("yeah", None, state)
    assert ai["stream"] and ai["stream"][0][0] == "yeah"
    assert "Sounds good!" not in ai["said"]
    history = ai["stream"][0][1]
    assert history[-2]["content"].endswith("Want to hear a weirder one?") and history[-1]["content"] == "yeah"


def test_yeah_with_nothing_asked_is_still_the_quick_ack(ai, monkeypatch):
    acks = []
    monkeypatch.setattr(tts, "perform", lambda text, *_a, **_k: acks.append(text))
    commands.handle("yeah", None, _State())
    assert ai["stream"] == [] and acks == ["Sounds good!"]


def test_a_chat_sentence_is_answered_not_corrected(ai):
    commands.handle("what do you think about rust", None, _State())
    assert ai["stream"] and not any("did you mean" in s for s in ai["said"])


def test_chat_skips_the_tool_planner_and_tasks_use_it(ai):
    commands.handle("ugh what a long week honestly", None, _State())
    assert ai["planner"] == [] and len(ai["stream"]) == 1
    commands.handle("can you find me a good pizza place nearby", None, _State())
    assert ai["planner"] == ["can you find me a good pizza place nearby"]


def test_help_inside_a_real_question_isnt_the_help_menu():
    assert commands._keyword_overreach("help me pick a laptop")
    assert not commands._keyword_overreach("can you help me")


def test_a_garbled_short_command_still_gets_did_you_mean(ai):
    commands.handle("play trivial", None, _State())
    assert any("did you mean" in s for s in ai["said"])


class _Semantic:
    def __init__(self, facts):
        self._facts = facts

    def facts(self):
        return self._facts


def _memory_state(n_facts=15):
    state = type("S", (), {})()
    facts = [{"predicate": "likes", "value": f"thing{i}", "last_used_at": i} for i in range(n_facts)]
    facts.insert(0, {"predicate": "interest", "value": "cricket", "last_used_at": -1})
    facts.append({"predicate": "name", "value": "Prem", "last_used_at": 99})
    state.semantic_memory = _Semantic(facts)
    state.conversation = ConversationContext()
    return state


def test_context_keeps_recent_facts_and_pulls_in_related_old_ones():
    ctx = llm.build_context(_memory_state(), query="did you watch the cricket match")
    assert "interest: cricket" in ctx["semantic_facts"]
    assert len(ctx["semantic_facts"]) <= llm._RECENT_FACTS + llm._RELEVANT_FACTS
    assert ctx["user_name"] == "Prem"
    assert "likes: thing0" not in ctx["semantic_facts"]


def test_small_talk_doesnt_drag_in_old_memories():
    ctx = llm.build_context(_memory_state(), query="lol")
    assert "interest: cricket" not in ctx["semantic_facts"]
    assert len(ctx["semantic_facts"]) == llm._RECENT_FACTS


def test_asking_what_she_knows_gets_everything():
    ctx = llm.build_context(_memory_state(), query="what do you know about me")
    assert "interest: cricket" in ctx["semantic_facts"] and len(ctx["semantic_facts"]) == 17


def test_relevance_uses_what_they_said_just_before():
    state = _memory_state()
    state.conversation.add_user("i watched cricket all weekend")
    ctx = llm.build_context(state, query="it was so good")
    assert "interest: cricket" in ctx["semantic_facts"]


def test_no_query_keeps_the_old_full_context():
    assert len(llm.build_context(_memory_state()).get("semantic_facts")) == 17


def test_history_is_bounded_by_size_and_keeps_the_newest_turn():
    conv = ConversationContext()
    for i in range(30):
        conv.add_user(f"question {i} " + "x" * 400)
        conv.add_assistant("answer " + "y" * 400)
    history = conv.build_history(max_chars=3000)
    assert sum(len(m["content"]) for m in history) <= 3000 + 500
    assert history[-1]["content"].startswith("answer")
    assert len(conv.build_history(max_chars=10)) == 1


def test_repeated_openers_are_flagged():
    history = [
        {"role": "assistant", "content": "Oh nice, that's great."},
        {"role": "user", "content": "yeah"},
        {"role": "assistant", "content": "[2 hours later] Oh wow, really?"},
        {"role": "assistant", "content": "I think so."},
        {"role": "assistant", "content": "I mean, sure."},
    ]
    assert llm.repeated_openers(history) == ["oh"]
    messages = llm.conversation_messages("hm", {}, history)
    assert "starting replies with 'oh'" in messages[0]["content"]


def test_answering_question_needs_a_recent_question():
    conv = ConversationContext()
    conv.add_user("hi")
    conv.add_spoken("Hey! Long day?")
    conv.add_user("kind of")
    assert conv.answering_question()
    assert not conv.answering_question(now=time.monotonic() + 600)
    conv.add_user("anyway")
    assert not conv.answering_question()


def test_stream_reply_queues_one_sentence_ahead_and_publishes_emotion_first(monkeypatch):
    order = []

    class _Event:
        def __init__(self, text):
            self.text = text

        def wait(self):
            order.append(("played", self.text))

    def perform(text, emotion=None, wait=True, **_k):
        order.append(("queued", text, emotion, wait))
        return _Event(text)

    state = _State()
    monkeypatch.setattr(tts, "perform", perform)
    monkeypatch.setattr(commands.llm, "build_context", lambda _s, **_k: {})
    monkeypatch.setattr(
        commands.llm, "stream_complete_with_history",
        lambda *_a, **_k: iter([("", "excited"), ("First sentence here.", None), ("Second one here.", None),
                                ("Third and last.", None)]),
    )
    assert commands._stream_ai_reply(state, "guess what", [])
    assert ("llm_emotion", {"emotion": "excited"}) in state.bus.events
    assert order == [
        ("queued", "First sentence here.", "excited", False),
        ("queued", "Second one here.", "excited", False),
        ("played", "First sentence here."),
        ("queued", "Third and last.", "excited", False),
        ("played", "Second one here."),
        ("played", "Third and last."),
    ]


class _FakeModel:
    def generate(self, **kwargs):
        time.sleep(0.05)
        return (np.zeros(240, dtype=np.float32),)


def test_tts_synthesizes_the_next_line_while_this_one_plays(monkeypatch):
    """With playback on its own thread, line 2 is generated during line 1's
    playback, and both say(wait=False) calls count as busy until played."""
    monkeypatch.setattr(tts, "_load_model", lambda: _FakeModel())
    monkeypatch.setattr(tts, "_load_or_bootstrap_voice", lambda _m: object())
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", True)
    monkeypatch.setattr(tts, "_worker_thread", None)
    monkeypatch.setattr(tts.voice_interrupt, "enabled", lambda: False)
    monkeypatch.setattr(tts, "_queue", queue.Queue())
    log = []
    playing = threading.Event()

    def play(_samples, _rate):
        log.append(("play_start", time.monotonic()))
        playing.set()

    def wait():
        time.sleep(0.2)
        log.append(("play_end", time.monotonic()))

    monkeypatch.setattr(tts._player, "play", play)
    monkeypatch.setattr(tts._player, "wait", wait)
    started = time.monotonic()
    first = tts.say("First line of the reply.", wait=False)
    second = tts.say("Second line of the reply.", wait=False)
    assert tts.is_busy()
    assert first.wait(5) and second.wait(5)
    assert not tts.is_busy()
    starts = [t for kind, t in log if kind == "play_start"]
    ends = [t for kind, t in log if kind == "play_end"]
    assert starts[1] - ends[0] < 0.04
    assert ends[1] - started < 2 * 0.2 + 2 * 0.05 + 0.05
    tts._worker_thread = None


def test_interrupt_drops_the_line_waiting_to_play(monkeypatch):
    monkeypatch.setattr(tts, "_load_model", lambda: _FakeModel())
    monkeypatch.setattr(tts, "_load_or_bootstrap_voice", lambda _m: object())
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", True)
    monkeypatch.setattr(tts, "_worker_thread", None)
    monkeypatch.setattr(tts.voice_interrupt, "enabled", lambda: False)
    monkeypatch.setattr(tts, "_queue", queue.Queue())
    played = []
    monkeypatch.setattr(tts._player, "play", lambda *_a: played.append(1))
    monkeypatch.setattr(tts._player, "wait", lambda: time.sleep(0.2))
    monkeypatch.setattr(tts._player, "stop", lambda: None)
    first = tts.say("First line of the reply.", wait=False)
    second = tts.say("Second line of the reply.", wait=False)
    deadline = time.monotonic() + 5
    while not played and time.monotonic() < deadline:
        time.sleep(0.01)
    tts.stop_speaking()
    assert first.wait(5) and second.wait(5)
    assert played == [1]
    assert not tts.is_busy()
    tts._worker_thread = None


def test_a_multi_turn_chat_keeps_continuity(monkeypatch):
    """Greeting -> venting -> a fragment -> answering her question -> a request.
    Real conversation store and real say() said-listener (no voice model);
    only the model is scripted. Each turn the model must see the whole
    exchange so far, once, in order -- and only the task reaches the
    planner."""
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(commands, "AI_TOOLS", True)
    monkeypatch.setattr(commands, "_apply_passive_memory", lambda *_a: None)
    monkeypatch.setattr(commands.history, "record", lambda *_a: None)
    monkeypatch.setattr(commands.llm, "build_context", lambda _s, **_k: {})
    state = _State()
    monkeypatch.setattr(tts, "_said_listeners", [lambda text, _m, _p: state.conversation.add_spoken(text)])

    replies = iter([
        [("", "happy"), ("Hey you! How's the day treating you?", None)],
        [("", "sad"), ("Oof, a deploy on a Friday is rough.", None), ("Did it at least go out?", None)],
        [("", "curious"), ("Wait, it broke twice? What happened the second time?", None)],
        [("", "content"), ("Okay good, glad it's sorted now.", None)],
    ])
    seen = []

    def stream(prompt, _ctx, history):
        seen.append((prompt, [m["content"] for m in history]))
        return iter(next(replies))

    planned = []

    def plan(_state, prompt, _history, browser=None):
        planned.append(prompt)
        tts.say("Found a couple of places near you.")
        return True

    monkeypatch.setattr(commands.llm, "stream_complete_with_history", stream)
    monkeypatch.setattr(commands, "_plan_with_tools", plan)

    for line in ["hey nikki", "ugh, had to deploy on a friday", "and it broke twice lol", "yeah",
                 "can you find me a good pizza place nearby"]:
        commands.handle(line, None, state)

    assert [p for p, _ in seen] == ["hey nikki", "ugh, had to deploy on a friday", "and it broke twice lol", "yeah"]
    assert planned == ["can you find me a good pizza place nearby"]
    assert seen[2][1][-3:] == [
        "ugh, had to deploy on a friday",
        "Oof, a deploy on a Friday is rough. Did it at least go out?",
        "and it broke twice lol",
    ]
    assert seen[3][1][-2:] == ["Wait, it broke twice? What happened the second time?", "yeah"]
    final = [m["content"] for m in state.conversation.build_history()]
    assert len(final) == 10 and len(set(final)) == 10
    assert ("llm_emotion", {"emotion": "nervous"}) in state.bus.events


@pytest.mark.parametrize("phrase", [
    "I don't have time tonight",
    "I remember it rained last week",
    "let's focus on our chat",
    "I love relaxing music",
])
def test_natural_chat_lines_not_hijacked_into_tool_planner(phrase):
    assert commands._wants_action(phrase) is False
    assert commands._is_conversation(phrase) is True


def test_plan_with_tools_applies_reply_guard_with_steps_and_preserves_emotion(monkeypatch):
    from types import SimpleNamespace
    from nikki.ai import planner

    state = _State()
    state.mood = "grateful"
    fake_result = SimpleNamespace(
        ok=True,
        steps=[SimpleNamespace(tool_name="set_reminder", ok=True)],
        final_speech="I saved the reminder! As an AI assistant, let me know if you need anything else.",
    )
    monkeypatch.setattr(commands, "AIPlanner", lambda st, browser=None: SimpleNamespace(plan_and_run=lambda *a, **k: fake_result))

    spoken = []
    monkeypatch.setattr(tts, "perform", lambda text, emotion=None, body=None, **kw: spoken.append((text, emotion)))

    assert commands._plan_with_tools(state, "remind me to stretch", []) is True
    assert len(spoken) == 1
    out_text, out_emotion = spoken[0]
    assert "As an AI assistant" not in out_text
    assert "let me know if you need anything else" not in out_text.lower()
    assert out_emotion == "grateful"
