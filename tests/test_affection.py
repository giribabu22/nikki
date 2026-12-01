"""Tests for nikki/ai/affection.py -- persistent relationship memory."""
import json
from datetime import date

import pytest

from nikki.ai.affection import Affection, describe_score


@pytest.fixture
def affection(tmp_path):
    return Affection(path=tmp_path / "affection.json")


def test_defaults(affection):
    assert affection.score == 30.0
    assert affection.level == "acquaintance"  # 30 >= 20, < 40


def test_levels():
    a = Affection.__new__(Affection)  # skip file IO
    for score, level in [(0, "stranger"), (19, "stranger"), (20, "acquaintance"),
                         (39, "acquaintance"), (40, "friend"), (59, "friend"),
                         (60, "close friend"), (79, "close friend"), (80, "best friend"), (100, "best friend")]:
        a.score = float(score)
        assert a.level == level


def test_record_clamps_to_bounds(affection):
    affection.record("teased")  # -3
    assert affection.score == 27.0
    for _ in range(50):
        affection.record("praise")  # +5 each
    assert affection.score == 100.0


def test_persistence_round_trip(tmp_path):
    path = tmp_path / "affection.json"
    a = Affection(path=path)
    a.record("praise")
    saved_score = a.score
    b = Affection(path=path)
    assert b.score == saved_score


def test_corrupt_file_falls_back_to_defaults(tmp_path):
    path = tmp_path / "affection.json"
    path.write_text("{not json", encoding="utf-8")
    a = Affection(path=path)
    assert a.score == 30.0


def test_decay_if_ignored(affection):
    affection.score = 80.0
    from datetime import timedelta

    affection.last_seen = date.today() - timedelta(days=5)
    affection.decay_if_ignored(grace_days=3)
    assert affection.score == 78.0  # two ignored days applied


def test_decay_noop_within_grace(affection):
    affection.score = 80.0
    from datetime import timedelta

    affection.last_seen = date.today() - timedelta(days=2)
    affection.decay_if_ignored(grace_days=3)
    assert affection.score == 80.0


def test_greeting_returns_a_string(affection):
    assert isinstance(affection.greeting(), str)


def test_describe_score(affection):
    affection.score = 90.0
    assert "best friends" in describe_score(affection)


def test_json_has_expected_shape(tmp_path):
    path = tmp_path / "affection.json"
    Affection(path=path).record("tap")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) == {"score", "last_seen"}
