from pathlib import Path

from nikki.avatar import performance, talk_gestures as G

BLEND = Path(__file__).resolve().parent.parent / "nikki" / "assets" / "3d" / "michelle" / "MichelleBlend.qml"


def _plan(text, dur, mood="happy", intensity=0.7):
    perf = performance.build_performance(text, dur, mood=mood, intensity=intensity)
    return G.plan(perf.words, perf.duration_s, mood, intensity)


def test_words_pick_the_gesture():
    assert [g.kind for g in _plan("I made you some tea.", 2.0)][0] == "self"
    assert any(g.kind == "shrug" for g in _plan("Hmm, maybe later, not right now.", 2.5))
    assert _plan("Let me explain how it works.", 2.5)[0].kind == "open"
    assert _plan("Where did you put the file?", 2.0)[0].kind == "open"  # a question opens up
    assert {g.kind for g in _plan("The weather today is lovely and calm outside.", 3.0)} == {"beat"}


def test_short_lines_get_nothing_and_gestures_are_spaced():
    assert _plan("Okay.", 0.5) == []
    plan = _plan("Really, this is amazing, totally amazing, absolutely the best, wonderful, incredible.", 6.0)
    starts = [g.start_s for g in plan]
    assert all(b - a >= G.MIN_GAP_S for a, b in zip(starts, starts[1:]))
    assert all(g.end_s <= 6.0 + 0.3 for g in plan)  # nothing still moving after she stops


def test_beats_alternate_hands():
    plan = [g for g in _plan("First this, then that, after that another, and finally the end.", 7.0) if g.kind == "beat"]
    assert len(plan) >= 2
    assert all(a.side != b.side for a, b in zip(plan, plan[1:]))


def test_feeling_sets_the_size():
    excited = _plan("This is so great, look at it!", 2.5, "excited", 1.0)[0].amplitude
    sad = _plan("This is so great, look at it!", 2.5, "sad", 1.0)[0].amplitude
    assert excited > 2 * sad


def test_evaluate_rises_and_returns_to_rest():
    g = [G.Gesture(1.0, "beat", "R", 1.0)]
    assert G.evaluate(g, 0.5)["gestureLiftR"] == 0.0
    mid = G.evaluate(g, 1.0 + 0.4 * G.SHAPES["beat"][0])
    assert mid["gestureLiftR"] == G.SHAPES["beat"][1]["gestureLift"] and mid["gestureLiftL"] == 0.0
    assert all(v == 0.0 for v in G.evaluate(g, 1.0 + G.SHAPES["beat"][0] + 0.01).values())
    assert set(G.evaluate(g, 1.2)) == set(G.PROPS)


def test_blend_exposes_every_gesture_property_on_the_pivots():
    text = BLEND.read_text(encoding="utf-8")
    for prop in G.PROPS:
        assert f"property real {prop}: 0" in text
    for part in ("l_forearm", "r_forearm"):
        assert f"rotation: node._posture_{part}" in text
