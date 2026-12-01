"""Tests for nikki/perception/vision_games.py's classify_hand() -- the pure hand-shape
classifier behind camera-based Rock Paper Scissors and Quick Draw. Pure
logic only (no camera/mediapipe involved): landmarks are faked as plain
namespaces with .x/.y, same 21-point layout MediaPipe's hand model uses."""
from types import SimpleNamespace

from nikki.perception.vision_games import classify_hand


def _lm(x, y):
    return SimpleNamespace(x=x, y=y)


def _hand(finger_extension: dict[str, bool]) -> list:
    """Builds a 21-point landmark list. wrist at (0.5, 1.0) (bottom of
    frame); each finger's tip sits either far from the wrist (extended) or
    close to it (curled), with the pip roughly halfway -- classify_hand only
    compares tip-vs-pip distance from the wrist, so exact geometry beyond
    that ordering doesn't matter."""
    wrist = (0.5, 1.0)
    lm = [_lm(*wrist) for _ in range(21)]
    # (mcp, pip, tip) indices per finger, thumb included but unused by classify_hand
    fingers = {
        "thumb": (1, 2, 3, 4),
        "index": (5, 6, 7, 8),
        "middle": (9, 10, 11, 12),
        "ring": (13, 14, 15, 16),
        "pinky": (17, 18, 19, 20),
    }
    for name, (mcp, pip, dip, tip) in fingers.items():
        extended = finger_extension.get(name, False)
        # classify_hand only compares each fingertip's distance from the
        # wrist against its own pip's distance from the wrist. Extended:
        # the tip reaches out well past the pip. Curled: the tip folds back
        # toward the wrist, ending up CLOSER than the pip -- the real
        # geometry of a bent finger, not just "less far out".
        if extended:
            lm[mcp] = _lm(0.5, 0.9)
            lm[pip] = _lm(0.5, 0.7)
            lm[dip] = _lm(0.5, 0.55)
            lm[tip] = _lm(0.5, 0.4)
        else:
            lm[mcp] = _lm(0.5, 0.9)
            lm[pip] = _lm(0.5, 0.75)
            lm[dip] = _lm(0.5, 0.80)
            lm[tip] = _lm(0.5, 0.88)
    return lm


def test_classify_hand_rock_is_a_closed_fist():
    lm = _hand({})  # nothing extended
    assert classify_hand(lm) == "rock"


def test_classify_hand_paper_is_an_open_palm():
    lm = _hand({"index": True, "middle": True, "ring": True, "pinky": True})
    assert classify_hand(lm) == "paper"


def test_classify_hand_scissors_is_index_and_middle_only():
    lm = _hand({"index": True, "middle": True})
    assert classify_hand(lm) == "scissors"


def test_classify_hand_gun_is_index_only():
    lm = _hand({"index": True})
    assert classify_hand(lm) == "gun"


def test_classify_hand_thumb_alone_does_not_change_the_read():
    # The thumb is deliberately excluded from classification -- a fist with
    # the thumb also extended (a common way people actually make a fist)
    # still reads as rock, not something ambiguous.
    lm = _hand({"thumb": True})
    assert classify_hand(lm) == "rock"


def test_classify_hand_ambiguous_shape_is_none():
    # index + ring extended, middle + pinky curled -- not one of the four
    # recognized shapes.
    lm = _hand({"index": True, "ring": True})
    assert classify_hand(lm) is None


def test_classify_hand_three_fingers_is_none():
    lm = _hand({"index": True, "middle": True, "ring": True})
    assert classify_hand(lm) is None
