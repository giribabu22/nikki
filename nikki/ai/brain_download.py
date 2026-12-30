"""Downloads Nikki's on-device AI brain: the LiteRT-LM runtime (a checked
wheel from PyPI, through core/packs.py) and the Gemma 4 E2B model file from
Hugging Face, pinned to one revision and one SHA-256."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from nikki.core import packs, resources
from nikki.core.fetch import download_file

MODEL_ID = "gemma4-e2b"
REPO = "litert-community/gemma-4-E2B-it-litert-lm"
REVISION = "0cf3bf1bda4b23e529296ca85ea8ba97807e027c"
FILE = "gemma-4-E2B-it.litertlm"
SIZE = 2_588_147_712
SHA256 = "181938105e0eefd105961417e8da75903eacda102c4fce9ce90f50b97139a63c"
URL = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{FILE}"

MIN_RAM_GB = 7.5
GPU_MIN_MB = 5500
_WORKING_SPACE = 4 * 10**9


def model_path() -> Path:
    from nikki.ai.local_llm_server import resolve_model

    return resolve_model(MODEL_ID)


def model_present() -> bool:
    try:
        return model_path().stat().st_size > 10**9
    except OSError:
        return False


def files_present() -> bool:
    return packs.installed("brain") and model_present()


def fits() -> bool:
    return resources.total_ram_gb() >= MIN_RAM_GB


def size_mb() -> int:
    return packs.download_mb("brain") + (0 if model_present() else SIZE // 10**6)


def pick_device() -> str:
    return "gpu" if resources.detect_gpu_memory_mb()[0] >= GPU_MIN_MB else "cpu"


def download(on_bytes: Callable[[int, int], None] | None = None) -> None:
    runtime = packs.download_mb("brain") * 10**6
    model = 0 if model_present() else SIZE
    total = runtime + model

    def report(base: int, limit: int):
        def inner(done: int, _total: int) -> None:
            if on_bytes is not None:
                on_bytes(base + min(done, limit), total)
        return inner

    if runtime:
        ok, message = packs.install("brain", on_bytes=report(0, runtime))
        if not ok:
            raise RuntimeError(message)
    if model:
        download_file(URL, model_path(), sha256=SHA256, progress=report(runtime, model),
                      extra_free_bytes=_WORKING_SPACE)


def has_other_brain() -> bool:
    from nikki.ai import cli_brain, llm

    return cli_brain.selected() is not None or bool(llm.available())


def turn_on() -> None:
    """Use the downloaded brain: on its own when nothing else is connected,
    otherwise next to the brain already in use."""
    from nikki.ai import local_brain
    from nikki.core import settings

    if not local_brain.enabled():
        other = has_other_brain()
        settings.save("NIKKI_LOCAL_LLM_MODEL", MODEL_ID)
        settings.save("NIKKI_LOCAL_LLM_DEVICE", pick_device())
        settings.save("NIKKI_LLM_BACKEND", "hybrid" if other else "local")
    local_brain.start_in_background()
