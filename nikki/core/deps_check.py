"""Checks every dependency Nikki downloads, and fetches what is missing.

    python -m nikki.core.deps_check          report only
    python -m nikki.core.deps_check --fix    download whatever is missing
    python -m nikki.core.deps_check --offline  skip the download-source checks

Each check says OK, MISSING (a fix can download it) or FAIL (something is
broken that a download won't solve). The exit code is 0 when nothing
required is missing or failing.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

OK, MISSING, FAIL, SKIP = "OK", "MISSING", "FAIL", "SKIP"


@dataclass
class Check:
    name: str
    status: str
    detail: str = ""
    required: bool = True
    fix: Callable[[], None] | None = field(default=None, repr=False)

    @property
    def bad(self) -> bool:
        return self.status in (MISSING, FAIL)


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def check_packages() -> Check:
    if getattr(sys, "frozen", False):
        return Check("Python packages", SKIP, "bundled into this build")
    import importlib.metadata as md
    import tomllib

    from packaging.requirements import Requirement

    pyproject = _project_root() / "pyproject.toml"
    if not pyproject.is_file():
        return Check("Python packages", SKIP, "pyproject.toml not found")
    wrong: list[str] = []
    missing: list[str] = []
    for raw in tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["dependencies"]:
        req = Requirement(raw)
        if req.marker and not req.marker.evaluate():
            continue
        try:
            version = md.version(req.name)
        except md.PackageNotFoundError:
            missing.append(str(req))
            continue
        if req.specifier and version not in req.specifier:
            wrong.append(f"{req.name} {version} (wants {req.specifier})")
    if not missing and not wrong:
        return Check("Python packages", OK, "every package in pyproject.toml is installed")

    def fix() -> None:
        subprocess.run([sys.executable, "-m", "pip", "install", *missing, *[w.split(" ")[0] for w in wrong]], check=True)

    detail = ", ".join([*(f"{m} missing" for m in missing), *wrong])
    return Check("Python packages", MISSING, detail, fix=fix)


def check_speech_model() -> Check:
    from nikki.core.config import STT_MODEL

    try:
        from faster_whisper.utils import download_model
    except ImportError as exc:
        return Check("Speech recognition model", FAIL, f"faster-whisper isn't importable ({exc})")
    try:
        path = download_model(STT_MODEL, local_files_only=True)
        return Check("Speech recognition model", OK, f"{STT_MODEL} at {path}")
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.deps_check:85", _nikki_exc)
        return Check("Speech recognition model", MISSING, f"{STT_MODEL} not downloaded",
                     fix=lambda: download_model(STT_MODEL))


def check_voice_model() -> Check:
    from nikki.interaction import kokoro_voice

    if not kokoro_voice.wanted():
        return Check("Voice model (Kokoro)", SKIP, "Kokoro isn't the voice on this PC", required=False)
    if kokoro_voice.files_present():
        return Check("Voice model (Kokoro)", OK, str(kokoro_voice.MODEL_DIR))
    return Check("Voice model (Kokoro)", MISSING, f"~{kokoro_voice.download_size_mb()} MB to download",
                 fix=lambda: kokoro_voice.download())


def check_memory_model() -> Check:
    from nikki.mind import embed_model

    if embed_model.available():
        return Check("Memory recall model", OK, embed_model.REPO, required=False)
    return Check("Memory recall model", MISSING, "~90 MB to download", required=False, fix=embed_model.fetch)


def check_brain() -> Check:
    from nikki.ai import local_brain

    name = "On-device brain (Gemma)"
    if not local_brain.enabled():
        return Check(name, SKIP, "NIKKI_LLM_BACKEND is cloud", required=False)
    problem = local_brain._missing_requirement()
    return Check(name, FAIL if problem else OK, problem or local_brain.model_id())


def check_rust_engine() -> Check:
    if not sys.platform.startswith("win"):
        return Check("Rust engine", SKIP, "Windows only", required=False)
    from nikki.agent.drivers.rust_ctl import default_sidecar_path

    exe = default_sidecar_path()
    if exe.is_file():
        return Check("Rust engine", OK, str(exe))
    return Check("Rust engine", FAIL, f"{exe.name} not found; reinstall Nikki or run 'cargo build --release -p nikki-ctl' in the native folder")


def _sources() -> dict[str, str]:
    from nikki.core.config import STT_MODEL
    from nikki.interaction import kokoro_voice
    from nikki.mind import embed_model

    sources = {
        f"Kokoro {f.name}": f.url for f in (kokoro_voice.MODEL_FILES[kokoro_voice.variant()], kokoro_voice.VOICES_FILE)
    }
    sources["Whisper model"] = f"https://huggingface.co/api/models/Systran/faster-whisper-{STT_MODEL}"
    sources["Memory model"] = f"https://huggingface.co/{embed_model.REPO}/resolve/{embed_model.REVISION}/onnx/model.onnx"
    sources["PyPI"] = "https://pypi.org/simple/phonemizer/"
    return sources


def check_sources(head=None) -> list[Check]:
    import requests
    from nikki.core.permissions import lookup_allowed

    head = head or (lambda url: requests.head(url, allow_redirects=True, timeout=15).status_code)
    checks = []
    for label, url in _sources().items():
        if not lookup_allowed():
            checks.append(Check("Online sources", SKIP, "Enable 'Look things up online' in Nikki Hub Settings.",
                                required=False))
            break
        try:
            code = head(url)
        except Exception as exc:
            checks.append(Check(f"Source: {label}", FAIL, f"unreachable ({type(exc).__name__})", required=False))
            continue
        good = code < 400
        checks.append(Check(f"Source: {label}", OK if good else FAIL, f"HTTP {code}", required=False))
    return checks


CHECKS: tuple[Callable[[], Check], ...] = (
    check_packages,
    check_speech_model,
    check_voice_model,
    check_memory_model,
    check_brain,
    check_rust_engine,
)


def run_checks(online: bool = True) -> list[Check]:
    results = []
    for check in CHECKS:
        try:
            results.append(check())
        except Exception as exc:
            name = check.__name__.removeprefix("check_").replace("_", " ").capitalize()
            results.append(Check(name, FAIL, f"{type(exc).__name__}: {exc}"))
    if online:
        results.extend(check_sources())
    return results


def fix_missing(results: list[Check], log=print) -> list[Check]:
    for check in results:
        if check.status != MISSING or check.fix is None:
            continue
        log(f"  fixing {check.name}...")
        try:
            check.fix()
            check.status, check.detail = OK, f"downloaded ({check.detail})"
        except Exception as exc:
            check.status, check.detail = FAIL, f"download failed: {exc}"
    return results


def report(results: list[Check], log=print) -> int:
    width = max(len(c.name) for c in results)
    for c in results:
        tag = c.status if c.required or c.status == OK else f"{c.status} (optional)"
        log(f"{c.name.ljust(width)}  {tag:<18} {c.detail}")
    return 1 if any(c.bad and c.required for c in results) else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check (and fix) everything Nikki downloads.")
    parser.add_argument("--fix", action="store_true", help="download whatever is missing")
    parser.add_argument("--offline", action="store_true", help="skip the download-source checks")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("core.deps_check:217", _nikki_exc)
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    results = run_checks(online=not args.offline)
    if args.fix and any(c.status == MISSING for c in results):
        print("Downloading what's missing...")
        fix_missing(results)
    return report(results)


if __name__ == "__main__":
    sys.exit(main())
