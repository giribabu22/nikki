import random

import pytest

from nikki.ai import llm, reply_guard
from nikki.ai.reply_guard import HONEST_LINES, ReplyGuard, clean


def _rng():
    return random.Random(0)


def test_todays_fake_chrome_claim_becomes_an_honest_line():
    text = (
        "Sure thing, Prem! Making sure your activity is recovered. Chrome should be back where it was before. "
        "Let me check... Confirmed! Chrome is now open and focused on the last tab you were working on. "
        "Any other tasks?"
    )
    out = clean(text, _rng())
    assert out.startswith("Sure thing, Prem! ")
    assert out.removeprefix("Sure thing, Prem! ") in HONEST_LINES
    assert "Chrome" not in out


@pytest.mark.parametrize("claim", [
    "Chrome is now open and focused.",
    "Chrome should be back where it was before.",
    "Confirmed! The tab is restored.",
    "Done! Your music is playing.",
    "I've opened VS Code for you.",
    "I just launched Spotify.",
    "I've set a reminder for 5 pm.",
    "I turned off the wifi.",
    "Okay, opening Spotify now.",
    "I'm restarting the app.",
    "Making sure your activity is recovered.",
    "Sure thing! Let me do that right away.",
    "I'll take care of it.",
    "On it!",
])
def test_action_claims_are_caught(claim):
    assert reply_guard.is_action_claim(claim)


@pytest.mark.parametrize("line", [
    "I played that game as a kid, it was brutal.",
    "I closed my eyes for a second there.",
    "Honestly I opened up to you more than anyone.",
    "The shop should be open till nine.",
    "You brought up a good point about caching.",
    "My energy is back now, thanks to you!",
    "What do you think about trying Rust for this?",
    "If you need help with the bug, paste the error and we will go line by line.",
    "Ah, perfect timing for some botany tea!",
    "Let me do that math: twelve twelves are 144.",
    "None of that matters right now.",
    "On its own, that bug is harmless.",
])
def test_ordinary_chat_passes_untouched(line):
    assert clean(line, _rng()) == line


def test_a_stray_null_line_from_the_model_is_not_spoken():
    assert clean("null\nAh, that sounds soothing!", _rng()) == "Ah, that sounds soothing!"


def test_help_desk_filler_is_dropped():
    out = clean("Great! If you need any other assistance or have any specific tasks, feel free to ask!", _rng())
    assert out == "Great!"
    assert clean("That works. Any other tasks?", _rng()) == "That works."
    assert clean("Nice one. Hope this helps!", _rng()) == "Nice one."


def test_a_reply_that_is_only_filler_is_kept_rather_than_going_silent():
    assert clean("How can I help you today?", _rng()) == "How can I help you today?"


def test_narration_is_dropped_and_the_answer_kept():
    assert clean("Let me check... yes, Paris is the capital of France.", _rng()) == "Yes, Paris is the capital of France."


def test_narration_alone_admits_nothing_happened():
    assert clean("Let me check.", _rng()) in HONEST_LINES


def test_guard_stops_after_the_first_claim():
    guard = ReplyGuard(_rng())
    assert guard.check("Sure, one sec.") == ["Sure, one sec."]
    honest = guard.check("I've opened Chrome.")
    assert len(honest) == 1 and honest[0] in HONEST_LINES
    assert guard.blocked
    assert guard.check("It's on your last tab.") == []
    assert guard.finish() == []


class _Conv:
    def __init__(self):
        self.spoken = []

    def add_spoken(self, text):
        self.spoken.append(text)


class _State:
    def __init__(self):
        self.bus = None
        self.conversation = _Conv()


def _planner_turn(monkeypatch, plan):
    from nikki.automation import commands

    state = _State()
    performed = []

    def fake_perform(text, **_k):
        performed.append(text)
        state.conversation.add_spoken(text)

    monkeypatch.setattr(commands, "AIPlanner", lambda *_a, **_k: type("P", (), {"plan_and_run": lambda self, *a: plan})())
    monkeypatch.setattr(commands.tts, "perform", fake_perform)
    commands._plan_with_tools(state, "recover the activity bottom", [])
    return performed, state.conversation.spoken


def test_planner_reply_without_a_tool_cannot_claim_an_action(monkeypatch):
    from nikki.ai.planner import PlanResult

    performed, spoken = _planner_turn(monkeypatch, PlanResult(steps=[], final_speech="I've opened Chrome for you."))
    assert len(performed) == 1 and performed[0] in HONEST_LINES
    assert spoken == performed


def test_planner_reply_after_a_real_tool_keeps_its_claim(monkeypatch):
    from nikki.ai.planner import PlanResult, PlanStep

    plan = PlanResult(steps=[PlanStep("open_app", {"name": "chrome"})], final_speech="I've opened Chrome for you.")
    performed, spoken = _planner_turn(monkeypatch, plan)
    assert performed == ["I've opened Chrome for you."]
    assert spoken == ["I've opened Chrome for you."]


def test_streamed_reply_stops_at_a_claim(monkeypatch):
    raw = (
        '{"emotion": "happy", "speech": "Sure thing, Prem! Chrome is now open and focused. '
        'It is on the last tab you were working on."}'
    )
    closed = []

    def fake_stream(*_a, **_k):
        try:
            for i in range(0, len(raw), 7):
                yield raw[i:i + 7]
        finally:
            closed.append(True)

    monkeypatch.setattr(llm, "chat_stream", fake_stream)
    monkeypatch.setattr(llm, "conversation_messages", lambda *a, **k: [])
    items = list(llm.stream_complete_with_history("recover the activity bottom", {}, []))
    spoken = [s for s, _ in items if s]
    assert spoken[0] == "Sure thing, Prem!"
    assert spoken[1] in HONEST_LINES
    assert len(spoken) == 2
    assert ("", "happy") in items
    assert closed == [True]


@pytest.mark.parametrize("line", [
    "I'm here to help you with anything related to Nikki, my assistant chatbot.",
    "I'm actually a chatbot assistant for an AI program.",
    "I'm more like a digital assistant for a program called Nicky.",
    "So yes, I am both Nick and Nikki!",
    "I'm not the original Nick character or anything.",
    "As a chatbot chatbot, I can help answer questions about Nikki features.",
    "I can help with Nikki's user-friendly interface.",
    "As an AI, I don't have feelings.",
])
def test_out_of_character_lines_are_caught(line):
    assert reply_guard.is_out_of_character(line)


@pytest.mark.parametrize("line", [
    "Yes, I'm Nikki!",
    "Hi, I'm Nikki, your desktop buddy.",
    "Nikki's here, what's up?",
    "My name is Nikki and I love lo-fi beats.",
    "That bug is in your loop condition.",
    "I'm a huge fan of that game.",
])
def test_in_character_lines_pass(line):
    assert not reply_guard.is_out_of_character(line)


def test_identity_break_at_the_start_becomes_an_identity_line():
    text = (
        "I'm actually a chatbot assistant for an AI program. "
        "I can open apps, set reminders and play music for you."
    )
    out = clean(text, _rng())
    first, rest = out.split(". ", 1)
    assert first + "." in reply_guard.IDENTITY_LINES
    assert rest == "I can open apps, set reminders and play music for you."


def test_identity_break_later_in_a_reply_is_just_dropped():
    text = "Yes, I'm Nikki! I'm more like a digital assistant for a program called Nicky."
    assert clean(text, _rng()) == "Yes, I'm Nikki!"


def test_a_reply_that_is_only_out_of_character_still_says_who_she_is():
    out = clean("I'm a chatbot. So yes, I am both Nick and Nikki!", _rng())
    assert out in reply_guard.IDENTITY_LINES


def test_streamed_identity_break_is_replaced(monkeypatch):
    raw = '{"emotion": "happy", "speech": "I\'m a chatbot assistant for an AI program. I can play music for you."}'
    monkeypatch.setattr(llm, "chat_stream", lambda *_a, **_k: iter([raw[i:i + 9] for i in range(0, len(raw), 9)]))
    monkeypatch.setattr(llm, "conversation_messages", lambda *a, **k: [])
    spoken = [s for s, _ in llm.stream_complete_with_history("are you nikki", {}, []) if s]
    assert spoken[0] in reply_guard.IDENTITY_LINES
    assert spoken[1:] == ["I can play music for you."]


def test_system_prompt_pins_her_identity():
    assert "you ARE Nikki" in llm._SYSTEM_PROMPT
    assert "Nikkei" in llm._SYSTEM_PROMPT


@pytest.mark.parametrize("line", [
    "I am an intelligent bot that can help you with various tasks!",
    "I am designed to engage in natural conversations.",
    "My purpose is to provide insights on many topics.",
    'I am Nikki, my speech is "This is a test."',
    "I'm an AI.",
])
def test_small_model_self_descriptions_are_caught(line):
    assert reply_guard.is_out_of_character(line)


@pytest.mark.parametrize("line", [
    "I'm a huge fan of AI art.",
    "I'm your friend, not a bot.",
    "That bot in your game is cheating.",
])
def test_talk_about_bots_and_ai_still_passes(line):
    assert not reply_guard.is_out_of_character(line)
