"""Parses natural-language file organization requests (A5) into a FileGoal."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from nikki.automation import web_goal

_FOLDER_WORDS = {
    "downloads": "Downloads",
    "download": "Downloads",
    "documents": "Documents",
    "docs": "Documents",
    "desktop": "Desktop",
    "pictures": "Pictures",
    "photos": "Pictures",
}

_EXT_MAP = {
    "pdf": "*.pdf",
    "pdfs": "*.pdf",
    "screenshot": "*screenshot*.png",
    "screenshots": "*screenshot*.png",
    "image": "*.png",
    "images": "*.png",
    "photo": "*.jpg",
    "photos": "*.jpg",
    "text": "*.txt",
    "txt": "*.txt",
    "zip": "*.zip",
    "zips": "*.zip",
}

_UNDO_RE = re.compile(r"^(?:undo\s+(?:that|the\s+last\s+(?:file\s+)?change|last\s+file|it))$", re.IGNORECASE)
_MOVE_RE = re.compile(
    r"^(?:move|put)\s+(?:my\s+|the\s+)?(?P<what>.+?)\s+(?:into|to|in)\s+(?:a\s+|the\s+)?(?P<dest>.+?)(?:\s+folder)?$",
    re.IGNORECASE,
)
_RENAME_DATE_RE = re.compile(
    r"^rename\s+(?:my\s+|the\s+)?(?P<what>.+?)(?:\s+in\s+(?P<src>downloads?|documents?|docs|desktop|pictures))?\s+by\s+date$",
    re.IGNORECASE,
)
_TIDY_RE = re.compile(
    r"^(?:tidy|organize|sort|clean\s+up)\s+(?:my\s+|the\s+)?(?P<src>downloads?|documents?|docs|desktop|pictures)(?:\s+by\s+(?P<by>date|type))?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class FileGoal:
    kind: str  # "move", "rename_by_date", "tidy", "undo"
    source_folder: str = "Downloads"
    target_folder: str = ""
    pattern: str = "*"
    by_date: bool = False
    goal: str = ""
    slots: dict[str, Any] = field(default_factory=dict)


def _folder_name(raw: str, default: str = "Downloads") -> str:
    key = (raw or "").strip().lower()
    return _FOLDER_WORDS.get(key, raw.strip() or default)


def _pattern_for(what: str) -> tuple[str, str]:
    low = (what or "").strip().lower()
    for word, pat in _EXT_MAP.items():
        if re.search(rf"\b{re.escape(word)}\b", low):
            return pat, word
    return "*", ""


def parse(text: str) -> Optional[FileGoal]:
    t = web_goal.clean(text)
    if not t:
        return None
    if _UNDO_RE.match(t):
        return FileGoal(kind="undo", goal=t)
    m = _RENAME_DATE_RE.match(t)
    if m:
        src = _folder_name(m.group("src") or "", "Downloads")
        pat, label = _pattern_for(m.group("what"))
        return FileGoal(
            kind="rename_by_date",
            source_folder=src,
            pattern=pat,
            by_date=True,
            goal=t,
            slots={"source_folder": src, "pattern": pat, "what": label or m.group("what")},
        )
    m = _MOVE_RE.match(t)
    if m:
        what = m.group("what").strip()
        dest_raw = m.group("dest").strip()
        pat, label = _pattern_for(what)
        if not label and not any(w in what.lower() for w in ("file", "files", "item", "items")):
            return None
        src = "Desktop" if "screenshot" in what.lower() else "Downloads"
        dest = _folder_name(dest_raw, "")
        if dest_raw.lower() in ("folder", "a folder", "new folder"):
            dest = f"{src}/Screenshots" if "screenshot" in what.lower() else f"{src}/Sorted"
        return FileGoal(
            kind="move",
            source_folder=src,
            target_folder=dest,
            pattern=pat,
            goal=t,
            slots={"source_folder": src, "target_folder": dest, "pattern": pat},
        )
    m = _TIDY_RE.match(t)
    if m:
        src = _folder_name(m.group("src"), "Downloads")
        by_date = (m.group("by") or "").lower() == "date"
        return FileGoal(
            kind="tidy",
            source_folder=src,
            by_date=by_date,
            goal=t,
            slots={"source_folder": src, "by_date": by_date},
        )
    return None
