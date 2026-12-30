"""Starts, watches and stops the on-device brain (local_llm_server.py) when
NIKKI_LLM_BACKEND=local, and tells llm.py whether it's there to talk to.

The server is a child process that loads the model in the background
(~4 s for Gemma 4 E2B on the GPU once its kernels are cached; ~15-30 s the
very first time). Until it answers its health check, ready() is False and
llm.py behaves exactly as it would without it: the cloud if a key is set,
otherwise the canned offline lines. Nothing here ever blocks a caller on
the model loading.

A healthy server already on the port (left from a previous run, or started
by hand) is reused rather than fought over.
"""
from __future__ import annotations

import atexit
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import requests

from nikki.core import debug_log, resources
from nikki.core.lifecycle import State, lifecycle
from nikki.core.child_env import child_env
from nikki.core.config import DATA_DIR

_DEFAULT_MODEL = "gemma4-e2b"
_DEFAULT_DEVICE = "gpu"
_DEFAULT_PORT = 9379
_MODEL_HEADROOM_GB = 1.0
LOG_FILE = DATA_DIR / "local_brain.log"
LOG_MAX_BYTES = 2 * 1024 * 1024

_POLL_LOADING_S = 1.0
_POLL_READY_S = 10.0
_HEALTH_TIMEOUT_S = 1.0

_lock = threading.Lock()
_start_lock = threading.Lock()
_process: subprocess.Popen | None = None
_log_handle = None
_ready = threading.Event()
_recheck = threading.Event()
_watcher: threading.Thread | None = None
_starter: threading.Thread | None = None
_starter_generation = -1
_generation = 0


def mode() -> str:
    """NIKKI_LLM_BACKEND: "cloud" (default), "local" (on-device first, cloud
    as the fallback) or "hybrid" (cloud first, on-device when the cloud is
    failing or rate-limited). Anything else counts as cloud."""
    value = os.getenv("NIKKI_LLM_BACKEND", "cloud").strip().lower()
    return value if value in ("local", "hybrid") else "cloud"


def enabled() -> bool:
    """Whether the on-device server should be started at all."""
    return mode() in ("local", "hybrid")


def _model() -> str:
    return os.getenv("NIKKI_LOCAL_LLM_MODEL", _DEFAULT_MODEL).strip() or _DEFAULT_MODEL


def _device() -> str:
    device = os.getenv("NIKKI_LOCAL_LLM_DEVICE", _DEFAULT_DEVICE).strip().lower()
    return device if device in ("gpu", "cpu") else _DEFAULT_DEVICE


def _port() -> int:
    try:
        return int(os.getenv("NIKKI_LOCAL_LLM_PORT", str(_DEFAULT_PORT)))
    except ValueError:
        return _DEFAULT_PORT


def base_url() -> str:
    return f"http://127.0.0.1:{_port()}/v1"


def model_id() -> str:
    """What llm.py puts in the request's "model" field (the server serves one
    model and doesn't check it, but logs and debug output read better)."""
    return Path(_model()).stem if _model().endswith(".litertlm") else _model()


def _healthy() -> bool:
    try:
        return requests.get(f"{base_url()}/models", timeout=_HEALTH_TIMEOUT_S).status_code == 200
    except requests.RequestException:
        return False


def ready() -> bool:
    """True when local mode is on and the server is up with its model
    loaded. Never blocks."""
    return enabled() and _ready.is_set()


def failed() -> bool:
    """True only on evidence the local brain cannot come up: its start
    failed, or the server process Nikki launched has exited."""
    if not enabled() or _ready.is_set():
        return False
    if lifecycle.get("local_model").state == State.FAILED:
        return True
    with _lock:
        proc = _process
    return proc is not None and proc.poll() is not None


def mark_unhealthy() -> None:
    """A request to the server just failed at the transport level: stop
    routing to it until the next health check says otherwise."""
    if _ready.is_set():
        _ready.clear()
        lifecycle.set("local_model", State.DEGRADED)
        debug_log.log("local_brain", action="health", status="not_ready")
    _recheck.set()


def _watch() -> None:
    while True:
        _check_health()
        _recheck.wait(_POLL_READY_S if _ready.is_set() else _POLL_LOADING_S)
        _recheck.clear()


def _check_health() -> None:
    with _lock:
        generation = _generation
        revision = lifecycle.get("local_model")
        if revision.state in (State.STOPPING, State.STOPPED):
            return
    healthy = _healthy()
    with _lock:
        if generation != _generation:
            return
        if healthy != _ready.is_set():
            updated = lifecycle.set("local_model", State.RUNNING if healthy else State.DEGRADED,
                                    expected=revision.revision)
            if updated is None:
                return
            (_ready.set if healthy else _ready.clear)()
            debug_log.log("local_brain", action="health", status="ready" if healthy else "not_ready")
            if healthy:
                print("Nikki: local brain ready", flush=True)


def _ensure_watcher() -> None:
    global _watcher
    with _lock:
        if _watcher is None:
            _watcher = threading.Thread(target=_watch, name="local-brain-health", daemon=True)
            _watcher.start()


def _missing_requirement() -> str | None:
    """Why the server can't start here, or None."""
    import importlib.util

    from nikki.core import packs

    packs.activate()
    if importlib.util.find_spec("litert_lm") is None:
        return "the AI engine isn't installed (download it in Nikki Hub, Help, Run setup again)"
    from nikki.ai.local_llm_server import resolve_model

    path = resolve_model(_model())
    try:
        exists = path.exists()
    except OSError as exc:
        return f"can't read the model at {path} ({exc})"
    if not exists:
        return (
            f"no model at {path} (litert-lm import "
            "--from-huggingface-repo litert-community/gemma-4-E2B-it-litert-lm "
            "gemma-4-E2B-it.litertlm gemma4-e2b)"
        )
    return _not_enough_memory(path)


def _not_enough_memory(path) -> str | None:
    """Why this machine can't hold the model right now, or None. Loading a
    multi-GB model into RAM that isn't there doesn't fail -- it swaps, and
    the whole PC (her voice and ears included) crawls for minutes. Only the
    CPU backend is checked: on the GPU the weights live in VRAM."""
    if _device() != "cpu":
        return None
    try:
        need_gb = path.stat().st_size / 2**30 + _MODEL_HEADROOM_GB
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.local_brain:198", _nikki_exc)
        return None
    free_gb = resources.available_ram_gb()
    if free_gb <= 0 or free_gb >= need_gb:
        return None
    return (f"not enough free memory for the on-device model ({free_gb:.1f} GB free, about {need_gb:.1f} GB needed)"
            " -- close some apps, or set NIKKI_LLM_BACKEND=cloud")


def start() -> bool:
    """Start the server in the background if local mode is on. Returns
    whether a server is (or is becoming) available. Safe to call twice."""
    if not enabled():
        return False
    with _lock:
        generation = _generation
    return _start(generation)


def start_in_background() -> bool:
    """Schedule startup once; True means accepted, not that the model is ready."""
    global _starter, _starter_generation
    if not enabled():
        return False
    with _lock:
        if _process is not None and _process.poll() is None:
            return True
        if _starter is not None and _starter.is_alive() and _starter_generation == _generation:
            return True
        _starter_generation = _generation
        _starter = threading.Thread(target=_start_quietly, args=(_generation,), name="local-brain-start", daemon=True)
        _starter.start()
    return True


def _start_quietly(generation: int) -> None:
    try:
        _start(generation)
    except Exception as exc:
        print(f"Nikki: local brain not started -- {type(exc).__name__}: {exc}", flush=True)
        debug_log.log("local_brain", action="start", status="error", error=type(exc).__name__)


def _start(generation: int) -> bool:
    with _start_lock:
        with _lock:
            if generation != _generation:
                return False
            if _process is not None and _process.poll() is None:
                return True
            state = lifecycle.get("local_model").state
            initial = State.RECOVERING if state in (State.FAILED, State.DEGRADED) else State.INITIALIZING
            revision = lifecycle.set("local_model", initial)
        try:
            return _start_server(generation)
        except BaseException as exc:
            lifecycle.set("local_model", State.FAILED, expected=revision, error=exc)
            raise


def _cancelled(generation: int | None) -> bool:
    with _lock:
        return generation is not None and generation != _generation


def _start_server(generation: int | None = None):
    global _process, _log_handle
    revision = lifecycle.get("local_model").revision
    if _healthy():
        if _cancelled(generation):
            return False
        if lifecycle.set("local_model", State.RUNNING, expected=revision) is None:
            return False
        print(f"Nikki: using the local brain already running on {base_url()}", flush=True)
        _ensure_watcher()
        return True
    problem = _missing_requirement()
    if problem:
        if _cancelled(generation):
            return False
        if lifecycle.set("local_model", State.FAILED, expected=revision) is None:
            return False
        print(f"Nikki: local brain not started -- {problem}", flush=True)
        debug_log.log("local_brain", action="start", status="unavailable")
        return False
    if getattr(sys, "frozen", False):
        cmd = [
            sys.executable, "--local-brain-server",
            "--model", _model(), "--backend", _device(), "--port", str(_port()), "--parent-pid", str(os.getpid()),
        ]
    else:
        cmd = [
            sys.executable, "-m", "nikki.ai.local_llm_server",
            "--model", _model(), "--backend", _device(), "--port", str(_port()), "--parent-pid", str(os.getpid()),
        ]
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    with _lock:
        if generation is not None and generation != _generation:
            debug_log.log("local_brain", action="start", status="cancelled")
            return False
        _rotate_log()
        _log_handle = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
        _log_handle.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} starting: {' '.join(cmd[1:])}\n")
        try:
            _process = subprocess.Popen(
                cmd,
                stdout=_log_handle,
                stderr=subprocess.STDOUT,
                creationflags=flags,
                env=child_env(nikki_settings=True),
            )
        except BaseException:
            _log_handle.close()
            _log_handle = None
            raise
    print(f"Nikki: loading the local brain ({model_id()} on {_device()}) in the background...", flush=True)
    debug_log.log("local_brain", action="start", status="started", model=model_id(), device=_device())
    _ensure_watcher()
    return True


def _rotate_log() -> None:
    try:
        if LOG_FILE.stat().st_size > LOG_MAX_BYTES:
            LOG_FILE.replace(LOG_FILE.with_name(LOG_FILE.name + ".1"))
    except OSError:
        pass


def clear_log() -> None:
    LOG_FILE.with_name(LOG_FILE.name + ".1").unlink(missing_ok=True)
    with _lock:
        if _log_handle is not None:
            _log_handle.flush()
            _log_handle.seek(0)
            _log_handle.truncate()
            return
    try:
        LOG_FILE.unlink(missing_ok=True)
    except PermissionError:
        with open(LOG_FILE, "wb"):
            pass


def stop() -> None:
    """Stop the server this process started (one it merely reused is left
    alone). Called at exit; the server also exits on its own if Nikki dies."""
    with lifecycle.operation("local_model", State.STOPPING, State.STOPPED):
        _stop_server()


def _stop_server():
    global _process, _log_handle, _generation
    with _lock:
        _generation += 1
        _ready.clear()
        process, _process = _process, None
        handle, _log_handle = _log_handle, None
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
    if handle is not None:
        handle.close()


atexit.register(stop)
