"""Score Nikki's command routing.

Run:  python scripts/router_eval.py              (the labelled phrase set)
      python scripts/router_eval.py --no-ai      (as if no AI brain were up)
      python scripts/router_eval.py --journal    (how YOUR spoken lines route)

--journal reads data/journal/*.jsonl and writes data/routing_review.tsv: one
row per distinct thing you said, with where it would go now. data/ is
gitignored, so nothing you said ends up in the repository. Skim it for
commands that went to chat and talk that a command grabbed, then copy the
generic ones into tests/fixtures/routing_cases.jsonl with the right label.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from nikki.automation import routing_eval  # noqa: E402
from nikki.automation.route_preview import preview  # noqa: E402
from nikki.core.config import DATA_DIR  # noqa: E402

CASES = PROJECT_ROOT / "tests" / "fixtures" / "routing_cases.jsonl"


def journal_review(ai: bool) -> Path:
    seen, rows = set(), []
    for path in sorted((DATA_DIR / "journal").glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            text = (entry.get("summary") or "").strip()
            if entry.get("kind") != "user_said" or not text or text.lower() in seen:
                continue
            seen.add(text.lower())
            route = preview(text, ai=ai)
            rows.append((route.stage, route.detail or "", text))
    out = DATA_DIR / "routing_review.tsv"
    out.write_text("stage\tdetail\ttext\n" + "\n".join("\t".join(r) for r in rows), encoding="utf-8")
    counts = {}
    for stage, _detail, _text in rows:
        counts[stage] = counts.get(stage, 0) + 1
    print(f"{len(rows)} distinct lines -> {out}\n{counts}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-ai", action="store_true", help="route as if no AI brain were available")
    ap.add_argument("--journal", action="store_true", help="review how your own journal lines route")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ai = not args.no_ai
    if args.journal:
        journal_review(ai)
        return 0
    results = routing_eval.evaluate(routing_eval.load_cases(CASES), ai=ai)
    print(routing_eval.summary(results))
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
