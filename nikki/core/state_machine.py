"""Formal state/priority system for the Bubble's status field.

`Bubble.status` (ui.py) stays the single source of truth -- this module does
not add a parallel state variable, since that's exactly the "two orthogonal
fields" problem status vs. mood already has. Instead, every status
transition (and every ad-hoc "am I busy?" guard scattered across
ui_wander.py/ui_reactions.py) goes through one named-tier priority table.

Tiers, low to high:
  IDLE          Autonomous baseline: wandering, sitting, idle mood quips,
                mood drift. Anything may interrupt this.
  AMBIENT       Low-priority auto reactions that don't own a status value of
                their own (proximity greet, presence greet, music dance,
                weather/habit/routine ambient lines) -- gated the same way
                status is, via may_enter(), even though they never set
                self.status themselves.
  ATTENTION     The user is actively handling the pet: drag/pickup, petting,
                cursor-follow/chase. Outranks ambient chatter so a routine
                proximity greet can't interrupt being held.
  CONVERSATION  listening / thinking / speaking: mic open, a command is
                running, or a spoken reply is in flight.
  REACTING      A priority scripted flourish that must play out
                uninterrupted once triggered: celebrate (game_win), quick
                draw death/revive, the "ignored" sulk, meeting_started's
                quiet-mode switch.

Returning to idle is always a valid *exit* (no permission needed) -- the
gate only ever blocks a LOWER-tier request from interrupting a
higher-or-equal one already in progress. A rejected request is simply
skipped by the caller, never queued.
"""
from __future__ import annotations

IDLE = "idle"
AMBIENT = "ambient"
ATTENTION = "attention"
CONVERSATION = "conversation"
REACTING = "reacting"

_TIER_ORDER = (IDLE, AMBIENT, ATTENTION, CONVERSATION, REACTING)
_TIER_RANK = {name: i for i, name in enumerate(_TIER_ORDER)}

# Every Bubble.status value (existing + the new "speaking"/"reacting") maps
# to a tier here.
STATUS_TIER = {
    "idle": IDLE,
    "listening": CONVERSATION,
    "thinking": CONVERSATION,
    "speaking": CONVERSATION,
    "reacting": REACTING,
}


def tier_rank(tier: str) -> int:
    return _TIER_RANK.get(tier, 0)


def may_enter(current_tier: str, requested_tier: str) -> bool:
    """True if a request to enter `requested_tier` is allowed while
    `current_tier` is active. Returning to idle always succeeds; otherwise
    only a same-or-higher tier may preempt a lower/equal one."""
    if requested_tier == IDLE:
        return True
    return tier_rank(requested_tier) >= tier_rank(current_tier)


def effective_tier(status: str, *, dragging: bool = False, chasing: bool = False, petting: bool = False) -> str:
    """The tier actually in effect right now, folding in the non-status
    busy-ness flags ui_wander.py/ui_reactions.py already track (dragging,
    chasing, petting -- none of which set self.status). Pure, so tests can
    drive it with plain booleans instead of a real Bubble."""
    if dragging or chasing or petting:
        return ATTENTION
    return STATUS_TIER.get(status, IDLE)
