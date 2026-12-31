"""Safe Browser & Web Inspection MCP Server for Nikki.

Provides desktop browser tab discovery, SSRF-safe public
webpage reading (title + clean text summary), and validated URL launching.
"""
from __future__ import annotations

import socket  # kept for test monkeypatching if needed
import urllib.parse
import webbrowser

import requests
from bs4 import BeautifulSoup
from mcp.server.mcpserver import MCPServer

from nikki.core import permissions as os_permissions
from nikki.core.mcp.security.permission_manager import PermissionManager

server = MCPServer("nikki-browser-automation")

_MAX_REDIRECTS = 3
_REQUEST_TIMEOUT_S = 8.0
_MAX_HTML_BYTES = 250_000


def _check_resolved_host(url: str) -> tuple[bool, str]:
    """Validate URL scheme/host and reject private/loopback DNS resolutions."""
    ok, reason = PermissionManager.validate_http_url(url)
    if not ok:
        return False, reason
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").strip().lower()
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return True, ""
    for info in infos:
        addr = info[4][0]
        if os_permissions._is_unsafe_ip(addr):
            return False, f"Refusing private/internal destination address for '{host}'."
    return True, ""


@server.tool()
def get_open_browser_tabs() -> str:
    """List currently open browser tabs (Edge, Chrome, Firefox, Brave) on the desktop."""
    if not os_permissions.is_granted("browser_tabs"):
        return "Blocked: browser_tabs permission is disabled in Nikki permissions."
    try:
        from nikki.agent.window_guard import classify_window
        from nikki.perception.screen_inspector import inspect_screen

        info = inspect_screen()
        tabs = list(dict.fromkeys([t.strip() for t in (info.browser_tabs or []) if t and t.strip()]))
        if not tabs and info.active_process in ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"):
            tabs = list(dict.fromkeys([t.strip() for t in (info.active_tabs or []) if t and t.strip()]))
            if not tabs and info.active_title and not classify_window(info.active_window, block_private=True).blocked:
                tabs = [info.active_title]
        if not tabs:
            return "No open browser tabs could be detected right now."
        lines = [f"Found {len(tabs)} open browser tab(s):"]
        for t in tabs[:15]:
            lines.append(f"- {t}")
        return "\n".join(lines)
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.browser_mcp_server:65", exc)
        return f"Could not inspect open browser tabs: {exc}"


@server.tool()
def fetch_webpage_summary(url: str, max_chars: int = 2500) -> str:
    """Fetch a public HTTP/HTTPS webpage and return its title and readable text summary."""
    if not os_permissions.is_granted("browser_tabs"):
        return "Blocked URL: browser_tabs permission is disabled in Nikki permissions."
    if not os_permissions.lookup_allowed():
        return "Blocked URL: enable 'Look things up online' in Nikki Hub Settings."
    target = (url or "").strip()
    ok, reason = _check_resolved_host(target)
    if not ok:
        return f"Blocked URL: {reason}"

    cap = max(300, min(int(max_chars or 2500), 8000))
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Nikki/4.0"}
    current = target
    resp = None
    try:
        for _ in range(_MAX_REDIRECTS + 1):
            if not os_permissions.lookup_allowed():
                return "Blocked URL: enable 'Look things up online' in Nikki Hub Settings."
            resp = requests.get(
                current,
                headers=headers,
                timeout=_REQUEST_TIMEOUT_S,
                allow_redirects=False,
            )
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = (resp.headers.get("Location") or "").strip()
                if not loc:
                    break
                nxt = urllib.parse.urljoin(current, loc)
                ok_r, reason_r = _check_resolved_host(nxt)
                if not ok_r:
                    return f"Blocked redirect target: {reason_r}"
                current = nxt
                continue
            break

        if resp is None:
            return "Could not fetch webpage."
        if resp.status_code >= 400:
            return f"Webpage returned HTTP {resp.status_code}."

        raw_html = (resp.text or "")[:_MAX_HTML_BYTES]
        soup = BeautifulSoup(raw_html, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg", "header", "footer", "nav"]):
            tag.decompose()
        title = soup.title.string.strip() if soup.title and soup.title.string else current
        text = " ".join(soup.get_text(" ", strip=True).split())
        if not text:
            return f"Title: {title}\n(No readable article text found on page.)"
        if len(text) > cap:
            text = text[:cap].rstrip() + "..."
        return f"Title: {title}\nURL: {current}\nSummary: {text}"
    except requests.Timeout:
        return f"Timed out trying to read '{target}'."
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.browser_mcp_server:125", exc)
        return f"Could not read webpage '{target}': {exc}"


@server.tool()
def open_url_in_browser(url: str) -> str:
    """Open a validated public HTTP/HTTPS URL in the user's default desktop browser."""
    if not os_permissions.is_granted("browser_tabs"):
        return "Refused unsafe URL: browser_tabs permission is disabled in Nikki permissions."
    target = (url or "").strip()
    ok, reason = PermissionManager.validate_http_url(target)
    if not ok:
        return f"Refused unsafe URL: {reason}"
    try:
        opened = webbrowser.open(target)
        return f"Opened {target} in your browser." if opened else f"Requested browser open for {target}."
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.browser_mcp_server:141", exc)
        return f"Could not open '{target}' in browser: {exc}"


if __name__ == "__main__":
    server.run("stdio")
