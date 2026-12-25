"""Bounded, thread-safe requests.Session pool keyed by host/origin."""
from __future__ import annotations

import atexit
import threading
from collections import OrderedDict
from contextlib import suppress

import requests
from requests.adapters import HTTPAdapter

DEFAULT_MAX_SESSIONS = 8
DEFAULT_POOL_CONNECTIONS = 4
DEFAULT_POOL_MAXSIZE = 4

_lock = threading.Lock()
_sessions: OrderedDict[str, requests.Session] = OrderedDict()


def _normalize_key(key: str) -> str:
    return (key or "").strip().lower() or "default"


def _build_session(
    *,
    pool_connections: int = DEFAULT_POOL_CONNECTIONS,
    pool_maxsize: int = DEFAULT_POOL_MAXSIZE,
) -> requests.Session:
    session = requests.Session()
    adapter = HTTPAdapter(
        pool_connections=max(1, int(pool_connections)),
        pool_maxsize=max(1, int(pool_maxsize)),
    )
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session


def _close_quietly(session: requests.Session) -> None:
    with suppress(Exception):
        session.close()


def get_session(
    key: str,
    *,
    max_sessions: int = DEFAULT_MAX_SESSIONS,
    pool_connections: int = DEFAULT_POOL_CONNECTIONS,
    pool_maxsize: int = DEFAULT_POOL_MAXSIZE,
) -> requests.Session:
    """Return a reusable Session for *key*, evicting the oldest entry if full."""
    norm_key = _normalize_key(key)
    cap = max(1, int(max_sessions))
    evicted: list[requests.Session] = []

    with _lock:
        existing = _sessions.get(norm_key)
        if existing is not None:
            _sessions.move_to_end(norm_key)
            return existing

        while len(_sessions) >= cap:
            _, old = _sessions.popitem(last=False)
            evicted.append(old)

        session = _build_session(
            pool_connections=pool_connections,
            pool_maxsize=pool_maxsize,
        )
        _sessions[norm_key] = session

    for old in evicted:
        _close_quietly(old)
    return session


def close_session(key: str) -> bool:
    """Close and remove the pooled session for *key*. Returns True if present."""
    norm_key = _normalize_key(key)
    with _lock:
        session = _sessions.pop(norm_key, None)
    if session is None:
        return False
    _close_quietly(session)
    return True


def close_all() -> int:
    """Close and clear all pooled sessions. Returns the count closed."""
    with _lock:
        sessions = list(_sessions.values())
        _sessions.clear()
    for session in sessions:
        _close_quietly(session)
    return len(sessions)


def pool_size() -> int:
    """Return the current number of cached sessions."""
    with _lock:
        return len(_sessions)


atexit.register(close_all)
