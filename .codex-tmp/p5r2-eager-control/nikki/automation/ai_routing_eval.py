from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from nikki.ai import request_router
from nikki.automation import commands
from nikki.automation.route_preview import preview

NOT_ACTIONS = frozenset({"chat", "did_you_mean", "mute", "silent_mode"})


@dataclass(frozen=True)
class Outcome:
    text: str
    expect: tuple[str, ...]
    split: str
    old: str
    new: str
    path: str
    latency_s: float
    extra: int = 0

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
    if route.stage in ("did_you_mean", "mute", "silent_mode"):
        return route.stage
    return "chat"


def new_outcome(text: str, decide: Callable[[str], Optional[request_router.Decision]]) -> tuple[str, str, float, int]:
    old = old_outcome(text)
    pre = request_router.pre_route(text.lower().strip())
    if pre is not None:
        return old, pre, 0.0, 0
    decision = decide(text)
    if decision is None:
        return old, "fallback", 0.0, 0
    if decision.kind != "tool":
        return old, "chat", decision.latency_s, 0
    plans = [p for p in request_router.plan_all(text, decision) if p.action in ("run", "ask")]
    extra = max(0, len(plans) - 1)
    step = plans[0] if plans else request_router.plan(text, decision)
    if step.action == "run":
        return step.intent, f"tool:{decision.tool}", decision.latency_s, extra
    if step.action == "ask":
        return f"ask:{step.intent}", f"tool:{decision.tool}", decision.latency_s, extra
    return old, step.action, decision.latency_s, extra


def evaluate(cases: list[dict], decide: Callable[[str], Optional[request_router.Decision]]) -> list[Outcome]:
    results = []
    for case in cases:
        if "expect" not in case:
            continue
        expect = tuple(case["expect"])
        new, path, latency, extra = new_outcome(case["text"], decide)
        results.append(Outcome(case["text"], expect, case.get("split", ""), old_outcome(case["text"]), new, path,
                               latency, extra))
    return results


@dataclass(frozen=True)
class MultiOutcome:
    text: str
    want: tuple[tuple[str, ...], ...]
    got: tuple[str, ...]
    latency_s: float

    @property
    def ok(self) -> bool:
        return len(self.got) == len(self.want) and all(
            (g[4:] if g.startswith("ask:") else g) in w for g, w in zip(self.got, self.want))


def evaluate_multi(cases: list[dict], decide: Callable[[str], Optional[request_router.Decision]]) -> list[MultiOutcome]:
    results = []
    for case in cases:
        if "steps" not in case:
            continue
        decision = decide(case["text"])
        got: list[str] = []
        latency = 0.0
        if decision is not None:
            latency = decision.latency_s
            for p in request_router.plan_all(case["text"], decision):
                if p.action == "run":
                    got.append(p.intent)
                elif p.action == "ask":
                    got.append(f"ask:{p.intent}")
                elif p.action != "chat":
                    got.append(p.action)
        results.append(MultiOutcome(case["text"], tuple(tuple(w) for w in case["steps"]), tuple(got), latency))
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
        "extra": sum(1 for r in results if r.extra),
        "model_calls": len(lat),
        "median_s": pct(0.5),
        "p90_s": pct(0.9),
        "max_s": lat[-1] if lat else 0.0,
    }
