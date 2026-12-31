"""The situation model (P3.2 of docs/NIKKI_INTELLIGENCE_PLAN.md): what Nikki
can say about what you're doing right now, split by how she knows it.

`assess` is a pure function over the journal's entries and a few flags -- no
sensors, no I/O beyond the optional BeliefStore -- so the brief's example
(coding on Nikki, build errors, hopping between terminal and browser)
can be tested from seeded entries.

  observed   counted from the journal ("vs code on nikki for 50 minutes",
             "the build failed 3 times in a row")
  inferred   one guess about the goal, with a confidence and its evidence
  confirmed  beliefs you said yes to, for the project you're in

Nothing here reads window titles, file names or contents: only app names,
the consented project key and counts of build results.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from nikki.ai.context import is_coding_app
from nikki.ai.session_journal import JournalEntry, describe_minutes
from nikki.mind import activity, beliefs as beliefs_mod
from nikki.mind import projects as projects_mod
from nikki.mind.beliefs import Belief, BeliefStore

_LOOKBACK_S = 3600.0
_SWITCHING_PER_HOUR = 12.0
_DEEP_MINUTES = 25.0
_DEEP_MAX_SWITCH_RATE = 4.0
_BUILD_LOOP_FAILURES = 3
_BOUNCE_COUNT = 4
_MIN_GUESS_MINUTES = 5.0
_DIRTY_STUCK_FILES = 15
_DIRTY_STUCK_S = 6 * 3600.0


@dataclass(frozen=True)
class Situation:
    app: str | None = None
    project: str | None = None
    minutes_in_app: float = 0.0
    focus_state: str = "unknown"
    observed: tuple[str, ...] = ()
    stuck_signals: tuple[str, ...] = ()
    guess: Belief | None = None
    confirmed: tuple[Belief, ...] = field(default_factory=tuple)
    today: str | None = None

    @property
    def stuck(self) -> bool:
        return bool(self.stuck_signals)


def _current(entries: list[JournalEntry]) -> tuple[str | None, str | None, float]:
    """(app, project, effective_since) of the open stretch: preserves the active
    (app, project) across `_RESUME` segments (`back from idle`, `screen unlocked`,
    `woke from sleep`) while shifting `since` past pause gaps so active time
    is retained without counting away/idle time."""
    app: str | None = None
    project: str | None = None
    paused: tuple[str | None, str | None, float, float] = (None, None, 0.0, 0.0)
    since = 0.0

    for entry in sorted(entries, key=lambda e: e.ts):
        if entry.kind == "context":
            new_app = entry.data.get("app")
            new_project = entry.data.get("project")
            if new_app != app or new_project != project or app is None:
                since = entry.ts
            app, project = new_app, new_project
            paused = (None, None, 0.0, 0.0)
        elif entry.kind == "segment":
            if entry.summary in activity._RESUME:
                if app is None and paused[0] is not None:
                    p_app, p_proj, p_since, paused_at = paused
                    app, project = p_app, p_proj
                    since = p_since + max(0.0, entry.ts - paused_at)
                paused = (None, None, 0.0, 0.0)
            else:
                if app is not None:
                    paused = (app, project, since, entry.ts)
                app, project, since = None, None, entry.ts
    return app, project, since


def _bounces(segments: list[activity.ActivitySegment], window_s: float, now: float) -> int:
    """Switches between a coding app and anything else in the window."""
    recent = [s for s in segments if s.end >= now - window_s]
    return sum(1 for a, b in zip(recent, recent[1:]) if is_coding_app(a.app) != is_coding_app(b.app))


def assess(
    entries: list[JournalEntry],
    now: float,
    *,
    away: bool = False,
    idle: bool = False,
    beliefs: BeliefStore | None = None,
    git_lookup=None,
) -> Situation:
    entries = [e for e in entries if e.ts >= now - 2 * _LOOKBACK_S]
    app, project, since = _current(entries)
    segments = activity.segments_from_journal(entries, until=now)
    recent = [s for s in segments if s.end >= now - _LOOKBACK_S]
    minutes_in_app = max(0.0, (now - since) / 60.0) if app else 0.0
    rate = activity.switch_rate(segments, 20, now)

    if away:
        state = "away"
    elif idle:
        state = "idle"
    elif not app:
        state = "unknown"
    elif rate >= _SWITCHING_PER_HOUR:
        state = "switching"
    elif minutes_in_app >= _DEEP_MINUTES and rate < _DEEP_MAX_SWITCH_RATE:
        state = "deep"
    else:
        state = "focused"

    if project is None:
        project = next((s.project for s in reversed(recent) if s.project), None)

    observed: list[str] = []
    if app:
        where = f" on {project}" if project else ""
        observed.append(f"{app}{where} for {describe_minutes(minutes_in_app)}")
    if state == "switching":
        observed.append(f"switched apps about {round(rate)} times an hour lately")

    stuck: list[str] = []
    failures = activity.build_loop(entries, 30, now)
    if failures >= _BUILD_LOOP_FAILURES:
        stuck.append(f"the build failed {failures} times in a row")
    bounces = _bounces(segments, 20 * 60.0, now)
    if bounces >= _BOUNCE_COUNT:
        stuck.append(f"you went back and forth between code and other apps {bounces} times")
    git = git_lookup(project) if git_lookup is not None and project else None
    if git is not None:
        age = None if git.last_commit_ts is None else max(0.0, now - git.last_commit_ts)
        since = f", last commit {describe_minutes(age / 60)} ago" if age is not None else ""
        observed.append(f"{git.changed_files} changed file{'s' if git.changed_files != 1 else ''} in {project}{since}")
        if git.changed_files >= _DIRTY_STUCK_FILES and age is not None and age >= _DIRTY_STUCK_S:
            stuck.append(f"{git.changed_files} files changed with no commit for {describe_minutes(age / 60)}")
    observed.extend(stuck)

    project_minutes = activity.minutes_by(recent, "project").get(project, 0.0) if project else 0.0
    guess: Belief | None = None
    if project and project_minutes >= _MIN_GUESS_MINUTES:
        confidence = 0.3 + 0.6 * min(1.0, project_minutes / 45.0)
        evidence = [f"{describe_minutes(project_minutes)} on {project} in the last hour", *stuck]
        if stuck:
            claim, subject, confidence = f"running into problems on {project}", f"stuck:{project}", min(0.9, confidence + 0.1)
        else:
            claim, subject = f"working on {project}", f"project:{project}"
        guess = (
            beliefs.infer(subject, claim, confidence, evidence, now=now)
            if beliefs is not None
            else Belief(subject, claim, beliefs_mod.INFERRED, confidence, evidence)
        )

    confirmed = tuple(
        b for b in (beliefs.confirmed() if beliefs is not None else [])
        if project and b.subject.endswith(f":{project}")
    )
    return Situation(app, project, minutes_in_app, state, tuple(observed), tuple(stuck), guess, confirmed)


def describe(s: Situation) -> str:
    """The spoken answer to "what am I working on?": observed facts first,
    then the hedged guess, then anything you confirmed."""
    parts: list[str] = []
    if s.observed:
        parts.append("I can see " + "; ".join(s.observed) + ".")
    if s.guess is not None and s.guess.confidence >= beliefs_mod.SPEAK_FLOOR:
        parts.append(f"{beliefs_mod.sentence_case(beliefs_mod.phrase(s.guess))}, but that's a guess.")
    for b in s.confirmed:
        parts.append(f"You told me {b.claim}.")
    return " ".join(parts) or "I don't have enough to say what you're working on yet."


def model_lines(s: Situation | None) -> dict:
    """The situation as three labelled groups for the model's context -- the
    labels are the point: the model is told which part is only a guess."""
    if s is None:
        return {}
    guess = None
    if s.guess is not None and s.guess.confidence >= beliefs_mod.SPEAK_FLOOR:
        guess = f"{s.guess.claim} (guess, {round(s.guess.confidence * 100)}% sure)"
    return {
        "observed": list(s.observed) + ([s.today] if s.today else []),
        "guess": guess,
        "confirmed": [b.claim for b in s.confirmed],
        "focus_state": s.focus_state if s.focus_state != "unknown" else None,
    }


def refresh(state, now: float | None = None) -> Situation | None:
    """Tick hook: rebuild state.situation from the journal and, at most once a
    day per guess, queue one yes/no question about it. Never asks in the
    middle of deep focus unless you look stuck."""
    import time

    from nikki.ai import threads

    journal = getattr(state, "journal", None)
    if journal is None:
        return None
    now = time.time() if now is None else now
    availability = getattr(state, "availability", None)
    store = getattr(state, "beliefs", None)
    registry = getattr(state, "projects", None)
    current = assess(
        journal.since(2 * _LOOKBACK_S, now=now),
        now,
        away=bool(availability and availability.away),
        idle=bool(availability and availability.idle),
        beliefs=store,
        git_lookup=(lambda name: projects_mod.signals_for(registry, name)) if registry is not None else None,
    )
    try:
        from nikki.mind import day_recap

        current = replace(current, today=day_recap.totals_line(day_recap.gather(state, now=now)))
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("mind.situation:226", _nikki_exc)
    state.situation = current
    queue = getattr(state, "agenda", None)
    if store is None or queue is None or current.focus_state in ("away", "idle", "unknown"):
        return current
    if current.focus_state == "deep" and not current.stuck:
        return current
    candidate = store.ask_candidate(now)
    if candidate is not None:
        text = f"{beliefs_mod.sentence_case(beliefs_mod.phrase(candidate))}. Is that right?"
        queue.propose(
            "situation", text, 0.4, 20 * 60.0, now=now,
            thread=(threads.CONFIRM_SITUATION, {"belief": candidate.id}),
            data={"belief": candidate.id},
        )
        store.mark_asked(candidate.id, now)
    return current
