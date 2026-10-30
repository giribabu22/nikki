"""Tests for nikki/special_days.py -- birthday + fixed-date holiday awareness."""
import json
from datetime import date

from nikki.companion import special_days


def test_known_fixed_holidays():
    assert special_days.celebration_for(date(2026, 1, 1)) == "New Year's Day"
    assert special_days.celebration_for(date(2026, 12, 25)) == "Christmas Day"
    assert special_days.celebration_for(date(2026, 2, 14)) == "Valentine's Day"


def test_ordinary_day_is_none():
    assert special_days.celebration_for(date(2026, 3, 3)) is None


def test_easter_computed_dates():
    # Known Western Easter Sundays -- verifiable against any published calendar.
    assert special_days._easter(2024) == date(2024, 3, 31)
    assert special_days._easter(2025) == date(2025, 4, 20)
    assert special_days._easter(2026) == date(2026, 4, 5)


def test_easter_recognized_as_celebration():
    assert special_days.celebration_for(date(2026, 4, 5)) == "Easter"


def test_movable_feast_lookup():
    assert special_days.celebration_for(date(2026, 11, 8)) == "Diwali"


def test_movable_feast_outside_table_is_none():
    assert special_days.celebration_for(date(2040, 11, 8)) is None


def test_fixed_holiday_beats_movable_feast_when_both_land_same_day(monkeypatch):
    # Contrived: force a same-day collision to confirm the documented
    # precedence (fixed calendar wins) actually holds.
    monkeypatch.setattr(special_days, "HOLIDAYS", {(4, 5): "Some Fixed Holiday"})
    assert special_days.celebration_for(date(2026, 4, 5)) == "Some Fixed Holiday"


def test_birthday_takes_precedence(monkeypatch, tmp_path):
    monkeypatch.setattr(special_days, "BIRTHDAY_MMDD", "07-20")
    special_days.CELEBRATED_FILE = tmp_path / "celebrated.json"
    assert special_days.celebration_for(date(2026, 7, 20)) == "birthday"
    # Same-day holiday still loses to birthday:
    monkeypatch.setattr(special_days, "HOLIDAYS", {(7, 20): "Some Holiday"})
    assert special_days.celebration_for(date(2026, 7, 20)) == "birthday"


def test_celebrated_flag(tmp_path):
    special_days.CELEBRATED_FILE = tmp_path / "celebrated.json"
    today = date(2026, 8, 1)
    assert not special_days.was_celebrated(today)
    special_days.mark_celebrated(today)
    assert special_days.was_celebrated(today)
    assert not special_days.was_celebrated(date(2026, 8, 2))


def test_greet_if_special_says_once(monkeypatch, tmp_path):
    said = []
    monkeypatch.setattr(special_days, "CELEBRATED_FILE", tmp_path / "celebrated.json")
    monkeypatch.setattr(special_days.tts, "say", lambda text: said.append(text))
    monkeypatch.setattr(special_days, "HOLIDAYS", {(12, 25): "Christmas Day"})
    special_days.BIRTHDAY_MMDD = ""

    assert special_days.greet_if_special(date(2026, 12, 25)) is True
    assert len(said) == 1
    assert "Christmas" in said[0]
    # Second call same day says nothing (already celebrated):
    assert special_days.greet_if_special(date(2026, 12, 25)) is False
    assert len(said) == 1
