"""Recommendations (P6.8 of docs/NIKKI_INTELLIGENCE_PLAN.md): "what should I
work on next?" answered with reasons, alternatives and how unsure she is --
never as an order, and never from anything but the user's own tasks and goals.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from nikki.ai.session_journal import describe_minutes
from nikki.mind import tasks as tasks_mod
from nikki.mind.tasks import Task

_CLOSE_CALL = 0.75
_MAX_WORKFLOW_STEPS = 3
_STEP_SPLIT_RE = re.compile(r"\s*(?:;\s*|,\s*then\s+|\bthen\b|\band\s+then\b)\s*", re.IGNORECASE)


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


@dataclass(frozen=True)
class ProactivePlan:
    """How a recommended task or proactive Mind action should execute:
    plain speech, a single intent, multi-step everyday.run_steps, or TaskRunner."""

    mode: str
    command: str | None = None
    steps: tuple[tuple[str, str], ...] = ()
    goal: str | None = None
    task_kind: str | None = None
    requires_confirmation: bool = True
    permission_ok: bool = True
    permission_missing: str = ""
    reason: str = ""


def _target_text(target: str | Task | Recommendation | None) -> str:
    if isinstance(target, Recommendation):
        return target.option.text.strip()
    if isinstance(target, Task):
        return target.text.strip()
    return str(target or "").strip()


def _split_compound_steps(text: str, registry) -> tuple[tuple[str, str], ...]:
    """Split explicit sequential clauses into Everyday (intent, command) steps
    when every clause matches a registered intent and the whole text isn't a
    single higher-priority intent."""
    parts = [p.strip(" .") for p in _STEP_SPLIT_RE.split(text) if p.strip(" .")]
    if len(parts) < 2 and " and " in text.lower() and registry.match(text) is None:
        parts = [p.strip(" .") for p in re.split(r"\s+\band\b\s+", text, flags=re.IGNORECASE) if p.strip(" .")]
    if len(parts) < 2 or len(parts) > _MAX_WORKFLOW_STEPS:
        return ()
    steps: list[tuple[str, str]] = []
    for part in parts:
        matched = registry.match(part)
        if matched is None:
            return ()
        steps.append((matched[0].name, part))
    return tuple(steps)


def _task_plan(
    goal_text: str,
    kind: str,
    *,
    allow_autonomous: bool,
    check_permissions: bool,
    control,
) -> ProactivePlan:
    if check_permissions:
        perm_ok, missing, refusal = control._check_permission(goal_text, kind)
    else:
        perm_ok, missing, refusal = True, "", ""
    auto_ok = bool(allow_autonomous and kind == "research" and perm_ok)
    return ProactivePlan(
        mode="task",
        goal=goal_text,
        task_kind=kind,
        requires_confirmation=not auto_ok,
        permission_ok=perm_ok,
        permission_missing=missing,
        reason=refusal or f"TaskRunner {kind} workflow",
    )


def decide_action(
    target: str | Task | Recommendation | None,
    *,
    allow_autonomous: bool = False,
    check_permissions: bool = True,
) -> ProactivePlan:
    """Classify a task, recommendation, or cue into speech, a single intent,
    multi-step everyday.run_steps, or an autonomous TaskRunner goal."""
    text = _target_text(target)
    if not text:
        return ProactivePlan("speech", requires_confirmation=False, reason="")

    from nikki.agent import control, goals
    from nikki.core.intents import REGISTRY, Risk

    parsed = goals.parse(text, allow_llm=False)
    if parsed.domain in ("web", "files", "apps", "hybrid"):
        goal_text = (parsed.text or text).strip()
        kind = "interactive" if parsed.domain in ("files", "apps", "hybrid") else control.task_kind(goal_text)
        return _task_plan(goal_text, kind, allow_autonomous=allow_autonomous, check_permissions=check_permissions, control=control)

    steps = _split_compound_steps(text, REGISTRY)
    if steps:
        risks = []
        for _intent_name, cmd in steps:
            matched = REGISTRY.match(cmd)
            if matched is not None:
                risks.append(matched[0].risk)
        has_high = any(r == Risk.HIGH for r in risks)
        needs_confirm = has_high or any(r == Risk.MEDIUM for r in risks) or not allow_autonomous
        return ProactivePlan(
            mode="steps",
            steps=steps,
            requires_confirmation=needs_confirm,
            permission_ok=not has_high,
            reason="Multi-step everyday workflow",
        )

    matched = REGISTRY.match(text)
    if matched is not None:
        intent, info = matched
        if intent.name == "AGENT_TASK":
            goal_text = str((info or {}).get("goal") or text).strip()
            kind = str((info or {}).get("kind") or "").strip() or (
                "interactive" if goals.parse(goal_text, allow_llm=False).domain in ("files", "apps", "hybrid") else control.task_kind(goal_text)
            )
            return _task_plan(goal_text, kind, allow_autonomous=allow_autonomous, check_permissions=check_permissions, control=control)
        is_high = intent.risk == Risk.HIGH
        needs_confirm = is_high or intent.risk == Risk.MEDIUM or not allow_autonomous
        return ProactivePlan(
            mode="intent",
            command=text,
            requires_confirmation=needs_confirm,
            permission_ok=not is_high,
            reason=f"Intent {intent.name}",
        )

    return ProactivePlan("speech", requires_confirmation=False, reason=text)


def recommend_action(
    open_tasks: list[Task],
    today: date,
    goal_linked=None,
    *,
    allow_autonomous: bool = False,
    check_permissions: bool = True,
) -> tuple[Recommendation | None, ProactivePlan | None]:
    """Recommend what to work on next together with how Nikki could help execute it."""
    rec = recommend_next(open_tasks, today, goal_linked)
    if rec is None:
        return None, None
    return rec, decide_action(rec, allow_autonomous=allow_autonomous, check_permissions=check_permissions)
