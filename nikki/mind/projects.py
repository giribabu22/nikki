"""Project intelligence (P5 of docs/NIKKI_INTELLIGENCE_PLAN.md): which
projects the user has asked Nikki to follow, what state they are in, and
what to do next -- from consented, read-only signals only.

Consent: a project is followed only after "track project X". For those
folders (and only those) she runs three read-only git queries -- branch,
changed-file COUNT, last commit time and subject, and how many commits since
the docs last changed. She never reads a diff, a file name or file contents.
git missing or failing just means no signals.
"""
from __future__ import annotations

import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from nikki.core import config
from nikki.core.child_env import child_env
from nikki.core.save import load_json, save_json_atomic

_GIT_TIMEOUT_S = 4.0
_CACHE_TTL_S = 60.0
_DOC_PATHS = ("README.md", "CHANGELOG.md", "docs")
_DIRTY_MANY = 10
_DOCS_STALE_COMMITS = 10


@dataclass(frozen=True)
class Project:
    name: str
    root: str
    phase: str | None = None


class ProjectRegistry:
    """data/projects.json: a list whose entries are either a bare name (a
    project key only, no git -- the P2.2 format) or {"name", "root", "phase"}
    for a tracked project."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = Path(path) if path is not None else config.PROJECTS_FILE
        self._lock = threading.Lock()

    def _entries(self) -> list:
        data = load_json(self._path, [])
        return data if isinstance(data, list) else []

    def tracked(self) -> list[Project]:
        out = []
        for e in self._entries():
            if isinstance(e, dict) and e.get("name") and e.get("root"):
                out.append(Project(str(e["name"]), str(e["root"]), e.get("phase")))
        return out

    def get(self, name: str) -> Project | None:
        low = name.lower()
        return next((p for p in self.tracked() if p.name.lower() == low), None)

    def find_folder(self, name: str) -> Path | None:
        """A folder under PROJECTS_DIR named `name` (case-insensitive)."""
        low = name.strip().lower()
        try:
            for child in config.PROJECTS_DIR.iterdir():
                if child.is_dir() and child.name.lower() == low and not child.name.startswith("."):
                    return child
        except OSError:
            pass
        return None

    def track(self, name: str) -> Project | None:
        """Start following a folder under PROJECTS_DIR. None when there is no
        such folder -- she never guesses a path."""
        folder = self.find_folder(name)
        if folder is None:
            return None
        with self._lock:
            entries = [e for e in self._entries() if not (isinstance(e, dict) and e.get("name", "").lower() == folder.name.lower())
                       and not (isinstance(e, str) and e.lower() == folder.name.lower())]
            entries.append({"name": folder.name, "root": str(folder), "phase": None})
            save_json_atomic(self._path, entries)
        return Project(folder.name, str(folder))

    def untrack(self, name: str) -> bool:
        with self._lock:
            entries = self._entries()
            kept = [e for e in entries if not (isinstance(e, dict) and e.get("name", "").lower() == name.lower())]
            if len(kept) == len(entries):
                return False
            keep_name = next((e["name"] for e in entries if isinstance(e, dict) and e.get("name", "").lower() == name.lower()), name)
            save_json_atomic(self._path, kept + [keep_name])
        return True

    def set_phase(self, name: str, phase: str) -> bool:
        with self._lock:
            entries = self._entries()
            for e in entries:
                if isinstance(e, dict) and e.get("name", "").lower() == name.lower():
                    e["phase"] = phase.strip() or None
                    save_json_atomic(self._path, entries)
                    return True
        return False

    def forget_all(self) -> int:
        with self._lock:
            removed = len(self._entries())
            if removed:
                save_json_atomic(self._path, [])
        clear_cache()
        return removed

    def forget_matching(self, term: str) -> int:
        needle = str(term or "").strip().lower()
        if not needle:
            return 0
        with self._lock:
            entries = self._entries()
            kept = [e for e in entries if needle not in str(list(e.values()) if isinstance(e, dict) else e).lower()]
            if len(kept) != len(entries):
                save_json_atomic(self._path, kept)
        clear_cache()
        return len(entries) - len(kept)


@dataclass(frozen=True)
class GitSignals:
    branch: str | None
    changed_files: int
    last_commit_ts: float | None
    last_subject: str | None
    commits_since_docs: int | None = None
    recent_subjects: tuple[str, ...] = ()

    @property
    def last_commit_age_s(self) -> float | None:
        return None if self.last_commit_ts is None else max(0.0, time.time() - self.last_commit_ts)


def _git(root: str, *args: str) -> str | None:
    exe = shutil.which("git")
    if exe is None:
        return None
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        done = subprocess.run(
            [exe, "-C", root, *args], capture_output=True, text=True, timeout=_GIT_TIMEOUT_S,
            creationflags=flags, encoding="utf-8", errors="replace",
            env=child_env(nikki_settings=False),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def git_signals(root: str) -> GitSignals | None:
    """Read-only repository state, or None when `root` is not a git repo (or
    git is unavailable). Counts files; never lists or reads them."""
    if not Path(root).is_dir():
        return None
    top = (_git(root, "rev-parse", "--show-toplevel") or "").strip()
    if not top or Path(top).resolve() != Path(root).resolve():
        return None
    branch = (_git(root, "rev-parse", "--abbrev-ref", "HEAD") or "").strip() or None
    status = _git(root, "status", "--porcelain")
    changed = len([ln for ln in (status or "").splitlines() if ln.strip()])
    log = _git(root, "log", "-10", "--format=%ct\t%s") or ""
    commits = [ln.split("\t", 1) for ln in log.splitlines() if "\t" in ln]
    last_ts = float(commits[0][0]) if commits else None
    last_subject = commits[0][1].strip() if commits else None
    docs_ts = (_git(root, "log", "-1", "--format=%ct", "--", *_DOC_PATHS) or "").strip()
    since_docs = None
    if docs_ts.isdigit():
        count = (_git(root, "rev-list", "--count", f"--since={int(docs_ts) + 1}", "HEAD") or "").strip()
        since_docs = int(count) if count.isdigit() else None
    return GitSignals(branch, changed, last_ts, last_subject, since_docs, tuple(c[1].strip() for c in commits))


_cache: dict[str, tuple[float, GitSignals | None]] = {}


def signals_for(registry: ProjectRegistry, name: str | None) -> GitSignals | None:
    """Cached git signals for a TRACKED project; None for anything else."""
    if not name:
        return None
    project = registry.get(name)
    if project is None:
        return None
    hit = _cache.get(project.root)
    if hit and time.monotonic() - hit[0] < _CACHE_TTL_S:
        return hit[1]
    signals = git_signals(project.root)
    _cache[project.root] = (time.monotonic(), signals)
    return signals


def clear_cache() -> None:
    _cache.clear()


def _mentions(text: str, name: str) -> bool:
    return name.lower() in text.lower()


def project_tasks(notes, name: str) -> list[dict]:
    """Open to-dos that belong to the project: tagged with it, or naming it."""
    if notes is None:
        return []
    return [t for t in notes.pending_todos() if (t.get("project") or "").lower() == name.lower() or _mentions(t["text"], name)]


def project_knowledge(semantic, name: str) -> dict[str, list[str]]:
    """Decisions and lessons (P4.4) that mention the project."""
    found: dict[str, list[str]] = {"decision": [], "lesson": []}
    if semantic is None:
        return found
    for f in semantic.facts():
        if f["predicate"] in found and _mentions(f["value"], name):
            found[f["predicate"]].append(f["value"])
    return found


def next_steps(name: str, open_tasks: list[dict], git: GitSignals | None, build_failing: bool, today=None, goal_linked=None) -> list[tuple[str, str]]:
    """Ranked (step, reason). A failing build comes first, then the project's
    own tasks by score, then housekeeping the git signals point at."""
    from datetime import date

    from nikki.mind import tasks as tasks_mod

    today = today or date.today()
    steps: list[tuple[str, str]] = []
    if build_failing:
        steps.append(("fix the failing build", "the last build failed"))
    ranked = sorted(
        (tasks_mod.Task.from_item(t) for t in open_tasks),
        key=lambda t: (-tasks_mod.score(t, today, bool(goal_linked and goal_linked(t))), t.estimate_min, t.text),
    )
    steps.extend((t.text, "it's on your list" + (" and overdue" if t.due and t.due < today else "")) for t in ranked[:3])
    if git is not None:
        age = git.last_commit_age_s
        if git.changed_files >= _DIRTY_MANY and (age is None or age > 24 * 3600):
            steps.append((f"commit or stash your {git.changed_files} changed files", "there is a lot of uncommitted work and nothing committed in a day"))
        if git.commits_since_docs is not None and git.commits_since_docs >= _DOCS_STALE_COMMITS:
            steps.append(("update the docs or changelog", f"{git.commits_since_docs} commits since they last changed"))
    return steps


def describe_project(name: str, phase: str | None, git: GitSignals | None, open_tasks: list[dict],
                     knowledge: dict[str, list[str]], steps: list[tuple[str, str]], build_failing: bool) -> str:
    parts = [f"{name}" + (f" is in the {phase} phase." if phase else ".")]
    if git is not None:
        bits = []
        if git.branch:
            bits.append(f"on branch {git.branch}")
        bits.append(f"{git.changed_files} changed file{'s' if git.changed_files != 1 else ''}")
        if git.last_subject and git.last_commit_age_s is not None:
            hours = git.last_commit_age_s / 3600
            when = f"{round(hours * 60)} minutes ago" if hours < 1 else f"{round(hours)} hours ago" if hours < 48 else f"{round(hours / 24)} days ago"
            bits.append(f"last commit {when}: {git.last_subject}")
        parts.append("You're " + ", ".join(bits) + ".")
    if build_failing:
        parts.append("The last build failed.")
    if open_tasks:
        parts.append(f"{len(open_tasks)} open task{'s' if len(open_tasks) != 1 else ''}.")
    if knowledge["decision"]:
        parts.append("You decided: " + knowledge["decision"][-1] + ".")
    if knowledge["lesson"]:
        parts.append("You learned: " + knowledge["lesson"][-1] + ".")
    if steps:
        parts.append(f"A good next step is to {steps[0][0]}, because {steps[0][1]}.")
    else:
        parts.append("I don't see an obvious next step, so that's your call.")
    return " ".join(parts)
