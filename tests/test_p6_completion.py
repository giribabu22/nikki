"""Phase 6 completion: F-01, P-1, P-2, D-1 and REL-1 regression tests."""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from nikki.ai import conversation as conversation_mod
from nikki.ai import history
from nikki.ai.conversation import ConversationContext
from nikki.ai.episodic_memory import EpisodicMemoryStore
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.ai.session_journal import SessionJournal
from nikki.automation import commands, ui_policy
from nikki.core import audit, db_recovery, permissions
from nikki.core.db import Database
from nikki.core.redact import REDACTED_SENSITIVE, redact_sensitive, sensitive_kind
from nikki.interaction import tts
from nikki.mind import recall
from nikki.mind.beliefs import BeliefStore
from nikki.mind.digests import DigestStore
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo
from scripts import build_package

GARBAGE = b"this is not a sqlite database " * 64


def _make_db(path: Path, value: str = "teal") -> None:
    db = Database(path)
    try:
        SemanticMemoryStore(path.with_suffix(".json"), db=db).remember("favourite_colour", value)
    finally:
        db.close()


def _values(path: Path) -> list[str]:
    conn = sqlite3.connect(str(path))
    try:
        return [r[0] for r in conn.execute("SELECT value FROM memories WHERE kind = 'fact'")]
    finally:
        conn.close()


def test_f01_missing_and_healthy_database_are_left_alone(tmp_path):
    path = tmp_path / "nikki.db"
    assert db_recovery.check_and_recover(path).status == db_recovery.MISSING
    _make_db(path)
    before = path.read_bytes()
    outcome = db_recovery.check_and_recover(path)
    assert outcome.status == db_recovery.HEALTHY and not outcome.needs_notice
    assert path.read_bytes() == before


def test_f01_corrupt_database_is_restored_from_newest_valid_snapshot(tmp_path):
    path = tmp_path / "nikki.db"
    snaps = tmp_path / "backups" / "db"
    snaps.mkdir(parents=True)
    _make_db(snaps / "nikki-last-good-20261201-000000.db", "old blue")
    good = snaps / "nikki-last-good-20261220-000000.db"
    _make_db(good, "teal")
    broken = snaps / "nikki-pre-migrate-x-20261225-000000.db"
    broken.write_bytes(GARBAGE)
    now = time.time()
    os.utime(snaps / "nikki-last-good-20261201-000000.db", (now - 300, now - 300))
    os.utime(good, (now - 100, now - 100))
    os.utime(broken, (now, now))
    path.write_bytes(GARBAGE)
    (tmp_path / "nikki.db-wal").write_bytes(b"wal")

    outcome = db_recovery.check_and_recover(path)

    assert outcome.status == db_recovery.RESTORED and outcome.usable and outcome.needs_notice
    assert outcome.restored_from == good
    assert _values(path) == ["teal"]
    assert outcome.preserved is not None and outcome.preserved.read_bytes() == GARBAGE
    assert ".corrupt." in outcome.preserved.name
    assert not (tmp_path / "nikki.db-wal").exists()
    assert "restored her last good copy" in outcome.message() and "nothing was deleted" in outcome.message()
    Database(path).close()


def test_f01_corrupt_database_without_snapshot_is_quarantined_not_deleted(tmp_path):
    path = tmp_path / "nikki.db"
    path.write_bytes(GARBAGE)
    outcome = db_recovery.check_and_recover(path)
    assert outcome.status == db_recovery.QUARANTINED and outcome.usable
    assert not path.exists()
    assert outcome.preserved.read_bytes() == GARBAGE
    assert outcome.preserved.name in outcome.message()
    fresh = Database(path)
    try:
        assert fresh.integrity_check()[0]
    finally:
        fresh.close()


def test_f01_unopenable_database_is_reported_and_untouched(tmp_path):
    path = tmp_path / "nikki.db"
    path.mkdir()
    outcome = db_recovery.check_and_recover(path)
    assert outcome.status == db_recovery.UNAVAILABLE and not outcome.usable
    assert path.is_dir() and not list(tmp_path.glob("*.corrupt.*"))
    assert "Nothing was changed" in outcome.message()


def test_f01_last_good_snapshot_is_daily_verified_and_pruned(tmp_path):
    path = tmp_path / "nikki.db"
    _make_db(path)
    db = Database(path)
    try:
        base = time.time()
        first = db_recovery.save_last_good(db, now=base)
        assert first is not None and first.is_file()
        assert db_recovery.save_last_good(db, now=base + 60) is None
        made = [db_recovery.save_last_good(db, now=base + i * (db_recovery.GOOD_MAX_AGE_S + 5)) for i in range(1, 4)]
        assert all(m is not None for m in made)
        kept = db_recovery._good_snapshots(path)
        assert kept == made[-db_recovery.GOOD_KEEP:]
        assert all(_values(k) == ["teal"] for k in kept)
    finally:
        db.close()


def test_f01_startup_check_shows_notice_and_blocks_only_when_unusable(tmp_path, monkeypatch):
    from nikki import main as main_mod

    notices = []
    monkeypatch.setattr(main_mod, "_show_startup_notice", lambda title, text, *, error: notices.append((title, error)))
    monkeypatch.setattr(db_recovery, "save_last_good_in_background", lambda *a, **k: None)
    monkeypatch.setattr(db_recovery, "check_and_recover", lambda path=None: db_recovery.Outcome(db_recovery.UNAVAILABLE, "locked"))
    assert main_mod._check_database_on_startup() is False
    assert notices[-1] == ("Nikki can't start", True)
    monkeypatch.setattr(
        db_recovery, "check_and_recover",
        lambda path=None: db_recovery.Outcome(db_recovery.QUARANTINED, preserved=tmp_path / "nikki.db.corrupt.x"),
    )
    assert main_mod._check_database_on_startup() is True
    assert notices[-1] == ("Nikki recovered her memory", False)
    monkeypatch.setattr(db_recovery, "check_and_recover", lambda path=None: db_recovery.Outcome(db_recovery.HEALTHY))
    count = len(notices)
    assert main_mod._check_database_on_startup() is True
    assert len(notices) == count


@pytest.mark.parametrize("text, kind", [
    ("remember that my bank password is hunter2swordfish", "password"),
    ('my wifi password is "blue sky 42"', "password"),
    ("my pin is 4821", "PIN"),
    ("my card number is 4111 1111 1111 1111", "card number"),
    ("cvv 123", "card detail"),
    ("the otp is 552314", "one-time code"),
    ("my bank account number is 1234 5678 9012", "bank account number"),
])
def test_p1_sensitive_values_are_detected_and_masked(text, kind):
    assert sensitive_kind(text) == kind
    masked = redact_sensitive(text)
    assert REDACTED_SENSITIVE in masked
    for secret in ("hunter2swordfish", "blue sky 42", "4821", "4111", "123", "552314", "9012"):
        if secret in text:
            assert secret not in masked
    assert redact_sensitive(masked) == masked


@pytest.mark.parametrize("text", [
    "what is my password?", "my password is not working", "the password is wrong",
    "my favourite colour is green", "remind me at 1766534400123", "call 9876543210", "set a timer for 5 minutes",
])
def test_p1_ordinary_text_is_not_flagged(text):
    assert sensitive_kind(text) is None
    assert redact_sensitive(text) == text


def test_p1_memory_store_refuses_credentials(tmp_path):
    db = Database(tmp_path / "m.db")
    try:
        store = SemanticMemoryStore(tmp_path / "f.json", db=db)
        res = store.learn("note", "my bank password is hunter2swordfish", said="remember that my bank password is hunter2swordfish")
        assert not res.stored
        assert store.learn("bank_password", "hunter2swordfish").stored is False
        assert store.learn("favourite_colour", "teal").stored
        values = [r["value"] for r in db.query("SELECT value FROM memories")]
        assert values == ["teal"]
    finally:
        db.close()


def test_p1_remember_command_refuses_and_saves_nothing(tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    monkeypatch.setattr(permissions, "is_granted", lambda name: True)
    store = SemanticMemoryStore(tmp_path / "f.json")
    state = SimpleNamespace(muted=False, bus=None, semantic_memory=store, journal=None)
    commands.handle("remember that my bank password is hunter2swordfish", None, state)
    if said and said[-1].lower().startswith("do you want me to"):
        commands.handle("yes", None, state)
    assert any("I won't save that" in s for s in said)
    assert all("hunter2swordfish" not in s for s in said)
    assert store.all_facts() == []


def test_p1_transcripts_journal_and_audit_are_masked(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "HISTORY_FILE", tmp_path / "history" / "history.txt")
    monkeypatch.setattr(history, "WORD_FREQ_FILE", tmp_path / "history" / "word_frequency.json")
    history.record("my bank password is hunter2swordfish")
    conv = ConversationContext(tmp_path / "conversation.jsonl")
    conv.add_user("my pin is 4821")
    conv.add_assistant("the otp is 552314")
    journal = SessionJournal(tmp_path / "journal")
    journal.record("user_said", "card 4111-1111-1111-1111")
    db = Database(tmp_path / "a.db")
    try:
        log = audit.AuditLog(db, key=b"k" * 32)
        log.record("intent", "REMEMBER_FACT", args={"text": "my password is hunter2swordfish"}, detail="cvv 987", outcome="ok")
        rows = db.query("SELECT name, args, detail, outcome FROM audit_log")
        assert log.verify() == (True, None)
    finally:
        db.close()
    def _strip_timestamps(obj):
        if isinstance(obj, dict):
            return {k: _strip_timestamps(v) for k, v in obj.items() if k not in ("ts", "at", "day")}
        if isinstance(obj, list):
            return [_strip_timestamps(item) for item in obj]
        return obj

    parts = []
    for p in sorted(tmp_path.rglob("*")):
        if not p.is_file():
            continue
        if p.suffix == ".txt":
            parts.append(p.read_text(encoding="utf-8"))
        elif p.suffix == ".json":
            parts.append(json.dumps(_strip_timestamps(json.loads(p.read_text(encoding="utf-8")))))
        elif p.suffix == ".jsonl":
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    parts.append(json.dumps(_strip_timestamps(json.loads(line))))
    parts.append(repr(rows))
    blob = "\n".join(parts)
    for secret in ("hunter2swordfish", "4821", "552314", "4111-1111-1111-1111", "987"):
        assert secret not in blob


def _forget_state(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "HISTORY_FILE", tmp_path / "history" / "history.txt")
    monkeypatch.setattr(history, "WORD_FREQ_FILE", tmp_path / "history" / "word_frequency.json")
    db = Database(tmp_path / "nikki.db")
    log = audit.AuditLog(db, key=b"k" * 32)
    audit.reset_shared_for_tests(log)
    state = SimpleNamespace(
        semantic_memory=SemanticMemoryStore(tmp_path / "f.json", db=db),
        episodic_memory=EpisodicMemoryStore(tmp_path / "e.json", db=db),
        beliefs=BeliefStore(tmp_path / "b.jsonl"),
        conversation=ConversationContext(tmp_path / "conversation.jsonl"),
        journal=SessionJournal(tmp_path / "journal"),
        digests=DigestStore(tmp_path / "digests"),
    )
    return state, db, log


def _raw_db_bytes(db_path: Path) -> bytes:
    data = db_path.read_bytes()
    wal = db_path.with_name(db_path.name + "-wal")
    return data + (wal.read_bytes() if wal.exists() else b"")


def test_p2_forget_purges_index_transcripts_journal_digests_and_audit(tmp_path, monkeypatch):
    state, db, log = _forget_state(tmp_path, monkeypatch)
    try:
        term = "zanzibarquokka"
        for i in range(30):
            state.semantic_memory.remember("note", f"filler fact number {i} about gardening")
        state.semantic_memory.remember("likes", f"the {term} cafe")
        state.episodic_memory.record("conversation", f"talked about the {term} cafe")
        state.conversation.add_user(f"I love the {term} cafe")
        state.conversation.add_user("keep this line")
        history.record(f"remember that I like the {term} cafe")
        history.record("unrelated line")
        state.journal.record("user_said", f"I love the {term} cafe")
        state.journal.record("user_said", "keep me")
        state.digests.save({"day": "2026-12-20", "plan": f"visit {term}", "app_minutes": {}})
        log.record("intent", "REMEMBER_FACT", args={"text": f"remember that I like the {term} cafe"}, outcome="ok")
        log.record("intent", "OPEN_APP", args={"text": "open notepad"}, outcome="ok")
        db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        assert term.encode() in _raw_db_bytes(tmp_path / "nikki.db")

        counts, residue = recall.forget_everywhere(state, term)

        assert counts["facts"] == 1 and counts["memories"] == 1
        assert residue["conversation"] == 1 and residue["transcript"] == 1 and residue["journal"] == 1
        assert residue["digests"] == 1 and residue["audit"] == 1
        assert term.encode() not in _raw_db_bytes(tmp_path / "nikki.db")
        for path in tmp_path.rglob("*"):
            if path.is_file() and path.suffix in (".txt", ".json", ".jsonl"):
                assert term not in path.read_text(encoding="utf-8").lower(), path
        assert [t.text for t in state.conversation.recent_turns()] == ["keep this line"]
        assert "unrelated line" in (tmp_path / "history" / "history.txt").read_text(encoding="utf-8")
        assert [e.summary for e in state.journal.recent()] == ["keep me"]
        assert log.verify() == (True, None)
        kinds = [(r["kind"], r["name"]) for r in log.recent(5)]
        assert ("privacy", "forget_redaction") in kinds
        assert any("[forgotten]" in (r["args"] or "") for r in db.query("SELECT args FROM audit_log"))
        assert any("open notepad" in (r["args"] or "") for r in db.query("SELECT args FROM audit_log"))
        assert len(state.semantic_memory.all_facts()) == 30
        assert int(db.conn.execute("PRAGMA secure_delete").fetchone()[0]) == 0
    finally:
        audit.reset_shared_for_tests(None)
        db.close()


def test_p2_tampered_audit_chain_is_not_resealed(tmp_path):
    db = Database(tmp_path / "a.db")
    try:
        log = audit.AuditLog(db, key=b"k" * 32)
        log.record("intent", "A", args={"text": "first"})
        log.record("intent", "B", args={"text": "about otterpie"})
        db.execute("UPDATE audit_log SET outcome = 'tampered' WHERE id = 1")
        assert log.verify()[0] is False
        assert log.redact_term("otterpie") == [2]
        assert "otterpie" not in repr(db.query("SELECT * FROM audit_log"))
        assert log.verify()[0] is False
    finally:
        db.close()


def test_p2_forget_command_does_not_echo_or_audit_the_topic(tmp_path, monkeypatch):
    state, db, log = _forget_state(tmp_path, monkeypatch)
    said = []
    monkeypatch.setattr(tts, "say", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(tts, "perform", lambda text, *a, **k: said.append(text))
    monkeypatch.setattr(commands.history, "record", lambda *_a, **_k: None)
    state.muted, state.bus, state.notes = False, None, None
    from nikki.ai.threads import ThreadStore

    state.threads = ThreadStore()
    try:
        state.semantic_memory.remember("likes", "the walrusbakery")
        commands.handle("forget everything about walrusbakery", None, state)
        commands.handle("yes", None, state)
        assert "walrusbakery" not in said[-1].lower()
        assert "walrusbakery" not in repr(db.query("SELECT name, args, outcome, detail FROM audit_log")).lower()
        assert log.verify() == (True, None)
    finally:
        audit.reset_shared_for_tests(None)
        db.close()


def _win(process: str, pid: int = 4242) -> WindowInfo:
    return WindowInfo(hwnd=11, title="Calculator", process=process, pid=pid, class_name="ApplicationFrameWindow", minimized=False)


def test_d1_frame_host_window_resolves_to_hosted_app(monkeypatch):
    names = {100: "applicationframehost.exe", 200: "calculatorapp.exe"}
    monkeypatch.setattr(win32_windows, "_process_name", lambda pid, cache: names.get(pid, ""))
    monkeypatch.setattr(win32_windows, "_child_windows", lambda hwnd: [
        (5, "ApplicationFrameInputSinkWindow", 100), (6, "Windows.UI.Core.CoreWindow", 200),
    ])
    assert win32_windows.hosted_app(11, 100, "applicationframehost.exe", {}) == (200, "calculatorapp.exe")
    assert win32_windows.hosted_app(11, 300, "notepad.exe", {}) == (300, "notepad.exe")
    monkeypatch.setattr(win32_windows, "_child_windows", lambda hwnd: [(5, "ApplicationFrameInputSinkWindow", 100)])
    assert win32_windows.hosted_app(11, 100, "applicationframehost.exe", {}) == (100, "applicationframehost.exe")


def test_d1_policy_uses_the_hosted_app_and_never_the_frame_host(monkeypatch):
    granted = {"win_control": True, "screen_inspection": True}
    monkeypatch.setattr(permissions, "is_granted", lambda name: granted.get(name, False))
    monkeypatch.setenv("NIKKI_UI_APPS", "notepad,calculatorapp")
    assert ui_policy.check(_win("calculatorapp.exe")) is None
    refusal = ui_policy.check(_win("applicationframehost.exe"))
    assert refusal is not None and refusal[0] == "not_allowed"
    monkeypatch.setenv("NIKKI_UI_APPS", "applicationframehost")
    assert ui_policy.check(_win("applicationframehost.exe")) is not None
    assert ui_policy.check(_win("calculatorapp.exe")) is not None
    monkeypatch.delenv("NIKKI_UI_APPS")
    assert ui_policy.check(_win("calculatorapp.exe")) is None
    assert ui_policy.check(_win("applicationframehost.exe"))[0] == "not_allowed"
    assert ui_policy.check(_win("mspaint.exe")) is None
    monkeypatch.setenv("NIKKI_UI_APPS", "notepad")
    code, message = ui_policy.check(_win("mspaint.exe"))
    assert code == "not_allowed" and "mspaint" in message
    code, message = ui_policy.check(_win("calculatorapp.exe"))
    assert code == "not_allowed" and "Calculator" in message and "calculatorapp" in message
    granted["win_control"] = False
    monkeypatch.delenv("NIKKI_UI_APPS")
    assert ui_policy.check(_win("calculatorapp.exe"))[0] == "not_allowed"
    granted["win_control"] = True
    monkeypatch.setenv("NIKKI_UI_APPS", "calculatorapp")
    granted["win_control"] = False
    assert ui_policy.check(_win("calculatorapp.exe"))[0] == "not_allowed"


def test_rel1_missing_version_file_is_reported_not_raised(tmp_path):
    errors = build_package.version_errors(tmp_path, env={})
    assert errors and "version.py" in errors[0]
    (tmp_path / "nikki" / "core").mkdir(parents=True)
    (tmp_path / "nikki" / "core" / "version.py").write_text("NOTHING = 1\n", encoding="utf-8")
    assert "APP_VERSION not found" in build_package.version_errors(tmp_path, env={})[0]
    assert any("version.py" in e for e in build_package.validate_packaging_files(tmp_path / "missing"))


def test_rel1_real_tree_still_checks_tag_against_version():
    root = Path(build_package.__file__).resolve().parent.parent
    version = build_package._get_version_str(root)
    assert build_package.version_errors(root, env={}) == []
    bad = build_package.version_errors(root, env={"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": "v0.0.0-wrong"})
    assert any("does not match" in e for e in bad)
    assert build_package.version_errors(root, env={"GITHUB_REF_TYPE": "tag", "GITHUB_REF_NAME": f"v{version}"}) == []


def test_conversation_module_exposes_forget_matching():
    assert callable(getattr(conversation_mod.ConversationContext, "forget_matching", None))
