"""Optional add-ons that are downloaded the first time a feature needs them,
so the installer stays small and a low-RAM PC never carries what it never uses.

Each pack is a list of pinned wheels fetched from PyPI over HTTPS, checked
against PyPI's SHA-256, unpacked with a path-escape guard into
<writable root>/packages and put on sys.path. No Python or pip is needed on
the user's PC.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import sys
import threading
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional


@dataclass(frozen=True)
class Pack:
    name: str
    title: str
    purpose: str
    modules: tuple[str, ...]
    wheels: tuple[tuple[str, str], ...]
    size_mb: int
    needs: tuple[str, ...] = ()


PACKS: dict[str, Pack] = {
    "camera": Pack(
        "camera", "Camera support", "camera preview, presence and face unlock",
        ("cv2",), (("opencv-contrib-python", "4.10.0.84"),), 46,
    ),
    "gestures": Pack(
        "gestures", "Hand and head gestures", "gesture control and hand games",
        ("mediapipe",),
        (("mediapipe", "0.10.18"), ("protobuf", "4.25.9"), ("absl-py", "2.5.0"),
         ("flatbuffers", "25.12.19"), ("attrs", "26.1.0")),
        52, needs=("camera",),
    ),
    "browser": Pack(
        "browser", "Browser control", "music, meetings and web tasks in your browser",
        ("playwright",), (("playwright", "1.65.2"), ("greenlet", "3.1.1"), ("pyee", "12.0.0")),
        43,
    ),
}

_lock = threading.Lock()


def packages_dir() -> Path:
    from nikki.core.config import WRITABLE_ROOT

    return WRITABLE_ROOT / "packages"


def activate() -> None:
    folder = packages_dir()
    if folder.is_dir() and str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
        importlib.invalidate_caches()


def _present(module: str) -> bool:
    if module in sys.modules:
        return True
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def missing(name: str) -> list[str]:
    activate()
    todo: list[str] = []
    for dep in PACKS[name].needs:
        todo += [n for n in missing(dep) if n not in todo]
    if not all(_present(module) for module in PACKS[name].modules):
        todo.append(name)
    return todo


def installed(name: str) -> bool:
    return not missing(name)


def download_mb(name: str) -> int:
    return sum(PACKS[n].size_mb for n in missing(name))


def describe(name: str) -> str:
    pack = PACKS[name]
    return f"{pack.title} ({pack.purpose}) needs a one-time download of about {download_mb(name)} MB."


def _supported_tags() -> list[str]:
    from packaging.tags import sys_tags

    return [str(tag) for tag in sys_tags()]


def _pick_wheel(files: list[dict], supported: list[str]) -> Optional[dict]:
    from packaging.utils import InvalidWheelFilename, parse_wheel_filename

    rank = {tag: i for i, tag in enumerate(supported)}
    best: Optional[tuple[int, dict]] = None
    for item in files:
        if item.get("packagetype") != "bdist_wheel":
            continue
        try:
            tags = parse_wheel_filename(item["filename"])[3]
        except InvalidWheelFilename:
            continue
        fits = [rank[str(tag)] for tag in tags if str(tag) in rank]
        if fits and (best is None or min(fits) < best[0]):
            best = (min(fits), item)
    return best[1] if best else None


def _default_opener(url: str):
    return urllib.request.urlopen(url, timeout=60)


def fetch_wheel(name: str, version: str, progress: Callable[[str], None], opener=None) -> None:
    opener = opener or _default_opener
    with opener(f"https://pypi.org/pypi/{name}/{version}/json") as resp:
        meta = json.load(resp)
    wheel = _pick_wheel(meta.get("urls", []), _supported_tags())
    if wheel is None:
        raise RuntimeError(f"no download of {name} {version} fits this computer")
    folder = packages_dir()
    folder.mkdir(parents=True, exist_ok=True)
    progress(f"Downloading {name} ({wheel['size'] / 1e6:.0f} MB)")
    tmp = folder / (wheel["filename"] + ".part")
    digest = hashlib.sha256()
    try:
        with opener(wheel["url"]) as resp, open(tmp, "wb") as out:
            while chunk := resp.read(1 << 16):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != wheel["digests"]["sha256"]:
            raise RuntimeError(f"{name} did not download correctly (checksum mismatch)")
        root = folder.resolve()
        with zipfile.ZipFile(tmp) as archive:
            for member in archive.namelist():
                if not (root / member).resolve().is_relative_to(root):
                    raise RuntimeError(f"{name} contains an unsafe file path")
            archive.extractall(root)
    finally:
        tmp.unlink(missing_ok=True)


def install(name: str, progress: Callable[[str], None] | None = None, opener=None) -> tuple[bool, str]:
    progress = progress or (lambda _msg: None)
    with _lock:
        todo = missing(name)
        if not todo:
            return True, f"{PACKS[name].title} is ready."
        try:
            for pack_name in todo:
                for wheel, version in PACKS[pack_name].wheels:
                    fetch_wheel(wheel, version, progress, opener)
        except Exception as exc:
            return False, f"{PACKS[name].title} couldn't be downloaded: {exc}"
        activate()
        importlib.invalidate_caches()
        if not installed(name):
            return False, f"{PACKS[name].title} downloaded but can't be loaded on this PC."
        return True, f"{PACKS[name].title} is ready."



def ensure(name: str, notify: Callable[[str, str], None] | None = None) -> None:
    """Install the pack now if it is missing, for features the user already
    allowed (browser control needs the browser permission). Raises
    RuntimeError with a readable reason when it can't be had."""
    if installed(name):
        return
    pack = PACKS[name]
    if notify is not None:
        notify(f"Getting {pack.title}", f"One-time download of about {download_mb(name)} MB.")
    ok, message = install(name)
    if notify is not None:
        notify(pack.title, message)
    if not ok:
        raise RuntimeError(message)
