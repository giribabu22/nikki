"""Tests for nikki/ai/episodic_memory.py -- Phase 6 (Character 2.0 plan)
episodic memory (specific events)."""
import pytest
from PySide6.QtCore import QCoreApplication

from nikki.core.bus import EventBus
from nikki.ai.episodic_memory import EpisodicMemoryStore


@pytest.fixture
def store(tmp_path):
    return EpisodicMemoryStore(path=tmp_path / "episodic.json")


@pytest.fixture
def app():
    # Do not instantiate a non-GUI QCoreApplication here: it blocks QApplication
    # creation in later widget tests within the same pytest process, and
    # EventBus dispatches same-thread Qt signals without a QCoreApplication.
    return QCoreApplication.instance()


def test_record_appends_entry(store):
    store.record("game_win", "played a game and won")
    entries = store.entries_since(3600, now=store._episodes[0]["created_at"] + 1)
    assert len(entries) == 1
    assert entries[0]["kind"] == "game_win"


def test_entries_since_excludes_old_entries(store):
    store.record("game_win", "played a game and won", now=0.0)
    entries = store.entries_since(100.0, now=1000.0)
    assert entries == []


def test_entries_since_includes_recent_entries(store):
    store.record("game_win", "played a game and won", now=950.0)
    entries = store.entries_since(100.0, now=1000.0)
    assert len(entries) == 1


def test_recent_summary_empty_store(store):
    assert store.recent_summary(now=1000.0) == "Nothing notable happened recently."


def test_recent_summary_reports_wins_and_losses(store):
    store.record("game_win", "played a game and won", now=999.0)
    store.record("game_win", "played a game and won", now=999.0)
    store.record("game_loss", "played a game", now=999.0)
    summary = store.recent_summary(days=1.0, now=1000.0)
    assert "3 games" in summary
    assert "won 2" in summary
    assert "lost 1" in summary


def test_recent_summary_all_wins_no_losses(store):
    store.record("game_win", "played a game and won", now=999.0)
    summary = store.recent_summary(days=1.0, now=1000.0)
    assert "won every time" in summary


def test_recent_summary_includes_milestones(store):
    store.record("milestone", "reached a relationship milestone: first_win", now=999.0, importance=0.9)
    summary = store.recent_summary(days=1.0, now=1000.0)
    assert "first_win" in summary


def test_subscribe_to_wires_game_win(store, app):
    bus = EventBus()
    store.subscribe_to(bus)
    bus.publish("game_win")
    assert len(store._episodes) == 1
    assert store._episodes[0]["kind"] == "game_win"


def test_subscribe_to_wires_game_loss(store, app):
    bus = EventBus()
    store.subscribe_to(bus)
    bus.publish("game_loss")
    assert store._episodes[0]["kind"] == "game_loss"


def test_subscribe_to_wires_milestone_reached(store, app):
    bus = EventBus()
    store.subscribe_to(bus)
    bus.publish("milestone_reached", milestone="first_win")
    assert store._episodes[0]["kind"] == "milestone"
    assert "first_win" in store._episodes[0]["content"]


def test_subscribe_to_milestone_reached_none_is_ignored(store, app):
    bus = EventBus()
    store.subscribe_to(bus)
    bus.publish("milestone_reached", milestone=None)
    assert store._episodes == []


def test_game_episodes_name_the_game_when_the_event_does(store, app):
    bus = EventBus()
    store.subscribe_to(bus)
    bus.publish("game_win", game="trivia")
    bus.publish("game_loss", game="word guess")
    assert [e["content"] for e in store._episodes] == ["played trivia and won", "played word guess"]


def test_subscribe_to_wires_interview_ended(store, app):
    bus = EventBus()
    store.subscribe_to(bus)
    bus.publish("interview_ended", record={"topic": "dsa", "score": 62})
    assert store._episodes[0]["kind"] == "interview"
    assert store._episodes[0]["content"] == "you practiced a dsa interview and scored 62 out of 100"


def test_unscored_interview_still_recorded(store, app):
    bus = EventBus()
    store.subscribe_to(bus)
    bus.publish("interview_ended", record={"topic": "system design", "score": None})
    assert store._episodes[0]["content"] == "you practiced a system design interview"


def test_recent_summary_lists_interviews(store):
    store.record("game_win", "played trivia and won", now=900.0)
    store.record("interview", "you practiced a dsa interview and scored 62 out of 100", now=950.0)
    summary = store.recent_summary(now=1000.0)
    assert "you won every time" in summary
    assert "you practiced a dsa interview and scored 62 out of 100" in summary


def test_prune_old_removes_old_low_importance_entries(store):
    store.record("game_win", "played a game and won", importance=0.2, now=0.0)
    removed = store.prune_old(max_age_s=100.0, now=1_000_000.0)
    assert removed == 1
    assert store._episodes == []


def test_prune_old_keeps_high_importance_entries(store):
    store.record("milestone", "reached a relationship milestone: first_win", importance=0.9, now=0.0)
    removed = store.prune_old(max_age_s=100.0, now=1_000_000.0)
    assert removed == 0
    assert len(store._episodes) == 1


def test_forget_today_removes_only_todays_entries(store):
    from datetime import datetime, timedelta

    now = datetime(2026, 3, 5, 15, 0, 0).timestamp()
    yesterday = (datetime(2026, 3, 5, 15, 0, 0) - timedelta(days=1)).timestamp()
    store.record("game_win", "played a game and won", now=now)
    store.record("game_loss", "played a game", now=yesterday)
    removed = store.forget_today(now=now)
    assert removed == 1
    kinds = [e["kind"] for e in store._episodes]
    assert kinds == ["game_loss"]


def test_forget_today_empty_store(store):
    assert store.forget_today(now=1000.0) == 0


def test_forget_all_clears_every_episode(store):
    store.record("game_win", "played a game and won")
    store.record("milestone", "reached a relationship milestone: first_win", importance=0.9)
    removed = store.forget_all()
    assert removed == 2
    assert store._episodes == []


def test_forget_all_empty_store(store):
    assert store.forget_all() == 0


def test_persists_across_instances(tmp_path):
    path = tmp_path / "episodic.json"
    a = EpisodicMemoryStore(path=path)
    a.record("game_win", "played a game and won")
    b = EpisodicMemoryStore(path=path)
    assert len(b._episodes) == 1


def test_record_appends_a_single_line_without_rewriting_the_file(tmp_path):
    path = tmp_path / "episodic.json"
    store = EpisodicMemoryStore(path=path)
    store.record("game_win", "played a game and won")
    assert len(path.read_text(encoding="utf-8").strip().splitlines()) == 1
    store.record("game_loss", "played a game")
    assert len(path.read_text(encoding="utf-8").strip().splitlines()) == 2


def test_loads_a_legacy_json_array_file(tmp_path):
    import json

    path = tmp_path / "episodic.json"
    legacy = [{"kind": "game_win", "content": "played a game and won", "created_at": 100.0}]
    path.write_text(json.dumps(legacy), encoding="utf-8")
    store = EpisodicMemoryStore(path=path)
    assert len(store._episodes) == 1
    assert store._episodes[0]["kind"] == "game_win"


def test_recent_summary_includes_meetings_and_conversations(store):
    store.record("meeting", "sprint sync: ship on Friday", now=900.0)
    store.record("conversation", "refactor auth flow", now=950.0)
    summary = store.recent_summary(days=1.0, now=1000.0)
    assert "sprint sync: ship on Friday" in summary
    assert "refactor auth flow" in summary
