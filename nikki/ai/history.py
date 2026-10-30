"""What was said, and a running word-frequency count. Same idea as the
original NikkiWritingHistory, rewritten with collections.Counter instead of a
hand-rolled sort.

The frequency file is updated incrementally (load the current counts, add
the new words, save) rather than re-reading the entire history file and
rebuilding from scratch on every utterance -- that made record() O(total
history) per command, i.e. O(n^2) over a session, growing forever.
"""
from __future__ import annotations

from collections import Counter

from nikki.core.config import HISTORY_FILE, WORD_FREQ_FILE
from nikki.core.save import load_json, save_json_atomic


def _load_counts() -> Counter:
    # Phase 13: unified save helper returns {} on missing/corrupt files.
    data = load_json(WORD_FREQ_FILE, {})
    if not isinstance(data, dict):
        return Counter()  # corrupt shape -> start clean
    return Counter(data)


def record(spoken_text: str | None) -> None:
    if not spoken_text:
        return
    with HISTORY_FILE.open("a", encoding="utf-8") as f:
        f.write(spoken_text + "\n")

    counts = _load_counts()
    counts.update(spoken_text.split())
    save_json_atomic(WORD_FREQ_FILE, dict(counts.most_common()))  # Phase 13
