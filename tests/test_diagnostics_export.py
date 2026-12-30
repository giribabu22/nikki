from __future__ import annotations

import json
import os
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from nikki.core import debug_log, diagnostics, version
from nikki.core.lifecycle import Lifecycle, State


def _seed_data(tmp_path: Path) -> Path:
    data_dir = tmp_path / "data"
    crash_dir = data_dir / "crashes"
    crash_dir.mkdir(parents=True)
    (data_dir / "nikki.log").write_text("2026-12-28 WARNING nikki.tts: worker restarted\n", encoding="utf-8")
    (data_dir / "debug.log").write_text("2026-12-28 mood old=calm new=curious\n", encoding="utf-8")
    (crash_dir / "native.log").write_text("--- 2026-12-28T10:00:00 pid 10 4.2.2\nno fatal faults\n", encoding="utf-8")
    (crash_dir / "crash-20261228-100000.json").write_text(
        json.dumps({
            "app_name": "Nikki",
            "app_version": version.APP_VERSION,
            "timestamp": "2026-12-28T10:00:00",
            "os": "Windows-11",
            "python": "3.11.15",
            "frozen": False,
            "context": "sys",
            "exc_type": "RuntimeError",
            "exc_message": "boom",
            "traceback": "Traceback (most recent call last):\nRuntimeError: boom",
        }),
        encoding="utf-8",
    )
    return data_dir


def _read_zip_texts(zip_path: Path) -> dict[str, str]:
    with zipfile.ZipFile(zip_path, "r") as zf:
        assert zf.testzip() is None
        return {name: zf.read(name).decode("utf-8") for name in zf.namelist()}


# --- 1 & 2. Bundle creation, ZIP integrity, and expected contents ---


def test_export_creates_valid_zip_with_expected_contents(tmp_path):
    data_dir = _seed_data(tmp_path)
    out = tmp_path / "exports" / "bundle.zip"
    lc = Lifecycle()
    lc.set("application", State.RUNNING)
    lc.set("scheduler", State.RUNNING)

    res = diagnostics.export_diagnostics(
        out,
        data_dir=data_dir,
        runtime_getter=lambda: {"chat": "tiny", "ram_gb": 16, "unexpected_secret": "DO_NOT_INCLUDE"},
        lifecycle_getter=lc.snapshot,
    )
    assert res.ok is True
    assert res.path == out and out.is_file()
    assert res.bytes_written == out.stat().st_size

    files = _read_zip_texts(out)
    assert {
        "manifest.json",
        "system.json",
        "logs/nikki.log",
        "logs/debug.log",
        "crashes/crashes.json",
        "crashes/native.log",
    }.issubset(files.keys())

    manifest = json.loads(files["manifest.json"])
    assert manifest["schema"] == diagnostics.BUNDLE_SCHEMA
    assert manifest["app_version"] == version.APP_VERSION
    assert manifest["created_at_utc"]

    system = json.loads(files["system.json"])
    assert system["app_version"] == version.APP_VERSION
    assert system["python"]["version"]
    assert system["os"]["platform"]
    assert system["timestamp_utc"] and system["timestamp_local"]
    assert system["runtime"] == {"available": True, "chat": "tiny", "ram_gb": 16}
    assert "DO_NOT_INCLUDE" not in files["system.json"]
    assert system["lifecycle"] == {
        "available": True,
        "overall": "running",
        "counts": {"total": 2, "running": 2, "degraded": 0, "failed": 0},
        "degraded": [],
        "failed": [],
    }
    assert "worker restarted" in files["logs/nikki.log"]
    assert "new=curious" in files["logs/debug.log"]
    assert "RuntimeError" in files["crashes/crashes.json"]
    assert "no fatal faults" in files["crashes/native.log"]


def test_export_into_directory_generates_timestamped_zip(tmp_path):
    data_dir = _seed_data(tmp_path)
    out_dir = tmp_path / "out_dir"
    out_dir.mkdir()
    res = diagnostics.export_diagnostics(out_dir, data_dir=data_dir, runtime_getter=dict, lifecycle_getter=Lifecycle().snapshot)
    assert res.ok is True
    assert res.path is not None and res.path.parent == out_dir
    assert res.path.name.startswith("nikki-diagnostics-") and res.path.suffix == ".zip"
    _read_zip_texts(res.path)


# --- 3, 4, 5, 6, 7. Redaction guarantees (synthetic secrets only) ---


def test_redacts_api_keys_and_env_secrets(tmp_path, monkeypatch):
    env_secret = "SYNTHETIC_ENV_KEY_VALUE_987654"
    monkeypatch.setenv("NIKKI_LLM_API_KEY", env_secret)
    data_dir = _seed_data(tmp_path)
    openai_key = "sk-proj-SYNTHETIC0123456789abcdef"
    google_key = "AIzaSYNTHETIC0123456789abcdefgh"
    aws_key = "AKIASYNTHETIC1234567"
    (data_dir / "nikki.log").write_text(
        f"k1={openai_key}\n"
        f"k2={google_key}\n"
        f"k3={aws_key}\n"
        f"api_key=synth_api_value_1234\n"
        f"env={env_secret}\n",
        encoding="utf-8",
    )
    out = tmp_path / "diag.zip"
    assert diagnostics.export_diagnostics(out, data_dir=data_dir, runtime_getter=dict, lifecycle_getter=Lifecycle().snapshot).ok
    text = _read_zip_texts(out)["logs/nikki.log"]
    for secret in (env_secret, openai_key, google_key, aws_key, "synth_api_value_1234"):
        assert secret not in text


def test_redacts_passwords_tokens_and_personal_data(tmp_path):
    data_dir = _seed_data(tmp_path)
    gh_token = "ghp_SYNTHETIC0123456789abcdefgh"
    slack_token = "xoxb-SYNTHETIC-1234567890"
    (data_dir / "debug.log").write_text(
        f"password=\"my super synth pass\"\n"
        f"passwd=synthPass99\n"
        f"pwd=s3cr\n"
        f"access_token={gh_token}\n"
        f"slack={slack_token}\n"
        f"My PIN is 4829 and email is alice@example.com\n"
        f"otp: 918273\n",
        encoding="utf-8",
    )
    out = tmp_path / "diag.zip"
    assert diagnostics.export_diagnostics(out, data_dir=data_dir, runtime_getter=dict, lifecycle_getter=Lifecycle().snapshot).ok
    text = _read_zip_texts(out)["logs/debug.log"]
    for secret in ("my super synth pass", "synthPass99", "s3cr", gh_token, slack_token, "4829", "alice@example.com", "918273"):
        assert secret not in text


def test_redacts_authorization_headers(tmp_path):
    data_dir = _seed_data(tmp_path)
    (data_dir / "nikki.log").write_text(
        "Authorization: Bearer synth.jwt.tokenvalue123\n"
        "Authorization: Basic c3ludGhldGljOnBhc3N3b3Jk\n"
        "Authorization: Digest username=\"alice\", response=\"deadbeef123456\"\n"
        "Authorization: RawSyntheticHeaderToken\n"
        "x-api-key: synthetic-header-key-999\n",
        encoding="utf-8",
    )
    out = tmp_path / "diag.zip"
    assert diagnostics.export_diagnostics(out, data_dir=data_dir, runtime_getter=dict, lifecycle_getter=Lifecycle().snapshot).ok
    text = _read_zip_texts(out)["logs/nikki.log"]
    for secret in (
        "synth.jwt.tokenvalue123",
        "c3ludGhldGljOnBhc3N3b3Jk",
        "deadbeef123456",
        "RawSyntheticHeaderToken",
        "synthetic-header-key-999",
    ):
        assert secret not in text


def test_redacts_database_credentials_and_connection_strings(tmp_path):
    data_dir = _seed_data(tmp_path)
    (data_dir / "nikki.log").write_text(
        "DATABASE_URL=postgres://dbadmin:SynthDbPass123@db.internal:5432/nikki\n"
        "cache=redis://:SynthRedisPass456@127.0.0.1:6379/0\n"
        "Server=db.internal;Database=nikki;User Id=synthadmin;Password=SynthOdbcPass789;\n"
        "conn_str=\"mongodb+srv://user:SynthMongoPass@cluster.example/db\"\n",
        encoding="utf-8",
    )
    out = tmp_path / "diag.zip"
    assert diagnostics.export_diagnostics(out, data_dir=data_dir, runtime_getter=dict, lifecycle_getter=Lifecycle().snapshot).ok
    text = _read_zip_texts(out)["logs/nikki.log"]
    for secret in ("SynthDbPass123", "SynthRedisPass456", "SynthOdbcPass789", "SynthMongoPass", "synthadmin"):
        assert secret not in text


def test_redacts_sensitive_crash_reports_and_drops_extra_fields(tmp_path):
    data_dir = _seed_data(tmp_path)
    pem_block = "-----BEGIN PRIVATE KEY-----\nMIIBVQIBADANBgkqhkiG9w0BAQEFAASC\n-----END PRIVATE KEY-----"
    (data_dir / "crashes" / "crash-20261228-100000.json").write_text(
        json.dumps({
            "app_name": "Nikki",
            "app_version": version.APP_VERSION,
            "timestamp": "2026-12-28T10:00:00",
            "context": "sys",
            "exc_type": "RuntimeError",
            "exc_message": r"Failed C:\Users\bob\doc with sk-proj-SYNTHETIC99999999999 and bob@example.com",
            "traceback": f"Bearer synthCrashBearer123\n{pem_block}\npostgres://u:SynthCrashDb@host/db",
            "user_prompt": "PRIVATE_USER_CONVERSATION_SHOULD_NOT_APPEAR",
            "api_key": "RAW_EXTRA_KEY_FIELD",
        }),
        encoding="utf-8",
    )
    (data_dir / "crashes" / "native.log").write_text(
        "--- run\nAuthorization: Bearer synthNativeToken123\nC:\\Users\\bob\\app\n",
        encoding="utf-8",
    )
    out = tmp_path / "diag.zip"
    assert diagnostics.export_diagnostics(out, data_dir=data_dir, runtime_getter=dict, lifecycle_getter=Lifecycle().snapshot).ok
    files = _read_zip_texts(out)
    crashes_text = files["crashes/crashes.json"]
    native_text = files["crashes/native.log"]
    for secret in (
        "bob",
        "sk-proj-SYNTHETIC99999999999",
        "bob@example.com",
        "synthCrashBearer123",
        "MIIBVQIBADANBgkqhkiG9w0BAQEFAASC",
        "SynthCrashDb",
        "PRIVATE_USER_CONVERSATION_SHOULD_NOT_APPEAR",
        "RAW_EXTRA_KEY_FIELD",
    ):
        assert secret not in crashes_text
    assert "synthNativeToken123" not in native_text
    assert "bob" not in native_text


def test_debug_buffer_omits_conversational_keys(tmp_path):
    debug_log.recent.clear()
    debug_log.log("speech", text="PRIVATE_CHAT_MESSAGE", prompt="SECRET_PROMPT", mood="happy", token="sk-proj-SYNTHETIC111122223333")
    out = tmp_path / "diag.zip"
    res = diagnostics.export_diagnostics(
        out,
        data_dir=tmp_path / "empty_data",
        include_debug_buffer=True,
        runtime_getter=dict,
        lifecycle_getter=Lifecycle().snapshot,
    )
    assert res.ok is True
    buf = _read_zip_texts(out)["logs/debug_recent.txt"]
    assert "mood=happy" in buf
    assert "PRIVATE_CHAT_MESSAGE" not in buf
    assert "SECRET_PROMPT" not in buf
    assert "sk-proj-SYNTHETIC111122223333" not in buf
    assert "text=[OMITTED]" in buf
    debug_log.recent.clear()


# --- 8 & 9. Missing logs and unavailable lifecycle ---


def test_missing_logs_and_crashes_succeed_gracefully(tmp_path):
    empty = tmp_path / "missing_data"
    out = tmp_path / "diag.zip"
    res = diagnostics.export_diagnostics(
        out,
        data_dir=empty,
        runtime_getter=lambda: (_ for _ in ()).throw(RuntimeError("no runtime")),
        lifecycle_getter=Lifecycle().snapshot,
    )
    assert res.ok is True
    files = _read_zip_texts(out)
    manifest = json.loads(files["manifest.json"])
    assert any("logs/nikki.log" in m for m in manifest["missing_or_unavailable"])
    assert any("logs/debug.log" in m for m in manifest["missing_or_unavailable"])
    assert "runtime" in manifest["missing_or_unavailable"]
    assert json.loads(files["system.json"])["runtime"] == {"available": False}


def test_unavailable_lifecycle_handled_gracefully(tmp_path):
    data_dir = _seed_data(tmp_path)
    for getter in (lambda: None, lambda: {}, lambda: (_ for _ in ()).throw(RuntimeError("SECRET_LC"))):
        out = tmp_path / "diag.zip"
        res = diagnostics.export_diagnostics(out, data_dir=data_dir, runtime_getter=dict, lifecycle_getter=getter)
        assert res.ok is True
        files = _read_zip_texts(out)
        lc = json.loads(files["system.json"])["lifecycle"]
        assert lc["available"] is False and lc["overall"] == "unknown"
        assert "SECRET_LC" not in files["system.json"]


# --- 10. Oversized diagnostic data ---


def test_oversized_log_is_tail_truncated_and_bounded(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    big_log = data_dir / "nikki.log"
    lines = [f"2026-12-28 INFO line-{i:06d} " + ("x" * 80) for i in range(2000)]
    big_log.write_text("\n".join(lines), encoding="utf-8")

    out = tmp_path / "diag.zip"
    res = diagnostics.export_diagnostics(
        out,
        data_dir=data_dir,
        max_log_bytes=4096,
        runtime_getter=dict,
        lifecycle_getter=Lifecycle().snapshot,
    )
    assert res.ok is True
    assert "logs/nikki.log" in res.truncated
    text = _read_zip_texts(out)["logs/nikki.log"]
    assert "truncated earlier log output" in text
    assert "line-001999" in text
    assert "line-000000" not in text


def test_strict_max_bytes_drops_optional_entries_or_fails_cleanly(tmp_path):
    data_dir = _seed_data(tmp_path)
    # Incompressible pseudo-random bytes exceed max_bytes.
    (data_dir / "debug.log").write_text(os.urandom(32000).hex(), encoding="utf-8")

    out_small = tmp_path / "small.zip"
    res_small = diagnostics.export_diagnostics(
        out_small,
        data_dir=data_dir,
        max_bytes=4096,
        runtime_getter=dict,
        lifecycle_getter=Lifecycle().snapshot,
    )
    assert res_small.ok is True
    assert res_small.bytes_written <= 4096
    assert out_small.stat().st_size <= 4096
    assert "logs/debug.log" in res_small.truncated

    out_tiny = tmp_path / "tiny.zip"
    res_tiny = diagnostics.export_diagnostics(
        out_tiny,
        data_dir=data_dir,
        max_bytes=64,
        runtime_getter=dict,
        lifecycle_getter=Lifecycle().snapshot,
    )
    assert res_tiny.ok is False
    assert res_tiny.error == "BundleExceededMaxSize"
    assert not out_tiny.exists()
    assert list(tmp_path.glob(".nikki-diag-*.tmp")) == []


def test_invalid_max_bytes_fails_without_writing(tmp_path):
    out = tmp_path / "bad.zip"
    res = diagnostics.export_diagnostics(out, max_bytes=0, data_dir=tmp_path)
    assert res.ok is False and res.error == "InvalidMaxBytes"
    assert not out.exists()


# --- 11 & 12. Permission failures and temporary file cleanup ---


def test_permission_failure_and_temp_cleanup(tmp_path, monkeypatch):
    data_dir = _seed_data(tmp_path)
    out = tmp_path / "exports" / "diag.zip"

    # Regular file blocking parent directory creation.
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    res_block = diagnostics.export_diagnostics(blocker / "sub" / "diag.zip", data_dir=data_dir, runtime_getter=dict, lifecycle_getter=Lifecycle().snapshot)
    assert res_block.ok is False and res_block.error

    # PermissionError during os.replace must clean up temp file.
    def deny_replace(_src, _dst):
        raise PermissionError("access denied")

    monkeypatch.setattr(diagnostics.os, "replace", deny_replace)
    res_perm = diagnostics.export_diagnostics(out, data_dir=data_dir, runtime_getter=dict, lifecycle_getter=Lifecycle().snapshot)
    assert res_perm.ok is False and res_perm.error == "PermissionError"
    assert not out.exists()
    assert list(out.parent.glob(".nikki-diag-*.tmp")) == []


# --- 13. Concurrent export safety ---


def test_concurrent_exports_produce_valid_zips(tmp_path):
    data_dir = _seed_data(tmp_path)
    same_target = tmp_path / "shared.zip"

    def run_one(idx: int):
        target = same_target if idx % 2 == 0 else tmp_path / f"worker-{idx}.zip"
        return diagnostics.export_diagnostics(
            target,
            data_dir=data_dir,
            runtime_getter=lambda: {"ram_gb": 8},
            lifecycle_getter=Lifecycle().snapshot,
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(run_one, range(8)))

    assert all(r.ok for r in results)
    for r in results:
        assert r.path is not None
        _read_zip_texts(r.path)
    assert list(tmp_path.glob(".nikki-diag-*.tmp")) == []


# --- 14. Unrelated file preservation & excluded secrets ---


def test_excludes_env_keys_db_and_preserves_unrelated_files(tmp_path):
    data_dir = _seed_data(tmp_path)
    env_file = data_dir / ".env"
    secrets_file = data_dir / "secrets.json"
    key_file = data_dir / "id_rsa"
    db_file = data_dir / "nikki.db"
    keep_file = tmp_path / "keep_me.txt"
    env_file.write_text("NIKKI_LLM_API_KEY=SYNTHETIC_DOTENV_KEY_999\n", encoding="utf-8")
    secrets_file.write_text('{"token":"SYNTHETIC_SECRETS_JSON"}', encoding="utf-8")
    key_file.write_text("PRIVATE KEY CONTENT", encoding="utf-8")
    db_file.write_text("sqlite fake content", encoding="utf-8")
    keep_file.write_text("do not delete", encoding="utf-8")

    out = tmp_path / "diag.zip"
    res = diagnostics.export_diagnostics(out, data_dir=data_dir, runtime_getter=dict, lifecycle_getter=Lifecycle().snapshot)
    assert res.ok is True
    files = _read_zip_texts(out)
    joined = "\n".join(files.values())
    for forbidden in ("SYNTHETIC_DOTENV_KEY_999", "SYNTHETIC_SECRETS_JSON", "PRIVATE KEY CONTENT", "sqlite fake content"):
        assert forbidden not in joined
    for name in files:
        assert not name.endswith((".env", "secrets.json", "id_rsa", ".db"))
    assert env_file.read_text(encoding="utf-8").startswith("NIKKI_LLM_API_KEY=")
    assert keep_file.read_text(encoding="utf-8") == "do not delete"


def test_skips_symlink_log_files(tmp_path, monkeypatch):
    data_dir = _seed_data(tmp_path)
    target = data_dir / "nikki.log"
    orig_is_symlink = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: True if self == target else orig_is_symlink(self))

    out = tmp_path / "diag.zip"
    res = diagnostics.export_diagnostics(out, data_dir=data_dir, runtime_getter=dict, lifecycle_getter=Lifecycle().snapshot)
    assert res.ok is True
    files = _read_zip_texts(out)
    assert "logs/nikki.log" not in files


# --- Non-blocking async helper ---


def test_export_diagnostics_async_runs_on_background_thread(tmp_path):
    data_dir = _seed_data(tmp_path)
    out = tmp_path / "async.zip"
    done = threading.Event()
    box = {}
    caller_tid = threading.get_ident()

    def on_done(result):
        box["result"] = result
        box["worker_tid"] = threading.get_ident()
        done.set()

    thread = diagnostics.export_diagnostics_async(
        out,
        on_done=on_done,
        data_dir=data_dir,
        runtime_getter=dict,
        lifecycle_getter=Lifecycle().snapshot,
    )
    assert done.wait(timeout=5.0)
    thread.join(timeout=2.0)
    assert box["worker_tid"] != caller_tid
    assert box["result"].ok is True
    _read_zip_texts(out)
