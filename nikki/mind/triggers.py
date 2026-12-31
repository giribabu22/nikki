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
_RESCHEDULE_AFTER = 0.7
_RESCHEDULE_MIN_TASKS = 2
_MILESTONE_QUIET_DAYS = 3
_LEARNING_MIN_FREE = 30
_LEARNING_LATEST_HOUR = 21.0
_RESEARCH_MIN_FREE = 20
_TIDY_MIN_FILES = 10


@dataclass
class SuggestionContext:
    now: datetime
    situation: object | None = None
    meetings: list[dict] = field(default_factory=list)
    planned_unfinished: list[str] = field(default_factory=list)
    work_start: float = 9.0
    work_end: float = 18.0
    open_task_texts: list[str] = field(default_factory=list)
    tracked_projects: list[str] = field(default_factory=list)
    horizon_goals: list[str] = field(default_factory=list)
    project_last_active: dict[str, date] = field(default_factory=dict)
    learning_topic: str | None = None
    learning_covered_today: bool = False
    free_minutes_now: int = 0
    research_goal: str | None = None
    tidy_folder: str | None = None
    tidy_file_count: int = 0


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
            continue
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


def research_offer(ctx: SuggestionContext) -> Suggestion | None:
    goal = (ctx.research_goal or "").strip()
    if not goal or ctx.free_minutes_now < _RESEARCH_MIN_FREE:
        return None
    hour = ctx.now.hour + ctx.now.minute / 60.0
    if not ctx.work_start <= hour < ctx.work_end:
        return None
    return Suggestion(
        "research_offer",
        f"You have about {ctx.free_minutes_now} free minutes. Want me to research {goal} in the background?",
        0.42,
        (f"open research goal: {goal}", f"about {ctx.free_minutes_now} free minutes before your next commitment"),
        key=f"research:{goal.lower()}",
        extra=(("goal", goal), ("task_type", "research")),
        action_kind="task",
        task_goal=goal,
        task_type="research",
        requires_confirmation=True,
    )


def tidy_offer(ctx: SuggestionContext) -> Suggestion | None:
    folder = (ctx.tidy_folder or "").strip()
    if not folder or ctx.tidy_file_count < _TIDY_MIN_FILES:
        return None
    return Suggestion(
        "tidy_offer",
        f"Your {folder} folder has {ctx.tidy_file_count} items waiting. Want me to organize them?",
        0.38,
        (f"{ctx.tidy_file_count} items waiting in {folder}",),
        key=f"tidy:{folder.lower()}",
        extra=(("folder", folder), ("count", str(ctx.tidy_file_count))),
        action_kind="task",
        task_goal=f"organize and tidy files in {folder}",
        task_type="interactive",
        requires_confirmation=True,
    )


_TRIGGERS = (
    debug_offer, meeting_prep, reschedule_offer, focus_offer, milestone_nudge,
    learning_next, research_offer, tidy_offer,
)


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
    if kind == "research_offer" and context.get("goal"):
        return f"web research: {context['goal']}"
    if kind == "tidy_offer" and context.get("folder"):
        return f"agent task: organize and tidy files in {context['folder']}"
    return None


def steps_for(kind: str, context: dict | None = None) -> list[tuple[str, str]]:
    """Multi-step `(intent, command)` sequence for `everyday.run_steps` when a
    proactive suggestion maps to a multi-step workflow."""
    ctx = context or {}
    raw_steps = ctx.get("steps")
    if isinstance(raw_steps, (list, tuple)) and raw_steps:
        out: list[tuple[str, str]] = []
        for item in raw_steps:
            if isinstance(item, dict) and item.get("command"):
                out.append((str(item.get("intent") or ""), str(item["command"])))
            elif isinstance(item, (list, tuple)) and len(item) >= 2 and item[1]:
                out.append((str(item[0] or ""), str(item[1])))
        if out:
            return out
    if kind == "focus_workflow" or (kind == "focus_offer" and ctx.get("multi_step")):
        minutes = ctx.get("minutes") or 25
        return [("FOCUS_MODE", "focus mode"), ("TIMER_SET", f"set a timer for {minutes} minutes")]
    if kind == "plan_workflow" or (kind == "reschedule_offer" and ctx.get("multi_step")):
        return [("PLAN_TODAY_NOW", "help me plan today"), ("RECOMMEND_NEXT", "what should i work on next")]
    if kind == "debug_workflow" and ctx.get("project"):
        project = ctx["project"]
        return [
            ("TODO_ADD", f"add investigate the failing build in {project} to my to-do list"),
            ("PROJECT_STATUS", f"where is {project} at"),
        ]
    return []


def task_for(kind: str, context: dict | None = None) -> tuple[str, str | None] | None:
    """`(goal, task_type)` for `TaskRunner` (`control.start`) when a proactive
    suggestion maps to an autonomous background or interactive task."""
    ctx = context or {}
    goal = str(ctx.get("task_goal") or ctx.get("goal") or "").strip()
    task_type = str(ctx.get("task_type") or ctx.get("task_kind") or "").strip() or None
    if kind == "research_offer" and goal:
        return goal, task_type or "research"
    if kind == "tidy_offer" and ctx.get("folder"):
        return goal or f"organize and tidy files in {ctx['folder']}", task_type or "interactive"
    if kind == "debug_offer" and ctx.get("autonomous"):
        project = ctx.get("project") or ""
        return goal or f"investigate the failing build{' in ' + project if project else ''}", task_type or "research"
    if goal and (ctx.get("action_kind") == "task" or kind == "autonomous_task"):
        return goal, task_type
    return None


def _permission_ok_for(suggestion: Suggestion) -> bool:
    if suggestion.action_kind != "task" or not suggestion.task_goal:
        return True
    try:
        from nikki.agent import control

        ok, _perm, _refusal = control._check_permission(suggestion.task_goal, suggestion.task_type)
        return bool(ok)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("mind.triggers:286", _nikki_exc)
        return False


def execute_suggestion(
    state,
    kind: str,
    context: dict | None = None,
    *,
    confirmed: bool = True,
    browser=None,
    source: str | None = None,
) -> dict:
    """Unified execution hook for accepted or autonomous Mind suggestions:
    routes to speech (`prep_text`), `TaskRunner` (`control.start`), multi-step
    `everyday.run_steps`, or single `REGISTRY` intents while respecting
    permission gates and confirmation rules."""
    from nikki.core import orchestrator
    from nikki.core.intents import REGISTRY, Risk

    ctx = dict(context or {})
    src = source or f"suggestion:{kind}"

    if kind == "meeting_prep":
        text = prep_text(state, ctx.get("meeting", "your meeting"), ctx.get("project") or None)
        orchestrator._speak_with_reason(state, text, reason="I said that because you wanted a prep for your meeting.", source=src)
        return {"mode": "speech", "ok": True, "text": text}

    task = task_for(kind, ctx)
    if task is not None:
        goal, task_type = task
        needs_confirm = bool(ctx.get("requires_confirm")) and not confirmed
        ok, msg = orchestrator.start_autonomous_task(
            state,
            goal,
            kind=task_type,
            source=src,
            confirmed=not needs_confirm and confirmed,
        )
        return {"mode": "task", "ok": ok, "message": msg, "goal": goal, "task_type": task_type}

    steps = steps_for(kind, ctx)
    if steps:
        res = orchestrator.run_everyday_steps(
            state,
            steps,
            source=src,
            browser=browser,
            confirmed=confirmed and not bool(ctx.get("requires_confirm")),
        )
        res.setdefault("mode", "steps")
        return res

    command = command_for(kind, ctx)
    if command:
        matched = REGISTRY.match(command)
        if matched is None:
            return {"mode": "intent", "ok": False, "detail": "no_match"}
        intent, info = matched
        if intent.risk == Risk.HIGH:
            orchestrator._speak_with_reason(
                state,
                "I can't do that one myself.",
                reason="I said that because the suggested action is restricted.",
                source="safety",
            )
            return {"mode": "intent", "ok": False, "detail": "high_risk"}
        if intent.risk == Risk.MEDIUM and not confirmed:
            threads_store = getattr(state, "threads", None)
            if threads_store is None:
                return {"mode": "intent", "ok": False, "detail": "confirm_required"}
            from nikki.ai import threads

            question = REGISTRY.confirm_question(intent, command, info) or f"Should I {intent.description or intent.name.lower().replace('_', ' ')}?"
            threads_store.open(
                threads.CONFIRM,
                question,
                context={"pending_intent": intent.name, "text": command, "source": src, "match_info": info},
            )
            orchestrator._speak_with_reason(state, question, reason="I asked first because that action needs your OK.", source="confirm")
            return {"mode": "intent", "ok": False, "status": "confirm_pending", "question": question}
        res = REGISTRY.dispatch(state, command, browser=browser, source=src, confirmed=confirmed)
        return {"mode": "intent", "ok": bool(res is not None and getattr(res, "ok", True)), "result": res}

    return {"mode": "noop", "ok": False}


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
    free_min = 0 if planned_open else _free_minutes(now, agenda, prefs.work_end)
    research_goal = None
    if not planned_open and free_min >= _RESEARCH_MIN_FREE and open_items:
        try:
            from nikki.mind import decide

            for item in open_items:
                plan = decide.decide_action(item["text"], allow_autonomous=False, check_permissions=True)
                if plan.mode == "task" and plan.task_kind == "research" and plan.permission_ok:
                    research_goal = plan.goal
                    break
        except Exception:
            research_goal = None
    tidy_folder: str | None = None
    tidy_count = 0
    try:
        from pathlib import Path
        from nikki.core import permissions

        if permissions.is_granted("personal_info"):
            raw_dir = getattr(state, "tidy_dir", None)
            folder_path = Path(raw_dir) if raw_dir is not None else (Path.home() / "Downloads")
            if folder_path.is_dir():
                tidy_folder = folder_path.name
                tidy_count = sum(
                    1
                    for p in folder_path.iterdir()
                    if not p.name.startswith(".") and p.name.lower() not in ("desktop.ini", "thumbs.db")
                )
    except Exception:
        tidy_folder, tidy_count = None, 0

    return SuggestionContext(
        now=now, situation=getattr(state, "situation", None), meetings=agenda,
        planned_unfinished=planned_open,
        learning_topic=topic, learning_covered_today=done_today,
        free_minutes_now=free_min,
        work_start=prefs.work_start, work_end=prefs.work_end, open_task_texts=[i["text"] for i in open_items],
        tracked_projects=tracked, horizon_goals=horizon, project_last_active=last_active,
        research_goal=research_goal,
        tidy_folder=tidy_folder,
        tidy_file_count=tidy_count,
    )


def _thread_context_for(sid: str, suggestion: Suggestion) -> dict:
    ctx = {"suggestion": sid, "kind": suggestion.kind, **dict(suggestion.extra)}
    if suggestion.action_kind != "intent":
        ctx["action_kind"] = suggestion.action_kind
    if suggestion.steps:
        ctx["steps"] = [list(s) for s in suggestion.steps]
    if suggestion.task_goal:
        ctx["task_goal"] = suggestion.task_goal
    if suggestion.task_type:
        ctx["task_type"] = suggestion.task_type
    if suggestion.requires_confirmation:
        ctx["requires_confirm"] = True
    return ctx


def _proposal_data_for(sid: str, suggestion: Suggestion) -> dict:
    data: dict = {"suggestion": sid, "evidence": suggestion.why, "kind": suggestion.kind}
    if suggestion.action_kind != "intent":
        data["action_kind"] = suggestion.action_kind
    return data


def run_tick(state, now: datetime | None = None) -> Suggestion | None:
    """The 60 s tick: sweep stale rows, work out what is due and queue the one
    suggestion the log allows as a normal agenda proposal (so the speak-or-not
    gate still decides when it is said), or launch an allowed autonomous
    proactive workflow when guards and permissions permit."""
    from nikki.ai import threads
    from nikki.core import orchestrator
    from nikki.mind.suggestions import ACCEPTED

    log, queue = getattr(state, "suggestions", None), getattr(state, "agenda", None)
    if log is None or queue is None:
        return None
    now = now or datetime.now()
    stamp = now.timestamp()
    log.sweep(stamp)
    controls = getattr(state, "user_controls", None)
    factor = controls.quip_interval_factor() if controls is not None else 1.0
    candidates = [s for s in consider(build_context(state, now)) if _permission_ok_for(s)]
    chosen = pick(candidates, log, stamp, factor)
    if chosen is None:
        return None

    sid = log.record_proposed(chosen, stamp)
    thread_ctx = _thread_context_for(sid, chosen)

    if chosen.autonomous and not chosen.requires_confirmation:
        guards_ok, _reason = orchestrator.proactive_guards_ok(
            state, stamp, allow_during_focus=(chosen.kind == "debug_offer")
        )
        if guards_ok and _permission_ok_for(chosen):
            res = execute_suggestion(state, chosen.kind, thread_ctx, confirmed=True, source=f"proactive:{chosen.kind}")
            if res.get("ok"):
                log.mark_shown(sid, stamp)
                log.record_outcome(sid, ACCEPTED)
                return chosen

    queue.propose(
        chosen.kind, chosen.text, chosen.urgency, chosen.ttl_s, now=stamp,
        data=_proposal_data_for(sid, chosen),
        thread=(threads.SUGGESTION, thread_ctx),
    )
    return chosen


def propose_or_run(
    state,
    suggestion: Suggestion,
    now: datetime | None = None,
    *,
    confirmed: bool = False,
) -> dict:
    """Propose or launch a proactive Mind `Suggestion` (multi-step Everyday
    workflow or TaskRunner goal) while respecting `SuggestionLog` restraint,
    quiet-hours/focus guards, permission gates, and confirmation rules."""
    from nikki.ai import threads
    from nikki.core import orchestrator
    from nikki.mind.suggestions import ACCEPTED

    dt = now or datetime.now()
    stamp = dt.timestamp()
    log = getattr(state, "suggestions", None)
    if log is not None:
        controls = getattr(state, "user_controls", None)
        factor = controls.quip_interval_factor() if controls is not None else 1.0
        blocked = log.blocked(suggestion.kind, stamp, suggestion.key, factor)
        if blocked is not None:
            return {"status": "blocked", "ok": False, "reason": blocked}

    if not _permission_ok_for(suggestion):
        return {"status": "denied", "ok": False, "reason": "permission_denied"}

    guards_ok, guard_reason = orchestrator.proactive_guards_ok(
        state, stamp, allow_during_focus=(suggestion.kind == "debug_offer")
    )
    if not guards_ok:
        return {"status": "held", "ok": False, "reason": guard_reason}

    sid = log.record_proposed(suggestion, stamp) if log is not None else ""
    thread_ctx = _thread_context_for(sid, suggestion)

    if confirmed or (suggestion.autonomous and not suggestion.requires_confirmation):
        res = execute_suggestion(state, suggestion.kind, thread_ctx, confirmed=True, source=f"proactive:{suggestion.kind}")
        if log is not None and sid and res.get("ok"):
            log.mark_shown(sid, stamp)
            log.record_outcome(sid, ACCEPTED)
        return {"status": "ran" if res.get("ok") else "failed", **res}

    queue = getattr(state, "agenda", None)
    if queue is not None and suggestion.text:
        queue.propose(
            suggestion.kind,
            suggestion.text,
            suggestion.urgency,
            suggestion.ttl_s,
            now=stamp,
            data=_proposal_data_for(sid, suggestion) if sid else {"evidence": suggestion.why, "kind": suggestion.kind},
            thread=(threads.SUGGESTION, thread_ctx),
        )
        return {"status": "proposed", "ok": True, "suggestion": sid}

    return execute_suggestion(state, suggestion.kind, thread_ctx, confirmed=False, source=f"proactive:{suggestion.kind}")


def propose_logged(state, kind: str, text: str, urgency: float, ttl_s: float, evidence: str,
                   thread_kind: str, gesture: str | None = None, now: float | None = None) -> bool:
    """For offers that already have their own cadence (the break timer, the
    long-session watcher): keep that cadence, but record the outcome and honour
    restraint and the mutes. Falls back to a plain proposal when there is no
    log. Returns whether it was queued."""
    import time
    from nikki.core import orchestrator

    queue = getattr(state, "agenda", None)
    if queue is None:
        return False
    stamp = time.time() if now is None else now
    guards_ok, _guard_reason = orchestrator.proactive_guards_ok(state, stamp, allow_during_focus=False)
    if not guards_ok:
        return False
    log = getattr(state, "suggestions", None)
    data: dict = {}
    context: dict = {}
    if log is not None:
        controls = getattr(state, "user_controls", None)
        factor = controls.quip_interval_factor() if controls is not None else 1.0
        log.sweep(stamp)
        if log.blocked(kind, stamp, None, factor) is not None:
            return False
        sid = log.record_proposed(Suggestion(kind, text, urgency, (evidence,), ttl_s=ttl_s), stamp)
        data = {"suggestion": sid, "evidence": evidence, "kind": kind}
        context = {"suggestion": sid, "kind": kind}
    queue.propose(kind, text, urgency, ttl_s, now=stamp, thread=(thread_kind, context), data=data, gesture=gesture)
    return True
