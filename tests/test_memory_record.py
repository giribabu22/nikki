"""Tests for nikki/ai/memory_record.py -- Phase 6 (Character 2.0 plan) shared
memory-record safeguards."""
from nikki.ai.memory_record import MemoryRecord, is_stale


def test_defaults_are_reasonable():
    record = MemoryRecord(content="user likes pizza", source="voice")
    assert record.confidence == 1.0
    assert record.importance == 0.5
    assert record.created_at == record.last_used_at


def test_touch_updates_last_used_at_only():
    record = MemoryRecord(content="x", source="voice", created_at=100.0, last_used_at=100.0)
    record.touch(now=200.0)
    assert record.last_used_at == 200.0
    assert record.created_at == 100.0


def test_age_and_unused_s():
    record = MemoryRecord(content="x", source="voice", created_at=100.0, last_used_at=150.0)
    assert record.age_s(now=200.0) == 100.0
    assert record.unused_s(now=200.0) == 50.0


def test_age_and_unused_never_negative():
    record = MemoryRecord(content="x", source="voice", created_at=100.0, last_used_at=100.0)
    assert record.age_s(now=50.0) == 0.0
    assert record.unused_s(now=50.0) == 0.0


def test_to_dict_from_dict_round_trip():
    record = MemoryRecord(content="user likes pizza", source="voice", confidence=0.9, importance=0.7, created_at=10.0, last_used_at=20.0)
    restored = MemoryRecord.from_dict(record.to_dict())
    assert restored == record


def test_from_dict_tolerates_missing_fields():
    restored = MemoryRecord.from_dict({"content": "x"})
    assert restored.content == "x"
    assert restored.source == "unknown"


def test_is_stale_true_when_unused_long_enough_and_low_importance():
    record = MemoryRecord(content="x", source="voice", importance=0.3, last_used_at=0.0)
    assert is_stale(record, max_unused_s=100.0, now=200.0)


def test_is_stale_false_when_not_unused_long_enough():
    record = MemoryRecord(content="x", source="voice", importance=0.3, last_used_at=150.0)
    assert not is_stale(record, max_unused_s=100.0, now=200.0)


def test_is_stale_false_when_importance_clears_floor_regardless_of_age():
    record = MemoryRecord(content="x", source="voice", importance=0.9, last_used_at=0.0)
    assert not is_stale(record, max_unused_s=100.0, min_importance_to_keep=0.8, now=100_000.0)
