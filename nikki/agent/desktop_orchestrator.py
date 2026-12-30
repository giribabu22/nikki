"""UFO²-inspired in-process Host/App Orchestrator for Nikki.

Separates cross-application goal coordination (`HostOrchestrator`) from
application-specific capabilities (`AppAgentProfile`) with a shared,
secret-free `SharedTaskState`. Never executes OS input directly and never
spawns separate agent processes or extra LLM calls — every action still flows
through TaskRunner, Gateway, ApprovalBroker, and the Rust native engine.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

_CLAUSE_SPLIT_RE = re.compile(r"\s*(?:\bthen\b|\band\s+then\b|;)\s*", re.IGNORECASE)


@dataclass(frozen=True)
class AppAgentProfile:
    """Declarative capability profile for one application specialist."""

    name: str
    domain: str
    processes: tuple[str, ...] = ()
    preferred_mode: str = "uia"  # "uia", "skill", "api", "browser"
    deterministic_first: bool = True
    supports_live_corrections: bool = False


APP_PROFILES: dict[str, AppAgentProfile] = {
    "paint": AppAgentProfile(
        name="paint",
        domain="apps",
        processes=("mspaint.exe",),
        preferred_mode="skill",
        deterministic_first=True,
        supports_live_corrections=True,
    ),
    "browser": AppAgentProfile(
        name="browser",
        domain="web",
        processes=("msedge.exe", "chrome.exe", "brave.exe", "firefox.exe"),
        preferred_mode="browser",
        deterministic_first=True,
        supports_live_corrections=False,
    ),
    "files": AppAgentProfile(
        name="files",
        domain="files",
        processes=("explorer.exe",),
        preferred_mode="api",
        deterministic_first=True,
        supports_live_corrections=False,
    ),
    "notepad": AppAgentProfile(
        name="notepad",
        domain="apps",
        processes=("notepad.exe",),
        preferred_mode="uia",
        deterministic_first=True,
        supports_live_corrections=False,
    ),
    "calculator": AppAgentProfile(
        name="calculator",
        domain="apps",
        processes=("calculatorapp.exe", "calc.exe"),
        preferred_mode="uia",
        deterministic_first=True,
        supports_live_corrections=False,
    ),
    "office": AppAgentProfile(
        name="office",
        domain="apps",
        processes=("excel.exe", "winword.exe", "powerpnt.exe"),
        preferred_mode="uia",
        deterministic_first=True,
        supports_live_corrections=False,
    ),
    "generic_uia": AppAgentProfile(
        name="generic_uia",
        domain="apps",
        processes=(),
        preferred_mode="uia",
        deterministic_first=True,
        supports_live_corrections=False,
    ),
}

_PROFILE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("paint", re.compile(r"\b(?:paint|mspaint|draw|sketch|canvas|roof|house|recolou?r)\b", re.IGNORECASE)),
    ("browser", re.compile(r"\b(?:browser|chrome|edge|firefox|brave|tab|website|webpage|search online|https?://|domains?\s+link)\b", re.IGNORECASE)),
    ("files", re.compile(r"\b(?:file|files|folder|directory|downloads?|desktop|rename|move|organize|copy|recycle)\b", re.IGNORECASE)),
    ("calculator", re.compile(r"\b(?:calculator|calc|compute|calculate)\b", re.IGNORECASE)),
    ("notepad", re.compile(r"\b(?:notepad|text editor|note)\b", re.IGNORECASE)),
    ("office", re.compile(r"\b(?:excel|spreadsheet|word|powerpoint|presentation|slide|workbook)\b", re.IGNORECASE)),
)


def select_app_profile(text: str) -> AppAgentProfile:
    """Deterministically pick the best specialist profile for a goal or clause."""
    raw = str(text or "")
    for key, pattern in _PROFILE_PATTERNS:
        if pattern.search(raw):
            return APP_PROFILES[key]
    return APP_PROFILES["generic_uia"]


@dataclass
class OrchestratedSubtask:
    id: str
    brief: str
    app: str
    domain: str
    depends_on: tuple[str, ...] = ()
    status: str = "pending"  # pending, active, done, failed, skipped
    attempts: int = 0
    error: str = ""


@dataclass
class SharedTaskState:
    """Bounded, secret-free state carried across application handoffs."""

    goal: str
    active_app: str = ""
    visited_apps: list[str] = field(default_factory=list)
    handoffs: list[dict[str, Any]] = field(default_factory=list)
    artifacts: list[str] = field(default_factory=list)
    last_verdict: str = ""
    notes: list[str] = field(default_factory=list)

    def switch_app(self, app_name: str, reason: str = "") -> bool:
        target = str(app_name or "").strip().lower()
        if not target or target == self.active_app:
            return False
        prev = self.active_app
        self.active_app = target
        if target not in self.visited_apps:
            self.visited_apps.append(target)
            if len(self.visited_apps) > 16:
                del self.visited_apps[:-16]
        self.handoffs.append({
            "from": prev,
            "to": target,
            "reason": str(reason or "")[:80],
            "ts": time.time(),
        })
        if len(self.handoffs) > 24:
            del self.handoffs[:-24]
        return True

    def add_note(self, note: str) -> None:
        clean = " ".join(str(note or "").split())[:120]
        if clean:
            self.notes.append(clean)
            if len(self.notes) > 12:
                del self.notes[:-12]

    def summary_for_prompt(self) -> str:
        parts: list[str] = []
        if self.active_app:
            parts.append(f"active_app={self.active_app}")
        if len(self.visited_apps) > 1:
            parts.append(f"visited={','.join(self.visited_apps[-4:])}")
        if self.last_verdict:
            parts.append(f"last_verdict={self.last_verdict}")
        return " | ".join(parts)


class HostOrchestrator:
    """Decomposes cross-app goals and tracks specialist handoffs without running actions."""

    def __init__(self, goal: str) -> None:
        self.goal = str(goal or "").strip()
        self.state = SharedTaskState(goal=self.goal)
        self.subtasks: list[OrchestratedSubtask] = self.decompose(self.goal)
        if self.subtasks:
            self.state.switch_app(self.subtasks[0].app, "initial")

    @staticmethod
    def decompose(goal: str) -> list[OrchestratedSubtask]:
        raw = str(goal or "").strip()
        if not raw:
            return []
        clauses = [c.strip(" ,.") for c in _CLAUSE_SPLIT_RE.split(raw) if c.strip(" ,.")]
        if not clauses:
            clauses = [raw]
        tasks: list[OrchestratedSubtask] = []
        prev_id: Optional[str] = None
        for idx, clause in enumerate(clauses[:8], 1):
            profile = select_app_profile(clause)
            sid = f"host_{idx}"
            tasks.append(
                OrchestratedSubtask(
                    id=sid,
                    brief=clause[:140],
                    app=profile.name,
                    domain=profile.domain,
                    depends_on=(prev_id,) if prev_id else (),
                )
            )
            prev_id = sid
        return tasks

    def current_subtask(self) -> Optional[OrchestratedSubtask]:
        for task in self.subtasks:
            if task.status == "active":
                return task
        for task in self.subtasks:
            if task.status == "pending":
                task.status = "active"
                self.state.switch_app(task.app, task.id)
                return task
        return None

    def mark_current(self, status: str, *, verdict: str = "", error: str = "") -> Optional[OrchestratedSubtask]:
        cur = self.current_subtask()
        if cur is None:
            return None
        cur.status = status
        cur.attempts += 1
        cur.error = str(error or "")[:120]
        if verdict:
            self.state.last_verdict = verdict
        if status == "done":
            return self.current_subtask()
        return cur

    def active_profile(self) -> AppAgentProfile:
        cur = self.current_subtask()
        if cur is not None and cur.app in APP_PROFILES:
            return APP_PROFILES[cur.app]
        return APP_PROFILES.get(self.state.active_app, APP_PROFILES["generic_uia"])

    def is_cross_app(self) -> bool:
        return len({t.app for t in self.subtasks}) > 1

    def requires_gateway(self) -> bool:
        return True
