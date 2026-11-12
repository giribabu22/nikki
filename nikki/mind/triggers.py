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
from datetime import date, datetime, timedelta

from nikki.mind.suggestions import Suggestion, SuggestionLog

_MEETING_LEAD_MIN = 10
_RESCHEDULE_AFTER = 0.7  # share of the working day gone
_RESCHEDULE_MIN_TASKS = 2
_MILESTONE_QUIET_DAYS = 3
_LEARNING_MIN_FREE = 30
_LEARNING_LATEST_HOUR = 21.0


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
    learning_topic: str | None = None  # the topic practised least recently, if the user is learning anything
    learning_covered_today: bool = False
    free_minutes_now: int = 0  # until the next meeting (capped), 0 while planned tasks are still open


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


def learning_next(ctx: SuggestionContext) -> Suggestion | None:
    hour = ctx.now.hour + ctx.now.minute / 60.0
    if not ctx.learning_topic or ctx.learning_covered_today or ctx.free_minutes_now < _LEARNING_MIN_FREE:
        return None
    if not ctx.work_start <= hour < _LEARNING_LATEST_HOUR:
        return None
    minutes = min(ctx.free_minutes_now, 60)
    return Suggestion(
        "learning_next", f"You have about {ctx.free_minutes_now} free minutes. Want a {ctx.learning_topic} exercise?", 0.35,
        (f"you're learning {ctx.learning_topic}, haven't practised today and have {ctx.free_minutes_now} free minutes",),
        extra=(("topic", ctx.learning_topic), ("minutes", str(minutes))),
    )


_TRIGGERS = (debug_offer, meeting_prep, reschedule_offer, focus_offer, milestone_nudge, learning_next)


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


# -- the tick: context in, one proposal out -------------------------------------


def command_for(kind: str, context: dict) -> str | None:
    """The ordinary command a "yes" runs, so every action passes through the
    intent registry and its risk tiers. meeting_prep is read-only and is
    spoken directly (see prep_text)."""
    project = context.get("project") or ""
    if kind == "debug_offer":
        return f"add investigate the failing build{' in ' + project if project else ''} to my to-do list"
    if kind == "reschedule_offer":
        return "help me plan today"
    if kind == "focus_offer":
        return "focus mode"
    if kind == "milestone_nudge" and project:
        return f"where is {project} at"
    if kind == "learning_next" and context.get("topic"):
        return f"give me an exercise on {context['topic']} for {context.get('minutes') or 30} minutes"
    return None


def prep_text(state, meeting: str, project: str | None) -> str:
    """What she knows that helps before a meeting: the open tasks that name it
    (or its project), the project's latest decision and its git state."""
    from nikki.mind import projects as projects_mod

    notes = getattr(state, "notes", None)
    if project:
        tasks_ = [t["text"] for t in projects_mod.project_tasks(notes, project)]
    else:
        wanted = _words(meeting)
        tasks_ = [t["text"] for t in (notes.pending_todos() if notes is not None else []) if _words(t["text"]) & wanted]
    parts = [f"For {meeting}."]
    if tasks_:
        parts.append("Open tasks: " + "; ".join(tasks_[:3]) + ".")
    if project:
        know = projects_mod.project_knowledge(getattr(state, "semantic_memory", None), project)
        if know["decision"]:
            parts.append(f"Your last decision on {project}: {know['decision'][-1]}.")
        if know["lesson"]:
            parts.append(f"A lesson to remember: {know['lesson'][-1]}.")
        registry = getattr(state, "projects", None)
        git = projects_mod.signals_for(registry, project) if registry is not None else None
        if git is not None and git.last_subject:
            parts.append(f"Last commit: {git.last_subject}, with {git.changed_files} changed file{'s' if git.changed_files != 1 else ''}.")
    if len(parts) == 1:
        parts.append("I do not have any notes on it, so you are starting fresh.")
    return " ".join(parts)


def _free_minutes(now: datetime, meetings: list[dict], work_end: float) -> int:
    """Minutes until the next meeting today, or until the end of the working
    day, capped at 90."""
    limit = datetime.combine(now.date(), datetime.min.time()) + timedelta(hours=work_end)
    for m in sorted((m for m in meetings if not m.get("all_day") and m.get("start")), key=lambda m: m["start"]):
        try:
            start = datetime.combine(now.date(), datetime.strptime(m["start"], "%H:%M").time())
        except ValueError:
            continue
        if start > now:
            limit = min(limit, start)
            break
    return max(0, min(90, int((limit - now).total_seconds() // 60)))


def build_context(state, now: datetime) -> SuggestionContext:
    """Gather today's picture from the stores. Missing stores just mean fewer triggers."""
    from nikki.companion import meetings as meetings_mod
    from nikki.mind import work_prefs

    prefs = work_prefs.load()
    notes = getattr(state, "notes", None)
    open_items = notes.pending_todos() if notes is not None else []
    plan_store = getattr(state, "plan_store", None)
    planned = plan_store.planned_ids(now.date()) if plan_store is not None else set()
    registry = getattr(state, "projects", None)
    tracked = [p.name for p in registry.tracked()] if registry is not None else []
    goals = getattr(state, "goals", None)
    horizon = [g.text for g in goals.active() if g.horizon in ("week", "month")] if goals is not None else []
    last_active: dict[str, date] = {}
    digests = getattr(state, "digests", None)
    if digests is not None and tracked:
        for day in digests.days()[-30:]:
            for name, minutes in ((digests.load(day) or {}).get("project_minutes") or {}).items():
                if name in tracked and minutes > 0 and (name not in last_active or day > last_active[name]):
                    last_active[name] = day
    try:
        agenda = meetings_mod.all_today_agenda(now)
    except Exception:
        agenda = []
    planned_open = [i["text"] for i in open_items if i["id"] in planned]
    learning_store = getattr(state, "learning", None)
    topic, done_today = None, False
    if learning_store is not None:
        active = learning_store.topics(active_only=True)
        if active:
            topic = min(active, key=lambda t: max((c["at"] for c in t.covered), default=t.started_at)).name
        done_today = learning_store.covered_today(now.timestamp())
    return SuggestionContext(
        now=now, situation=getattr(state, "situation", None), meetings=agenda,
        planned_unfinished=planned_open,
        learning_topic=topic, learning_covered_today=done_today,
        free_minutes_now=0 if planned_open else _free_minutes(now, agenda, prefs.work_end),
        work_start=prefs.work_start, work_end=prefs.work_end, open_task_texts=[i["text"] for i in open_items],
        tracked_projects=tracked, horizon_goals=horizon, project_last_active=last_active,
    )


def run_tick(state, now: datetime | None = None) -> Suggestion | None:
    """The 60 s tick: sweep stale rows, work out what is due and queue the one
    suggestion the log allows as a normal agenda proposal (so the speak-or-not
    gate still decides when it is said)."""
    from nikki.ai import threads

    log, queue = getattr(state, "suggestions", None), getattr(state, "agenda", None)
    if log is None or queue is None:
        return None
    now = now or datetime.now()
    stamp = now.timestamp()
    log.sweep(stamp)
    controls = getattr(state, "user_controls", None)
    factor = controls.quip_interval_factor() if controls is not None else 1.0
    chosen = pick(consider(build_context(state, now)), log, stamp, factor)
    if chosen is None:
        return None
    sid = log.record_proposed(chosen, stamp)
    queue.propose(
        chosen.kind, chosen.text, chosen.urgency, chosen.ttl_s, now=stamp,
        data={"suggestion": sid, "evidence": chosen.why, "kind": chosen.kind},
        thread=(threads.SUGGESTION, {"suggestion": sid, "kind": chosen.kind, **dict(chosen.extra)}),
    )
    return chosen


def propose_logged(state, kind: str, text: str, urgency: float, ttl_s: float, evidence: str,
                   thread_kind: str, gesture: str | None = None, now: float | None = None) -> bool:
    """For offers that already have their own cadence (the break timer, the
    long-session watcher): keep that cadence, but record the outcome and honour
    restraint and the mutes. Falls back to a plain proposal when there is no
    log. Returns whether it was queued."""
    import time

    queue = getattr(state, "agenda", None)
    if queue is None:
        return False
    log = getattr(state, "suggestions", None)
    stamp = time.time() if now is None else now
    data: dict = {}
    context: dict = {}
    if log is not None:
        controls = getattr(state, "user_controls", None)
        factor = controls.quip_interval_factor() if controls is not None else 1.0
        reason = log.blocked(kind, stamp, None, factor)
        if reason not in (None, "global_gap"):  # their own timer already spaces them
            return False
        sid = log.record_proposed(Suggestion(kind, text, urgency, (evidence,), ttl_s=ttl_s), stamp)
        data = {"suggestion": sid, "evidence": evidence, "kind": kind}
        context = {"suggestion": sid, "kind": kind}
    queue.propose(kind, text, urgency, ttl_s, now=stamp, thread=(thread_kind, context), data=data, gesture=gesture)
    return True
