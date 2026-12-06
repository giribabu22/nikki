"""Runs the 60-goal A6 scenario suite and reports pass rate, latency, and memory.

    python scripts/scenario_eval.py [--limit N] [--domain web|files|apps|mixed] [--out FILE]
"""
from __future__ import annotations

import argparse
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from scenarios.catalog import build_scenarios


def run_eval(*, domain: Optional[str] = None, limit: int = 0) -> tuple[str, float]:
    cases = build_scenarios()
    if domain:
        cases = [c for c in cases if c.domain == domain]
    if limit > 0:
        cases = cases[:limit]

    tmp = Path(tempfile.mkdtemp(prefix="nikki-scenarios-"))
    results = []
    try:
        for i, sc in enumerate(cases):
            sc_dir = tmp / f"c_{i}"
            sc_dir.mkdir(parents=True, exist_ok=True)
            t0 = time.perf_counter()
            try:
                ok, detail = sc.check({"tmp": sc_dir, "n": 0})
            except Exception as exc:
                ok, detail = False, f"{type(exc).__name__}: {exc}"
            dt = time.perf_counter() - t0
            results.append((sc.id, sc.domain, ok, dt, detail))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    passed = sum(1 for r in results if r[2])
    total = len(results)
    rate = (100.0 * passed / total) if total else 0.0
    times = [r[3] for r in results]
    mean_s = statistics.mean(times) if times else 0.0
    max_s = max(times) if times else 0.0

    lines = [
        f"## A6 Scenario Eval ({passed}/{total} passed = {rate:.1f}%, MVP target >= 85%)",
        "",
        f"- Mean scenario time: {mean_s * 1000:.1f} ms, max: {max_s * 1000:.1f} ms",
        "",
        "| Domain | Passed | Total | Rate |",
        "| --- | ---: | ---: | ---: |",
    ]
    for dom in ("web", "files", "apps", "mixed"):
        sub = [r for r in results if r[1] == dom]
        if sub:
            p = sum(1 for r in sub if r[2])
            lines.append(f"| {dom} | {p} | {len(sub)} | {100.0 * p / len(sub):.1f}% |")
    failures = [r for r in results if not r[2]]
    if failures:
        lines.append("")
        lines.append("### Failures")
        for sid, dom, _, _, detail in failures:
            lines.append(f"- `{sid}` ({dom}): {detail}")
    return "\n".join(lines) + "\n", rate


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", choices=("web", "files", "apps", "mixed"))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--out")
    args = parser.parse_args(argv)

    report, rate = run_eval(domain=args.domain, limit=args.limit)
    print(report)
    if args.out:
        with open(args.out, "a", encoding="utf-8") as fh:
            fh.write(report)
    return 0 if rate >= 85.0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
