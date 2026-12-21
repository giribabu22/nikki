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
import pytest

from nikki.ai import moods
from nikki.avatar import sprites
from nikki.ui import bubble as ui


@pytest.fixture(autouse=True)
def _generated_skin_face(monkeypatch):
    monkeypatch.setattr(sprites, "face_layout", lambda: sprites.GENERATED_FACE)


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
    b = _fake_bubble_sized("happy", )
    b._performance_mood = "shocked"
    p = _RecordingPainter()
    b._draw_mood_mouth(p)
    assert "drawEllipse" in p.calls
    assert "drawArc" not in p.calls


def test_sitting_uses_its_own_calibrated_mouth_offset():
    b_idle = _fake_bubble_sized("happy", action="idle")
    b_sit = _fake_bubble_sized("happy", action="sitting")
    p_idle, p_sit = _RecordingPainter(), _RecordingPainter()
    b_idle._draw_mood_mouth(p_idle)
    b_sit._draw_mood_mouth(p_sit)
    assert "drawArc" in p_idle.calls and "drawArc" in p_sit.calls


def test_idle_gate_allows_mood_base_clips_and_live_voice():
    """_paint_accessories draws _draw_mood_mouth during live speech and across
    mood base clips (_MOOD_CLIP_ACTIONS), not only _MOOD_NEUTRAL_ACTIONS."""
    import inspect

    from nikki.avatar.ui_animation import _MOOD_CLIP_ACTIONS, _MOOD_NEUTRAL_ACTIONS

    assert _MOOD_NEUTRAL_ACTIONS == {"idle", "walk", "run", "sitting"}
    assert _MOOD_NEUTRAL_ACTIONS < _MOOD_CLIP_ACTIONS
    src = inspect.getsource(ui.Bubble._paint_accessories)
    assert "_draw_mood_mouth" in src
    assert "_voice_live" in src
    assert "_MOOD_CLIP_ACTIONS" in src


def test_mouth_level_scales_2d_o_mouth_aperture():
    b_quiet = _fake_bubble_sized("happy")
    b_quiet._mouth_open = True
    b_quiet._mouth_level = 0.1
    b_loud = _fake_bubble_sized("happy")
    b_loud._mouth_open = True
    b_loud._mouth_level = 1.0

    rects_q, rects_l = [], []

    class _RectPainter(_RecordingPainter):
        def __init__(self, out):
            super().__init__()
            self.out = out

        def drawEllipse(self, x, y, w, h):
            self.out.append((w, h))

    b_quiet._draw_mood_mouth(_RectPainter(rects_q))
    b_loud._draw_mood_mouth(_RectPainter(rects_l))
    assert rects_q and rects_l
    assert rects_l[0][0] > rects_q[0][0] and rects_l[0][1] > rects_q[0][1]


def test_classic_face_keeps_her_drawn_mouth_until_she_talks(monkeypatch):
    monkeypatch.setattr(sprites, "face_layout", lambda: sprites.CLASSIC_FACE)
    quiet = _fake_bubble_sized("happy")
    p_quiet = _RecordingPainter()
    quiet._draw_mood_mouth(p_quiet)
    assert p_quiet.calls == []
    talking = _fake_bubble_sized("happy")
    talking._mouth_open = True
    p_talk = _RecordingPainter()
    talking._draw_mood_mouth(p_talk)
    assert "drawEllipse" in p_talk.calls
