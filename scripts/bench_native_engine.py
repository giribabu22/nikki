"""Repeatable Phase B native engine benchmark runner (non-destructive by default).

Measures p50/p90/p95 latency, throughput, and success rates for Nikki's Rust
sidecar (`nikki-ctl`), Python driver validation, policy classification, and
single-vs-batched protocol payloads. Never moves the mouse or injects OS input.

Usage:
    python scripts/bench_native_engine.py
    python scripts/bench_native_engine.py --json
    python scripts/bench_native_engine.py --iters 100
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nikki.agent import policy
from nikki.agent.drivers import rust_ctl
from nikki.agent.schemas import AgentAction


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((p / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 3)


def _measure(label: str, n: int, fn: Callable[[], Any]) -> dict[str, Any]:
    samples: list[float] = []
    failures: dict[str, int] = {}
    for _ in range(n):
        t0 = time.perf_counter()
        try:
            fn()
        except Exception as exc:
            code = getattr(exc, "code", None) or type(exc).__name__
            failures[str(code)] = failures.get(str(code), 0) + 1
        else:
            samples.append((time.perf_counter() - t0) * 1000.0)
    ok = len(samples)
    return {
        "metric": label,
        "iterations": n,
        "passed": ok,
        "failed": n - ok,
        "success_pct": round((ok / n) * 100.0, 1) if n else 0.0,
        "p50_ms": _pct(samples, 50),
        "p90_ms": _pct(samples, 90),
        "p95_ms": _pct(samples, 95),
        "max_ms": round(max(samples), 3) if samples else 0.0,
        "failure_categories": failures,
    }


def _env_meta() -> dict[str, Any]:
    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "machine": platform.machine(),
    }


def _bench_validation_and_batching(iters: int) -> list[dict[str, Any]]:
    single_action = AgentAction("windows", "mouse_click", {"window": "Paint", "x": 100, "y": 200, "button": "left"})
    batch_steps = [
        {"kind": "move", "x": 10 + i * 20, "y": 20 + i * 10}
        for i in range(6)
    ]
    batch_action = AgentAction("windows", "run_steps", {"window": "Paint", "steps": batch_steps, "stop_on_error": True})
    stroke_action = AgentAction(
        "windows",
        "draw_strokes",
        {
            "window": "Paint",
            "strokes": [{"points": [[10, 10], [50, 10], [50, 50], [10, 50], [10, 10]]} for _ in range(9)],
        },
    )
    pol = policy.AgentPolicy(desktop_needs_approval=False)

    res = [
        _measure("policy_single_click", iters, lambda: policy.classify(single_action, policy=pol)),
        _measure("policy_batch_6_steps", iters, lambda: policy.classify(batch_action, policy=pol)),
        _measure("policy_draw_9_strokes", iters, lambda: policy.classify(stroke_action, policy=pol)),
        _measure(
            "validate_6_single_clicks",
            iters,
            lambda: [
                rust_ctl._validate_native_action_object({"kind": "move", "x": 10 + i * 20, "y": 20 + i * 10})
                for i in range(6)
            ],
        ),
        _measure(
            "validate_batch_run_steps_6",
            iters,
            lambda: rust_ctl._validate_native_action_object({"kind": "run_steps", "steps": batch_steps}),
        ),
    ]
    single_bytes = sum(len(json.dumps(s)) for s in batch_steps)
    batch_bytes = len(json.dumps({"kind": "run_steps", "steps": batch_steps, "stop_on_error": True}))
    res.append({
        "metric": "wire_payload_comparison_6_steps",
        "single_total_bytes": single_bytes,
        "batch_total_bytes": batch_bytes,
        "single_round_trips": len(batch_steps),
        "batch_round_trips": 1,
    })
    return res


def _bench_sidecar(iters: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    drv = rust_ctl.RustControlDriver()
    info: dict[str, Any] = {"available": bool(drv.available), "visible_windows": 0, "monitors": 0}
    if not drv.available:
        return [], info
    try:
        results: list[dict[str, Any]] = []
        results.append(_measure("ipc_ping", iters, lambda: drv._client.call("ping", {})))
        si_holder: list[dict[str, Any]] = []

        def do_si() -> None:
            si = drv.screen_info()
            if not si_holder:
                si_holder.append(si)

        results.append(_measure("screen_info", max(10, iters // 3), do_si))
        if si_holder:
            info["monitors"] = len(si_holder[0].get("monitors") or ())
            info["dpi_scale"] = si_holder[0].get("dpi_scale")

        lw_holder: list[dict[str, Any]] = []

        def do_lw() -> None:
            lw = drv.list_windows(limit=20)
            if not lw_holder:
                lw_holder.append(lw)

        results.append(_measure("list_windows", max(10, iters // 3), do_lw))
        wins = (lw_holder[0].get("windows") or []) if lw_holder else []
        info["visible_windows"] = len(wins)

        results.append(
            _measure("wait_window_event_150ms", 5, lambda: drv.wait_window_event("", timeout_ms=150, poll_ms=50))
        )

        if wins:
            w = wins[0]
            rect = w.get("rect") or [0, 0, 200, 200]
            cx = int((rect[0] + rect[2]) // 2)
            cy = int((rect[1] + rect[3]) // 2)
            results.append(
                _measure("element_from_point", 20, lambda: drv.element_from_point(cx, cy))
            )
        else:
            results.append({
                "metric": "element_from_point",
                "skipped": True,
                "reason": "No visible desktop windows in this session (sandboxed or headless desktop).",
            })
        return results, info
    finally:
        try:
            drv._client.close()
        except Exception:
            pass


def run(iters: int = 60) -> dict[str, Any]:
    sidecar_metrics, sidecar_info = _bench_sidecar(iters)
    py_metrics = _bench_validation_and_batching(iters)
    return {
        "mode": "non_destructive_native_benchmark",
        "environment": _env_meta(),
        "sidecar": sidecar_info,
        "metrics": sidecar_metrics + py_metrics,
    }


def _print_table(report: dict[str, Any]) -> None:
    env = report["environment"]
    sc = report["sidecar"]
    print(f"## Phase B Native Engine Benchmark ({env['os']}, Python {env['python']}, CPUs={env['cpu_count']})")
    print(f"Sidecar available={sc.get('available')} | monitors={sc.get('monitors')} | visible_windows={sc.get('visible_windows')}")
    print()
    print("| Metric | Pass/N | p50 (ms) | p90 (ms) | p95 (ms) | Max (ms) | Notes |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | --- |")
    for m in report["metrics"]:
        if m.get("skipped"):
            print(f"| `{m['metric']}` | skipped | - | - | - | - | {m.get('reason', '')} |")
        elif "batch_round_trips" in m:
            print(
                f"| `{m['metric']}` | - | - | - | - | - | "
                f"round trips {m['single_round_trips']}->{m['batch_round_trips']}, "
                f"bytes {m['single_total_bytes']}->{m['batch_total_bytes']} |"
            )
        else:
            note = str(m["failure_categories"]) if m["failure_categories"] else ""
            print(
                f"| `{m['metric']}` | {m['passed']}/{m['iterations']} ({m['success_pct']}%) | "
                f"{m['p50_ms']} | {m['p90_ms']} | {m['p95_ms']} | {m['max_ms']} | {note} |"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Repeatable non-destructive Phase B native engine benchmark.")
    parser.add_argument("--iters", type=int, default=60, help="Iterations for fast metrics (default 60)")
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    args = parser.parse_args(argv)
    report = run(max(10, args.iters))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        _print_table(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
