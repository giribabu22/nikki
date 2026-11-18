from pathlib import Path

from nikki.avatar import posture

BLEND = Path(__file__).resolve().parent.parent / "nikki" / "assets" / "3d" / "michelle" / "MichelleBlend.qml"


def test_feelings_move_the_body_in_their_direction():
    proud = posture.posture_for("proud", 1.0)
    sad = posture.posture_for("sad", 1.0)
    nervous = posture.posture_for("nervous", 1.0)
    assert proud["postureSpine"] > 0 > sad["postureSpine"]  # chest up vs curled
    assert sad["postureShoulders"] < 0 < nervous["postureShoulders"]  # dropped vs hunched
    assert nervous["postureArmsIn"] > 0  # drawn in
    assert posture.posture_for("neutral", 1.0) == {"postureSpine": 0, "postureShoulders": 0, "postureArmsIn": 0}
    assert posture.posture_for("no such mood", 1.0)["postureSpine"] == 0


def test_intensity_scales_and_a_faint_feeling_still_shows():
    strong = posture.posture_for("sad", 1.0)["postureSpine"]
    faint = posture.posture_for("sad", 0.0)["postureSpine"]
    assert strong < faint < 0  # both curled, the strong one more
    assert abs(faint) >= abs(strong) * posture.FLOOR - 0.5


def test_seated_is_softer_and_values_are_quantized():
    standing = posture.posture_for("sad", 1.0)["postureSpine"]
    seated = posture.posture_for("sad", 1.0, action="sitting")["postureSpine"]
    assert abs(seated) < abs(standing)
    for v in posture.posture_for("grateful", 0.37).values():
        assert (v * 2) == int(v * 2)  # half degrees: a decaying intensity doesn't spam the scene


def test_michelle_blend_has_posture_pivots_wired_to_properties():
    text = BLEND.read_text(encoding="utf-8")
    for part in ("spine", "l_shoulder", "r_shoulder", "l_arm", "r_arm"):
        assert f"rotation: node._posture_{part}" in text
        assert f"property quaternion _posture_{part}:" in text
    for prop in ("postureSpine", "postureShoulders", "postureArmsIn"):
        assert f"property real {prop}: 0" in text
    # the arms turn back by the spine's pitch so they keep hanging under gravity
    arm = next(line for line in text.splitlines() if "_posture_l_arm:" in line)
    assert "postureArmsIn" in arm and "postureSpine" in arm


def test_idle_sway_is_small_never_frozen_and_does_not_loop():
    samples = [posture.idle_sway(t / 10) for t in range(0, 1200)]  # two minutes at 10 Hz
    for prop in posture.SWAY:
        values = [s[prop] for s in samples]
        assert max(abs(v) for v in values) < 2.5  # breathing, not a new pose
        assert max(values) - min(values) > 1.0  # but visibly alive
    # no 60 s window repeats the first: the sines' periods don't divide each other
    first = [s["postureSpine"] for s in samples[:600]]
    second = [s["postureSpine"] for s in samples[600:]]
    assert max(abs(a - b) for a, b in zip(first, second)) > 0.5


def test_sleepy_breathes_slower_and_posture_moves_over_time():
    def crossings(mood):
        v = [posture.idle_sway(t / 20, mood)["postureShoulders"] for t in range(0, 1200)]
        return sum(1 for a, b in zip(v, v[1:]) if a < 0 <= b)
    assert crossings("sleepy") < crossings("neutral") < crossings("nervous")
    a = posture.posture_for("content", 0.5, sway_t=0.0)
    b = posture.posture_for("content", 0.5, sway_t=2.0)
    assert a != b
    assert posture.posture_for("neutral", 1.0) == {"postureSpine": 0, "postureShoulders": 0, "postureArmsIn": 0}
