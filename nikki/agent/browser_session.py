"""The agent's own browser: one visible window of the OS default browser
(Edge when the default can't be driven, or Playwright's Chromium) with its
own profile, driven through Playwright's async API inside the
agent_browser MCP server process.

It never shares a profile with the music/Meet browser in
nikki/automation/browser.py: Chromium locks a profile to one process."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import math
import os
import re
import secrets
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Optional

from nikki.agent import net_guard, page_scripts
from nikki.core.lifecycle import State, lifecycle
from nikki.agent.danger import danger_reasons
from nikki.agent.egress_proxy import EgressProxy
from nikki.core import default_browser
from nikki.core.child_env import child_env

log = logging.getLogger(__name__)

_BUNDLED = ("chromium", "bundled", "playwright")
_NAV_TIMEOUT_MS = 20_000
_DEFAULT_SEARCH_URL = "https://html.duckduckgo.com/html/?q={q}"
_FALLBACK_SEARCH_URLS = (
    "https://www.bing.com/search?q={q}",
    "https://search.brave.com/search?q={q}",
)
_ENGINE_FAMILIES = {
    "duckduckgo.com": ("duckduckgo.com",),
    "bing.com": ("bing.com", "microsoft.com", "msn.com"),
    "brave.com": ("brave.com", "brave.app"),
}
DEFAULT_ISOLATED_WS = "ws://127.0.0.1:3100/"
_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
ISOLATED_DOWN = (
    "My isolated browser isn't running. Start it in Hub, Tasks, Docker services "
    "(or 'docker compose -f infrastructure/docker/docker-compose.yml up -d nikki-browser'), "
    "or switch back to the browser on this PC in Hub, Tasks."
)
_VERSIONS = re.compile(r"server version:\s*v?([\d.]+).*?client version:\s*v?([\d.]+)", re.IGNORECASE | re.DOTALL)


def isolated_connect_error(exc: BaseException) -> AgentError:
    text = str(exc)
    if "version mismatch" not in text.lower() and "428" not in text:
        return AgentError("isolated_browser_down", ISOLATED_DOWN)
    found = _VERSIONS.search(text)
    server, client = found.groups() if found else ("another version", "this version")
    return AgentError(
        "isolated_browser_version",
        f"My isolated browser runs Playwright {server}, but I have {client}. Update me with "
        "'pip install -r requirements.txt' and restart, or use the image tag that matches in "
        "infrastructure/docker/docker-compose.yml.",
    )
SNAPSHOT_CHAR_CAP = 4800
_MAX_RESULTS = 8
_ACTION_TIMEOUT_MS = 8_000
_SUBMIT_WINDOW_MS = 8_000
_DOWNLOAD_TIMEOUT_MS = 60_000
_MAX_FILL_CHARS = 4000
_MAX_UPLOAD_BYTES = 50 * 1024 * 1024
_MAX_SCREENSHOT_BYTES = 1_500_000
_UNSET = object()
BASE_ALLOWED_KEYS = frozenset({
    "Enter", "Tab", "Escape", "ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight",
    "PageDown", "PageUp", "Space", "Home", "End", "Backspace", "Delete",
})
ALLOWED_MODIFIERS = frozenset({"Control", "Shift", "Alt"})
ALLOWED_KEY_COMBOS = frozenset({
    "Shift+Tab", "Shift+Enter",
    "Shift+ArrowDown", "Shift+ArrowUp", "Shift+ArrowLeft", "Shift+ArrowRight", "Shift+Home", "Shift+End",
    "Control+Enter", "Control+a", "Control+c", "Control+v", "Control+x", "Control+z", "Control+y",
    "Control+ArrowLeft", "Control+ArrowRight", "Control+Home", "Control+End",
    "Control+Backspace", "Control+Delete",
    "Control+Shift+z", "Control+Shift+ArrowLeft", "Control+Shift+ArrowRight",
    "Control+Shift+Home", "Control+Shift+End",
    "Alt+ArrowLeft", "Alt+ArrowRight",
})
ALLOWED_KEYS = BASE_ALLOWED_KEYS | ALLOWED_KEY_COMBOS


def is_allowed_key(key: str) -> bool:
    k = str(key or "").strip()
    if not k:
        return False
    if "+" not in k:
        return k in BASE_ALLOWED_KEYS
    parts = k.split("+")
    mods, target = parts[:-1], parts[-1]
    if not mods or not target or len(set(mods)) != len(mods):
        return False
    if any(m not in ALLOWED_MODIFIERS for m in mods):
        return False
    return k in ALLOWED_KEY_COMBOS
EXECUTABLE_EXTS = frozenset({
    ".exe", ".msi", ".msix", ".appx", ".bat", ".cmd", ".com", ".scr", ".ps1", ".psm1", ".vbs", ".vbe",
    ".js", ".jse", ".wsf", ".wsh", ".hta", ".jar", ".dll", ".lnk", ".reg", ".cpl", ".msc", ".pif", ".sys",
})
_SECRET_FILE_RE = re.compile(
    r"(^\.env|id_rsa|id_ed25519|\.pem$|\.key$|\.pfx$|\.p12$|\.kdbx$|secrets?\.json$|credentials|\.ssh|wallet)",
    re.IGNORECASE,
)
_BAD_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = frozenset({"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))})


class AgentError(RuntimeError):
    """A refusal or failure the model should hear about, with a stable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class BrowserGone(AgentError):
    def __init__(self, message: str = "The browser window was closed.") -> None:
        super().__init__("browser_gone", message)


def _env_bool(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def agent_channel() -> Optional[str]:
    raw = os.getenv("NIKKI_AGENT_BROWSER_CHANNEL", "").strip()
    if raw.lower() in _BUNDLED:
        return None
    if raw.lower() in default_browser.FOLLOW_OS:
        return default_browser.resolve()
    return raw if default_browser.is_path(raw) else raw.lower()


def agent_profile_dir(channel: Optional[str] = None) -> Path:
    raw = os.getenv("NIKKI_AGENT_PROFILE_DIR", "").strip()
    if raw:
        return Path(raw)
    from nikki.core.config import BROWSER_PROFILE_DIR

    base = BROWSER_PROFILE_DIR.with_name(f"{BROWSER_PROFILE_DIR.name}-agent")
    if channel is None or channel == "msedge":
        return base
    return base.with_name(f"{base.name}-{default_browser.slug(channel)}")


def downloads_dir() -> Path:
    raw = os.getenv("NIKKI_AGENT_DOWNLOADS_DIR", "").strip()
    return Path(raw) if raw else Path.home() / "Downloads" / "NikkiDownloads"


def upload_roots() -> list[Path]:
    raw = os.getenv("NIKKI_AGENT_UPLOAD_ROOTS", "").strip()
    if raw:
        return [Path(p) for p in raw.split(os.pathsep) if p.strip()]
    home = Path.home()
    return [downloads_dir(), home / "Documents", home / "Desktop"]


def safe_filename(name: str) -> str:
    base = Path(str(name or "")).name
    base = _BAD_NAME_CHARS.sub("_", base).strip(" .")
    stem = base.split(".")[0].lower()
    if not base or stem in _RESERVED_NAMES:
        base = f"download_{base or 'file'}"
    return base[:120]


def unique_path(folder: Path, name: str) -> Path:
    candidate = folder / name
    stem, suffix = candidate.stem, candidate.suffix
    n = 1
    while candidate.exists():
        candidate = folder / f"{stem} ({n}){suffix}"
        n += 1
    return candidate


_SCHEME_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+-]*):(?!\d)")
_NET_ERR_RE = re.compile(r"\bnet::(ERR_[A-Z0-9_]+)\b")


def _nav_error_detail(exc: BaseException) -> str:
    msg = str(exc or "").strip().splitlines()[0] if str(exc or "").strip() else ""
    m = _NET_ERR_RE.search(msg)
    if m:
        return m.group(1)
    if type(exc).__name__ == "Error" and msg:
        cleaned = msg.removeprefix("Page.goto: ").split(" at ", 1)[0].strip()
        if cleaned:
            return cleaned[:80]
    return type(exc).__name__


def normalize_url(target: str) -> str:
    t = str(target or "").strip()
    if not t or "://" in t or _SCHEME_RE.match(t):
        return t
    return f"https://{t}"


def browser_where() -> str:
    return "docker" if os.getenv("NIKKI_AGENT_BROWSER", "").strip().lower() == "docker" else "local"


def isolated_ws_endpoint() -> str:
    raw = os.getenv("NIKKI_AGENT_BROWSER_WS", "").strip() or DEFAULT_ISOLATED_WS
    try:
        parts = urllib.parse.urlsplit(raw)
    except ValueError:
        return DEFAULT_ISOLATED_WS
    if parts.scheme != "ws" or (parts.hostname or "").lower() not in _LOOPBACK:
        return DEFAULT_ISOLATED_WS
    return raw


def default_storage_state_path() -> Optional[Path]:
    raw = os.getenv("NIKKI_AGENT_STORAGE_STATE", "").strip()
    if raw:
        return Path(raw)
    if os.getenv("PYTEST_CURRENT_TEST"):
        return None
    from nikki.core.config import DATA_DIR

    return DATA_DIR / "agent_browser_state.json"


class AgentBrowser:
    def __init__(
        self,
        *,
        channel: Any = "env",
        headless: Optional[bool] = None,
        profile_dir: Optional[Path] = None,
        downloads: Optional[Path] = None,
        max_tabs: Optional[int] = None,
        resolve_dns: bool = True,
        launcher: Optional[Callable] = None,
        where: Optional[str] = None,
        ws_endpoint: Optional[str] = None,
        storage_state_path: Any = _UNSET,
    ) -> None:
        self.where_mode = where or browser_where()
        self.ws_endpoint = ws_endpoint or isolated_ws_endpoint()
        self._explicit_storage_state = storage_state_path is not _UNSET
        self.storage_state_path: Optional[Path] = (
            default_storage_state_path()
            if storage_state_path is _UNSET
            else (Path(storage_state_path) if storage_state_path else None)
        )
        self._remote = None
        self._dns_ok: dict[str, tuple[bool, str]] = {}
        self.channel = agent_channel() if channel == "env" else channel
        self.headless = _env_bool("NIKKI_AGENT_HEADLESS") if headless is None else headless
        self.profile_dir = Path(profile_dir) if profile_dir else agent_profile_dir(self.channel)
        self.downloads = Path(downloads) if downloads else downloads_dir()
        self.max_tabs = max_tabs or _env_int("NIKKI_AGENT_MAX_TABS", 5)
        self.resolve_dns = resolve_dns
        self._launcher = launcher
        self._pw = None
        self._proxy: Optional[EgressProxy] = None
        self.context = None
        self._active = None
        self._gone = False
        self._gone_reported = False
        self.epoch = 0
        self.last_blocked = ""
        self.last_status: Optional[int] = None
        self.notes: list[str] = []
        self.refs: dict[str, tuple[Any, dict]] = {}
        self.ref_epoch = -1
        self.search_url = os.getenv("NIKKI_AGENT_SEARCH_URL", "").strip() or _DEFAULT_SEARCH_URL
        self.last_results: list[dict] = []
        self.upload_roots: list[Path] = upload_roots()
        self.on_launch: list[Callable] = []
        self.launches = 0

    @property
    def started(self) -> bool:
        return self.context is not None and not self._gone

    def _report_gone(self) -> BrowserGone:
        self._gone_reported = True
        return BrowserGone()

    async def ensure(self):
        if self.started:
            return await self._ensure_session()
        with lifecycle.operation("agent_browser", State.INITIALIZING, State.RUNNING):
            return await self._ensure_session()

    async def _ensure_session(self):
        if self.context is not None and self._gone:
            reported = self._gone_reported
            await self._reset()
            if not reported:
                self._gone_reported = True
                raise BrowserGone()
            self._gone_reported = False
        if self.context is not None and not self._gone:
            page = self._active
            if page is None or page.is_closed():
                pages = [p for p in self.context.pages if not p.is_closed()]
                self._active = pages[-1] if pages else await self.context.new_page()
            return self._active
        await self._reset()
        await self._launch()
        return self._active

    def _docker_proxy_config(self) -> Optional[dict[str, str]]:
        raw = os.getenv("NIKKI_AGENT_DOCKER_PROXY", "").strip()
        if not raw:
            return None
        try:
            parts = urllib.parse.urlsplit(raw)
        except ValueError as exc:
            raise AgentError("invalid_proxy", "The Docker egress proxy URL is invalid.") from exc
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise AgentError("invalid_proxy", "The Docker egress proxy must be an http(s) URL.")
        return {"server": raw, "bypass": "<-loopback>"}

    async def _launch(self) -> None:
        from nikki.core import packs

        await asyncio.to_thread(packs.ensure, "browser", lambda title, text: print(f"Nikki: {title}: {text}", flush=True))
        from playwright.async_api import async_playwright

        if self.where_mode == "docker":
            proxy_cfg = self._docker_proxy_config()
            if proxy_cfg is None:
                proxy_user = "nikki"
                proxy_pass = secrets.token_urlsafe(24)
                self._proxy = EgressProxy(
                    on_block=self._on_block,
                    resolve_dns=self.resolve_dns,
                    host="::",
                    auth=(proxy_user, proxy_pass),
                    local_peers_only=True,
                )
                try:
                    await self._proxy.start()
                except Exception as exc:
                    await self._stop_playwright()
                    raise AgentError("proxy_unavailable", "Couldn't start the egress proxy for the isolated browser.") from exc
                proxy_settings: dict[str, str] = {
                    "server": f"http://host.docker.internal:{self._proxy.port}",
                    "username": proxy_user,
                    "password": proxy_pass,
                    "bypass": "<-loopback>",
                }
            else:
                proxy_settings = proxy_cfg
            self._pw = await async_playwright().start()
            try:
                self._remote = await self._pw.chromium.connect(self.ws_endpoint, timeout=8000)
            except Exception as exc:
                await self._stop_playwright()
                log.warning("isolated browser unreachable (%s); using the local browser", isolated_connect_error(exc).code)
                self.where_mode = "local"
                self.notes.append("My Docker browser isn't running, so I used the browser on this PC instead.")
                return await self._launch()
            self._remote.on("disconnected", lambda *_: self._mark_gone())
            self.downloads.mkdir(parents=True, exist_ok=True)
            ctx_opts: dict[str, Any] = {
                "accept_downloads": True,
                "viewport": {"width": 1440, "height": 900},
                "proxy": proxy_settings,
            }
            loaded_state = self._load_storage_state()
            if loaded_state is not None:
                ctx_opts["storage_state"] = loaded_state
            try:
                self.context = await self._remote.new_context(**ctx_opts)
                await self.context.route("**/*", self._guard_route)
                await self._after_open()
            except Exception:
                await self._stop_playwright()
                raise
            return
        self._proxy = EgressProxy(on_block=self._on_block, resolve_dns=self.resolve_dns)
        await self._proxy.start()
        self._pw = await async_playwright().start()
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.downloads.mkdir(parents=True, exist_ok=True)
        options: dict[str, Any] = {
            "user_data_dir": str(self.profile_dir),
            "headless": self.headless,
            "viewport": None,
            "accept_downloads": True,
            "downloads_path": str(self.downloads),
            "proxy": {"server": self._proxy.url, "bypass": "<-loopback>"},
            "args": ["--autoplay-policy=no-user-gesture-required"],
        }
        try:
            self.context = await self._open(options, self.channel)
        except Exception:
            if self.channel is None:
                await self._stop_playwright()
                raise
            self.channel = None
            self.context = await self._open(options, None)
        await self._after_open()

    async def _after_open(self) -> None:
        self._gone = False
        self._gone_reported = False
        self.context.on("close", lambda *_: self._mark_gone())
        self.context.on("page", self._on_page)
        await self.context.add_init_script(page_scripts.GUARD_JS)
        pages = [p for p in self.context.pages if not p.is_closed()]
        self._active = pages[0] if pages else await self.context.new_page()
        self._watch(self._active)
        self.launches += 1
        for hook in self.on_launch:
            await hook(self.context)

    async def _open(self, options: dict, channel: Optional[str]):
        if self._launcher is not None:
            return await self._launcher(self._pw, options, channel)
        opts = dict(options)
        if channel is not None:
            opts.update(default_browser.launch_options(channel))
        else:
            from nikki.core import browser_install

            await asyncio.to_thread(
                browser_install.ensure_chromium, getattr(self._pw.chromium, "executable_path", None)
            )
        opts["env"] = child_env(nikki_settings=False)
        return await self._pw.chromium.launch_persistent_context(**opts)

    def _mark_gone(self) -> None:
        self._gone = True
        if self.context is not None:
            lifecycle.set("agent_browser", State.FAILED)
        self.epoch += 1

    def _watch(self, page) -> None:
        def on_nav(frame) -> None:
            if frame == page.main_frame:
                self.epoch += 1

        page.on("framenavigated", on_nav)
        page.on("crash", lambda *_: self._mark_gone())

    async def _on_page(self, page) -> None:
        open_pages = [p for p in self.context.pages if not p.is_closed()]
        if len(open_pages) > self.max_tabs:
            self.notes.append(f"A page tried to open another tab; I closed it (limit {self.max_tabs}).")
            try:
                await page.close()
            except Exception:
                pass
            return
        self._watch(page)
        self._active = page
        self.epoch += 1

    def _on_block(self, host: str, reason: str) -> None:
        self.last_blocked = reason

    async def _guard_route(self, route, request) -> None:
        url = str(request.url or "")
        if not url.startswith(("http://", "https://")):
            await route.continue_()
            return
        ok, why = net_guard.check(url, allow_blank=False)
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
        if ok and self.resolve_dns:
            cached = self._dns_ok.get(host)
            if cached is None:
                cached = await asyncio.to_thread(net_guard.check_dns, url)
                self._dns_ok[host] = cached
            ok, why = cached
        if ok:
            await route.continue_()
            return
        self._on_block(host, why)
        await route.abort("blockedbyclient")

    async def _stop_playwright(self) -> None:
        if self._remote is not None:
            try:
                await self._remote.close()
            except Exception:
                pass
        self._remote = None
        if self._pw is not None:
            try:
                await self._pw.stop()
            except Exception:
                pass
        self._pw = None
        if self._proxy is not None:
            await self._proxy.stop()
        self._proxy = None

    def _load_storage_state(self) -> Optional[dict]:
        path = self.storage_state_path
        if path is None or not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        if set(data.keys()) == {"nikki_dpapi_v1"} and isinstance(data["nikki_dpapi_v1"], str):
            try:
                import base64
                from nikki.core import keystore

                raw = keystore._unprotect(base64.b64decode(data["nikki_dpapi_v1"])).decode("utf-8")
                decoded = json.loads(raw)
                return decoded if isinstance(decoded, dict) else None
            except (OSError, ValueError):
                return None
        return data

    def _has_valid_storage_state(self) -> bool:
        return self._load_storage_state() is not None

    async def save_storage_state(self) -> bool:
        if self.context is None or self._gone or self.storage_state_path is None:
            return False
        if self.where_mode != "docker" and not self._explicit_storage_state:
            return False
        try:
            self.storage_state_path.parent.mkdir(parents=True, exist_ok=True)
            state = await self.context.storage_state()
            if not isinstance(state, dict):
                return False
            raw = json.dumps(state)
            if sys.platform == "win32":
                try:
                    import base64
                    from nikki.core import keystore

                    enc = base64.b64encode(keystore._protect(raw.encode("utf-8"))).decode("ascii")
                    payload = json.dumps({"nikki_dpapi_v1": enc})
                except Exception:
                    return False
            else:
                payload = raw
            tmp = self.storage_state_path.with_suffix(self.storage_state_path.suffix + ".tmp")
            tmp.write_text(payload, encoding="utf-8")
            tmp.replace(self.storage_state_path)
            return True
        except Exception:
            return False

    async def _reset(self) -> None:
        if self.context is not None and not self._gone:
            await self.save_storage_state()
        self.refs = {}
        self.ref_epoch = -1
        ctx, self.context, self._active = self.context, None, None
        if ctx is not None:
            try:
                await ctx.close()
            except Exception:
                pass
        await self._stop_playwright()
        self._gone = False

    async def close(self) -> None:
        with lifecycle.operation("agent_browser", State.STOPPING, State.STOPPED):
            await self._reset()

    def page(self):
        if self.context is not None and self._gone:
            raise self._report_gone()
        if self._active is None or self._active.is_closed():
            raise AgentError("no_page", "No page is open.")
        return self._active

    async def _title(self, page) -> str:
        try:
            return await page.title()
        except Exception:
            return ""

    async def where(self) -> dict:
        page = self.page()
        return {"url": page.url, "title": await self._title(page), "epoch": self.epoch}

    async def open(self, url: str) -> dict:
        target = normalize_url(url)
        ok, reason = net_guard.check(target, allow_blank=False)
        if not ok:
            raise AgentError("blocked_url", reason)
        page = await self.ensure()
        self.last_blocked = ""
        self.last_status = None
        try:
            response = await page.goto(target, wait_until="domcontentloaded", timeout=_NAV_TIMEOUT_MS)
        except Exception as exc:
            if self.last_blocked:
                await self._leave_blocked(page)
                raise AgentError("blocked_url", self.last_blocked) from exc
            if self._gone or page.is_closed():
                raise BrowserGone() from exc
            detail = _nav_error_detail(exc)
            raise AgentError("navigation_failed", f"The page didn't load: {detail}.") from exc
        self.last_status = getattr(response, "status", None)
        if self.last_blocked:
            await self._leave_blocked(page)
            raise AgentError("blocked_url", self.last_blocked)
        return await self.where()

    async def _leave_blocked(self, page) -> None:
        if page is None or page.is_closed():
            return
        try:
            await page.go_back(wait_until="domcontentloaded", timeout=_NAV_TIMEOUT_MS)
        except Exception:
            pass

    async def back(self) -> dict:
        page = await self.ensure()
        try:
            await page.go_back(wait_until="domcontentloaded", timeout=_NAV_TIMEOUT_MS)
        except Exception as exc:
            raise AgentError("navigation_failed", f"Couldn't go back: {type(exc).__name__}.") from exc
        return await self.where()

    async def tabs(self) -> list[dict]:
        await self.ensure()
        out = []
        for i, p in enumerate(p for p in self.context.pages if not p.is_closed()):
            out.append({"index": i, "title": await self._title(p), "url": p.url, "active": p is self._active})
        return out

    def _page_at(self, index: int):
        pages = [p for p in self.context.pages if not p.is_closed()]
        if not 0 <= int(index) < len(pages):
            raise AgentError("bad_tab", f"There is no tab {index}.")
        return pages[int(index)]

    async def tab_switch(self, index: int) -> dict:
        await self.ensure()
        page = self._page_at(index)
        self._active = page
        self.epoch += 1
        try:
            await page.bring_to_front()
        except Exception:
            pass
        return await self.where()

    async def tab_close(self, index: int) -> dict:
        await self.ensure()
        page = self._page_at(index)
        await page.close()
        self._active = None
        await self.ensure()
        self.epoch += 1
        return await self.where()

    async def tab_new(self, url: str = "") -> dict:
        await self.ensure()
        if len([p for p in self.context.pages if not p.is_closed()]) >= self.max_tabs:
            raise AgentError("tab_limit", f"{self.max_tabs} tabs are already open.")
        page = await self.context.new_page()
        self._active = page
        if url:
            return await self.open(url)
        return await self.where()

    async def status(self) -> dict:
        if not self.started:
            return {"alive": False, "tabs": 0}
        if self.where_mode == "docker":
            await self.save_storage_state()
        page = self._active
        return {
            "alive": True,
            "tabs": len([p for p in self.context.pages if not p.is_closed()]),
            "url": page.url if page is not None and not page.is_closed() else "",
            "title": await self._title(page) if page is not None and not page.is_closed() else "",
            "epoch": self.epoch,
            "channel": self.channel or "chromium",
            "playing": await self._anything_playing(),
        }

    async def _anything_playing(self) -> bool:
        for page in [p for p in self.context.pages if not p.is_closed()]:
            media = await self._media(page)
            if media and media.get("playing"):
                return True
        return False

    async def _guard(self, page, agent: bool, allow_ms: int = 0) -> None:
        try:
            await page.evaluate(page_scripts.GUARD_SET_JS, [agent, allow_ms])
        except Exception:
            pass

    async def _take_blocked(self, page) -> int:
        try:
            blocked = await page.evaluate(page_scripts.GUARD_TAKE_JS) or []
        except Exception:
            return 0
        if blocked:
            host = urllib.parse.urlsplit(str(blocked[0].get("action") or "")).hostname or "this site"
            self.notes.append(
                f"The page tried to send a form to {host} by itself; I stopped it. "
                "If sending it is part of the goal, use the form's own send button."
            )
        return len(blocked)

    async def _end_action(self, data: dict) -> dict:
        page = self._active
        if page is not None and not page.is_closed():
            await self._guard(page, False)
            data["blocked_submit"] = await self._take_blocked(page)
        if self.last_blocked:
            reason, self.last_blocked = self.last_blocked, ""
            await self._leave_blocked(page)
            raise AgentError("blocked_url", reason)
        return data

    def take_notes(self) -> list[str]:
        notes, self.notes = self.notes, []
        return notes

    async def _drop_refs(self) -> None:
        old, self.refs = self.refs, {}
        for handle, _info in old.values():
            try:
                await handle.dispose()
            except Exception:
                pass

    async def snapshot(self, max_items: int = 60) -> dict:
        page = await self.ensure()
        limit = max(10, min(int(max_items or 60), 120))
        await self._take_blocked(page)
        handle = await page.evaluate_handle(page_scripts.SNAPSHOT_JS, limit)
        try:
            items = await (await handle.get_property("items")).json_value()
            headings = await (await handle.get_property("headings")).json_value()
            total = await (await handle.get_property("total")).json_value()
            alerts = await (await handle.get_property("alerts")).json_value() or []
            invalid = await (await handle.get_property("invalid")).json_value() or 0
            els = await (await handle.get_property("els")).get_properties()
        finally:
            await handle.dispose()
        await self._drop_refs()
        refs = []
        for idx, item in enumerate(items):
            el_handle = els.get(str(idx))
            element = el_handle.as_element() if el_handle is not None else None
            if element is None:
                continue
            ref = f"e{idx + 1}"
            item["danger"] = danger_reasons(item)
            self.refs[ref] = (element, item)
            refs.append({"ref": ref, **item})
        self.ref_epoch = self.epoch
        where = await self.where()
        media = await self._media(page)
        text = render_snapshot(where, headings, refs, total, alerts, media)
        return {
            **where, "refs": refs, "headings": headings, "alerts": alerts, "invalid": int(invalid),
            "total": total, "shown": len(refs), "text": text, "media": media,
        }

    async def _media(self, page) -> Optional[dict]:
        try:
            return await page.evaluate(page_scripts.MEDIA_JS)
        except Exception:
            return None

    def _ref(self, ref: str):
        key = str(ref or "").strip().split("@")[0]
        if self.context is not None and self._gone:
            raise self._report_gone()
        if self.ref_epoch != self.epoch:
            raise AgentError("stale_ref", "The page changed since the last snapshot; take a new one.")
        entry = self.refs.get(key)
        if entry is None:
            raise AgentError("unknown_ref", f"There is no element {key} in the last snapshot.")
        return entry

    async def inspect(self, ref: str) -> dict:
        element, item = self._ref(ref)
        try:
            fp = await element.evaluate(page_scripts.FINGERPRINT_JS)
        except Exception:
            fp = None
        if not fp:
            raise AgentError("stale_ref", "That element is gone from the page; take a new snapshot.")
        fp["role"] = item.get("role", "")
        fp["danger"] = danger_reasons(fp)
        page = self.page()
        fp["origin"] = net_guard.origin(page.url)
        fp["url"] = page.url
        fp["ref"] = str(ref).split("@")[0]
        return fp

    async def _signature(self, page) -> str:
        try:
            return str(await page.evaluate(page_scripts.SIGNATURE_JS))
        except Exception:
            return ""

    async def _settle(self, page) -> None:
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=5_000)
        except Exception:
            pass
        await asyncio.sleep(0.3)

    async def _after(self, before_page, before_url: str, before_sig: str) -> dict:
        page = self._active if self._active is not None and not self._active.is_closed() else before_page
        await self._settle(page)
        if page.is_closed():
            raise BrowserGone()
        after_sig = await self._signature(page)
        where = await self.where()
        url_changed = page is not before_page or page.url != before_url
        return {**where, "url_changed": url_changed, "changed": url_changed or after_sig != before_sig}

    def _validate_coord(self, value: Any, name: str = "coordinate") -> int:
        if value is None or isinstance(value, bool):
            raise AgentError("invalid_coords", f"{name} must be a valid non-negative number.")
        try:
            num = float(value)
        except (TypeError, ValueError) as exc:
            raise AgentError("invalid_coords", f"{name} must be a valid non-negative number.") from exc
        if not math.isfinite(num) or num < 0 or num > 10_000:
            raise AgentError("invalid_coords", f"{name} must be between 0 and 10000.")
        return int(round(num))

    async def _prepare_ref_click(self, ref: str) -> tuple[Any, dict]:
        element, _item = self._ref(ref)
        fp = await self.inspect(ref)
        if not fp.get("visible"):
            raise AgentError("not_visible", f"'{fp.get('name') or ref}' isn't visible right now.")
        if fp.get("disabled"):
            raise AgentError("disabled", f"'{fp.get('name') or ref}' is disabled.")
        if fp.get("type") == "file":
            raise AgentError("use_upload", "That's a file picker; it needs an upload, not a click.")
        return element, fp

    async def _run_ref_click(
        self,
        ref: str,
        *,
        allow_submit: bool = False,
        button: str = "left",
        clicks: int = 1,
    ) -> dict:
        element, fp = await self._prepare_ref_click(ref)
        page = self.page()
        before_url, before_sig = page.url, await self._signature(page)
        self.last_blocked = ""
        await self._guard(page, True, _SUBMIT_WINDOW_MS if allow_submit else 0)
        try:
            if clicks == 2 and button == "left":
                await element.dblclick(timeout=_ACTION_TIMEOUT_MS)
            else:
                await element.click(button=button, click_count=clicks, timeout=_ACTION_TIMEOUT_MS)
        except Exception as exc:
            await self._guard(page, False)
            if self._gone:
                raise BrowserGone() from exc
            raise AgentError("click_failed", f"Couldn't click '{fp.get('name') or ref}' ({type(exc).__name__}).") from exc
        data = await self._after(page, before_url, before_sig)
        data["element"] = fp.get("name", "")
        return await self._end_action(data)

    async def click(self, ref: str, allow_submit: bool = False) -> dict:
        return await self._run_ref_click(ref, allow_submit=allow_submit)

    async def double_click(self, ref: str, allow_submit: bool = False) -> dict:
        return await self._run_ref_click(ref, allow_submit=allow_submit, clicks=2)

    async def right_click(self, ref: str, allow_submit: bool = False) -> dict:
        return await self._run_ref_click(ref, allow_submit=allow_submit, button="right")

    async def click_at(
        self,
        x: int,
        y: int,
        *,
        button: str = "left",
        clicks: int = 1,
        allow_submit: bool = False,
    ) -> dict:
        cx = self._validate_coord(x, "x")
        cy = self._validate_coord(y, "y")
        btn = str(button or "left").strip().lower()
        if btn not in ("left", "right", "middle"):
            raise AgentError("invalid_button", f"Mouse button must be left, right or middle, not '{button}'.")
        if isinstance(clicks, bool) or not isinstance(clicks, int) or not 1 <= clicks <= 3:
            raise AgentError("invalid_clicks", "Click count must be 1, 2, or 3.")
        page = await self.ensure()
        try:
            at_point = await page.evaluate(page_scripts.ELEMENT_AT_POINT_JS, [cx, cy])
        except Exception:
            at_point = None
        if isinstance(at_point, dict) and at_point.get("type") == "file":
            raise AgentError("use_upload", "That's a file picker; it needs an upload, not a click.")
        before_url, before_sig = page.url, await self._signature(page)
        self.last_blocked = ""
        await self._guard(page, True, _SUBMIT_WINDOW_MS if allow_submit else 0)
        try:
            await page.mouse.click(cx, cy, button=btn, click_count=clicks)
        except Exception as exc:
            await self._guard(page, False)
            if self._gone or page.is_closed():
                raise BrowserGone() from exc
            raise AgentError("click_failed", f"Couldn't click at ({cx}, {cy}) ({type(exc).__name__}).") from exc
        data = await self._after(page, before_url, before_sig)
        data.update({"x": cx, "y": cy, "button": btn, "clicks": clicks})
        return await self._end_action(data)

    async def drag(self, x1: int, y1: int, x2: int, y2: int) -> dict:
        sx1 = self._validate_coord(x1, "x1")
        sy1 = self._validate_coord(y1, "y1")
        sx2 = self._validate_coord(x2, "x2")
        sy2 = self._validate_coord(y2, "y2")
        page = await self.ensure()
        before_url, before_sig = page.url, await self._signature(page)
        self.last_blocked = ""
        await self._guard(page, True, 0)
        pressed = False
        try:
            await page.mouse.move(sx1, sy1)
            await page.mouse.down()
            pressed = True
            await page.mouse.move(sx2, sy2, steps=10)
            await page.mouse.up()
            pressed = False
        except Exception as exc:
            if pressed:
                try:
                    await page.mouse.up()
                except Exception:
                    pass
            await self._guard(page, False)
            if self._gone or page.is_closed():
                raise BrowserGone() from exc
            raise AgentError("drag_failed", f"Couldn't drag from ({sx1}, {sy1}) to ({sx2}, {sy2}) ({type(exc).__name__}).") from exc
        data = await self._after(page, before_url, before_sig)
        data.update({"x1": sx1, "y1": sy1, "x2": sx2, "y2": sy2})
        return await self._end_action(data)

    async def fill(self, ref: str, text: str) -> dict:
        element, _item = self._ref(ref)
        fp = await self.inspect(ref)
        name = fp.get("name") or ref
        if fp.get("secret"):
            raise AgentError(
                "secret_field",
                f"'{name}' is a password, card or code field. You type those yourself; say 'take control' when you're ready.",
            )
        if not fp.get("editable"):
            raise AgentError("not_text_field", f"'{name}' isn't a text field.")
        value = str(text or "")[:_MAX_FILL_CHARS]
        await self._guard(self.page(), True)
        try:
            await element.fill(value, timeout=_ACTION_TIMEOUT_MS)
            try:
                current = await element.input_value(timeout=_ACTION_TIMEOUT_MS)
            except Exception:
                current = (await element.inner_text()).strip()
        except Exception as exc:
            await self._end_action({})
            raise AgentError("fill_failed", f"Couldn't type into '{name}' ({type(exc).__name__}).") from exc
        await asyncio.sleep(0.15)
        return await self._end_action({**await self.where(), "field": name, "verified": current == value, "length": len(value)})

    async def select(self, ref: str, option: str) -> dict:
        element, _item = self._ref(ref)
        fp = await self.inspect(ref)
        name = fp.get("name") or ref
        wanted = str(option or "").strip()
        if fp.get("tag") != "select":
            raise AgentError("not_a_list", f"'{name}' isn't a drop-down list.")
        await self._guard(self.page(), True)
        try:
            try:
                await element.select_option(label=wanted, timeout=_ACTION_TIMEOUT_MS)
            except Exception:
                await element.select_option(value=wanted, timeout=_ACTION_TIMEOUT_MS)
            chosen = await element.evaluate(page_scripts.SELECTED_JS) or {}
        except Exception as exc:
            await self._end_action({})
            raise AgentError("select_failed", f"'{wanted}' isn't an option in '{name}'.") from exc
        label = str(chosen.get("label", ""))
        verified = wanted.lower() in (label.lower(), str(chosen.get("value", "")).lower())
        await asyncio.sleep(0.15)
        return await self._end_action({**await self.where(), "field": name, "selected": label, "verified": verified})

    async def press(self, key: str, ref: str = "", allow_submit: bool = False) -> dict:
        k = str(key or "").strip()
        if not is_allowed_key(k):
            raise AgentError("bad_key", f"I can only press {', '.join(sorted(ALLOWED_KEYS))}.")
        page = await self.ensure()
        if ref:
            element, _item = self._ref(ref)
            try:
                await element.focus()
            except Exception as exc:
                raise AgentError("stale_ref", "That element is gone; take a new snapshot.") from exc
        before_url, before_sig = page.url, await self._signature(page)
        self.last_blocked = ""
        await self._guard(page, True, _SUBMIT_WINDOW_MS if allow_submit else 0)
        await page.keyboard.press("Space" if k == "Space" else k)
        data = await self._after(page, before_url, before_sig)
        data["key"] = k
        return await self._end_action(data)

    async def scroll(self, direction: str = "down", amount: int = 500, ref: str = "") -> dict:
        d = str(direction or "down").strip().lower()
        if d not in ("down", "up", "top", "bottom"):
            raise AgentError("bad_direction", f"Scroll direction must be down, up, top or bottom, not '{direction}'.")
        try:
            px = max(50, min(int(amount if amount is not None else 500), 5000))
        except (TypeError, ValueError):
            px = 500
        page = await self.ensure()
        self.last_blocked = ""
        before_sig = await self._signature(page)
        target_el = None
        if ref:
            target_el, _item = self._ref(ref)
            try:
                await target_el.scroll_into_view_if_needed(timeout=_ACTION_TIMEOUT_MS)
            except Exception as exc:
                raise AgentError("stale_ref", "That element is gone; take a new snapshot.") from exc

        scroll_js = """([dir, px, el]) => {
          const isEl = el && el.scrollHeight > el.clientHeight + 4;
          const box = isEl ? el : (document.scrollingElement || document.documentElement || document.body);
          const before = isEl ? el.scrollTop : (window.scrollY || box.scrollTop || 0);
          const maxY = Math.max(0, (box.scrollHeight || 0) - (isEl ? el.clientHeight : window.innerHeight));
          let targetY = before;
          if (dir === 'top') targetY = 0;
          else if (dir === 'bottom') targetY = maxY;
          else if (dir === 'up') targetY = Math.max(0, before - px);
          else targetY = Math.min(maxY, before + px);
          if (isEl) el.scrollTop = targetY;
          else window.scrollTo(window.scrollX || 0, targetY);
          const after = isEl ? el.scrollTop : (window.scrollY || box.scrollTop || 0);
          return {before, after, at_bottom: after >= maxY - 2};
        }"""
        try:
            pos = await page.evaluate(scroll_js, [d, px, target_el])
        except Exception as exc:
            if self._gone or page.is_closed():
                raise BrowserGone() from exc
            raise AgentError("scroll_failed", f"Couldn't scroll ({type(exc).__name__}).") from exc
        await asyncio.sleep(0.15)
        after_sig = await self._signature(page)
        changed = bool(pos and pos.get("after") != pos.get("before")) or (after_sig != before_sig)
        return await self._end_action({
            **await self.where(),
            "direction": d,
            "scroll_y": int((pos or {}).get("after") or 0),
            "at_bottom": bool((pos or {}).get("at_bottom")),
            "changed": changed,
        })

    async def hover(self, ref: str) -> dict:
        element, _item = self._ref(ref)
        fp = await self.inspect(ref)
        if not fp.get("visible"):
            raise AgentError("not_visible", f"'{fp.get('name') or ref}' isn't visible right now.")
        page = self.page()
        before_url, before_sig = page.url, await self._signature(page)
        self.last_blocked = ""
        await self._guard(page, True, 0)
        try:
            await element.hover(timeout=_ACTION_TIMEOUT_MS)
        except Exception as exc:
            await self._guard(page, False)
            if self._gone:
                raise BrowserGone() from exc
            raise AgentError("hover_failed", f"Couldn't hover over '{fp.get('name') or ref}' ({type(exc).__name__}).") from exc
        data = await self._after(page, before_url, before_sig)
        data["element"] = fp.get("name", "")
        return await self._end_action(data)

    async def wait_for(self, selector: str = "", text: str = "", timeout_ms: int = 5000) -> dict:
        page = await self.ensure()
        try:
            timeout = max(200, min(int(timeout_ms if timeout_ms is not None else 5000), 15_000))
        except (TypeError, ValueError):
            timeout = 5000
        sel = str(selector or "").strip()
        txt = str(text or "").strip()
        if len(sel) > 200 or len(txt) > 200:
            raise AgentError("bad_wait", "Wait target is too long.")
        self.last_blocked = ""
        if sel:
            try:
                await page.locator(sel).first.wait_for(state="visible", timeout=timeout)
            except Exception as exc:
                if self._gone or page.is_closed():
                    raise BrowserGone() from exc
                raise AgentError("wait_timeout", f"Timed out waiting for '{sel}'.") from exc
            waited_for = sel
        elif txt:
            try:
                await page.get_by_text(txt, exact=False).first.wait_for(state="visible", timeout=timeout)
            except Exception as exc:
                if self._gone or page.is_closed():
                    raise BrowserGone() from exc
                raise AgentError("wait_timeout", f"Timed out waiting for '{txt}'.") from exc
            waited_for = txt
        else:
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=min(timeout, 5000))
            except Exception:
                pass
            await asyncio.sleep(min(timeout, 1000) / 1000.0)
            waited_for = "page"
        return await self._end_action({**await self.where(), "matched": True, "waited_for": waited_for})

    async def download(self, ref: str) -> dict:
        element, _item = self._ref(ref)
        fp = await self.inspect(ref)
        page = self.page()
        try:
            async with page.expect_download(timeout=_DOWNLOAD_TIMEOUT_MS) as info:
                await element.click(timeout=_ACTION_TIMEOUT_MS)
            dl = await info.value
        except Exception as exc:
            raise AgentError("download_failed", f"Clicking '{fp.get('name') or ref}' didn't start a download.") from exc
        name = safe_filename(dl.suggested_filename)
        if Path(name).suffix.lower() in EXECUTABLE_EXTS:
            try:
                await dl.cancel()
                await dl.delete()
            except Exception:
                pass
            raise AgentError("blocked_file_type", f"'{name}' is a program or script, so I won't download it. You can, if you trust it.")
        self.downloads.mkdir(parents=True, exist_ok=True)
        dest = unique_path(self.downloads, name)
        await dl.save_as(str(dest))
        try:
            await dl.delete()
        except Exception:
            pass
        return {**await self.where(), "file": dest.name, "path": str(dest), "size": dest.stat().st_size}

    def check_upload_path(self, path: str) -> Path:
        try:
            p = Path(str(path or "")).expanduser().resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise AgentError("no_file", "I can't find that file.") from exc
        if not p.is_file():
            raise AgentError("no_file", "That isn't a file.")
        roots = [r.expanduser().resolve() for r in self.upload_roots]
        if not any(root == p.parent or root in p.parents for root in roots):
            raise AgentError("upload_outside_roots", "I only upload files from NikkiDownloads, Documents or Desktop.")
        if any(_SECRET_FILE_RE.search(part) for part in p.parts[-3:]):
            raise AgentError("secret_file", f"'{p.name}' looks like a key or secrets file, so I won't upload it.")
        if p.stat().st_size > _MAX_UPLOAD_BYTES:
            raise AgentError("file_too_big", f"'{p.name}' is over 50 MB.")
        return p

    async def upload(self, ref: str, path: str) -> dict:
        element, _item = self._ref(ref)
        fp = await self.inspect(ref)
        if fp.get("type") != "file":
            raise AgentError("not_file_input", f"'{fp.get('name') or ref}' isn't a file picker.")
        p = self.check_upload_path(path)
        try:
            await element.set_input_files(str(p), timeout=_ACTION_TIMEOUT_MS)
        except Exception as exc:
            raise AgentError("upload_failed", f"Couldn't attach '{p.name}' ({type(exc).__name__}).") from exc
        return {**await self.where(), "file": p.name, "size": p.stat().st_size, "field": fp.get("name", "")}

    async def read(self, max_chars: int = 3000) -> dict:
        page = await self.ensure()
        cap = max(300, min(int(max_chars or 3000), 8000))
        data = await page.evaluate(page_scripts.READ_JS, cap)
        where = await self.where()
        return {**where, "text": data.get("text", ""), "truncated": bool(data.get("truncated")),
                "hidden": int(data.get("hidden") or 0)}

    def _annotate_screenshot(self, raw: bytes, som: Any, *, full_page: bool = False) -> tuple[bytes, list[dict]]:
        from PIL import Image, ImageDraw, ImageFont

        info = som if isinstance(som, dict) else {}
        raw_boxes = list(info.get("boxes") or [])
        boxes: list[dict] = []
        for idx, b in enumerate(raw_boxes, start=1):
            if not isinstance(b, dict):
                continue
            boxes.append({
                "id": int(b.get("id") or idx),
                "x": int(b.get("x") or 0),
                "y": int(b.get("y") or 0),
                "w": max(1, int(b.get("w") or 1)),
                "h": max(1, int(b.get("h") or 1)),
                "tag": str(b.get("tag") or ""),
            })
        if not boxes:
            return raw, boxes
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        draw = ImageDraw.Draw(img)
        font = ImageFont.load_default()
        ref_w = float(info.get("sw") or info.get("vw") or img.width) if full_page else float(info.get("vw") or img.width)
        ref_h = float(info.get("sh") or info.get("vh") or img.height) if full_page else float(info.get("vh") or img.height)
        sx = img.width / max(1.0, ref_w)
        sy = img.height / max(1.0, ref_h)
        palette = ("#ef4444", "#2563eb", "#059669", "#d97706", "#7c3aed")
        for b in boxes:
            color = palette[(b["id"] - 1) % len(palette)]
            x0 = max(0, min(img.width - 2, int(round(b["x"] * sx))))
            y0 = max(0, min(img.height - 2, int(round(b["y"] * sy))))
            x1 = max(x0 + 1, min(img.width - 1, int(round((b["x"] + b["w"]) * sx))))
            y1 = max(y0 + 1, min(img.height - 1, int(round((b["y"] + b["h"]) * sy))))
            draw.rectangle([x0, y0, x1, y1], outline=color, width=2)
            label = str(b["id"])
            tb = draw.textbbox((0, 0), label, font=font)
            tw = (tb[2] - tb[0]) + 6
            th = (tb[3] - tb[1]) + 4
            lx = max(0, min(img.width - tw, x0))
            ly = max(0, y0 - th if y0 >= th else y0)
            draw.rectangle([lx, ly, lx + tw, ly + th], fill=color)
            draw.text((lx + 3, ly + 1), label, fill="#ffffff", font=font)
        for quality in (75, 60):
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality)
            out = buf.getvalue()
            if len(out) <= _MAX_SCREENSHOT_BYTES or quality == 60:
                return out, boxes
        return raw, boxes

    async def screenshot(self, full_page: bool = False, annotate: bool = False) -> dict:
        page = await self.ensure()
        self.last_blocked = ""
        som_data: Any = None
        if annotate:
            try:
                som_data = await page.evaluate(page_scripts.SOM_BOXES_JS, bool(full_page))
            except Exception:
                som_data = None
        try:
            raw = await page.screenshot(
                type="jpeg", quality=75, full_page=bool(full_page), timeout=_ACTION_TIMEOUT_MS
            )
            if len(raw) > _MAX_SCREENSHOT_BYTES and full_page:
                raw = await page.screenshot(
                    type="jpeg", quality=60, full_page=False, timeout=_ACTION_TIMEOUT_MS
                )
                full_page = False
        except Exception as exc:
            if self._gone or page.is_closed():
                raise BrowserGone() from exc
            raise AgentError("screenshot_failed", f"Couldn't capture the page ({type(exc).__name__}).") from exc
        boxes: Optional[list[dict]] = None
        if annotate:
            raw, boxes = self._annotate_screenshot(raw, som_data, full_page=bool(full_page))
        if len(raw) > _MAX_SCREENSHOT_BYTES:
            raise AgentError("screenshot_too_large", "The page screenshot was too large to inspect.")
        where = await self.where()
        title = where.get("title") or "(no title)"
        if annotate:
            for_model = f"Captured annotated screenshot of {title} ({len(boxes or [])} boxes) — {where.get('url', '')}."
        else:
            for_model = f"Captured screenshot of {title} — {where.get('url', '')}."
        extra: dict[str, Any] = {
            **where,
            "ok": True,
            "for_model": for_model,
            "image_b64": base64.b64encode(raw).decode("ascii"),
            "mime_type": "image/jpeg",
            "bytes": len(raw),
        }
        if annotate:
            extra["boxes"] = boxes or []
        return await self._end_action(extra)

    async def search(self, query: str) -> dict:
        from urllib.parse import quote_plus
        from nikki.core.permissions import lookup_allowed

        q = str(query or "").strip()
        if not q:
            raise AgentError("empty_query", "Search for what?")
        if not lookup_allowed():
            raise AgentError("permission_denied", "Enable 'Look things up online' in Nikki Hub Settings.")
        from nikki.agent import search as web_search

        cfg = web_search.load_config()
        if cfg.uses_api():
            try:
                results = await asyncio.to_thread(web_search.api_search, q, cfg)
                self.last_results = results
                label = web_search.LABELS[cfg.provider]
                return {"url": "", "title": f"{label} results", "query": q, "results": results, "provider": cfg.provider}
            except web_search.SearchError as exc:
                if exc.code != "search_unreachable":
                    raise AgentError(exc.code, exc.message) from exc
                import logging

                logging.getLogger(__name__).warning(
                    "search provider %s unreachable (%s); falling back to browser search",
                    cfg.provider,
                    exc.message,
                )
        if not lookup_allowed():
            raise AgentError("permission_denied", "Enable 'Look things up online' in Nikki Hub Settings.")
        from nikki.agent.policy import looks_like_human_check

        engines = [self.search_url]
        if self.search_url in (_DEFAULT_SEARCH_URL, *_FALLBACK_SEARCH_URLS):
            engines += [u for u in (_DEFAULT_SEARCH_URL, *_FALLBACK_SEARCH_URLS) if u != self.search_url]
        failure: Optional[AgentError] = None
        where: dict = {}
        for template in engines:
            engine = template.replace("{q}", quote_plus(q))
            where = await self.open(engine)
            links = await self.page().evaluate(page_scripts.LINKS_JS)
            self.last_results = pick_results(links, engine)
            if self.last_results:
                if template != self.search_url:
                    logging.getLogger(__name__).info("search page %s worked after %s failed", template, self.search_url)
                    self.search_url = template
                return {**where, "query": q, "results": self.last_results}
            text = await self.page().evaluate(page_scripts.READ_JS, 1500)
            page_text = " ".join([str(where.get("title", "")), str((text or {}).get("text", ""))])
            if looks_like_human_check(page_text):
                failure = AgentError(
                    "human_check",
                    "The search page wants proof that a person is searching. "
                    "Solve it in my browser window, then tell me to carry on.",
                )
            elif isinstance(self.last_status, int) and self.last_status >= 400:
                lead = "Every search site I tried turned my browser away (last was " if len(engines) > 1 \
                    else "The search site turned my browser away ("
                failure = AgentError(
                    "search_refused",
                    f"{lead}HTTP {self.last_status}), so I couldn't search. "
                    "NIKKI_AGENT_SEARCH_URL can point me at another search page.",
                )
            else:
                return {**where, "query": q, "results": self.last_results}
        if failure is not None:
            raise failure
        return {**where, "query": q, "results": self.last_results}


def _short_link(href: str) -> str:
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(href)
    except ValueError:
        return ""
    tail = parts.path or "/"
    if parts.query:
        tail = f"{tail}?{parts.query}"
    return f"{parts.hostname or ''}{tail[:60]}"


def media_line(media: Optional[dict]) -> str:
    if not media:
        return ""
    state = "playing" if media.get("playing") else "paused"
    kind = media.get("kind") or "video"

    def clock(seconds: Any) -> str:
        try:
            total = int(float(seconds))
        except (TypeError, ValueError):
            return "?"
        return f"{total // 60}:{total % 60:02d}"

    line = f"Media: the {kind} is {state} at {clock(media.get('at'))} of {clock(media.get('length'))}"
    if media.get("muted"):
        line += ", muted"
    return line


def render_snapshot(where: dict, headings: list, refs: list[dict], total: int, alerts: Optional[list] = None,
                    media: Optional[dict] = None) -> str:
    lines = [f"Page: {where.get('title') or '(no title)'} — {where.get('url', '')}"]
    if media_line(media):
        lines.append(media_line(media))
    if headings:
        lines.append("Headings: " + " | ".join(headings[:5]))
    if alerts:
        lines.append("Alerts: " + " | ".join(alerts[:3]))
    used = sum(len(line) + 1 for line in lines)
    shown = 0
    for r in refs:
        flags = list(r.get("danger") or [])
        if r.get("danger"):
            flags = ["danger", *flags]
        for key in ("secret", "filled", "checked", "disabled"):
            if r.get(key):
                flags.append(key)
        line = f"{r['ref']} {r.get('role', '')} \"{r.get('name', '')}\""
        if r.get("selected"):
            line += f" = \"{r['selected']}\""
        if r.get("href"):
            line += f" -> {_short_link(r['href'])}"
        if flags:
            line += f" [{','.join(dict.fromkeys(flags))}]"
        if used + len(line) + 1 > SNAPSHOT_CHAR_CAP - 60:
            break
        lines.append(line)
        used += len(line) + 1
        shown += 1
    if total > shown:
        lines.append(f"... {total - shown} more elements not shown")
    return "\n".join(lines)


def _bing_target(value: str) -> str:
    import base64

    if not value.startswith("a1"):
        return ""
    body = value[2:]
    try:
        decoded = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return ""
    return decoded if decoded.startswith(("http://", "https://")) else ""


def _same_family(host: str, engine_host: str) -> bool:
    for root, owned in _ENGINE_FAMILIES.items():
        if engine_host == root or engine_host.endswith("." + root):
            return any(host == o or host.endswith("." + o) for o in owned)
    return False


def pick_results(links: list[dict], engine_url: str) -> list[dict]:
    from urllib.parse import parse_qs, unquote, urlsplit

    engine_host = (urlsplit(engine_url).hostname or "").lower()
    seen: set[str] = set()
    out: list[dict] = []
    for link in links:
        href = str(link.get("href", ""))
        try:
            parts = urlsplit(href)
        except ValueError:
            continue
        qs = parse_qs(parts.query)
        target = ""
        if "uddg" in qs:
            target = unquote(qs["uddg"][0])
        elif "u" in qs and (parts.hostname or "").lower().endswith("bing.com"):
            target = _bing_target(qs["u"][0])
            if not target:
                continue
        if target:
            href = target
            try:
                parts = urlsplit(href)
            except ValueError:
                continue
        host = (parts.hostname or "").lower()
        if not net_guard.check(href, allow_blank=False)[0]:
            continue
        if host == engine_host or "duckduckgo." in host or _same_family(host, engine_host):
            continue
        key = href.split("#")[0].rstrip("/")
        text = str(link.get("text", "")).strip()
        if len(text) < 3:
            continue
        if key in seen:
            for row in out:
                if row["url"].split("#")[0].rstrip("/") == key and _looks_like_cite(row["title"]) \
                        and not _looks_like_cite(text):
                    row["title"] = text
            continue
        if len(out) >= _MAX_RESULTS:
            continue
        seen.add(key)
        out.append({"i": len(out) + 1, "title": text, "url": href})
    return out


def _looks_like_cite(text: str) -> bool:
    return "http://" in text or "https://" in text
