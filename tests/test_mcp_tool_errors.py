from __future__ import annotations

import asyncio
import types

import pytest

from nikki.core.mcp import client


class _Session:
    def __init__(self, is_error: bool):
        self.is_error = is_error
        self.calls = 0

    async def call_tool(self, name, arguments):
        self.calls += 1
        return types.SimpleNamespace(isError=self.is_error,
                                     content=[types.SimpleNamespace(text="'notepad.exe' is an app, not a file.")])


def _conn(session):
    conn = object.__new__(client.RemoteConnectionManager)

    async def connect():
        return session

    conn.connect = connect
    conn._record_success = lambda: None
    conn._record_failure = lambda: pytest.fail("a tool's own error is not a connection failure")
    return conn


def test_a_tool_that_reports_an_error_raises_instead_of_returning_success():
    session = _Session(is_error=True)
    with pytest.raises(client.ToolCallFailed, match="is an app"):
        asyncio.run(_conn(session)._call_tool("open_editor_file", {"file_path": "notepad.exe"}))
    assert session.calls == 1


def test_a_normal_result_is_returned_as_text():
    session = _Session(is_error=False)
    assert asyncio.run(_conn(session)._call_tool("x", {})) == "'notepad.exe' is an app, not a file."
