"""Read-only disk and installed-package inventory for Nikki.

Never writes, moves, or deletes any file or model. Uses importlib.metadata
to inspect installed packages without importing heavy runtime modules.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import sys
from pathlib import Path
from typing import Any

DEFAULT_MAX_FILES = 50_000
REPO_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_PACKAGES: tuple[str, ...] = (
    "torch",
    "torchaudio",
    "opencv-contrib-python",
    "opencv-python",
    "mediapipe",
    "faster-whisper",
    "ctranslate2",
    "kokoro-onnx",
    "onnxruntime",
    "omnivoice",
    "ultralytics",
    "litert-lm-api",
    "playwright",
    "PySide6",
    "fastapi",
    "uvicorn",
    "mcp",
    "huggingface-hub",
    "tokenizers",
    "espeakng-loader",
    "phonemizer",
    "numpy",
)


def _mb(num_bytes: int) -> float:
    return round(num_bytes / (1024 * 1024), 2)


def _scan_dir(path: Path, *, max_files: int = DEFAULT_MAX_FILES) -> dict[str, Any]:
    """Read-only directory size scan with symlink skipping and file-count bound."""
    file_count = 0
    total_bytes = 0
    errors = 0
    truncated = False
    stack = [path]

    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            if file_count >= max_files:
                                truncated = True
                                stack.clear()
                                break
                            st = entry.stat(follow_symlinks=False)
                            file_count += 1
                            total_bytes += st.st_size
                    except OSError:
                        errors += 1
        except OSError:
            errors += 1

    return {
        "file_count": file_count,
        "size_bytes": total_bytes,
        "size_mb": _mb(total_bytes),
        "errors": errors,
        "truncated": truncated,
    }


def _default_cache_dirs(repo_root: Path = REPO_ROOT) -> list[tuple[str, Path]]:
    home = Path.home()
    env_data = os.getenv("NIKKI_DATA_DIR", "").strip()
    data_dir = Path(env_data) if env_data else repo_root / "data"

    ollama_env = os.getenv("OLLAMA_MODELS", "").strip()
    ollama_dir = Path(ollama_env) if ollama_env else home / ".ollama" / "models"

    hf_home_env = os.getenv("HF_HOME", "").strip()
    hf_home = Path(hf_home_env) if hf_home_env else home / ".cache" / "huggingface"
    hf_hub_env = os.getenv("HF_HUB_CACHE", "").strip()
    hf_hub = Path(hf_hub_env) if hf_hub_env else hf_home / "hub"

    torch_env = os.getenv("TORCH_HOME", "").strip()
    torch_dir = Path(torch_env) if torch_env else home / ".cache" / "torch"

    pw_env = os.getenv("PLAYWRIGHT_BROWSERS_PATH", "").strip()
    if pw_env and pw_env != "0":
        pw_dir = Path(pw_env)
    elif sys.platform == "win32":
        local_app = os.getenv("LOCALAPPDATA", "").strip()
        pw_dir = (Path(local_app) if local_app else home / "AppData" / "Local") / "ms-playwright"
    else:
        pw_dir = home / ".cache" / "ms-playwright"

    return [
        ("nikki_models", data_dir / "models"),
        ("nikki_kokoro", data_dir / "models" / "kokoro"),
        ("ollama_models", ollama_dir),
        ("huggingface_hub", hf_hub),
        ("whisper_cache", home / ".cache" / "whisper"),
        ("torch_cache", torch_dir),
        ("playwright_browsers", pw_dir),
    ]


def _default_venv_dir(repo_root: Path = REPO_ROOT) -> Path | None:
    if sys.prefix != sys.base_prefix:
        return Path(sys.prefix)
    candidate = repo_root / ".venv"
    return candidate if candidate.exists() else None


def _inspect_packages(package_names: tuple[str, ...]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for name in package_names:
        try:
            dist = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:
            continue
        except Exception:
            continue

        version = ""
        try:
            version = dist.version or ""
        except Exception:
            pass

        found.append({"name": name, "version": version})
    return found


def collect_inventory(
    *,
    cache_dirs: list[tuple[str, Path]] | None = None,
    venv_dir: Path | None = None,
    include_venv: bool = True,
    packages: tuple[str, ...] | None = DEFAULT_PACKAGES,
    max_files: int = DEFAULT_MAX_FILES,
) -> dict[str, Any]:
    """Collect a read-only snapshot of model caches, optional venv size, and packages."""
    cap = max(1, int(max_files))
    dirs = cache_dirs if cache_dirs is not None else _default_cache_dirs()

    caches: list[dict[str, Any]] = []
    for name, raw_path in dirs:
        path = Path(raw_path)
        try:
            exists = path.exists() and path.is_dir()
        except OSError:
            exists = False
        if not exists:
            continue
        stats = _scan_dir(path, max_files=cap)
        caches.append({"name": name, "path": str(path), **stats})

    venv_info: dict[str, Any] | None = None
    if include_venv:
        target_venv = Path(venv_dir) if venv_dir is not None else _default_venv_dir()
        if target_venv is not None:
            try:
                venv_exists = target_venv.exists() and target_venv.is_dir()
            except OSError:
                venv_exists = False
            if venv_exists:
                venv_info = {"path": str(target_venv), **_scan_dir(target_venv, max_files=cap)}

    pkg_list = _inspect_packages(packages) if packages else []

    return {
        "read_only": True,
        "venv": venv_info,
        "model_caches": caches,
        "packages": pkg_list,
    }


def format_text(snapshot: dict[str, Any]) -> str:
    """Format an inventory snapshot as compact human-readable text."""
    lines: list[str] = ["Nikki Resource Inventory (read-only)"]

    venv = snapshot.get("venv")
    if venv:
        trunc = " (truncated)" if venv.get("truncated") else ""
        lines.append(
            f"venv: {venv['path']} — {venv['size_mb']:.2f} MB, {venv['file_count']} files{trunc}"
        )
    else:
        lines.append("venv: skipped or not found")

    caches = snapshot.get("model_caches") or []
    lines.append(f"model_caches ({len(caches)} found):")
    for entry in caches:
        trunc = " (truncated)" if entry.get("truncated") else ""
        err = f", {entry['errors']} errors" if entry.get("errors") else ""
        lines.append(
            f"  - {entry['name']}: {entry['size_mb']:.2f} MB, {entry['file_count']} files{err}{trunc} ({entry['path']})"
        )

    pkgs = snapshot.get("packages") or []
    lines.append(f"packages ({len(pkgs)} installed):")
    if pkgs:
        summary = ", ".join(f"{p['name']}=={p['version']}" if p["version"] else p["name"] for p in pkgs)
        lines.append(f"  {summary}")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only inventory of Nikki model caches, venv size, and installed packages."
    )
    parser.add_argument(
        "--format",
        choices=("json", "text"),
        default="json",
        help="Output format (default: json).",
    )
    parser.add_argument(
        "--no-venv",
        action="store_true",
        help="Skip scanning the Python virtual environment directory.",
    )
    parser.add_argument(
        "--max-files",
        type=int,
        default=DEFAULT_MAX_FILES,
        help=f"Maximum files to count per directory (default: {DEFAULT_MAX_FILES}).",
    )
    args = parser.parse_args(argv)

    snapshot = collect_inventory(
        include_venv=not args.no_venv,
        max_files=args.max_files,
    )
    if args.format == "text":
        print(format_text(snapshot))
    else:
        print(json.dumps(snapshot, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
