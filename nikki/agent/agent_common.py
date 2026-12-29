from __future__ import annotations

import os
import re
from pathlib import Path

from nikki.agent import net_guard

DEFAULT_SEARCH_URL = "https://html.duckduckgo.com/html/?q={q}"
FALLBACK_SEARCH_URLS = (
    "https://www.bing.com/search?q={q}",
    "https://search.brave.com/search?q={q}",
)
_ENGINE_FAMILIES = {
    "duckduckgo.com": ("duckduckgo.com",),
    "bing.com": ("bing.com", "microsoft.com", "msn.com"),
    "brave.com": ("brave.com", "brave.app"),
}
_MAX_RESULTS = 8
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
_BAD_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = frozenset({"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))})


class AgentError(RuntimeError):
    """A refusal or failure the model should hear about, with a stable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def downloads_dir() -> Path:
    raw = os.getenv("NIKKI_AGENT_DOWNLOADS_DIR", "").strip()
    return Path(raw) if raw else Path.home() / "Downloads" / "NikkiDownloads"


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


def normalize_url(target: str) -> str:
    t = str(target or "").strip()
    if not t or "://" in t or _SCHEME_RE.match(t):
        return t
    return f"https://{t}"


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
