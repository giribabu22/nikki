"""Adaptive task state and evidence. Only TaskRunner dispatches actions."""

from __future__ import annotations

import platform
import time
from dataclasses import asdict, dataclass
from enum import Enum

from nikki.agent import gateway
from nikki.agent.browser_session import AgentError
from nikki.agent.schemas import PlanStep, TaskStatus, Verdict


class Blocked(Exception):
    """A safe stop with a user-facing explanation."""


class Pending(Exception):
    """The observation is incomplete. Only another read is safe."""


class Phase(str, Enum):
    IDLE = "IDLE"
    TASK_UNDERSTANDING = "TASK_UNDERSTANDING"
    PLANNING = "PLANNING"
    OBSERVING = "OBSERVING"
    REASONING = "REASONING"
    ACTION_SELECTION = "ACTION_SELECTION"
    POLICY_CHECK = "POLICY_CHECK"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    RECOVERING = "RECOVERING"
    BLOCKED = "BLOCKED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


P = Phase
_NEXT = {
    P.IDLE: {P.TASK_UNDERSTANDING},
    P.TASK_UNDERSTANDING: {P.PLANNING},
    P.PLANNING: {P.OBSERVING},
    P.OBSERVING: {P.REASONING, P.VERIFYING, P.RECOVERING},
    P.REASONING: {P.ACTION_SELECTION, P.RECOVERING},
    P.ACTION_SELECTION: {P.POLICY_CHECK},
    P.POLICY_CHECK: {P.WAITING_FOR_APPROVAL, P.EXECUTING, P.RECOVERING},
    P.WAITING_FOR_APPROVAL: {P.EXECUTING, P.RECOVERING},
    P.EXECUTING: {P.OBSERVING},
    P.VERIFYING: {P.OBSERVING, P.RECOVERING, P.COMPLETED},
    P.RECOVERING: {P.OBSERVING},
}


@dataclass(frozen=True)
class Goal:
    intent: str
    final_state: str
    preconditions: tuple[str, ...]
    constraints: tuple[str, ...]
    outputs: tuple[str, ...]
    criteria: tuple[str, ...]
    risk: str
    applications: tuple[str, ...]


@dataclass(frozen=True)
class Subgoal:
    id: str
    depends_on: tuple[str, ...]
    requires: str
    expected: str
    estimate: int


@dataclass(frozen=True)
class Proposal:
    stage: str
    tool: str
    args: dict
    expected: str
    target: tuple = ()


def structural_view(data):
    """Allowlist trace fields. Even control names and IDs can contain secrets."""
    win = data.get("active_window") or {}
    return {
        "application": "Paint" if win.get("process", "").lower() == "mspaint.exe" else "other",
        "window_rect": win.get("rect"),
        "displays": data.get("monitors", []),
        "ui_tree": [
            {"type": e.get("control_type"), "bounds": e.get("rect"), "enabled": e.get("enabled")}
            for e in data.get("elements", ())
        ],
        "ocr_boxes": len(data.get("ocr_boxes", ())),
        "detections": len(data.get("detections", ())),
        "screenshot_ref": None,
        "image_size": data.get("screenshot_size"),
    }


class AdaptiveTask:
    retries = 3
    delay = 0.35

    def __init__(self, driver, emit):
        self.driver = driver
        self.emit = emit
        self.phase = P.IDLE
        self.skill = None
        self.steps = []
        self.last_capture = 0
        self.started = time.monotonic()
        self.cpu = time.process_time()
        self.trace = {
            "version": 1,
            "os": platform.system(),
            "version_os": platform.version(),
            "driver": driver.name,
            "events": [],
            "phases": [],
            "recoveries": 0,
            "recovered": 0,
            "observation_s": 0.0,
            "inference_s": 0.0,
            "incorrect_clicks": None,
            "unnecessary_actions": None,
        }
        self.move(P.TASK_UNDERSTANDING)

    def move(self, phase):
        if self.phase not in _NEXT or (
            phase not in _NEXT[self.phase] and phase not in {P.FAILED, P.BLOCKED, P.CANCELLED}
        ):
            raise RuntimeError(f"Invalid adaptive transition {self.phase} -> {phase}")
        self.phase = phase
        self.trace["phases"].append(phase.value)
        self.emit("adaptive_phase", phase=phase.value)

    def plan(self, skill):
        self.move(P.PLANNING)
        self.skill = skill
        self.trace.update(task=skill.goal.intent, graph=[asdict(node) for node in skill.graph])
        if not self.driver.available or not all(
            callable(getattr(self.driver, method, None)) for method in ("adaptive_scene", "check_target")
        ):
            raise Blocked(f"No adaptive desktop observation on {self.driver.name}.")
        self.steps = [PlanStep(node.id, node.expected, self.driver.name) for node in skill.graph]
        return self.steps

    def capture(self):
        denial = gateway.tool_denial("app_snapshot" if self.skill.started else "list_windows")
        if denial:
            raise Blocked(denial.reason)
        start = time.monotonic()
        try:
            data = self.driver.adaptive_scene(self.skill.process if self.skill.started else "")
        except AgentError as exc:
            if exc.code in {"no_window", "stale_scene", "capture_failed", "stale_target"}:
                raise Pending("The application changed during observation.") from exc
            raise Blocked(f"Desktop observation failed ({exc.code}).") from exc
        finally:
            self.trace["observation_s"] += time.monotonic() - start
        captured = data.get("captured_at", 0)
        if captured <= self.last_capture or not 0 <= time.time() - captured <= 8:
            raise Pending("The desktop snapshot was stale.")
        self.last_capture = captured
        return data

    def recover(self, reason):
        self.move(P.RECOVERING)
        if self.trace["recoveries"] >= self.retries:
            raise Blocked(f"Recovery budget exhausted. {reason}")
        self.trace["recoveries"] += 1
        self.trace["events"].append(
            {"decision": "UNEXPECTED_STATE", "reason": str(reason), "recovery": "observe again"}
        )

    def select(self):
        self.move(P.OBSERVING)
        data = self.capture()
        self.move(P.REASONING)
        action = self.skill.choose(data)
        self.move(P.ACTION_SELECTION)
        done = {s.id for s in self.steps if s.status == "done"}
        node = next(n for n in self.skill.graph if n.id == action.stage)
        if node.id in done or not done.issuperset(node.depends_on):
            raise Blocked("The action dependencies are incomplete.")
        step = next(s for s in self.steps if s.id == node.id)
        step.status = "in_progress"
        step.attempts += 1
        self.event = {
            "observation": structural_view(data),
            "action": action.tool,
            "subtask": action.stage,
            "expected": action.expected,
            "interpretation": self.skill.hint,
            "dispatched": False,
        }
        self.trace["events"].append(self.event)
        self.move(P.POLICY_CHECK)
        return action

    def validate(self, action):
        # After broker.consume, before input. Do not reuse the pre-approval frame.
        if self.phase not in {P.POLICY_CHECK, P.WAITING_FOR_APPROVAL}:
            raise Blocked("Input requested outside the policy gate.")
        fresh = self.capture()
        if self.skill.choose(fresh) != action:
            raise Pending("The target changed before input.")
        if action.target and "window" in action.args:
            args = action.args
            points = ()
            if action.tool == "mouse_drag":
                points = ((args["x1"], args["y1"]), (args["x2"], args["y2"]))
            try:
                self.driver.check_target(args["window"], action.target[1], points)
            except AgentError as exc:
                raise Pending("The approved control could not be located.") from exc

    def compare(self, action, outcome, interrupt):
        """Poll for evidence only. No driver input can occur during verification."""
        self.skill.started = True
        while True:
            try:
                self.move(P.OBSERVING)
                data = self.capture()
                self.move(P.VERIFYING)
                self.event["actual"] = structural_view(data)
                finished = self.skill.verify(action, data, outcome)
                break
            except Pending as exc:
                self.recover(exc)
                if interrupt.wait(self.delay):
                    raise Blocked("Interrupted while checking the action.")
        if not outcome.ok or outcome.data.get("delivered") is False or outcome.data.get("sent") is False:
            raise Blocked("The adapter could not confirm delivery.")
        if not isinstance(finished, bool):
            raise Blocked("The check for that action gave no clear answer.")
        if finished:
            next(s for s in self.steps if s.id == action.stage).status = "done"
        self.event["decision"] = "SUCCESS" if finished else "PARTIAL_SUCCESS"
        evidence = action.expected if finished else f"{action.tool} took effect; '{action.stage}' isn't finished yet"
        outcome.data.update(verified=True, changed=True, stage_complete=finished, evidence=evidence)
        if action.tool == "app_open":
            outcome.data["window_ready"] = True

    def finish(self, status, verdict):
        if self.phase in _NEXT:
            self.move({TaskStatus.COMPLETED: P.COMPLETED, TaskStatus.CANCELLED: P.CANCELLED}.get(status, P.FAILED))
        if status != TaskStatus.COMPLETED:
            for step in self.steps:
                if step.status == "in_progress":
                    step.status = "failed"
        dispatched = [e for e in self.trace["events"] if e.get("dispatched")]
        verified = sum(e.get("verdict") == Verdict.VERIFIED.value for e in dispatched)
        self.trace.update(
            outcome=self.phase.value,
            verdict=verdict,
            actions=len(dispatched),
            success=int(status == TaskStatus.COMPLETED and verdict == Verdict.VERIFIED.value),
            step_success_rate=verified / len(dispatched) if dispatched else None,
            recovery_success_rate=(
                self.trace["recovered"] / self.trace["recoveries"] if self.trace["recoveries"] else None
            ),
            verified_steps=verified,
            elapsed_s=time.monotonic() - self.started,
            cpu_s=time.process_time() - self.cpu,
            inference_s=getattr(self.skill, "inference_s", 0.0),
        )
        try:
            import psutil

            self.trace["rss_bytes"] = psutil.Process().memory_info().rss
        except (ImportError, OSError):
            self.trace["rss_bytes"] = None
