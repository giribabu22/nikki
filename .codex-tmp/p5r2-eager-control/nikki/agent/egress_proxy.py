"""A tiny forward proxy every agent-browser request goes through.

Playwright routes don't see redirect hops, so a public page that
redirects to http://192.168.1.1/ would reach the router. Here every
connection (CONNECT tunnels for https and websockets, absolute-URI
requests for plain http) is checked first: local names and private,
loopback or link-local addresses are refused, and the connection goes
to the exact address that was checked, so a DNS answer can't change
between the check and the connect."""
from __future__ import annotations

import asyncio
import base64
import hmac
import socket
from typing import Callable, Optional

from nikki.agent import net_guard

_HEAD_LIMIT = 64 * 1024
_CONNECT_TIMEOUT_S = 15.0
_PIPE_CHUNK = 64 * 1024


def _dual_stack_socket() -> socket.socket:
    sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("::", 0))
        sock.listen(128)
        sock.setblocking(False)
        return sock
    except Exception:
        sock.close()
        raise


class EgressProxy:
    def __init__(
        self,
        on_block: Optional[Callable[[str, str], None]] = None,
        resolve_dns: bool = True,
        *,
        host: str = "127.0.0.1",
        auth: Optional[tuple[str, str]] = None,
        local_peers_only: bool = False,
    ) -> None:
        self.on_block = on_block
        self.resolve_dns = resolve_dns
        self.host = host or "127.0.0.1"
        self._local_peers_only = bool(local_peers_only)
        self._expected_auth: Optional[str] = None
        if auth is not None:
            raw = f"{auth[0]}:{auth[1]}".encode("utf-8")
            self._expected_auth = f"Basic {base64.b64encode(raw).decode('ascii')}"
        self.blocked: list[tuple[str, str]] = []
        self._server: Optional[asyncio.base_events.Server] = None
        self.port = 0

    @property
    def url(self) -> str:
        host = "127.0.0.1" if self.host in ("0.0.0.0", "::") else self.host
        return f"http://{host}:{self.port}"

    async def start(self) -> int:
        if self.host == "::":
            try:
                sock = _dual_stack_socket()
            except OSError:
                self._server = await asyncio.start_server(self._handle, "0.0.0.0", 0)
                self.port = self._server.sockets[0].getsockname()[1]
                return self.port
            self._server = await asyncio.start_server(self._handle, sock=sock)
            self.port = sock.getsockname()[1]
            return self.port
        self._server = await asyncio.start_server(self._handle, self.host, 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self.port

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), 2.0)
            except Exception:
                pass
        self._server = None

    def _block(self, host: str, reason: str) -> None:
        self.blocked.append((host, reason))
        del self.blocked[:-20]
        if self.on_block is not None:
            try:
                self.on_block(host, reason)
            except Exception:
                pass

    async def resolve(self, host: str, port: int) -> tuple[Optional[str], str]:
        ok, reason = net_guard.check(f"http://{host}/", allow_blank=False)
        if not ok:
            return None, reason
        literal = host.strip("[]")
        if net_guard.is_unsafe_ip(literal):
            return None, f"'{host}' is a private or local address, so I won't open it."
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(literal, port, type=socket.SOCK_STREAM)
        except (socket.gaierror, OSError):
            return None, f"Couldn't find '{host}'."
        addrs = [str(i[4][0]) for i in infos]
        if self.resolve_dns and any(net_guard.is_unsafe_ip(a) for a in addrs):
            return None, f"'{host}' points at a private or local address, so I won't open it."
        return (addrs[0] if addrs else None), ""

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._local_peers_only:
            peer = writer.get_extra_info("peername")
            peer_ip = str(peer[0]) if isinstance(peer, (tuple, list)) and peer else ""
            if not peer_ip or not net_guard.is_unsafe_ip(peer_ip):
                await self._reply(writer, 403, "Forbidden")
                return
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 30.0)
        except Exception:
            writer.close()
            return
        if len(head) > _HEAD_LIMIT:
            await self._reply(writer, 431, "Request header too large")
            return
        lines = head.decode("latin-1").split("\r\n")
        try:
            method, target, version = lines[0].split(" ", 2)
        except ValueError:
            await self._reply(writer, 400, "Bad request")
            return
        if self._expected_auth is not None:
            auth_val = ""
            for h in lines[1:]:
                if h.lower().startswith("proxy-authorization:"):
                    auth_val = h.split(":", 1)[1].strip()
                    break
            if not hmac.compare_digest(auth_val, self._expected_auth):
                await self._reply(
                    writer,
                    407,
                    "Proxy Authentication Required",
                    extra_headers=('Proxy-Authenticate: Basic realm="Nikki"',),
                )
                return
        if method.upper() == "CONNECT":
            await self._tunnel(target, reader, writer)
        else:
            await self._forward(method, target, version, lines[1:], reader, writer)

    async def _reply(
        self,
        writer: asyncio.StreamWriter,
        code: int,
        text: str,
        *,
        extra_headers: tuple[str, ...] = (),
    ) -> None:
        body = text.encode("utf-8")
        headers = [
            f"HTTP/1.1 {code} {text}",
            *extra_headers,
            "Content-Type: text/plain; charset=utf-8",
            f"Content-Length: {len(body)}",
            "Connection: close",
        ]
        writer.write(("\r\n".join(headers) + "\r\n\r\n").encode("latin-1") + body)
        try:
            await writer.drain()
        except Exception:
            pass
        writer.close()

    async def _open(self, host: str, port: int, writer: asyncio.StreamWriter):
        addr, reason = await self.resolve(host, port)
        if addr is None:
            self._block(host, reason)
            await self._reply(writer, 403, f"Blocked by Nikki: {reason}")
            return None
        try:
            return await asyncio.wait_for(asyncio.open_connection(addr, port), _CONNECT_TIMEOUT_S)
        except Exception:
            await self._reply(writer, 502, "Could not connect")
            return None

    async def _tunnel(self, target: str, reader, writer) -> None:
        host, _, port_s = target.rpartition(":")
        try:
            port = int(port_s)
        except ValueError:
            await self._reply(writer, 400, "Bad CONNECT target")
            return
        upstream = await self._open(host, port, writer)
        if upstream is None:
            return
        up_reader, up_writer = upstream
        writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await writer.drain()
        await self._pipe_both(reader, writer, up_reader, up_writer)

    async def _forward(self, method, target, version, header_lines, reader, writer) -> None:
        from urllib.parse import urlsplit

        try:
            parts = urlsplit(target)
        except ValueError:
            await self._reply(writer, 400, "Bad request target")
            return
        if parts.scheme != "http" or not parts.hostname:
            await self._reply(writer, 400, "Only absolute http:// targets")
            return
        port = parts.port or 80
        upstream = await self._open(parts.hostname, port, writer)
        if upstream is None:
            return
        up_reader, up_writer = upstream
        path = parts.path or "/"
        if parts.query:
            path += f"?{parts.query}"
        kept = [h for h in header_lines if h and not h.lower().startswith(("proxy-", "connection:"))]
        kept.append("Connection: close")
        up_writer.write(f"{method} {path} {version}\r\n".encode("latin-1") + "\r\n".join(kept).encode("latin-1") + b"\r\n\r\n")
        await self._pipe_both(reader, writer, up_reader, up_writer)

    async def _pipe_both(self, a_reader, a_writer, b_reader, b_writer) -> None:
        async def pipe(src, dst) -> None:
            try:
                while True:
                    chunk = await src.read(_PIPE_CHUNK)
                    if not chunk:
                        break
                    dst.write(chunk)
                    await dst.drain()
            except Exception:
                pass
            finally:
                try:
                    dst.close()
                except Exception:
                    pass

        await asyncio.gather(pipe(a_reader, b_writer), pipe(b_reader, a_writer))
