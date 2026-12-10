"""Measures what a browser-agent task costs: memory and CPU for each group
of processes while it runs, and every LLM call with its latency and
prompt size.

    python scripts/measure_agent.py snapshot [--seconds 5]
    python scripts/measure_agent.py run [--site fixture|web] [--model scripted|live]
                                        [--backend local|cloud] [--goal TEXT] [--steps N]
                                        [--visible] [--out FILE] [--tools-model TAG] [--cpu-only]

snapshot   samples the Nikki processes already running (the app, local_llm_server,
           every MCP server, the agent's Edge) without starting anything.
run        runs one agent task and samples while it runs.
  fixture  a headless Chromium in this process serving tests/fixtures/agent_site;
           nothing leaves the machine.
  web      the real agent_browser MCP server and its browser (headless unless
           --visible), with a throwaway profile, opening example.com.
  scripted a fixed plan, no LLM; measures the browser side alone.
  live     the LLM backend configured in .env (NIKKI_LLM_BACKEND), so the
           numbers include real planning calls. --backend local starts the
           on-device brain for the run and clears the cloud key in this process,
           so nothing is sent to the cloud.

Approvals are accepted (--approve yes, the default) or refused (--approve no).
--kind research runs the research skill. --out appends a Markdown report to a file.
--tools-model picks the Ollama model that takes tool calls (default: the best installed one).
--cpu-only runs it from a copy with no GPU layers and the lean prompt budget, to measure an 8 GB CPU-only
machine on this one.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BROWSER_EXES = frozenset({"msedge", "chrome", "chromium", "headless_shell", "chrome-headless-shell"})
AGENT_BROWSER = "agent browser"
NIKKI_BROWSER = "nikki browser (music, meet)"
DRIVER = "playwright driver"
OLLAMA = "ollama (models)"
SELF = "this script"
_MCP_RE = re.compile(r"nikki[./\\]core[./\\]mcp[./\\]servers[./\\](\w+)")


def _exe(name: Optional[str]) -> str:
    exe = (name or "").lower()
    return exe[:-4] if exe.endswith(".exe") else exe


def own_group(name: str,cmdline: Iterable[str], pid: int, self_pid: int) -> Optional[str]:
    if pid == self_pid:
        return SELF
    exe = _exe(name)
    text =" ".join(str(c) for c in (cmdline or [])).replace("\\", "/")
    low = text.lower()
    if "local_llm_server" in low:
        return "local_llm_server"
    m = _MCP_RE.search(text)
    if m:
        return f"mcp: {m.group(1)}"
    if "--mcp-server" in low:
        tail = low.split("--mcp-server", 1)[1].split()
        return f"mcp: {tail[0].rsplit('.', 1)[-1]}" if tail else "mcp: ?"
    if low.endswith("unified_server.py") or "unified_server.py " in low:
        return "mcp: windows_automation (external)"
    if exe == "ollama":
        return OLLAMA
    if exe in BROWSER_EXES and ".browser_profile-agent" in low:
        return AGENT_BROWSER
    if exe.startswith("nikki") or "nikki.main" in low or "nikki/main.py" in low:
        return "nikki"
    return None


def classify(rows: list[dict], self_pid: int) -> dict[int, str]:
    by_pid = {r["pid"]: r for r in rows}
    own = {r["pid"]: own_group(r.get("name") or "", r.get("cmdline") or [], r["pid"], self_pid) for r in rows}
    out: dict[int, str] = {}
    for r in rows:
        pid = r["pid"]
        if own[pid]:
            out[pid] = own[pid]
            continue
        seen = {pid}
        parent = r.get("ppid")
        ancestor = None
        while parent in by_pid and parent not in seen:
            seen.add(parent)
            if own[parent]:
                ancestor = own[parent]
                break
            parent = by_pid[parent].get("ppid")
        if ancestor is None:
            continue
        exe = _exe(r.get("name"))
        if exe in BROWSER_EXES:
            out[pid] = AGENT_BROWSER if ancestor in (AGENT_BROWSER, SELF, "mcp: agent_browser_server") else (
                NIKKI_BROWSER if ancestor == "nikki" else f"{ancestor} browser")
        elif exe == "node":
            out[pid] = DRIVER
        else:
            out[pid] = ancestor
    return out


@dataclass
class GroupStats:
    peak_rss: int = 0
    peak_cpu: float = 0.0
    cpu_sum: float = 0.0
    samples: int = 0
    peak_procs: int = 0

    def add(self, rss: int, cpu: float, procs: int) -> None:
        self.peak_rss = max(self.peak_rss, rss)
        self.peak_cpu = max(self.peak_cpu, cpu)
        self.cpu_sum += cpu
        self.samples += 1
        self.peak_procs = max(self.peak_procs, procs)

    @property
    def mean_cpu(self) -> float:
        return self.cpu_sum / self.samples if self.samples else 0.0


class Sampler(threading.Thread):
    def __init__(self, interval: float = 1.0) -> None:
        super().__init__(daemon=True, name="measure-sampler")
        import psutil

        self.psutil = psutil
        self.interval = interval
        self.self_pid = os.getpid()
        self.stats: dict[str, GroupStats] = {}
        self.ticks = 0
        self._procs: dict[int, Any] = {}
        self._cmdlines: dict[int, list] = {}
        self._halt = threading.Event()

    def sample(self) -> None:
        ps = self.psutil
        rows = []
        for p in ps.process_iter(["pid", "ppid", "name"]):
            info = p.info
            pid = info["pid"]
            if pid not in self._cmdlines:
                try:
                    self._cmdlines[pid] = p.cmdline()
                except (ps.NoSuchProcess, ps.AccessDenied, OSError):
                    self._cmdlines[pid] = []
            rows.append({"pid": pid, "ppid": info.get("ppid"), "name": info.get("name") or "", "cmdline": self._cmdlines[pid]})
        groups = classify(rows, self.self_pid)
        totals: dict[str, list] = {}
        for pid, group in groups.items():
            proc = self._procs.get(pid)
            try:
                if proc is None:
                    proc = self._procs[pid] = ps.Process(pid)
                    proc.cpu_percent(None)
                    cpu = 0.0
                else:
                    cpu = proc.cpu_percent(None)
                rss = proc.memory_info().rss
            except (ps.NoSuchProcess, ps.AccessDenied):
                self._procs.pop(pid, None)
                continue
            t = totals.setdefault(group, [0, 0.0, 0])
            t[0] += rss
            t[1] += cpu
            t[2] += 1
        if self.ticks:
            for group, (rss, cpu, n) in totals.items():
                self.stats.setdefault(group, GroupStats()).add(rss, cpu, n)
        self.ticks += 1

    def run(self) -> None:
        while not self._halt.is_set():
            started = time.perf_counter()
            self.sample()
            self._halt.wait(max(0.05, self.interval - (time.perf_counter() - started)))

    def stop(self) -> None:
        self._halt.set()
        self.join(10)
        self.sample()


class Timed:
    def __init__(self, fn: Callable, kind: str, calls: list) -> None:
        self.fn = fn
        self.kind = kind
        self.calls = calls

    def __call__(self, messages: list, *rest: Any) -> Any:
        started = time.perf_counter()
        ok = False
        try:
            result = self.fn(messages, *rest)
            ok = result is not None
            return result
        finally:
            self.calls.append({
                "kind": self.kind,
                "seconds": time.perf_counter() - started,
                "prompt_chars": sum(len(str(m.get("content") or "")) for m in messages if isinstance(m, dict)),
                "ok": ok,
            })


@dataclass
class Report:
    title: str
    seconds: float
    stats: dict[str, GroupStats]
    llm: list[dict] = field(default_factory=list)
    view: Optional[dict] = None
    step_seconds: list[float] = field(default_factory=list)
    approvals: int = 0
    notes: list[str] = field(default_factory=list)


def _mb(n: int) -> str:
    return f"{n / (1024 * 1024):.0f}"


def render(report: Report) -> str:
    lines = [f"### {report.title}", ""]
    for note in report.notes:
        lines.append(f"- {note}")
    view = report.view
    if view:
        lines.append(f"- Goal: {view.get('goal')}")
        lines.append(f"- Result: {view.get('status')}, verdict {view.get('verdict')}, "
                     f"{view.get('step_count')} of {view.get('budget')} steps, {report.approvals} approval(s), "
                     f"{report.seconds:.1f} s")
        if view.get("reason"):
            lines.append(f"- Ended with: {view.get('reason')}")
        if view.get("summary"):
            lines.append(f"- Answer: {' '.join(str(view['summary']).split())[:700]}")
        for src in view.get("sources") or []:
            lines.append(f"- Source: {src.get('title') or ''} {src.get('url') or ''}".rstrip())
    else:
        lines.append(f"- Sampled for {report.seconds:.1f} s")
    lines += ["", "| Process group | Processes | Peak RSS (MB) | Mean CPU (% of a core) | Peak CPU |", "| --- | ---: | ---: | ---: | ---: |"]
    total = 0
    for group, s in sorted(report.stats.items(), key=lambda kv: -kv[1].peak_rss):
        total += s.peak_rss
        lines.append(f"| {group} | {s.peak_procs} | {_mb(s.peak_rss)} | {s.mean_cpu:.0f} | {s.peak_cpu:.0f} |")
    if not report.stats:
        lines.append("| (nothing found) | | | | |")
    else:
        lines.append(f"| **sum of peaks** | | **{_mb(total)}** | | |")
    lines.append("")
    if view is not None:
        if report.llm:
            secs = [c["seconds"] for c in report.llm]
            chars = [c["prompt_chars"] for c in report.llm]
            steps = max(1, len(view.get("steps") or []))
            lines.append(f"- LLM: {len(report.llm)} call(s), {len(report.llm) / steps:.1f} per step; "
                         f"latency mean {statistics.mean(secs):.1f} s, max {max(secs):.1f} s; "
                         f"prompt mean {statistics.mean(chars):.0f} chars (~{statistics.mean(chars) / 4:.0f} tokens), "
                         f"max {max(chars)} chars; {sum(1 for c in report.llm if not c['ok'])} empty or failed")
        else:
            lines.append("- LLM: no calls (scripted plan)")
        lines += ["", "| Step | Tool | Class | Verdict | Seconds |", "| ---: | --- | --- | --- | ---: |"]
        for i, step in enumerate(view.get("steps") or []):
            secs = f"{report.step_seconds[i]:.1f}" if i < len(report.step_seconds) else ""
            lines.append(f"| {step.get('index')} | `{step.get('brief')}` | {step.get('class')} | {step.get('verdict')} | {secs} |")
        lines.append("")
    return "\n".join(lines)


def snapshot(seconds: float) -> Report:
    sampler = Sampler(interval=1.0)
    started = time.perf_counter()
    sampler.start()
    time.sleep(max(1.0, seconds))
    sampler.stop()
    stats = {g: s for g, s in sampler.stats.items() if g != SELF}
    return Report(f"Snapshot of running processes, {datetime.now():%Y-%m-%d %H:%M}", time.perf_counter() - started, stats)


def _ref_in(messages: list, name: str) -> str:
    page = str(messages[-1].get("content") or "") if messages else ""
    m = re.search(rf'(e\d+) \w+ "{re.escape(name)}"', page)
    if not m:
        raise RuntimeError(f"no element named {name!r} on the page")
    return m.group(1)


def scripted_plan(site: str) -> tuple[str, Callable]:
    from nikki.agent.task_runner import StepChoice

    if site == "fixture":
        goal = "On https://shop.example.test/checkout.html enter the name Sam, choose Japan and place the order."
        plan: list[Callable[[list], StepChoice]] = [
            lambda m: StepChoice(tool="browser_open", args={"url": "https://shop.example.test/checkout.html"}),
            lambda m: StepChoice(tool="browser_fill", args={"ref": _ref_in(m, "Full name"), "text": "Sam"}),
            lambda m: StepChoice(tool="browser_select", args={"ref": _ref_in(m, "Country"), "option": "Japan"}),
            lambda m: StepChoice(tool="browser_click", args={"ref": _ref_in(m, "Place order")}),
            lambda m: StepChoice(final="Placed the order.", success=True),
        ]
    else:
        goal = "Open example.com, then the IANA page about example domains, and tell me what it says."
        plan = [
            lambda m: StepChoice(tool="browser_open", args={"url": "https://example.com"}),
            lambda m: StepChoice(tool="browser_open", args={"url": "https://www.iana.org/help/example-domains"}),
            lambda m: StepChoice(tool="browser_read", args={}),
            lambda m: StepChoice(final="It explains that example domains are reserved for documentation.", success=True),
        ]

    def model(messages: list, tools: list) -> Any:
        return plan.pop(0)(messages) if plan else StepChoice(final="Done.", success=True)

    return goal, model


def start_local_brain(timeout_s: float = 300.0) -> float:
    from nikki.ai import local_brain

    started = time.perf_counter()
    if not local_brain.start():
        raise SystemExit("The on-device brain could not start; see data/logs for local_llm_server.")
    while not local_brain.ready():
        if time.perf_counter() - started > timeout_s:
            local_brain.stop()
            raise SystemExit(f"The on-device brain wasn't ready after {timeout_s:.0f} s.")
        time.sleep(1.0)
    return time.perf_counter() - started


def cpu_variant(tag: str) -> str:
    from nikki.ai import ollama_manager

    name = "nikki-cpu-" + tag.replace(":", "-").replace("/", "-")
    ok, msg = ollama_manager.create_model(name, tag, {"num_gpu": 0})
    if not ok:
        raise SystemExit(f"couldn't make a CPU-only copy of {tag}: {msg}")
    return name


def prepare_tools_model(tag: Optional[str], cpu_only: bool) -> str:
    from nikki.ai import ollama_manager

    tag = (tag or os.getenv("NIKKI_TOOLS_MODEL", "")).strip()
    if not tag:
        tag = ollama_manager.choose_tools_model(ollama_manager.list_models_detailed())
    if tag and cpu_only:
        tag = cpu_variant(tag)
        os.environ["NIKKI_LOW_MEMORY"] = "true"
    if tag:
        os.environ["NIKKI_TOOLS_MODEL"] = tag
    status = ollama_manager.prepare_brain()
    return f"Tools model: {tag or 'none'}{' (CPU only)' if cpu_only else ''}; {status}"


def run_task(site: str, model_kind: str, goal: Optional[str], max_steps: int, visible: bool,
             kind: str = "generic", approve_all: bool = True) -> Report:
    from nikki.agent.adapters import BrowserAdapter, to_outcome
    from nikki.agent.approvals import ApprovalBroker
    from nikki.agent.policy_file import AgentPolicy
    from nikki.agent.store import AgentStore
    from nikki.agent.task_runner import TaskRunner, llm_step_model, llm_text_model

    tmp = Path(tempfile.mkdtemp(prefix="nikki-measure-"))
    calls: list[dict] = []
    notes: list[str] = []
    if model_kind == "scripted":
        default_goal, step = scripted_plan(site)
        text: Callable = lambda messages, n: None
        notes.append("Model: scripted plan (no LLM)")
    cleanup: list[Callable] = [lambda: shutil.rmtree(tmp, ignore_errors=True)]
    if model_kind != "scripted":
        from nikki.ai import local_brain

        default_goal = scripted_plan(site)[0]
        step = Timed(llm_step_model(), "step", calls)
        text = Timed(llm_text_model(), "text", calls)
        if local_brain.enabled():
            waited = start_local_brain()
            cleanup.append(local_brain.stop)
            notes.append(f"Model: live, on-device {local_brain.model_id()} on {os.getenv('NIKKI_LOCAL_LLM_DEVICE') or 'default device'}, "
                         f"loaded in {waited:.0f} s (not counted below)")
        else:
            notes.append("Model: live, through llm.py (SmolLM chats; tool calls go to the tools model)")
    goal = goal or default_goal
    if site == "fixture":
        sys.path.insert(0, str(ROOT / "tests"))
        from agent_harness import Harness

        from nikki.core.mcp.servers import agent_browser_server as srv

        harness = Harness(tmp)
        srv._browser = harness.browser
        cleanup.append(harness.close)

        class InProcess(BrowserAdapter):
            def __init__(self) -> None:
                self._link = None

            def call(self, action):
                return to_outcome(json.loads(harness.run(getattr(srv, action.tool)(**dict(action.args or {})))))

            def close(self) -> None:
                pass

        browser = InProcess()
        notes.append("Site: fixture pages, headless Chromium inside this process")
    else:
        from nikki.agent.mcp_link import AgentServerLink, default_config

        env = {
            "NIKKI_AGENT_HEADLESS": "0" if visible else "1",
            "NIKKI_AGENT_PROFILE_DIR": str(tmp / "profile"),
            "NIKKI_AGENT_DOWNLOADS_DIR": str(tmp / "downloads"),
        }
        browser = BrowserAdapter(AgentServerLink(default_config(env)))
        cleanup.append(browser.close)
        notes.append(f"Site: the web through the agent_browser MCP server, {'visible' if visible else 'headless'}, throwaway profile")

    store = AgentStore(tmp / "agent.db", key=os.urandom(32))
    cleanup.append(store.close)
    broker = ApprovalBroker(store)
    approvals = []

    def approve(req) -> None:
        approvals.append(req.approval_id)
        broker.decide(req.approval_id, approve_all, "dialog")

    broker.add_presenter(approve)
    runner = TaskRunner(step_model=step, text_model=text, adapters={"browser": browser}, store=store, broker=broker,
                        policy_loader=lambda: AgentPolicy(), max_steps=max_steps)
    marks: list[float] = []
    runner.add_listener(lambda e: marks.append(time.perf_counter()) if e.get("type") == "step" else None)

    def on_takeover(event: dict) -> None:
        if event.get("type") == "takeover" and not visible:
            notes.append(f"Handed over to a person ({event.get('reason')}); nobody can take over a headless run, so it stopped")
            threading.Thread(target=runner.cancel, daemon=True).start()

    runner.add_listener(on_takeover)

    sampler = Sampler(interval=0.5)
    sampler.start()
    started = time.perf_counter()
    try:
        runner.start(goal, task_type=kind)
        finished = runner.join(900)
        if not finished:
            runner.cancel()
            runner.join(30)
            notes.append("Stopped after 15 minutes")
        view = runner.view()
    finally:
        seconds = time.perf_counter() - started
        sampler.stop()
        for fn in reversed(cleanup):
            try:
                fn()
            except Exception as exc:
                notes.append(f"cleanup: {exc}")
    edges = [started] + marks
    step_seconds = [b - a for a, b in zip(edges, edges[1:])]
    title = f"Task run: site={site}, model={model_kind}, {datetime.now():%Y-%m-%d %H:%M}"
    return Report(title, seconds, dict(sampler.stats), calls, view, step_seconds, len(approvals), notes)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    snap = sub.add_parser("snapshot")
    snap.add_argument("--seconds", type=float, default=5.0)
    snap.add_argument("--out")
    run = sub.add_parser("run")
    run.add_argument("--site", choices=("fixture", "web"), default="fixture")
    run.add_argument("--model", choices=("scripted", "live"), default="scripted")
    run.add_argument("--backend", choices=("local", "cloud"))
    run.add_argument("--goal")
    run.add_argument("--steps", type=int, default=8)
    run.add_argument("--kind", choices=("generic", "research"), default="generic")
    run.add_argument("--approve", choices=("yes", "no"), default="yes")
    run.add_argument("--visible", action="store_true")
    run.add_argument("--out")
    run.add_argument("--tools-model", help="Ollama tag that takes the agent's tool calls")
    run.add_argument("--cpu-only", action="store_true", help="run the tools model with no GPU layers")
    args = parser.parse_args(argv)

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    if getattr(args, "backend", None) == "local":
        os.environ["NIKKI_LLM_BACKEND"] = "local"
        os.environ["NIKKI_LLM_API_KEY"] = ""
    elif getattr(args, "backend", None) == "cloud":
        os.environ["NIKKI_LLM_BACKEND"] = "cloud"

    if args.cmd == "snapshot":
        report = snapshot(args.seconds)
    else:
        brain_note = prepare_tools_model(args.tools_model, args.cpu_only) if args.model == "live" else ""
        report = run_task(args.site, args.model, args.goal, args.steps, args.visible, args.kind, args.approve == "yes")
        if brain_note:
            report.notes.insert(0, brain_note)
    text = render(report)
    print(text)
    if args.out:
        with open(args.out, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
