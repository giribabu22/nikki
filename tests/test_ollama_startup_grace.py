"""Tests for quiet Ollama connection-refused logging during startup grace (Issue 6.3)."""
from __future__ import annotations

import logging
import time

import requests

from nikki.ai import ollama_client, request_router
from nikki.core import app_log


def test_transient_conn_errors_quiet_during_startup_grace(monkeypatch, caplog):
    reported = []
    monkeypatch.setattr(app_log, "report_error", lambda where, exc, **kw: reported.append((where, exc)))
    monkeypatch.setattr(ollama_client, "_ready_seen", False)
    monkeypatch.setattr(ollama_client, "_startup_deadline", time.monotonic() + 60.0)

    conn_err = requests.exceptions.ConnectionError("[WinError 10061] No connection could be made")
    timeout_err = requests.exceptions.ConnectTimeout("connect timed out")

    with caplog.at_level(logging.INFO, logger="nikki.ollama"):
        ollama_client.report_conn_issue("ai.ollama_client:29", conn_err)
        ollama_client.report_conn_issue("ai.request_router:352", timeout_err)

    assert reported == []
    assert any("not ready during startup" in rec.message for rec in caplog.records)
    assert all(rec.levelno == logging.INFO for rec in caplog.records)


def test_conn_errors_reported_after_grace_expires_or_after_ready(monkeypatch):
    reported = []
    monkeypatch.setattr(app_log, "report_error", lambda where, exc, **kw: reported.append((where, exc)))

    conn_err = requests.exceptions.ConnectionError("connection refused")
    monkeypatch.setattr(ollama_client, "_ready_seen", False)
    monkeypatch.setattr(ollama_client, "_startup_deadline", time.monotonic() - 1.0)
    ollama_client.report_conn_issue("ai.ollama_client:35", conn_err)
    assert len(reported) == 1

    monkeypatch.setattr(ollama_client, "_startup_deadline", time.monotonic() + 60.0)
    ollama_client.mark_ready()
    ollama_client.report_conn_issue("ai.ollama_client:65", conn_err)
    assert len(reported) == 2


def test_non_connection_error_reported_even_during_grace(monkeypatch):
    reported = []
    monkeypatch.setattr(app_log, "report_error", lambda where, exc, **kw: reported.append((where, exc)))
    monkeypatch.setattr(ollama_client, "_ready_seen", False)
    monkeypatch.setattr(ollama_client, "_startup_deadline", time.monotonic() + 60.0)

    ollama_client.report_conn_issue("ai.ollama_client:65", ValueError("bad json"))
    assert len(reported) == 1


def test_loaded_models_marks_ready_and_uses_quiet_startup_helper(monkeypatch):
    reported = []
    monkeypatch.setattr(app_log, "report_error", lambda where, exc, **kw: reported.append((where, exc)))
    monkeypatch.setattr(ollama_client, "_ready_seen", False)
    monkeypatch.setattr(ollama_client, "_startup_deadline", time.monotonic() + 60.0)

    def _refuse(*_a, **_kw):
        raise requests.exceptions.ConnectionError("[WinError 10061] refused")

    monkeypatch.setattr(request_router.requests, "get", _refuse)
    assert request_router.loaded_models() == []
    assert reported == []
    assert ollama_client._ready_seen is False

    class _Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"models": [{"name": "qwen2.5:3b"}]}

    monkeypatch.setattr(request_router.requests, "get", lambda *_a, **_kw: _Resp())
    assert request_router.loaded_models() == ["qwen2.5:3b"]
    assert ollama_client._ready_seen is True
