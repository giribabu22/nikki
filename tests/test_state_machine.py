"""Tests for nikki/core/state_machine.py -- the priority-tier gate that formalizes
what used to be scattered `status != "idle"` guards across ui_wander.py and
ui_reactions.py."""
from nikki.core import state_machine


def test_idle_is_always_a_valid_exit():
    assert state_machine.may_enter(state_machine.REACTING, state_machine.IDLE)
    assert state_machine.may_enter(state_machine.CONVERSATION, state_machine.IDLE)


def test_reacting_blocks_lower_tier_interrupt():
    assert not state_machine.may_enter(state_machine.REACTING, state_machine.AMBIENT)
    assert not state_machine.may_enter(state_machine.REACTING, state_machine.ATTENTION)
    assert not state_machine.may_enter(state_machine.REACTING, state_machine.CONVERSATION)


def test_same_tier_may_reenter():
    assert state_machine.may_enter(state_machine.CONVERSATION, state_machine.CONVERSATION)


def test_higher_tier_may_interrupt_lower():
    assert state_machine.may_enter(state_machine.IDLE, state_machine.CONVERSATION)
    assert state_machine.may_enter(state_machine.AMBIENT, state_machine.ATTENTION)
    assert state_machine.may_enter(state_machine.CONVERSATION, state_machine.REACTING)


def test_lower_tier_may_not_interrupt_higher():
    assert not state_machine.may_enter(state_machine.CONVERSATION, state_machine.AMBIENT)
    assert not state_machine.may_enter(state_machine.REACTING, state_machine.ATTENTION)


def test_effective_tier_plain_status():
    assert state_machine.effective_tier("idle") == state_machine.IDLE
    assert state_machine.effective_tier("listening") == state_machine.CONVERSATION
    assert state_machine.effective_tier("thinking") == state_machine.CONVERSATION
    assert state_machine.effective_tier("speaking") == state_machine.CONVERSATION
    assert state_machine.effective_tier("reacting") == state_machine.REACTING


def test_effective_tier_unknown_status_defaults_idle():
    assert state_machine.effective_tier("something_new") == state_machine.IDLE


def test_effective_tier_folds_in_dragging():
    assert state_machine.effective_tier("idle", dragging=True) == state_machine.ATTENTION
    assert state_machine.effective_tier("reacting", dragging=True) == state_machine.ATTENTION


def test_effective_tier_folds_in_chasing_and_petting():
    assert state_machine.effective_tier("idle", chasing=True) == state_machine.ATTENTION
    assert state_machine.effective_tier("idle", petting=True) == state_machine.ATTENTION


def test_tier_rank_orders_low_to_high():
    assert (
        state_machine.tier_rank(state_machine.IDLE)
        < state_machine.tier_rank(state_machine.AMBIENT)
        < state_machine.tier_rank(state_machine.ATTENTION)
        < state_machine.tier_rank(state_machine.CONVERSATION)
        < state_machine.tier_rank(state_machine.REACTING)
    )
