"""Where the agent browser may go: public http(s) only.

Checked on the URL Chromium actually requests (already canonical, so
decimal or hex IP spellings arrive as dotted quads), and for top-level
documents also on what the host name resolves to."""
from __future__ import annotations

import ipaddress
import socket
import urllib.parse

_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa", ".intranet", ".corp")
_LOCAL_HOSTS = frozenset({"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"})
_RESERVED_TLDS = (".test", ".example", ".invalid")


def is_unsafe_ip(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.strip("[]").split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def _host(url: str) -> tuple[str, str]:
    parsed = urllib.parse.urlsplit(str(url or "").strip())
    return parsed.scheme.lower(), (parsed.hostname or "").strip().lower().rstrip(".")


def check(url: str, *, allow_blank: bool = True) -> tuple[bool, str]:
    raw = str(url or "").strip()
    if allow_blank and raw == "about:blank":
        return True, ""
    try:
        scheme, host = _host(raw)
    except ValueError:
        return False, "That address isn't a valid web address."
    if scheme not in ("http", "https"):
        return False, f"I only open http and https pages, not '{scheme or 'that'}' links."
    if not host:
        return False, "That address has no site name."
    if host in _LOCAL_HOSTS or host.endswith(_LOCAL_SUFFIXES):
        return False, f"'{host}' is on your own computer or network, so I won't open it."
    if is_unsafe_ip(host):
        return False, f"'{host}' is a private or local address, so I won't open it."
    return True, ""


def check_dns(url: str) -> tuple[bool, str]:
    try:
        _scheme, host = _host(url)
    except ValueError:
        return False, "That address isn't a valid web address."
    if not host or host.endswith(_RESERVED_TLDS):
        return True, ""
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError, OSError):
        return True, ""
    for info in infos:
        if is_unsafe_ip(str(info[4][0])):
            return False, f"'{host}' points at a private or local address, so I won't open it."
    return True, ""


def origin(url: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(str(url or ""))
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return ""
    return f"{parsed.scheme}://{parsed.hostname.lower()}"
