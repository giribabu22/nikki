from nikki.perception.gesture_event import (
    GESTURE_CLICK,
    GESTURE_EVENT,
    GESTURE_FIST,
    GESTURE_POINT,
    SOURCE_HAND,
    SOURCE_HEAD,
    SOURCE_EYE,
    GestureEvent,
)


def test_gesture_event_defaults():
    event = GestureEvent(source=SOURCE_HAND, gesture=GESTURE_CLICK, timestamp=1.0)
    assert event.confidence == 0.0
    assert event.position is None
    assert event.target is None
    assert event.hand is None


def test_gesture_event_is_frozen():
    event = GestureEvent(source=SOURCE_HAND, gesture=GESTURE_CLICK, timestamp=1.0)
    try:
        event.gesture = "OTHER"
        assert False, "GestureEvent must be immutable"
    except AttributeError:
        pass


def test_gesture_event_event_name():
    assert GESTURE_EVENT == "gesture_event"


def test_gesture_event_sources_are_distinct():
    assert len({SOURCE_HAND, SOURCE_HEAD, SOURCE_EYE}) == 3


def test_gesture_event_hand_fields():
    event = GestureEvent(
        source=SOURCE_HAND,
        gesture=GESTURE_CLICK,
        timestamp=2.0,
        confidence=0.94,
        position=(0.5, 0.5),
        hand="Right",
    )
    assert event.hand == "Right"
    assert event.position == (0.5, 0.5)
    assert event.target is None


def test_gesture_event_reaction_gestures_are_distinct_from_click():
    assert len({GESTURE_CLICK, GESTURE_FIST, GESTURE_POINT}) == 3
