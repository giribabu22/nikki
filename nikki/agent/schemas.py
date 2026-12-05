"""Shapes shared by the task runner, policy, approvals, adapters and verifier."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal, Mapping


class TaskStatus(str, Enum):
    CREATED = "created"
    PLANNING = "planning"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    PAUSED = "paused"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL = frozenset({TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED})

TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.CREATED: frozenset({TaskStatus.PLANNING, TaskStatus.CANCELLED, TaskStatus.FAILED}),
    TaskStatus.PLANNING: frozenset({TaskStatus.RUNNING, TaskStatus.FAILED, TaskStatus.CANCELLED}),
    TaskStatus.RUNNING: frozenset({
        TaskStatus.WAITING_APPROVAL, TaskStatus.PAUSED, TaskStatus.VERIFYING, TaskStatus.FAILED, TaskStatus.CANCELLED,
    }),
    TaskStatus.WAITING_APPROVAL: frozenset({
        TaskStatus.RUNNING, TaskStatus.PAUSED, TaskStatus.FAILED, TaskStatus.CANCELLED,
    }),
    TaskStatus.PAUSED: frozenset({TaskStatus.RUNNING, TaskStatus.CANCELLED, TaskStatus.FAILED}),
    TaskStatus.VERIFYING: frozenset({TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.RUNNING}),
    TaskStatus.COMPLETED: frozenset(),
    TaskStatus.FAILED: frozenset(),
    TaskStatus.CANCELLED: frozenset(),
}


class IllegalTransition(RuntimeError):
    pass


def check_transition(current: TaskStatus, new: TaskStatus) -> None:
    if new not in TRANSITIONS[current]:
        raise IllegalTransition(f"{current.value} -> {new.value} is not allowed")


class ActionClass(str, Enum):
    READ = "read"
    NAVIGATE = "navigate"
    INPUT = "input"
    CONSEQUENTIAL = "consequential"
    DESTRUCTIVE = "destructive"
    SYSTEM = "system"
    FORBIDDEN = "forbidden"


COMMITTING = frozenset({ActionClass.CONSEQUENTIAL, ActionClass.DESTRUCTIVE, ActionClass.SYSTEM})


class Verdict(str, Enum):
    VERIFIED = "verified"
    UNCERTAIN = "uncertain"
    FAILED = "failed"


@dataclass(frozen=True)
class AgentAction:
    adapter: Literal["browser", "windows"]
    tool: str
    args: Mapping[str, Any] = field(default_factory=dict)
    reason: str = ""


@dataclass(frozen=True)
class PolicyDecision:
    action_class: ActionClass
    allowed: bool
    needs_approval: bool
    reason: str
    category: str = ""


@dataclass
class ToolOutcome:
    ok: bool
    for_model: str
    data: dict = field(default_factory=dict)
    error: str | None = None


@dataclass(frozen=True)
class Verification:
    verdict: Verdict
    evidence: str
