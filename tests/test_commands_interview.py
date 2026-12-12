"""Tests for the Interview Buddy voice intents wired into commands.py:
"practice my weak topic" and "revise my last interview" -- the two new
dispatch branches, driven the same way as test_commands_help.py drives the
did-you-mean fallback (real commands.handle(), stubbed tts/stt/history).

Each store is backed by a real tmp_path file (not a dummy/None path) since
handle() exercises the real run_interview() -> add_session() -> atomic-save
path, not just the store's in-memory pure logic."""
import threading
from types import SimpleNamespace

from nikki.automation import commands
from nikki.companion import interview


def _state(tmp_path, seed_sessions=None):
    store = interview.InterviewStore(tmp_path / "interviews.json")
    if seed_sessions:
        store._sessions = seed_sessions
    return SimpleNamespace(
        muted=False, bus=None, level_meter=None, interviews=store,
        interview_extend_event=threading.Event(),
    )


def _wire(monkeypatch):
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    said = []
    monkeypatch.setattr(commands.tts, "say", lambda text, **_kw: said.append(text))
    monkeypatch.setattr(commands.stt, "listen", lambda *a, **k: None)
    monkeypatch.setattr(commands.llm, "available", lambda: False)
    return said


def test_practice_weak_topic_with_no_history_defaults_to_general(tmp_path, monkeypatch):
    said = _wire(monkeypatch)
    state = _state(tmp_path)

    commands.handle("practice my weak topic", None, state)

    assert any("don't have any interview history" in s for s in said)
    assert len(state.interviews.sessions()) == 1
    assert state.interviews.sessions()[0]["topic"] == "general"


def test_practice_weak_topic_picks_lowest_average(tmp_path, monkeypatch):
    said = _wire(monkeypatch)
    state = _state(tmp_path, seed_sessions=[
        {"topic": "python", "score": 90, "scored_by": "llm"},
        {"topic": "react", "score": 30, "scored_by": "llm"},
    ])

    commands.handle("practice my weak topic", None, state)

    assert not any("don't have any interview history" in s for s in said)
    new_sessions = state.interviews.sessions()[2:]
    assert len(new_sessions) == 1
    assert new_sessions[0]["topic"] == "react"


def test_revise_last_interview_no_history(tmp_path, monkeypatch):
    said = _wire(monkeypatch)
    state = _state(tmp_path)

    commands.handle("revise my last interview", None, state)

    assert any("don't have a previous interview" in s for s in said)
    assert state.interviews.sessions() == []


def test_revise_last_interview_replays_last_config(tmp_path, monkeypatch):
    said = _wire(monkeypatch)
    state = _state(tmp_path, seed_sessions=[
        {"topic": "aws", "level": "lead", "type": "system design", "score": 60},
    ])

    commands.handle("revise my last interview", None, state)

    new_sessions = state.interviews.sessions()[1:]
    assert len(new_sessions) == 1
    record = new_sessions[0]
    assert record["topic"] == "aws"
    assert record["level"] == "lead"
    assert record["duration_min"] == 5


def test_interview_listen_uses_longer_timeout_and_pause_threshold(tmp_path, monkeypatch):
    _wire(monkeypatch)
    state = _state(tmp_path)
    captured = {}

    def fake_listen(**kwargs):
        captured.update(kwargs)
        return "an answer"

    monkeypatch.setattr(commands.stt, "listen", fake_listen)

    result = commands._interview_listen(state)()

    assert result == "an answer"
    assert captured["phrase_time_limit"] == 120
    assert captured["timeout"] == 25
    assert captured["pause_threshold"] == 3.2


def test_interview_extend_check_is_check_and_clear(tmp_path):
    state = _state(tmp_path)
    check = commands._interview_extend_check(state)

    assert check() is False

    state.interview_extend_event.set()
    assert check() is True
    assert check() is False


def test_interview_extend_check_clears_a_stale_event_on_construction(tmp_path):
    state = _state(tmp_path)
    state.interview_extend_event.set()

    check = commands._interview_extend_check(state)

    assert check() is False


def test_typed_answer_replaces_listening(monkeypatch):
    import queue

    heard = []
    monkeypatch.setattr(commands.stt, "listen", lambda *a, **k: heard.append(1) or "spoken")
    state = SimpleNamespace(bus=None, level_meter=None, interview_typed_answers=queue.SimpleQueue())
    listen = commands._interview_listen(state)

    state.interview_typed_answers.put("my typed answer")
    assert listen() == "my typed answer"
    assert heard == []  # typed before the mic opened: no listen at all
    assert listen() == "spoken"


def test_interview_hooks_clear_stale_presses_and_typing():
    import queue

    state = SimpleNamespace(
        bus=None, interview_extend_event=threading.Event(), interview_stop_event=threading.Event(),
        interview_repeat_event=threading.Event(), interview_done_event=threading.Event(),
        interview_skip_event=threading.Event(), interview_hint_event=threading.Event(),
        interview_pause_event=threading.Event(), interview_typed_answers=queue.SimpleQueue(),
    )
    state.interview_skip_event.set()
    state.interview_typed_answers.put("left over")
    hooks = commands.interview_hooks(state)
    assert hooks["skip_check_fn"]() is False
    assert commands._take_typed_answer(state) is None
    state.interview_hint_event.set()
    assert hooks["hint_check_fn"]() is True and hooks["hint_check_fn"]() is False
