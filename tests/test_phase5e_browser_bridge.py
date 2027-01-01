"""Unit and loopback integration tests for Phase 5E MV3 Browser Bridge."""

from __future__ import annotations

import io
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from nikki.agent import browser_bridge as bb
from nikki.agent import gateway
from nikki.agent import user_browser as ub
from nikki.agent.agent_common import AgentError
from nikki.agent.browser_bridge_host import NativeMessagingRelay
from nikki.agent.policy import classify
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionClass, AgentAction


def test_strip_url_and_blocked_page_parity():
    assert (
        bb.strip_url("https://user:pw@example.org/path?q=chair&token=abc&api_key=123#frag")
        == "https://example.org/path?q=chair&token=%5Bredacted%5D&api_key=%5Bredacted%5D"
    )
    assert bb.strip_url("chrome://settings") == "chrome://[blocked]"
    assert bb.is_blocked_page("http://127.0.0.1:8080/")[0] is True
    assert bb.is_blocked_page("https://example.org/login")[0] is True
    assert bb.is_blocked_page("https://example.org/dashboard", "Two-Factor Verification")[0] is True
    assert bb.is_blocked_page("https://example.org/form", "Feedback", has_password_input=True)[0] is True
    assert bb.is_blocked_page("https://example.org/catalog", "Desk Lamps", False) == (False, "")


def test_native_messaging_framing_roundtrip_and_bounds():
    buf = io.BytesIO()
    bb.write_native_message(buf, {"id": "1", "op": "ping", "args": {}})
    buf.seek(0)
    assert bb.read_native_message(buf) == {"id": "1", "op": "ping", "args": {}}
    assert bb.read_native_message(buf) is None

    bad = io.BytesIO(struct.pack("<I", 0))
    with pytest.raises(ValueError):
        bb.read_native_message(bad)

    huge = io.BytesIO(struct.pack("<I", bb.MAX_NATIVE_MSG_BYTES + 1))
    with pytest.raises(ValueError):
        bb.read_native_message(huge)

    trunc = io.BytesIO(b"\x05\x00")
    with pytest.raises(ValueError):
        bb.read_native_message(trunc)


def test_manifest_builder_and_temp_profile_cdp_guards(tmp_path: Path):
    ext_id = "a" * 32
    host_path = tmp_path / "host.sh"
    manifest = bb.build_native_host_manifest(host_path, [ext_id])
    assert manifest["name"] == bb.DEFAULT_HOST_NAME
    assert manifest["allowed_origins"] == [f"chrome-extension://{ext_id}/"]

    with pytest.raises(ValueError):
        bb.build_native_host_manifest(host_path, ["*"])
    with pytest.raises(ValueError):
        bb.build_native_host_manifest("relative/host.sh", [ext_id])

    cdp_args = bb.temp_profile_cdp_args(tmp_path / "anon-profile", port=9222)
    assert f"--user-data-dir={(tmp_path / 'anon-profile').resolve()}" in cdp_args
    assert "--remote-debugging-port=9222" in cdp_args
    with pytest.raises(ValueError):
        bb.temp_profile_cdp_args("/home/user/.config/google-chrome/default")


def test_loopback_server_rejects_bad_token_and_relays_authenticated_calls(tmp_path: Path):
    disc = tmp_path / "browser_bridge.json"
    srv = bb.BrowserBridgeServer(discovery_path=disc)
    port = srv.start()
    try:
        assert disc.exists()
        # Reject unauthorized loopback client.
        with socket.create_connection(("127.0.0.1", port), timeout=2.0) as bad:
            bad.sendall(b'{"type":"auth","token":"wrong"}\n')
            resp = json.loads(bad.recv(4096).decode("utf-8"))
            assert resp["ok"] is False
            assert resp["error"]["code"] == "unauthorized"

        # Simulate Chrome Native Messaging stdio pipes connected to NativeMessagingRelay.
        c2h_r, c2h_w = os.pipe()
        h2c_r, h2c_w = os.pipe()
        relay = NativeMessagingRelay(os.fdopen(c2h_r, "rb"), os.fdopen(h2c_w, "wb"), disc)
        relay_thread = threading.Thread(target=relay.run, daemon=True)
        relay_thread.start()

        deadline = time.monotonic() + 2.0
        while not srv.connected and time.monotonic() < deadline:
            time.sleep(0.02)
        assert srv.connected

        chrome_in = os.fdopen(h2c_r, "rb")
        chrome_out = os.fdopen(c2h_w, "wb")

        def fake_extension():
            req = bb.read_native_message(chrome_in)
            assert req is not None and req["op"] == "snapshot"
            bb.write_native_message(
                chrome_out,
                {
                    "id": req["id"],
                    "ok": True,
                    "protocol_version": "1",
                    "result": {
                        "url": "https://example.org/app",
                        "title": "Demo SPA",
                        "nodes": [{"id": "e1", "role": "btn", "name": "Open menu", "in_shadow_dom": True}],
                    },
                },
            )

        ext_t = threading.Thread(target=fake_extension, daemon=True)
        ext_t.start()
        snap = srv.call("snapshot", {}, timeout_s=2.0)
        assert snap["title"] == "Demo SPA"
        assert snap["nodes"][0]["in_shadow_dom"] is True

        ext_t.join(timeout=2.0)
        chrome_out.close()
        chrome_in.close()
        relay_thread.join(timeout=2.0)
    finally:
        srv.close()
    assert not disc.exists()


def test_user_browser_routes_to_bridge_enforces_submit_guard_and_falls_back():
    calls = []

    class _FakeBridge:
        connected = True

        def call(self, op, args, timeout_s=5.0):
            calls.append((op, dict(args)))
            if op == "snapshot":
                return {
                    "url": "https://example.org/shop",
                    "title": "Shop",
                    "blocked": False,
                    "nodes": [
                        {"id": "e1", "role": "btn", "name": "Continue", "is_submit": True, "is_risky": True, "in_shadow_dom": True},
                        {"id": "e2", "role": "edit", "name": "[protected]", "is_protected": True},
                    ],
                }
            if op == "page_input":
                if not args.get("allow_submit"):
                    raise AgentError("submit_guarded", "Submit requires explicit approval.")
                return {"sent": True, "verified": True}
            return {"ok": True}

    bridge = _FakeBridge()
    adapter = ub.UserBrowserAdapter(bridge=bridge)
    assert adapter.context()["mode"] == "extension"

    snap = adapter.snapshot()
    assert snap.ok and snap.data["mode"] == "extension"
    assert snap.data["refs"][0]["is_submit"] is True
    assert snap.data["refs"][0]["in_shadow_dom"] is True

    info, _ = adapter.inspect("e1")
    pol = classify(AgentAction("user_browser", "mybrowser_click", {"ref": "e1"}), info, policy=AgentPolicy(desktop_needs_approval=False))
    assert pol.allowed and pol.needs_approval and pol.action_class == ActionClass.CONSEQUENTIAL

    pwd_info, _ = adapter.inspect("e2")
    pwd_pol = classify(AgentAction("user_browser", "mybrowser_type", {"ref": "e2", "text": "pw"}), pwd_info, policy=AgentPolicy())
    assert not pwd_pol.allowed and pwd_pol.category == "secret_field"

    # Tampered allow_submit without Gateway active approval proof is ignored (fails closed).
    blocked = adapter.call(AgentAction("user_browser", "mybrowser_click", {"ref": "e1", "allow_submit": True}))
    assert not blocked.ok and blocked.error == "submit_guarded"

    # With Gateway-bound approval token, allow_submit passes through.
    action = AgentAction("user_browser", "mybrowser_click", {"ref": "e1", "allow_submit": True})
    token = gateway._ACTIVE_APPROVAL.set(("apr-1", "user_browser", "mybrowser_click", gateway._action_args_key(action.args)))
    try:
        approved = adapter.call(action)
    finally:
        gateway._ACTIVE_APPROVAL.reset(token)
    assert approved.ok and approved.data["mode"] == "extension"

    # Disconnecting the bridge falls back cleanly to zero-install UIA mode.
    bridge.connected = False
    assert adapter.context()["mode"] == "uia"


def test_register_script_dry_run_and_write(tmp_path: Path):
    script = Path(__file__).resolve().parents[1] / "scripts" / "register_browser_bridge.py"
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    ext_id = "b" * 32
    out_dir = tmp_path / "reg"

    dry = subprocess.run(
        [sys.executable, str(script), "--extension-id", ext_id, "--output-dir", str(out_dir)],
        capture_output=True, text=True, check=True, env=env,
    )
    assert "Dry run only" in dry.stdout
    assert not out_dir.exists()

    wrote = subprocess.run(
        [sys.executable, str(script), "--extension-id", ext_id, "--output-dir", str(out_dir), "--write"],
        capture_output=True, text=True, check=True, env=env,
    )
    assert "Wrote" in wrote.stdout
    manifest = json.loads((out_dir / f"{bb.DEFAULT_HOST_NAME}.json").read_text(encoding="utf-8"))
    assert manifest["allowed_origins"] == [f"chrome-extension://{ext_id}/"]
