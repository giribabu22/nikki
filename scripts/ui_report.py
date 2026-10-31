"""Prints how Nikki's work inside app windows went, per day, from
data/journal/ (M9 Phase 8 metrics; see docs/NIKKI_UI_AUTOMATION_PLAN.md).

    python scripts/ui_report.py [days]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nikki.ai import ui_report  # noqa: E402
from nikki.ai.session_journal import SessionJournal  # noqa: E402

days = int(sys.argv[1]) if len(sys.argv) > 1 else 14
rows = ui_report.report(SessionJournal(), days=days)
print(f"{'day':12} {'requests':>8} {'actions':>8} {'done':>5} {'unverif':>8} {'refused':>8} "
      f"{'timeout':>8} {'missing':>8} {'median ms':>10} {'p90 ms':>7}")
for day, s in rows:
    print(f"{day.isoformat():12} {s['requests']:>8} {s['actions']:>8} {s['done']:>5} {s['unverified']:>8} "
          f"{s['refused']:>8} {s['timeouts']:>8} {s['not_found']:>8} {str(s['median_ms']):>10} {str(s['p90_ms']):>7}")
if rows:
    print()
    for day, s in rows:
        print(f"{day.isoformat()}  outcomes: {s['errors'] or '-'}  by intent: {s['by_intent']}")
else:
    print("(nothing inside apps yet -- turn on NIKKI_UI_AUTOMATION and use it for a day or two)")
