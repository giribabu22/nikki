"""Agenda (M2 of docs/NIKKI_MASTER_PLAN.md): what Nikki would like to say
unprompted, waiting for the right moment.

Before M2 every proactive feature spoke for itself the instant its timer
fired: a reminder was said to an empty room while the screen was locked,
the once-a-day briefing was lost for good if Nikki happened to be busy that
minute, and unrelated lines could land back to back. Now those features
propose() a line instead, and character_brain.decide_next() picks what --
if anything -- to say at each beat: it holds what has to wait (you're away,
in a meeting, mid-conversation), merges what belongs together, and lets
stale low-value lines quietly expire. "Defer, don't drop."

Proposals are plain data, including the open question (nikki/ai/threads.py)
a line should start when it is finally spoken, so a reminder's "done or
later?" is asked when you actually hear it, not when it fell due.

In-the-moment reactions (a drag, a nice song, the app you just focused)
stay on the immediate ambient path: said now or never, since a held "ooh,
nice song" an hour later makes no sense.

Availability tracks the bus's presence signals: a locked screen (or the
opt-in camera seeing nobody) means you're away; OS input idle means you
*might* be -- urgent lines still go out, everything else waits.
"""
from __future__ import annotations

import itertools
import threading
import time
from collections import deque
from dataclasses import dataclass, field

# Urgency tiers, shared with character_brain.decide_next.
URGENT = 0.8  # your own reminders: said even while you code; never into a meeting
IMPORTANT = 0.6  # briefing, recap, break offer: wait out focus, skip the chatter gap

# A reminder that has waited at least this long says so: "While you were
# away, ..." if you came back since it fell due, else "Earlier, ..." (it
# waited out a meeting, a conversation, a mute).
_HELD_PREFIX_S = 90.0

_ids = itertools.count(1)


@dataclass(frozen=True)
class Proposal:
    source: str  # "reminder", "briefing", "break_offer", "habit", ...
    text: str
    urgency: float  # 0-1, see URGENT / IMPORTANT
    created_at: float  # epoch seconds
    expires_at: float
    requires_presence: bool = True
    not_before: float = 0.0  # hold until then (a scheduled follow-up)
    after_away: bool = False  # only once you've been away and come back since it was proposed
    merge_key: str | None = None  # same key + both ready -> one utterance
    mood: str | None = None
    thread: tuple[str, dict] | None = None  # (threads kind, context) opened when spoken
    gesture: str | None = None  # "approach": walk over to the cursor while saying it
    data: dict = field(default_factory=dict)
    pid: int = field(default_factory=lambda: next(_ids))


def compose(proposals: list[Proposal], now: float, returned_at: float = 0.0) -> str:
    """The one utterance for a merged group. Reminders read as a list --
    "While you were away, you had reminders: stretch, and drink water." --
    anything else is simply joined. `returned_at` (Availability.
    last_return_at) tells an absence apart from any other wait."""
    first = proposals[0]
    if first.merge_key != "reminder":
        return " ".join(p.text for p in proposals)
    whats = [p.data.get("what") or p.text for p in proposals]
    oldest = min(p.created_at for p in proposals)
    if now - oldest < _HELD_PREFIX_S:
        prefix = None
    elif returned_at > oldest:
        prefix = "While you were away"
    else:
        prefix = "Earlier"
    if len(whats) == 1:
        return f"{prefix}, you had a reminder: {whats[0]}." if prefix else f"Reminder: {whats[0]}."
    listed = ", ".join(whats[:-1]) + f", and {whats[-1]}"
    return f"{prefix}, you had reminders: {listed}." if prefix else f"Reminders: {listed}."


class Agenda:
    def __init__(self) -> None:
        self._pending: list[Proposal] = []
        self._lock = threading.Lock()
        self._bus = None
        self._held_once: set[int] = set()
        self._unprompted: deque[float] = deque(maxlen=500)  # epoch times of unprompted lines
        self.stats = {"proposed": 0, "delivered": 0, "merged": 0, "expired": 0, "held": 0}
        self.last_holds: dict[str, int] = {}  # hold reason -> count, from the latest beat

    def attach_bus(self, bus) -> None:
        self._bus = bus

    def propose(
        self,
        source: str,
        text: str,
        urgency: float,
        ttl_s: float,
        *,
        now: float | None = None,
        requires_presence: bool = True,
        delay_s: float = 0.0,
        after_away: bool = False,
        merge_key: str | None = None,
        mood: str | None = None,
        thread: tuple[str, dict] | None = None,
        gesture: str | None = None,
        data: dict | None = None,
    ) -> Proposal | None:
        """Queue a line. An identical line from the same source that's
        still waiting isn't queued twice. Thread-safe -- proposed from the
        worker thread as often as from the Qt thread."""
        now = time.time() if now is None else now
        proposal = Proposal(
            source=source,
            text=text,
            urgency=urgency,
            created_at=now,
            expires_at=now + ttl_s,
            requires_presence=requires_presence,
            not_before=now + delay_s,
            after_away=after_away,
            merge_key=merge_key,
            mood=mood,
            thread=thread,
            gesture=gesture,
            data=dict(data or {}),
        )
        with self._lock:
            if any(p.source == source and p.text == text for p in self._pending):
                return None
            self._pending.append(proposal)
            self.stats["proposed"] += 1
        if self._bus is not None:
            self._bus.publish("proposal_added", source=source)
        return proposal

    def pending(self, now: float | None = None) -> list[Proposal]:
        """Everything still waiting, after dropping what expired."""
        now = time.time() if now is None else now
        with self._lock:
            live = [p for p in self._pending if p.expires_at > now]
            self.stats["expired"] += len(self._pending) - len(live)
            self._pending = live
            return list(live)

    def note_holds(self, held: dict[int, str]) -> None:
        """Record why proposals were held this beat (HUD + stats). A
        proposal counts toward stats["held"] once, however long it waits."""
        with self._lock:
            new = set(held) - self._held_once
            self._held_once |= new
            self.stats["held"] += len(new)
            reasons: dict[str, int] = {}
            for reason in held.values():
                reasons[reason] = reasons.get(reason, 0) + 1
            self.last_holds = reasons

    def delivered(self, proposals) -> None:
        """Drop what was just said. (The speech itself is counted by
        note_unprompted, from the one path that speaks it.)"""
        pids = {p.pid for p in proposals}
        with self._lock:
            self._pending = [p for p in self._pending if p.pid not in pids]
            self._held_once -= pids
            self.stats["delivered"] += 1
            self.stats["merged"] += len(pids) - 1

    def note_unprompted(self, now: float | None = None) -> None:
        """One unprompted line was spoken (a delivery, or an in-the-moment
        ambient remark) -- feeds lines_last_hour()."""
        with self._lock:
            self._unprompted.append(time.time() if now is None else now)

    def lines_last_hour(self, now: float | None = None) -> int:
        cutoff = (time.time() if now is None else now) - 3600.0
        with self._lock:
            return sum(1 for t in self._unprompted if t >= cutoff)

    def clear(self) -> None:
        with self._lock:
            self._pending.clear()
            self._held_once.clear()


class Availability:
    """Whether the user is around to hear something, from the bus's
    presence signals. `away` is certain (locked screen, or the opt-in
    camera sees nobody); `idle` is only OS input inactivity -- they may be
    reading at the desk."""

    def __init__(self) -> None:
        self.locked = False
        self.idle = False
        self.camera_absent = False
        self.last_return_at = 0.0  # epoch time of the latest away/idle -> present transition
        self.left_at = 0.0  # epoch time the latest absence began
        self.last_absence_s = 0.0  # how long that absence lasted (set on return)

    @property
    def away(self) -> bool:
        return self.locked or self.camera_absent

    @property
    def present(self) -> bool:
        return not (self.away or self.idle)

    def _update(self, attr: str, value: bool, now: float | None = None) -> None:
        now = time.time() if now is None else now
        was_present = self.present
        setattr(self, attr, value)
        if was_present and not self.present:
            self.left_at = now
        elif not was_present and self.present:
            self.last_return_at = now
            self.last_absence_s = now - self.left_at if self.left_at else 0.0

    def subscribe_to(self, bus) -> None:
        bus.subscribe("session_locked", lambda locked=False, **_: self._update("locked", bool(locked)))
        bus.subscribe("idle_state", lambda idle=False, **_: self._update("idle", bool(idle)))
        bus.subscribe("presence_state", lambda present=True, **_: self._update("camera_absent", not present))
