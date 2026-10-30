"""Tests for the "did you mean...?" fallback (commands.py): a near-miss on
a real command (mishear/typo) should name the closest known phrase instead
of silently falling through to the AI/canned-line path. Built on
HELP_SECTIONS so the suggestion dictionary can never drift from what the
Help window actually lists."""
from types import SimpleNamespace

from nikki.automation import commands


# -- _closest_command: pure matcher -----------------------------------------


def test_closest_command_catches_realistic_typos():
    assert commands._closest_command("play trivial") == "play trivia"
    assert commands._closest_command("play rock paper scisors") == "rock paper scissors"
    assert commands._closest_command("open youtub search") == "open youtube"


def test_closest_command_no_match_for_unrelated_sentences():
    # These are the exact phrases pinned in tests/test_llm.py's unmatched-
    # fallback regression tests -- the did-you-mean check must never fire
    # on them, or it would silently change their expected behavior.
    assert commands._closest_command("i'm feeling tired today") is None
    assert commands._closest_command("blah blah unknown") is None
    assert commands._closest_command("ask nikita about the weather") is None


# -- integration: handle() suggests instead of reaching the LLM -------------


def _state():
    return SimpleNamespace(
        muted=False,
        bus=None,
        level_meter=None,
        affection=SimpleNamespace(record=lambda *_a, **_k: None),
    )


def test_near_miss_speaks_a_suggestion_and_skips_the_llm(monkeypatch):
    # "play rock paper scisors" (misspelled) never satisfies the real
    # "rock paper scissors" branch's literal substring check, so it
    # genuinely falls through to the unmatched else -- unlike "play
    # trivial", which actually *matches* the "trivia" branch (contains it
    # as a substring) and starts the real game instead.
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_kw: said.append(text))
    llm_calls = []
    monkeypatch.setattr(commands.llm, "available", lambda: True)
    monkeypatch.setattr(
        commands.llm,
        "stream_complete_with_history",
        lambda *a, **k: llm_calls.append(a) or iter([("AI reply", None)]),
    )

    commands.handle("play rock paper scisors", None, _state())

    assert llm_calls == []
    assert said and "rock paper scissors" in said[0]
    assert "did you mean" in said[0].lower()


def test_unrelated_unmatched_phrase_still_reaches_the_llm(monkeypatch):
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_kw: said.append(text))
    llm_calls = []
    monkeypatch.setattr(commands.llm, "available", lambda: True)
    # The unmatched fallback streams its reply (commands._stream_ai_reply),
    # so this is the call that proves the phrase reached the LLM.
    monkeypatch.setattr(
        commands.llm,
        "stream_complete_with_history",
        lambda *a, **k: llm_calls.append(a) or iter([("AI reply", None)]),
    )

    commands.handle("I'm feeling tired today", None, _state())

    assert len(llm_calls) == 1
    assert said == ["AI reply"]
