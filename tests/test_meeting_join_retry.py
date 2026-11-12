"""A failed Meet join is retried on later ticks (bounded), and only a
successful one is recorded as joined."""
from datetime import date

from nikki.companion import meetings
from nikki.interaction import tts


def _setup(monkeypatch, tmp_path, results):
    path = tmp_path / "meetings.json"
    monkeypatch.setattr(meetings, "MEETINGS_FILE", path)
    # A window covering the whole day, so the test never depends on the clock.
    meetings._save([{"name": "standup", "start": "00:00", "end": "23:59", "link": "https://x", "joined_on": None}])
    spoken, calls = [], []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: spoken.append(text))

    def fake_join(browser, link, *, report_failure=True):
        calls.append(report_failure)
        return results.pop(0)

    monkeypatch.setattr(meetings.web_actions, "join_meet", fake_join)
    return spoken, calls


def test_failed_join_is_retried_then_recorded_once_it_succeeds(monkeypatch, tmp_path):
    spoken, calls = _setup(monkeypatch, tmp_path, [False, True])
    assert meetings.check_and_join_due(object()) is None
    assert meetings._load()[0]["joined_on"] is None
    assert meetings.check_and_join_due(object()) == "standup"
    assert meetings._load()[0]["joined_on"] == date.today().isoformat()
    assert calls == [False, False]  # neither try was the last one: no failure line yet
    assert spoken.count("You have the standup meeting, joining now.") == 1  # announced once, not per retry


def test_gives_up_after_the_attempt_cap_and_says_so_on_the_last_try(monkeypatch, tmp_path):
    _, calls = _setup(monkeypatch, tmp_path, [False] * 10)
    for _ in range(meetings.MAX_JOIN_ATTEMPTS + 2):
        assert meetings.check_and_join_due(object()) is None
    assert len(calls) == meetings.MAX_JOIN_ATTEMPTS
    assert calls[-1] is True and not any(calls[:-1])


def test_a_stub_that_returns_nothing_still_counts_as_joined(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, [None])
    assert meetings.check_and_join_due(object()) == "standup"
