"""GUI-friendly Model Downloader for zero-terminal first-run setup (Phase 3).

Tracks and downloads the local speech-to-text (`faster-whisper`), voice
(`k2-fsa/OmniVoice`), and memory recall models from the UI without
requiring the user to open a terminal. Supports pluggable downloaders so unit
tests verify progress, failure recovery, and persistence completely offline.
"""
from __future__ import annotations

import sys
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from nikki.core import config
from nikki.core.save import load_json, save_json_atomic

MODELS_STATE_FILE = config.DATA_DIR / "models_ready.json"


@dataclass(frozen=True)
class ModelSpec:
    key: str
    name: str
    description: str
    size_mb: int
    required: bool = True


def _tts_spec() -> ModelSpec:
    """The voice row: Kokoro when that's the voice she'll use (the default),
    else OmniVoice. Asked without importing tts (or anything heavy)."""
    from nikki.interaction import kokoro_voice

    if kokoro_voice.wanted():
        return ModelSpec(
            key="tts",
            name="Voice Synthesis (Kokoro)",
            description="Nikki's local voice: a small model that runs on the CPU, no GPU needed.",
            size_mb=kokoro_voice.download_size_mb(),
            required=True,
        )
    return ModelSpec(
        key="tts",
        name="Voice Synthesis (OmniVoice)",
        description="Local voice weights so Nikki speaks in her character voice.",
        size_mb=650,
        required=True,
    )


DEFAULT_MODELS: tuple[ModelSpec, ...] = (
    ModelSpec(
        key="stt",
        name=f"Speech Recognition ({config.STT_MODEL})",
        description="Local faster-whisper model so Nikki understands your voice offline.",
        size_mb=480 if "small" in config.STT_MODEL else 150,
        required=True,
    ),
    _tts_spec(),
    ModelSpec(
        key="memory",
        name="Memory Recall (MiniLM)",
        description="A small model that helps Nikki find what you told her before, even in other words.",
        size_mb=90,
        required=False,
    ),
)


def _as_percent(progress_cb: Callable[[int, str], None], label: str) -> Callable[[int, int], None]:
    def on_bytes(done: int, total: int) -> None:
        pct = min(99, int(100 * done / total)) if total else 0
        progress_cb(pct, f"{label} ({done / 1e6:.0f} of {total / 1e6:.0f} MB)")
    return on_bytes


def _files_on_disk(key: str) -> bool:
    """Is the model behind a row really on this PC? A saved "ready" mark
    alone doesn't count."""
    from nikki.core import setup_downloads

    if key == "tts":
        from nikki.interaction import kokoro_voice

        return setup_downloads.is_ready("voice") or not kokoro_voice.wanted()
    return setup_downloads.is_ready({"stt": "speech"}.get(key, key))


def _default_download_memory(progress_cb: Callable[[int, str], None]) -> None:
    from nikki.mind import embed_model

    if not embed_model.available():
        embed_model.fetch(_as_percent(progress_cb, "Downloading the memory recall model"))
    if not embed_model.available():
        raise RuntimeError("the memory model downloaded but isn't readable")
    _mark_model_ready("memory")
    progress_cb(100, "Memory recall ready ✓")


def _mark_model_ready(key: str) -> None:
    try:
        saved = load_json(MODELS_STATE_FILE, {})
        models = saved.get("models", {}) if isinstance(saved, dict) else {}
        models[key] = "ready"
        save_json_atomic(
            MODELS_STATE_FILE,
            {
                "updated_at": datetime.now().isoformat(timespec="seconds"),
                "models": models,
            },
        )
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.model_downloader:115", _nikki_exc)


def _bootstrap_missing_packages(
    progress_cb: Callable[[int, str], None], pct: int, feature: str
) -> None:
    """Install missing runtime packages when running from source; fail clearly if packaged."""
    if getattr(sys, "frozen", False):
        raise RuntimeError(
            f"{feature} dependencies are missing from this packaged build. Please reinstall Nikki."
        )
    try:
        from scripts import bootstrap_dependencies
    except ImportError as exc:
        raise RuntimeError(
            f"{feature} dependencies are not installed and bootstrap_dependencies is unavailable."
        ) from exc
    bootstrap_dependencies.bootstrap(progress_cb=lambda msg: progress_cb(pct, str(msg)))


def _default_download_stt(progress_cb: Callable[[int, str], None]) -> None:
    progress_cb(10, f"Loading speech recognition model ({config.STT_MODEL})…")
    try:
        from nikki.interaction import stt
    except (ImportError, OSError):
        stt = None

    if stt is None or not hasattr(stt, "warmup"):
        progress_cb(20, "Speech packages missing — downloading dependencies…")
        try:
            _bootstrap_missing_packages(progress_cb, 35, "Speech recognition")
            import importlib
            import nikki.interaction.stt as stt_mod
            importlib.reload(stt_mod)
            stt = stt_mod
        except Exception as exc:
            raise RuntimeError(f"Package download failed: {exc}") from exc

    from nikki.interaction import speech_model

    speech_model.download(_as_percent(progress_cb, "Downloading the speech model"))
    if getattr(stt, "STT_BACKEND", "") == "google":
        _mark_model_ready("stt")
        progress_cb(100, "Speech model downloaded ✓")
        return
    progress_cb(99, "Warming up speech model…")
    result = stt.warmup(blocking=True, force_retry=True)
    if not result:
        progress_cb(50, "Faster-whisper not ready — downloading package…")
        try:
            _bootstrap_missing_packages(progress_cb, 60, "Speech recognition")
            result = stt.warmup(blocking=True, force_retry=True)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("core.model_downloader:168", _nikki_exc)

    if not result:
        raise RuntimeError(
            "Speech recognition model could not be loaded. "
            f"Model: {config.STT_MODEL}. Check that faster-whisper and ctranslate2 are installed."
        )
    _mark_model_ready("stt")
    progress_cb(100, "Speech recognition ready ✓")


def _download_kokoro(tts, progress_cb: Callable[[int, str], None]) -> None:
    """Kokoro's files (~340 MB, checksummed), then one warm-up line."""
    progress_cb(10, "Getting Nikki's voice (Kokoro)…")
    tts._load_kokoro(lambda pct, msg: progress_cb(10 + int(pct * 0.8), msg))
    _mark_model_ready("tts")
    progress_cb(100, "Voice synthesis ready ✓")


def _default_download_tts(progress_cb: Callable[[int, str], None]) -> None:
    progress_cb(10, "Loading voice synthesis module…")
    try:
        from nikki.interaction import tts
    except (ImportError, OSError):
        tts = None

    if tts is not None and tts.voice_backend() == "kokoro":
        _download_kokoro(tts, progress_cb)
        return
    if tts is not None and tts.voice_backend() == "light":
        _mark_model_ready("tts")
        progress_cb(100, "Using Windows' built-in voice ✓")
        return

    if tts is not None:
        tts._import_voice_stack()
    if tts is None or getattr(tts, "OmniVoice", None) is None:
        progress_cb(20, "Voice synthesis packages missing — downloading dependencies…")
        try:
            _bootstrap_missing_packages(progress_cb, 35, "Voice synthesis")
            import importlib
            import nikki.interaction.tts as tts_mod
            importlib.reload(tts_mod)
            tts = tts_mod
            tts._import_voice_stack()
        except Exception as exc:
            raise RuntimeError(f"Package download failed: {exc}") from exc

    if getattr(tts, "OmniVoice", None) is None:
        raise RuntimeError(
            "OmniVoice package is not installed.\n"
            "Run:  pip install omnivoice"
        )

    progress_cb(20, "Downloading OmniVoice weights from HuggingFace Hub (~650 MB on first run)…")
    _torch = getattr(tts, "torch", None)
    if _torch is not None and _torch.cuda.is_available():
        try:
            t = _torch.zeros(1, 1, 1, 1, device="cuda")
            _torch.nn.functional.conv2d(t, t)
        except Exception as exc:
            if "cudnn" in str(exc).lower():
                progress_cb(25, "cuDNN sublibrary unavailable — using native CUDA kernels instead…")
                _torch.backends.cudnn.enabled = False

    try:
        progress_cb(30, "Loading voice model (may take 30–60 s on first run)…")
        model = tts._load_model()
        progress_cb(70, "Generating voice identity (runs once, saved for all future sessions)…")
        tts._load_or_bootstrap_voice(model)
    except Exception as exc:
        if "cudnn" in str(exc).lower() and _torch is not None:
            progress_cb(50, "cuDNN error — disabling and retrying with native CUDA kernels…")
            _torch.backends.cudnn.enabled = False
            model = tts._load_model()
            tts._load_or_bootstrap_voice(model)
        else:
            raise
    _mark_model_ready("tts")
    progress_cb(100, "Voice synthesis ready ✓")


_DEFAULT_FETCHERS: dict[str, Callable[[Callable[[int, str], None]], None]] = {
    "stt": _default_download_stt,
    "tts": _default_download_tts,
    "memory": _default_download_memory,
}


class ModelDownloader:
    def __init__(
        self,
        specs: tuple[ModelSpec, ...] = DEFAULT_MODELS,
        fetchers: dict[str, Callable[[Callable[[int, str], None]], None]] | None = None,
        state_path: Path | None = None,
    ) -> None:
        self.specs = specs
        self._fetchers = dict(_DEFAULT_FETCHERS if fetchers is None else fetchers)
        self._state_path = Path(state_path) if state_path is not None else MODELS_STATE_FILE
        self._lock = threading.Lock()
        saved = load_json(self._state_path, {})
        saved_models = saved.get("models", {}) if isinstance(saved, dict) else {}
        if fetchers is None:
            saved_models = {spec.key: "ready" for spec in self.specs if _files_on_disk(spec.key)}
        self.statuses: dict[str, dict] = {
            spec.key: {
                "status": "ready" if saved_models.get(spec.key) == "ready" else "pending",
                "progress": 100 if saved_models.get(spec.key) == "ready" else 0,
                "message": "Ready" if saved_models.get(spec.key) == "ready" else "Not downloaded yet",
            }
            for spec in self.specs
        }

    def all_ready(self) -> bool:
        with self._lock:
            return all(
                self.statuses[s.key]["status"] == "ready"
                for s in self.specs
                if s.required
            )

    def _save(self) -> None:
        save_json_atomic(
            self._state_path,
            {
                "updated_at": datetime.now().isoformat(timespec="seconds"),
                "models": {k: v["status"] for k, v in self.statuses.items()},
            },
        )

    def download_one(
        self,
        key: str,
        on_progress: Callable[[str, str, int, str], None] | None = None,
    ) -> bool:
        fetcher = self._fetchers.get(key)
        if fetcher is None:
            return False

        def _update(status: str, pct: int, msg: str) -> None:
            with self._lock:
                self.statuses[key] = {"status": status, "progress": pct, "message": msg}
            if on_progress is not None:
                on_progress(key, status, pct, msg)

        _update("downloading", 5, "Starting download...")
        try:
            fetcher(lambda pct, msg: _update("downloading", pct, msg))
            _update("ready", 100, "Ready")
            with self._lock:
                self._save()
            return True
        except Exception as exc:
            _update("error", 0, f"Download failed: {exc}")
            with self._lock:
                self._save()
            return False

    def download_all(
        self,
        on_progress: Callable[[str, str, int, str], None] | None = None,
    ) -> bool:
        ok = True
        for spec in self.specs:
            if self.statuses[spec.key]["status"] == "ready":
                if on_progress is not None:
                    on_progress(spec.key, "ready", 100, "Ready")
                continue
            if not self.download_one(spec.key, on_progress=on_progress):
                ok = False
        return ok
