from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from nikki.ai import request_router
from nikki.automation import commands
from nikki.automation.route_preview import preview

NOT_ACTIONS = frozenset({"chat", "did_you_mean", "mute"})


@dataclass(frozen=True)
class Outcome:
    text: str
    expect: tuple[str, ...]
    split: str
    old: str
    new: str
    path: str
    latency_s: float

    @property
    def old_ok(self) -> bool:
        return is_ok(self.expect, self.old)

    @property
    def new_ok(self) -> bool:
        return is_ok(self.expect, self.new)

    @property
    def old_false_action(self) -> bool:
        return is_false_action(self.expect, self.old)

    @property
    def new_false_action(self) -> bool:
        return is_false_action(self.expect, self.new)


def is_ok(expect: tuple[str, ...], outcome: str) -> bool:
    if outcome.startswith("ask:"):
        outcome = outcome[4:]
    if outcome in expect:
        return True
    return "chat" in expect and outcome in commands._CHAT_INTENTS


def is_false_action(expect: tuple[str, ...], outcome: str) -> bool:
    if outcome.startswith("ask:"):
        return False
    return "chat" in expect and not is_ok(expect, outcome) and outcome not in NOT_ACTIONS


def old_outcome(text: str) -> str:
    route = preview(text, ai=True)
    if route.stage == "intent":
        return route.detail or "chat"
    if route.stage in ("did_you_mean", "mute"):
        return route.stage
    return "chat"


def new_outcome(text: str, decide: Callable[[str], Optional[request_router.Decision]]) -> tuple[str, str, float]:
    old = old_outcome(text)
    pre = request_router.pre_route(text.lower().strip())
    if pre is not None:
        return old, pre, 0.0
    decision = decide(text)
    if decision is None:
        return old, "fallback", 0.0
    if decision.kind != "tool":
        return old, "chat", decision.latency_s
    step = request_router.plan(text, decision)
    if step.action == "run":
        return step.intent, f"tool:{decision.tool}", decision.latency_s
    if step.action == "ask":
        return f"ask:{step.intent}", f"tool:{decision.tool}", decision.latency_s
    return old, step.action, decision.latency_s


def evaluate(cases: list[dict], decide: Callable[[str], Optional[request_router.Decision]]) -> list[Outcome]:
    results = []
    for case in cases:
        expect = tuple(case["expect"])
        new, path, latency = new_outcome(case["text"], decide)
        results.append(Outcome(case["text"], expect, case.get("split", ""), old_outcome(case["text"]), new, path, latency))
    return results


def score(results: list[Outcome]) -> dict:
    n = len(results)
    lat = sorted(r.latency_s for r in results if r.latency_s > 0)

    def pct(q: float) -> float:
        return lat[min(len(lat) - 1, int(len(lat) * q))] if lat else 0.0

    return {
        "cases": n,
        "old_ok": sum(r.old_ok for r in results),
        "new_ok": sum(r.new_ok for r in results),
        "old_false": sum(r.old_false_action for r in results),
        "new_false": sum(r.new_false_action for r in results),
        "asks": sum(r.new.startswith("ask:") for r in results),
        "model_calls": len(lat),
        "median_s": pct(0.5),
        "p90_s": pct(0.9),
        "max_s": lat[-1] if lat else 0.0,
    }
