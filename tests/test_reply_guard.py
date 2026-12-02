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
