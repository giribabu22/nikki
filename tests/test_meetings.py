"""Tests for the daily-help read-only accessors added to nikki/companion/meetings.py:
today_agenda() and joined_today(). Both read data/meetings.json without
mutating it, unlike check_and_join_due()."""
from datetime import date, datetime

from nikki.companion import meetings


def _write(monkeypatch, tmp_path, entries):
    path = tmp_path / "meetings.json"
    monkeypatch.setattr(meetings, "MEETINGS_FILE", path)
    meetings._save(entries)
    return path


def test_today_agenda_lists_not_yet_ended_meetings_sorted(monkeypatch, tmp_path):
    _write(
        monkeypatch,
        tmp_path,
        [
            {"name": "standup", "start": "09:30", "end": "09:45", "link": "https://x", "joined_on": None},
            {"name": "1:1", "start": "14:00", "end": "14:30", "link": "https://x", "joined_on": None},
            {"name": "already ended", "start": "07:00", "end": "07:15", "link": "https://x", "joined_on": None},
        ],
    )
    now = datetime(2026, 8, 1, 10, 0, 0)
    agenda = meetings.today_agenda(now)
    assert [m["name"] for m in agenda] == ["1:1"]


def test_today_agenda_skips_invalid_entries(monkeypatch, tmp_path):
    _write(
        monkeypatch,
        tmp_path,
        [
            {"name": "no link", "start": "09:00", "end": "10:00"},
            {"name": "good", "start": "09:00", "end": "10:00", "link": "https://x"},
        ],
    )
    now = datetime(2026, 8, 1, 8, 0, 0)
    assert [m["name"] for m in meetings.today_agenda(now)] == ["good"]


def test_today_agenda_does_not_mutate_file(monkeypatch, tmp_path):
    path = _write(
        monkeypatch,
        tmp_path,
        [{"name": "standup", "start": "09:30", "end": "09:45", "link": "https://x", "joined_on": None}],
    )
    before = path.read_text(encoding="utf-8")
    meetings.today_agenda(datetime(2026, 8, 1, 8, 0, 0))
    assert path.read_text(encoding="utf-8") == before


def test_joined_today_lists_only_meetings_joined_today(monkeypatch, tmp_path):
    today = date(2026, 8, 1)
    _write(
        monkeypatch,
        tmp_path,
        [
            {"name": "joined today", "start": "09:00", "end": "09:15", "link": "https://x", "joined_on": today.isoformat()},
            {"name": "joined yesterday", "start": "09:00", "end": "09:15", "link": "https://x", "joined_on": "2020-01-01"},
            {"name": "never joined", "start": "09:00", "end": "09:15", "link": "https://x", "joined_on": None},
        ],
    )
    assert meetings.joined_today(today) == ["joined today"]


def test_joined_today_empty_without_meetings_file(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_FILE", tmp_path / "missing.json")
    monkeypatch.setattr(meetings, "_warned_no_file", True)  # skip the spoken hint
    assert meetings.joined_today() == []
