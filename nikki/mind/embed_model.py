"""A real sentence-embedding model for memory recall (replaces the hashed
matcher in embed.py when it is installed).

all-MiniLM-L6-v2 (Apache-2.0, 22M parameters, ~91 MB), run on the CPU so it
never competes with the voice model for the GPU. It is pinned to one
revision. At runtime this loads from the local Hugging Face cache ONLY: the
app never downloads anything by itself. Run scripts/fetch_embed_model.py once
to put it there. Without it (or if loading fails for any reason) recall keeps
using the offline hashed matcher.

Memory text is embedded on this machine; nothing is sent anywhere.
"""
from __future__ import annotations

import functools
import os
import threading

import numpy as np

from nikki.core import resources

REPO = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
_FILES = ["*.json", "*.txt", "model.safetensors"]
_MAX_TOKENS = 128
MODEL_FLOOR = 0.25  # related pairs score ~0.3-0.6, unrelated under ~0.15

_lock = threading.Lock()
_loaded: tuple | None = None
_failed = False


def fetch() -> str:
    """Download the pinned model into the local cache (explicit, on request)."""
    from huggingface_hub import snapshot_download

    return snapshot_download(REPO, revision=REVISION, allow_patterns=_FILES, ignore_patterns=["data_config.json"])


def _snapshot() -> str | None:
    try:
        from huggingface_hub import snapshot_download

        return snapshot_download(REPO, revision=REVISION, allow_patterns=_FILES,
                                 ignore_patterns=["data_config.json"], local_files_only=True)
    except Exception:
        return None


def _load():
    global _loaded, _failed
    with _lock:
        if _loaded is not None or _failed:
            return _loaded
        path = _snapshot()
        if path is None:
            _failed = True
            return None
        try:
            import torch
            from transformers import AutoModel, AutoTokenizer

            tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
            model = AutoModel.from_pretrained(path, local_files_only=True).eval()
            torch.set_num_threads(min(2, torch.get_num_threads()))  # leave the CPU to everything else
            _loaded = (tokenizer, model, torch)
        except Exception:
            _failed = True
        return _loaded


def available() -> bool:
    """Is the model in the local cache (without loading it)?"""
    return _loaded is not None or (not _failed and _snapshot() is not None)


# Each cached vector is a few KB as a tuple of floats; a quarter of the
# entries on a low-memory machine.
@functools.lru_cache(maxsize=resources.pick(low=1024, balanced=4096))
def _embed_cached(text: str) -> tuple[float, ...]:
    loaded = _load()
    if loaded is None:
        raise RuntimeError("embedding model not available")
    tokenizer, model, torch = loaded
    batch = tokenizer([text], padding=True, truncation=True, max_length=_MAX_TOKENS, return_tensors="pt")
    with torch.no_grad():
        hidden = model(**batch).last_hidden_state
    mask = batch["attention_mask"].unsqueeze(-1).to(hidden.dtype)
    pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1e-9)  # mean pooling, as the model was trained
    vec = pooled[0].numpy()
    norm = float(np.linalg.norm(vec))
    return tuple((vec / norm if norm else vec).tolist())


def embed_text(text: str) -> np.ndarray:
    return np.asarray(_embed_cached(text.strip().lower()[:1000]), dtype=float)


_started = False


def _mode() -> str:
    """NIKKI_EMBED_MODEL: "auto" (use the cached model), "on" (the same, but
    also on a low-memory machine) or "off". Unset means auto -- except on a
    low-memory machine (core/resources.py), where torch plus the model is a
    few hundred MB the PC can't spare and recall keeps the hashed matcher."""
    value = os.getenv("NIKKI_EMBED_MODEL", "").strip().lower()
    if value in ("auto", "on", "off"):
        return value
    return resources.pick(low="off", balanced="auto")


def ensure_background() -> None:
    """Load the model on a background thread the first time fuzzy recall is
    used, so no recall ever waits on the ~10 s import. Idempotent."""
    global _started
    if _mode() == "off":
        return
    with _lock:
        if _started or _failed:
            return
        _started = True
    threading.Thread(target=install, name="embed-model", daemon=True).start()


def install() -> bool:
    """Plug the model into embed.py when it is cached and loads. True if it did.
    Safe to call twice; False (and nothing changed) when it is missing."""
    from nikki.mind import embed

    if not available() or _load() is None:
        return False
    embed.set_embedder(embed_text, floor=MODEL_FLOOR)
    return True
