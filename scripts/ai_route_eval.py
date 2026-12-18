from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from nikki.automation import commands
from nikki.ai import request_router
from nikki.automation import ai_routing_eval, routing_eval

CASES = PROJECT_ROOT / "tests" / "fixtures" / "ai_routing_cases.jsonl"
REPORT = PROJECT_ROOT / "docs" / "ROUTING_MEASUREMENTS.md"


def run(model: str, cases: list[dict], with_history: bool = False):
    request_router.decide("hello", model=model, timeout=180, require_loaded=False)
    earlier: list[dict] = []

    def decide(text: str):
        history = list(earlier[-4:]) if with_history else None
        earlier.extend([{"role": "user", "content": text}, {"role": "assistant", "content": "Okay."}])
        return request_router.decide(text, history, model=model, timeout=30, require_loaded=False)

    return ai_routing_eval.evaluate(cases, decide), ai_routing_eval.evaluate_multi(cases, decide)


def _row(label: str, s: dict, old: bool = False) -> str:
    ok, false = (s["old_ok"], s["old_false"]) if old else (s["new_ok"], s["new_false"])
    timing = "<10 ms" if old else f"{s['median_s']:.2f} s / {s['p90_s']:.2f} s"
    asks = "-" if old else str(s["asks"])
    extra = "-" if old else str(s["extra"])
    return (f"| {label} | {ok}/{s['cases']} ({100 * ok / max(s['cases'], 1):.0f}%) | {false} | {asks} | {extra} "
            f"| {timing} |")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("models", nargs="+")
    parser.add_argument("--split", default="all", choices=("all", "dev", "holdout", "fresh", "multi"))
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--with-history", action="store_true")
    args = parser.parse_args()

    cases = routing_eval.load_cases(CASES)
    if args.split != "all":
        cases = [c for c in cases if c.get("split") == args.split]

    lines = [f"Split: {args.split}, {len(cases)} cases, {'previous 2 exchanges as history, ' if args.with_history else ''}"
             f"{time.strftime('%Y-%m-%d')}", "",
             "| Router | Correct | False actions on chat | Asked first | Added an unasked step | Median / p90 decision |",
             "|---|---|---|---|---|---|"]
    details = []
    old_row = None
    for model in args.models:
        results, multi = run(model, cases, args.with_history)
        if results:
            s = ai_routing_eval.score(results)
            if old_row is None:
                old_row = _row("Keyword path (before)", s, old=True)
                lines.append(old_row)
            lines.append(_row(f"AI-first, {model}", s))
            details.append(f"\n### {model}: wrong or changed\n")
            for r in results:
                if not r.new_ok or r.new_false_action or r.new.startswith("ask:") or r.extra:
                    flag = " FALSE ACTION" if r.new_false_action else ""
                    flag += f" +{r.extra} UNASKED STEP" if r.extra else ""
                    details.append(f"- `{r.text}` [{r.split}] -> {r.new} via {r.path} (want {', '.join(r.expect)}; "
                                   f"before: {r.old}){flag}")
            print(lines[-1], flush=True)
        if multi:
            good = sum(m.ok for m in multi)
            lines.append(f"\nSeveral steps, {model}: {good}/{len(multi)} planned exactly right")
            details.append(f"\n### {model}: several-step requests planned wrong\n")
            for m in multi:
                if not m.ok:
                    want = " then ".join("/".join(w) for w in m.want)
                    details.append(f"- `{m.text}` -> {' then '.join(m.got) or 'nothing'} (want {want})")
            print(lines[-1], flush=True)
    text = "\n".join(lines + details) + "\n"
    print(text)
    if args.write:
        header = "# AI-first routing measurements\n\nWritten by `scripts/ai_route_eval.py`. Cases: `tests/fixtures/ai_routing_cases.jsonl`.\n\n"
        REPORT.write_text(header + text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
