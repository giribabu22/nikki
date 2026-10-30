"""Tests for nikki/perception/hand_play.py's camera-free pieces:
HandPlaySession (mouse/pointer intent, the rotate/scale/animate gestures on
Nikki, held-shape actions, mode switching) driven with synthetic
HandSamples, plus the pure helpers."""
from types import SimpleNamespace

from nikki.perception import hand_play
from nikki.perception.hand_play import (
    HAND_PLAY_ANIMATE_EVENT,
    HAND_PLAY_FIST_EVENT,
    HAND_PLAY_MODE_EVENT,
    HAND_PLAY_POINT_EVENT,
    HAND_PLAY_SCALE_EVENT,
    HAND_PLAY_THUMBS_UP_EVENT,
    HAND_PLAY_TURN_EVENT,
    HAND_PLAY_WAVE_EVENT,
    HandPlaySession,
    HandSample,
)


def _pinch(x, y):
    return HandSample((x, y), True)


def _open(x, y, shape=None, still=True):
    return HandSample((x, y), False, shape, still)


def _names(events):
    return [name for name, _payload in events]


def _hold(session, hands, frames, on_target=False):
    events = []
    for _ in range(frames):
        events += session.step(hands, on_target)
    return events


# -- the pinch as a real mouse button --------------------------------------------


def test_pinch_off_nikki_is_a_mouse_press_in_every_mode():
    for mode in hand_play.MODES:
        s = HandPlaySession(mode)
        assert s.step([_pinch(0.5, 0.5)], on_target=False) == []
        assert s.mouse_down, mode
        assert not s.cursor_frozen, mode
        s.step([_open(0.5, 0.5)])
        assert not s.mouse_down, mode


def test_drag_mode_pinch_on_nikki_is_a_mouse_press_too():
    # The real press lands on her window, so ui_drag.py's mouse handlers
    # pick her up and carry her as the pointer moves.
    s = HandPlaySession("drag")
    s.step([_pinch(0.5, 0.5)], on_target=True)
    assert s.mouse_down
    assert not s.cursor_frozen


def test_mouse_press_holds_while_the_pointer_moves_off_nikki():
    s = HandPlaySession("drag")
    s.step([_pinch(0.5, 0.5)], on_target=True)
    s.step([_pinch(0.7, 0.4)], on_target=False)
    assert s.mouse_down


def test_hand_leaving_the_frame_lets_go_of_the_mouse():
    s = HandPlaySession("drag")
    s.step([_pinch(0.5, 0.5)])
    s.step([])
    assert not s.mouse_down


def test_a_pinch_held_through_a_mode_switch_needs_a_fresh_pinch():
    s = HandPlaySession("drag")
    s.step([_pinch(0.5, 0.5)])
    s.set_mode("rotate")
    assert not s.mouse_down
    s.step([_pinch(0.5, 0.5)], on_target=True)
    assert not s.mouse_down and not s.cursor_frozen
    s.step([_open(0.5, 0.5)])
    s.step([_pinch(0.5, 0.5)], on_target=True)
    assert s.cursor_frozen


# -- rotate ----------------------------------------------------------------------


def test_rotate_on_nikki_freezes_the_pointer_and_turns_on_a_full_swipe():
    s = HandPlaySession("rotate")
    assert s.step([_pinch(0.5, 0.5)], on_target=True) == []
    assert s.cursor_frozen and not s.mouse_down
    assert s.step([_pinch(0.55, 0.5)]) == []
    assert s.step([_pinch(0.6, 0.5)]) == [(HAND_PLAY_TURN_EVENT, {"direction": 1})]
    assert s.step([_pinch(0.5, 0.5)]) == [(HAND_PLAY_TURN_EVENT, {"direction": -1})]
    s.step([_open(0.5, 0.5)])
    assert not s.cursor_frozen


# -- animate ---------------------------------------------------------------------


def test_animate_swipe_up_is_next_and_down_is_previous():
    s = HandPlaySession("animate")
    s.step([_pinch(0.5, 0.5)], on_target=True)
    assert s.step([_pinch(0.5, 0.43)]) == [(HAND_PLAY_ANIMATE_EVENT, {"step": 1})]
    assert s.step([_pinch(0.5, 0.5)]) == [(HAND_PLAY_ANIMATE_EVENT, {"step": -1})]


def test_animate_long_swipe_steps_more_than_once():
    s = HandPlaySession("animate")
    s.step([_pinch(0.5, 0.8)], on_target=True)
    steps = []
    for y in (0.7, 0.6, 0.5, 0.4):
        steps += s.step([_pinch(0.5, y)])
    assert _names(steps) == [HAND_PLAY_ANIMATE_EVENT] * 4


# -- scale -----------------------------------------------------------------------


def test_scale_starts_on_nikki_and_follows_the_two_hand_spread():
    s = HandPlaySession("scale")
    s.step([_pinch(0.4, 0.5)], on_target=True)
    assert s.cursor_frozen
    assert s.step([_pinch(0.4, 0.5), _pinch(0.6, 0.5)]) == []  # span 0.2 recorded
    events = s.step([_pinch(0.3, 0.5), _pinch(0.7, 0.5)])  # span 0.4
    assert _names(events) == [HAND_PLAY_SCALE_EVENT]
    assert abs(events[0][1]["factor"] - 2.0) < 1e-9
    assert events[0][1]["done"] is False


def test_scale_dropping_to_one_hand_finishes_the_resize():
    s = HandPlaySession("scale")
    s.step([_pinch(0.4, 0.5)], on_target=True)
    s.step([_pinch(0.4, 0.5), _pinch(0.6, 0.5)])
    s.step([_pinch(0.45, 0.5), _pinch(0.55, 0.5)])  # factor 0.5
    events = s.step([_pinch(0.45, 0.5)])
    assert _names(events) == [HAND_PLAY_SCALE_EVENT]
    assert abs(events[0][1]["factor"] - 0.5) < 1e-9
    assert events[0][1]["done"] is True
    assert s.cursor_frozen  # still pinching on her
    s.step([])
    assert not s.cursor_frozen


def test_scale_ignores_tiny_jitter_and_too_close_hands():
    s = HandPlaySession("scale")
    s.step([_pinch(0.4, 0.5)], on_target=True)
    s.step([_pinch(0.4, 0.5), _pinch(0.6, 0.5)])
    assert s.step([_pinch(0.4, 0.5), _pinch(0.601, 0.5)]) == []
    t = HandPlaySession("scale")
    t.step([_pinch(0.5, 0.5)], on_target=True)
    assert t.step([_pinch(0.5, 0.5), _pinch(0.51, 0.5)]) == []
    assert t.step([_pinch(0.5, 0.5), _pinch(0.6, 0.5)]) == []  # first real span becomes the start


def test_scale_off_nikki_is_just_a_click():
    s = HandPlaySession("scale")
    s.step([_pinch(0.4, 0.5)], on_target=False)
    assert s.mouse_down
    assert s.step([_pinch(0.3, 0.5), _pinch(0.7, 0.5)]) == []


# -- held shapes -----------------------------------------------------------------


def test_each_action_shape_fires_its_event_once_per_hold():
    for shape, event in (
        ("paper", HAND_PLAY_WAVE_EVENT),
        ("rock", HAND_PLAY_FIST_EVENT),
        ("thumbs_up", HAND_PLAY_THUMBS_UP_EVENT),
        ("gun", HAND_PLAY_POINT_EVENT),
    ):
        s = HandPlaySession()
        events = _hold(s, [_open(0.5, 0.5, shape)], hand_play._ACTION_HOLD_FRAMES * 3)
        assert events == [(event, {})], shape


def test_action_shapes_need_the_full_hold():
    s = HandPlaySession()
    assert _hold(s, [_open(0.5, 0.5, "paper")], hand_play._ACTION_HOLD_FRAMES - 1) == []


def test_a_moving_hand_never_fires_a_shape():
    # Moving the pointer with an open hand must not make her wave.
    s = HandPlaySession()
    assert _hold(s, [_open(0.5, 0.5, "paper", still=False)], hand_play._ACTION_HOLD_FRAMES * 3) == []


def test_shape_actions_have_a_cooldown():
    s = HandPlaySession()
    first = _hold(s, [_open(0.5, 0.5, "rock")], hand_play._ACTION_HOLD_FRAMES)
    s.step([])  # hand drops, a new hold starts
    second = _hold(s, [_open(0.5, 0.5, "gun")], hand_play._ACTION_HOLD_FRAMES)
    assert _names(first) == [HAND_PLAY_FIST_EVENT]
    assert second == []  # still inside the cooldown
    s.step([])
    third = _hold(s, [_open(0.5, 0.5, "gun")], hand_play._ACTION_COOLDOWN_FRAMES)
    assert _names(third) == [HAND_PLAY_POINT_EVENT]


def test_shapes_are_ignored_while_pinching_or_clicking():
    s = HandPlaySession()
    s.step([_pinch(0.3, 0.5)])  # mouse press
    assert _hold(s, [_pinch(0.3, 0.5), _open(0.7, 0.5, "paper")], hand_play._ACTION_HOLD_FRAMES * 2) == []


def test_peace_sign_hold_cycles_mode_once_per_hold():
    s = HandPlaySession("drag")
    peace = [_open(0.5, 0.5, "scissors")]
    events = _hold(s, peace, hand_play._MODE_SWITCH_FRAMES * 3)
    assert events == [(HAND_PLAY_MODE_EVENT, {"mode": "rotate"})]
    s.step([])
    _hold(s, peace, hand_play._MODE_SWITCH_FRAMES)
    assert s.mode == "scale"


def test_peace_sign_is_ignored_mid_gesture():
    s = HandPlaySession("scale")
    s.step([_pinch(0.3, 0.5)], on_target=True)
    _hold(s, [_pinch(0.3, 0.5), _pinch(0.7, 0.5), _open(0.5, 0.2, "scissors")], hand_play._MODE_SWITCH_FRAMES * 2)
    assert s.mode == "scale"


# -- mode switching ----------------------------------------------------------------


def test_set_mode_mid_gesture_releases_then_announces():
    s = HandPlaySession("scale")
    s.step([_pinch(0.4, 0.5)], on_target=True)
    s.step([_pinch(0.4, 0.5), _pinch(0.6, 0.5)])
    s.step([_pinch(0.3, 0.5), _pinch(0.7, 0.5)])
    events = s.set_mode("drag")
    assert _names(events) == [HAND_PLAY_SCALE_EVENT, HAND_PLAY_MODE_EVENT]
    assert events[0][1]["done"] is True
    assert not s.cursor_frozen and not s.mouse_down


def test_set_mode_to_same_or_unknown_mode_is_a_no_op():
    s = HandPlaySession("drag")
    assert s.set_mode("drag") == []
    assert s.set_mode("spin") == []
    assert s.mode == "drag"


def test_next_mode_wraps_around():
    assert hand_play.next_mode("animate") == "drag"
    assert hand_play.next_mode("bogus") == hand_play.DEFAULT_MODE


def test_mode_for_phrase():
    assert hand_play.mode_for_phrase("nikki rotate mode please") == "rotate"
    assert hand_play.mode_for_phrase("switch to animation mode") == "animate"
    assert hand_play.mode_for_phrase("size mode") == "scale"
    assert hand_play.mode_for_phrase("turn up the volume") is None


# -- pure helpers ------------------------------------------------------------------


def test_pointer_gain_speeds_up_with_hand_speed():
    slow = hand_play.pointer_gain(0.0)
    fast = hand_play.pointer_gain(1.0)
    assert slow == hand_play._POINTER_GAIN_SLOW
    assert fast == hand_play._POINTER_GAIN_FAST
    assert slow < hand_play.pointer_gain(0.012) < fast


def _lm(points):
    """21 landmarks, all at the wrist unless given."""
    lm = [SimpleNamespace(x=0.5, y=0.8, z=0.0) for _ in range(21)]
    for index, (x, y) in points.items():
        lm[index] = SimpleNamespace(x=x, y=y, z=0.0)
    return lm


def test_thumbs_up_is_a_fist_with_the_thumb_raised():
    knuckles = {0: (0.5, 0.8), 5: (0.48, 0.6), 9: (0.5, 0.6), 17: (0.56, 0.62)}
    raised = _lm({**knuckles, 2: (0.44, 0.62), 3: (0.43, 0.52), 4: (0.43, 0.42)})
    tucked = _lm({**knuckles, 2: (0.44, 0.66), 3: (0.46, 0.64), 4: (0.49, 0.63)})
    assert hand_play._thumbs_up(raised, "rock")
    assert not hand_play._thumbs_up(tucked, "rock")
    assert not hand_play._thumbs_up(raised, "paper")


def test_index_reaching_tells_a_pinch_from_a_fist():
    pinch = _lm({0: (0.5, 0.8), 5: (0.47, 0.6), 8: (0.45, 0.5)})
    fist = _lm({0: (0.5, 0.8), 5: (0.47, 0.6), 8: (0.48, 0.66)})
    assert hand_play._index_reaching(pinch)
    assert not hand_play._index_reaching(fist)


def test_pinch_debounce_engages_fast_and_lets_go_slowly():
    d = hand_play._PinchDebounce()
    assert [d.update(True) for _ in range(hand_play._DEBOUNCE_FRAMES)][-1] is True
    # One or two open frames mid-carry (blur) don't let go...
    assert d.update(False) is True
    assert d.update(True) is True
    assert [d.update(False) for _ in range(hand_play._RELEASE_FRAMES - 1)][-1] is True
    # ...but a real release does.
    assert d.update(False) is False


def test_pinch_debounce_ignores_a_single_pinched_frame():
    d = hand_play._PinchDebounce()
    assert d.update(True) is False
    assert d.update(False) is False
    assert d.update(True) is False


def test_glide_eases_toward_the_target_and_settles_exactly():
    pos = (0.0, 0.0)
    path = []
    for _ in range(40):
        pos = hand_play.glide_step(pos, (100.0, 50.0))
        path.append(pos)
    assert 0 < path[0][0] < 100  # moved part of the way, not all of it
    assert all(b[0] >= a[0] for a, b in zip(path, path[1:]))  # never overshoots back
    assert path[-1] == (100.0, 50.0)


# -- controller (no camera) --------------------------------------------------------


def test_controller_set_mode_while_stopped_changes_the_starting_mode():
    c = hand_play.HandPlayController()
    c.set_mode("animate")
    assert c.mode == "animate"
    assert not c.running
    c.set_mode("nonsense")
    assert c.mode == "animate"
