"""Cutting her off and asking her to go on: what an interruption left
unsaid is remembered for a few minutes, the model is told it was cut off,
and "go on" / "you were saying?" picks the point back up."""
import queue
import threading
import time

import pytest

from nikki.ai import llm
from nikki.automation import commands
from nikki.avatar import performance
from nikki.core.state import NikkiState
from nikki.interaction import tts


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    tts.forget_cut_off()
    monkeypatch.setattr(tts.sd, "stop", lambda: None)
    monkeypatch.setattr(tts, "current_performance", None)
    monkeypatch.setattr(tts, "playback_started_at", None)
    yield
    tts.forget_cut_off()
    tts.clear_interrupt()


def _playing(text: str) -> None:
    tts.current_performance = performance.build_performance(text, 3.0)
    tts.playback_started_at = time.monotonic()


def test_cutting_her_off_remembers_the_line_she_was_in():
    _playing("The trick with sourdough is patience.")
    tts.stop_speaking()
    assert tts.cut_off_lines() == ["The trick with sourdough is patience."]


def test_lines_dropped_after_the_cut_join_the_record(monkeypatch):
    _playing("First you feed the starter.")
    tts.stop_speaking()
    done = threading.Event()
    playback = queue.Queue()
    playback.put(("Then you wait a day.", [0.0], 1.0, None, None, None, None, done))
    threading.Thread(target=tts._play_loop, args=(playback, None), daemon=True).start()
    assert done.wait(5)
    assert tts.cut_off_lines() == ["First you feed the starter.", "Then you wait a day."]


def test_a_tap_when_she_is_silent_cuts_nothing(monkeypatch):
    monkeypatch.setattr(tts, "is_busy", lambda: False)
    tts.stop_speaking()
    assert tts.cut_off_lines() == []


def test_the_record_fades_after_a_few_minutes():
    _playing("Long story short.")
    tts.stop_speaking()
    lines, at = tts.cut_off_record()
    assert lines
    assert tts.cut_off_lines(now=at + tts.RESUME_WINDOW_S + 1) == []


def test_forgetting_an_old_record_keeps_a_newer_one():
    _playing("One.")
    tts.stop_speaking()
    _, first_at = tts.cut_off_record()
    _playing("Two.")
    tts.stop_speaking()
    tts.forget_cut_off(first_at - 1.0)
    assert tts.cut_off_lines() == ["Two."]


def test_the_model_is_told_it_was_cut_off():
    _playing("I think the bug is in the parser.")
    tts.stop_speaking()
    tts._note_dropped("It drops the last token.")
    ctx = llm.build_context(NikkiState(), query="wait which file")
    assert ctx["cut_off"] == ["I think the bug is in the parser.", "It drops the last token."]
    text = llm._format_context(ctx)
    assert "cut you off a moment ago while you were saying: 'I think the bug is in the parser.'" in text
    assert "hadn't said yet: 'It drops the last token.'" in text
    assert "go on" in llm._SYSTEM_PROMPT


def test_nothing_about_interruptions_when_nothing_was_cut():
    ctx = llm.build_context(NikkiState(), query="hello")
    assert ctx["cut_off"] == []
    assert "cut you off" not in llm._format_context(ctx)


@pytest.mark.parametrize("phrase", [
    "go on", "Go on.", "sorry, go ahead", "you were saying?", "okay continue nikki",
    "what were you saying", "keep going please", "finish your sentence",
])
def test_resume_phrases(phrase):
    assert commands._RESUME_RE.match(phrase.lower().strip())


@pytest.mark.parametrize("phrase", [
    "continue from yesterday", "go on youtube", "keep going to the gym", "should I go ahead with the merge",
])
def test_not_resume_phrases(phrase):
    assert not commands._RESUME_RE.match(phrase.lower().strip())


def test_go_on_without_the_model_says_what_was_left(monkeypatch):
    said = []
    monkeypatch.setattr(commands, "_say", lambda state, text, *a, **k: said.append(text))
    monkeypatch.setattr(llm, "available", lambda: False)
    _playing("The answer is forty two.")
    tts.stop_speaking()
    tts.clear_interrupt()
    commands.handle("sorry, go on", None, NikkiState())
    assert said == ["As I was saying: The answer is forty two."]
    assert tts.cut_off_lines() == []  # said once, not again on the next "go on"


def test_go_on_with_the_model_lets_it_continue(monkeypatch):
    calls = []

    def fake_reply(state, text, conv, tools=True):
        calls.append((text, tools, llm.build_context(state)["cut_off"]))
        return True

    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(commands, "_ai_reply", fake_reply)
    _playing("So the plan for tomorrow is.")
    tts.stop_speaking()
    tts.clear_interrupt()
    commands.handle("you were saying?", None, NikkiState())
    assert calls == [("you were saying?", False, ["So the plan for tomorrow is."])]
    assert tts.cut_off_lines() == []


def test_go_on_with_nothing_cut_off_is_handled_as_usual(monkeypatch):
    assert commands._resume_cut_off(NikkiState(), "go on", None) is False
