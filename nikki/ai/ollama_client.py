"""Talks to an Ollama the user runs themselves: which models it has, which one
can call tools, and letting go of the ones Nikki used. Nikki never installs or
starts Ollama and never downloads a model into it."""
from __future__ import annotations

import errno
import os
import threading
import time
from urllib.parse import urlsplit

import requests

from nikki.core import resources

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_API_URL = "http://127.0.0.1:11434/v1"
_RECHECK_S = 60.0
_STARTUP_GRACE_S = 30.0
_startup_deadline = time.monotonic() + _STARTUP_GRACE_S
_ready_seen = False


def mark_ready() -> None:
    """Record that Ollama responded successfully, ending startup warmup grace."""
    global _ready_seen
    _ready_seen = True


def in_startup_grace() -> bool:
    """True while Ollama has not yet responded and the startup readiness deadline remains."""
    return not _ready_seen and time.monotonic() < _startup_deadline


def is_transient_conn_error(exc: BaseException) -> bool:
    """True for connection-refused or connect-timeout errors expected during Ollama startup."""
    if isinstance(
        exc,
        (requests.exceptions.ConnectionError, requests.exceptions.ConnectTimeout, ConnectionRefusedError),
    ):
        return True
    if isinstance(exc, OSError) and (
        getattr(exc, "errno", None) == errno.ECONNREFUSED
        or getattr(exc, "winerror", None) == 10061
    ):
        return True
    return False


def report_conn_issue(where: str, exc: BaseException) -> None:
    """Log transient Ollama connection errors quietly at INFO until startup grace expires."""
    from nikki.core import app_log

    if is_transient_conn_error(exc) and in_startup_grace():
        try:
            app_log.get("ollama").info("%s: Ollama not ready during startup (%s)", where, exc)
        except Exception:
            pass
        return
    app_log.report_error(where, exc)


def is_running(base_url: str = DEFAULT_OLLAMA_URL) -> bool:
    """True if the Ollama HTTP server is running and responding."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    clean = base_url.replace("/v1", "").rstrip("/")
    try:
        r = requests.get(f"{clean}/api/version", timeout=1.8)
        if r.status_code == 200:
            mark_ready()
            return True
    except Exception as _nikki_exc:
        report_conn_issue("ai.ollama_client:29", _nikki_exc)
    try:
        r = requests.get(f"{clean}/api/tags", timeout=1.8)
        if r.status_code == 200:
            mark_ready()
            return True
    except Exception as _nikki_exc:
        report_conn_issue("ai.ollama_client:35", _nikki_exc)
    return False


def list_models_detailed(base_url: str = DEFAULT_OLLAMA_URL) -> list[dict]:
    """Return detailed metadata for all installed models (size, format, family)."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return []
    clean = base_url.replace("/v1", "").rstrip("/")
    try:
        r = requests.get(f"{clean}/api/tags", timeout=2.5)
        if r.status_code == 200:
            mark_ready()
            data = r.json()
            results = []
            for m in data.get("models", []):
                name = m.get("name", "")
                size_bytes = m.get("size", 0)
                size_gb = round(size_bytes / (1024 * 1024 * 1024), 2)
                details = m.get("details", {})
                results.append({
                    "name": name,
                    "size_bytes": size_bytes,
                    "size_str": f"{size_gb} GB" if size_gb > 0 else "Unknown size",
                    "parameter_size": details.get("parameter_size", ""),
                    "quantization": details.get("quantization_level", ""),
                    "family": details.get("family", ""),
                    "capabilities": m.get("capabilities"),
                })
            return results
    except Exception as _nikki_exc:
        report_conn_issue("ai.ollama_client:65", _nikki_exc)
    return []


_EMBED_HINTS = ("embed", "bge-", "minilm", "nomic")

_FAST_MODEL_MAX_BYTES = int(5.5 * 1024**3)

_LOW_MEMORY_MODEL_SHARE = 0.3


def total_ram_bytes() -> int:
    try:
        import psutil

        return int(psutil.virtual_memory().total)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("ai.ollama_client:82", _nikki_exc)
        return 0


def low_memory() -> bool:
    forced = os.getenv("NIKKI_LOW_MEMORY", "").strip().lower()
    if forced in ("1", "true", "yes", "on"):
        return True
    if forced in ("0", "false", "no", "off"):
        return False
    return resources.execution_profile().low_memory


def tools_model_ceiling() -> int:
    if not low_memory():
        return _FAST_MODEL_MAX_BYTES
    total = total_ram_bytes() or 8 * 1024**3
    return min(_FAST_MODEL_MAX_BYTES, int(total * _LOW_MEMORY_MODEL_SHARE))


def unload_model(
    name: str,
    *,
    base_url: str = DEFAULT_OLLAMA_API_URL,
    timeout: float = 3.0,
) -> bool:
    """Ask Ollama to unload `name` immediately (keep_alive=0). Never raises."""
    model = (name or "").strip()
    if not model:
        return False
    clean = base_url.replace("/v1", "").rstrip("/")
    try:
        r = requests.post(
            f"{clean}/api/generate",
            json={"model": model, "keep_alive": 0},
            timeout=timeout,
        )
        if 200 <= r.status_code < 300:
            mark_ready()
            return True
        return False
    except Exception as _nikki_exc:
        report_conn_issue("ai.ollama_client:120", _nikki_exc)
        return False


_used_lock = threading.Lock()

_used_models: set[str] = set()


def note_used(url: str, model: str) -> None:
    if model and is_ollama_url(url):
        with _used_lock:
            _used_models.add(model.strip())


def unload_used_models(*, budget_s: float = 3.0) -> list[str]:
    with _used_lock:
        used = sorted(_used_models)
    if not used:
        return []
    deadline = time.monotonic() + budget_s
    try:
        r = requests.get(f"{DEFAULT_OLLAMA_URL}/api/ps", timeout=min(1.0, budget_s))
        if r.status_code == 200:
            mark_ready()
            loaded = [str(m.get("name") or "") for m in r.json().get("models", [])]
        else:
            loaded = []
    except Exception as _nikki_exc:
        report_conn_issue("ai.ollama_client:144", _nikki_exc)
        return []
    done = []
    for name in loaded:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        if any(_same_model(u, name) for u in used) and unload_model(name, timeout=min(1.0, left)):
            done.append(name)
            with _used_lock:
                _used_models.difference_update({u for u in used if _same_model(u, name)})
    return done


def is_ollama_url(url: str) -> bool:
    """True for an Ollama server on this machine (loopback, port 11434)."""
    parts = urlsplit(url.strip())
    return (parts.hostname or "") in ("localhost", "127.0.0.1", "::1") and parts.port == 11434


def _same_model(configured: str, installed: str) -> bool:
    if configured == installed:
        return True
    return ":" not in configured and installed == f"{configured}:latest"


_TOOL_FAMILY_PREFIXES = (
    "qwen2.5", "qwen3", "qwen2", "llama3.1", "llama3.2", "llama3.3", "mistral", "mixtral",
    "command-r", "granite3", "hermes3", "firefunction", "phi4-mini",
)


def can_call_tools(model: dict) -> bool:
    """Whether an installed model (list_models_detailed) accepts tool calls:
    Ollama's own capabilities list when it reports one, else the model's
    family name."""
    caps = model.get("capabilities")
    if isinstance(caps, list):
        return "tools" in caps
    name = str(model.get("name", "")).lower()
    return name.startswith(_TOOL_FAMILY_PREFIXES)


def choose_tools_model(installed: list[dict], preferred: str = "") -> str:
    """The Ollama model that does Nikki's tool calls (the planner and the
    browser agent): `preferred` when it's installed, else the largest
    installed tool-capable model under tools_model_ceiling(), else the
    smallest one. "" when none can call tools."""
    named = [m for m in installed if m.get("name") and not any(h in m["name"] for h in _EMBED_HINTS)]
    named = [m for m in named if not m["name"].startswith("nikki-") or _same_model(preferred, m["name"])]
    if preferred:
        for m in named:
            if _same_model(preferred, m["name"]):
                return m["name"]
    able = [m for m in named if can_call_tools(m)]
    if not able:
        return ""
    ceiling = tools_model_ceiling()
    fast = [m for m in able if m.get("size_bytes", 0) <= ceiling]
    pick = max(fast, key=lambda m: m.get("size_bytes", 0)) if fast else min(able, key=lambda m: m.get("size_bytes", 0))
    return pick["name"]


_pick_lock = threading.Lock()
_tools_model = ""
_checked_at = 0.0
_checking = False


def repick_tools_model() -> str:
    """Asks the running Ollama which of its models should do the tool calls."""
    global _tools_model, _checked_at
    try:
        installed = list_models_detailed()
        picked = choose_tools_model(installed, os.getenv("NIKKI_TOOLS_MODEL", "").strip()) if installed else ""
    except Exception:
        picked = ""
    with _pick_lock:
        _tools_model = picked
        _checked_at = time.monotonic()
    return picked


def _check() -> None:
    global _checking
    try:
        repick_tools_model()
    finally:
        with _pick_lock:
            _checking = False


def tools_model() -> str:
    """The tool-calling model last seen in the running Ollama, "" when there is
    none. Never waits: an old answer is refreshed in the background."""
    global _checking
    with _pick_lock:
        picked = _tools_model
        stale = not _checked_at or time.monotonic() - _checked_at > _RECHECK_S
        if not stale or _checking or os.environ.get("PYTEST_CURRENT_TEST"):
            return picked
        _checking = True
    threading.Thread(target=_check, name="ollama-check", daemon=True).start()
    return picked


def mark_unhealthy() -> None:
    """A request to Ollama failed: stop sending tool calls there until the next check."""
    global _tools_model, _checked_at
    with _pick_lock:
        _tools_model = ""
        _checked_at = time.monotonic()


def runtime_summary() -> dict:
    from nikki.ai import llm

    try:
        installed = list_models_detailed()
    except Exception:
        installed = []
    able = sorted((m for m in installed if m.get("name") and can_call_tools(m)), key=lambda m: m.get("size_bytes", 0))
    return {
        "chat": llm.chat_model(),
        "tools": tools_model(),
        "preferred": os.getenv("NIKKI_TOOLS_MODEL", "").strip(),
        "choices": [(m["name"], round(m.get("size_bytes", 0) / 1024**3, 1)) for m in able],
        "low_memory": low_memory(),
        "low_memory_setting": os.getenv("NIKKI_LOW_MEMORY", "").strip().lower(),
        "ram_gb": round(total_ram_bytes() / 1024**3),
        "ceiling_gb": round(tools_model_ceiling() / 1024**3, 1),
        "cloud_escalate": os.getenv("NIKKI_AGENT_CLOUD_ESCALATE", "").strip().lower() in ("1", "true", "yes", "on"),
    }
