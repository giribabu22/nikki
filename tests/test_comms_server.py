"""Tests for opt-in Email & Calendar MCP Server (comms_server)."""
from __future__ import annotations

import json
from email.message import EmailMessage

import pytest

from nikki.core import config, keystore, permissions
from nikki.core.mcp.security.risk_engine import RiskEngine, RiskLevel, RiskMode
from nikki.core.mcp.servers import comms_server


@pytest.fixture
def comms_env(tmp_path, monkeypatch):
    monkeypatch.delenv("NIKKI_COMMS_ENABLED", raising=False)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", tmp_path / "permissions.json")
    monkeypatch.setattr(permissions, "_cache", None)

    secret_store: dict[str, str] = {}
    monkeypatch.setattr(keystore, "get_secret", lambda name, path=None: secret_store.get(name))
    monkeypatch.setattr(
        keystore,
        "set_secret",
        lambda name, value, path=None: secret_store.__setitem__(name, value) or True,
    )
    return tmp_path, secret_store


def test_comms_risk_and_default_permission():
    assert permissions.DEFAULT_PERMISSIONS["comms_send"] is False

    assert RiskEngine.evaluate("email_list", {}) == RiskMode.READ_ONLY
    assert RiskEngine.evaluate("email_read", {}) == RiskMode.READ_ONLY
    assert RiskEngine.evaluate("email_draft", {}) == RiskMode.REVERSIBLE
    assert RiskEngine.evaluate("email_send", {}) == RiskMode.DESTRUCTIVE
    assert RiskEngine.evaluate("calendar_create_event", {}) == RiskMode.DESTRUCTIVE

    assert RiskEngine.evaluate_level("email_list", {}) == RiskLevel.READ_ONLY
    assert RiskEngine.evaluate_level("email_draft", {}) == RiskLevel.LOW
    assert RiskEngine.evaluate_level("email_send", {}) == RiskLevel.HIGH
    assert RiskEngine.evaluate_level("calendar_create_event", {}) == RiskLevel.HIGH
    assert RiskEngine.requires_mandatory_confirmation("email_send", {}) is True
    assert RiskEngine.requires_mandatory_confirmation("calendar_create_event", {}) is True


def test_comms_disabled_by_default(comms_env):
    for fn, args in (
        (comms_server.email_list, {}),
        (comms_server.email_read, {"message_id": "1"}),
        (comms_server.email_draft, {"to": "a@example.com", "subject": "Hi", "body": "Body"}),
        (comms_server.email_send, {"to": "a@example.com", "subject": "Hi", "body": "Body"}),
        (
            comms_server.calendar_create_event,
            {"summary": "Sync", "start_iso": "2026-12-16T10:00:00", "end_iso": "2026-12-16T11:00:00"},
        ),
    ):
        res = json.loads(fn(**args))
        assert res["ok"] is False
        assert "NIKKI_COMMS_ENABLED" in res["error"]


def test_comms_send_permission_blocks_send_and_calendar_even_when_enabled(comms_env, monkeypatch):
    monkeypatch.setenv("NIKKI_COMMS_ENABLED", "true")

    # email_draft works with personal_info=True and comms_send=False
    draft = json.loads(comms_server.email_draft("alice@example.com", "Hello", "Draft body"))
    assert draft["ok"] is True
    assert draft["status"] == "draft_saved"
    assert draft["confirmation_hash"]

    # email_send and calendar_create_event remain blocked while comms_send is False
    send_res = json.loads(
        comms_server.email_send(
            "alice@example.com",
            "Hello",
            "Body",
            confirmed=True,
            confirmation_hash=draft["confirmation_hash"],
        )
    )
    assert send_res["ok"] is False
    assert "comms_send" in send_res["error"]

    cal_res = json.loads(
        comms_server.calendar_create_event(
            "Standup",
            "2026-12-16T09:00:00",
            "2026-12-16T09:30:00",
            confirmed=True,
            confirmation_hash="anything",
        )
    )
    assert cal_res["ok"] is False
    assert "comms_send" in cal_res["error"]


def test_email_list_and_read_use_keystore_and_imap(comms_env, monkeypatch):
    _, secret_store = comms_env
    monkeypatch.setenv("NIKKI_COMMS_ENABLED", "true")

    # Missing credentials in keystore gives clear error
    missing = json.loads(comms_server.email_list())
    assert missing["ok"] is False
    assert "keystore" in missing["error"].lower()

    secret_store["comms_email_credentials"] = json.dumps(
        {
            "email": "nikki@example.com",
            "password": "app-password-secret",
            "imap_host": "imap.example.com",
            "imap_port": 993,
            "smtp_host": "smtp.example.com",
            "smtp_port": 587,
        }
    )

    msg = EmailMessage()
    msg["Subject"] = "Project Update"
    msg["From"] = "boss@example.com"
    msg["To"] = "nikki@example.com"
    msg["Date"] = "Tue, 15 Dec 2026 10:00:00 +0000"
    msg["Message-ID"] = "<msg-1@example.com>"
    msg.set_content("All tests passed.")
    raw_bytes = msg.as_bytes()

    class _FakeIMAP:
        def __init__(self, host, port):
            self.host = host
            self.port = port

        def login(self, user, pw):
            assert user == "nikki@example.com"
            assert pw == "app-password-secret"
            return ("OK", [])

        def select(self, folder, readonly=True):
            return ("OK", [b"1"])

        def search(self, _charset, criteria):
            return ("OK", [b"1"])

        def fetch(self, msg_id, part):
            return ("OK", [(b"1", raw_bytes)])

        def logout(self):
            return ("BYE", [])

    monkeypatch.setattr(comms_server.imaplib, "IMAP4_SSL", _FakeIMAP)

    listed = json.loads(comms_server.email_list(limit=5))
    assert listed["ok"] is True
    assert listed["count"] == 1
    assert listed["messages"][0]["subject"] == "Project Update"
    assert listed["messages"][0]["from"] == "boss@example.com"

    read_res = json.loads(comms_server.email_read("1"))
    assert read_res["ok"] is True
    assert read_res["subject"] == "Project Update"
    assert "All tests passed." in read_res["body"]


def test_email_send_requires_preview_hash_and_sends_with_keystore(comms_env, monkeypatch):
    _, secret_store = comms_env
    monkeypatch.setenv("NIKKI_COMMS_ENABLED", "true")
    permissions.set_permission("comms_send", True)
    secret_store["comms_email_credentials"] = json.dumps(
        {
            "email": "nikki@example.com",
            "password": "app-password-secret",
            "smtp_host": "smtp.example.com",
            "smtp_port": 587,
        }
    )

    sent_messages: list = []

    class _FakeSMTP:
        def __init__(self, host, port, timeout=15):
            self.host = host
            self.port = port

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def ehlo(self):
            return (250, b"ok")

        def starttls(self):
            return (220, b"ok")

        def login(self, user, pw):
            assert user == "nikki@example.com"
            assert pw == "app-password-secret"

        def send_message(self, msg, from_addr=None, to_addrs=None):
            sent_messages.append((from_addr, to_addrs, msg["Subject"], msg.get_content()))

    monkeypatch.setattr(comms_server.smtplib, "SMTP", _FakeSMTP)

    # Step 1: Preview without confirmation returns confirmation_hash
    preview_res = json.loads(comms_server.email_send("alice@example.com", "Agenda", "See you at 3pm"))
    assert preview_res["ok"] is False
    assert preview_res["confirmation_required"] is True
    conf_hash = preview_res["confirmation_hash"]
    assert preview_res["preview"]["to"] == ["alice@example.com"]
    assert sent_messages == []

    # Step 2: Tampered payload with old hash is rejected
    tampered = json.loads(
        comms_server.email_send(
            "eve@example.com",
            "Agenda",
            "See you at 3pm",
            confirmed=True,
            confirmation_hash=conf_hash,
        )
    )
    assert tampered["ok"] is False
    assert tampered["confirmation_required"] is True
    assert sent_messages == []

    # Step 3: Confirmed with matching hash sends cleanly
    ok_res = json.loads(
        comms_server.email_send(
            "alice@example.com",
            "Agenda",
            "See you at 3pm",
            confirmed=True,
            confirmation_hash=conf_hash,
        )
    )
    assert ok_res["ok"] is True
    assert ok_res["sent"] is True
    assert len(sent_messages) == 1
    assert sent_messages[0][1] == ["alice@example.com"]
    assert sent_messages[0][2] == "Agenda"


def test_calendar_create_event_requires_confirmation_and_writes_ics_or_caldav(comms_env, monkeypatch):
    tmp_path, secret_store = comms_env
    monkeypatch.setenv("NIKKI_COMMS_ENABLED", "true")
    permissions.set_permission("comms_send", True)

    ics_target = tmp_path / "my_cal.ics"
    secret_store["comms_calendar_credentials"] = json.dumps({"calendar_ics_path": str(ics_target)})

    # Bad time range rejected
    bad_time = json.loads(
        comms_server.calendar_create_event(
            "Invalid",
            "2026-12-16T11:00:00",
            "2026-12-16T10:00:00",
        )
    )
    assert bad_time["ok"] is False

    # Preview without confirmation
    preview_res = json.loads(
        comms_server.calendar_create_event(
            "Design Review",
            "2026-12-16T10:00:00",
            "2026-12-16T11:00:00",
            location="Room A",
            attendees=["alice@example.com"],
        )
    )
    assert preview_res["ok"] is False
    assert preview_res["confirmation_required"] is True
    conf_hash = preview_res["confirmation_hash"]
    assert not ics_target.exists()

    # Confirmed with matching hash creates ICS VEVENT
    created = json.loads(
        comms_server.calendar_create_event(
            "Design Review",
            "2026-12-16T10:00:00",
            "2026-12-16T11:00:00",
            location="Room A",
            attendees=["alice@example.com"],
            confirmed=True,
            confirmation_hash=conf_hash,
        )
    )
    assert created["ok"] is True
    assert created["created"] is True
    assert ics_target.is_file()
    ics_text = ics_target.read_text(encoding="utf-8")
    assert "SUMMARY:Design Review" in ics_text
    assert "ATTENDEE:mailto:alice@example.com" in ics_text

    # CalDAV insecure non-loopback HTTP URL is rejected
    secret_store["comms_calendar_credentials"] = json.dumps(
        {"caldav_url": "http://caldav.example.com/calendars/me", "username": "u", "password": "p"}
    )
    insecure = json.loads(
        comms_server.calendar_create_event(
            "Design Review",
            "2026-12-16T10:00:00",
            "2026-12-16T11:00:00",
            location="Room A",
            attendees=["alice@example.com"],
            confirmed=True,
            confirmation_hash=conf_hash,
        )
    )
    assert insecure["ok"] is False
    assert "https://" in insecure["error"].lower()
