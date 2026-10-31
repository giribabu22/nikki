"""How Nikki's work inside app windows has gone (M9 Phase 8,
docs/NIKKI_UI_AUTOMATION_PLAN.md): actions, verified effects, safety
refusals, timeouts and timings per day, from the session journal entries
ui_intents records -- so "she clicks the right thing" is measured on real
days, the way talk_report measures chattiness. Unintended actions can't be
detected from the log; those come from the Phase 8 feedback checklist."""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

from nikki.ai import session_journal

ACTIONS = ("UI_CLICK_CONTROL", "UI_TYPE_INTO")
# Outcome codes that mean a safety rule stopped the action, as opposed to it
# simply not being possible (not found, timeout).
SAFETY_REFUSALS = frozenset({
    "window_chrome", "destructive", "password", "has_text", "read_only", "blocked",
    "browser", "not_allowed", "ambiguous", "window_changed",
})


def _ui_entries(entries) -> list[dict]:
    return [e.data for e in entries
            if e.kind == "action" and str(e.data.get("intent", "")).startswith("UI_")]


def _percentile(values: list[int], pct: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(pct * (len(ordered) - 1))))]


def day_stats(entries) -> dict:
    ui = _ui_entries(entries)
    actions = [d for d in ui if d.get("intent") in ACTIONS]
    errors = Counter(d.get("error") for d in ui if d.get("error"))
    times = [int(d["ms"]) for d in ui if isinstance(d.get("ms"), (int, float))]
    return {
        "requests": len(ui),
        "by_intent": dict(Counter(d.get("intent") for d in ui)),
        "actions": len(actions),
        "done": sum(1 for d in actions if d.get("ok") and d.get("verified")),
        "unverified": sum(1 for d in actions if d.get("ok") and not d.get("verified")),
        "refused": sum(n for code, n in errors.items() if code in SAFETY_REFUSALS),
        "timeouts": errors.get("timeout", 0),
        "not_found": errors.get("not_found", 0) + errors.get("no_window", 0),
        "errors": dict(errors),
        "median_ms": _percentile(times, 0.5),
        "p90_ms": _percentile(times, 0.9),
    }


def report(journal, days: int = 7, today: date | None = None) -> list[tuple[date, dict]]:
    today = today or date.today()
    rows = []
    for offset in range(days - 1, -1, -1):
        day = today - timedelta(days=offset)
        stats = day_stats(session_journal._entries_for_day(journal, day))
        if stats["requests"]:
            rows.append((day, stats))
    return rows


def totals(rows: list[tuple[date, dict]]) -> dict:
    keys = ("requests", "actions", "done", "unverified", "refused", "timeouts", "not_found")
    return {k: sum(s[k] for _, s in rows) for k in keys}


def describe(rows: list[tuple[date, dict]]) -> str:
    if not rows:
        return "I haven't done anything inside your apps yet."
    t = totals(rows)
    span = "today" if len(rows) == 1 else f"over the last {len(rows)} days"
    parts = [f"Inside your apps {span}: {t['requests']} request{'s' if t['requests'] != 1 else ''}, "
             f"{t['actions']} of them clicks or typing."]
    if t["actions"]:
        parts.append(f"{t['done']} worked and I saw the result"
                     + (f", {t['unverified']} I couldn't confirm" if t["unverified"] else "") + ".")
    if t["refused"]:
        parts.append(f"I said no {t['refused']} time{'s' if t['refused'] != 1 else ''} to keep things safe.")
    if t["timeouts"]:
        parts.append(f"An app stopped responding {t['timeouts']} time{'s' if t['timeouts'] != 1 else ''}.")
    median = rows[-1][1]["median_ms"]
    if median is not None:
        parts.append(f"Most took about {median / 1000:.1f} seconds.")
    return " ".join(parts)
