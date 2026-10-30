from nikki.perception.hand_frame import HAND_FRAME_EVENT, HandFrame


def test_hand_frame_present_false_has_none_defaults():
    frame = HandFrame(timestamp=1.0, present=False)
    assert frame.landmarks is None
    assert frame.handedness is None
    assert frame.shape is None
    assert frame.confidence == 0.0
    assert frame.position is None
    assert frame.velocity is None


def test_hand_frame_is_frozen():
    frame = HandFrame(timestamp=1.0, present=True, shape="rock")
    try:
        frame.shape = "paper"
        assert False, "HandFrame must be immutable"
    except AttributeError:
        pass


def test_hand_frame_event_name():
    assert HAND_FRAME_EVENT == "hand_frame"
