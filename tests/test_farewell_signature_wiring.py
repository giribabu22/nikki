"""Regression test: nikki/ui/ui_menu.py's _quit_with_farewell (Character 2.0
Phase 9) now occasionally picks a signature goodbye line instead of always
_FAREWELL_LINES. Same "construct via __new__, no real Qt widgets" approach
as the other ui_*.py regression tests -- threading.Thread and
QTimer.singleShot are stubbed so nothing actually starts a background
thread or needs a running Qt event loop."""
from types import SimpleNamespace

from nikki.avatar import sprites
from nikki.ui import bubble as ui, ui_menu


def _bare_bubble():
    b = ui.Bubble.__new__(ui.Bubble)
    b._farewell_started = False
    b._forced_action = None
    b._forced_until = 0.0
    b.isVisible = lambda: True
    b._set_action = lambda *a, **k: None
    b.worker = SimpleNamespace(state=SimpleNamespace(personality=SimpleNamespace(traits=lambda: {})))
    return b


def _patch_common(monkeypatch):
    monkeypatch.setattr(sprites, "WAVE", [])
    monkeypatch.setattr(sprites, "BOW", [])
    spoken = []

    class _FakeThread:
        def __init__(self, target=None, args=(), daemon=None):
            self._target = target
            self._args = args

        def start(self):
            self._target(*self._args)

    monkeypatch.setattr(ui_menu, "threading", SimpleNamespace(Thread=_FakeThread))
    monkeypatch.setattr(ui_menu.tts, "say", lambda text: spoken.append(text))
    monkeypatch.setattr(ui_menu.QTimer, "singleShot", staticmethod(lambda *a, **k: None))
    return spoken


def test_farewell_uses_signature_line_when_roll_passes(monkeypatch):
    spoken = _patch_common(monkeypatch)
    monkeypatch.setattr("random.random", lambda: 0.0)  # always passes the signature-line chance roll
    b = _bare_bubble()
    b._quit_with_farewell()
    assert spoken
    from nikki.ai import character

    assert spoken[0] in character.NIKKI.signature_phrases["goodbye"]


def test_farewell_falls_back_to_farewell_lines_when_roll_fails(monkeypatch):
    spoken = _patch_common(monkeypatch)
    monkeypatch.setattr("random.random", lambda: 0.999)  # always fails the signature-line roll
    b = _bare_bubble()
    b._quit_with_farewell()
    assert spoken
    assert spoken[0] in ui_menu._FAREWELL_LINES


def test_farewell_second_call_is_a_noop(monkeypatch):
    spoken = _patch_common(monkeypatch)
    monkeypatch.setattr("random.random", lambda: 0.0)
    b = _bare_bubble()
    b._quit_with_farewell()
    b._quit_with_farewell()
    assert len(spoken) == 1
