"""What was said, and a running word-frequency count. Same idea as the
original NikkiWritingHistory, rewritten with collections.Counter instead of a
hand-rolled sort.

The frequency file is updated incrementally (load the current counts, add
the new words, save) rather than re-reading the entire history file and
rebuilding from scratch on every utterance -- that made record() O(total
history) per command, i.e. O(n^2) over a session, growing forever.
"""
from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

from nikki.core.config import HISTORY_FILE, WORD_FREQ_FILE
from nikki.core.save import load_json, save_json_atomic

# The transcript is a convenience log, not an archive: past this size the
# oldest lines are dropped so it can't grow without bound.
MAX_HISTORY_BYTES = 1_000_000


def _load_counts() -> Counter:
    # Phase 13: unified save helper returns {} on missing/corrupt files.
    data = load_json(WORD_FREQ_FILE, {})
    if not isinstance(data, dict):
        return Counter()  # corrupt shape -> start clean
    return Counter(data)


def _trim(path: Path, max_bytes: int) -> None:
    """Over `max_bytes`: keep the newest half, starting on a line boundary."""
    size = path.stat().st_size
    if size <= max_bytes:
        return
    with path.open("rb") as f:
        f.seek(size - max_bytes // 2)
        f.readline()  # the cut usually lands mid-line
        tail = f.read()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(tail)
    os.replace(tmp, path)


def forget_all() -> None:
    """Erase the transcript and the word counts derived from it."""
    for path in (HISTORY_FILE, WORD_FREQ_FILE):
        try:
            Path(path).unlink()
        except FileNotFoundError:
            pass


def record(spoken_text: str | None) -> None:
    if not spoken_text:
        return
    with HISTORY_FILE.open("a", encoding="utf-8") as f:
        f.write(spoken_text + "\n")
    try:
        _trim(HISTORY_FILE, MAX_HISTORY_BYTES)
    except OSError:
        pass  # a failed trim just retries on the next line

    counts = _load_counts()
    counts.update(spoken_text.split())
    save_json_atomic(WORD_FREQ_FILE, dict(counts.most_common()))  # Phase 13
