from nikki.perception.gesture_state import (
    CONFIDENCE_CANDIDATE,
    CONFIDENCE_EXECUTE,
    CONFIDENCE_OBSERVE,
    GestureState,
    GestureStateMachine,
)


def test_starts_idle():
    machine = GestureStateMachine()
    assert machine.state == GestureState.IDLE


def test_absent_input_is_idle_regardless_of_confidence():
    machine = GestureStateMachine()
    assert machine.step(present=False, confidence=0.99) == GestureState.IDLE


def test_low_confidence_present_input_is_tracking():
    machine = GestureStateMachine()
    assert machine.step(present=True, confidence=0.0) == GestureState.TRACKING
    assert machine.step(present=True, confidence=CONFIDENCE_OBSERVE - 0.01) == GestureState.TRACKING


def test_observe_band_is_targeting():
    machine = GestureStateMachine()
    assert machine.step(present=True, confidence=CONFIDENCE_OBSERVE) == GestureState.TARGETING
    assert machine.step(present=True, confidence=CONFIDENCE_CANDIDATE - 0.01) == GestureState.TARGETING


def test_candidate_band_is_ready():
    machine = GestureStateMachine()
    assert machine.step(present=True, confidence=CONFIDENCE_CANDIDATE) == GestureState.READY
    assert machine.step(present=True, confidence=CONFIDENCE_EXECUTE - 0.01) == GestureState.READY


def test_execute_band_fires_action():
    machine = GestureStateMachine()
    assert machine.step(present=True, confidence=CONFIDENCE_EXECUTE) == GestureState.ACTION
    assert machine.step(present=True, confidence=1.0) == GestureState.COOLDOWN


def test_action_is_followed_by_cooldown_not_a_repeat_action():
    # Sustained max confidence must not fire ACTION on every single step --
    # that's the whole point of the cooldown (mirrors gestures.py's
    # _CLICK_COOLDOWN preventing duplicate clicks from a held pinch).
    machine = GestureStateMachine(cooldown_steps=3)
    assert machine.step(present=True, confidence=1.0) == GestureState.ACTION
    assert machine.step(present=True, confidence=1.0) == GestureState.COOLDOWN
    assert machine.step(present=True, confidence=1.0) == GestureState.COOLDOWN
    # cooldown_steps=3 counts the ACTION step itself, so it takes 3 more
    # step() calls to exhaust it (COOLDOWN, COOLDOWN, then TRACKING) before
    # a fresh ACTION can fire on the step after that.
    assert machine.step(present=True, confidence=1.0) == GestureState.TRACKING
    assert machine.step(present=True, confidence=1.0) == GestureState.ACTION


def test_cooldown_ends_in_tracking_not_directly_back_to_ready_or_action():
    machine = GestureStateMachine(cooldown_steps=1)
    assert machine.step(present=True, confidence=1.0) == GestureState.ACTION
    assert machine.step(present=True, confidence=1.0) == GestureState.TRACKING


def test_hand_loss_mid_cooldown_resets_to_idle_immediately():
    machine = GestureStateMachine(cooldown_steps=10)
    assert machine.step(present=True, confidence=1.0) == GestureState.ACTION
    assert machine.step(present=False, confidence=1.0) == GestureState.IDLE
    # And cooldown must not leak into the next tracking session.
    assert machine.step(present=True, confidence=1.0) == GestureState.ACTION


def test_confidence_dropping_before_execute_returns_to_a_lower_tier():
    # Not a one-way ratchet -- state should track confidence each step,
    # dropping back down if a gesture destabilizes before it ever fires.
    machine = GestureStateMachine()
    assert machine.step(present=True, confidence=CONFIDENCE_CANDIDATE) == GestureState.READY
    assert machine.step(present=True, confidence=0.0) == GestureState.TRACKING


def test_each_instance_has_independent_state():
    a = GestureStateMachine()
    b = GestureStateMachine()
    a.step(present=True, confidence=1.0)
    assert a.state == GestureState.ACTION
    assert b.state == GestureState.IDLE
