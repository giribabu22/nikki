"""Suggestions (P7 of docs/NIKKI_INTELLIGENCE_PLAN.md): offers of help whose
outcome is recorded, so Nikki gets quieter about what you keep declining.

A suggestion is a normal Agenda proposal (so the one speak-or-not gate still
decides when it may be said) plus a row in data/suggestions.jsonl:

    proposed -> shown -> accepted | dismissed | snoozed | ignored
                 (never shown before it expired -> not_shown)

Restraint (decision D7): the last two outcomes of a kind both dismissed or
ignored -> that kind waits 24 hours; three in a row -> 72 hours; an accept
resets it. Each kind also has a minimum gap, nothing is proposed within 20
minutes of the previous suggestion, and "stop suggesting that" mutes a kind
for a week. The row keeps only the kind, times, outcome and a one-line
evidence string -- never titles or contents.
"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from nikki.core.config import DATA_DIR
from nikki.core.save import load_json, load_jsonl, save_json_atomic, save_jsonl_atomic

SUGGESTIONS_FILE = DATA_DIR / "suggestions.jsonl"
STATE_FILE = DATA_DIR / "suggestions_state.json"

ACCEPTED, DISMISSED, SNOOZED, IGNORED, NOT_SHOWN = "accepted", "dismissed", "snoozed", "ignored", "not_shown"
_NEGATIVE = (DISMISSED, IGNORED)

GLOBAL_GAP_S = 20 * 60.0
MUTE_KIND_S = 7 * 86400.0
_MAX_ROWS = 500
_H = 3600.0

MIN_GAP_S = {
    "break_offer": 1 * _H, "long_session": 6 * _H, "focus_offer": 4 * _H, "debug_offer": 12 * _H,
    "reschedule_offer": 24 * _H, "milestone_nudge": 24 * _H, "learning_next": 20 * _H, "meeting_prep": 0.0,
    "research_offer": 12 * _H, "tidy_offer": 24 * _H, "focus_workflow": 4 * _H, "proactive_task": 6 * _H,
}

_OUTCOME_OF_ANSWER = {
    "yes": ACCEPTED, "done": ACCEPTED, "accepted": ACCEPTED, "captured": ACCEPTED,
    "no": DISMISSED, "cancelled": DISMISSED, "dismissed": DISMISSED,
    "later": SNOOZED, "snooze": SNOOZED, "snoozed": SNOOZED,
    "expired": IGNORED, "ignored": IGNORED,
}


def enabled() -> bool:
    return os.getenv("NIKKI_SUGGESTIONS", "true").strip().lower() != "false"


def outcome_for(answer: str | None) -> str:
    return _OUTCOME_OF_ANSWER.get((answer or "").lower(), IGNORED)


@dataclass(frozen=True)
class Suggestion:
    kind: str
    text: str
    urgency: float
    evidence: tuple[str, ...] = ()
    key: str | None = None
    ttl_s: float = 20 * 60.0
    extra: tuple[tuple[str, str], ...] = ()
    action_kind: str = "intent"
    steps: tuple[tuple[str, str], ...] = ()
    task_goal: str | None = None
    task_type: str | None = None
    autonomous: bool = False
    requires_confirmation: bool = False

    @property
    def why(self) -> str:
        return "; ".join(self.evidence) or f"a {self.kind.replace('_', ' ')} seemed useful"


class SuggestionLog:
    def __init__(self, path: Path = SUGGESTIONS_FILE, state_path: Path = STATE_FILE) -> None:
        self._path, self._state_path = Path(path), Path(state_path)
        self._lock = threading.Lock()
        rows = load_jsonl(self._path, [])
        self._rows: list[dict] = [r for r in rows if isinstance(r, dict) and r.get("id") and r.get("kind")]
        state = load_json(self._state_path, {})
        self._state: dict = state if isinstance(state, dict) else {}
        self._counter = len(self._rows)

    def _save(self) -> None:
        self._rows = self._rows[-_MAX_ROWS:]
        save_jsonl_atomic(self._path, self._rows)

    def _save_state(self) -> None:
        save_json_atomic(self._state_path, self._state)

    def subscribe_to(self, bus) -> None:
        bus.subscribe("thread_closed", self.on_thread_closed)

    def record_proposed(self, suggestion: Suggestion, now: float | None = None) -> str:
        now = time.time() if now is None else now
        with self._lock:
            self._counter += 1
            sid = f"s{int(now)}-{self._counter}"
            self._rows.append({
                "id": sid, "kind": suggestion.kind, "key": suggestion.key, "evidence": suggestion.why[:200],
                "proposed_at": now, "ttl_s": suggestion.ttl_s, "shown_at": None, "outcome": None,
            })
            self._save()
        return sid

    def mark_shown(self, sid: str, now: float | None = None) -> None:
        with self._lock:
            row = self._find(sid)
            if row is not None and row["shown_at"] is None:
                row["shown_at"] = time.time() if now is None else now
                self._save()

    def record_outcome(self, sid: str, outcome: str) -> None:
        with self._lock:
            row = self._find(sid)
            if row is not None and row["outcome"] is None:
                row["outcome"] = outcome
                if row["shown_at"] is None:
                    row["shown_at"] = row["proposed_at"]
                self._save()

    def on_thread_closed(self, thread: str = "", outcome: str = "", context: dict | None = None, **_ignored) -> None:
        sid = (context or {}).get("suggestion")
        if sid:
            self.record_outcome(sid, outcome_for(outcome))

    def sweep(self, now: float | None = None) -> int:
        """A suggestion that expired without ever being said is not_shown; one
        that was said and never answered (its thread replaced or lost) is
        ignored after an hour."""
        now = time.time() if now is None else now
        changed = 0
        with self._lock:
            for row in self._rows:
                if row["outcome"] is not None:
                    continue
                if row["shown_at"] is None and now > row["proposed_at"] + row["ttl_s"]:
                    row["outcome"] = NOT_SHOWN
                    changed += 1
                elif row["shown_at"] is not None and now > row["shown_at"] + _H:
                    row["outcome"] = IGNORED
                    changed += 1
            if changed:
                self._save()
        return changed

    def _find(self, sid: str) -> dict | None:
        return next((r for r in self._rows if r["id"] == sid), None)

    def get(self, sid: str) -> dict | None:
        with self._lock:
            row = self._find(sid)
            return dict(row) if row else None

    def outcomes(self, kind: str) -> list[str]:
        """Outcomes of shown suggestions of this kind, oldest first. A snooze
        is neutral and not counted; not_shown never reached the user."""
        with self._lock:
            return [r["outcome"] for r in self._rows
                    if r["kind"] == kind and r["shown_at"] is not None and r["outcome"] in (ACCEPTED, DISMISSED, IGNORED)]

    def _trailing_negatives(self, kind: str) -> int:
        count = 0
        for outcome in reversed(self.outcomes(kind)):
            if outcome not in _NEGATIVE:
                break
            count += 1
        return count

    def blocked(self, kind: str, now: float | None = None, key: str | None = None, speech_factor: float = 1.0) -> str | None:
        """Why this kind must not be proposed right now, or None."""
        now = time.time() if now is None else now
        if not enabled() or self._state.get("muted_all"):
            return "muted"
        if self._state.get("muted_kinds", {}).get(kind, 0.0) > now:
            return "muted_kind"
        with self._lock:
            rows = [
                r for r in self._rows
                if r["outcome"] != NOT_SHOWN
                and not (r["outcome"] is None and r["shown_at"] is None and now > r["proposed_at"] + r["ttl_s"])
            ]
        if rows and now - rows[-1]["proposed_at"] < GLOBAL_GAP_S:
            return "global_gap"
        mine = [r for r in rows if r["kind"] == kind]
        if key is not None and any(r.get("key") == key for r in mine):
            return "already_offered"
        if mine and now - mine[-1]["proposed_at"] < MIN_GAP_S.get(kind, 4 * _H) * max(0.5, speech_factor):
            return "kind_gap"
        streak = self._trailing_negatives(kind)
        if streak >= 2:
            shown = [r["shown_at"] for r in mine if r["shown_at"] is not None]
            wait = (72 if streak >= 3 else 24) * _H
            if shown and now - max(shown) < wait:
                return "restraint"
        return None

    def mute_kind(self, kind: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        self._state.setdefault("muted_kinds", {})[kind] = now + MUTE_KIND_S
        self._save_state()

    def set_muted_all(self, muted: bool) -> None:
        self._state["muted_all"] = bool(muted)
        self._save_state()

    def last_shown_kind(self) -> str | None:
        with self._lock:
            shown = [r for r in self._rows if r["shown_at"] is not None]
        return max(shown, key=lambda r: r["shown_at"])["kind"] if shown else None

    def report(self, days: float = 30.0, now: float | None = None) -> dict[str, dict[str, int]]:
        now = time.time() if now is None else now
        out: dict[str, dict[str, int]] = {}
        with self._lock:
            for r in self._rows:
                if r["shown_at"] is None or now - r["proposed_at"] > days * 86400:
                    continue
                kind = out.setdefault(r["kind"], {"shown": 0, ACCEPTED: 0, DISMISSED: 0, SNOOZED: 0, IGNORED: 0, "waiting": 0})
                kind["shown"] += 1
                kind[r["outcome"] if r["outcome"] in kind else "waiting"] += 1
        return out

    def forget_today(self, now: float | None = None) -> int:
        today = datetime.fromtimestamp(time.time() if now is None else now).date()
        with self._lock:
            kept = [r for r in self._rows if datetime.fromtimestamp(r["proposed_at"]).date() != today]
            removed = len(self._rows) - len(kept)
            self._rows = kept
            self._save()
        return removed

    def forget_matching(self, term: str) -> int:
        needle = str(term or "").strip().lower()
        if not needle:
            return 0
        with self._lock:
            kept = [r for r in self._rows if needle not in f"{r['kind']} {r.get('key')} {r.get('evidence')}".lower()]
            removed = len(self._rows) - len(kept)
            if removed:
                self._rows = kept
                self._save()
        return removed

    def forget_all(self) -> int:
        with self._lock:
            removed = len(self._rows)
            self._rows = []
            self._save()
        self._state = {}
        self._save_state()
        return removed


def describe_report(report: dict[str, dict[str, int]]) -> str:
    """"Focus offers: 4 made, 3 taken, 1 declined." -- the 30 day record, in
    words, so the user can judge whether the suggestions earn their place."""
    if not report:
        return "I haven't made any suggestions in the last month."
    parts = []
    for kind, c in sorted(report.items(), key=lambda kv: -kv[1]["shown"]):
        said = [f"{c['accepted']} taken"] if c["accepted"] else []
        if c["dismissed"]:
            said.append(f"{c['dismissed']} declined")
        if c["snoozed"]:
            said.append(f"{c['snoozed']} put off")
        if c["ignored"]:
            said.append(f"{c['ignored']} ignored")
        parts.append(f"{kind.replace('_', ' ')}: {c['shown']} made" + (", " + ", ".join(said) if said else ""))
    return "In the last month, " + "; ".join(parts) + "."
