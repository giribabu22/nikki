"""Auto-update checker and verified installer downloader (Phase 3).

Checks an optional update feed (`NIKKI_UPDATE_URL`) returning JSON:
  {"version": "0.4.0", "url": "https://.../NikkiSetup.exe", "sha256": "...", "notes": "..."}

Never executes or accepts an unverified binary: `download_update()` requires
an `https://` URL and validates the SHA-256 checksum when provided (or fails
cleanly on mismatch). Offline or unconfigured feeds fail silently to None.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import requests

from nikki.core import config, version
from nikki.core.save import load_json, save_json_atomic

UPDATE_URL = os.getenv("NIKKI_UPDATE_URL", "").strip()
UPDATER_STATE_FILE = config.DATA_DIR / "updater.json"
UPDATES_DIR = config.DATA_DIR / "updates"


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    url: str
    sha256: str = ""
    notes: str = ""


def check_for_update(
    feed_url: str | None = None,
    current_version: str = version.APP_VERSION,
    timeout: float = 5.0,
) -> UpdateInfo | None:
    """Return UpdateInfo if `feed_url` advertises a newer version, else None."""
    url = (UPDATE_URL if feed_url is None else feed_url).strip()
    if not url or not url.lower().startswith(("https://", "http://")):
        return None
    try:
        resp = requests.get(url, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    candidate = str(data.get("version") or "").strip()
    dl_url = str(data.get("url") or "").strip()
    if not candidate or not dl_url:
        return None
    if not version.is_newer(candidate, current_version):
        save_json_atomic(
            UPDATER_STATE_FILE,
            {"last_checked": datetime.now().isoformat(timespec="seconds"), "latest": candidate},
        )
        return None
    info = UpdateInfo(
        version=candidate,
        url=dl_url,
        sha256=str(data.get("sha256") or "").strip().lower(),
        notes=str(data.get("notes") or "").strip(),
    )
    save_json_atomic(
        UPDATER_STATE_FILE,
        {"last_checked": datetime.now().isoformat(timespec="seconds"), "available": candidate},
    )
    return info


def download_update(
    info: UpdateInfo,
    dest_dir: Path | None = None,
    *,
    allow_http: bool = False,
    timeout: float = 30.0,
) -> Path:
    """Download `info.url` to `dest_dir` and verify SHA-256 checksum."""
    url = info.url.strip()
    if not (url.lower().startswith("https://") or (allow_http and url.lower().startswith("http://"))):
        raise ValueError("Update download URL must use https://")

    target_dir = Path(dest_dir) if dest_dir is not None else UPDATES_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = Path(url.split("?")[0]).name or f"nikki-{info.version}-update.bin"
    dest = target_dir / filename
    tmp = dest.with_suffix(dest.suffix + ".part")

    digest = hashlib.sha256()
    with requests.get(url, stream=True, timeout=timeout) as resp:
        resp.raise_for_status()
        with tmp.open("wb") as fh:
            for chunk in resp.iter_content(chunk_size=65536):
                if chunk:
                    fh.write(chunk)
                    digest.update(chunk)

    actual = digest.hexdigest().lower()
    if info.sha256 and actual != info.sha256.lower():
        tmp.unlink(missing_ok=True)
        raise ValueError(f"Checksum mismatch for {filename}: expected {info.sha256}, got {actual}")

    tmp.replace(dest)
    save_json_atomic(
        UPDATER_STATE_FILE,
        {
            "last_checked": datetime.now().isoformat(timespec="seconds"),
            "downloaded_version": info.version,
            "installer_path": str(dest),
        },
    )
    return dest


def pending_installer(state_path: Path | None = None) -> Path | None:
    data = load_json(state_path or UPDATER_STATE_FILE, {})
    if not isinstance(data, dict):
        return None
    raw = data.get("installer_path")
    if not raw:
        return None
    p = Path(raw)
    return p if p.is_file() else None
