"""Regression tests for two bugs found in the game_win/game_loss reactions
(nikki/ui/ui_reactions.py + nikki/avatar/reactions.py):

1. Both lines were routed through Bubble._say_ambient, which enforces a
   shared AMBIENT_SPEECH_GAP_S (2.5 min) minimum gap between ANY two
   "ambient" remarks. Playing two mini-games back to back -- easy to do
   while testing -- silently dropped the second game's celebrate/troll line
   with no visible sign anything happened. Fixed via a per-entry
   entry["ambient"] = False opt-out (see _execute_reaction).
2. The confetti overlay's fixed particle offsets placed pieces above y=0
   and outside x=[0, w] -- the Bubble widget is sized exactly to the sprite
   frame with no margin, so Qt silently clips anything drawn outside its
   own rect, and the confetti never actually rendered.

Bubble is a QWidget, but these are pure-logic checks on its methods/data --
constructed via __new__ (bypassing Qt's __init__/parenting) with just the
attributes _dispatch_reaction/_execute_reaction touch, same "don't
instantiate real Qt widgets in tests" constraint the rest of this suite
follows. Requires PySide6 + an offscreen-capable Qt platform plugin, same as
importing nikki.ui anywhere else in the suite already does."""
import time

from nikki.interaction import tts
from nikki.ui import bubble as ui


def _bare_bubble():
    from types import SimpleNamespace

    b = ui.Bubble.__new__(ui.Bubble)
    b.status = "thinking"
    b.mood = "content"
    b._personality = SimpleNamespace(traits=lambda: {})
    b._drag_offset = None
    b._action = "idle"  # real Bubble.__init__ always sets this; needed now that
    # sprites.CHEER is populated on the built-in skin too (nikki was
    # regenerated with rows 8-16), so _execute_reaction's celebrate branch
    # actually reaches the `self._action not in (...)` check below.
    b._is_wandering = False
    b._dancing_until = 0.0
    b._last_reaction = {}
    b._bounce_start = None
    b._celebrating_until = 0.0
    b._dying_until = 0.0
    b._last_ambient_speech_at = 0.0
    b.worker = SimpleNamespace(
        state=SimpleNamespace(muted=False),
        bus=SimpleNamespace(publish=lambda *a, **k: None),
    )
    return b


def test_game_win_then_game_loss_back_to_back_both_speak(monkeypatch):
    spoken = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: spoken.append(text))

    b = _bare_bubble()
    b._dispatch_reaction("game_win")
    b._dispatch_reaction("game_loss")  # immediately after -- well within AMBIENT_SPEECH_GAP_S
    time.sleep(0.05)  # both lines are spoken on a daemon thread

    assert len(spoken) == 2  # neither line should be swallowed by the ambient gate


def test_game_win_sets_bounce_and_celebrating(monkeypatch):
    monkeypatch.setattr(tts, "say", lambda *a, **k: None)
    b = _bare_bubble()
    b._dispatch_reaction("game_win")
    assert b._bounce_start is not None
    assert b._celebrating_until > time.monotonic()


def test_game_loss_sets_bounce_but_not_celebrating(monkeypatch):
    monkeypatch.setattr(tts, "say", lambda *a, **k: None)
    b = _bare_bubble()
    b._dispatch_reaction("game_loss")
    assert b._bounce_start is not None
    assert b._celebrating_until == 0.0


def test_confetti_pieces_stay_within_widget_bounds():
    # Regression for the clipping bug: every piece's starting position must
    # land inside [0, w] x [0, h] for a widget the exact size of a sprite
    # frame, or Qt clips it and it never renders.
    w = h = 64
    for dx_frac, start_dy_frac, _color in ui.Bubble._CONFETTI_PIECES:
        x = w * 0.5 + w * dx_frac
        y = h * start_dy_frac
        assert 0 <= x <= w, f"dx_frac={dx_frac} puts x={x} outside [0, {w}]"
        assert 0 <= y <= h, f"start_dy_frac={start_dy_frac} puts y={y} outside [0, {h}]"
