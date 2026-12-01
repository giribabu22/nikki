"""Tests for nikki/core/save.py -- the Phase 13 unified save system.

The roadmap's automated requirements: (1) an atomic write survives a
simulated crash mid-write (the old file stays intact, no torn half-write),
and (2) load_json returns the default on a missing/corrupt file without
raising.
"""
import json

from nikki.core.save import load_json, save_json_atomic


# -- load_json -------------------------------------------------------------

def test_load_json_missing_returns_default(tmp_path):
    missing = tmp_path / "nope.json"
    assert load_json(missing, []) == []
    assert load_json(missing, {"default": 1}) == {"default": 1}


def test_load_json_corrupt_returns_default(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{ not valid json !!", encoding="utf-8")
    assert load_json(bad, []) == []
    assert load_json(bad, 42) == 42


def test_load_json_wrong_type_still_returns_value(tmp_path):
    # load_json only promises JSON parsing, not shape validation -- the
    # stores validate shape themselves (e.g. reminders checks isinstance).
    wrong = tmp_path / "wrong.json"
    wrong.write_text('"just a string"', encoding="utf-8")
    assert load_json(wrong, []) == "just a string"


def test_load_json_valid_round_trip(tmp_path):
    p = tmp_path / "ok.json"
    save_json_atomic(p, {"score": 12.5, "list": [1, 2, 3]})
    assert load_json(p, {}) == {"score": 12.5, "list": [1, 2, 3]}


# -- save_json_atomic ------------------------------------------------------

def test_atomic_save_writes_file(tmp_path):
    p = tmp_path / "data.json"
    save_json_atomic(p, {"a": 1})
    assert json.loads(p.read_text(encoding="utf-8")) == {"a": 1}


def test_atomic_save_overwrites_existing(tmp_path):
    p = tmp_path / "data.json"
    save_json_atomic(p, {"a": 1})
    save_json_atomic(p, {"b": 2})
    assert json.loads(p.read_text(encoding="utf-8")) == {"b": 2}


def test_atomic_survives_crash_before_rename(tmp_path):
    """Simulate a crash mid-write (process dies after the temp file is
    written but before os.replace): the old file must be untouched and no
    stray .tmp must be left behind."""
    p = tmp_path / "data.json"
    save_json_atomic(p, {"v": "old"})
    before = p.read_bytes()

    # The atomic write's failure path unlinks the temp on ANY exception
    # before the rename, so simulate the crash as an exception thrown from
    # os.replace (the last step before the file is final). The helper
    # swallows OSError, so the observable contract is what we assert: old
    # bytes intact, no temp left behind.
    import nikki.core.save as save_mod

    real_replace = save_mod.os.replace

    def _boom(src, dst):
        raise OSError("simulated crash before rename")

    save_mod.os.replace = _boom
    try:
        save_json_atomic(p, {"v": "new"})  # crash swallowed, best-effort
    finally:
        save_mod.os.replace = real_replace

    # Contract: old file untouched by the failed write...
    assert p.read_bytes() == before
    # ...and no stray temp files accumulate in the directory.
    assert [f.name for f in tmp_path.iterdir()] == ["data.json"]


def test_atomic_save_creates_parent_dirs(tmp_path):
    nested = tmp_path / "a" / "b" / "data.json"
    save_json_atomic(nested, {"x": 1})
    assert nested.exists()
    assert json.loads(nested.read_text(encoding="utf-8")) == {"x": 1}


def test_atomic_save_swallows_io_error(tmp_path):
    # A path that can't be created (a file in the way of the parent dir)
    # must not raise -- best-effort persistence.
    blocker = tmp_path / "blocker"
    blocker.write_text("I am a file", encoding="utf-8")
    impossible = blocker / "data.json"
    save_json_atomic(impossible, {"x": 1})  # should not raise


def test_atomic_save_no_tmp_left_on_success(tmp_path):
    p = tmp_path / "data.json"
    save_json_atomic(p, {"ok": True})
    leftovers = [f.name for f in tmp_path.iterdir() if f.name != "data.json"]
    assert leftovers == []


# -- store integration: the JSON shapes stay compatible --------------------

def test_affection_file_shape_is_unchanged(tmp_path):
    """The affection store writes the same JSON it always did -- only the
    write is atomic now. Guards the 'no migration needed' promise."""
    from nikki.ai.affection import Affection

    path = tmp_path / "affection.json"
    aff = Affection(path=path)
    aff.record("tap")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) == {"score", "last_seen"}


def test_reminders_file_shape_is_unchanged(tmp_path):
    """"what"/"due" are still the fields an old reminders.json's entries
    have -- daily-help's "id" is a new, additive field (needed for snooze),
    not a replacement, so an old file with no "id" still loads fine (see
    test_reminder_store_survives_malformed_file and the snooze/recurring
    tests in test_reminders.py, which don't require "id" on read)."""
    from datetime import timedelta

    from nikki.companion.reminders import ReminderStore

    path = tmp_path / "reminders.json"
    store = ReminderStore(path=path)
    store.add("stretch", timedelta(minutes=10))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, list) and len(data) == 1
    assert {"what", "due"} <= set(data[0])
