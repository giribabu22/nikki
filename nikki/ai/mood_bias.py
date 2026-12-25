"""Needs -> listening-glow tint (Phase 2b of the living-companion roadmap).

This module's original mood-choice bias (nudge_from_needs / pick_mood /
startup_mood) was superseded by Phase 3's context-driven mood engine
(nikki/ai/mood_weighting.py), which reweights the whole mood table from hour +
needs + recent sensor events instead of a single coarse override. What
remains here is the second half of 2b: tinting the listening glow for
excitement/stress. ui.py calls glow_tint directly; mood *choice* now goes
through mood_weighting.
"""
from __future__ import annotations

from nikki.ai.needs import Needs


def glow_tint(base: tuple[int, int, int], needs: Needs) -> tuple[int, int, int]:
    """Adjust a mood's listening-glow tint for the needs vector: excitement
    brightens it, stress dims it toward slate. Keeps the hue of `base` and
    stays inside [0, 255] per channel."""
    v = needs.snapshot()
    excitement = v["excitement"]
    stress = v["stress"]
    scale = 1.0 + (excitement - 50.0) / 400.0 - max(0.0, stress - 50.0) / 300.0
    scale = max(0.7, min(1.3, scale))
    return tuple(max(0, min(255, int(c * scale))) for c in base)
