"""To-do and notes capture store (Phase 3).

Thread-safe, atomic JSON persistence (`data/notes.json`), pure phrase parsers
for voice capture ("note this down...", "add ... to my to-do list", "mark ...
done"), and bus notification (`notes_updated`) so the Day View & Notes window
stays synchronized automatically.
"""
from __future__ import annotations

import re
import threading
import uuid
from datetime import datetime
from pathlib import Path

from nikki.core import config
from nikki.core.save import load_json, save_json_atomic

NOTES_FILE = config.NOTES_FILE

# Optional per-to-do fields a plan uses (see nikki/mind/tasks.py).
TASK_FIELDS = ("priority", "estimate_min", "due", "project", "carried_over", "strike_day")

_NOTE_PREFIX_RE = re.compile(
    r"^(?:please\s+)?(?:can you\s+|could you\s+)?"
    r"(?:note\s+(?:this|that)\s+down|take\s+a\s+note|make\s+a\s+note|"
    r"add\s+(?:a\s+)?note|jot\s+(?:this\s+|that\s+)?down|write\s+(?:this\s+|that\s+)?down)"
    r"(?:\s*[:\-]\s*|\s+(?:that|about)\s+|\s+)?(.*)$",
    re.IGNORECASE,
)

_TODO_LIST_RE = re.compile(
    r"^(?:please\s+)?(?:add|put)\s+(.+?)\s+(?:to|on)\s+(?:my\s+)?to[\s-]?do(?:\s+list)?[.!?]*$",
    re.IGNORECASE,
)

_TODO_PREFIX_RE = re.compile(
    r"^(?:please\s+)?(?:add\s+(?:a\s+)?)?(?:to[\s-]?do(?:\s+item)?)\s*(?::|-|\s+)?(.*)$",
    re.IGNORECASE,
)

_DONE_RE = re.compile(
    r"^(?:please\s+)?(?:(?:mark|set)\s+(.+?)\s+(?:as\s+)?done|"
    r"(?:complete|finish|check\s+off|tick\s+off)\s+(?:the\s+)?(?:to[\s-]?do\s+)?(.+?)|"
    r"i(?:'m|\s+am)?\s+(?:just\s+)?(?:finished|completed|done\s+with)\s+(?:the\s+)?(.+?))[.!?]*$",
    re.IGNORECASE,
)


def parse_note_text(text: str) -> str | None:
    """Return extracted note text, '' if bare command without text, or None."""
    cleaned = (text or "").strip()
    m = _NOTE_PREFIX_RE.match(cleaned)
    if not m:
        return None
    body = m.group(1).strip().strip('"').strip()
    return body


def parse_todo_text(text: str) -> str | None:
    """Return extracted to-do text, '' if bare command without text, or None."""
    cleaned = (text or "").strip()
    m_list = _TODO_LIST_RE.match(cleaned)
    if m_list:
        return m_list.group(1).strip().strip('"').strip()
    m_pref = _TODO_PREFIX_RE.match(cleaned)
    if m_pref:
        return m_pref.group(1).strip().strip('"').strip()
    return None


def parse_finished_claim(text: str) -> str | None:
    """The thing from "I finished X" / "I'm done with X" (not "mark X done"), or None."""
    m = _DONE_RE.match((text or "").strip())
    claim = (m.group(3) or "").strip().strip('"').strip() if m else ""
    return None if not claim or claim.lower().startswith("my goal") else claim


def parse_complete_todo(text: str) -> str | None:
    """Return target query to mark a to-do done, or None."""
    cleaned = (text or "").strip()
    m = _DONE_RE.match(cleaned)
    if not m:
        return None
    target = (m.group(1) or m.group(2) or m.group(3) or "").strip().strip('"').strip()
    if target.lower().startswith("my goal"):
        return None  # a goal, not a to-do
    return target or None


class NotesStore:
    def __init__(self, path: Path | None = None) -> None:
        self._path = Path(path) if path is not None else NOTES_FILE
        self._lock = threading.Lock()
        self._bus = None
        self._items: list[dict] = self._load()

    def attach_bus(self, bus) -> None:
        self._bus = bus

    def _publish(self, event: str, **payload) -> None:
        if self._bus is not None:
            self._bus.publish(event, **payload)

    def _load(self) -> list[dict]:
        data = load_json(self._path, [])
        if not isinstance(data, list):
            return []
        return [item for item in data if isinstance(item, dict) and item.get("text")]

    def _save(self) -> None:
        save_json_atomic(self._path, self._items)

    def add_note(self, text: str) -> dict:
        return self._add("note", text)

    def add_todo(self, text: str, **attrs) -> dict:
        """A to-do, optionally with the task fields nikki/mind/tasks.py reads
        (priority, estimate_min, due, project)."""
        return self._add("todo", text, attrs)

    def update_todo(self, item_id: str, **fields) -> dict | None:
        """Set task fields on an open or finished to-do; None values clear them."""
        key = (item_id or "").strip()
        with self._lock:
            for item in self._items:
                if item.get("kind") == "todo" and item.get("id") == key:
                    for name, value in fields.items():
                        if name not in TASK_FIELDS:
                            continue
                        if value is None:
                            item.pop(name, None)
                        else:
                            item[name] = value
                    self._save()
                    snapshot = dict(item)
                    break
            else:
                return None
        self._publish("notes_updated", kind="todo", action="updated", id=key)
        return snapshot

    def _add(self, kind: str, text: str, attrs: dict | None = None) -> dict:
        cleaned = " ".join((text or "").split()).strip()
        if not cleaned:
            raise ValueError("Item text must not be empty")
        entry = {
            "id": uuid.uuid4().hex[:10],
            "kind": kind,
            "text": cleaned,
            "done": False,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "done_at": None,
        }
        entry.update({k: v for k, v in (attrs or {}).items() if k in TASK_FIELDS and v is not None})
        with self._lock:
            self._items.append(entry)
            self._save()
        self._publish("notes_updated", kind=kind, action="added", id=entry["id"])
        return dict(entry)

    def list_items(self, kind: str | None = None, include_done: bool = True) -> list[dict]:
        with self._lock:
            out = [
                dict(item)
                for item in self._items
                if (kind is None or item.get("kind") == kind) and (include_done or not item.get("done"))
            ]
        return out

    def pending_todos(self) -> list[dict]:
        return self.list_items(kind="todo", include_done=False)

    def notes(self) -> list[dict]:
        return self.list_items(kind="note", include_done=True)

    def complete_todo(self, item_id_or_query: str) -> dict | None:
        key = (item_id_or_query or "").strip()
        if not key:
            return None
        low = key.lower()
        updated = None
        with self._lock:
            for item in self._items:
                if item.get("kind") == "todo" and item.get("id") == key and not item.get("done"):
                    updated = item
                    break
            if updated is None:
                for item in reversed(self._items):
                    if item.get("kind") == "todo" and not item.get("done") and low in item.get("text", "").lower():
                        updated = item
                        break
            if updated is None:
                return None
            updated["done"] = True
            updated["done_at"] = datetime.now().isoformat(timespec="seconds")
            self._save()
            snapshot = dict(updated)
        self._publish("notes_updated", kind="todo", action="completed", id=snapshot["id"])
        return snapshot

    def reopen_todo(self, item_id: str) -> dict | None:
        key = (item_id or "").strip()
        updated = None
        with self._lock:
            for item in self._items:
                if item.get("kind") == "todo" and item.get("id") == key:
                    item["done"] = False
                    item["done_at"] = None
                    updated = dict(item)
                    self._save()
                    break
        if updated is not None:
            self._publish("notes_updated", kind="todo", action="reopened", id=updated["id"])
        return updated

    def remove(self, item_id: str) -> bool:
        key = (item_id or "").strip()
        removed_kind = None
        with self._lock:
            for idx, item in enumerate(self._items):
                if item.get("id") == key:
                    removed_kind = item.get("kind")
                    del self._items[idx]
                    self._save()
                    break
        if removed_kind is not None:
            self._publish("notes_updated", kind=removed_kind, action="removed", id=key)
            return True
        return False

    def clear_done(self) -> int:
        with self._lock:
            before = len(self._items)
            self._items = [i for i in self._items if not (i.get("kind") == "todo" and i.get("done"))]
            removed = before - len(self._items)
            if removed:
                self._save()
        if removed:
            self._publish("notes_updated", kind="todo", action="cleared_done")
        return removed
