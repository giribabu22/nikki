"""Opt-in Email & Calendar MCP Server for Nikki.

All tools are gated by NIKKI_COMMS_ENABLED ("false" by default).
Sending email and creating calendar events additionally require the
`comms_send` permission (False by default), credentials from `nikki.core.keystore`,
and explicit preview + confirmation hash metadata bound to the exact payload.
"""
from __future__ import annotations

import email
import email.policy
import hashlib
import imaplib
import json
import os
import re
import smtplib
import time
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from mcp.server.mcpserver import MCPServer

from nikki.core import audit, config, keystore
from nikki.core import permissions as os_permissions
from nikki.core.mcp.server_config import validate_remote_mcp_url
from nikki.core.save import load_json, save_json_atomic

server = MCPServer("nikki-comms")

_EMAIL_RE = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")
_EMAIL_CRED_KEY = "comms_email_credentials"
_CALENDAR_CRED_KEY = "comms_calendar_credentials"


def is_comms_enabled() -> bool:
    """Return True only when NIKKI_COMMS_ENABLED is explicitly opted in."""
    return os.environ.get("NIKKI_COMMS_ENABLED", "false").strip().lower() in ("1", "true", "yes", "on")


def _out(ok: bool, **payload: Any) -> str:
    data: Dict[str, Any] = {"ok": ok}
    data.update(payload)
    return json.dumps(data, ensure_ascii=False, default=str)


def _check_gate(permission_name: str) -> Optional[str]:
    if not is_comms_enabled():
        return _out(False, error="Comms tools are disabled. Set NIKKI_COMMS_ENABLED=true to enable.")
    if not os_permissions.is_granted(permission_name):
        return _out(False, error=f"Blocked: '{permission_name}' permission is disabled in Nikki permissions.")
    return None


def _parse_json_secret(secret_name: str) -> Dict[str, Any]:
    raw = keystore.get_secret(secret_name)
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except ValueError:
        return {}


def load_email_credentials() -> Dict[str, Any]:
    """Load email IMAP/SMTP credentials from nikki.core.keystore (never from plaintext env)."""
    creds = _parse_json_secret(_EMAIL_CRED_KEY)
    if not creds:
        creds = {
            "email": keystore.get_secret("comms_email_address") or "",
            "password": keystore.get_secret("comms_email_password") or "",
            "imap_host": keystore.get_secret("comms_imap_host") or "",
            "imap_port": int(keystore.get_secret("comms_imap_port") or 993),
            "smtp_host": keystore.get_secret("comms_smtp_host") or "",
            "smtp_port": int(keystore.get_secret("comms_smtp_port") or 587),
        }
    return creds


def load_calendar_credentials() -> Dict[str, Any]:
    """Load calendar credentials from nikki.core.keystore."""
    creds = _parse_json_secret(_CALENDAR_CRED_KEY)
    if not creds:
        creds = {
            "caldav_url": keystore.get_secret("comms_caldav_url") or "",
            "username": keystore.get_secret("comms_caldav_username") or "",
            "password": keystore.get_secret("comms_caldav_password") or "",
            "calendar_ics_path": keystore.get_secret("comms_calendar_ics_path") or "",
        }
    return creds


def compute_confirmation_hash(preview: Dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hash binding confirmation to preview metadata."""
    canonical = json.dumps(preview, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _normalize_recipients(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",") if part.strip()]
    elif isinstance(value, Sequence):
        items = [str(part).strip() for part in value if str(part).strip()]
    else:
        raise ValueError("Recipients must be a comma-separated string or list of email addresses.")
    for addr in items:
        if any(ch in addr for ch in ("\r", "\n")):
            raise ValueError("Invalid recipient address (newline characters are not allowed).")
        if not _EMAIL_RE.match(addr):
            raise ValueError(f"Invalid email address: '{addr}'")
    return items


def _clean_header_text(value: str, field_name: str) -> str:
    text = str(value or "").strip()
    if any(ch in text for ch in ("\r", "\n")):
        raise ValueError(f"Invalid {field_name}: header injection characters are not allowed.")
    return text


def _decode_header_value(raw: Optional[str]) -> str:
    if not raw:
        return ""
    try:
        return str(email.header.make_header(email.header.decode_header(raw)))
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.comms_server:132", _nikki_exc)
        return str(raw)


def _extract_email_body(msg: email.message.Message) -> str:
    if msg.is_multipart():
        html_fallback = ""
        for part in msg.walk():
            if part.get_content_disposition() == "attachment":
                continue
            ctype = part.get_content_type()
            if ctype == "text/plain":
                try:
                    return str(part.get_content())
                except Exception:
                    payload = part.get_payload(decode=True) or b""
                    return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
            if ctype == "text/html" and not html_fallback:
                try:
                    html_fallback = str(part.get_content())
                except Exception:
                    payload = part.get_payload(decode=True) or b""
                    html_fallback = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        return re.sub(r"<[^>]+>", " ", html_fallback).strip()
    try:
        return str(msg.get_content())
    except Exception:
        payload = msg.get_payload(decode=True) or b""
        return payload.decode(msg.get_content_charset() or "utf-8", errors="replace")


def _imap_list(creds: Dict[str, Any], folder: str, limit: int, unread_only: bool) -> List[Dict[str, Any]]:
    host = str(creds.get("imap_host") or "").strip()
    user = str(creds.get("email") or creds.get("username") or "").strip()
    password = str(creds.get("password") or "")
    port = int(creds.get("imap_port") or 993)
    if not (host and user and password):
        raise ValueError("Email IMAP credentials are not configured in keystore.")

    client = imaplib.IMAP4_SSL(host, port)
    try:
        client.login(user, password)
        status, _ = client.select(folder, readonly=True)
        if status != "OK":
            raise RuntimeError(f"Could not select folder '{folder}'.")
        criteria = "UNSEEN" if unread_only else "ALL"
        typ, data = client.search(None, criteria)
        if typ != "OK":
            return []
        ids = (data[0] or b"").split()
        recent_ids = list(reversed(ids[-limit:]))
        messages: List[Dict[str, Any]] = []
        for msg_id in recent_ids:
            ftyp, fdata = client.fetch(msg_id, "(BODY.PEEK[HEADER.FIELDS (SUBJECT FROM DATE MESSAGE-ID)])")
            if ftyp != "OK" or not fdata:
                continue
            raw_hdr = next((item[1] for item in fdata if isinstance(item, tuple) and len(item) > 1), b"")
            parsed = email.message_from_bytes(raw_hdr, policy=email.policy.default)
            messages.append({
                "id": msg_id.decode("ascii", errors="replace"),
                "subject": _decode_header_value(parsed.get("Subject")),
                "from": _decode_header_value(parsed.get("From")),
                "date": str(parsed.get("Date") or ""),
                "message_id": str(parsed.get("Message-ID") or ""),
            })
        return messages
    finally:
        try:
            client.logout()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("core.mcp.servers.comms_server:201", _nikki_exc)


def _imap_read(creds: Dict[str, Any], message_id: str, folder: str) -> Dict[str, Any]:
    host = str(creds.get("imap_host") or "").strip()
    user = str(creds.get("email") or creds.get("username") or "").strip()
    password = str(creds.get("password") or "")
    port = int(creds.get("imap_port") or 993)
    if not (host and user and password):
        raise ValueError("Email IMAP credentials are not configured in keystore.")

    client = imaplib.IMAP4_SSL(host, port)
    try:
        client.login(user, password)
        status, _ = client.select(folder, readonly=True)
        if status != "OK":
            raise RuntimeError(f"Could not select folder '{folder}'.")
        ftyp, fdata = client.fetch(str(message_id), "(RFC822)")
        if ftyp != "OK" or not fdata:
            raise LookupError(f"Message '{message_id}' not found in '{folder}'.")
        raw_msg = next((item[1] for item in fdata if isinstance(item, tuple) and len(item) > 1), b"")
        if not raw_msg:
            raise LookupError(f"Message '{message_id}' had empty RFC822 payload.")
        parsed = email.message_from_bytes(raw_msg, policy=email.policy.default)
        return {
            "message_id": str(message_id),
            "subject": _decode_header_value(parsed.get("Subject")),
            "from": _decode_header_value(parsed.get("From")),
            "to": _decode_header_value(parsed.get("To")),
            "date": str(parsed.get("Date") or ""),
            "body": _extract_email_body(parsed),
        }
    finally:
        try:
            client.logout()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("core.mcp.servers.comms_server:237", _nikki_exc)


def _smtp_send(
    creds: Dict[str, Any],
    *,
    to_list: List[str],
    cc_list: List[str],
    bcc_list: List[str],
    subject: str,
    body: str,
) -> None:
    host = str(creds.get("smtp_host") or "").strip()
    sender = str(creds.get("email") or creds.get("username") or "").strip()
    password = str(creds.get("password") or "")
    port = int(creds.get("smtp_port") or 587)
    use_ssl = bool(creds.get("smtp_ssl", port == 465))
    if not (host and sender and password):
        raise ValueError("Email SMTP credentials are not configured in keystore.")

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(to_list)
    if cc_list:
        msg["Cc"] = ", ".join(cc_list)
    msg["Subject"] = subject
    msg.set_content(body)

    recipients = [*to_list, *cc_list, *bcc_list]
    if use_ssl:
        with smtplib.SMTP_SSL(host, port, timeout=15) as smtp:
            smtp.login(sender, password)
            smtp.send_message(msg, from_addr=sender, to_addrs=recipients)
    else:
        with smtplib.SMTP(host, port, timeout=15) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.ehlo()
            smtp.login(sender, password)
            smtp.send_message(msg, from_addr=sender, to_addrs=recipients)


def _drafts_path() -> Path:
    return config.DATA_DIR / "comms_drafts.json"


def _build_email_preview(
    to_list: List[str],
    cc_list: List[str],
    bcc_list: List[str],
    subject: str,
    body: str,
) -> Dict[str, Any]:
    return {
        "action": "email_send",
        "to": to_list,
        "cc": cc_list,
        "bcc": bcc_list,
        "subject": subject,
        "body_preview": body[:500],
        "body_length": len(body),
    }


def _build_calendar_preview(
    summary: str,
    start_iso: str,
    end_iso: str,
    description: str,
    location: str,
    attendees: List[str],
) -> Dict[str, Any]:
    return {
        "action": "calendar_create_event",
        "summary": summary,
        "start_iso": start_iso,
        "end_iso": end_iso,
        "location": location,
        "attendees": attendees,
        "description_preview": description[:300],
    }


def _format_ics_event(
    uid: str,
    summary: str,
    start_dt: datetime,
    end_dt: datetime,
    description: str,
    location: str,
    attendees: List[str],
) -> str:
    def _esc(val: str) -> str:
        return val.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Nikki//Comms//EN",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
        f"DTSTART:{start_dt.strftime('%Y%m%dT%H%M%S')}",
        f"DTEND:{end_dt.strftime('%Y%m%dT%H%M%S')}",
        f"SUMMARY:{_esc(summary)}",
    ]
    if description:
        lines.append(f"DESCRIPTION:{_esc(description)}")
    if location:
        lines.append(f"LOCATION:{_esc(location)}")
    for att in attendees:
        lines.append(f"ATTENDEE:mailto:{att}")
    lines.extend(["END:VEVENT", "END:VCALENDAR", ""])
    return "\r\n".join(lines)


def _send_calendar_event(
    creds: Dict[str, Any],
    *,
    uid: str,
    ics_payload: str,
) -> Dict[str, Any]:
    caldav_url = str(creds.get("caldav_url") or "").strip()
    ics_path_raw = str(creds.get("calendar_ics_path") or "").strip()

    if caldav_url:
        ok, reason = validate_remote_mcp_url(caldav_url)
        if not ok:
            raise ValueError(f"Unsafe CalDAV URL: {reason}")
        import httpx

        username = str(creds.get("username") or "").strip()
        password = str(creds.get("password") or "")
        event_url = f"{caldav_url.rstrip('/')}/{uid}.ics"
        auth = (username, password) if username else None
        resp = httpx.put(
            event_url,
            content=ics_payload.encode("utf-8"),
            headers={"Content-Type": "text/calendar; charset=utf-8"},
            auth=auth,
            timeout=15.0,
        )
        resp.raise_for_status()
        return {"target": event_url, "status_code": resp.status_code}

    if ics_path_raw:
        ics_path = Path(ics_path_raw).expanduser().resolve(strict=False)
        ics_path.parent.mkdir(parents=True, exist_ok=True)
        existing = ics_path.read_text(encoding="utf-8") if ics_path.exists() else ""
        if "END:VCALENDAR" in existing:
            vevent_only = "\r\n".join(ics_payload.splitlines()[3:-1]) + "\r\n"
            updated = existing.replace("END:VCALENDAR", vevent_only + "END:VCALENDAR", 1)
        else:
            updated = ics_payload
        ics_path.write_text(updated, encoding="utf-8")
        return {"target": str(ics_path), "backend": "ics_file"}

    raise ValueError("Calendar credentials are not configured in keystore.")


@server.tool()
def email_list(folder: str = "INBOX", limit: int = 10, unread_only: bool = False) -> str:
    """List recent email headers from the configured IMAP mailbox (opt-in)."""
    blocked = _check_gate("personal_info")
    if blocked:
        return blocked
    cap = max(1, min(int(limit or 10), 50))
    try:
        creds = load_email_credentials()
        messages = _imap_list(creds, folder=(folder or "INBOX").strip(), limit=cap, unread_only=bool(unread_only))
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.comms_server:408", exc)
        return _out(False, error=str(exc))

    audit.record("mcp", "email_list", actor="nikki", risk="read_only", args={"folder": folder, "limit": cap}, outcome="ok")
    return _out(True, folder=folder, count=len(messages), messages=messages)


@server.tool()
def email_read(message_id: str, folder: str = "INBOX", max_chars: int = 8000) -> str:
    """Read a specific email message by ID from the configured IMAP mailbox (opt-in)."""
    blocked = _check_gate("personal_info")
    if blocked:
        return blocked
    msg_id = str(message_id or "").strip()
    if not msg_id:
        return _out(False, error="A non-empty message_id is required.")
    cap = max(500, min(int(max_chars or 8000), 40000))
    try:
        creds = load_email_credentials()
        msg = _imap_read(creds, message_id=msg_id, folder=(folder or "INBOX").strip())
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.comms_server:428", exc)
        return _out(False, error=str(exc))

    body = str(msg.get("body") or "")
    truncated = len(body) > cap
    if truncated:
        msg["body"] = body[:cap].rstrip() + "\n[truncated]"
    audit.record("mcp", "email_read", actor="nikki", risk="read_only", args={"folder": folder, "message_id": msg_id}, outcome="ok")
    return _out(True, truncated=truncated, **msg)


@server.tool()
def email_draft(
    to: Any,
    subject: str,
    body: str,
    cc: Any = "",
    bcc: Any = "",
) -> str:
    """Create and save a local email draft with preview and confirmation_hash (does not send)."""
    blocked = _check_gate("personal_info")
    if blocked:
        return blocked
    try:
        to_list = _normalize_recipients(to)
        cc_list = _normalize_recipients(cc) if cc else []
        bcc_list = _normalize_recipients(bcc) if bcc else []
        if not to_list:
            raise ValueError("At least one 'to' recipient is required.")
        clean_subject = _clean_header_text(subject, "subject")
        if not clean_subject:
            raise ValueError("A non-empty subject is required.")
    except ValueError as exc:
        return _out(False, error=str(exc))

    preview = _build_email_preview(to_list, cc_list, bcc_list, clean_subject, str(body or ""))
    conf_hash = compute_confirmation_hash(preview)
    draft_id = uuid.uuid4().hex[:12]

    draft_entry = {
        "draft_id": draft_id,
        "to": to_list,
        "cc": cc_list,
        "bcc": bcc_list,
        "subject": clean_subject,
        "body": str(body or ""),
        "confirmation_hash": conf_hash,
        "created_at": time.time(),
    }
    drafts_file = _drafts_path()
    existing = load_json(drafts_file, default=[])
    if not isinstance(existing, list):
        existing = []
    existing.append(draft_entry)
    save_json_atomic(drafts_file, existing[-50:])

    audit.record(
        "mcp",
        "email_draft",
        actor="nikki",
        risk="reversible",
        args={"draft_id": draft_id, "to_count": len(to_list), "subject_len": len(clean_subject)},
        outcome="ok",
    )
    return _out(
        True,
        draft_id=draft_id,
        status="draft_saved",
        confirmation_hash=conf_hash,
        preview=preview,
    )


@server.tool()
def email_send(
    to: Any,
    subject: str,
    body: str,
    cc: Any = "",
    bcc: Any = "",
    confirmed: bool = False,
    confirmation_hash: str = "",
) -> str:
    """Send an email via SMTP. Requires comms_send permission, keystore credentials, and matching preview confirmation_hash."""
    blocked = _check_gate("comms_send")
    if blocked:
        return blocked
    try:
        to_list = _normalize_recipients(to)
        cc_list = _normalize_recipients(cc) if cc else []
        bcc_list = _normalize_recipients(bcc) if bcc else []
        if not to_list:
            raise ValueError("At least one 'to' recipient is required.")
        clean_subject = _clean_header_text(subject, "subject")
        if not clean_subject:
            raise ValueError("A non-empty subject is required.")
    except ValueError as exc:
        return _out(False, error=str(exc))

    body_text = str(body or "")
    preview = _build_email_preview(to_list, cc_list, bcc_list, clean_subject, body_text)
    expected_hash = compute_confirmation_hash(preview)

    if not confirmed or str(confirmation_hash or "").strip() != expected_hash:
        audit.record(
            "mcp",
            "email_send",
            actor="nikki",
            risk="destructive",
            args={"to_count": len(to_list), "confirmed": bool(confirmed)},
            outcome="confirmation_required",
        )
        return _out(
            False,
            confirmation_required=True,
            confirmation_hash=expected_hash,
            preview=preview,
            error="Explicit confirmation=True and matching preview confirmation_hash are required before sending email.",
        )

    try:
        creds = load_email_credentials()
        _smtp_send(
            creds,
            to_list=to_list,
            cc_list=cc_list,
            bcc_list=bcc_list,
            subject=clean_subject,
            body=body_text,
        )
    except Exception as exc:
        audit.record("mcp", "email_send", actor="nikki", risk="destructive", args={"to_count": len(to_list)}, outcome="error", detail=str(exc))
        return _out(False, error=str(exc))

    audit.record(
        "mcp",
        "email_send",
        actor="nikki",
        risk="destructive",
        args={"to": to_list, "subject": clean_subject, "confirmation_hash": expected_hash},
        outcome="ok",
    )
    return _out(
        True,
        sent=True,
        to=to_list,
        subject=clean_subject,
        confirmation_hash=expected_hash,
        preview=preview,
    )


@server.tool()
def calendar_create_event(
    summary: str,
    start_iso: str,
    end_iso: str,
    description: str = "",
    location: str = "",
    attendees: Optional[List[str]] = None,
    confirmed: bool = False,
    confirmation_hash: str = "",
) -> str:
    """Create a calendar event. Requires comms_send permission, keystore credentials, and matching preview confirmation_hash."""
    blocked = _check_gate("comms_send")
    if blocked:
        return blocked

    clean_summary = str(summary or "").strip()
    if not clean_summary:
        return _out(False, error="A non-empty event summary is required.")
    try:
        start_dt = datetime.fromisoformat(str(start_iso or "").strip())
        end_dt = datetime.fromisoformat(str(end_iso or "").strip())
        if end_dt <= start_dt:
            return _out(False, error="Event end_iso must be strictly after start_iso.")
        attendee_list = _normalize_recipients(attendees) if attendees else []
    except ValueError as exc:
        return _out(False, error=f"Invalid event parameters: {exc}")

    clean_desc = str(description or "").strip()
    clean_loc = str(location or "").strip()
    preview = _build_calendar_preview(clean_summary, start_dt.isoformat(), end_dt.isoformat(), clean_desc, clean_loc, attendee_list)
    expected_hash = compute_confirmation_hash(preview)

    if not confirmed or str(confirmation_hash or "").strip() != expected_hash:
        audit.record(
            "mcp",
            "calendar_create_event",
            actor="nikki",
            risk="destructive",
            args={"summary": clean_summary, "confirmed": bool(confirmed)},
            outcome="confirmation_required",
        )
        return _out(
            False,
            confirmation_required=True,
            confirmation_hash=expected_hash,
            preview=preview,
            error="Explicit confirmation=True and matching preview confirmation_hash are required before creating a calendar event.",
        )

    uid = f"nikki-{uuid.uuid4().hex}@local"
    ics_payload = _format_ics_event(uid, clean_summary, start_dt, end_dt, clean_desc, clean_loc, attendee_list)
    try:
        creds = load_calendar_credentials()
        result = _send_calendar_event(creds, uid=uid, ics_payload=ics_payload)
    except Exception as exc:
        audit.record("mcp", "calendar_create_event", actor="nikki", risk="destructive", args={"summary": clean_summary}, outcome="error", detail=str(exc))
        return _out(False, error=str(exc))

    audit.record(
        "mcp",
        "calendar_create_event",
        actor="nikki",
        risk="destructive",
        args={"uid": uid, "summary": clean_summary, "confirmation_hash": expected_hash},
        outcome="ok",
    )
    return _out(
        True,
        created=True,
        uid=uid,
        summary=clean_summary,
        start_iso=start_dt.isoformat(),
        end_iso=end_dt.isoformat(),
        confirmation_hash=expected_hash,
        preview=preview,
        **result,
    )


if __name__ == "__main__":
    server.run("stdio")
