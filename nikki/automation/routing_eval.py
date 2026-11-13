"""Score the router against labelled phrases (tests/fixtures/routing_cases.jsonl).

A case is {"text": ..., "expect": ...} where expect is
  "intent:NAME"  a deterministic command must take it,
  "mute"         the mute shortcut must take it,
  "free"         no command may claim it: conversation or the AI planner.
Two kinds of error matter and are reported separately:
  missed  -- a command phrase that did not reach its intent (it then depends
             on the AI brain being up and quick);
  false   -- ordinary talk that a command grabbed (an app opens, a project
             folder is made, the music stops).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from nikki.automation import commands
from nikki.automation.route_preview import Route, preview


@dataclass(frozen=True)
class Result:
    text: str
    expect: str
    route: Route
    ok: bool
    kind: str  # "" | "missed" | "false"


def load_cases(path: Path) -> list[dict]:
    cases = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            cases.append(json.loads(line))
    return cases


def _matches(expect: str, route: Route) -> bool:
    if expect == "free":
        if route.stage == "intent":  # canned chat ("thank you") is talk, not a command
            return route.detail in commands._CHAT_INTENTS
        return route.stage in ("conversation", "ai", "fallback")
    if expect == "mute":
        return route.stage == "mute"
    if expect.startswith("intent:"):
        return route.stage == "intent" and route.detail == expect.split(":", 1)[1]
    raise ValueError(f"unknown expectation {expect!r}")


def evaluate(cases: list[dict], ai: bool = True) -> list[Result]:
    results = []
    for case in cases:
        route = preview(case["text"], ai=ai)
        ok = _matches(case["expect"], route)
        kind = ""
        if not ok:
            kind = "false" if case["expect"] == "free" else "missed"
        results.append(Result(case["text"], case["expect"], route, ok, kind))
    return results


def summary(results: list[Result]) -> str:
    total = len(results)
    passed = sum(r.ok for r in results)
    missed = [r for r in results if r.kind == "missed"]
    false = [r for r in results if r.kind == "false"]
    lines = [f"routing: {passed}/{total} correct ({100 * passed / max(total, 1):.0f}%), "
             f"{len(missed)} missed commands, {len(false)} false triggers"]
    for r in missed + false:
        lines.append(f"  {r.kind:6} {r.text!r}: wanted {r.expect}, got {r.route.stage}"
                     + (f":{r.route.detail}" if r.route.detail else ""))
    return "\n".join(lines)
