"""Tests for nikki/ai/relationship_memory.py -- Phase 5 (Character 2.0 plan)
relationship milestones."""
import json

import pytest
from PySide6.QtCore import QCoreApplication

from nikki.ai import relationship_memory
from nikki.core import debug_log
from nikki.core.bus import EventBus
from nikki.ai.relationship_memory import RelationshipMemory


@pytest.fixture
def memory(tmp_path):
    return RelationshipMemory(path=tmp_path / "relationship_milestones.json")


def test_mark_unknown_milestone_returns_false(memory):
    assert memory.mark("not_a_real_milestone") is False
    assert memory.all_reached() == {}


def test_mark_known_milestone_returns_true_once(memory):
    assert memory.mark("first_game", now=100.0) is True
    assert memory.reached("first_game") is True


def test_mark_is_idempotent(memory):
    assert memory.mark("first_game", now=100.0) is True
    assert memory.mark("first_game", now=200.0) is False


def test_mark_persists_across_instances(tmp_path):
    path = tmp_path / "relationship_milestones.json"
    a = RelationshipMemory(path=path)
    a.mark("first_win", now=100.0)
    b = RelationshipMemory(path=path)
    assert b.reached("first_win") is True


def test_note_conversation_marks_long_conversation_at_threshold(memory):
    for _ in range(4):
        assert memory.note_conversation() is False
    assert memory.note_conversation() is True
    assert memory.reached("first_long_conversation") is True


def test_milestone_line_known_and_unknown():
    assert relationship_memory.milestone_line("first_meeting")
    assert relationship_memory.milestone_line("nonexistent") is None


def test_every_milestone_has_a_line():
    for name in relationship_memory.MILESTONES:
        assert relationship_memory.milestone_line(name), name


def test_on_game_win_marks_both_first_game_and_first_win(memory):
    memory._on_game_win()
    assert memory.reached("first_game")
    assert memory.reached("first_win")


def test_on_game_loss_marks_only_first_game(memory):
    memory._on_game_loss()
    assert memory.reached("first_game")
    assert not memory.reached("first_win")


def test_mark_writes_readable_json(memory, tmp_path):
    memory.mark("first_compliment", now=123.0)
    data = json.loads((tmp_path / "relationship_milestones.json").read_text())
    assert data["first_compliment"] == 123.0


@pytest.fixture
def app():
    # Do not instantiate a non-GUI QCoreApplication here: it blocks QApplication
    # creation in later widget tests within the same pytest process, and
    # EventBus dispatches same-thread Qt signals without a QCoreApplication.
    return QCoreApplication.instance()


def test_subscribe_to_wires_tap_to_first_meeting(memory, app):
    bus = EventBus()
    memory.subscribe_to(bus)
    bus.publish("tap")
    assert memory.reached("first_meeting")


def test_subscribe_to_wires_game_win_to_first_win(memory, app):
    bus = EventBus()
    memory.subscribe_to(bus)
    bus.publish("game_win")
    assert memory.reached("first_win")


def test_subscribe_to_wires_praise_to_first_compliment(memory, app):
    bus = EventBus()
    memory.subscribe_to(bus)
    bus.publish("praise")
    assert memory.reached("first_compliment")


def test_subscribe_to_wires_habit_detected_to_first_shared_routine(memory, app):
    bus = EventBus()
    memory.subscribe_to(bus)
    bus.publish("habit_detected", event="app_focused", value="vs code", hour=9)
    assert memory.reached("first_shared_routine")


def test_mark_publishes_milestone_reached_on_bus(memory, app):
    bus = EventBus()
    memory.subscribe_to(bus)
    received = []
    bus.subscribe("milestone_reached", lambda **payload: received.append(payload))
    bus.publish("tap")
    assert received == [{"milestone": "first_meeting"}]


def test_forget_all_clears_reached_milestones(memory):
    memory.mark("first_game", now=100.0)
    memory.mark("first_win", now=100.0)
    removed = memory.forget_all()
    assert removed == 2
    assert memory.all_reached() == {}


def test_forget_all_empty_store(memory):
    assert memory.forget_all() == 0


def test_forget_all_resets_conversation_count(memory):
    for _ in range(3):
        memory.note_conversation()
    memory.forget_all()
    for _ in range(4):
        assert memory.note_conversation() is False
    assert memory.note_conversation() is True


def test_forget_all_lets_a_milestone_be_reached_again(memory):
    memory.mark("first_game", now=100.0)
    memory.forget_all()
    assert memory.mark("first_game", now=200.0) is True


def test_mark_logs_to_debug_log(memory):
    debug_log.recent.clear()
    memory.mark("first_win", now=1.0)
    entries = [e for e in debug_log.recent if e.get("action") == "milestone"]
    assert entries
    assert entries[-1]["milestone"] == "first_win"
