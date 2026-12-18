"""Where the agent's web searches come from: the agent browser's search page
(the default), the Brave Search API, or a SearXNG instance. API results never
open a search page, so there is no human check to run into.

The choice lives in data/search_provider.json, read on every search, so the
browser server process sees a change without a restart. The Brave key stays
in the encrypted store."""
from __future__ import annotations

import json
import logging
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from nikki.agent import net_guard

log = logging.getLogger(__name__)

PROVIDERS = ("browser", "brave", "searxng")
LABELS = {"browser": "My browser's search page", "brave": "Brave Search API", "searxng": "SearXNG"}
BRAVE_KEY = "BRAVE_SEARCH_API_KEY"
BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
MAX_RESULTS = 8
_SNIPPET = 200
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class SearchError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class SearchConfig:
    provider: str = "browser"
    searxng_url: str = ""

    def uses_api(self) -> bool:
        return self.provider in ("brave", "searxng")


def config_path() -> Path:
    from nikki.core.config import DATA_DIR

    return DATA_DIR / "search_provider.json"


def clean_searxng_url(value: Any) -> str:
    raw = str(value or "").strip().rstrip("/")
    if not raw:
        return ""
    try:
        parts = urllib.parse.urlsplit(raw)
    except ValueError:
        return ""
    host = (parts.hostname or "").lower()
    if parts.scheme == "https" and host:
        return raw
    if parts.scheme == "http" and host in _LOCAL_HOSTS:
        return raw
    return ""


def parse_config(data: Any) -> SearchConfig:
    if not isinstance(data, dict):
        return SearchConfig()
    provider = str(data.get("provider") or "browser").strip().lower()
    if provider not in PROVIDERS:
        provider = "browser"
    return SearchConfig(provider, clean_searxng_url(data.get("searxng_url")))


def load_config(path: Optional[Path] = None) -> SearchConfig:
    p = Path(path) if path else config_path()
    try:
        return parse_config(json.loads(p.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return SearchConfig()
    except (OSError, ValueError) as exc:
        log.warning("search settings unreadable (%s); using the browser", exc)
        return SearchConfig()


def save_config(cfg: SearchConfig, path: Optional[Path] = None) -> Path:
    p = Path(path) if path else config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps({"provider": cfg.provider, "searxng_url": cfg.searxng_url}, indent=2), encoding="utf-8")
    tmp.replace(p)
    return p


def brave_key() -> str:
    from nikki.core import keystore

    return (keystore.get_secret(BRAVE_KEY) or "").strip()


def set_brave_key(value: str) -> bool:
    from nikki.core import keystore

    return keystore.set_secret(BRAVE_KEY, str(value or "").strip())


def _results(items: list[dict], title_key: str, url_key: str, text_key: str) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url = str(item.get(url_key) or "").strip()
        title = " ".join(str(item.get(title_key) or "").split())
        if not url or len(title) < 2 or not net_guard.check(url, allow_blank=False)[0]:
            continue
        key = url.split("#")[0].rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        snippet = " ".join(str(item.get(text_key) or "").split())[:_SNIPPET]
        out.append({"i": len(out) + 1, "title": title[:160], "url": url, "snippet": snippet})
        if len(out) >= MAX_RESULTS:
            break
    return out


def _get_json(get: Callable[..., Any], url: str, what: str, **kwargs: Any) -> dict:
    from nikki.core.permissions import lookup_allowed

    if not lookup_allowed():
        raise SearchError("permission_denied", "Enable 'Look things up online' in Nikki Hub Settings.")
    try:
        resp = get(url, timeout=10, **kwargs)
    except Exception as exc:
        raise SearchError("search_unreachable", f"I couldn't reach {what} ({type(exc).__name__}).") from exc
    status = int(getattr(resp, "status_code", 0) or 0)
    if status in (401, 403):
        raise SearchError("search_refused", f"{what} turned the request away (HTTP {status}). Check the key or settings.")
    if status == 429:
        raise SearchError("search_limited", f"{what} says I've searched too often for now (HTTP 429).")
    if status >= 400:
        raise SearchError("search_refused", f"{what} answered HTTP {status}.")
    try:
        data = resp.json()
    except ValueError as exc:
        raise SearchError("search_bad_reply", f"{what} didn't send search results back.") from exc
    return data if isinstance(data, dict) else {}


def api_search(query: str, cfg: Optional[SearchConfig] = None, *, get: Optional[Callable[..., Any]] = None,
               key: Optional[str] = None) -> list[dict]:
    q = str(query or "").strip()
    if not q:
        raise SearchError("empty_query", "Search for what?")
    cfg = cfg or load_config()
    if get is None:
        import requests

        get = requests.get
    if cfg.provider == "brave":
        token = key if key is not None else brave_key()
        if not token:
            raise SearchError("no_key", "Brave search needs an API key. Add it in Hub, Tasks, Web search.")
        data = _get_json(get, BRAVE_URL, "Brave Search",
                         params={"q": q, "count": MAX_RESULTS},
                         headers={"Accept": "application/json", "X-Subscription-Token": token})
        return _results(list((data.get("web") or {}).get("results") or []), "title", "url", "description")
    if cfg.provider == "searxng":
        if not cfg.searxng_url:
            raise SearchError("no_url", "SearXNG needs its address (https, or http on this PC). Add it in Hub, Tasks, Web search.")
        data = _get_json(get, f"{cfg.searxng_url}/search", "SearXNG", params={"q": q, "format": "json"})
        return _results(list(data.get("results") or []), "title", "url", "content")
    raise SearchError("not_api", "Searches go through the browser.")
