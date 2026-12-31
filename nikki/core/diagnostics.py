"""Secure, size-bounded diagnostic bundle export (P7-R3-03).

Builds a compressed ZIP archive containing only explicitly allowlisted
troubleshooting artifacts (version/OS/Python metadata, runtime status,
lifecycle health summary, bounded tails of application/debug logs, and
recent scrubbed crash reports). Never reads `.env`, databases, private keys,
transcripts, or unrelated user files, and never raises out of the exporter.
"""
from __future__ import annotations

import json
import os
import platform
import re
import sys
import tempfile
import threading
import zipfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from nikki.core import app_log, config, crash_reporter, debug_log, version
from nikki.core.redact import REDACTED, redact_sensitive

BUNDLE_SCHEMA = "nikki-diagnostic-bundle/1"
DEFAULT_MAX_EXPORT_BYTES = 5 * 1024 * 1024
DEFAULT_MAX_LOG_BYTES = 512 * 1024
DEFAULT_MAX_CRASHES = 10
DEFAULT_MAX_CRASH_FILE_BYTES = 64 * 1024

_EXPORT_LOCK = threading.Lock()

_RUNTIME_ALLOWED_KEYS = frozenset({
    "chat",
    "tools",
    "preferred",
    "low_memory",
    "low_memory_setting",
    "ram_gb",
    "ceiling_gb",
    "cloud_escalate",
})
_CRASH_TEXT_KEYS = ("exc_type", "exc_message", "traceback")
_CRASH_META_KEYS = ("app_name", "app_version", "timestamp", "os", "python", "frozen", "context")
_DEBUG_OMITTED_KEYS = frozenset({
    "text", "message", "prompt", "content", "query", "reply", "transcript",
    "fact", "input", "output", "body", "note", "detail", "user_text", "assistant_text",
})

_PEM_KEY_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.DOTALL | re.IGNORECASE,
)
_EMPTY_USER_URL_CRED_RE = re.compile(
    r"([a-z][a-z0-9+.-]{1,15}://:)([^@\s\"'<>]+)(@)",
    re.IGNORECASE,
)
_AUTH_FALLBACK_RE = re.compile(
    r"(?im)(\bauthorization\s*[:=]\s*)(?!\[REDACTED_SECRET\]|(?:bearer|basic|token)\s+\[REDACTED_SECRET\])([^\r\n]+)"
)
_EXTRA_KV_SECRET_RE = re.compile(
    r"(?i)(\b(?:pwd|db[_-]?pass(?:word)?|db[_-]?user|user\s+id|uid|client[_-]?secret|"
    r"connection[_-]?string|conn[_-]?str|database[_-]?url|dsn|x-api-key|x-auth-token|"
    r"set-cookie|refresh[_-]?token|id[_-]?token|session[_-]?id|"
    r"password|passwd|passphrase|api[_-]?key|apikey|access[_-]?token|auth[_-]?token|token|secret)"
    r"[\"']?\s*[:=]\s*)"
    r"(?:(\")([^\"\r\n]*)(\")|(')([^'\r\n]*)(')|([^\s,;\"'<>}\]]+))"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


@dataclass(frozen=True)
class DiagnosticExportResult:
    ok: bool
    path: Path | None = None
    bytes_written: int = 0
    included: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    truncated: tuple[str, ...] = ()
    error: str | None = None


def _extra_kv_sub(match: re.Match[str]) -> str:
    prefix = match.group(1)
    if match.group(2) is not None:
        val = match.group(3)
        return match.group(0) if val == REDACTED else f'{prefix}"{REDACTED}"'
    if match.group(5) is not None:
        val = match.group(6)
        return match.group(0) if val == REDACTED else f"{prefix}'{REDACTED}'"
    val = match.group(8)
    return match.group(0) if val == REDACTED else f"{prefix}{REDACTED}"


def redact_diagnostic_text(text: Any) -> str:
    """Scrub secrets, credentials, auth headers, private keys, paths, and PII."""
    out = str(text or "")
    out = _PEM_KEY_RE.sub("[REDACTED_PRIVATE_KEY]", out)
    out = crash_reporter.sanitize_text(out)
    out = _EMPTY_USER_URL_CRED_RE.sub(rf"\1{REDACTED}\3", out)
    out = _AUTH_FALLBACK_RE.sub(rf"\1{REDACTED}", out)
    out = _EXTRA_KV_SECRET_RE.sub(_extra_kv_sub, out)
    out = redact_sensitive(out)
    out = _EMAIL_RE.sub("<email>", out)
    return out


def _read_tail_text(path: Path, max_bytes: int) -> tuple[str | None, bool, str | None]:
    """Read at most the trailing `max_bytes` of `path` safely."""
    try:
        if path.is_symlink() or not path.is_file():
            return None, False, "missing"
        size = path.stat().st_size
        budget = max(0, int(max_bytes))
        truncated = size > budget
        with path.open("rb") as fh:
            if truncated:
                fh.seek(size - budget)
            raw = fh.read(budget)
    except OSError:
        return None, False, "unreadable"
    text = raw.decode("utf-8", errors="replace")
    if truncated:
        nl = text.find("\n")
        if 0 <= nl < len(text) - 1:
            text = text[nl + 1:]
        text = "[...truncated earlier log output...]\n" + text
    return redact_diagnostic_text(text), truncated, None


def _unavailable_lifecycle() -> dict[str, Any]:
    return {
        "available": False,
        "overall": "unknown",
        "counts": {"total": 0, "running": 0, "degraded": 0, "failed": 0},
        "degraded": [],
        "failed": [],
    }


def _lifecycle_info(lifecycle_getter: Callable[[], Any] | None) -> tuple[dict[str, Any], bool]:
    try:
        from nikki.core.lifecycle import health_summary

        summary = health_summary(lifecycle_getter)
        return summary, bool(summary.get("available"))
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.diagnostics:150", _nikki_exc)
        return _unavailable_lifecycle(), False


def _runtime_info(runtime_getter: Callable[[], Any] | None) -> tuple[dict[str, Any], bool]:
    try:
        if runtime_getter is not None:
            raw = runtime_getter()
        else:
            from nikki.ai import ollama_client

            raw = ollama_client.runtime_summary()
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.diagnostics:162", _nikki_exc)
        return {"available": False}, False
    if not isinstance(raw, Mapping):
        return {"available": False}, False
    out: dict[str, Any] = {"available": True}
    for key in _RUNTIME_ALLOWED_KEYS:
        if key not in raw:
            continue
        val = raw[key]
        if isinstance(val, (bool, int, float)) or val is None:
            out[key] = val
        elif isinstance(val, str):
            out[key] = redact_diagnostic_text(val)[:128]
    return out, True


def _collect_system(
    runtime_getter: Callable[[], Any] | None,
    lifecycle_getter: Callable[[], Any] | None,
    missing: list[str],
) -> dict[str, Any]:
    now_utc = datetime.now(timezone.utc)
    now_local = datetime.now().astimezone()
    winver = sys.getwindowsversion() if sys.platform == "win32" else None
    runtime, runtime_ok = _runtime_info(runtime_getter)
    if not runtime_ok:
        missing.append("runtime")
    lifecycle, lifecycle_ok = _lifecycle_info(lifecycle_getter)
    if not lifecycle_ok:
        missing.append("lifecycle")
    return {
        "schema": BUNDLE_SCHEMA,
        "app_name": version.APP_NAME,
        "app_version": version.APP_VERSION,
        "frozen": config.is_frozen(),
        "timestamp_utc": now_utc.isoformat(timespec="seconds"),
        "timestamp_local": now_local.isoformat(timespec="seconds"),
        "python": {
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
        },
        "os": {
            "platform": sys.platform,
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "machine": platform.machine(),
            "windows_build": getattr(winver, "build", None),
        },
        "runtime": runtime,
        "lifecycle": lifecycle,
    }


def _collect_crashes(
    crash_dir: Path,
    max_crashes: int,
    max_file_bytes: int,
) -> tuple[list[dict[str, Any]], bool, bool]:
    """Return (scrubbed_entries, dir_available, any_truncated)."""
    try:
        if crash_dir.is_symlink() or not crash_dir.is_dir():
            return [], False, False
        files = sorted(crash_dir.glob("crash-*.json"))
    except OSError:
        return [], False, False
    limit = max(0, int(max_crashes))
    truncated = len(files) > limit
    selected = files[-limit:] if limit > 0 else []
    entries: list[dict[str, Any]] = []
    for path in selected:
        try:
            if path.is_symlink() or not path.is_file():
                continue
            size = path.stat().st_size
            if size > max_file_bytes:
                truncated = True
                entries.append({"file": path.name, "error": "oversized_report_omitted", "bytes": size})
                continue
            with path.open("rb") as fh:
                raw = fh.read(max_file_bytes + 1)
            if len(raw) > max_file_bytes:
                truncated = True
                entries.append({"file": path.name, "error": "oversized_report_omitted"})
                continue
            parsed = json.loads(raw.decode("utf-8", errors="replace"))
        except (OSError, ValueError):
            entries.append({"file": path.name, "error": "unreadable_report"})
            continue
        if not isinstance(parsed, Mapping):
            entries.append({"file": path.name, "error": "invalid_report_format"})
            continue
        clean: dict[str, Any] = {"file": path.name}
        for key in _CRASH_META_KEYS:
            if key in parsed:
                val = parsed[key]
                if isinstance(val, (bool, int, float)) or val is None:
                    clean[key] = val
                else:
                    clean[key] = redact_diagnostic_text(val)[:256]
        for key in _CRASH_TEXT_KEYS:
            if key in parsed:
                clean[key] = redact_diagnostic_text(parsed[key])
        entries.append(clean)
    return entries, True, truncated


def _collect_debug_buffer(limit: int = 200) -> str | None:
    try:
        events = debug_log.recent_events(limit=limit)
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.diagnostics:272", _nikki_exc)
        return None
    if not events:
        return None
    lines: list[str] = []
    for entry in events:
        if not isinstance(entry, Mapping):
            continue
        category = redact_diagnostic_text(entry.get("category", "event"))[:64]
        parts: list[str] = []
        for k, v in entry.items():
            if k in ("ts", "category"):
                continue
            if str(k).lower() in _DEBUG_OMITTED_KEYS:
                parts.append(f"{k}=[OMITTED]")
            else:
                parts.append(f"{k}={redact_diagnostic_text(v)}")
        stamp = entry.get("ts")
        prefix = f"[{datetime.fromtimestamp(stamp, tz=timezone.utc).isoformat(timespec='seconds')}] " if isinstance(stamp, (int, float)) else ""
        lines.append(f"{prefix}{category}: {' '.join(parts)}" if parts else f"{prefix}{category}")
    return "\n".join(lines) if lines else None


def _build_manifest(
    *,
    max_bytes: int,
    included: list[str],
    missing: list[str],
    truncated: list[str],
) -> bytes:
    payload = {
        "schema": BUNDLE_SCHEMA,
        "app_name": version.APP_NAME,
        "app_version": version.APP_VERSION,
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "max_export_bytes": int(max_bytes),
        "included": list(included),
        "missing_or_unavailable": list(missing),
        "truncated": list(truncated),
    }
    return json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")


def _write_bundle(
    tmp_path: Path,
    *,
    max_bytes: int,
    system_bytes: bytes,
    optional_entries: list[tuple[str, bytes]],
    missing: list[str],
    truncated: list[str],
) -> tuple[int, list[str], list[str], list[str]]:
    """Write a compressed ZIP guaranteed not to exceed `max_bytes` (or raise)."""
    final_included: list[str] = ["system.json"]
    final_missing = list(missing)
    final_truncated = list(truncated)
    selected_optional: list[tuple[str, bytes]] = []

    def _pack(entries: list[tuple[str, bytes]], inc: list[str], miss: list[str], trunc: list[str]) -> int:
        manifest_bytes = _build_manifest(max_bytes=max_bytes, included=inc, missing=miss, truncated=trunc)
        with zipfile.ZipFile(tmp_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", manifest_bytes)
            zf.writestr("system.json", system_bytes)
            for name, data in entries:
                zf.writestr(name, data)
        return tmp_path.stat().st_size

    # Write all optional entries first, then drop lowest-priority ones until exact ZIP size fits.
    size = _pack(optional_entries, [*final_included, *(n for n, _ in optional_entries)], final_missing, final_truncated)
    if size <= max_bytes:
        return size, ["manifest.json", *final_included, *(n for n, _ in optional_entries)], final_missing, final_truncated

    remaining = list(optional_entries)
    while remaining and size > max_bytes:
        dropped_name, _dropped_data = remaining.pop()
        if dropped_name not in final_truncated:
            final_truncated.append(dropped_name)
        inc = [*final_included, *(n for n, _ in remaining)]
        size = _pack(remaining, inc, final_missing, final_truncated)

    if size > max_bytes:
        raise ValueError("BundleExceededMaxSize")
    selected_optional = remaining
    return size, ["manifest.json", *final_included, *(n for n, _ in selected_optional)], final_missing, final_truncated


def _resolve_target(out_path: str | Path) -> Path:
    target = Path(out_path)
    if target.exists() and target.is_dir():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return target / f"nikki-diagnostics-{stamp}.zip"
    return target


def _safe_unlink(path: Path | None) -> None:
    if path is None:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def export_diagnostics(
    out_path: str | Path,
    *,
    max_bytes: int = DEFAULT_MAX_EXPORT_BYTES,
    max_log_bytes: int = DEFAULT_MAX_LOG_BYTES,
    max_crashes: int = DEFAULT_MAX_CRASHES,
    max_crash_file_bytes: int = DEFAULT_MAX_CRASH_FILE_BYTES,
    data_dir: str | Path | None = None,
    app_log_path: str | Path | None = None,
    debug_log_path: str | Path | None = None,
    crash_dir: str | Path | None = None,
    include_debug_buffer: bool | None = None,
    runtime_getter: Callable[[], Any] | None = None,
    lifecycle_getter: Callable[[], Any] | None = None,
) -> DiagnosticExportResult:
    """Create a redacted, size-capped ZIP diagnostic bundle at `out_path`.

    Never raises on I/O, permission, or source errors; returns a
    `DiagnosticExportResult` describing what was written or why it failed.
    """
    if int(max_bytes) <= 0:
        return DiagnosticExportResult(ok=False, error="InvalidMaxBytes")

    use_buffer = (data_dir is None) if include_debug_buffer is None else bool(include_debug_buffer)
    base = Path(data_dir) if data_dir is not None else None
    resolved_app_log = Path(app_log_path) if app_log_path is not None else (base / "nikki.log" if base else app_log.LOG_FILE)
    resolved_debug_log = Path(debug_log_path) if debug_log_path is not None else (base / "debug.log" if base else debug_log.DEBUG_LOG_FILE)
    resolved_crash_dir = Path(crash_dir) if crash_dir is not None else (base / "crashes" if base else crash_reporter.CRASH_DIR)

    missing: list[str] = []
    truncated: list[str] = []
    optional_entries: list[tuple[str, bytes]] = []

    system_info = _collect_system(runtime_getter, lifecycle_getter, missing)
    system_bytes = json.dumps(system_info, indent=2, ensure_ascii=False).encode("utf-8")

    # Bounded, redacted tails of logs (priority: app log -> crash reports -> native log -> debug log -> debug buffer).
    app_text, app_trunc, app_err = _read_tail_text(resolved_app_log, max_log_bytes)
    if app_text is not None:
        optional_entries.append(("logs/nikki.log", app_text.encode("utf-8")))
        if app_trunc:
            truncated.append("logs/nikki.log")
    else:
        missing.append(f"logs/nikki.log ({app_err})")

    crashes, crashes_dir_ok, crashes_trunc = _collect_crashes(resolved_crash_dir, max_crashes, max_crash_file_bytes)
    if crashes_dir_ok and crashes:
        optional_entries.append(("crashes/crashes.json", json.dumps(crashes, indent=2, ensure_ascii=False).encode("utf-8")))
        if crashes_trunc:
            truncated.append("crashes/crashes.json")
    else:
        missing.append("crashes/crashes.json")

    native_text, native_trunc, native_err = _read_tail_text(resolved_crash_dir / crash_reporter.NATIVE_LOG_NAME, max_log_bytes)
    if native_text is not None:
        optional_entries.append(("crashes/native.log", native_text.encode("utf-8")))
        if native_trunc:
            truncated.append("crashes/native.log")
    else:
        missing.append(f"crashes/native.log ({native_err})")

    debug_text, debug_trunc, debug_err = _read_tail_text(resolved_debug_log, max_log_bytes)
    if debug_text is not None:
        optional_entries.append(("logs/debug.log", debug_text.encode("utf-8")))
        if debug_trunc:
            truncated.append("logs/debug.log")
    else:
        missing.append(f"logs/debug.log ({debug_err})")

    if use_buffer:
        buf_text = _collect_debug_buffer()
        if buf_text:
            optional_entries.append(("logs/debug_recent.txt", buf_text.encode("utf-8")))

    tmp_path: Path | None = None
    moved = False
    with _EXPORT_LOCK:
        try:
            target = _resolve_target(out_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, raw_tmp = tempfile.mkstemp(prefix=".nikki-diag-", suffix=".zip.tmp", dir=str(target.parent))
            os.close(fd)
            tmp_path = Path(raw_tmp)

            size, final_included, final_missing, final_truncated = _write_bundle(
                tmp_path,
                max_bytes=int(max_bytes),
                system_bytes=system_bytes,
                optional_entries=optional_entries,
                missing=missing,
                truncated=truncated,
            )
            with tmp_path.open("r+b") as fh:
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, target)
            moved = True
            return DiagnosticExportResult(
                ok=True,
                path=target,
                bytes_written=size,
                included=tuple(final_included),
                missing=tuple(final_missing),
                truncated=tuple(final_truncated),
            )
        except ValueError as exc:
            msg = str(exc) if str(exc) == "BundleExceededMaxSize" else type(exc).__name__
            return DiagnosticExportResult(ok=False, error=msg)
        except Exception as exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("core.diagnostics:483", exc)
            return DiagnosticExportResult(ok=False, error=type(exc).__name__)
        finally:
            if not moved:
                _safe_unlink(tmp_path)


def export_diagnostics_async(
    out_path: str | Path,
    *,
    on_done: Callable[[DiagnosticExportResult], None] | None = None,
    **kwargs: Any,
) -> threading.Thread:
    """Run `export_diagnostics()` on a daemon thread so UI threads never block."""
    def _worker() -> None:
        result = export_diagnostics(out_path, **kwargs)
        if on_done is not None:
            try:
                on_done(result)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("core.diagnostics:502", _nikki_exc)

    thread = threading.Thread(target=_worker, name="nikki-diag-export", daemon=True)
    thread.start()
    return thread
