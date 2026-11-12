"""When Nikki re-checks who you are before honoring a tap. Live log: three
"I couldn't recognize your face / What's the passphrase?" rounds in one
evening, each after a tap from someone who had been at the desk all along
or had just signed back into Windows."""
import time

from nikki.ui import bubble as ui


def _worker(monkeypatch, last_auth_ago: float, away: bool):
    monkeypatch.setattr(ui, "AUTH_REQUIRED", True)
    w = ui.BrowserWorker.__new__(ui.BrowserWorker)
    w._last_auth_time = time.monotonic() - last_auth_ago
    w._away_since_auth = away
    return w


def test_no_recheck_while_you_never_left(monkeypatch):
    w = _worker(monkeypatch, last_auth_ago=3 * 3600, away=False)
    assert w._needs_reauth() is False


def test_recheck_after_going_idle_for_a_while(monkeypatch):
    w = _worker(monkeypatch, last_auth_ago=3 * 3600, away=False)
    w._on_auth_idle(idle=True)
    assert w._needs_reauth() is True


def test_windows_unlock_counts_as_verification(monkeypatch):
    w = _worker(monkeypatch, last_auth_ago=3 * 3600, away=False)
    w._on_auth_lock(locked=True)
    assert w._needs_reauth() is True
    w._on_auth_lock(locked=False)  # signed back into Windows
    assert w._needs_reauth() is False


def test_recent_check_still_holds_after_a_short_idle(monkeypatch):
    w = _worker(monkeypatch, last_auth_ago=60, away=True)
    assert w._needs_reauth() is False


def test_auth_off_never_rechecks(monkeypatch):
    w = _worker(monkeypatch, last_auth_ago=3 * 3600, away=True)
    monkeypatch.setattr(ui, "AUTH_REQUIRED", False)
    assert w._needs_reauth() is False
