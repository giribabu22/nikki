"""When Nikki may offer help (P7.2 of docs/NIKKI_INTELLIGENCE_PLAN.md).

Every trigger is a pure function over a SuggestionContext -- the situation,
today's calendar, the plan, goals and project activity -- and returns a
Suggestion that carries the evidence it rests on, or None. `consider` runs
them all; `pick` takes the most urgent one the log allows. Nothing here
speaks or touches the UI: the tick turns the pick into an Agenda proposal.

Rules that apply to all of them: during deep focus only a stuck-build offer
gets through, and anything sensing-based needs a Situation, which exists only
while activity insights are on.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from nikki.mind.suggestions import Suggestion, SuggestionLog

_MEETING_LEAD_MIN = 10
_RESCHEDULE_AFTER = 0.7  # share of the working day gone
_RESCHEDULE_MIN_TASKS = 2
_MILESTONE_QUIET_DAYS = 3


@dataclass
class SuggestionContext:
    now: datetime
    situation: object | None = None  # nikki.mind.situation.Situation
    meetings: list[dict] = field(default_factory=list)  # {"name","start","end","all_day"}
    planned_unfinished: list[str] = field(default_factory=list)  # task texts in today's plan, still open
    work_start: float = 9.0
    work_end: float = 18.0
    open_task_texts: list[str] = field(default_factory=list)
    tracked_projects: list[str] = field(default_factory=list)
    horizon_goals: list[str] = field(default_factory=list)  # active week/month goal texts
    project_last_active: dict[str, date] = field(default_factory=dict)


def _words(text: str) -> set[str]:
    from nikki.mind import recall

    return recall._keywords(text)


def debug_offer(ctx: SuggestionContext) -> Suggestion | None:
    s = ctx.situation
    builds = [x for x in (getattr(s, "stuck_signals", ()) or ()) if x.startswith("the build failed")]
    if not builds:
        return None
    project = getattr(s, "project", None) or ""
    return Suggestion(
        "debug_offer", "Your build keeps failing. Want me to add a task to look into it?", 0.5,
        tuple(builds), extra=(("project", project),),
    )


def meeting_prep(ctx: SuggestionContext) -> Suggestion | None:
    today = ctx.now.date()
    for m in sorted((m for m in ctx.meetings if not m.get("all_day") and m.get("start")), key=lambda m: m["start"]):
        try:
            start = datetime.combine(today, datetime.strptime(m["start"], "%H:%M").time())
        except ValueError:
            continue
        minutes = (start - ctx.now).total_seconds() / 60.0
        if not 0 < minutes <= _MEETING_LEAD_MIN:
            continue
        name = str(m.get("name") or "your meeting")
        project = next((p for p in ctx.tracked_projects if p.lower() in name.lower()), None)
        related = [t for t in ctx.open_task_texts if _words(t) & _words(name)]
        if project is None and not related:
            continue  # nothing of hers to prep with
        why = f"{name} starts at {m['start']}" + (f" and mentions {project}" if project else f" and {len(related)} open task(s) mention it")
        return Suggestion(
            "meeting_prep", f"{name} starts in {round(minutes)} minutes. Want a quick prep?", 0.65, (why,),
            key=f"{name}@{m['start']}", ttl_s=8 * 60.0, extra=(("meeting", name), ("project", project or "")),
        )
    return None


def reschedule_offer(ctx: SuggestionContext) -> Suggestion | None:
    hour = ctx.now.hour + ctx.now.minute / 60.0
    span = ctx.work_end - ctx.work_start
    if span <= 0 or not ctx.work_start <= hour < ctx.work_end:
        return None
    elapsed = (hour - ctx.work_start) / span
    left = len(ctx.planned_unfinished)
    if elapsed < _RESCHEDULE_AFTER or left < _RESCHEDULE_MIN_TASKS:
        return None
    return Suggestion(
        "reschedule_offer", f"You still have {left} planned tasks and most of the day is gone. Want me to re-plan?", 0.5,
        (f"{left} planned tasks unfinished", f"{round(elapsed * 100)}% of your working day has passed"),
    )


def focus_offer(ctx: SuggestionContext) -> Suggestion | None:
    s = ctx.situation
    if getattr(s, "focus_state", None) != "switching":
        return None
    facts = [x for x in getattr(s, "observed", ()) if "switched apps" in x]
    return Suggestion("focus_offer", "You've been switching apps a lot. Want a 25 minute focus session?", 0.45, tuple(facts) or ("lots of app switching lately",))


def milestone_nudge(ctx: SuggestionContext) -> Suggestion | None:
    today = ctx.now.date()
    for project in ctx.tracked_projects:
        goals = [g for g in ctx.horizon_goals if project.lower() in g.lower()]
        last = ctx.project_last_active.get(project)
        if not goals or last is None:
            continue
        quiet = (today - last).days
        if quiet >= _MILESTONE_QUIET_DAYS:
            return Suggestion(
                "milestone_nudge", f"{project} has been quiet for {quiet} days and it's part of your goal. Want a status?", 0.4,
                (f"no {project} activity since {last.isoformat()}", f"your goal mentions it: {goals[0]}"),
                extra=(("project", project),),
            )
    return None


_TRIGGERS = (debug_offer, meeting_prep, reschedule_offer, focus_offer, milestone_nudge)


def consider(ctx: SuggestionContext) -> list[Suggestion]:
    """Every suggestion that is due, most urgent first."""
    deep = getattr(ctx.situation, "focus_state", None) == "deep"
    found = []
    for trigger in _TRIGGERS:
        suggestion = trigger(ctx)
        if suggestion is None or (deep and suggestion.kind != "debug_offer"):
            continue
        found.append(suggestion)
    return sorted(found, key=lambda s: -s.urgency)


def pick(candidates: list[Suggestion], log: SuggestionLog, now: float, speech_factor: float = 1.0) -> Suggestion | None:
    """The most urgent candidate the log allows right now."""
    for suggestion in candidates:
        if log.blocked(suggestion.kind, now, suggestion.key, speech_factor) is None:
            return suggestion
    return None
