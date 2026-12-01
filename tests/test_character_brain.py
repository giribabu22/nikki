"""Tests for nikki/ai/character_brain.py -- Phase 4 (Character 2.0 plan), the
decide_app_focus vertical slice (plan section 28). Pure/dataclass-driven,
no Qt needed."""
from nikki.ai import character_brain
from nikki.core import state_machine
from nikki.ai.character_brain import BehaviorDecision, BrainSignals


def _signals(**overrides) -> BrainSignals:
    defaults = dict(
        status="idle",
        dragging=False,
        focus_mode="coding",
        app="vs code",
        affection_level="friend",
        curiosity=80.0,
        last_reaction_at=0.0,
        cooldown_s=60.0,
        now=1000.0,
        roll=0.0,  # always passes the curiosity-chance gate unless overridden
    )
    defaults.update(overrides)
    return BrainSignals(**defaults)


def test_decide_app_focus_returns_decision_for_known_app():
    decision = character_brain.decide_app_focus(_signals())
    assert isinstance(decision, BehaviorDecision)
    assert decision.action == "comment_on_app"
    assert decision.target == "vs code"
    assert decision.speech_required is True
    assert decision.reason


def test_decide_app_focus_none_app_is_rejected():
    assert character_brain.decide_app_focus(_signals(app=None)) is None


def test_decide_app_focus_rejected_when_lower_tier_than_current_status():
    # REACTING is a higher tier than the AMBIENT-tier app comment requests
    assert character_brain.decide_app_focus(_signals(status="reacting")) is None


def test_decide_app_focus_rejected_while_dragging():
    assert character_brain.decide_app_focus(_signals(dragging=True)) is None


def test_decide_app_focus_rejected_in_fullscreen():
    assert character_brain.decide_app_focus(_signals(focus_mode="fullscreen")) is None


def test_decide_app_focus_rejected_within_cooldown():
    decision = character_brain.decide_app_focus(
        _signals(last_reaction_at=990.0, cooldown_s=60.0, now=1000.0)
    )
    assert decision is None


def test_decide_app_focus_allowed_once_cooldown_elapses():
    decision = character_brain.decide_app_focus(
        _signals(last_reaction_at=900.0, cooldown_s=60.0, now=1000.0)
    )
    assert decision is not None


def test_decide_app_focus_rejected_by_high_roll_at_low_curiosity():
    # threshold = 0.3 + 0.7*curiosity_factor; at curiosity=0 that's 0.3
    assert character_brain.decide_app_focus(_signals(curiosity=0.0, roll=0.9)) is None


def test_decide_app_focus_allowed_by_low_roll_even_at_low_curiosity():
    assert character_brain.decide_app_focus(_signals(curiosity=0.0, roll=0.0)) is not None


def test_decide_app_focus_intensity_engaged_at_high_curiosity():
    decision = character_brain.decide_app_focus(_signals(curiosity=90.0))
    assert decision.intensity == "engaged"


def test_decide_app_focus_intensity_subtle_at_low_curiosity():
    decision = character_brain.decide_app_focus(_signals(curiosity=10.0, roll=0.0))
    assert decision.intensity == "subtle"


def test_decide_app_focus_rejected_for_app_with_no_reaction_line():
    # context.reaction_for() falls back to a generic line for *any* named
    # app, so this only rejects on the earlier gates -- covered by the
    # None-app case above. This test instead pins that a normal named app
    # (not in the special-cased table) still gets a decision via the
    # fallback line, proving step 6 doesn't require an exact table match.
    decision = character_brain.decide_app_focus(_signals(app="notepad"))
    assert decision is not None
    assert decision.target == "notepad"


def test_decide_app_focus_rejected_for_app_seen_recently():
    # Bouncing VS Code <-> browser: going back to an app isn't news.
    assert character_brain.decide_app_focus(_signals(app_seen_recently=True)) is None


def test_decide_app_focus_rejected_for_unnamed_app():
    assert character_brain.decide_app_focus(_signals(app="shellexperiencehost")) is None


def test_decide_app_focus_priority_is_ambient():
    decision = character_brain.decide_app_focus(_signals())
    assert decision.priority == state_machine.AMBIENT


def test_decide_app_focus_rejected_while_current_goal_is_rest():
    assert character_brain.decide_app_focus(_signals(current_goal="REST")) is None


def test_decide_app_focus_rejected_while_current_goal_is_nap():
    assert character_brain.decide_app_focus(_signals(current_goal="NAP")) is None


def test_decide_app_focus_allowed_for_unrelated_goal():
    decision = character_brain.decide_app_focus(_signals(current_goal="EXPLORE"))
    assert decision is not None


def test_decide_app_focus_allowed_with_no_goal_system_attached():
    decision = character_brain.decide_app_focus(_signals(current_goal=None))
    assert decision is not None
