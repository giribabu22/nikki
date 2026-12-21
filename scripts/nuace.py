"""Preview by default. Live mode uses Nikki's task runner and interactive approval broker."""

import argparse
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path

from nikki.agent import approvals, store
from nikki.agent.adapters import WindowsAdapter
from nikki.agent.nuace import Blocked
from nikki.agent.nuace_vision import LocalVision
from nikki.agent.policy_file import load
from nikki.agent.schemas import TaskStatus
from nikki.agent.skills.paint import Paint, understand
from nikki.agent.task_runner import TaskRunner, llm_step_model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("goal")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--vision", metavar="INSTALLED_OLLAMA_MODEL")
    parser.add_argument("--trace-dir", type=Path)
    args = parser.parse_args()
    try:
        plan = Paint(understand(args.goal), load())
        vision = LocalVision(args.vision) if args.vision else None
    except Blocked as exc:
        parser.error(str(exc))
    print(json.dumps({"goal": asdict(plan.goal), "graph": [asdict(s) for s in plan.graph]}, indent=2))
    if not args.live:
        return 0
    if sys.platform != "win32":
        parser.error("Live Paint requires Windows.")
    import ctypes

    def ask(req):
        body = f"{args.goal}\n\n{req.summary}\n\n"
        body += f"Save to {plan.path}\n" if plan.path else "Leave the drawing open without saving.\n"
        if args.vision:
            body += f"Local image model: {args.vision}\n"
        body += "\nAllow this one action? No or timeout stops the task."
        # Use a native prompt so the terminal need not steal foreground focus.
        timeout = max(1, int((req.expires_at - time.time()) * 1000))
        result = ctypes.windll.user32.MessageBoxTimeoutW(None, body, "Nikki approval", 0x00040134, 0, timeout)
        if result == 32000:
            broker.cancel(req.approval_id, approvals.Outcome.EXPIRED)
            return None
        return result == 6

    history = store.shared()
    broker = approvals.ApprovalBroker(history)
    broker.add_presenter(approvals.dialog_presenter(broker, ask))
    runner = TaskRunner(
        step_model=llm_step_model(),
        adapters={"windows": WindowsAdapter()},
        store=history,
        broker=broker,
        adaptive_vision=vision,
    )
    task_id = runner.start(args.goal, task_type="nuace")
    try:
        runner.join()
    except KeyboardInterrupt:
        runner.cancel()
        runner.join()
    print(runner.status.value, runner.verdict, runner.summary)
    success = runner.status == TaskStatus.COMPLETED and runner.verdict == "verified"
    if runner.adaptive:
        trace = runner.adaptive.trace
        print(json.dumps({k: v for k, v in trace.items() if k not in ("events", "graph", "phases")}))
        if args.trace_dir:
            folder = args.trace_dir / ("successful" if success else "unsuccessful")
            folder.mkdir(exist_ok=True, parents=True)
            with (folder / f"{task_id}.json").open("x", encoding="utf-8") as out:
                json.dump(trace, out, indent=2)
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
