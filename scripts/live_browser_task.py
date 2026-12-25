"""Run a real natural-language browser task end-to-end with Nikki's live LLM and visible browser.

Usage:
    python scripts/live_browser_task.py "Use your browser to research the best budget earbuds, open the second result, and summarize it"
    python scripts/live_browser_task.py --auto-approve "Open https://httpbin.org/forms/post, fill customer name Sam, and submit the form"
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nikki.agent import docker_services, policy_file
from nikki.agent.adapters import BrowserAdapter, WindowsAdapter
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.mcp_link import AgentServerLink
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import TaskRunner, llm_step_model
from nikki.ai import llm, local_brain, ollama_manager, smol_brain
from nikki.core.config import DATA_DIR


def _ensure_browser_mode(force_docker: bool) -> None:
    if force_docker:
        os.environ["NIKKI_AGENT_BROWSER"] = "docker"
        return
    if os.getenv("NIKKI_AGENT_BROWSER", "").strip().lower() == "docker":
        ok_docker, _ = docker_services.docker_state()
        running = ok_docker and docker_services.status().get("nikki-browser") == "running"
        if not running:
            print("Note: Docker nikki-browser is not running; switching this run to local visible browser mode.")
            os.environ["NIKKI_AGENT_BROWSER"] = "local"


def _ensure_live_llm() -> tuple[bool, bool]:
    """Boot local LLM / Ollama if configured and not yet running. Returns (ok, started_local_brain)."""
    started_lb = False
    if local_brain.mode() in ("local", "hybrid") and not local_brain.ready():
        missing = local_brain._missing_requirement()
        if missing is None:
            print(f"Starting local LiteRT-LM brain ({local_brain.model_id()})...")
            if local_brain.start():
                started_lb = True

    if ollama_manager.is_installed() and not ollama_manager.is_running():
        print("Starting local Ollama server...")
        ok_ol, msg_ol = ollama_manager.start_ollama()
        if not ok_ol:
            print(f"Warning: Ollama failed to start ({msg_ol}).")

    if ollama_manager.is_running():
        try:
            smol_brain.prepare()
        except Exception:
            pass

    endpoints = llm._work_endpoints("tools")
    if not endpoints or not llm.tools_available():
        return False, started_lb

    # Verify at least one candidate endpoint is actually reachable (loopback URLs don't count as cloud).
    has_remote_cloud = any(
        not e.local and "127.0.0.1" not in e.base_url and "localhost" not in e.base_url
        for e in endpoints
    )
    reachable = local_brain.ready() or ollama_manager.is_running() or has_remote_cloud
    if reachable:
        print(f"Using tool endpoints: {', '.join(f'{e.model}@{e.base_url}' for e in endpoints)}")
    return reachable, started_lb


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a real live-LLM + visible-browser Nikki task.")
    parser.add_argument(
        "goal",
        nargs="?",
        default="Use your browser to research the best budget earbuds, open the second result, and summarize it",
        help="Natural-language goal for Nikki to execute in a visible browser.",
    )
    parser.add_argument("--kind", choices=["interactive", "research"], default="interactive")
    parser.add_argument("--auto-approve", action="store_true", help="Auto-approve consequential prompts instead of asking.")
    parser.add_argument("--docker", action="store_true", help="Require Docker nikki-browser instead of falling back to local browser.")
    parser.add_argument("--max-steps", type=int, default=12)
    args = parser.parse_args()

    ok_llm, started_lb = _ensure_live_llm()
    if not ok_llm or not llm.available():
        print("ERROR: No reachable LLM endpoint for tool calls. Start Ollama/LiteRT-LM or configure a cloud LLM in .env.")
        if started_lb:
            local_brain.stop()
        return 2

    _ensure_browser_mode(args.docker)
    store = AgentStore(DATA_DIR / "live_demo.db")
    broker = ApprovalBroker(store)

    def _prompt(req) -> None:
        if args.auto_approve:
            print(f"[approval auto-granted] {req.summary}")
            broker.decide(req.approval_id, True, "cli-auto")
            return
        ans = input(f"\n[APPROVAL REQUIRED] {req.summary}\nAllow? [y/N]: ").strip().lower()
        broker.decide(req.approval_id, ans in ("y", "yes"), "cli")

    broker.add_presenter(_prompt)
    browser_link = AgentServerLink()
    adapters = {"browser": BrowserAdapter(browser_link), "windows": WindowsAdapter()}
    runner = TaskRunner(
        step_model=llm_step_model(),
        adapters=adapters,
        store=store,
        broker=broker,
        policy_loader=policy_file.load,
        max_steps=args.max_steps,
    )

    seen_steps = 0
    print(f"Goal: {args.goal}\nTask kind: {args.kind}\nStarting real LLM + browser loop...\n")
    runner.start(args.goal, task_type=args.kind)
    try:
        while not runner.join(0.5):
            view = runner.view()
            steps = view.get("steps") or []
            while seen_steps < len(steps):
                st = steps[seen_steps]
                seen_steps += 1
                print(f"  step {seen_steps}: {st.get('tool')} -> {st.get('verdict')} ({st.get('evidence', '')})")
            time.sleep(0.1)

        view = runner.view()
        steps = view.get("steps") or []
        while seen_steps < len(steps):
            st = steps[seen_steps]
            seen_steps += 1
            print(f"  step {seen_steps}: {st.get('tool')} -> {st.get('verdict')} ({st.get('evidence', '')})")

        print("\n--- Final Result ---")
        print(f"Status : {view.get('status')}")
        print(f"Verdict: {view.get('verdict')}")
        print(f"Summary: {view.get('summary')}")
        if view.get("sources"):
            print("Sources:")
            for src in view["sources"]:
                print(f"  - {src}")
        return 0 if view.get("status") == "completed" else 1
    finally:
        browser_link.close()
        store.close()
        if started_lb:
            local_brain.stop()


if __name__ == "__main__":
    raise SystemExit(main())
