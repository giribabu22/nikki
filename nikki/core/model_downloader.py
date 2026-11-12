"""GUI-friendly Model Downloader for zero-terminal first-run setup (Phase 3).

Tracks and downloads the local speech-to-text (`faster-whisper`), voice
(`k2-fsa/OmniVoice`), and optional local-brain models from the UI without
requiring the user to open a terminal. Supports pluggable downloaders so unit
tests verify progress, failure recovery, and persistence completely offline.
"""
from __future__ import annotations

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


DEFAULT_MODELS: tuple[ModelSpec, ...] = (
    ModelSpec(
        key="stt",
        name=f"Speech Recognition ({config.STT_MODEL})",
        description="Local faster-whisper model so Nikki understands your voice offline.",
        size_mb=480 if "small" in config.STT_MODEL else 150,
        required=True,
    ),
    ModelSpec(
        key="tts",
        name="Voice Synthesis (OmniVoice)",
        description="Local voice weights so Nikki speaks in her character voice.",
        size_mb=650,
        required=True,
    ),
)


def _default_download_stt(progress_cb: Callable[[int, str], None]) -> None:
    progress_cb(15, f"Preparing {config.STT_MODEL}...")
    from nikki.interaction import stt

    stt.warmup()
    if not stt.ready():
        raise RuntimeError("Speech recognition model did not finish loading.")
    progress_cb(100, "Speech recognition ready.")


def _default_download_tts(progress_cb: Callable[[int, str], None]) -> None:
    progress_cb(15, "Downloading OmniVoice weights...")
    from nikki.interaction import tts

    if tts.OmniVoice is None:
        raise RuntimeError("OmniVoice package is not installed.")
    model = tts._load_model()
    tts._load_or_bootstrap_voice(model)
    progress_cb(100, "Voice model ready.")


_DEFAULT_FETCHERS: dict[str, Callable[[Callable[[int, str], None]], None]] = {
    "stt": _default_download_stt,
    "tts": _default_download_tts,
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
