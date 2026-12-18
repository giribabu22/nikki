"""Nikki's helper containers in infrastructure/docker: the isolated browser
and SearXNG search. They start and stop only when the user asks, from
Hub > Tasks > Docker services. Nikki herself stays on Windows, because she
needs the screen, microphone, camera and the user's apps."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

from nikki.core.child_env import child_env
from nikki.core.redact import redact_text

SERVICES = {
    "nikki-browser": "Isolated browser",
    "nikki-search": "Search (SearXNG)",
    "nikki-sandbox": "Execution sandbox",
}
SANDBOX_SERVICE = "nikki-sandbox"
_SERVICE_ALIASES = {"sandbox": SANDBOX_SERVICE}
_SERVICE_PROFILES = {SANDBOX_SERVICE: "sandbox"}
SEARXNG_URL = "http://localhost:8080"
_COMPOSE = Path("infrastructure") / "docker" / "docker-compose.yml"

Runner = Callable[[list[str], float], tuple[int, str, str]]


def compose_file() -> Optional[Path]:
    override = os.getenv("NIKKI_DOCKER_COMPOSE", "").strip()
    candidates = [Path(override)] if override else []
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidates.append(Path(base) / _COMPOSE)
    candidates.append(Path(__file__).resolve().parents[2] / _COMPOSE)
    for path in candidates:
        if path.is_file():
            return path
    return None


def run_command(args: list[str], timeout: float) -> tuple[int, str, str]:
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    done = subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=flags,
        env=child_env(nikki_settings=False),
    )
    return done.returncode, redact_text(done.stdout or ""), redact_text(done.stderr or "")


def docker_state(run: Runner = run_command) -> tuple[bool, str]:
    try:
        code, out, _err = run(["docker", "info", "--format", "{{.ServerVersion}}"], 20)
    except FileNotFoundError:
        return False, "Docker isn't installed. Install Docker Desktop from docker.com, then press Check again."
    except subprocess.TimeoutExpired:
        return False, "Docker didn't answer. Is Docker Desktop still starting?"
    if code != 0:
        return False, "Docker is installed but not running. Start Docker Desktop, then press Check again."
    return True, f"Docker {out.strip()} is running."


def _parse_ps(out: str) -> dict[str, str]:
    text = out.strip()
    if not text:
        return {}
    try:
        rows = json.loads(text)
        rows = rows if isinstance(rows, list) else [rows]
    except ValueError:
        rows = []
        for line in text.splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return {str(r.get("Service")): str(r.get("State") or "").lower() for r in rows if isinstance(r, dict) and r.get("Service")}


def _compose(run: Runner, *args: str, timeout: float) -> tuple[int, str, str]:
    path = compose_file()
    if path is None:
        return 1, "", "missing_compose"
    return run(["docker", "compose", "-f", str(path), *args], timeout)


def status(run: Runner = run_command) -> dict[str, str]:
    code, out, _err = _compose(run, "--profile", "sandbox", "ps", "-a", "--format", "json", timeout=30)
    found = _parse_ps(out) if code == 0 else {}
    return {name: ("running" if found.get(name) == "running" else "stopped") for name in SERVICES}


def _resolve_service(service: str) -> str:
    return _SERVICE_ALIASES.get(service, service)


def _profile_args(service: str) -> list[str]:
    profile = _SERVICE_PROFILES.get(service)
    return ["--profile", profile] if profile else []


def _check(service: str) -> Optional[str]:
    if service not in SERVICES:
        return f"'{service}' isn't one of my containers."
    if compose_file() is None:
        return "I can't find infrastructure/docker/docker-compose.yml next to me."
    return None


def start(service: str, run: Runner = run_command) -> tuple[bool, str]:
    service = _resolve_service(service)
    problem = _check(service)
    if problem:
        return False, problem
    try:
        code, _out, err = _compose(run, *_profile_args(service), "up", "-d", service, timeout=900)
    except subprocess.TimeoutExpired:
        return False, f"{SERVICES[service]} took too long to start; the first start downloads it."
    if code != 0:
        last = (err.strip().splitlines() or ["no details"])[-1]
        return False, f"{SERVICES[service]} didn't start: {last[:200]}"
    return True, f"{SERVICES[service]} is running."


def stop(service: str, run: Runner = run_command) -> tuple[bool, str]:
    service = _resolve_service(service)
    problem = _check(service)
    if problem:
        return False, problem
    try:
        code, _out, err = _compose(run, *_profile_args(service), "stop", service, timeout=120)
    except subprocess.TimeoutExpired:
        return False, f"{SERVICES[service]} didn't stop in time."
    if code != 0:
        last = (err.strip().splitlines() or ["no details"])[-1]
        return False, f"{SERVICES[service]} didn't stop: {last[:200]}"
    return True, f"{SERVICES[service]} stopped."


def sandbox_status(run: Runner = run_command) -> str:
    return status(run).get(SANDBOX_SERVICE, "stopped")


def start_sandbox(run: Runner = run_command) -> tuple[bool, str]:
    return start(SANDBOX_SERVICE, run=run)


def stop_sandbox(run: Runner = run_command) -> tuple[bool, str]:
    return stop(SANDBOX_SERVICE, run=run)


def browser_state_path() -> Path:
    override = os.getenv("NIKKI_AGENT_STORAGE_STATE", "").strip()
    if override:
        return Path(override)
    from nikki.core.config import DATA_DIR

    return DATA_DIR / "agent_browser_state.json"


def has_browser_state(path: Optional[Path] = None) -> bool:
    p = Path(path) if path else browser_state_path()
    return p.is_file() and p.stat().st_size > 2


def clear_browser_state(path: Optional[Path] = None) -> bool:
    p = Path(path) if path else browser_state_path()
    if not p.is_file():
        return False
    p.unlink()
    return True
