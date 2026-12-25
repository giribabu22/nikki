"""SmolLM2 through Ollama: Nikki's default brain, asked before anything else.

ensure() runs once at startup, off the UI thread. It installs Ollama when the
laptop doesn't have it (Windows, per-user, silent), starts the server, pulls
the SmolLM2 model when it isn't there, and makes a copy of it with a context
window large enough for Nikki's instructions plus the conversation so far
(Ollama's default window would cut her instructions off). Until it finishes,
ready() is False and llm.py uses the other brains exactly as before.

SmolLM can't call tools, so tool calls (the planner, the browser agent) go
to the best installed Ollama model that can: tools_model().

NIKKI_SMOLLM=false turns it off. Unset, it is off on a machine under ~6 GB of
RAM, where Ollama and the model would not fit next to the app; the cloud brain
answers there. NIKKI_SMOLLM_MODEL picks another Ollama tag;
NIKKI_TOOLS_MODEL picks the tool-calling model.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Callable

from nikki.ai import ollama_manager
from nikki.core import debug_log

DEFAULT_MODEL = "smollm2:360m-instruct-q8_0"
CONTEXT_TOKENS = 4096
_RECHECK_S = 15.0
_PULL_ATTEMPTS = 3
_PULL_BACKOFF_S = 5.0

_ready = threading.Event()
_lock = threading.Lock()
_model_name = ""
_tools_model = ""
_rechecking = False


def enabled() -> bool:
    raw = os.getenv("NIKKI_SMOLLM", "").strip().lower()
    if raw:
        return raw not in ("0", "false", "no", "off")
    from nikki.core import resources

    return not resources.tiny_machine()


def should_preload() -> bool:
    """Whether SmolLM should be preloaded/kept loaded right now.

    Returns False when local_brain is in "local" mode and ready so SmolLM
    stays unloaded while Gemma is healthy (P5-F01).
    """
    from nikki.ai import local_brain

    if local_brain.mode() == "local" and local_brain.ready():
        return False
    return enabled()


def model_tag() -> str:
    return os.getenv("NIKKI_SMOLLM_MODEL", "").strip() or DEFAULT_MODEL


def tuned_name(tag: str) -> str:
    return "nikki-" + tag.replace(":", "-").replace("/", "-")


def base_url() -> str:
    return ollama_manager.DEFAULT_OLLAMA_API_URL


def ready() -> bool:
    return enabled() and _ready.is_set()


def model_id() -> str:
    return _model_name or model_tag()


def tools_model() -> str:
    return _tools_model if ready() else ""


def _pick_tools_model() -> str:
    global _tools_model
    preferred = os.getenv("NIKKI_TOOLS_MODEL", "").strip()
    _tools_model = ollama_manager.choose_tools_model(ollama_manager.list_models_detailed(), preferred)
    return _tools_model


def repick_tools_model() -> str:
    try:
        return _pick_tools_model()
    except Exception:
        return _tools_model


def runtime_summary() -> dict:
    try:
        installed = ollama_manager.list_models_detailed()
    except Exception:
        installed = []
    able = [
        m for m in installed
        if m.get("name") and not m["name"].startswith("nikki-") and ollama_manager.can_call_tools(m)
    ]
    able.sort(key=lambda m: m.get("size_bytes", 0))
    return {
        "chat": model_id() if ready() else "",
        "tools": tools_model(),
        "preferred": os.getenv("NIKKI_TOOLS_MODEL", "").strip(),
        "choices": [(m["name"], round(m.get("size_bytes", 0) / 1024**3, 1)) for m in able],
        "low_memory": ollama_manager.low_memory(),
        "low_memory_setting": os.getenv("NIKKI_LOW_MEMORY", "").strip().lower(),
        "external_ollama": ollama_manager.started_externally(),
        "ram_gb": round(ollama_manager.total_ram_bytes() / 1024**3),
        "ceiling_gb": round(ollama_manager.tools_model_ceiling() / 1024**3, 1),
        "cloud_escalate": os.getenv("NIKKI_AGENT_CLOUD_ESCALATE", "").strip().lower() in ("1", "true", "yes", "on"),
    }


def is_endpoint(url: str) -> bool:
    return url.rstrip("/") == base_url().rstrip("/")


def _setup_allowed() -> bool:
    return not os.environ.get("PYTEST_CURRENT_TEST")


def _installed(tag: str, names: list[str]) -> bool:
    return any(ollama_manager._same_model(tag, n) for n in names)


def _tell(title: str, body: str) -> None:
    try:
        from nikki.ui import ui_toast

        ui_toast.post(title, body, "brain", "blue", 8000)
    except Exception:
        pass


_setup_lock = threading.Lock()


def ensure(progress: Callable[[int, str], None] | None = None) -> str:
    """Make SmolLM ready, installing whatever is missing. Returns a one-line
    status; never raises. A second caller waits for the first one's setup."""
    if not enabled():
        return "smollm: off (NIKKI_SMOLLM=false)"
    if not _setup_allowed():
        return "smollm: setup skipped"
    with _setup_lock:
        if _ready.is_set():
            return f"smollm: ready ({model_id()})"
        return _ensure(progress)


def _ensure(progress: Callable[[int, str], None] | None) -> str:
    global _model_name
    try:
        if not ollama_manager.is_installed():
            _tell("Setting up Nikki's brain", "Installing Ollama so Nikki can think on this laptop. This runs once.")
            ok, msg = ollama_manager.install_ollama(progress)
            if not ok:
                return f"smollm: couldn't install Ollama ({msg})"
        ok, msg = ollama_manager.start_ollama()
        if not ok:
            return f"smollm: Ollama didn't start ({msg})"
        tag = model_tag()
        names = ollama_manager.list_models()
        if not _installed(tag, names):
            _tell("Setting up Nikki's brain", f"Downloading {tag}. Nikki uses her other brains until it's ready.")
            ok, msg = False, ""
            for attempt in range(_PULL_ATTEMPTS):
                ok, msg = ollama_manager.pull_model(tag, progress_cb=progress)
                if ok:
                    break
                time.sleep(_PULL_BACKOFF_S * (attempt + 1))
            if not ok:
                return f"smollm: couldn't download {tag} ({msg})"
            names = ollama_manager.list_models()
        chosen = tuned_name(tag)
        if not _installed(chosen, names):
            ok, _msg = ollama_manager.create_model(chosen, tag, {"num_ctx": CONTEXT_TOKENS})
            if not ok:
                chosen = tag
        _model_name = chosen
        tools = _pick_tools_model()
        _ready.set()
        debug_log.log("smol_brain", action="ensure", status="ready", model=chosen, tools_model=tools or "none")
        if not tools:
            return f"smollm: ready ({chosen}); no installed model can call tools -- run `ollama pull qwen2.5:3b`"
        return f"smollm: ready ({chosen}); tools: {tools}"
    except Exception as exc:
        return f"smollm: setup failed ({type(exc).__name__}: {exc})"


def mark_unhealthy() -> None:
    """A request to Ollama failed at the transport level: route around it and
    keep checking in the background until it answers again."""
    global _rechecking
    if _ready.is_set():
        _ready.clear()
        debug_log.log("smol_brain", action="health", status="not_ready")
    with _lock:
        if _rechecking or not _setup_allowed():
            return
        _rechecking = True
    threading.Thread(target=_recheck, name="smol-brain-recheck", daemon=True).start()


def _recheck() -> None:
    global _rechecking
    try:
        while enabled() and not _ready.is_set():
            time.sleep(_RECHECK_S)
            if not should_preload():
                continue
            ok, _msg = ollama_manager.start_ollama()
            if ok and _installed(model_id(), ollama_manager.list_models()):
                _ready.set()
                debug_log.log("smol_brain", action="health", status="ready")
    finally:
        with _lock:
            _rechecking = False
