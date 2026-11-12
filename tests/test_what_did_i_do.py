"""P2.7: "what did I do today" answered from activity segments."""
from datetime import date, datetime
from types import SimpleNamespace

from nikki.ai.session_journal import SessionJournal
from nikki.automation import commands
from nikki.interaction import tts
from nikki.mind import activity

T0 = 1_000_000.0


def _seg(app, start_min, end_min, project=None):
    return activity.ActivitySegment(T0 + start_min * 60, T0 + end_min * 60, app, project)


def test_describe_day_names_top_apps_and_project():
    segs = [_seg("vs code", 0, 25, "nikki"), _seg("chrome", 25, 40), _seg("vs code", 40, 60, "nikki")]
    text = activity.describe_day(segs)
    assert "in vs code, mostly on nikki" in text and "in chrome" in text
    assert "moved between apps" not in text  # only 2 switches


def test_describe_day_mentions_heavy_switching():
    apps = ["vs code", "chrome", "terminal", "chrome", "vs code"]
    segs = [_seg(a, i * 5, i * 5 + 5) for i, a in enumerate(apps)]
    assert "moved between apps 4 times" in activity.describe_day(segs)


def test_describe_day_empty():
    assert activity.describe_day([]) == ""


def _run(tmp_path, monkeypatch, entries):
    journal = SessionJournal(directory=tmp_path)
    midnight = datetime.combine(date.today(), datetime.min.time()).timestamp()
    for kind, data in entries:
        journal.record(kind, "x", data, now=midnight + 1)  # always today, whatever the clock says
    lines = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: lines.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    commands.handle("what did I do today", None, SimpleNamespace(muted=False, bus=None, journal=journal))
    return lines


def test_command_speaks_todays_segments(tmp_path, monkeypatch):
    lines = _run(tmp_path, monkeypatch, [("context", {"app": "vs code", "project": "nikki"})])
    assert "vs code" in lines[-1] and "nikki" in lines[-1]


def test_command_without_data_says_so(tmp_path, monkeypatch):
    lines = _run(tmp_path, monkeypatch, [])
    assert "haven't seen any app activity" in lines[-1]
