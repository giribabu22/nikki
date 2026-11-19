"""Where would this sentence go? A side-effect-free preview of the order
commands.handle() tries things in, for measuring routing quality.

Nothing is spoken, recorded or dispatched. It mirrors the stages of
handle() that depend only on the text and on whether an AI brain is up:

    mute -> conversation shortcut (AI only) -> intent registry
         -> did-you-mean -> AI planner / small talk

Stages that need live state (open threads, a cut-off line to resume, being
muted) are out of scope. If handle() is reordered, change this to match;
tests/test_routing_eval.py exercises it against real phrases so a drift in
the helpers shows up there.
"""
from __future__ import annotations

from typing import NamedTuple

from nikki.ai import social_cues
from nikki.automation import commands
from nikki.core.intents import REGISTRY


class Route(NamedTuple):
    stage: str            # mute | conversation | intent | did_you_mean | ai | fallback
    detail: str | None    # intent name, suggested command, or None


def preview(text: str, ai: bool = True) -> Route:
    lowered = text.lower().strip()
    if commands._MUTE_RE.match(lowered) or commands.quiet.quiet_request(lowered)[0]:
        return Route("mute", "MUTE")
    if ai and commands._is_conversation(lowered):
        return Route("conversation", None)
    if not commands._keyword_overreach(lowered):
        matched = REGISTRY.match(text)
        if matched is not None:
            return Route("intent", matched[0].name)
    cutoff = commands._AI_DID_YOU_MEAN_CUTOFF if ai else 0.65
    suggestion = commands._closest_command(lowered, cutoff=cutoff)
    if suggestion is not None and not social_cues.classify(lowered):
        return Route("did_you_mean", suggestion)
    return Route("ai" if ai else "fallback", None)


def is_command_route(route: Route) -> bool:
    """True when a command (or mute) would act on the sentence."""
    return route.stage in ("mute", "intent")
