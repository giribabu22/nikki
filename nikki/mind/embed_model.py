"""A real sentence-embedding model for memory recall (replaces the hashed
matcher in embed.py when it is installed).

all-MiniLM-L6-v2 (Apache-2.0, 22M parameters), the model publisher's own
ONNX export (onnx/model.onnx, ~87 MB), run with onnxruntime on the CPU so it
never competes with the voice model for the GPU. It is pinned to one
revision. At runtime this loads from the local Hugging Face cache ONLY: the
app never downloads anything by itself. Setup, the Hub or
scripts/fetch_embed_model.py put it there (in DATA_DIR/models/minilm). Without it (or if loading fails for any reason) recall keeps
using the offline hashed matcher.

Memory text is embedded on this machine; nothing is sent anywhere.
"""
from __future__ import annotations

import functools
import os
import threading
from typing import Callable

import numpy as np

from nikki.core import resources
from nikki.core.config import DATA_DIR

REPO = "sentence-transformers/all-MiniLM-L6-v2"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
_TOKENIZER = "tokenizer.json"
_MODEL = "onnx/model.onnx"
_FILES = [_TOKENIZER, _MODEL]
_PINNED = {
    _TOKENIZER: (466_247, "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"),
    _MODEL: (90_405_214, "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452"),
}
MODEL_DIR = DATA_DIR / "models" / "minilm"
SIZE_MB = 91
_MAX_TOKENS = 128
MODEL_FLOOR = 0.25

_lock = threading.Lock()
_loaded: tuple | None = None
_failed = False


def fetch(on_bytes: Callable[[int, int], None] | None = None) -> str:
    """Download the pinned, checksummed model files (explicit, on request).
    on_bytes(done, total) as they arrive."""
    global _failed, _started
    from nikki.core.fetch import download_file

    path = _snapshot()
    if path is None:
        total = sum(size for size, _sha in _PINNED.values())
        before = 0
        for name, (size, sha) in _PINNED.items():
            def progress(done: int, _total: int, base: int = before) -> None:
                if on_bytes is not None:
                    on_bytes(base + done, total)

            dest = MODEL_DIR / name
            if not (dest.is_file() and dest.stat().st_size == size):
                download_file(f"https://huggingface.co/{REPO}/resolve/{REVISION}/{name}", dest,
                              sha256=sha, progress=progress)
            before += size
        path = str(MODEL_DIR)
    with _lock:
        _failed = False
        _started = False
    return path


def _downloaded() -> bool:
    try:
        return all((MODEL_DIR / name).stat().st_size == size for name, (size, _sha) in _PINNED.items())
    except OSError:
        return False


def _snapshot() -> str | None:
    if _downloaded():
        return str(MODEL_DIR)
    try:
        from huggingface_hub import snapshot_download

        path = snapshot_download(REPO, revision=REVISION, allow_patterns=_FILES, local_files_only=True)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("mind.embed_model:86", _nikki_exc)
        return None
    return path if all(os.path.isfile(os.path.join(path, name)) for name in _FILES) else None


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
            import onnxruntime as ort
            from tokenizers import Tokenizer

            tokenizer = Tokenizer.from_file(os.path.join(path, _TOKENIZER))
            tokenizer.enable_truncation(_MAX_TOKENS)
            tokenizer.no_padding()
            options = ort.SessionOptions()
            options.intra_op_num_threads = min(2, os.cpu_count() or 1)
            options.inter_op_num_threads = 1
            session = ort.InferenceSession(
                os.path.join(path, _MODEL), options, providers=["CPUExecutionProvider"]
            )
            inputs = frozenset(i.name for i in session.get_inputs())
            _loaded = (tokenizer, session, inputs)
        except Exception:
            _failed = True
        return _loaded


def available() -> bool:
    """Is the model in the local cache (without loading it)?"""
    return _loaded is not None or (not _failed and _snapshot() is not None)


@functools.lru_cache(maxsize=resources.pick(low=1024, balanced=4096))
def _embed_cached(text: str) -> tuple[float, ...]:
    loaded = _load()
    if loaded is None:
        raise RuntimeError("embedding model not available")
    tokenizer, session, inputs = loaded
    encoding = tokenizer.encode(text)
    ids = np.asarray([encoding.ids], dtype=np.int64)
    mask = np.asarray([encoding.attention_mask], dtype=np.int64)
    feeds = {"input_ids": ids, "attention_mask": mask}
    if "token_type_ids" in inputs:
        feeds["token_type_ids"] = np.zeros_like(ids)
    hidden = session.run(None, feeds)[0]
    weights = mask[..., None].astype(hidden.dtype)
    vec = (hidden * weights).sum(1)[0] / max(float(weights.sum()), 1e-9)
    norm = float(np.linalg.norm(vec))
    return tuple((vec / norm if norm else vec).tolist())


def embed_text(text: str) -> np.ndarray:
    return np.asarray(_embed_cached(text.strip().lower()[:1000]), dtype=float)


_started = False


def _mode() -> str:
    """NIKKI_EMBED_MODEL: "auto" (use the cached model), "on" (the same, but
    also on a low-memory machine) or "off". Unset means auto -- except on a
    low-memory machine (core/resources.py), where the model's ~130 MB is
    left to the voice and recall keeps the hashed matcher."""
    value = os.getenv("NIKKI_EMBED_MODEL", "").strip().lower()
    if value in ("auto", "on", "off"):
        return value
    return resources.pick(low="off", balanced="auto")


def ensure_background() -> None:
    """Load the model on a background thread the first time fuzzy recall is
    used, so no recall ever waits on the load. Idempotent."""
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
