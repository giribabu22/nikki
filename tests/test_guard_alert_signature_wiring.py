"""Regression test: nikki/ui/ui_reactions.py's _on_guard_alert (Character 2.0
Phase 9 gap-fill) now occasionally prefixes a signature "surprise" line
ahead of the actual guard-alert text, instead of always speaking the same
fixed sentence -- "surprise" previously had no call site since every other
surprise-shaped reaction (double_click/window_moved/quick_draw_hit/fell)
already has its own tested pool. The alert text itself must never be
dropped -- this is a security-relevant message, not idle flavor chatter.
Same "construct via __new__, no real Qt widgets" approach as
test_farewell_signature_wiring.py."""
from types import SimpleNamespace

from nikki.ai import character
from nikki.core import guard
from nikki.ui import bubble as ui, ui_reactions


def _bare_bubble():
    b = ui.Bubble.__new__(ui.Bubble)
    b._personality = SimpleNamespace(traits=lambda: {})
    return b


def _patch_common(monkeypatch):
    monkeypatch.setattr(guard, "log_alert", lambda: None)
    spoken = []

    class _FakeThread:
        def __init__(self, target=None, args=(), daemon=None):
            self._target = target
            self._args = args

        def start(self):
            self._target(*self._args)

    monkeypatch.setattr(ui_reactions, "threading", SimpleNamespace(Thread=_FakeThread))
    monkeypatch.setattr(ui_reactions.tts, "say", lambda text: spoken.append(text))
    return spoken


def test_guard_alert_prefixes_a_signature_line_when_roll_passes(monkeypatch):
    spoken = _patch_common(monkeypatch)
    monkeypatch.setattr("random.random", lambda: 0.0)  # always passes the signature-line chance roll
    b = _bare_bubble()
    b._on_guard_alert()
    assert len(spoken) == 1
    assert spoken[0].endswith("Guard alert -- someone's here!")  # the alert text always survives
    prefix = spoken[0].rsplit(" Guard alert", 1)[0]
    assert prefix in character.NIKKI.signature_phrases["surprise"]


def test_guard_alert_falls_back_to_the_plain_alert_when_roll_fails(monkeypatch):
    spoken = _patch_common(monkeypatch)
    monkeypatch.setattr("random.random", lambda: 0.999)  # always fails the signature-line roll
    b = _bare_bubble()
    b._on_guard_alert()
    assert spoken == ["Guard alert -- someone's here!"]


def test_guard_alert_still_logs(monkeypatch):
    _patch_common(monkeypatch)
    logged = []
    monkeypatch.setattr(guard, "log_alert", lambda: logged.append(True))
    b = _bare_bubble()
    b._on_guard_alert()
    assert logged == [True]
