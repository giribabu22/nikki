"""Idle activities library (Phase 8 of the living-companion roadmap).

Gives idle time content beyond wander/sit using the existing _IDLE_ANTICS
mechanism in ui.py as the template -- no new animation system. A small
registry of activities (reading, light exercise, drawing) holds data
entries (text/audio flourish lines plus a duration); selection is weighted
probabilistically by Phase 2 personality traits (Explorer picks "reading"
less, Curious picks it more) and Phase 1 needs (low Energy -> exercise less
likely). ui.py folds the weighted pick into its idle-antic branch; the
selection math here is pure so tests can drive it.
"""
from __future__ import annotations

import random

from nikki.ai.needs import Needs
from nikki.ai.personality import Personality

# The activity registry. Each entry is data: name, spoken lines, a (min,
# max) duration in seconds (the pet "holds" the activity for this long),
# and a base weight. No new sprites -- activities reuse the existing
# sit/idle poses via ui.py's flourish mechanism.
ACTIVITIES = [
    {
        "name": "reading",
        "lines": ["*settles in with a book*", "Ooh, this chapter is good.", "*turns a page*"],
        "duration_s": (12, 30),
        "base_weight": 1.0,
    },
    {
        "name": "light exercise",
        "lines": ["*stretches* One, two, three!", "*does a little jig*", "Warm-up complete!"],
        "duration_s": (8, 20),
        "base_weight": 1.0,
    },
    {
        "name": "drawing",
        "lines": ["*doodles something*", "A little sketch...", "*admires its drawing*"],
        "duration_s": (15, 40),
        "base_weight": 1.0,
    },
]


def _trait_factor(traits: dict[str, float], name: str, boost: bool) -> float:
    """Reuse Personality's factor() shape: 1.0-2.0 for a boost trait, 1.0
    down to 0.5 for a reduce trait."""
    value = traits.get(name, 0.5)
    return 1.0 + value if boost else 1.0 - 0.5 * value


def activity_weights(traits: dict[str, float], needs: Needs) -> dict[str, float]:
    """Weight per activity after trait/need adjustments:
      - reading:  Explorer picks it less (reduce), Curious picks it more
                  (boost)
      - light exercise: scales with Energy (low Energy -> unlikely)
    Everything else keeps its base weight.
    """
    energy = needs.get("energy")
    weights = {}
    for activity in ACTIVITIES:
        name = activity["name"]
        weight = activity["base_weight"]
        if name == "reading":
            weight *= _trait_factor(traits, "explorer", boost=False)
            weight *= _trait_factor(traits, "curious", boost=True)
        elif name == "light exercise":
            # Ranges 0.3 (drained) -> 1.4 (full): low Energy makes it
            # unlikely, full Energy actively favors it over the baseline.
            weight *= 0.3 + 1.1 * (energy / 100.0)
        weights[name] = max(0.05, weight)
    return weights


def pick_activity(traits: dict[str, float], needs: Needs, rng=None) -> dict:
    """Weighted pick from the registry (deterministic under a fixed rng)."""
    rng = rng or random
    weights = activity_weights(traits, needs)
    names = [a["name"] for a in ACTIVITIES]
    chosen = rng.choices(names, weights=[weights[n] for n in names], k=1)[0]
    return next(a for a in ACTIVITIES if a["name"] == chosen)
