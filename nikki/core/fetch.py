"""One way to download a file: resumes after a dropped connection, retries
with backoff, refuses to start when the disk can't hold it, checks a pinned
SHA-256 when there is one, and only ever leaves the finished file behind."""
from __future__ import annotations

import hashlib
import os
import shutil
import time
from pathlib import Path
from typing import Callable, Iterable

_CHUNK = 1 << 20
_BACKOFF_S = (2.0, 5.0, 10.0, 20.0)


class DownloadError(RuntimeError):
    pass


class DownloadCancelled(Exception):
    """Raised by a progress callback to stop; the partial file is kept."""


def free_bytes(path: Path) -> int:
    probe = Path(path)
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        return shutil.disk_usage(probe).free
    except OSError:
        return -1


def _hash_file(path: Path) -> "hashlib._Hash":
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(_CHUNK), b""):
            digest.update(block)
    return digest


def download_file(
    url: str,
    dest: Path,
    *,
    sha256: str | None = None,
    progress: Callable[[int, int], None] | None = None,
    retries: int = 4,
    extra_free_bytes: int = 0,
    chunks: Callable[[str], Iterable[bytes]] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Path:
    """Download `url` to `dest`. progress(done_bytes, total_bytes) as it
    goes (total 0 when unknown). `chunks` swaps the HTTP transport for a
    plain chunk source (tests); it gets one attempt and no resume.
    Raises DownloadError and never leaves a file at `dest` unless it is
    complete. After a network failure the `.part` file stays, so the next
    call carries on from where this one stopped."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".part")
    attempts = 1 if chunks is not None else max(1, retries + 1)
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            if chunks is not None:
                _write(partial, chunks(url), 0, 0, progress)
            else:
                _http_attempt(url, partial, progress, extra_free_bytes)
            break
        except DownloadCancelled:
            raise
        except DownloadError:
            partial.unlink(missing_ok=True)
            raise
        except Exception as exc:
            last_error = exc
            if chunks is not None:
                partial.unlink(missing_ok=True)
            elif attempt + 1 < attempts:
                sleep(_BACKOFF_S[min(attempt, len(_BACKOFF_S) - 1)])
    else:
        raise DownloadError(f"couldn't download {dest.name}: {last_error}") from last_error
    if sha256 and _hash_file(partial).hexdigest() != sha256:
        partial.unlink(missing_ok=True)
        raise DownloadError(f"{dest.name} failed its checksum; not using it")
    os.replace(partial, dest)
    return dest


def _http_attempt(url: str, partial: Path, progress, extra_free_bytes: int) -> None:
    import requests

    start = partial.stat().st_size if partial.exists() else 0
    headers = {"Range": f"bytes={start}-"} if start else {}
    with requests.get(url, stream=True, timeout=(15, 60), headers=headers) as response:
        if start and response.status_code == 416:
            return
        response.raise_for_status()
        if start and response.status_code != 206:
            start = 0
        remaining = int(response.headers.get("content-length") or 0)
        total = start + remaining if remaining else 0
        free = free_bytes(partial.parent)
        if remaining and free >= 0 and free < remaining + extra_free_bytes:
            need = (remaining + extra_free_bytes) >> 20
            raise DownloadError(f"not enough disk space for {partial.name[:-5]}: need {need} MB, {free >> 20} MB free")
        _write(partial, response.iter_content(chunk_size=_CHUNK), start, total, progress)
        if total and partial.stat().st_size < total:
            raise ConnectionError(f"connection closed at {partial.stat().st_size} of {total} bytes")


def _write(partial: Path, source: Iterable[bytes], start: int, total: int, progress) -> None:
    done = start
    with open(partial, "ab" if start else "wb") as out:
        for chunk in source:
            if not chunk:
                continue
            out.write(chunk)
            done += len(chunk)
            if progress is not None:
                progress(done, total)
