"""Tests for Phase 3 Track 2: read-only .ics calendar connection, to-do &
notes capture, and Day View ('Brief me' names today's real meetings; 'note
this down' shows up in a list)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from nikki.ai import planner
from nikki.automation import commands
from nikki.companion import calendar_ics, daily, meetings, notes
from nikki.core import config
from nikki.core.bus import EventBus
from nikki.core.orchestrator import CompanionOrchestrator
from nikki.core.state import NikkiState
from nikki.interaction import tts
from nikki.ui.ui_day_view import DayViewModel


@pytest.fixture(autouse=True)
def _isolate_notes_file(tmp_path, monkeypatch):
    monkeypatch.setattr(notes, "NOTES_FILE", tmp_path / "notes.json")


def _disable_tts(monkeypatch):
    spoken = []
    monkeypatch.setattr(tts, "_HAS_OMNIVOICE", False)
    monkeypatch.setattr(tts, "_OMNIVOICE_MISSING", "disabled for tests", raising=False)
    monkeypatch.setattr(tts, "_said_listeners", [])
    tts.clear_interrupt()
    orig_notify = tts._notify_said

    def fake_say(text, mood=None, traits=None, body=None, priority=None, intensity=None, **kw):
        if not text:
            return None
        tts.last_said = text
        spoken.append(text)
        orig_notify(text, mood, priority)
        return None

    monkeypatch.setattr(tts, "say", fake_say)
    monkeypatch.setattr(tts, "perform", lambda text, emotion=None, **kw: fake_say(text, mood=emotion, **kw))
    return spoken


# -- RFC 5545 .ics parser & read-only calendar feed --------------------------


def test_parse_ics_handles_unfolding_utc_all_day_rrule_and_cancelled():
    target = datetime(2026, 11, 12, 9, 0)
    local_tz = datetime.now().astimezone().tzinfo
    utc_start = datetime(2026, 11, 12, 14, 0, tzinfo=timezone.utc)
    expected_local_start = utc_start.astimezone(local_tz).strftime("%H:%M")

    ics = "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "BEGIN:VEVENT",
            "SUMMARY:Company\\, All",
            " -Hands",
            f"DTSTART;VALUE=DATE:{target.strftime('%Y%m%d')}",
            "END:VEVENT",
            "BEGIN:VEVENT",
            "SUMMARY:Design Review",
            f"DTSTART:{utc_start.strftime('%Y%m%dT%H%M%SZ')}",
            "DURATION:PT45M",
            "LOCATION:https://meet.google.com/abc-defg-hij",
            "END:VEVENT",
            "BEGIN:VEVENT",
            "SUMMARY:Cancelled Sync",
            f"DTSTART:{target.strftime('%Y%m%d')}T110000",
            f"DTEND:{target.strftime('%Y%m%d')}T113000",
            "STATUS:CANCELLED",
            "END:VEVENT",
            "BEGIN:VEVENT",
            "SUMMARY:Daily Standup",
            "DTSTART:20261110T093000",
            "DTEND:20261110T094500",
            "RRULE:FREQ=DAILY;COUNT=5",
            "END:VEVENT",
            "BEGIN:VEVENT",
            "SUMMARY:Excluded Standup",
            "DTSTART:20261110T080000",
            "DTEND:20261110T081500",
            "RRULE:FREQ=DAILY",
            f"EXDATE:{target.strftime('%Y%m%d')}T080000",
            "END:VEVENT",
            "END:VCALENDAR",
        ]
    )

    events = calendar_ics.parse_ics(ics, target_date=target.date(), local_tz=local_tz)
    names = [e["name"] for e in events]
    assert "Company, All-Hands" in names
    assert "Daily Standup" in names
    assert "Design Review" in names
    assert "Cancelled Sync" not in names
    assert "Excluded Standup" not in names

    design = next(e for e in events if e["name"] == "Design Review")
    assert design["start"] == expected_local_start
    assert design["link"] == "https://meet.google.com/abc-defg-hij"


def test_webcal_source_is_normalized_cached_and_read_only(monkeypatch):
    calendar_ics.clear_cache()
    calls = []
    today_tag = datetime.now().strftime("%Y%m%d")
    body = (
        f"BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Webcal Sync\n"
        f"DTSTART:{today_tag}T150000\nDTEND:{today_tag}T153000\n"
        f"END:VEVENT\nEND:VCALENDAR\n"
    )

    def fake_get(url, timeout=6):
        calls.append(url)
        return SimpleNamespace(text=body, raise_for_status=lambda: None)

    monkeypatch.setattr(calendar_ics.requests, "get", fake_get)
    monkeypatch.setattr(config, "CALENDAR_ICS_SOURCE", "webcal://example.com/team.ics")

    events = calendar_ics.all_today_events()
    assert calls == ["https://example.com/team.ics"]
    assert [e["name"] for e in events] == ["Webcal Sync"]

    # Second read uses cache.
    assert [e["name"] for e in calendar_ics.all_today_events()] == ["Webcal Sync"]
    assert len(calls) == 1


def test_brief_me_names_todays_real_calendar_meetings(tmp_path, monkeypatch):
    spoken = _disable_tts(monkeypatch)
    monkeypatch.setattr(daily, "_weather_line", lambda: None)
    now = datetime.now().replace(hour=8, minute=0, second=0, microsecond=0)
    today_tag = now.strftime("%Y%m%d")
    ics_path = tmp_path / "work.ics"
    ics_path.write_text(
        "\n".join(
            [
                "BEGIN:VCALENDAR",
                "BEGIN:VEVENT",
                "SUMMARY:Architecture Review",
                f"DTSTART:{today_tag}T100000",
                f"DTEND:{today_tag}T110000",
                "END:VEVENT",
                "BEGIN:VEVENT",
                "SUMMARY:1:1 with Maya",
                f"DTSTART:{today_tag}T143000",
                f"DTEND:{today_tag}T150000",
                "END:VEVENT",
                "END:VCALENDAR",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "CALENDAR_ICS_SOURCE", str(ics_path))
    monkeypatch.setattr(meetings, "MEETINGS_FILE", tmp_path / "empty_meetings.json")

    state = NikkiState()
    state.notes.add_todo("Send roadmap notes")
    monkeypatch.setattr(daily, "datetime", SimpleNamespace(now=lambda: now))
    monkeypatch.setattr(meetings, "datetime", SimpleNamespace(now=lambda: now, strptime=datetime.strptime))

    commands.handle("brief me", browser=None, state=state)
    assert spoken
    briefing = spoken[-1]
    assert "Architecture Review at 10:00" in briefing
    assert "1:1 with Maya at 14:30" in briefing
    assert "Send roadmap notes" in briefing
    assert "Architecture Review" in ics_path.read_text(encoding="utf-8")


# -- Notes & to-do capture + Day View visible list ---------------------------


def test_notes_parsers_and_store_round_trip(tmp_path):
    assert notes.parse_note_text("note this down: renew passport") == "renew passport"
    assert notes.parse_note_text("take a note that API rate limit is 60/min") == "API rate limit is 60/min"
    assert notes.parse_note_text("note this down") == ""
    assert notes.parse_todo_text("add buy coffee beans to my to-do list") == "buy coffee beans"
    assert notes.parse_todo_text("todo: write release notes") == "write release notes"
    assert notes.parse_complete_todo("mark buy coffee beans done") == "buy coffee beans"

    bus = EventBus()
    events = []
    bus.subscribe("notes_updated", lambda **p: events.append(p))
    store = notes.NotesStore(tmp_path / "store_notes.json")
    store.attach_bus(bus)

    n = store.add_note("Check DNS TTL before cutover")
    t = store.add_todo("Buy coffee beans")
    assert len(store.notes()) == 1
    assert len(store.pending_todos()) == 1

    done = store.complete_todo("coffee")
    assert done is not None and done["done"] is True
    assert store.pending_todos() == []

    reloaded = notes.NotesStore(tmp_path / "store_notes.json")
    assert [i["text"] for i in reloaded.notes()] == [n["text"]]
    assert [i["text"] for i in reloaded.list_items(kind="todo")] == [t["text"]]
    assert len(events) == 3


def test_note_this_down_shows_up_in_day_view_list(tmp_path, monkeypatch):
    spoken = _disable_tts(monkeypatch)
    bus = EventBus()
    opened = []
    bus.subscribe("open_day_view", lambda **_k: opened.append(True))

    state = NikkiState()
    state.bus = bus
    state.notes.attach_bus(bus)
    orch = CompanionOrchestrator(state=state, bus=bus)
    state.orchestrator = orch

    try:
        commands.handle("note this down buy almond milk on the way home", browser=None, state=state)
        commands.handle("add submit expense report to my to-do list", browser=None, state=state)
        commands.handle("show my notes", browser=None, state=state)

        assert opened == [True]
        snap = DayViewModel.build(state)
        assert [n["text"] for n in snap.notes] == ["buy almond milk on the way home"]
        assert [t["text"] for t in snap.todos] == ["submit expense report"]
        assert "buy almond milk" in spoken[-1].lower()
    finally:
        orch.close()


def test_bare_note_this_down_opens_thread_and_captures_next_reply(monkeypatch):
    spoken = _disable_tts(monkeypatch)
    state = NikkiState()
    commands.handle("note this down", browser=None, state=state)
    assert "what would you like me to note down" in spoken[-1].lower()

    commands.handle("call the dentist tomorrow morning", browser=None, state=state)
    assert [n["text"] for n in state.notes.notes()] == ["call the dentist tomorrow morning"]


def test_day_view_model_shows_what_she_noticed_and_dialog_renders(tmp_path, monkeypatch):
    now = datetime.now()
    today_tag = now.strftime("%Y%m%d")
    ics_path = tmp_path / "day.ics"
    ics_path.write_text(
        f"BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:Sprint Planning\nDTSTART:{today_tag}T233000\nDTEND:{today_tag}T235500\nEND:VEVENT\nEND:VCALENDAR\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "CALENDAR_ICS_SOURCE", str(ics_path))
    monkeypatch.setattr(meetings, "MEETINGS_FILE", tmp_path / "empty_meetings.json")

    state = NikkiState()
    state.notes.add_note("Refactor speech arbiter")
    state.notes.add_todo("Ship Phase 3")
    state.reminders.add("Stretch", timedelta(minutes=25))
    state.journal.record("action", "plan_today: calendar integration", {"intent": "plan_today", "detail": "calendar integration"})
    state.journal.record("context", "app_focused: VS Code", {"app": "VS Code"})
    state.episodic_memory.record("habit", "You usually start coding around 10am.", importance=0.4)

    snap = DayViewModel.build(state, now=now)
    assert any(m["name"] == "Sprint Planning" for m in snap.meetings)
    assert any(t["text"] == "Ship Phase 3" for t in snap.todos)
    assert any(n["text"] == "Refactor speech arbiter" for n in snap.notes)
    assert any(r["what"] == "Stretch" for r in snap.reminders)
    assert any("calendar integration" in line for line in snap.noticed)
    assert any("VS Code" in line for line in snap.noticed)


def test_planner_translates_add_note_and_add_todo_tools():
    p = planner.AIPlanner(NikkiState())
    assert p._map_tool_to_command("add_note", {"text": "pick up parcel"}) == "note this down pick up parcel"
    assert p._map_tool_to_command("add_todo", {"text": "review PR"}) == "add review PR to my to-do list"
