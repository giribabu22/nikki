"""Regression tests for R13a: secret redaction and child-process environment isolation."""
from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from nikki.agent import apps, browser_session, docker_services, files, mcp_link, shell, store as agent_store, user_browser
from nikki.ai import local_brain, ollama_manager, request_router
from nikki.automation import browser as automation_browser
from nikki.core import app_log, audit, browser_install, crash_reporter, debug_log
from nikki.core.child_env import child_env
from nikki.core.db import Database
from nikki.core.mcp.client import MCPClient
from nikki.core.mcp.connection_manager import ConnectionManager
from nikki.core.mcp.security.sanitizer import OutputSanitizer
from nikki.core.mcp.server_config import MCPServerConfig, load_external_server_configs
from nikki.core.mcp.servers import dev_tools_server
from nikki.core.mcp.tool_executor import ToolExecutor
from nikki.core.redact import REDACTED, is_secret_name, redact_data, redact_exception, redact_text, redact_values
from nikki.mind import projects


# ---------------------------------------------------------------------------
# 1-6. Secret redaction (API keys, tokens, passwords, nested data, exceptions)
# ---------------------------------------------------------------------------

def test_api_key_redaction():
    env = {"NIKKI_LLM_API_KEY": "fake-nikki-llm-key-123456"}
    raw = (
        "Using key fake-nikki-llm-key-123456; "
        "api_key=my_inline_key_999999; "
        "OpenAI sk-proj-abcdefghijklmnopqrstuvwxyz; "
        "Google AIzaSyDummyKeyValue1234567890abcd; "
        "GitHub ghp_DummyTokenValue1234567890abcd; "
        "AWS AKIAIOSFODNN7EXAMPLE"
    )
    cleaned = redact_text(raw, environ=env)
    for leaked in (
        "fake-nikki-llm-key-123456",
        "my_inline_key_999999",
        "sk-proj-abcdefghijklmnopqrstuvwxyz",
        "AIzaSyDummyKeyValue1234567890abcd",
        "ghp_DummyTokenValue1234567890abcd",
        "AKIAIOSFODNN7EXAMPLE",
    ):
        assert leaked not in cleaned
    assert REDACTED in cleaned


def test_token_redaction_preserves_normal_context():
    raw = "POST https://api.example.com/v1/chat failed with Authorization: Bearer super.secret.jwt.token123 status=401"
    cleaned = redact_text(raw, environ={})
    assert "super.secret.jwt.token123" not in cleaned
    assert "https://api.example.com/v1/chat" in cleaned
    assert "status=401" in cleaned
    assert f"Authorization: Bearer {REDACTED}" in cleaned

    bearer_only = redact_text("Header was Bearer myBearerToken123456", environ={})
    assert "myBearerToken123456" not in bearer_only
    assert f"Bearer {REDACTED}" in bearer_only


def test_password_and_db_url_and_ps_table_redaction():
    env = {"NIKKI_FALLBACK_PASSPHRASE": "my-vault-passphrase-99"}
    raw = (
        "passphrase=my-vault-passphrase-99\n"
        "db=postgresql://nikki_user:SuperSecretDbPass!@localhost:5432/nikki\n"
        "password: inline_password_value\n"
        "NIKKI_LLM_API_KEY             FAKEVALUE_TABLE_SECRET\n"
        "NIKKI_FALLBACK_PASSPHRASE     my-vault-passphrase-99\n"
    )
    cleaned = redact_text(raw, environ=env)
    assert "my-vault-passphrase-99" not in cleaned
    assert "SuperSecretDbPass!" not in cleaned
    assert "inline_password_value" not in cleaned
    assert "FAKEVALUE_TABLE_SECRET" not in cleaned
    assert "postgresql://nikki_user:[REDACTED_SECRET]@localhost:5432/nikki" in cleaned
    assert "normal output stays untouched" == redact_text("normal output stays untouched", environ=env)


def test_nested_dict_list_and_tuple_redaction():
    env = {"CUSTOM_API_KEY": "secret-value-abcdef"}
    payload = {
        "api_key": "short",
        "empty_token": "",
        "nested": {
            "url": "https://user:dbpass123@db.internal/app",
            "headers": {"Authorization": "Bearer secret-bearer-9999"},
            "items": [
                "prefix secret-value-abcdef suffix",
                ("tuple-item", {"password": "pw", "safe": 42}),
            ],
        },
        "tuple_root": ("ok", "Bearer tok_abcdef123456"),
    }
    cleaned = redact_data(payload, environ=env)
    assert cleaned["api_key"] == REDACTED
    assert cleaned["empty_token"] == ""
    assert cleaned["nested"]["url"] == f"https://user:{REDACTED}@db.internal/app"
    assert cleaned["nested"]["headers"]["Authorization"] == f"Bearer {REDACTED}"
    assert isinstance(cleaned["nested"]["items"], list)
    assert cleaned["nested"]["items"][0] == f"prefix {REDACTED} suffix"
    assert isinstance(cleaned["nested"]["items"][1], tuple)
    assert cleaned["nested"]["items"][1][1] == {"password": REDACTED, "safe": 42}
    assert isinstance(cleaned["tuple_root"], tuple)
    assert cleaned["tuple_root"] == ("ok", f"Bearer {REDACTED}")


def test_exception_message_redaction():
    env = {"NIKKI_LLM_API_KEY": "secret-key-in-exception"}
    exc = RuntimeError("Connect failed using secret-key-in-exception and postgres://u:p4ssw0rd@host/db")
    formatted = redact_exception(exc, environ=env)
    assert "secret-key-in-exception" not in formatted
    assert "p4ssw0rd" not in formatted
    assert "RuntimeError:" in formatted
    assert redact_data(exc, environ=env) == f"Connect failed using {REDACTED} and postgres://u:{REDACTED}@host/db"


def test_is_secret_name_distinguishes_non_secrets():
    assert is_secret_name("NIKKI_LLM_API_KEY") is True
    assert is_secret_name("NIKKI_FALLBACK_PASSPHRASE") is True
    assert is_secret_name("GITHUB_TOKEN") is True
    assert is_secret_name("SSH_AUTH_SOCK") is False
    assert is_secret_name("PATH") is False
    assert is_secret_name("NIKKI_DATA_DIR") is False
    assert redact_values("x secret-abc123 y", environ={"MY_KEY": "secret-abc123"}) == f"x {REDACTED} y"


# ---------------------------------------------------------------------------
# 7-10. Child environment filtering, Windows vars, explicit allowlist, secrets
# ---------------------------------------------------------------------------

def test_child_env_preserves_windows_vars_and_excludes_secrets():
    fake_env = {
        "PATH": r"C:\Windows\System32;C:\Python311",
        "PATHEXT": ".COM;.EXE;.BAT;.CMD",
        "SYSTEMROOT": r"C:\Windows",
        "SYSTEMDRIVE": "C:",
        "WINDIR": r"C:\Windows",
        "COMSPEC": r"C:\Windows\System32\cmd.exe",
        "TEMP": r"C:\Temp",
        "TMP": r"C:\Temp",
        "USERPROFILE": r"C:\Users\nikki",
        "APPDATA": r"C:\Users\nikki\AppData\Roaming",
        "LOCALAPPDATA": r"C:\Users\nikki\AppData\Local",
        "PROCESSOR_ARCHITECTURE": "AMD64",
        "PYTHONUTF8": "1",
        "VIRTUAL_ENV": r"C:\nikki\.venv",
        "SSH_AUTH_SOCK": "/tmp/ssh-agent.sock",
        "NIKKI_DATA_DIR": r"C:\nikki\data",
        "NIKKI_LLM_API_KEY": "secret-nikki-key-1234",
        "NIKKI_FALLBACK_PASSPHRASE": "secret-vault-passphrase",
        "OPENAI_API_KEY": "sk-proj-secret-openai-123456",
        "AWS_SECRET_ACCESS_KEY": "aws-secret-value-1234",
        "GITHUB_TOKEN": "ghp_secret_github_token_1234",
        "DB_PASSWORD": "db-password-secret-1234",
        "LEAK_ALIAS_PATH": r"C:\path\secret-nikki-key-1234\bin",
        "RANDOM_UNRELATED_VAR": "should-not-leak",
    }

    default_env = child_env(environ=fake_env)
    for required_win in (
        "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC",
        "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
        "PROCESSOR_ARCHITECTURE", "PYTHONUTF8", "VIRTUAL_ENV", "SSH_AUTH_SOCK",
    ):
        assert default_env[required_win] == fake_env[required_win]

    for excluded in (
        "NIKKI_DATA_DIR", "NIKKI_LLM_API_KEY", "NIKKI_FALLBACK_PASSPHRASE",
        "OPENAI_API_KEY", "AWS_SECRET_ACCESS_KEY", "GITHUB_TOKEN", "DB_PASSWORD",
        "LEAK_ALIAS_PATH", "RANDOM_UNRELATED_VAR",
    ):
        assert excluded not in default_env

    nikki_env = child_env(nikki_settings=True, extra={"EXPLICIT_VAR": "allowed"}, environ=fake_env)
    assert nikki_env["NIKKI_DATA_DIR"] == r"C:\nikki\data"
    assert nikki_env["EXPLICIT_VAR"] == "allowed"
    assert "NIKKI_LLM_API_KEY" not in nikki_env
    assert "NIKKI_FALLBACK_PASSPHRASE" not in nikki_env
    assert "OPENAI_API_KEY" not in nikki_env


def test_subprocess_wrappers_strip_secrets_from_child_env(tmp_path, monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "super-secret-llm-key-1234")
    monkeypatch.setenv("NIKKI_FALLBACK_PASSPHRASE", "super-secret-passphrase-1234")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_super_secret_token_123456")
    monkeypatch.setenv("NIKKI_DATA_DIR", str(tmp_path / "data"))

    # shell_exec does not pass secrets and redacts stdout/stderr if echoed or raised
    proj = tmp_path / "proj"
    proj.mkdir()
    monkeypatch.setattr(files, "home", lambda: tmp_path)
    monkeypatch.setenv("NIKKI_PROJECTS_DIR", str(proj))
    py = f'"{sys.executable}"'
    res = shell.shell_exec(
        f'{py} -c "import os, json; print(json.dumps({{k: k in os.environ for k in (\'NIKKI_LLM_API_KEY\', \'NIKKI_FALLBACK_PASSPHRASE\', \'GITHUB_TOKEN\', \'SYSTEMROOT\', \'PATH\')}}))"',
        cwd=str(proj),
    )
    assert res["ok"] is True
    seen = json.loads(res["stdout"])
    assert seen["NIKKI_LLM_API_KEY"] is False
    assert seen["NIKKI_FALLBACK_PASSPHRASE"] is False
    assert seen["GITHUB_TOKEN"] is False
    assert seen["PATH"] is True

    # dev_tools_server.run_project_tests uses isolated child_env and redacts output
    captured_envs: list[dict] = []

    def fake_run(cmd, **kwargs):
        captured_envs.append(dict(kwargs.get("env") or {}))
        return SimpleNamespace(
            returncode=1,
            stdout="leak super-secret-llm-key-1234",
            stderr="Authorization: Bearer tok_secret_99999",
        )

    monkeypatch.setattr(dev_tools_server, "_get_project_root", lambda: proj)
    monkeypatch.setattr(dev_tools_server.subprocess, "run", fake_run)
    dt_res = json.loads(dev_tools_server.run_project_tests())
    assert captured_envs
    assert "NIKKI_LLM_API_KEY" not in captured_envs[0]
    assert "GITHUB_TOKEN" not in captured_envs[0]
    assert captured_envs[0]["CI"] == "true"
    assert "super-secret-llm-key-1234" not in dt_res["stdout"]
    assert "tok_secret_99999" not in dt_res["stderr"]

    # apps._run_package_command, docker_services.run_command, user_browser.node_ok, ollama_manager, projects, request_router
    seen_calls: list[dict] = []

    def record_run(*args, **kwargs):
        seen_calls.append(dict(kwargs.get("env") or {}))
        return SimpleNamespace(returncode=0, stdout="v22.0.0", stderr="")

    monkeypatch.setattr(apps.subprocess, "run", record_run)
    apps._run_package_command(["pip", "list"])
    monkeypatch.setattr(docker_services.subprocess, "run", record_run)
    docker_services.run_command(["docker", "info"], 5)
    monkeypatch.setattr(user_browser.subprocess, "run", record_run)
    monkeypatch.setattr(user_browser.shutil, "which", lambda _n: "node")
    user_browser.node_ok()
    monkeypatch.setattr(projects.subprocess, "run", record_run)
    monkeypatch.setattr(projects.shutil, "which", lambda _n: "git")
    projects._git(str(proj), "status")
    monkeypatch.setattr(request_router.subprocess, "run", record_run)
    monkeypatch.setattr(request_router.shutil, "which", lambda _n: "nvidia-smi")
    request_router.gpu_free_mb()

    assert len(seen_calls) == 5
    for env_dict in seen_calls:
        assert "NIKKI_LLM_API_KEY" not in env_dict
        assert "NIKKI_FALLBACK_PASSPHRASE" not in env_dict
        assert "GITHUB_TOKEN" not in env_dict

    ollama_env = ollama_manager.server_env()
    assert "NIKKI_LLM_API_KEY" not in ollama_env
    assert "GITHUB_TOKEN" not in ollama_env
    assert ollama_env["OLLAMA_NUM_PARALLEL"] == "1"

    # local_brain.start allows non-secret NIKKI_* settings but strips NIKKI_LLM_API_KEY
    popen_envs: list[dict] = []
    monkeypatch.setenv("NIKKI_LLM_BACKEND", "local")
    monkeypatch.setattr(local_brain, "_healthy", lambda: False)
    monkeypatch.setattr(local_brain, "_missing_requirement", lambda: "")
    monkeypatch.setattr(local_brain, "_ensure_watcher", lambda: None)
    monkeypatch.setattr(local_brain, "LOG_FILE", tmp_path / "lb.log")
    monkeypatch.setattr(local_brain, "_process", None)
    monkeypatch.setattr(
        local_brain.subprocess,
        "Popen",
        lambda *a, **kw: popen_envs.append(dict(kw.get("env") or {}))
        or SimpleNamespace(poll=lambda: None, terminate=lambda: None, wait=lambda timeout=None: 0, kill=lambda: None),
    )
    local_brain.start()
    local_brain.stop()
    assert popen_envs
    assert popen_envs[0]["NIKKI_DATA_DIR"] == str(tmp_path / "data")
    assert "NIKKI_LLM_API_KEY" not in popen_envs[0]
    assert "GITHUB_TOKEN" not in popen_envs[0]


# ---------------------------------------------------------------------------
# 11. MCP child-process startup compatibility and env filtering
# ---------------------------------------------------------------------------

def test_mcp_connection_manager_filters_secrets_and_keeps_compatible_startup(tmp_path, monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "mcp-secret-llm-key-123")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-mcp-secret-openai-123")
    monkeypatch.setenv("NIKKI_COMMS_ENABLED", "false")

    seen_params: list = []

    class _FakeSession:
        def __init__(self, *_a):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def initialize(self):
            return None

        async def list_tools(self):
            return SimpleNamespace(tools=[])

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _fake_stdio(params):
        seen_params.append(params)
        yield (None, None)

    from nikki.core.mcp import connection_manager as cm

    monkeypatch.setattr(cm, "stdio_client", _fake_stdio)
    monkeypatch.setattr(cm, "ClientSession", _FakeSession)

    # Internal Nikki server keeps non-secret NIKKI_* settings, drops secrets
    internal_cfg = MCPServerConfig(
        name="windows_automation",
        command=sys.executable,
        args=["-m", "nikki.core.mcp.servers.windows_automation_server"],
    )
    mgr_int = ConnectionManager(internal_cfg)
    asyncio.run(mgr_int.connect())
    int_env = seen_params[-1].env
    assert int_env["NIKKI_COMMS_ENABLED"] == "false"
    assert "NIKKI_LLM_API_KEY" not in int_env
    assert "OPENAI_API_KEY" not in int_env
    assert "PYTHONPATH" in int_env
    assert int_env["PYTHONUNBUFFERED"] == "1"

    # External server drops NIKKI_* settings and ambient secrets, keeps explicit config.env
    cfg_file = tmp_path / "mcp_servers.json"
    cfg_file.write_text(
        json.dumps({"mcpServers": {"ext": {"command": "node", "args": ["srv.js"], "env": {"EXT_MODE": "safe"}}}}),
        encoding="utf-8",
    )
    ext_cfg = load_external_server_configs(cfg_file)["ext"]
    mgr_ext = ConnectionManager(ext_cfg)
    asyncio.run(mgr_ext.connect())
    ext_env = seen_params[-1].env
    assert ext_env["EXT_MODE"] == "safe"
    assert "NIKKI_COMMS_ENABLED" not in ext_env
    assert "NIKKI_LLM_API_KEY" not in ext_env
    assert "OPENAI_API_KEY" not in ext_env


def test_mcp_real_stdio_server_starts_without_secrets(monkeypatch):
    """Verify a real Python MCP stdio server starts cleanly with filtered child_env."""
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "real-mcp-secret-key-9876")
    monkeypatch.setenv("NIKKI_FALLBACK_PASSPHRASE", "real-mcp-passphrase-9876")

    cfg = MCPServerConfig(
        name="dev_tools_probe",
        command=sys.executable,
        args=["-m", "nikki.core.mcp.servers.dev_tools_server"],
        startup_timeout_s=20.0,
    )

    async def _run():
        mgr = ConnectionManager(cfg)
        try:
            tools = await mgr.list_tools()
            assert any(t.name == "get_git_status" for t in tools)
        finally:
            await mgr.disconnect()

    asyncio.run(_run())


def test_mcp_output_sanitizer_scrubs_env_secrets_even_without_key_value_shape(monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "FAKEVALUE_PS_TABLE_123")
    monkeypatch.setenv("NIKKI_FALLBACK_PASSPHRASE", "FAKEPASS_PS_TABLE_123")
    raw = "Name  Value\nNIKKI_LLM_API_KEY  FAKEVALUE_PS_TABLE_123\nNIKKI_FALLBACK_PASSPHRASE  FAKEPASS_PS_TABLE_123\n"
    sanitized = OutputSanitizer.sanitize("shell_probe", raw)
    assert "FAKEVALUE_PS_TABLE_123" not in sanitized
    assert "FAKEPASS_PS_TABLE_123" not in sanitized
    assert REDACTED in sanitized


# ---------------------------------------------------------------------------
# 12. Browser automation process compatibility
# ---------------------------------------------------------------------------

def test_browser_automation_uses_secret_free_env_and_keeps_pw_vars(tmp_path, monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "browser-secret-key-1234")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_browser_secret_123456")

    driver_env = browser_install._driver_env()
    assert "NIKKI_LLM_API_KEY" not in driver_env
    assert "GITHUB_TOKEN" not in driver_env
    assert "PATH" in driver_env or "Path" in driver_env
    assert "PW_LANG_NAME" in driver_env

    # AgentBrowser._open passes filtered env to launch_persistent_context
    captured_opts: list[dict] = []

    class _FakePW:
        class chromium:
            executable_path = None

            @staticmethod
            async def launch_persistent_context(**opts):
                captured_opts.append(opts)
                return "fake-ctx"

    ab = browser_session.AgentBrowser(profile_dir=tmp_path / "p", downloads=tmp_path / "d", channel="msedge")
    ab._pw = _FakePW()
    ctx = asyncio.run(ab._open({"user_data_dir": str(tmp_path / "p")}, "msedge"))
    assert ctx == "fake-ctx"
    assert "NIKKI_LLM_API_KEY" not in captured_opts[0]["env"]
    assert "GITHUB_TOKEN" not in captured_opts[0]["env"]

    # automation.browser._launch also passes filtered env to launch_persistent_context
    sync_opts: list[dict] = []

    class _FakeSyncPW:
        class chromium:
            executable_path = None

            @staticmethod
            def launch_persistent_context(**opts):
                sync_opts.append(opts)
                return "sync-ctx"

    monkeypatch.setattr(automation_browser, "profile_dir", lambda _ch: tmp_path / "bp")
    assert automation_browser._launch(_FakeSyncPW(), "msedge") == "sync-ctx"
    assert "NIKKI_LLM_API_KEY" not in sync_opts[0]["env"]
    assert "GITHUB_TOKEN" not in sync_opts[0]["env"]


# ---------------------------------------------------------------------------
# 13. No secret leakage through failure logs, audit, crash reports, or errors
# ---------------------------------------------------------------------------

def test_no_secret_leakage_across_logs_audit_crash_and_tool_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("NIKKI_LLM_API_KEY", "leak-probe-llm-key-9999")
    monkeypatch.setenv("NIKKI_FALLBACK_PASSPHRASE", "leak-probe-passphrase-99")

    # debug_log
    debug_log.recent.clear()
    debug_log.log(
        "agent",
        action="failed",
        error="Bearer tok_leak_12345678 and leak-probe-llm-key-9999",
        nested={"api_key": "inline-secret-999"},
    )
    entry = debug_log.recent[-1]
    assert "leak-probe-llm-key-9999" not in entry["error"]
    assert "tok_leak_12345678" not in entry["error"]
    assert entry["nested"]["api_key"] == REDACTED
    debug_log.recent.clear()

    # app_log
    log_path = tmp_path / "nikki.log"
    nikki_logger = logging.getLogger("nikki")
    for h in list(nikki_logger.handlers):
        if getattr(h, "_nikki_app_log", False):
            h.close()
            nikki_logger.removeHandler(h)
    try:
        app_log.setup(log_path)
        app_log.get("test").error("failed with %s and %s", "leak-probe-llm-key-9999", "postgres://u:secretpw@db/x")
        for h in nikki_logger.handlers:
            h.flush()
        log_text = log_path.read_text(encoding="utf-8")
        assert "leak-probe-llm-key-9999" not in log_text
        assert "secretpw" not in log_text
        assert REDACTED in log_text
    finally:
        for h in list(nikki_logger.handlers):
            if getattr(h, "_nikki_app_log", False):
                h.close()
                nikki_logger.removeHandler(h)

    # audit.AuditLog + agent.store.AgentStore
    db = Database(tmp_path / "audit.db")
    monkeypatch.setattr(audit, "shared", lambda: db)
    alog = audit.AuditLog(db=db, key=b"k" * 32)
    alog.record(
        "tool",
        "shell_exec",
        args={"cmd": "curl https://u:pw123456@host", "api_key": "raw-api-key"},
        outcome="error",
        detail="leak-probe-passphrase-99",
    )
    row = alog.recent(1)[0]
    assert "pw123456" not in row["args"]
    assert "raw-api-key" not in row["args"]
    assert "leak-probe-passphrase-99" not in row["detail"]

    st = agent_store.AgentStore(database=db, key=b"k" * 32)
    tid = st.create_task("run test", "coding")
    eid = st.add_event(tid, "windows", "shell_exec", {"command": "echo ok"}, "system")
    st.finish_event(eid, "failed", result_summary="leak-probe-llm-key-9999", error="Bearer secret_tok_888888")
    ev = st.events(tid)[0]
    assert "leak-probe-llm-key-9999" not in ev["result_summary"]
    assert "secret_tok_888888" not in ev["error_message"]

    # crash_reporter
    sanitized_crash = crash_reporter.sanitize_text("RuntimeError: leak-probe-llm-key-9999 failed")
    assert "leak-probe-llm-key-9999" not in sanitized_crash

    # ToolExecutor exception path + MCPClient.call_tool_sync exception path + AgentServerLink.call exception path
    class _ExplodingConn:
        async def call_tool(self, _tool, _args):
            raise RuntimeError("boom leak-probe-llm-key-9999 Authorization: Bearer secret_bearer_777777")

    executor = ToolExecutor(_ExplodingConn())
    exec_err = asyncio.run(executor.execute("detailed_system_summary", {}))
    assert "leak-probe-llm-key-9999" not in exec_err
    assert "secret_bearer_777777" not in exec_err
    assert REDACTED in exec_err

    client = MCPClient()
    monkeypatch.setattr(client, "_ensure_bg_loop", lambda: SimpleNamespace())

    class _BoomFuture:
        def result(self, timeout=None):
            raise RuntimeError("sync boom leak-probe-passphrase-99")

    def _close_and_boom(coro, *_a, **_k):
        coro.close()
        return _BoomFuture()

    monkeypatch.setattr("nikki.core.mcp.client.asyncio.run_coroutine_threadsafe", _close_and_boom)
    sync_err = client.call_tool_sync("detailed_system_summary", {})
    assert "leak-probe-passphrase-99" not in sync_err
    assert REDACTED in sync_err

    link = mcp_link.AgentServerLink(MCPServerConfig(name="ab", command="python"))
    monkeypatch.setattr(link, "_ensure_loop", lambda: SimpleNamespace())
    monkeypatch.setattr("nikki.agent.mcp_link.asyncio.run_coroutine_threadsafe", _close_and_boom)
    link_res = link.call("browser_snapshot")
    assert link_res["ok"] is False
    assert "leak-probe-passphrase-99" not in link_res["for_model"]
    assert REDACTED in link_res["for_model"]
