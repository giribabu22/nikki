"""Recommendations (P6.8 of docs/NIKKI_INTELLIGENCE_PLAN.md): "what should I
work on next?" answered with reasons, alternatives and how unsure she is --
never as an order, and never from anything but the user's own tasks and goals.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from nikki.ai.session_journal import describe_minutes
from nikki.mind import tasks as tasks_mod
from nikki.mind.tasks import Task

_CLOSE_CALL = 0.75


@dataclass(frozen=True)
class Recommendation:
    option: Task
    reasons: tuple[str, ...]
    alternatives: tuple[Task, ...]
    uncertainty: str


def _reasons(task: Task, today: date, goal_linked: bool) -> list[str]:
    out = []
    if task.due is not None:
        days = (task.due - today).days
        if days < 0:
            out.append("it's overdue")
        elif days == 0:
            out.append("it's due today")
        elif days <= 2:
            out.append(f"it's due in {days} day{'s' if days != 1 else ''}")
    if task.priority == tasks_mod.HIGH:
        out.append("you marked it high priority")
    if task.carried_over:
        out.append(f"it has slipped {task.carried_over} day{'s' if task.carried_over != 1 else ''}")
    if goal_linked:
        out.append("it moves one of your goals")
    if task.estimate_min <= 20:
        out.append("it's quick")
    return out


def recommend_next(open_tasks: list[Task], today: date, goal_linked=None) -> Recommendation | None:
    """The task to do next, with why. None when there is nothing open."""
    if not open_tasks:
        return None
    goal_linked = goal_linked or (lambda _t: False)
    ranked = sorted(open_tasks, key=lambda t: (-tasks_mod.score(t, today, goal_linked(t)), t.estimate_min, t.text))
    top = ranked[0]
    reasons = _reasons(top, today, goal_linked(top))
    gap = tasks_mod.score(top, today, goal_linked(top)) - (
        tasks_mod.score(ranked[1], today, goal_linked(ranked[1])) if len(ranked) > 1 else 99.0
    )
    if not reasons:
        uncertainty = "Nothing has a due date, priority or goal behind it, so I'm mostly going by your list."
    elif gap < _CLOSE_CALL:
        uncertainty = "It's a close call between the first two."
    else:
        uncertainty = "I'm fairly sure."
    return Recommendation(top, tuple(reasons), tuple(ranked[1:3]), uncertainty)


def describe_recommendation(r: Recommendation | None) -> str:
    if r is None:
        return "You have nothing open on your to-do list, so you choose."
    why = " and ".join(r.reasons) if r.reasons else "it's first on your list"
    text = f"I'd start with {r.option.text}, because {why}."
    if r.alternatives:
        text += " Other candidates: " + ", ".join(t.text for t in r.alternatives) + "."
    return f"{text} {r.uncertainty}"


def time_check(today_minutes: dict[str, float], earlier_days: list[dict[str, float]], threshold_min: float = 120.0) -> str | None:
    """"Am I spending too much time on something?": the project or app that
    took more than `threshold_min` today and clearly more than the average of
    the days before. None when nothing stands out."""
    if not today_minutes:
        return None
    name = max(today_minutes, key=today_minutes.get)
    minutes = today_minutes[name]
    if minutes < threshold_min:
        return None
    history = [d.get(name, 0.0) for d in earlier_days]
    average = sum(history) / len(history) if history else 0.0
    if history and average > 0 and minutes < 1.5 * average:
        return None
    usual = f", against about {describe_minutes(average)} on a usual day" if history and average else ""
    return f"You've spent {describe_minutes(minutes)} on {name} today{usual}. That may be right, but it's worth a glance at what else is waiting."
