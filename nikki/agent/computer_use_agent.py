"""Nikki Computer-Use Agent — Fast, local-model-first autonomous desktop assistant.

Combines screen perception, local LLM reasoning, Windows UI Automation, and
Nikki's existing task runner into a single script you can run standalone.

Usage:
    python -m nikki.agent.computer_use_agent "Organize my Downloads folder"
    python -m nikki.agent.computer_use_agent --interactive
    python -m nikki.agent.computer_use_agent --demo
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

# Ensure Nikki root is on path
NIKKI_ROOT = Path(__file__).resolve().parents[2]
if str(NIKKI_ROOT) not in sys.path:
    sys.path.insert(0, str(NIKKI_ROOT))

from nikki.ai import local_brain, llm, ollama_manager
from nikki.agent import apps, approvals, task_runner
from nikki.agent.adapters import BrowserAdapter, WindowsAdapter
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.gateway import Step
from nikki.agent.mcp_link import AgentServerLink
from nikki.agent.mouse_motion import MouseOverrideError
from nikki.agent.overlay_tools import OverlayAdapter
from nikki.agent.schemas import PlanStep, TaskStatus, Verdict
from nikki.agent.task_runner import TaskRunner
from nikki.agent.verifier import Verifier
from nikki.core import permissions
from nikki.core.mcp.client import MCPClient
from nikki.perception import win32_windows

log = logging.getLogger(__name__)

_MAX_FAILED_STEPS = 3
_NOBODY_HERE = "Nobody was here to approve that step, so I stopped."
_NEEDS_NIKKI = "That step needs your OK in Nikki's own window, so I stopped."


def _stdin_is_interactive() -> bool:
    try:
        return bool(sys.stdin is not None and sys.stdin.isatty())
    except (AttributeError, ValueError):
        return False


def console_presenter(
    broker: ApprovalBroker,
    ask: Callable[[str], str] = input,
    interactive: Callable[[], bool] = _stdin_is_interactive,
    declined: Optional[Callable[[str], None]] = None,
) -> Callable[[approvals.ApprovalRequest], None]:
    def present(req: approvals.ApprovalRequest) -> None:
        approved, why = False, ""
        if broker.needs_local(req.approval_id):
            why = _NEEDS_NIKKI
        elif not interactive():
            why = _NOBODY_HERE
        else:
            try:
                approved = ask(f"{approvals.question_for(req)} [y/N] ").strip().lower() in ("y", "yes")
            except KeyboardInterrupt:
                approved = False
            except (EOFError, OSError):
                why = _NOBODY_HERE
        if why:
            log.warning("%s (%s)", why, req.summary)
        if declined is not None:
            declined(why)
        broker.decide(req.approval_id, approved, "console")

    return present


@dataclass
class ComputerUseConfig:
    goal: str
    task_type: str = "interactive"
    max_steps: int = 30
    time_cap_s: float = 300.0
    use_local_model: bool = True
    headless: bool = False
    verbose: bool = False
    dry_run: bool = False
    auto_approve: bool = False


@dataclass
class AgentState:
    goal: str = ""
    task_type: str = "interactive"
    status: str = "created"
    step_count: int = 0
    max_steps: int = 30
    plan_steps: list[PlanStep] = field(default_factory=list)
    current_step: Optional[PlanStep] = None
    summaries: list[str] = field(default_factory=list)
    last_result: str = ""
    page_text: str = ""
    page_url: str = ""
    desktop_text: str = ""
    active_window: str = ""
    verdict: Optional[str] = None
    summary: str = ""
    error: Optional[str] = None
    conversation_history: list[dict] = field(default_factory=list)


class ComputerUseAgent:
    """Standalone computer-use agent using Nikki's local-first stack."""

    def __init__(
        self,
        config: ComputerUseConfig,
        *,
        store: Any = None,
        adapters: Optional[dict] = None,
        step_model: Optional[task_runner.StepModel] = None,
        presenter: Optional[Callable[[approvals.ApprovalRequest], None]] = None,
    ):
        self.config = config
        self._store = store
        self._adapters = adapters
        self._step_model = step_model
        self._presenter = presenter
        self._trusted: set[str] = set()
        self._failed_steps = 0
        self._declined = ""
        self.state = AgentState(
            goal=config.goal,
            task_type=config.task_type,
            max_steps=config.max_steps,
        )
        self.runner: Optional[TaskRunner] = None
        self._setup_logging()
        if config.auto_approve:
            log.warning("Auto-approve is no longer supported; each action still asks for approval.")
        if step_model is None:
            self._ensure_local_brain()

    def _setup_logging(self) -> None:
        level = logging.DEBUG if self.config.verbose else logging.INFO
        logging.basicConfig(
            level=level,
            format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%H:%M:%S",
        )
        if self.config.verbose:
            logging.getLogger("nikki").setLevel(logging.DEBUG)

    def _ensure_local_brain(self) -> None:
        if not self.config.use_local_model:
            return
        if not local_brain.enabled():
            os.environ["NIKKI_LLM_BACKEND"] = "local"
        if not local_brain.ready():
            log.info("Starting local brain (Ollama + model)...")
            local_brain.start()
            for _ in range(30):
                if local_brain.ready():
                    break
                time.sleep(1)
            if not local_brain.ready():
                log.warning("Local brain not ready; falling back to cloud")
                self.config.use_local_model = False
        else:
            log.info(f"Local brain ready at {local_brain.base_url()}")

    def _build_adapters(self) -> dict:
        adapters = {}

        # Windows adapter (local tools + MCP)
        windows_adapter = WindowsAdapter(
            client=MCPClient.get_instance(),
            tools=(),
            local=(
                "move_file", "find_files", "copy_file", "move_any", "rename_file", "recycle_file",
                "write_file", "edit_file",
                "app_open", "app_focus", "app_close", "app_controls", "app_click", "app_type",
                "list_windows", "app_inspect", "window_manage", "app_hotkey", "app_send_keys",
                "app_snapshot", "app_screenshot",
                "mouse_click", "mouse_double_click", "mouse_drag", "mouse_scroll",
                "mouse_move", "mouse_right_click", "mouse_triple_click", "app_scroll", "app_wait", "screen_info",
                "clipboard_read", "clipboard_write",
                "shell_exec", "package_install",
            ),
        )
        adapters["windows"] = windows_adapter

        # Browser adapter (MCP stdio server)
        try:
            link = AgentServerLink()
            adapters["browser"] = BrowserAdapter(link)
            log.info("Browser adapter connected")
        except Exception as e:
            log.warning(f"Browser adapter unavailable: {e}")

        # Overlay adapter (visual hints)
        adapters["overlay"] = OverlayAdapter()

        return adapters

    def _build_runner(self, adapters: dict) -> TaskRunner:
        # Choose step model based on local/cloud
        if self._step_model is not None:
            step_model = self._step_model
        elif self.config.use_local_model and local_brain.ready():
            step_model = task_runner.llm_step_model(max_tokens=300, timeout_s=120.0, role="tools")
            log.info("Using local LLM for steps")
        else:
            step_model = task_runner.llm_step_model(max_tokens=300, timeout_s=90.0, role="cloud")
            log.info("Using cloud LLM for steps")

        # Text model for planning
        text_model = task_runner.llm_text_model(timeout_s=60.0)

        store = self._store
        if store is None:
            from nikki.agent import store as agent_store

            store = agent_store.shared()

        broker = ApprovalBroker(store)
        broker.add_presenter(self._presenter or console_presenter(broker, declined=self._note_declined))

        runner = TaskRunner(
            step_model=step_model,
            adapters=adapters,
            store=store,
            broker=broker,
            max_steps=self.config.max_steps,
            time_cap_s=self.config.time_cap_s,
            text_model=text_model,
            verifier=Verifier(),
            budget=task_runner.PromptBudget(
                snapshot_chars=2000,
                result_chars=1500,
                summaries=3,
            ),
        )
        return runner

    def _note_declined(self, why: str) -> None:
        self._declined = why

    def _print_state(self, label: str = "") -> None:
        if not self.config.verbose:
            return
        print(f"\n{'='*60}")
        print(f"STATE: {label or self.state.status.upper()}")
        print(f"Goal: {self.state.goal}")
        print(f"Step: {self.state.step_count}/{self.state.max_steps}")
        if self.state.plan_steps:
            print("Plan:")
            for i, ps in enumerate(self.state.plan_steps, 1):
                marker = "→" if ps == self.state.current_step else " "
                print(f"  {marker} {i}. [{ps.status}] ({ps.adapter}) {ps.brief}")
        if self.state.last_result:
            print(f"Last: {self.state.last_result[:200]}")
        if self.state.error:
            print(f"Error: {self.state.error}")
        print(f"{'='*60}\n")

    def _capture_desktop(self) -> tuple[str, dict]:
        """Capture desktop state via Windows UIA + screenshot."""
        try:
            # Get foreground window
            import win32gui
            fg_hwnd = win32gui.GetForegroundWindow()
            if not fg_hwnd:
                return "No foreground window", {}

            win = win32_windows.window_info(fg_hwnd)
            if not win:
                return "Window info unavailable", {}

            # Snapshot via UIA
            result = apps.app_snapshot(win.title)
            self.state.active_window = result.get("window_title", win.title)
            self.state.desktop_text = result.get("controls_summary", "")
            return result.get("summary", ""), result
        except Exception as e:
            log.debug(f"Desktop capture failed: {e}")
            return f"Desktop capture error: {e}", {}

    def _capture_browser(self) -> tuple[str, dict]:
        """Capture browser state if available."""
        browser = self.runner.adapters.get("browser") if self.runner else None
        if not browser:
            return "", {}
        try:
            snap = browser.snapshot()
            if snap.ok:
                self.state.page_text = snap.for_model
                self.state.page_url = snap.data.get("url", "")
                return snap.for_model, snap.data
        except Exception as e:
            log.debug(f"Browser capture failed: {e}")
        return "", {}

    def _create_initial_plan(self) -> list[PlanStep]:
        """Create initial plan using local LLM."""
        if not self.state.goal:
            return []

        domain = "general"
        has_browser = "browser" in self.runner.adapters
        has_windows = "windows" in self.runner.adapters

        # Use heuristic plan for speed
        clauses = task_runner._split_goal_clauses(self.state.goal)
        steps = []

        if len(clauses) >= 2:
            for idx, clause in enumerate(clauses, 1):
                adapter = task_runner._infer_step_adapter(
                    clause, domain,
                    has_browser=has_browser,
                    has_user_browser=False,
                    has_windows=has_windows,
                )
                steps.append(PlanStep(
                    id=f"step_{idx}",
                    brief=clause[:120],
                    adapter=adapter,
                    status="pending" if idx > 1 else "in_progress",
                ))
        else:
            # Single clause - infer adapter
            adapter = task_runner._infer_step_adapter(
                self.state.goal, domain,
                has_browser=has_browser,
                has_user_browser=False,
                has_windows=has_windows,
            )
            steps = [
                PlanStep(id="step_1", brief=self.state.goal[:120], adapter=adapter, status="in_progress"),
                PlanStep(id="step_2", brief="Verify completion", adapter=adapter, status="pending"),
            ]

        self.state.plan_steps = steps
        self.state.current_step = steps[0] if steps else None
        return steps

    def _build_user_message(self, desktop_summary: str, page_text: str) -> dict:
        """Build the current user message with state."""
        # Add hint for common desktop actions
        fallback_hint = ""
        goal_lower = self.state.goal.lower()
        if any(word in goal_lower for word in ("open", "launch", "start")) and "app_open" in {t["function"]["name"] for t in self.runner._tools("apps")}:
            fallback_hint = "Use app_open to launch applications by name."

        return self.runner._messages(
            summaries=deque(self.state.summaries, maxlen=3),
            last_result=self.state.last_result,
            page=page_text,
            has_browser=False,
            domain="apps",
            has_user_browser=False,
            has_windows="windows" in self.runner.adapters,
            desktop_page=desktop_summary,
            vision_hint="",
            plan_steps=self.state.plan_steps,
            fallback_hint=fallback_hint,
        )[1]  # Return only the user message (index 1)

    def _run_step(self) -> bool:
        """Execute one agent step with conversation history."""
        if self.state.step_count >= self.state.max_steps:
            self.state.status = "failed"
            self.state.error = f"Step budget exceeded ({self.state.max_steps})"
            return False

        # Capture current state
        desktop_summary, desktop_data = self._capture_desktop()
        page_text, page_data = self._capture_browser()

        # Sync runner's step_count with our state
        self.runner.step_count = self.state.step_count

        # Get all tools for "apps" domain
        all_tools = self.runner._tools("apps")

        # Filter tools based on current plan step for better model focus
        current_step = self.state.current_step
        if current_step and current_step.adapter == "windows":
            # For windows tasks, prioritize core app/window tools
            priority_tools = {
                "app_open", "app_focus", "app_close", "list_windows", "app_inspect",
                "app_click", "app_type", "app_controls", "window_manage",
                "finish"  # Always include finish
            }
            tools = [t for t in all_tools if t["function"]["name"] in priority_tools]
        else:
            tools = all_tools

        schemas_by_name = {t["function"]["name"]: t for t in tools}

        # Initialize conversation history on first step
        if not self.state.conversation_history:
            # Add hint for common desktop actions
            fallback_hint = ""
            goal_lower = self.state.goal.lower()
            if any(word in goal_lower for word in ("open", "launch", "start")) and "app_open" in {t["function"]["name"] for t in self.runner._tools("apps")}:
                fallback_hint = "Use app_open to launch applications by name."

            # Get system prompt from runner's _messages
            initial_messages = self.runner._messages(
                summaries=deque([], maxlen=3),
                last_result="",
                page=page_text,
                has_browser=False,
                domain="apps",
                has_user_browser=False,
                has_windows="windows" in self.runner.adapters,
                desktop_page=desktop_summary,
                vision_hint="",
                plan_steps=self.state.plan_steps,
                fallback_hint=fallback_hint,
            )
            # First message is system prompt
            self.state.conversation_history.append(initial_messages[0])
            # Second message is initial user message
            self.state.conversation_history.append(initial_messages[1])
        else:
            # Append current state as new user message
            user_msg = self._build_user_message(desktop_summary, page_text)
            self.state.conversation_history.append(user_msg)

        # Get step from model with full conversation history
        try:
            choice = self.runner.step_model(self.state.conversation_history, tools)
        except Exception as e:
            self.state.error = f"Model error: {e}"
            return False

        if not choice:
            self.state.error = "No action from model"
            return False

        # Handle finish (model returned text response)
        if choice.final is not None:
            # Add assistant's final response to history
            self.state.conversation_history.append({
                "role": "assistant",
                "content": choice.final
            })
            self._conclude(choice)
            return False

        # Model returned a tool call
        tool = choice.tool
        args = dict(choice.args or {})
        args.pop("allow_submit", None)

        # Add assistant message with tool_calls to history
        tool_call_id = f"call_{self.state.step_count}_{tool}"
        self.state.conversation_history.append({
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": tool_call_id,
                "type": "function",
                "function": {
                    "name": tool,
                    "arguments": json.dumps(args)
                }
            }]
        })

        # Find adapter
        adapter = self.runner._adapter_for(tool)
        if not adapter or tool not in schemas_by_name:
            self.state.error = f"No adapter for tool: {tool}"
            # Add tool error result to history
            self.state.conversation_history.append({
                "role": "tool",
                "tool_call_id": tool_call_id,
                "content": f"Error: No adapter for tool {tool}"
            })
            return False

        # Validate args
        validation_error = task_runner._validate_tool_args(tool, args, schemas_by_name)
        if validation_error:
            self.state.error = f"Invalid args for {tool}: {validation_error}"
            # Add tool error result to history
            self.state.conversation_history.append({
                "role": "tool",
                "tool_call_id": tool_call_id,
                "content": f"Error: Invalid arguments - {validation_error}"
            })
            return False

        # Dry run check
        if self.config.dry_run:
            self.state.last_result = f"[DRY RUN] Would call {tool}({args})"
            self.state.step_count += 1
            self.state.summaries.append(f"{tool}({args})")
            # Add dry run result to history
            self.state.conversation_history.append({
                "role": "tool",
                "tool_call_id": tool_call_id,
                "content": self.state.last_result
            })
            self._print_state(f"Step {self.state.step_count} (dry run)")
            return True

        log.info(f"Requesting: {tool}")
        try:
            gw = self.runner._dispatch(
                tool, args, self.runner.policy_loader(), self._trusted, None, page_url=self.state.page_url
            )
        except MouseOverrideError:
            self._stop("cancelled", "You moved the mouse, so I stopped.")
            return False

        self.state.step_count += 1
        if gw.step == Step.EXECUTED:
            summary = gw.receipt.summary
            verdict = gw.verification.verdict
            shown = task_runner._sanitize(tool, gw.outcome.for_model or summary, self.runner._budget.result_chars)
            self.runner._record_step(
                tool, args, summary, gw.decision.action_class.value, verdict.value, receipt=gw.receipt
            )
            ok = gw.outcome.ok and verdict == Verdict.VERIFIED
            if ok:
                self._advance_plan()
                undo_entry = task_runner._undo_entry_for(gw.action.adapter, tool, args)
                if undo_entry:
                    self.runner.push_undo(undo_entry)
            self.state.summaries.append(f"{tool} -> {verdict.value}")
        else:
            reason = gw.reason or {
                Step.ELEMENT_MISSING: "that control wasn't found",
                Step.REJECTED: "it wasn't approved" if self._declined else "you said no",
                Step.ALREADY_REJECTED: "you already said no",
                Step.NO_ANSWER: "I didn't get an answer",
                Step.CHANGED: "the target changed after you approved it",
            }.get(gw.step, gw.step.value.replace("_", " "))
            summary = f"Not allowed: {reason}"
            shown = summary
            ok = False
            cls = gw.decision.action_class.value if gw.decision is not None else "action"
            self.runner._record_step(tool, args, summary, cls, None)
            self.state.summaries.append(f"{tool} -> {gw.step.value}")

        self.state.last_result = shown
        if not ok:
            self.state.error = summary

        # Add tool result to conversation history
        self.state.conversation_history.append({
            "role": "tool",
            "tool_call_id": tool_call_id,
            "content": shown
        })

        self._print_state(f"Step {self.state.step_count}")
        if gw.step in (Step.REJECTED, Step.ALREADY_REJECTED, Step.CANCELLED):
            self._stop("cancelled", self._declined or "You said no, so I stopped.")
        elif gw.step in (Step.NO_ANSWER, Step.PAUSED, Step.PAUSED_BEFORE_APPROVAL):
            self._stop("failed", "I didn't get an approval, so I stopped.")
        return ok

    def _stop(self, status: str, reason: str, verdict: Optional[str] = None) -> None:
        self.state.status = status
        self.state.summary = reason
        self.state.verdict = verdict or Verdict.FAILED.value
        if status != "completed":
            self.state.error = self.state.error or reason

    def _conclude(self, choice: task_runner.StepChoice) -> None:
        if not choice.success:
            self._stop("failed", choice.final or "I couldn't finish that.")
            return
        if self.config.dry_run:
            self._stop("completed", "Dry run: nothing was changed.", Verdict.UNCERTAIN.value)
            return
        steps = self.runner.steps
        if task_runner._missing_desktop_effect(self.state.goal, steps, None):
            self._stop("failed", "I couldn't confirm every requested desktop action.", Verdict.UNCERTAIN.value)
            return
        verification = self.runner.verifier.task(steps, True)
        verdict = verification.verdict
        if not steps or choice.from_text:
            verdict = Verdict.UNCERTAIN
        summary = choice.final if verdict == Verdict.VERIFIED else "I couldn't verify the requested result."
        self._stop("completed", summary, verdict.value)

    def _close_runner(self) -> None:
        status = {
            "completed": TaskStatus.COMPLETED,
            "cancelled": TaskStatus.CANCELLED,
            "incomplete": TaskStatus.INTERRUPTED,
        }.get(self.state.status, TaskStatus.FAILED)
        if self.runner.status == TaskStatus.WAITING_APPROVAL and status == TaskStatus.COMPLETED:
            status = TaskStatus.FAILED
        self.runner.store.void_open_approvals(self.runner.task_id)
        self.runner._finish(status, self.state.summary, self.state.verdict)

    def _advance_plan(self) -> None:
        if not self.state.plan_steps:
            return
        for i, ps in enumerate(self.state.plan_steps):
            if ps.status == "in_progress":
                ps.status = "done"
                if i + 1 < len(self.state.plan_steps):
                    self.state.plan_steps[i + 1].status = "in_progress"
                    self.state.current_step = self.state.plan_steps[i + 1]
                break

    def run(self) -> AgentState:
        """Main run loop."""
        log.info(f"Starting task: {self.state.goal}")

        # Build adapters and runner
        adapters = self._adapters if self._adapters is not None else self._build_adapters()
        self.runner = self._build_runner(adapters)

        # Initialize runner state (instead of start() which spawns a background thread)
        self.runner._reset_view()
        self.runner.goal = self.state.goal
        self.runner.task_type = self.state.task_type
        self.runner.budget = self.config.max_steps
        self.runner.task_id = self.runner.store.create_task(self.state.goal, self.state.task_type, status="running")
        self.runner.status = TaskStatus.RUNNING
        self.state.status = "running"
        self._trusted = task_runner.origins_named_in(self.state.goal)

        # Create initial plan
        self._create_initial_plan()

        self._print_state("START")

        # Main loop
        deadline = time.monotonic() + self.config.time_cap_s
        try:
            while self.state.status == "running":
                if self.config.headless and self.state.step_count > 0:
                    break
                if time.monotonic() > deadline:
                    self._stop("failed", "I ran out of time.")
                    break

                success = self._run_step()

                if self.state.status != "running":
                    break
                if success:
                    self._failed_steps = 0
                    self.state.error = None
                    continue
                self._failed_steps += 1
                log.warning(f"Step failed: {self.state.error}")
                if self._failed_steps >= _MAX_FAILED_STEPS:
                    self._stop("failed", "I stopped after several failed steps.")
        except KeyboardInterrupt:
            self._stop("cancelled", "You stopped the task.")
        except Exception as exc:
            log.exception("computer-use step crashed")
            self._stop("failed", f"Something went wrong ({type(exc).__name__}).")

        if self.state.status == "running":
            self._stop("incomplete", "I ran one step. The task isn't finished.", Verdict.UNCERTAIN.value)
        self._close_runner()

        self._print_state("END")
        log.info(f"Task finished: {self.state.status} - {self.state.summary}")
        return self.state


def main():
    parser = argparse.ArgumentParser(description="Nikki Computer-Use Agent")
    parser.add_argument("goal", nargs="*", help="Task goal (e.g., 'Organize my Downloads folder')")
    parser.add_argument("-i", "--interactive", action="store_true", help="Interactive mode")
    parser.add_argument("--demo", action="store_true", help="Run demo task")
    parser.add_argument("--headless", action="store_true", help="Single step per call (for API)")
    parser.add_argument("--max-steps", type=int, default=30, help="Maximum steps")
    parser.add_argument("--time-cap", type=int, default=300, help="Time cap in seconds")
    parser.add_argument("--cloud", action="store_true", help="Force cloud model")
    parser.add_argument("--dry-run", action="store_true", help="Show actions without executing")
    parser.add_argument("--auto-approve", action="store_true", help="No longer supported: actions always ask")
    parser.add_argument("-v", "--verbose", action="store_true", help="Verbose logging")
    args = parser.parse_args()

    # Determine goal
    if args.demo:
        goal = "Open Notepad, type 'Hello from Nikki', and save it to Desktop as nikki_test.txt"
    elif args.interactive:
        print("Nikki Computer-Use Agent — Interactive Mode")
        print("Type 'quit' to exit, 'help' for commands")
        goal = input("Goal: ").strip()
        if not goal or goal.lower() in ("quit", "exit", "q"):
            return 0
    elif args.goal:
        goal = " ".join(args.goal)
    else:
        parser.print_help()
        return 1

    # Check permissions
    if not permissions.is_granted("win_control"):
        print("⚠ Desktop automation permission not granted.")
        print("Enable 'Control app windows' in Nikki Hub → Permissions")
        return 1

    config = ComputerUseConfig(
        goal=goal,
        task_type="interactive",
        max_steps=args.max_steps,
        time_cap_s=args.time_cap,
        use_local_model=not args.cloud,
        headless=args.headless,
        verbose=args.verbose,
        dry_run=args.dry_run,
        auto_approve=args.auto_approve,
    )

    agent = ComputerUseAgent(config)
    final_state = agent.run()

    # Output result
    print(f"\n{'='*60}")
    print(f"RESULT: {final_state.status.upper()}")
    print(f"Goal: {final_state.goal}")
    print(f"Steps: {final_state.step_count}/{final_state.max_steps}")
    print(f"Verdict: {final_state.verdict}")
    print(f"Summary: {final_state.summary}")
    if final_state.error:
        print(f"Error: {final_state.error}")
    print(f"{'='*60}")

    return 0 if final_state.status == "completed" else 1


if __name__ == "__main__":
    sys.exit(main())
