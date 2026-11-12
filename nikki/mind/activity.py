"""Activity segments (P2.1 of docs/NIKKI_INTELLIGENCE_PLAN.md): the session
journal's focus entries folded into "N minutes in X" stretches, so later
engines can reason about what you did rather than a flat list of events.

Pure functions over JournalEntry lists. Only facts the journal holds: an app
focus change starts a stretch, a lock/idle/wake entry ends it, and one stretch
never counts for longer than MAX_STRETCH_S (an app left in front while you
walk away isn't time spent in it) -- the same rules summarize_day uses.
"""
from __future__ import annotations

from dataclasses import dataclass

from nikki.ai.session_journal import _MAX_APP_STRETCH_S, _STRETCH_ENDERS, JournalEntry

MAX_STRETCH_S = _MAX_APP_STRETCH_S


@dataclass(frozen=True)
class ActivitySegment:
    start: float
    end: float
    app: str
    project: str | None = None

    @property
    def seconds(self) -> float:
        return max(0.0, self.end - self.start)

    @property
    def minutes(self) -> float:
        return self.seconds / 60.0


def segments_from_journal(entries: list[JournalEntry], until: float | None = None) -> list[ActivitySegment]:
    """Merge a day's `context` / `segment` entries into stretches, oldest
    first. `until` closes a stretch still open at the end (today); without
    it, a trailing stretch with no later entry is dropped as unknown length."""
    segments: list[ActivitySegment] = []
    app: str | None = None
    project: str | None = None
    since = 0.0

    def close(at: float) -> None:
        if app is None:
            return
        end = min(at, since + MAX_STRETCH_S)
        if end > since:
            segments.append(ActivitySegment(since, end, app, project))

    for entry in sorted(entries, key=lambda e: e.ts):
        if entry.kind not in _STRETCH_ENDERS:
            continue
        close(entry.ts)
        if entry.kind == "context":
            app = entry.data.get("app")
            project = entry.data.get("project")
        else:
            app, project = None, None
        since = entry.ts
    if until is not None:
        close(until)
    return segments


def switch_rate(segments: list[ActivitySegment], window_min: float, now: float) -> float:
    """App changes per hour over the last `window_min` minutes: consecutive
    segments in different apps count, a stretch resuming the same app does
    not. 0.0 when fewer than two segments fall in the window."""
    cutoff = now - window_min * 60.0
    recent = [s for s in segments if s.end >= cutoff]
    changes = sum(1 for a, b in zip(recent, recent[1:]) if a.app != b.app)
    return changes * 60.0 / window_min if window_min > 0 else 0.0


def build_loop(entries: list[JournalEntry], window_min: float, now: float) -> int:
    """Consecutive build failures in the last `window_min` minutes, counted
    back from now and reset by any passing build -- the "stuck in a fix/run
    loop" signal. Reads only the journal's own "build failed/passed" events."""
    cutoff = now - window_min * 60.0
    failures = 0
    for entry in sorted((e for e in entries if e.kind == "event" and e.ts >= cutoff), key=lambda e: e.ts, reverse=True):
        if entry.summary == "build passed":
            break
        if entry.summary == "build failed":
            failures += 1
    return failures


def last_build_failed(entries: list[JournalEntry]) -> bool:
    """Whether the most recent build result in the journal was a failure."""
    for entry in sorted((e for e in entries if e.kind == "event"), key=lambda e: e.ts, reverse=True):
        if entry.summary in ("build failed", "build passed"):
            return entry.summary == "build failed"
    return False


def describe_day(segments: list[ActivitySegment], max_apps: int = 3) -> str:
    """A spoken account of the segments, from facts only: the biggest apps
    (the project named when one dominates it), then how often focus moved."""
    from nikki.ai.session_journal import describe_minutes

    by_app = minutes_by(segments, "app")
    if not by_app:
        return ""
    top = sorted(by_app.items(), key=lambda kv: -kv[1])[:max_apps]
    parts = []
    for app, mins in top:
        projects = minutes_by([s for s in segments if s.app == app], "project")
        main = max(projects, key=projects.get) if projects else None
        on = f", mostly on {main}" if main and projects[main] >= mins / 2 else ""
        parts.append(f"{describe_minutes(mins)} in {app}{on}")
    text = parts[0] if len(parts) == 1 else ", then ".join(parts[:1]) + (", " + ", and ".join(parts[1:]) if len(parts) > 1 else "")
    switches = sum(1 for a, b in zip(segments, segments[1:]) if a.app != b.app)
    tail = f" Focus moved between apps {switches} times." if switches >= 3 else ""
    return f"So far you've spent {text}.{tail}"


def minutes_by(segments: list[ActivitySegment], key: str = "app") -> dict[str, float]:
    """Minutes per app (key="app") or per project (key="project"; stretches
    with no project are left out)."""
    totals: dict[str, float] = {}
    for s in segments:
        name = s.app if key == "app" else s.project
        if name:
            totals[name] = totals.get(name, 0.0) + s.minutes
    return totals
