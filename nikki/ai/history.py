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
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from nikki.core.config import HISTORY_FILE, WORD_FREQ_FILE
from nikki.core.redact import redact_sensitive
from nikki.core.save import append_jsonl, load_json, load_jsonl, save_json_atomic, save_jsonl_atomic

MAX_HISTORY_BYTES = 1_000_000


def _dated_path() -> Path:
    path = Path(HISTORY_FILE)
    return path.with_name(f"{path.stem}_dated.jsonl")


def _load_counts() -> Counter:
    data = load_json(WORD_FREQ_FILE, {})
    if not isinstance(data, dict):
        return Counter()
    return Counter(data)


def _trim(path: Path, max_bytes: int) -> None:
    """Over `max_bytes`: keep the newest half, starting on a line boundary."""
    size = path.stat().st_size
    if size <= max_bytes:
        return
    with path.open("rb") as f:
        f.seek(size - max_bytes // 2)
        f.readline()
        tail = f.read()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(tail)
    os.replace(tmp, path)


def forget_all() -> None:
    """Erase the transcript and the word counts derived from it."""
    for path in (HISTORY_FILE, WORD_FREQ_FILE, _dated_path()):
        try:
            Path(path).unlink()
        except FileNotFoundError:
            pass


def forget_today(now: float | None = None) -> int:
    """Remove today's entries from the transcript and word-frequency counts."""
    target_day = datetime.fromtimestamp(time.time() if now is None else now).date().isoformat()
    dated_file = _dated_path()
    entries = load_jsonl(dated_file, [])
    if not entries:
        return 0
    kept_entries: list[dict] = []
    removed_entries: list[dict] = []
    for entry in entries:
        if isinstance(entry, dict) and entry.get("day") == target_day:
            removed_entries.append(entry)
        else:
            kept_entries.append(entry)
    if not removed_entries:
        return 0

    save_jsonl_atomic(dated_file, kept_entries)

    history_path = Path(HISTORY_FILE)
    if history_path.exists():
        lines = history_path.read_text(encoding="utf-8").splitlines()
        for entry in reversed(removed_entries):
            target_line = str(entry.get("text") or "")
            for idx in range(len(lines) - 1, -1, -1):
                if lines[idx] == target_line:
                    lines.pop(idx)
                    break
        content = "\n".join(lines) + ("\n" if lines else "")
        tmp = history_path.with_name(history_path.name + ".tmp")
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, history_path)

    counts = _load_counts()
    for entry in removed_entries:
        for word in str(entry.get("text") or "").split():
            if word in counts:
                counts[word] -= 1
                if counts[word] <= 0:
                    del counts[word]
    save_json_atomic(WORD_FREQ_FILE, dict(counts.most_common()))
    return len(removed_entries)


def forget_matching(term: str) -> int:
    """Remove every transcript line that mentions `term` and its word counts."""
    needle = str(term or "").strip().lower()
    if not needle:
        return 0
    removed_lines: list[str] = []
    history_path = Path(HISTORY_FILE)
    if history_path.exists():
        lines = history_path.read_text(encoding="utf-8").splitlines()
        kept = []
        for line in lines:
            (removed_lines if needle in line.lower() else kept).append(line)
        if removed_lines:
            tmp = history_path.with_name(history_path.name + ".tmp")
            tmp.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
            os.replace(tmp, history_path)
    dated_file = _dated_path()
    entries = load_jsonl(dated_file, [])
    kept_entries = [e for e in entries if not (isinstance(e, dict) and needle in str(e.get("text") or "").lower())]
    dropped = [e for e in entries if isinstance(e, dict) and needle in str(e.get("text") or "").lower()]
    if dropped:
        save_jsonl_atomic(dated_file, kept_entries)
    texts = removed_lines or [str(e.get("text") or "") for e in dropped]
    counts = _load_counts()
    changed = False
    for text in texts:
        for word in text.split():
            if word in counts:
                counts[word] -= 1
                changed = True
                if counts[word] <= 0:
                    del counts[word]
    if changed:
        save_json_atomic(WORD_FREQ_FILE, dict(counts.most_common()))
    return max(len(removed_lines), len(dropped))


def record(spoken_text: str | None, now: float | None = None) -> None:
    if not spoken_text:
        return
    spoken_text = redact_sensitive(spoken_text)
    ts = time.time() if now is None else now
    history_path = Path(HISTORY_FILE)
    history_path.parent.mkdir(parents=True, exist_ok=True)
    with history_path.open("a", encoding="utf-8") as f:
        f.write(spoken_text + "\n")
    try:
        _trim(history_path, MAX_HISTORY_BYTES)
    except OSError:
        pass

    dated_file = _dated_path()
    append_jsonl(
        dated_file,
        {"ts": ts, "day": datetime.fromtimestamp(ts).date().isoformat(), "text": spoken_text},
    )
    try:
        line_count = len(history_path.read_text(encoding="utf-8").splitlines())
        dated_entries = load_jsonl(dated_file, [])
        if len(dated_entries) > line_count:
            save_jsonl_atomic(dated_file, dated_entries[-line_count:])
    except OSError:
        pass

    counts = _load_counts()
    counts.update(spoken_text.split())
    save_json_atomic(WORD_FREQ_FILE, dict(counts.most_common()))
