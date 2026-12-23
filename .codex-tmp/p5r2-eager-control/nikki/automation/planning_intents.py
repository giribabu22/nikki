"""Voice commands for planning (P6 of docs/NIKKI_INTELLIGENCE_PLAN.md): goals,
work preferences, the day plan, weekly review and recommendations. Kept apart
from command_intents.py so that module stops growing; registered from
commands.py the same way.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from nikki.core.intents import ActionResult, Intent, REGISTRY, Risk
from nikki.interaction import tts
from nikki.companion import meetings
from nikki.ai import context as context_module
from nikki.mind import activity, day_plan, decide, digests as digests_mod, insights, recall, tasks, user_goals, work_prefs
from nikki.mind import projects as projects_mod
from nikki.mind import suggestions as suggestions_mod

_SET_GOAL_RE = re.compile(
    r"^(?:my (?P<h1>weekly|monthly|long[- ]term|career) goal is"
    r"|my goal (?:for |this |for this |for the )?(?P<h2>week|month) is"
    r"|my (?:main |big )?goal is) (?:to )?(?P<goal>.+)$"
)
_SET_GOAL_ORIGINAL_RE = re.compile(r"\bgoal (?:for |this |for this |for the )?(?:week |month )?is (?:to )?(?P<goal>.+)$", re.I)
_ACHIEVE_GOAL_RE = re.compile(r"^(?:i )?(?:finished|achieved|completed|reached) my goal (?P<q>.+)$")
_DROP_GOAL_RE = re.compile(r"^(?:drop|cancel|forget) my goal (?P<q>.+)$")
_TRACK_RE = re.compile(r"^(?:track|follow) (?:the )?project (?P<name>.+)$|^start tracking (?:the )?(?:project )?(?P<name2>.+)$")
_UNTRACK_RE = re.compile(r"^(?:stop tracking|untrack|stop following) (?:the )?(?:project )?(?P<name>.+)$")
_PHASE_RE = re.compile(r"^(?:project )?(?P<name>[\w.-]+) is in (?:the )?(?P<phase>[\w .-]+?) phase$")
_STATUS_RE = re.compile(
    r"^(?:where is|how is|how's|project status for|status of|what should i do next (?:on|in|for)) "
    r"(?:the )?(?:project )?(?P<name>[\w.-]+?)(?: project)?(?: at| going| doing)?$"
)
_MOVE_TASK_RE =re.compile(r"^(?:move|push|postpone|defer) (?:the )?(?P<q>.+?) to tomorrow$")


def _goals(state):
    return getattr(state, "goals", None)


def register(cmd_mod: Any) -> None:
    def _handle_set_goal(state, text, match_info=None, **_kw):
        info = match_info or {}
        horizon = user_goals.horizon_from(info.get("h1") or info.get("h2"))
        said = _SET_GOAL_ORIGINAL_RE.search(text)
        goal_text = (said.group("goal") if said else info.get("goal") or "").strip(" .")
        store = _goals(state)
        if store is None or not goal_text:
            tts.say("What's the goal?")
            return ActionResult(intent="SET_USER_GOAL", ok=False)
        goal = store.set(horizon, goal_text)
        label = {"week": "this week", "month": "this month", "long": "long term"}[goal.horizon]
        tts.say(f"Got it. Your goal {label}: {goal.text}. I'll check in on it.")
        cmd_mod._action_done(state, "set_goal", goal.text)
        return ActionResult(intent="SET_USER_GOAL", detail=goal.text, is_action=False)

    def _handle_goals_status(state, text, **_kw):
        store = _goals(state)
        tts.say(user_goals.describe_goals(store, getattr(state, "notes", None)) if store is not None else "I don't have any goals saved.")
        return ActionResult(intent="USER_GOALS_STATUS")

    def _handle_achieve_goal(state, text, match_info=None, **_kw):
        store = _goals(state)
        goal = store.achieve((match_info or {}).get("q", "")) if store is not None else None
        if goal is None:
            tts.say("I couldn't find that goal.")
        else:
            digests = getattr(state, "digests", None)
            if digests is not None:
                digests.add_accomplishment(f"the goal {goal.text}")
            tts.perform(f"Goal achieved: {goal.text}. Well done!", "proud")
        return ActionResult(intent="ACHIEVE_GOAL", ok=goal is not None)

    def _handle_drop_goal(state, text, match_info=None, **_kw):
        store = _goals(state)
        goal = store.drop((match_info or {}).get("q", "")) if store is not None else None
        tts.say(f"Okay, I've dropped the goal: {goal.text}." if goal else "I couldn't find that goal.")
        return ActionResult(intent="DROP_GOAL", ok=goal is not None)

    def _handle_set_hours(state, text, **_kw):
        hours = work_prefs.parse_work_hours(text)
        if hours is None:
            tts.say("Which hours? For example, say my work hours are 9 to 5.")
            return ActionResult(intent="SET_WORK_HOURS", ok=False)
        prefs = work_prefs.load()
        prefs.work_start, prefs.work_end = hours
        work_prefs.save(prefs)
        tts.say(f"Okay. {work_prefs.describe(prefs)}")
        return ActionResult(intent="SET_WORK_HOURS")

    def _handle_set_break(state, text, **_kw):
        minutes = work_prefs.parse_break_every(text)
        if minutes is None:
            tts.say("Break how often? For example, say take a break every 60 minutes.")
            return ActionResult(intent="SET_BREAK_EVERY", ok=False)
        prefs = work_prefs.load()
        prefs.break_every_min = minutes
        work_prefs.save(prefs)
        tts.say(f"Okay. {work_prefs.describe(prefs)}")
        return ActionResult(intent="SET_BREAK_EVERY")

    def _handle_work_prefs(state, text, **_kw):
        tts.say(work_prefs.describe(work_prefs.load()))
        return ActionResult(intent="WORK_PREFS")

    def _handle_plan_today(state, text, **_kw):
        now = datetime.now()
        notes = getattr(state, "notes", None)
        open_tasks = tasks.pending(notes) if notes is not None else []
        goals = _goals(state)
        words = goals.goal_words() if goals is not None else set()
        linked = (lambda t: bool(recall._keywords(t.text) & words)) if words else None
        plan = day_plan.build_plan(now, meetings.all_today_agenda(now), open_tasks, work_prefs.load(), linked)
        store = getattr(state, "plan_store", None)
        if store is not None:
            store.save(plan)
        tts.say(day_plan.describe_plan(plan, now))
        bus = getattr(state, "bus", None)
        if bus is not None:
            bus.publish("open_day_view")
        titles = "; ".join(b.title for b in plan.blocks if b.kind == "task")
        if titles:
            cmd_mod._action_done(state, "plan_today", titles[:200])
        return ActionResult(intent="PLAN_TODAY_NOW")

    def _handle_move_task(state, text, match_info=None, **_kw):
        notes = getattr(state, "notes", None)
        query = ((match_info or {}).get("q") or "").strip()
        item = next(
            (i for i in reversed(notes.pending_todos() if notes is not None else []) if query and query in i["text"].lower()),
            None,
        )
        if item is None:
            tts.say(f"I didn't find an open to-do matching {query}.")
            return ActionResult(intent="MOVE_TASK", ok=False)
        notes.update_todo(item["id"], due=(datetime.now().date() + timedelta(days=1)).isoformat())
        store = getattr(state, "plan_store", None)
        if store is not None:
            store.discard(item["id"])
        tts.say(f"Moved {item['text']} to tomorrow.")
        return ActionResult(intent="MOVE_TASK")

    def _handle_weekly_review(state, text, **_kw):
        summary = insights.weekly(
            getattr(state, "digests", None),
            getattr(state, "notes", None),
            _goals(state),
            datetime.now(),
            getattr(state, "learning", None),
            journal=getattr(state, "journal", None),
        )
        tts.say(insights.describe_weekly(summary))
        return ActionResult(intent="WEEKLY_REVIEW")

    def _handle_recommend(state, text, **_kw):
        notes, goals = getattr(state, "notes", None), _goals(state)
        words = goals.goal_words() if goals is not None else set()
        linked = (lambda t: bool(recall._keywords(t.text) & words)) if words else None
        rec = decide.recommend_next(tasks.pending(notes) if notes is not None else [], datetime.now().date(), linked)
        tts.say(decide.describe_recommendation(rec))
        return ActionResult(intent="RECOMMEND_NEXT")

    def _handle_time_check(state, text, **_kw):
        now = datetime.now()
        store, journal = getattr(state, "digests", None), getattr(state, "journal", None)
        today = digests_mod.build_digest(journal, now.date(), now.timestamp()) if journal is not None else None
        if today is None:
            tts.say("I don't have enough recorded today to say.")
            return ActionResult(intent="TIME_CHECK")
        pick = "project_minutes" if today.get("project_minutes") else "app_minutes"
        earlier = []
        for back in range(1, 8):
            digest = store.load(now.date() - timedelta(days=back)) if store is not None else None
            if digest:
                earlier.append(digest.get(pick) or {})
        tts.say(decide.time_check(today.get(pick) or {}, earlier) or "Nothing stands out. Your time looks spread about as usual.")
        return ActionResult(intent="TIME_CHECK")

    def _handle_track(state, text, match_info=None, **_kw):
        registry = getattr(state, "projects", None)
        info = match_info or {}
        name = (info.get("name") or info.get("name2") or "").strip()
        project = registry.track(name) if registry is not None and name else None
        if project is None:
            tts.say(f"I couldn't find a folder called {name} in your projects folder.")
            return ActionResult(intent="TRACK_PROJECT", ok=False)
        tts.say(f"Okay, I'll follow {project.name}. I only look at its branch, how many files changed and the last commit, never your files.")
        return ActionResult(intent="TRACK_PROJECT")

    def _handle_untrack(state, text, match_info=None, **_kw):
        registry = getattr(state, "projects", None)
        name = ((match_info or {}).get("name") or "").strip()
        ok = bool(registry is not None and registry.untrack(name))
        tts.say(f"Okay, I've stopped following {name}." if ok else f"I wasn't following {name}.")
        return ActionResult(intent="UNTRACK_PROJECT", ok=ok)

    def _handle_set_phase(state, text, match_info=None, **_kw):
        registry = getattr(state, "projects", None)
        info = match_info or {}
        ok = bool(registry is not None and registry.set_phase(info.get("name", ""), info.get("phase", "")))
        tts.say(f"Got it, {info.get('name')} is in the {info.get('phase')} phase." if ok
                else "I can only note a phase for a project I'm following. Say track project, then its name.")
        return ActionResult(intent="SET_PROJECT_PHASE", ok=ok)

    def _handle_project_status(state, text, match_info=None, **_kw):
        name = ((match_info or {}).get("name") or "").strip()
        registry = getattr(state, "projects", None)
        tracked = registry.get(name) if registry is not None else None
        folder_case = {n.lower(): n for n in context_module.project_roots()}
        label = tracked.name if tracked else folder_case.get(name.lower(), name)
        notes = getattr(state, "notes", None)
        journal = getattr(state, "journal", None)
        build_failing = False
        if journal is not None:
            build_failing = activity.last_build_failed(journal.since(6 * 3600.0))
        git = projects_mod.signals_for(registry, label) if registry is not None else None
        open_tasks = projects_mod.project_tasks(notes, label)
        knowledge = projects_mod.project_knowledge(getattr(state, "semantic_memory", None), label)
        goals = _goals(state)
        words = goals.goal_words() if goals is not None else set()
        linked = (lambda t: bool(recall._keywords(t.text) & words)) if words else None
        steps = projects_mod.next_steps(label, open_tasks, git, build_failing, goal_linked=linked)
        said = projects_mod.describe_project(label, tracked.phase if tracked else None, git, open_tasks, knowledge, steps, build_failing)
        if tracked is None:
            said += f" I'm not following its git state; say track project {label} if you want that."
        tts.say(said)
        return ActionResult(intent="PROJECT_STATUS")

    def _handle_suggested_tasks(state, text, **_kw):
        items = state.proposed_tasks.list() if getattr(state, "proposed_tasks", None) is not None else []
        tts.say(("I picked up " + "; ".join(items[:5]) + ". Say add the suggested tasks to keep them, or clear them.")
                if items else "I haven't picked up any tasks I'm unsure about.")
        return ActionResult(intent="SUGGESTED_TASKS")

    def _handle_accept_tasks(state, text, **_kw):
        store, notes = getattr(state, "proposed_tasks", None), getattr(state, "notes", None)
        n = store.accept_all(notes) if store is not None and notes is not None else 0
        tts.say(f"Added {n} task{'s' if n != 1 else ''} to your to-do list." if n else "There's nothing suggested to add.")
        return ActionResult(intent="ACCEPT_SUGGESTED_TASKS")

    def _handle_clear_tasks(state, text, **_kw):
        n = state.proposed_tasks.clear() if getattr(state, "proposed_tasks", None) is not None else 0
        tts.say(f"Cleared {n} suggested task{'s' if n != 1 else ''}." if n else "There's nothing suggested to clear.")
        return ActionResult(intent="CLEAR_SUGGESTED_TASKS")

    def _status_matcher(text):
        match = _STATUS_RE.match(text.strip().lower())
        if not match:
            return None
        known = {n.lower() for n in context_module.project_roots()}
        name = match.group("name").strip()
        return {"name": name} if name in known else None

    def _handle_stop_suggesting(state, text, **_kw):
        log = getattr(state, "suggestions", None)
        kind = log.last_shown_kind() if log is not None else None
        if kind is None:
            tts.say("I haven't suggested anything yet that I could stop.")
            return ActionResult(intent="STOP_SUGGESTING", ok=False)
        log.mute_kind(kind)
        tts.say(f"Okay, no more {kind.replace('_', ' ')} suggestions for a week.")
        return ActionResult(intent="STOP_SUGGESTING")

    def _handle_stop_all(state, text, **_kw):
        log = getattr(state, "suggestions", None)
        if log is not None:
            log.set_muted_all(True)
        tts.say("Okay, I'll stop making suggestions until you say resume suggestions.")
        return ActionResult(intent="STOP_ALL_SUGGESTIONS")

    def _handle_resume(state, text, **_kw):
        log = getattr(state, "suggestions", None)
        if log is not None:
            log.set_muted_all(False)
        tts.say("Okay, I'll make suggestions again, and I'll still back off when you turn them down.")
        return ActionResult(intent="RESUME_SUGGESTIONS")

    def _handle_helpfulness(state, text, **_kw):
        log = getattr(state, "suggestions", None)
        tts.say(suggestions_mod.describe_report(log.report(30)) if log is not None else "I haven't made any suggestions yet.")
        return ActionResult(intent="SUGGESTION_REPORT")

    def _report(state, builder):
        summary = builder(getattr(state, "digests", None), getattr(state, "notes", None), _goals(state), datetime.now(),
                          getattr(state, "learning", None))
        tts.say(insights.describe(summary))

    def _handle_daily_report(state, text, **_kw):
        _report(state, insights.daily)
        return ActionResult(intent="DAILY_REPORT")

    def _handle_monthly_review(state, text, **_kw):
        _report(state, insights.monthly)
        return ActionResult(intent="MONTHLY_REVIEW")

    def _handle_dashboard(state, text, **_kw):
        bus = getattr(state, "bus", None)
        if bus is not None:
            bus.publish("open_dashboard")
        tts.say("Here's your reflection window: today, this week and this month.")
        return ActionResult(intent="SHOW_DASHBOARD")

    def reg(name, description, matcher, handler, priority=73, risk=Risk.LOW):
        REGISTRY.register(Intent(name=name, description=description, risk=risk, priority=priority,
                                 category="Planning", matcher=matcher, handler=handler))

    reg("SET_USER_GOAL", "Set a week, month or long-term goal", _SET_GOAL_RE, _handle_set_goal)
    reg("USER_GOALS_STATUS", "Say your goals and progress",
        ["how are my goals", "what are my goals", "goal progress", "how am i doing on my goals"], _handle_goals_status)
    reg("ACHIEVE_GOAL", "Mark a goal achieved", _ACHIEVE_GOAL_RE, _handle_achieve_goal)
    reg("DROP_GOAL", "Drop a goal", _DROP_GOAL_RE, _handle_drop_goal, priority=74)
    reg("SET_WORK_HOURS", "Set your work hours", lambda t: work_prefs.parse_work_hours(t) is not None, _handle_set_hours)
    reg("SET_BREAK_EVERY", "Set how often you take breaks", lambda t: work_prefs.parse_break_every(t) is not None, _handle_set_break)
    reg("PLAN_TODAY_NOW", "Plan what is left of today",
        ["help me plan today", "plan my day", "plan today", "plan my afternoon", "re plan my day", "replan my day"], _handle_plan_today, priority=74)
    reg("WEEKLY_REVIEW", "Review the week", ["weekly review", "review my week", "how was my week", "how did my week go"], _handle_weekly_review)
    reg("RECOMMEND_NEXT", "Recommend what to work on next",
        ["what should i work on next", "what should i do next", "what should i prioritize", "what should i prioritise", "what should i focus on"],
        _handle_recommend)
    reg("TIME_CHECK", "Say whether one thing is taking too much time",
        ["am i spending too much time", "have i spent too long", "too much time on this"], _handle_time_check)
    reg("TRACK_PROJECT", "Follow a project's git state", _TRACK_RE, _handle_track)
    reg("UNTRACK_PROJECT", "Stop following a project", _UNTRACK_RE, _handle_untrack)
    reg("SET_PROJECT_PHASE", "Note which phase a project is in", _PHASE_RE, _handle_set_phase)
    reg("PROJECT_STATUS", "Where a project stands and what to do next", _status_matcher, _handle_project_status, priority=75)
    reg("SUGGESTED_TASKS", "Read the tasks I picked up from conversation",
        ["what tasks did you pick up", "show suggested tasks", "review suggested tasks"], _handle_suggested_tasks)
    reg("ACCEPT_SUGGESTED_TASKS", "Add the suggested tasks", ["add the suggested tasks", "accept suggested tasks", "accept the suggested tasks"], _handle_accept_tasks)
    reg("CLEAR_SUGGESTED_TASKS", "Dismiss the suggested tasks", ["clear suggested tasks", "dismiss suggested tasks", "clear the suggested tasks"], _handle_clear_tasks)
    reg("STOP_SUGGESTING", "Stop the kind of suggestion I just made",
        ["stop suggesting that", "don't suggest that again", "do not suggest that again", "stop offering that"], _handle_stop_suggesting, priority=80)
    reg("STOP_ALL_SUGGESTIONS", "Stop all suggestions", ["stop all suggestions", "stop making suggestions", "no more suggestions"], _handle_stop_all, priority=80)
    reg("RESUME_SUGGESTIONS", "Resume suggestions", ["resume suggestions", "start making suggestions again"], _handle_resume, priority=80)
    reg("SUGGESTION_REPORT", "Say how my suggestions have gone",
        ["how helpful are your suggestions", "how are your suggestions going", "were your suggestions helpful"], _handle_helpfulness)
    reg("DAILY_REPORT", "Report on today so far", ["daily report", "how did today go", "my day so far", "today's report"], _handle_daily_report)
    reg("MONTHLY_REVIEW", "Review the month", ["monthly review", "how was my month", "review my month"], _handle_monthly_review)
    reg("SHOW_DASHBOARD", "Open the reflection dashboard", ["show my dashboard", "open my dashboard", "open the dashboard", "show the dashboard"], _handle_dashboard)
    reg("MOVE_TASK", "Move a to-do to tomorrow", _MOVE_TASK_RE, _handle_move_task)
    reg("WORK_PREFS", "Say your work hours", ["when do i work", "what are my work hours", "what are my work preferences"], _handle_work_prefs)
