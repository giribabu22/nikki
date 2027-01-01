"""Chrome/Edge Native Messaging stdio host for Nikki's optional MV3 extension.

Reads 4-byte little-endian length-prefixed JSON messages on stdin, writes
length-prefixed JSON replies on stdout, and relays authenticated NDJSON
envelopes to Nikki's loopback `BrowserBridgeServer` (`data/browser_bridge.json`).
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any, BinaryIO, Optional

from nikki.agent.browser_bridge import (
    PROTOCOL_VERSION,
    default_discovery_path,
    read_native_message,
    write_native_message,
)


class NativeMessagingRelay:
    """Bidirectional relay between Chrome Native Messaging stdio and Nikki loopback TCP."""

    def __init__(
        self,
        in_stream: BinaryIO,
        out_stream: BinaryIO,
        discovery_path: Optional[Path] = None,
    ) -> None:
        self._in = in_stream
        self._out = out_stream
        self._out_lock = threading.Lock()
        self._discovery = discovery_path or default_discovery_path()
        self._stop = threading.Event()
        self._sock: Optional[socket.socket] = None

    def _emit(self, payload: dict[str, Any]) -> None:
        with self._out_lock:
            write_native_message(self._out, payload)

    def _connect_nikki(self) -> Optional[socket.socket]:
        try:
            info = json.loads(self._discovery.read_text(encoding="utf-8"))
            port = int(info["port"])
            token = str(info["token"])
            if not (1 <= port <= 65535) or not token:
                return None
        except Exception:
            return None
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=2.0)
            auth = json.dumps({"type": "auth", "token": token}, separators=(",", ":")) + "\n"
            sock.sendall(auth.encode("utf-8"))
            reader = sock.makefile("r", encoding="utf-8", errors="strict")
            resp_line = reader.readline(8192)
            reader.close()
            resp = json.loads(resp_line) if resp_line else {}
            if not resp.get("ok"):
                sock.close()
                return None
            sock.settimeout(None)
            return sock
        except Exception:
            return None

    def _tcp_reader(self, sock: socket.socket) -> None:
        reader = sock.makefile("r", encoding="utf-8", errors="strict")
        try:
            while not self._stop.is_set():
                line = reader.readline(1024 * 1024 + 1)
                if not line:
                    break
                msg = json.loads(line)
                if isinstance(msg, dict):
                    self._emit(msg)
        except Exception:
            pass
        finally:
            try:
                reader.close()
            except Exception:
                pass
            try:
                sock.close()
            except OSError:
                pass
            if self._sock is sock:
                self._sock = None

    def _ensure_tcp(self) -> None:
        if self._sock is not None:
            return
        sock = self._connect_nikki()
        if sock is not None:
            self._sock = sock
            threading.Thread(
                target=self._tcp_reader,
                args=(sock,),
                name="nikki-nm-tcp-reader",
                daemon=True,
            ).start()

    def run(self) -> int:
        # Read Chrome->Host replies on stdin while polling TCP connection cleanly.
        self._ensure_tcp()
        try:
            while not self._stop.is_set():
                self._ensure_tcp()
                msg = read_native_message(self._in)
                if msg is None:
                    break
                if msg.get("op") == "ping" and self._sock is None:
                    self._emit({
                        "id": str(msg.get("id") or ""),
                        "ok": True,
                        "protocol_version": PROTOCOL_VERSION,
                        "result": {"pong": True, "connected_to_nikki": False},
                    })
                    continue
                sock = self._sock
                if sock is not None:
                    line = json.dumps(msg, separators=(",", ":"), ensure_ascii=False) + "\n"
                    try:
                        sock.sendall(line.encode("utf-8"))
                    except OSError:
                        self._sock = None
                else:
                    time.sleep(0.05)
        except Exception:
            return 1
        finally:
            self._stop.set()
            if self._sock is not None:
                try:
                    self._sock.close()
                except OSError:
                    pass
        return 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Nikki MV3 Browser Bridge Native Messaging host")
    parser.add_argument("--discovery-file", type=Path, default=None)
    args = parser.parse_args(argv)
    relay = NativeMessagingRelay(sys.stdin.buffer, sys.stdout.buffer, args.discovery_file)
    return relay.run()


if __name__ == "__main__":
    raise SystemExit(main())
