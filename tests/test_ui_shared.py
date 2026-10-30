"""Tests for nikki/ui/ui_shared.py -- the small cross-mixin constants module.
_make_dot_icon (the one real Qt-drawing helper it defines) needs a live
QApplication, which this suite deliberately never constructs (see
test_ui_state_priority.py's docstring -- constructing one mid-suite has
caused the run to hang), so it isn't exercised directly here; callers that
use it already monkeypatch it out in their own tests."""
from PySide6.QtGui import QColor

from nikki.ui import ui_shared


def test_colors_has_an_entry_for_every_status():
    # Every Bubble.status value _apply_status can be given must have a tray
    # dot color -- a missing entry would KeyError at runtime.
    for status in ("idle", "listening", "thinking", "speaking", "reacting"):
        assert status in ui_shared._COLORS
        assert isinstance(ui_shared._COLORS[status], QColor)


def test_sprite_size_matches_sprites_frame_size():
    from nikki.avatar import sprites

    assert (ui_shared._SPRITE_W, ui_shared._SPRITE_H) == sprites.FRAME_SIZE


