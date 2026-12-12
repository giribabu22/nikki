"""She notices you smiling (FaceMesh landmarks the camera loop already has)
and brightens back: learns your neutral face first, needs the smile held a
moment, ignores talking, and doesn't react again for a couple of minutes."""
from types import SimpleNamespace

import pytest

from nikki.ai import character_brain, emotion_rules
from nikki.core import state_machine
from nikki.perception import face_expression as fe

FPS = 30


def _face(smile: float = 0.0, mouth_open: float = 0.0, scale: float = 1.0, shift: float = 0.0):
    """478 landmarks with the points the tracker reads. `smile` 0-1 widens
    the mouth and lifts its corners; `mouth_open` drops the lower lip (and,
    like a real mouth, the upper lip a touch); `scale`/`shift` move the face."""
    points = [SimpleNamespace(x=0.5, y=0.5) for _ in range(478)]

    def put(i, x, y):
        points[i] = SimpleNamespace(x=shift + 0.5 + (x - 0.5) * scale, y=0.5 + (y - 0.5) * scale)

    put(fe.EYE_LEFT_OUTER, 0.40, 0.40)
    put(fe.EYE_RIGHT_OUTER, 0.60, 0.40)
    half_width = 0.08 + 0.015 * smile
    corner_y = 0.60 - 0.007 * smile
    put(fe.MOUTH_LEFT, 0.5 - half_width, corner_y)
    put(fe.MOUTH_RIGHT, 0.5 + half_width, corner_y)
    put(fe.UPPER_LIP, 0.5, 0.60 - 0.01 * mouth_open)
    put(14, 0.5, 0.60 + 0.05 * mouth_open)
    return points


def _run(tracker, frames, start=0.0):
    """frames: list of landmark lists; returns [(time, events)] with events."""
    out = []
    for i, face in enumerate(frames):
        now = start + i / FPS
        events = tracker.update(face, now)
        if events:
            out.append((round(now, 2), events))
    return out


def _seconds(face, s):
    return [face] * int(s * FPS)


def _learned():
    tracker = fe.ExpressionTracker()
    _run(tracker, _seconds(_face(), 2.0))
    return tracker


def test_a_held_smile_is_noticed_once():
    tracker = _learned()
    events = _run(tracker, _seconds(_face(smile=1.0), 3.0), start=2.0)
    assert len(events) == 1 and events[0][1] == ["user_smiled"]
    assert events[0][0] - 2.0 == pytest.approx(fe.SMILE_HOLD_S, abs=0.05)


def test_a_flicker_is_not_a_smile():
    tracker = _learned()
    frames = _seconds(_face(smile=1.0), 0.3) + _seconds(_face(), 1.0)
    assert _run(tracker, frames, start=2.0) == []


def test_talking_is_not_smiling():
    tracker = _learned()
    talking = [_face(mouth_open=(i % 6) / 5) for i in range(int(4 * FPS))]
    assert _run(tracker, talking, start=2.0) == []


def test_nothing_counts_before_she_knows_your_face():
    tracker = fe.ExpressionTracker()
    assert _run(tracker, _seconds(_face(smile=1.0), 1.0)) == []


def test_she_does_not_keep_reacting():
    tracker = _learned()
    smile_relax = _seconds(_face(smile=1.0), 1.5) + _seconds(_face(), 2.0)
    first = _run(tracker, smile_relax * 3, start=2.0)
    assert len(first) == 1
    later = 2.0 + fe.SMILE_COOLDOWN_S + 5
    assert _run(tracker, _seconds(_face(smile=1.0), 1.5), start=later)


def test_sitting_closer_or_further_does_not_matter():
    near, far = fe.mouth_shape(_face(scale=1.3)), fe.mouth_shape(_face(scale=0.6, shift=0.1))
    assert near.width == pytest.approx(far.width) and near.lift == pytest.approx(far.lift)


def test_a_broken_landmark_list_is_ignored():
    tracker = _learned()
    assert tracker.update([], 10.0) == []
    assert tracker.update(None, 10.1) == []


def test_her_smile_back():
    rule = emotion_rules.rule_for("user_smiled")
    assert rule is not None and rule.reaction == "happy"
    signals = character_brain.EmotionSignals(
        cause="user_smiled", mood="happy", intensity=0.55, current_tier=state_machine.AMBIENT,
        affection_level="friend", now=100.0, last_gesture_at={},
    )
    decision = character_brain.decide_emotional_response(signals)
    assert decision is not None and decision.animation_hint in ("look_at_user", "hop")


def _full_face(smile: float = 0.0, sad: float = 0.0, eye_open: float = 0.35, mouth_open: float = 0.0):
    """478 landmarks including eye vertical spans + lower lip for sad/tired tests."""
    points = _face(smile=smile - 0.8 * sad, mouth_open=mouth_open)
    if sad > 0:
        corner_y = 0.60 + 0.012 * sad
        points[fe.MOUTH_LEFT] = SimpleNamespace(x=0.42, y=corner_y)
        points[fe.MOUTH_RIGHT] = SimpleNamespace(x=0.58, y=corner_y)
        points[fe.UPPER_LIP] = SimpleNamespace(x=0.5, y=0.59)
    half_h = 0.04 * eye_open
    points[fe.EYE_LEFT_OUTER] = SimpleNamespace(x=0.36, y=0.40)
    points[fe.LEFT_EYE_INNER] = SimpleNamespace(x=0.44, y=0.40)
    points[fe.LEFT_EYE_TOP] = SimpleNamespace(x=0.40, y=0.40 - half_h)
    points[fe.LEFT_EYE_BOTTOM] = SimpleNamespace(x=0.40, y=0.40 + half_h)
    points[fe.EYE_RIGHT_OUTER] = SimpleNamespace(x=0.56, y=0.40)
    points[fe.RIGHT_EYE_INNER] = SimpleNamespace(x=0.64, y=0.40)
    points[fe.RIGHT_EYE_TOP] = SimpleNamespace(x=0.60, y=0.40 - half_h)
    points[fe.RIGHT_EYE_BOTTOM] = SimpleNamespace(x=0.60, y=0.40 + half_h)
    return points


def test_sad_and_tired_expressions_detected_after_hold():
    tracker = fe.ExpressionTracker()
    _run(tracker, _seconds(_full_face(), 2.0))

    sad_events = _run(tracker, _seconds(_full_face(sad=1.0), 2.0), start=2.0)
    assert any(ev[1] == ["user_sad"] for ev in sad_events)
    assert emotion_rules.rule_for("user_sad") is not None

    tired_events = _run(tracker, _seconds(_full_face(eye_open=0.14), 2.5), start=5.0)
    assert any(ev[1] == ["user_tired"] for ev in tired_events)
    assert emotion_rules.rule_for("user_tired") is not None


def test_the_camera_loop_feeds_the_tracker():
    import inspect

    from nikki.perception import gestures

    source = inspect.getsource(gestures.GestureController)
    assert "self._expressions.update(face_lm, now)" in source
    assert "self._expressions.reset()" in source
