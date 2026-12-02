"""How chatty Nikki has been (M8): unprompted lines per active hour, from
the session journal, so "she talks just the right amount" can be measured
on real days rather than guessed. A line counts as unprompted when the
user hadn't spoken in the REPLY_WINDOW_S before it; an hour counts as
active when anything at all was recorded in it (app focus, speech, a
lock/unlock)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from nikki.ai import session_journal

REPLY_WINDOW_S = 30.0


def day_stats(entries) -> dict:
    entries = sorted(entries, key=lambda e: e.ts)
    last_user = float("-inf")
    unprompted = replies = 0
    hours = set()
    for e in entries:
        hours.add(datetime.fromtimestamp(e.ts).hour)
        if e.kind == "user_said":
            last_user = e.ts
        elif e.kind == "nikki_said":
            if e.ts - last_user <= REPLY_WINDOW_S:
                replies += 1
            else:
                unprompted += 1
    active = len(hours)
    return {
        "unprompted": unprompted,
        "replies": replies,
        "active_hours": active,
        "per_hour": round(unprompted / active, 1) if active else 0.0,
    }


def report(journal, days: int = 7, today: date | None = None) -> list[tuple[date, dict]]:
    today = today or date.today()
    rows = []
    for offset in range(days - 1, -1, -1):
        day = today - timedelta(days=offset)
        entries = session_journal._entries_for_day(journal, day)
        if entries:
            rows.append((day, day_stats(entries)))
    return rows


def describe(rows: list[tuple[date, dict]], today: date | None = None) -> str:
    if not rows:
        return "I don't have enough of a record yet. Ask me again after a day or two together."
    today = today or date.today()
    parts = []
    todays = dict(rows).get(today)
    if todays:
        n = todays["unprompted"]
        parts.append(
            f"Today I've spoken up on my own {n} time"
            f"{'s' if n != 1 else ''}, about {todays['per_hour']:g} an hour."
        )
    total_unprompted = sum(s["unprompted"] for _, s in rows)
    total_hours = sum(s["active_hours"] for _, s in rows)
    if len(rows) > 1 and total_hours:
        parts.append(f"Over the last {len(rows)} days it's been about {total_unprompted / total_hours:.1f} an hour.")
    parts.append("If that's too much or too little, pick Quiet or Very Social from my menu.")
    return " ".join(parts)
