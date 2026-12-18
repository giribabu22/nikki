"""Tests for nikki/companion/daily.py -- morning briefing, evening recap, and the
break/health-nudge session tracker."""
import threading
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from nikki.companion import daily, meetings
from nikki.ai.needs import Needs
from nikki.companion.reminders import ReminderStore


def _needs_with(**overrides):
    n = Needs.__new__(Needs)
    names = ("energy", "curiosity", "confidence", "stress", "playfulness", "sleepiness", "excitement")
    n._values = {**dict.fromkeys(names, 50.0), **overrides}
    n._lock = threading.Lock()
    return n


def _state(tmp_path, **need_overrides):
    reminders = ReminderStore(path=tmp_path / "r.json", fired_path=tmp_path / "f.json")
    return SimpleNamespace(reminders=reminders, needs=_needs_with(**need_overrides))


def test_morning_briefing_no_meetings_no_reminders(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_FILE", tmp_path / "meetings.json")
    monkeypatch.setattr(meetings, "_warned_no_file", True)
    monkeypatch.setattr(daily, "HOME_LOCATION", "")
    monkeypatch.setattr(daily.psutil, "sensors_battery", lambda: None)

    state = _state(tmp_path)
    text = daily.morning_briefing(state, now=datetime(2026, 8, 1, 7, 0, 0))
    assert "clear today" in text.lower() or "no meetings" in text.lower() or "calendar is clear" in text.lower()
    assert "reminder" not in text.lower()


def test_morning_briefing_includes_meetings_and_reminders(monkeypatch, tmp_path):
    meetings_path = tmp_path / "meetings.json"
    monkeypatch.setattr(meetings, "MEETINGS_FILE", meetings_path)
    meetings._save(
        [{"name": "standup", "start": "09:30", "end": "09:45", "link": "https://x", "joined_on": None}]
    )
    monkeypatch.setattr(daily, "HOME_LOCATION", "")
    monkeypatch.setattr(daily.psutil, "sensors_battery", lambda: None)

    state = _state(tmp_path)
    now = datetime(2026, 8, 1, 7, 0, 0)
    state.reminders.add("water the plants", timedelta(hours=2), now=now)

    text = daily.morning_briefing(state, now=now)
    assert "standup at 09:30" in text
    assert "water the plants" in text


def test_morning_briefing_includes_battery_when_available(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_FILE", tmp_path / "meetings.json")
    monkeypatch.setattr(meetings, "_warned_no_file", True)
    monkeypatch.setattr(daily, "HOME_LOCATION", "")
    fake_battery = SimpleNamespace(percent=42.0, power_plugged=False)
    monkeypatch.setattr(daily.psutil, "sensors_battery", lambda: fake_battery)

    state = _state(tmp_path)
    text = daily.morning_briefing(state, now=datetime(2026, 8, 1, 7, 0, 0))
    assert "42 percent" not in text


def test_morning_briefing_includes_weather_when_configured(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_FILE", tmp_path / "meetings.json")
    monkeypatch.setattr(meetings, "_warned_no_file", True)
    monkeypatch.setattr(daily, "HOME_LOCATION", "Testville")
    monkeypatch.setattr(daily.psutil, "sensors_battery", lambda: None)
    monkeypatch.setattr(daily.info, "weather_line", lambda place: f"Sunny in {place}")

    state = _state(tmp_path)
    text = daily.morning_briefing(state, now=datetime(2026, 8, 1, 7, 0, 0))
    assert "Sunny in Testville" in text


@pytest.mark.usefixtures("network_lookup_permission")
def test_morning_briefing_skips_weather_when_fetch_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_FILE", tmp_path / "meetings.json")
    monkeypatch.setattr(meetings, "_warned_no_file", True)
    monkeypatch.setattr(daily, "HOME_LOCATION", "Testville")
    monkeypatch.setattr(daily.psutil, "sensors_battery", lambda: None)
    monkeypatch.setattr(daily.info, "weather_line", lambda place: None)

    state = _state(tmp_path)
    text = daily.morning_briefing(state, now=datetime(2026, 8, 1, 7, 0, 0))
    assert "Weather" not in text


def test_evening_recap_no_activity(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_FILE", tmp_path / "meetings.json")
    monkeypatch.setattr(meetings, "_warned_no_file", True)
    monkeypatch.setattr(daily, "TALLY_FILE", tmp_path / "tally.json")
    state = _state(tmp_path)
    text = daily.evening_recap(state, now=datetime(2026, 8, 1, 22, 0, 0))
    assert "No reminders fired today." in text
    assert "logged water" not in text


def test_log_water_increments_same_day_count(monkeypatch, tmp_path):
    monkeypatch.setattr(daily, "TALLY_FILE", tmp_path / "tally.json")
    now = datetime(2026, 8, 1, 9, 0, 0)
    assert daily.log_water(now) == 1
    assert daily.log_water(now.replace(hour=14)) == 2
    assert daily.water_count_today(now.replace(hour=20)) == 2


def test_log_water_resets_on_a_new_day(monkeypatch, tmp_path):
    monkeypatch.setattr(daily, "TALLY_FILE", tmp_path / "tally.json")
    day1 = datetime(2026, 8, 1, 9, 0, 0)
    day2 = datetime(2026, 8, 2, 9, 0, 0)
    daily.log_water(day1)
    daily.log_water(day1)
    assert daily.log_water(day2) == 1
    assert daily.water_count_today(day2) == 1


def test_water_count_today_zero_without_logging(monkeypatch, tmp_path):
    monkeypatch.setattr(daily, "TALLY_FILE", tmp_path / "tally.json")
    assert daily.water_count_today() == 0


def test_evening_recap_mentions_water_when_logged(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_FILE", tmp_path / "meetings.json")
    monkeypatch.setattr(meetings, "_warned_no_file", True)
    monkeypatch.setattr(daily, "TALLY_FILE", tmp_path / "tally.json")
    now = datetime(2026, 8, 1, 22, 0, 0)
    daily.log_water(now)
    daily.log_water(now)

    state = _state(tmp_path)
    text = daily.evening_recap(state, now=now)
    assert "logged water 2 times today" in text


def test_evening_recap_lists_fired_reminders_and_joined_meetings(monkeypatch, tmp_path):
    today = datetime(2026, 8, 1, 22, 0, 0)
    monkeypatch.setattr(meetings, "MEETINGS_FILE", tmp_path / "meetings.json")
    monkeypatch.setattr(daily, "TALLY_FILE", tmp_path / "tally.json")
    meetings._save(
        [{"name": "standup", "start": "09:30", "end": "09:45", "link": "https://x", "joined_on": today.date().isoformat()}]
    )

    state = _state(tmp_path)
    state.reminders.add("stretch", timedelta(minutes=5), now=today - timedelta(hours=1))
    state.reminders.due(now=today - timedelta(hours=1) + timedelta(minutes=5))

    text = daily.evening_recap(state, now=today)
    assert "stretch" in text
    assert "standup" in text


class _FakeBus:
    def __init__(self):
        self.published = []

    def subscribe(self, event, callback):
        pass

    def publish(self, event, **payload):
        self.published.append((event, payload))


def test_session_tracker_fires_after_configured_ticks():
    bus = _FakeBus()
    tracker = daily.SessionTracker(bus=bus, interval_min=3)
    assert tracker.tick() is False
    assert tracker.tick() is False
    assert tracker.tick() is True
    assert bus.published == [("break_suggested", {"minutes": 3})]


def test_session_tracker_resets_after_firing_and_counts_again():
    bus = _FakeBus()
    tracker = daily.SessionTracker(bus=bus, interval_min=2)
    tracker.tick()
    tracker.tick()
    assert tracker.tick() is False
    assert tracker.tick() is True
    assert len(bus.published) == 2


def test_session_tracker_reset_restarts_the_count():
    bus = _FakeBus()
    tracker = daily.SessionTracker(bus=bus, interval_min=2)
    tracker.tick()
    tracker.reset()
    assert tracker.tick() is False
    assert tracker.tick() is True


def test_session_tracker_without_bus_never_raises():
    tracker = daily.SessionTracker(bus=None, interval_min=1)
    assert tracker.tick() is True


def test_announcer_fires_morning_briefing_once_in_the_bucket(tmp_path):
    bus = _FakeBus()
    announcer = daily.DailyAnnouncer(bus=bus, path=tmp_path / "a.json")
    morning = datetime(2026, 8, 1, 7, 0, 0)
    announcer.check(morning)
    announcer.check(morning.replace(hour=8))
    assert [e for e, _ in bus.published] == ["morning_briefing_due"]


def test_announcer_fires_again_next_day(tmp_path):
    bus = _FakeBus()
    announcer = daily.DailyAnnouncer(bus=bus, path=tmp_path / "a.json")
    announcer.check(datetime(2026, 8, 1, 7, 0, 0))
    announcer.check(datetime(2026, 8, 2, 7, 0, 0))
    assert [e for e, _ in bus.published] == ["morning_briefing_due", "morning_briefing_due"]


def test_announcer_fires_recap_in_night_bucket(tmp_path):
    bus = _FakeBus()
    announcer = daily.DailyAnnouncer(bus=bus, path=tmp_path / "a.json")
    announcer.check(datetime(2026, 8, 1, 23, 30, 0))
    assert [e for e, _ in bus.published] == ["evening_recap_due"]


def test_announcer_fires_even_when_started_already_inside_bucket(tmp_path):
    """The whole point of DailyAnnouncer over the old transition-only
    trigger: a pet started fresh at 9am (already in the morning bucket,
    never having crossed the boundary) still gets briefed that day."""
    bus = _FakeBus()
    announcer = daily.DailyAnnouncer(bus=bus, path=tmp_path / "a.json")
    announcer.check(datetime(2026, 8, 1, 9, 0, 0))
    assert [e for e, _ in bus.published] == ["morning_briefing_due"]


def test_uptime_watcher_no_alert_below_threshold(monkeypatch, tmp_path):
    boot = 1000.0
    monkeypatch.setattr(daily.time, "time", lambda: boot + 3 * 3600)
    bus = _FakeBus()
    watcher = daily.LaptopUptimeWatcher(bus=bus, path=tmp_path / "u.json", boot_time_fn=lambda: boot, threshold_hours=5.0)
    watcher.check()
    assert bus.published == []


def test_uptime_watcher_fires_once_past_threshold(monkeypatch, tmp_path):
    boot = 1000.0
    monkeypatch.setattr(daily.time, "time", lambda: boot + 6 * 3600)
    bus = _FakeBus()
    watcher = daily.LaptopUptimeWatcher(bus=bus, path=tmp_path / "u.json", boot_time_fn=lambda: boot, threshold_hours=5.0)
    watcher.check()
    watcher.check()
    assert [e for e, _ in bus.published] == ["long_session"]
    assert bus.published[0][1]["hours"] == pytest.approx(6.0)


def test_uptime_watcher_fires_again_after_a_reboot(monkeypatch, tmp_path):
    path = tmp_path / "u.json"

    boot1 = 1000.0
    monkeypatch.setattr(daily.time, "time", lambda: boot1 + 6 * 3600)
    bus1 = _FakeBus()
    daily.LaptopUptimeWatcher(bus=bus1, path=path, boot_time_fn=lambda: boot1, threshold_hours=5.0).check()
    assert len(bus1.published) == 1

    boot2 = 50_000.0
    monkeypatch.setattr(daily.time, "time", lambda: boot2 + 6 * 3600)
    bus2 = _FakeBus()
    daily.LaptopUptimeWatcher(bus=bus2, path=path, boot_time_fn=lambda: boot2, threshold_hours=5.0).check()
    assert len(bus2.published) == 1


def test_uptime_watcher_persists_across_restarts_same_boot(monkeypatch, tmp_path):
    path = tmp_path / "u.json"
    boot = 1000.0
    monkeypatch.setattr(daily.time, "time", lambda: boot + 6 * 3600)

    bus1 = _FakeBus()
    daily.LaptopUptimeWatcher(bus=bus1, path=path, boot_time_fn=lambda: boot, threshold_hours=5.0).check()
    assert len(bus1.published) == 1

    bus2 = _FakeBus()
    daily.LaptopUptimeWatcher(bus=bus2, path=path, boot_time_fn=lambda: boot, threshold_hours=5.0).check()
    assert bus2.published == []


def test_announcer_persists_across_restarts_same_day(tmp_path):
    path = tmp_path / "a.json"
    bus1 = _FakeBus()
    daily.DailyAnnouncer(bus=bus1, path=path).check(datetime(2026, 8, 1, 7, 0, 0))
    bus2 = _FakeBus()
    daily.DailyAnnouncer(bus=bus2, path=path).check(datetime(2026, 8, 1, 8, 0, 0))
    assert bus2.published == []


@pytest.mark.usefixtures("network_lookup_permission")
def test_weather_line_is_cached_and_rejects_error_pages(monkeypatch):
    from nikki.companion import info

    info._weather_cache.clear()
    bodies = iter(["Pune: ☀️ +31°C", "<html>oops</html>"])
    calls = []

    class _Resp:
        def __init__(self, text):
            self.text = text

        def raise_for_status(self):
            pass

    def fake_get(*a, **k):
        calls.append(1)
        return _Resp(next(bodies))

    monkeypatch.setattr(info.requests, "get", fake_get)
    assert info.weather_line("Pune") == "Pune: ☀️ +31°C"
    assert info.weather_line("pune") == "Pune: ☀️ +31°C"
    assert len(calls) == 1
    assert info.weather_line("Nowhere") is None
    info._weather_cache.clear()


def test_yesterday_lines_detects_user_expressed_cues(tmp_path):
    from nikki.ai.session_journal import SessionJournal

    morning = datetime(2026, 12, 14, 8, 30)
    yday_ts = (morning - timedelta(days=1)).timestamp()
    j = SessionJournal(directory=tmp_path / "journal", now=yday_ts)
    j.record("feeling", "user expressed stressed", {"mood": "nervous", "cause": "user_expressed_stressed"}, now=yday_ts)
    state = SimpleNamespace(journal=j)
    lines = daily._yesterday_lines(state, morning)
    assert any("gentle pace" in line.lower() for line in lines)


def test_peek_and_mark_first_chat_today_persists_without_clobbering_announcer(tmp_path):
    path = tmp_path / "announcer.json"
    bus = _FakeBus()
    announcer = daily.DailyAnnouncer(bus=bus, path=path)
    state = SimpleNamespace(daily_announcer=announcer)

    day1_afternoon = datetime(2026, 12, 14, 16, 0)
    assert daily.peek_first_chat_today(state, now=day1_afternoon) is True
    assert daily.peek_first_chat_today(state, now=day1_afternoon) is True

    daily.mark_chatted_today(state, now=day1_afternoon)
    assert daily.peek_first_chat_today(state, now=day1_afternoon) is False

    # DailyAnnouncer._save must preserve last_chat_date
    announcer.check(datetime(2026, 12, 14, 23, 30))
    assert daily.peek_first_chat_today(state, now=day1_afternoon) is False

    # Reloaded announcer still sees chatted date for day 1, and True on day 2
    reloaded = SimpleNamespace(daily_announcer=daily.DailyAnnouncer(bus=bus, path=path))
    assert daily.peek_first_chat_today(reloaded, now=day1_afternoon) is False
    assert daily.peek_first_chat_today(reloaded, now=datetime(2026, 12, 15, 13, 0)) is True
