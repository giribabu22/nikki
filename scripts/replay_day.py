"""Check one day of Nikki's journal and replay it through today's code.

Run:  python scripts/replay_day.py              (the latest day)
      python scripts/replay_day.py 2026-11-12   (a given day)
      python scripts/replay_day.py --strict     (exit 1 when problems are found)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from nikki.core import day_replay  # noqa: E402
from nikki.core.config import DATA_DIR  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("day", nargs="?", help="YYYY-MM-DD, or a path to a journal .jsonl (default: the latest)")
    ap.add_argument("--strict", action="store_true", help="exit 1 if any problem is found")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    journal_dir = DATA_DIR / "journal"
    if args.day and Path(args.day).is_file():
        path = Path(args.day)
    elif args.day:
        path = journal_dir / f"{args.day}.jsonl"
    else:
        days = sorted(journal_dir.glob("*.jsonl"))
        if not days:
            print("No journal yet -- use Nikki for a day first.")
            return 0
        path = days[-1]
    if not path.is_file():
        print(f"No journal for {args.day} ({path})")
        return 1

    entries = day_replay.load_day(path)
    audited = day_replay.audit(entries, day_replay.earlier_replies(journal_dir, path.stem))
    replayed = day_replay.replay(entries)
    print(day_replay.report(path.stem, audited, replayed))
    problems = [f for f in audited if f.severity == day_replay.PROBLEM]
    return 1 if args.strict and problems else 0


if __name__ == "__main__":
    sys.exit(main())
