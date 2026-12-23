"""Unified save helpers (Phase 13 of the living-companion roadmap).

By now ~8 modules each did their own ad hoc "plain JSON, best-effort,
swallow OSError" save. This collapses the *pattern* into one helper --
file paths and JSON shapes are unchanged, so every existing data/*.json
loads without migration. Existing modules keep their own load-time
validation; this just centralizes the I/O.

The one real bug-fix bundled here: saves are now atomic (write a temp file
in the same directory, then os.replace over the target). The old ad hoc
`open("w") + json.dump` could leave a truncated file if the process died
mid-write, and the pet genuinely has concurrent writers (the 60s worker
tick plus Qt-thread saves), so that was a real corruption risk. Atomic
write-then-rename means a crash at any point leaves either the old file or
the new one intact -- never a torn half-write.

Both helpers swallow I/O errors by design (best-effort persistence; a
stats/state file must never crash the pet), matching the behavior every
store already had.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from pathlib import Path

_log = logging.getLogger(__name__)


def quarantine_corrupt_file(path: Path) -> Path | None:
    """Move a corrupt file aside with a timestamped ``.corrupt.*`` name so
    the original bytes are preserved for inspection/recovery. Never deletes
    or overwrites an existing backup."""
    path = Path(path)
    if not path.is_file():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = path.with_name(f"{path.name}.corrupt.{stamp}")
    counter = 1
    while dest.exists():
        dest = path.with_name(f"{path.name}.corrupt.{stamp}.{counter}")
        counter += 1
    try:
        os.replace(path, dest)
        _log.warning("quarantined corrupt file %s -> %s", path.name, dest.name)
        return dest
    except OSError as exc:
        _log.warning("failed to quarantine corrupt file %s (%s)", path.name, type(exc).__name__)
        return None


def load_json(path: Path, default, *, quarantine: bool = False):
    """Read a JSON file, returning `default` on a missing, corrupt, or
    otherwise unreadable file. Never raises. When ``quarantine=True``, a
    corrupt (non-UTF-8 or invalid JSON) file is moved aside rather than
    silently discarded."""
    path = Path(path)
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        _log.warning("corrupt JSON in %s (%s)", path.name, type(exc).__name__)
        if quarantine:
            quarantine_corrupt_file(path)
        return default
    except (OSError, TypeError) as exc:
        _log.warning("could not read %s (%s)", path.name, type(exc).__name__)
        return default


def load_jsonl(path: Path, default: list):
    """Read a newline-delimited JSON file (one object per line), returning
    `default` on a missing file. Also accepts a *legacy* single JSON array
    (what save_json_atomic used to write for this same file) so stores that
    switch from array-of-objects to one-object-per-line don't lose whatever
    an existing install already saved to disk -- the old content is read
    once, then the next save_jsonl_atomic() call rewrites it in the new
    format. Malformed individual lines are skipped rather than discarding
    the whole file, same "never raise" contract as load_json."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return default
    stripped = text.strip()
    if not stripped:
        return default
    if stripped[0] == "[":
        try:
            data = json.loads(stripped)
            return data if isinstance(data, list) else default
        except (ValueError, json.JSONDecodeError, TypeError):
            return default
    entries = []
    for line in stripped.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except (ValueError, json.JSONDecodeError, TypeError):
            continue
    return entries


def append_jsonl(path: Path, entry) -> None:
    """Appends one object as a single line -- O(1) I/O, no read-modify-write
    of the whole file, for stores whose common case is "add one more record"
    (episodic/semantic memory). Best-effort, same as save_json_atomic: a
    write failure is swallowed, never raised. Not atomic against a crash
    mid-line the way save_json_atomic's rename is (a torn last line is
    possible), but load_jsonl already tolerates and skips a malformed line,
    so the cost of that gap is losing at most the one in-flight record."""
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        pass


def save_jsonl_atomic(path: Path, entries: list, *, strict: bool = False) -> None:
    """Rewrites the whole file, one object per line, atomically (same temp-
    file-then-os.replace pattern as save_json_atomic). Used for operations
    that must touch/remove existing records (prune, forget, touch-on-
    duplicate) -- those are already O(n) by nature and infrequent compared
    to plain appends, so a full rewrite there is the right tradeoff rather
    than added complexity to avoid it. Raises on I/O error when strict=True."""
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                for entry in entries:
                    f.write(json.dumps(entry) + "\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    except OSError as exc:
        _log.warning("failed to save JSONL %s (%s)", path.name, type(exc).__name__)
        if strict:
            raise


def save_json_atomic(path: Path, data, *, strict: bool = False) -> None:
    """Write `data` as JSON to `path` atomically: serialize into a temp file
    in the same directory (so the rename stays on one filesystem), then
    os.replace over the target. A crash before the rename leaves the old
    file untouched; after it, the new file is complete. Best-effort: I/O
    failures are swallowed unless strict=True is requested by a caller
    that must report persistence failures."""
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    except OSError as exc:
        _log.warning("failed to save JSON %s (%s)", path.name, type(exc).__name__)
        if strict:
            raise
