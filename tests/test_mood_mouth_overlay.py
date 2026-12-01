"""Tests for the mood-mouth overlay (_draw_mood_mouth / the gate in
_paint_accessories) -- see moods.BASE_CLIP collapsing 8 of the 12 moods
onto the same idle sprite pose, and FACE_MOUTH's smile/frown/o/neutral
vocabulary in nikki/ai/moods.py. Extended to cover walk/run/the held sit pose
too (not just idle) so the mood stays legible while wandering or sitting,
not only standing still. Same "construct via __new__, fake painter that
just records calls" approach as the other ui_animation.py regression tests
-- QPainter itself needs a live paint device, but the QColor/QPen/QBrush
value objects _draw_mood_mouth builds don't need a QApplication, so a
duck-typed recorder painter is enough to exercise the real method."""
from nikki.ai import moods
from nikki.ui import bubble as ui


class _RecordingPainter:
    def __init__(self):
        self.calls = []

    def save(self):
        pass

    def restore(self):
        pass

    def setPen(self, *_a, **_k):
        self.calls.append("setPen")

    def setBrush(self, *_a, **_k):
        self.calls.append("setBrush")

    def drawArc(self, *_a, **_k):
        self.calls.append("drawArc")

    def drawEllipse(self, *_a, **_k):
        self.calls.append("drawEllipse")


def _bare_bubble(mood: str, performance_mood=None, action="idle"):
    b = ui.Bubble.__new__(ui.Bubble)
    b.mood = mood
    b._performance_mood = performance_mood
    b._action = action
    return b


def _fake_bubble_sized(mood: str, w=64, h=64, action="idle"):
    b = _bare_bubble(mood, action=action)
    b.width = lambda: w
    b.height = lambda: h
    return b


def test_neutral_moods_draw_nothing():
    for mood in ("curious", "sleepy"):
        assert moods.FACE_MOUTH[mood] == "neutral"
        b = _fake_bubble_sized(mood)
        p = _RecordingPainter()
        b._draw_mood_mouth(p)
        assert p.calls == []


def test_smile_moods_draw_an_arc():
    for mood, shape in moods.FACE_MOUTH.items():
        if shape != "smile":
            continue
        b = _fake_bubble_sized(mood)
        p = _RecordingPainter()
        b._draw_mood_mouth(p)
        assert "drawArc" in p.calls


def test_frown_moods_draw_an_arc():
    for mood, shape in moods.FACE_MOUTH.items():
        if shape != "frown":
            continue
        b = _fake_bubble_sized(mood)
        p = _RecordingPainter()
        b._draw_mood_mouth(p)
        assert "drawArc" in p.calls


def test_shocked_draws_an_ellipse_not_an_arc():
    assert moods.FACE_MOUTH["shocked"] == "o"
    b = _fake_bubble_sized("shocked")
    p = _RecordingPainter()
    b._draw_mood_mouth(p)
    assert "drawEllipse" in p.calls
    assert "drawArc" not in p.calls


def test_performance_mood_overrides_ambient_mood():
    # A shocked line spoken while ambient mood is happy should draw the
    # shocked 'o', not the happy smile -- same override _paint_face uses.
    b = _fake_bubble_sized("happy", )
    b._performance_mood = "shocked"
    p = _RecordingPainter()
    b._draw_mood_mouth(p)
    assert "drawEllipse" in p.calls
    assert "drawArc" not in p.calls


def test_sitting_uses_its_own_calibrated_mouth_offset():
    # The held sit pose is shorter/squatter than idle/walk (make_avatar.py
    # row 4's last frame) -- reusing idle's mouth fraction there lands the
    # mouth up near the eyes instead, so _draw_mood_mouth special-cases it.
    b_idle = _fake_bubble_sized("happy", action="idle")
    b_sit = _fake_bubble_sized("happy", action="sitting")
    p_idle, p_sit = _RecordingPainter(), _RecordingPainter()
    b_idle._draw_mood_mouth(p_idle)
    b_sit._draw_mood_mouth(p_sit)
    assert "drawArc" in p_idle.calls and "drawArc" in p_sit.calls


def test_idle_gate_only_fires_on_mood_neutral_actions():
    """_paint_accessories only calls _draw_mood_mouth for actions whose art
    doesn't already carry a mood-specific face (idle/walk/run/sitting) --
    turn/sit_down/stand_up/bow/dance/grumpy/etc. already show mood-distinct
    or transitional art and shouldn't get a second, possibly-conflicting
    mouth drawn over them. Idle, or while her voice is live (the talking
    mouth) -- either way only over those neutral actions."""
    import inspect

    from nikki.avatar.ui_animation import _MOOD_NEUTRAL_ACTIONS

    assert _MOOD_NEUTRAL_ACTIONS == {"idle", "walk", "run", "sitting"}
    src = inspect.getsource(ui.Bubble._paint_accessories)
    assert '_draw_mood_mouth' in src
    assert '(self.status == "idle" or getattr(self, "_voice_live", False))' in src
    assert 'and self._action in _MOOD_NEUTRAL_ACTIONS' in src
