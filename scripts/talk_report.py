"""Prints how often Nikki spoke up on her own, per day, from data/journal/.

    python scripts/talk_report.py [days]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nikki.ai import talk_report  # noqa: E402
from nikki.ai.session_journal import SessionJournal  # noqa: E402

days = int(sys.argv[1]) if len(sys.argv) > 1 else 14
rows = talk_report.report(SessionJournal(), days=days)
print(f"{'day':12} {'unprompted':>10} {'replies':>8} {'active h':>9} {'per hour':>9}")
for day, s in rows:
    print(f"{day.isoformat():12} {s['unprompted']:>10} {s['replies']:>8} {s['active_hours']:>9} {s['per_hour']:>9}")
if not rows:
    print("(no journal yet -- use Nikki for a day or two first)")
