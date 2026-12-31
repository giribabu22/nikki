from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field, replace
from typing import Any, Optional

FRESH_S = 30 * 60
QUESTION_S = 5 * 60


@dataclass(frozen=True)
class Work:
    app: str
    hwnd: int
    pid: int
    request: str = ""
    asked: str = ""
    did: str = ""
    state: str = ""
    changes: int = 0
    typed: bool = False
    drawing: bool = False
    marks: tuple[dict[str, Any], ...] = ()
    at: float = field(default_factory=time.monotonic)

    def age(self) -> float:
        return time.monotonic() - self.at


_lock = threading.Lock()
_work: dict[int, Work] = {}
_latest = 0


def remember(work: Work) -> None:
    global _latest
    with _lock:
        _work.pop(work.hwnd, None)
        _work[work.hwnd] = work
        _latest = work.hwnd
        while len(_work) > 12:
            _work.pop(next(iter(_work)))


def of_window(hwnd: int, pid: int = 0) -> Optional[Work]:
    with _lock:
        found = _work.get(int(hwnd or 0))
    return found if found is not None and (not pid or found.pid == pid) else None


def current(max_age: float = FRESH_S) -> Optional[Work]:
    with _lock:
        found = _work.get(_latest)
    return found if found is not None and found.age() <= max_age else None


def question() -> Optional[Work]:
    found = current(QUESTION_S)
    return found if found is not None and found.asked else None


def add_mark(hwnd: int, pid: int, app: str, mark: dict[str, Any], *, request: str = "", did: str = "", changes: int = 1) -> None:
    kept = of_window(hwnd, pid) or Work(app, hwnd, pid)
    remember(replace(kept, request=request or kept.request, did=did or kept.did, state="done", drawing=True, asked="",
                     changes=changes, marks=(*kept.marks, mark)[-12:], at=time.monotonic()))


def answered() -> None:
    with _lock:
        found = _work.get(_latest)
        if found is not None and found.asked:
            _work[_latest] = replace(found, asked="")


def forget(hwnd: int = 0) -> None:
    global _latest
    with _lock:
        if hwnd:
            _work.pop(int(hwnd), None)
        else:
            _work.clear()
        if not hwnd or _latest == hwnd:
            _latest = next(reversed(_work), 0)
