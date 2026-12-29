"""Measures memory and CPU for each group of Nikki processes already running
(the app, the on-device brain, the Rust engine, every MCP server, Ollama)
without starting anything.

    python scripts/measure_agent.py snapshot [--seconds 5] [--out FILE]
"""
from __future__ import annotations

import argparse
import os
import re
import statistics
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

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
    if exe == "nikki-ctl":
        return "nikki-ctl (Rust engine)"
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


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    snap = sub.add_parser("snapshot")
    snap.add_argument("--seconds", type=float, default=5.0)
    snap.add_argument("--out")
    args = parser.parse_args(argv)
    text = render(snapshot(args.seconds))
    print(text)
    if args.out:
        with open(args.out, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
