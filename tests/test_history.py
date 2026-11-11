"""P0-T8: the transcript (history.txt) is bounded, and "forget everything"
erases it along with the word counts derived from it."""
import json

import pytest

from nikki.ai import history


@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "HISTORY_FILE", tmp_path / "history.txt")
    monkeypatch.setattr(history, "WORD_FREQ_FILE", tmp_path / "word_frequency.json")
    return tmp_path / "history.txt", tmp_path / "word_frequency.json"


def test_record_appends_and_counts_words(files):
    log, freq = files
    history.record("open chrome")
    history.record("open notepad")
    assert log.read_text(encoding="utf-8") == "open chrome\nopen notepad\n"
    assert json.loads(freq.read_text(encoding="utf-8"))["open"] == 2


def test_blank_input_records_nothing(files):
    log, _ = files
    history.record("")
    history.record(None)
    assert not log.exists()


def test_the_transcript_is_trimmed_to_the_newest_lines_past_the_cap(files, monkeypatch):
    log, _ = files
    monkeypatch.setattr(history, "MAX_HISTORY_BYTES", 200)
    for i in range(60):
        history.record(f"line number {i:03d}")

    lines = log.read_text(encoding="utf-8").splitlines()
    assert log.stat().st_size <= 200
    assert lines[-1] == "line number 059"  # the newest survives
    assert "line number 000" not in lines  # the oldest went
    assert all(line.startswith("line number ") for line in lines)  # cut on a line boundary


def test_a_file_under_the_cap_is_left_alone(files, monkeypatch):
    log, _ = files
    monkeypatch.setattr(history, "MAX_HISTORY_BYTES", 10_000)
    for i in range(5):
        history.record(f"line {i}")
    assert len(log.read_text(encoding="utf-8").splitlines()) == 5


def test_a_failed_trim_never_breaks_recording(files, monkeypatch):
    log, _ = files

    def boom(*_a):
        raise OSError("locked")

    monkeypatch.setattr(history, "_trim", boom)
    history.record("still recorded")
    assert log.read_text(encoding="utf-8") == "still recorded\n"


def test_forget_all_erases_transcript_and_word_counts(files):
    log, freq = files
    history.record("my secret plan")
    history.forget_all()
    assert not log.exists() and not freq.exists()
    history.forget_all()  # nothing there: no error
