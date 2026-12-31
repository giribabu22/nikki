"""The offline speech-recognition model's files: where they live, whether
they are complete, and how to download them.

Files come from the model's Hugging Face repository into
DATA_DIR/models/whisper/<name>. A manifest is written last, so a folder
without one (or with a file of the wrong size) is never taken for a finished
download. A copy already in the Hugging Face cache is used as it is."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from typing import Callable, Optional

from nikki.core import config
from nikki.core.fetch import DownloadError, download_file
from nikki.core.save import load_json, save_json_atomic

_NEEDED = ("config.json", "preprocessor_config.json", "model.bin", "tokenizer.json")
_SIZES_MB = {"tiny": 78, "base": 148, "small": 486, "medium": 1530, "large": 3090, "turbo": 1620}


def installed() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


def model_name() -> str:
    return config.STT_MODEL


def size_mb(name: str | None = None) -> int:
    name = name or model_name()
    if "turbo" in name:
        return _SIZES_MB["turbo"]
    return next((mb for key, mb in _SIZES_MB.items() if key in name), 486)


def folder(name: str | None = None) -> Path:
    return config.DATA_DIR / "models" / "whisper" / (name or model_name()).replace("/", "--")


def _complete(path: Path) -> bool:
    manifest = load_json(path / "manifest.json", default=None)
    files = manifest.get("files") if isinstance(manifest, dict) else None
    if not files:
        return False
    try:
        return all((path / name).stat().st_size == size for name, size in files.items())
    except OSError:
        return False


def local_path(name: str | None = None) -> Optional[str]:
    """The folder of a complete copy on this PC, or None."""
    name = name or model_name()
    if _complete(folder(name)):
        return str(folder(name))
    if os.path.isdir(name):
        return name
    try:
        from faster_whisper.utils import download_model

        path = download_model(name, local_files_only=True)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.speech_model:64", _nikki_exc)
        return None
    return path if (Path(path) / "model.bin").is_file() else None


def source(name: str | None = None) -> str:
    """What to hand WhisperModel: our own folder when complete, else the name."""
    name = name or model_name()
    return str(folder(name)) if _complete(folder(name)) else name


def _repo(name: str) -> str:
    if "/" in name:
        return name
    from faster_whisper import utils

    repo = utils._MODELS.get(name)
    if repo is None:
        raise DownloadError(f"unknown speech model {name!r}")
    return repo


def _listing(repo: str) -> tuple[str, list[dict]]:
    import requests

    response = requests.get(f"https://huggingface.co/api/models/{repo}", params={"blobs": "true"}, timeout=30)
    response.raise_for_status()
    info = response.json()
    files = [f for f in info["siblings"]
             if f["rfilename"] in _NEEDED or f["rfilename"].startswith("vocabulary.")]
    if not any(f["rfilename"] == "model.bin" for f in files):
        raise DownloadError(f"{repo} has no speech model in it")
    return info["sha"], files


def download(on_bytes: Callable[[int, int], None] | None = None, name: str | None = None) -> str:
    """Download every file and return the folder. on_bytes(done, total)."""
    name = name or model_name()
    ready = local_path(name)
    if ready:
        return ready
    repo = _repo(name)
    revision, files = _listing(repo)
    target = folder(name)
    total = sum(int(f["size"]) for f in files)
    before = 0
    for item in files:
        file_name, size = item["rfilename"], int(item["size"])
        dest = target / file_name
        if not (dest.is_file() and dest.stat().st_size == size):
            def progress(done: int, _total: int, base: int = before) -> None:
                if on_bytes is not None:
                    on_bytes(base + done, total)

            download_file(f"https://huggingface.co/{repo}/resolve/{revision}/{file_name}", dest,
                          sha256=(item.get("lfs") or {}).get("sha256"), progress=progress)
        if dest.stat().st_size != size:
            dest.unlink(missing_ok=True)
            raise DownloadError(f"{file_name} arrived incomplete")
        before += size
    save_json_atomic(target / "manifest.json",
                     {"repo": repo, "revision": revision, "files": {f["rfilename"]: int(f["size"]) for f in files}})
    return str(target)
