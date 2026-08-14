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
import os
import tempfile
from pathlib import Path


def load_json(path: Path, default):
    """Read a JSON file, returning `default` on a missing, corrupt, or
    otherwise unreadable file. Never raises. `default` should be the same
    type the store would produce from an empty file (e.g. [] or {})."""
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, json.JSONDecodeError, TypeError):
        return default


def save_json_atomic(path: Path, data) -> None:
    """Write `data` as JSON to `path` atomically: serialize into a temp file
    in the same directory (so the rename stays on one filesystem), then
    os.replace over the target. A crash before the rename leaves the old
    file untouched; after it, the new file is complete. Best-effort: I/O
    failures are swallowed, never raised."""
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
                os.unlink(tmp_name)  # don't leave a stray temp on failure
            except OSError:
                pass
            raise
    except OSError:
        pass  # best-effort persistence; never crash the pet over a save
