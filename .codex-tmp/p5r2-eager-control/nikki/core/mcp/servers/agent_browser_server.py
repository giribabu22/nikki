"""MCP server for the agent's own browser (nikki/agent/browser_session.py).

Started only when an agent task needs it, by nikki/agent/mcp_link.py,
never by the conversational MCPClient. Every tool returns one JSON
object: {"ok", "for_model", "error"?, ...data}. "for_model" is the only
part a model ever sees; the rest is for the task runner, policy and
verifier. No tool takes JavaScript or a selector from the caller."""
from __future__ import annotations

import json
from typing import Any, Awaitable, Callable

from mcp.server.mcpserver import MCPServer

from nikki.agent.browser_session import AgentBrowser, AgentError, BrowserGone

server = MCPServer("nikki-agent-browser")
_browser = AgentBrowser()


def _out(ok: bool, for_model: str = "", error: str = "", **data: Any) -> str:
    payload: dict[str, Any] = {"ok": ok, "for_model": for_model}
    if error:
        payload["error"] = error
    payload.update(data)
    return json.dumps(payload, ensure_ascii=False, default=str)


def _describe(where: dict) -> str:
    title = where.get("title") or "(no title)"
    return f"{title} — {where.get('url', '')}"


async def _call(fn: Callable[[], Awaitable[dict]], describe: Callable[[dict], str] = _describe) -> str:
    try:
        data = await fn()
    except BrowserGone as exc:
        await _browser.close()
        return _out(False, exc.message, error=exc.code)
    except AgentError as exc:
        return _out(False, exc.message, error=exc.code)
    except Exception as exc:
        if not _browser.started:
            await _browser.close()
            return _out(False, "The browser window was closed.", error="browser_gone")
        return _out(False, f"That didn't work ({type(exc).__name__}).", error="failed")
    notes = _browser.take_notes()
    text = describe(data)
    if notes:
        text = f"{text}\n" + "\n".join(notes)
    extra = {k: v for k, v in data.items() if k not in ("ok", "for_model", "error")}
    return _out(True, text, **extra)


@server.tool()
async def browser_open(url: str) -> str:
    """Open a public http(s) page in the agent browser's current tab."""
    return await _call(lambda: _browser.open(url))


@server.tool()
async def browser_back() -> str:
    """Go back one page in the current tab."""
    return await _call(_browser.back)


@server.tool()
async def browser_tabs(action: str = "list", index: int = -1, url: str = "") -> str:
    """List tabs, or switch/close tab `index`, or open a new tab (optionally at `url`)."""
    act = (action or "list").strip().lower()
    if act == "switch":
        return await _call(lambda: _browser.tab_switch(index))
    if act == "close":
        return await _call(lambda: _browser.tab_close(index))
    if act == "new":
        return await _call(lambda: _browser.tab_new(url))

    async def listing() -> dict:
        return {"tabs": await _browser.tabs()}

    def describe(data: dict) -> str:
        return "\n".join(
            f"[{t['index']}]{'*' if t['active'] else ''} {t['title'] or '(no title)'} — {t['url']}" for t in data["tabs"]
        )

    return await _call(listing, describe)


@server.tool()
async def browser_snapshot(max_items: int = 60) -> str:
    """The page's visible buttons, links and fields as refs (e1, e2, ...), capped in size."""
    return await _call(lambda: _browser.snapshot(max_items), lambda d: d["text"])


@server.tool()
async def browser_read(max_chars: int = 3000) -> str:
    """The page's main readable text."""
    def describe(d: dict) -> str:
        more = "\n[more text not shown]" if d.get("truncated") else ""
        hidden = "\n[I left out text the page hides from people.]" if int(d.get("hidden") or 0) > 40 else ""
        return f"{_describe(d)}\n{d.get('text', '')}{more}{hidden}"

    return await _call(lambda: _browser.read(max_chars), describe)


@server.tool()
async def browser_screenshot(full_page: bool = False, annotate: bool = False) -> str:
    """Capture an in-memory JPEG screenshot of the current page (optionally with Set-of-Mark boxes)."""
    call = (
        (lambda: _browser.screenshot(full_page=full_page, annotate=True))
        if annotate
        else (lambda: _browser.screenshot(full_page=full_page))
    )
    return await _call(
        call,
        lambda d: d.get("for_model") or f"Captured screenshot of {_describe(d)}.",
    )


@server.tool()
async def browser_search(query: str) -> str:
    """Search the web in the agent browser and list the top results."""
    def describe(d: dict) -> str:
        if not d["results"]:
            return f"No results found for '{d['query']}'."
        return "\n".join(f"[{r['i']}] {r['title']} — {r['url']}" for r in d["results"])

    return await _call(lambda: _browser.search(query), describe)


@server.tool()
async def browser_inspect(ref: str) -> str:
    """What element `ref` is right now (for policy and approvals)."""
    return await _call(lambda: _browser.inspect(ref), lambda d: f"{d.get('ref')}: {d.get('name')}")


def _changed(d: dict) -> str:
    return f"{_describe(d)}\n" + ("The page changed." if d.get("changed") else "Nothing visible changed.")


@server.tool()
async def browser_click(ref: str, allow_submit: bool = False) -> str:
    """Click element `ref` from the last snapshot. Only Nikki's task runner sets `allow_submit`, for a click the user approved."""
    return await _call(lambda: _browser.click(ref, allow_submit), _changed)


@server.tool()
async def browser_click_at(
    x: int, y: int, button: str = "left", clicks: int = 1, allow_submit: bool = False
) -> str:
    """Click at viewport `(x, y)` coordinates when no DOM ref exists (e.g. canvas or cross-origin iframe)."""
    return await _call(
        lambda: _browser.click_at(x, y, button=button, clicks=clicks, allow_submit=allow_submit),
        _changed,
    )


@server.tool()
async def browser_double_click(ref: str, allow_submit: bool = False) -> str:
    """Double-click element `ref` from the last snapshot."""
    return await _call(lambda: _browser.double_click(ref, allow_submit), _changed)


@server.tool()
async def browser_right_click(ref: str, allow_submit: bool = False) -> str:
    """Right-click element `ref` from the last snapshot."""
    return await _call(lambda: _browser.right_click(ref, allow_submit), _changed)


@server.tool()
async def browser_drag(x1: int, y1: int, x2: int, y2: int) -> str:
    """Drag the pointer from `(x1, y1)` to `(x2, y2)` in viewport coordinates."""
    return await _call(lambda: _browser.drag(x1, y1, x2, y2), _changed)


@server.tool()
async def browser_fill(ref: str, text: str) -> str:
    """Type `text` into field `ref`, replacing what's there. Refuses password, card and code fields."""
    def describe(d: dict) -> str:
        if d.get("verified"):
            return f"Filled '{d['field']}'."
        return f"Typed into '{d['field']}', but the field shows something different."

    return await _call(lambda: _browser.fill(ref, text), describe)


@server.tool()
async def browser_select(ref: str, option: str) -> str:
    """Choose `option` (its visible label or value) in drop-down `ref`."""
    return await _call(lambda: _browser.select(ref, option), lambda d: f"'{d['field']}' is now '{d['selected']}'.")


@server.tool()
async def browser_press(key: str, ref: str = "", allow_submit: bool = False) -> str:
    """Press a key or safe modifier combo (e.g. Enter, Tab, Control+Enter, Shift+Tab), in field `ref` if given."""
    return await _call(lambda: _browser.press(key, ref, allow_submit), _changed)


@server.tool()
async def browser_scroll(direction: str = "down", amount: int = 500, ref: str = "") -> str:
    """Scroll the page (or scrollable element `ref`) down, up, top or bottom."""
    def describe(d: dict) -> str:
        tail = " (at bottom)" if d.get("at_bottom") else ""
        return f"{_describe(d)}\nScrolled {d.get('direction', 'down')}{tail}."

    return await _call(lambda: _browser.scroll(direction, amount, ref), describe)


@server.tool()
async def browser_hover(ref: str) -> str:
    """Move the pointer over element `ref` from the last snapshot."""
    return await _call(lambda: _browser.hover(ref), _changed)


@server.tool()
async def browser_wait(selector: str = "", text: str = "", timeout_ms: int = 5000) -> str:
    """Wait until a selector or text becomes visible on the page, or the page finishes settling."""
    return await _call(
        lambda: _browser.wait_for(selector, text, timeout_ms),
        lambda d: f"{_describe(d)}\nReady ({d.get('waited_for', 'page')}).",
    )


@server.tool()
async def browser_download(ref: str) -> str:
    """Click `ref` to download a file into the NikkiDownloads folder. Programs and scripts are refused."""
    return await _call(lambda: _browser.download(ref), lambda d: f"Downloaded {d['file']} ({d['size']} bytes).")


@server.tool()
async def browser_upload(ref: str, path: str) -> str:
    """Attach the file at `path` (NikkiDownloads, Documents or Desktop only) to file picker `ref`."""
    return await _call(lambda: _browser.upload(ref, path), lambda d: f"Attached {d['file']}.")


@server.tool()
async def browser_status() -> str:
    """Whether the browser is open, and its current page."""
    async def status() -> dict:
        return await _browser.status()

    def describe(data: dict) -> str:
        return _describe(data) if data.get("alive") else "The browser isn't open."

    return await _call(status, describe)


@server.tool()
async def browser_save_state() -> str:
    """Persist browser login cookies/storage state when isolated storage state is enabled."""
    async def save() -> dict:
        saved = await _browser.save_storage_state()
        return {"saved": saved}

    return await _call(save, lambda d: "Saved browser session state." if d.get("saved") else "Session state unchanged.")


@server.tool()
async def browser_close() -> str:
    """Close the agent browser window."""
    async def close() -> dict:
        await _browser.close()
        return {"closed": True}

    return await _call(close, lambda _d: "Closed the browser.")


if __name__ == "__main__":
    server.run("stdio")
