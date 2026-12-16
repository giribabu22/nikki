from __future__ import annotations

import asyncio
from types import SimpleNamespace

from fastapi.testclient import TestClient

from nikki.agent.approvals import ApprovalBroker
from nikki.agent.overlay_tools import OverlayAdapter
from nikki.agent.schemas import ToolOutcome
from nikki.agent.store import AgentStore
from nikki.api import LocalAPIServer, create_app
from nikki.core.audit import AuditLog


class FakeBus:
    def __init__(self) -> None:
        self.handlers: dict[str, list] = {}

    def subscribe(self, event_name: str, cb) -> None:
        self.handlers.setdefault(event_name, []).append(cb)

    def publish(self, event_name: str, **payload) -> None:
        for cb in list(self.handlers.get(event_name, ())):
            cb(**payload)


def _setup_app(tmp_path, *, with_mode_steer=True):
    store = AgentStore(tmp_path / "nikki.db", key=b"k" * 32)
    audit = AuditLog(store.database, key=b"k" * 32)
    broker = ApprovalBroker(store)
    bus = FakeBus()
    calls: list[tuple] = []
    overlay_events: list[tuple[str, dict]] = []

    class FakeRunner:
        def __init__(self, task_id="t-skydive"):
            self.task_id = task_id
            self.active = True
            self.pending_approval = None
            self._listeners = []
            self.adapters = {
                "overlay": OverlayAdapter(
                    bus_publisher=lambda ev, **kw: (overlay_events.append((ev, kw)), bus.publish(ev, **kw))
                )
            }

        def view(self):
            return {"task_id": self.task_id, "status": "running", "steps": []}

        def add_listener(self, fn):
            if fn not in self._listeners:
                self._listeners.append(fn)

    class FakeControl:
        def __init__(self):
            self.runner = FakeRunner()

        def undo_last(self):
            calls.append(("undo_last",))
            return True, "Undid last step."

        if with_mode_steer:
            def steer(self, text, mode="append"):
                calls.append(("steer", text, mode))
                return True, f"Steered ({mode})."
        else:
            def steer(self, text):
                calls.append(("steer", text))
                return True, "Okay, doing that next."

    ctrl = FakeControl()
    app = create_app(
        token="skydive-token",
        store_getter=lambda: store,
        runner_getter=lambda: ctrl.runner,
        broker_getter=lambda: broker,
        audit_getter=lambda: audit,
        control=ctrl,
        bus_getter=lambda: bus,
    )
    return TestClient(app), app, store, bus, ctrl, calls, overlay_events


def test_ws_skydive_commands_and_task_undo_endpoint(tmp_path, monkeypatch):
    from nikki.core import settings

    saved_calls: list[tuple[str, object]] = []
    monkeypatch.setattr(settings, "save", lambda name, val: (saved_calls.append((name, val)), True)[1])

    client, app, store, bus, ctrl, calls, overlay_events = _setup_app(tmp_path, with_mode_steer=True)
    tid = store.create_task("demo skydive", "interactive")
    ctrl.runner.task_id = tid
    hdr = {"Authorization": "Bearer skydive-token"}

    # Auth & 404 checks on /v1/tasks/{task_id}/undo
    assert client.post(f"/v1/tasks/{tid}/undo").status_code == 401
    assert client.post("/v1/tasks/missing-id/undo", headers=hdr).status_code == 404
    r_undo = client.post(f"/v1/tasks/{tid}/undo", headers=hdr)
    assert r_undo.status_code == 200
    assert r_undo.json() == {"ok": True, "message": "Undid last step.", "task_id": tid}

    with client.websocket_connect("/v1/ws?token=skydive-token") as ws:
        assert ws.receive_json()["type"] == "connected"

        # 1. {type: "undo"}
        ws.send_json({"type": "undo", "request_id": "u1"})
        ack = ws.receive_json()
        while ack["type"] != "ack":
            ack = ws.receive_json()
        assert ack == {"type": "ack", "command": "undo", "ok": True, "message": "Undid last step.", "request_id": "u1"}

        # 2. {type: "steer", text, mode: "redirect"}
        ws.send_json({"type": "steer", "text": "check Wikipedia instead", "mode": "redirect"})
        ack = ws.receive_json()
        while ack["type"] != "ack":
            ack = ws.receive_json()
        assert ack["command"] == "steer" and ack["ok"] is True and ack["mode"] == "redirect"

        ws.send_json({"type": "steer", "text": "bad mode", "mode": "invalid"})
        ack = ws.receive_json()
        while ack["type"] != "ack":
            ack = ws.receive_json()
        assert ack["command"] == "steer" and ack["ok"] is False

        # 3. {type: "overlay_clear", id}
        ws.send_json({"type": "overlay_clear", "id": "circle_1"})
        seen = []
        for _ in range(5):
            msg = ws.receive_json()
            seen.append(msg)
            if any(m.get("type") == "ack" and m.get("command") == "overlay_clear" for m in seen) and any(
                m.get("type") == "coaching_overlay_clear" for m in seen
            ):
                break
        assert any(m == {"type": "coaching_overlay_clear", "id": "circle_1"} for m in seen)
        assert any(m["type"] == "ack" and m["ok"] is True and m["id"] == "circle_1" for m in seen)

        # 4. {type: "set_cursor_speed", speed}
        ws.send_json({"type": "set_cursor_speed", "speed": "fast"})
        ack = ws.receive_json()
        while ack["type"] != "ack":
            ack = ws.receive_json()
        assert ack["command"] == "set_cursor_speed" and ack["ok"] is True and ack["speed"] == "fast"

        ws.send_json({"type": "set_cursor_speed", "speed": 1.25})
        ack = ws.receive_json()
        while ack["type"] != "ack":
            ack = ws.receive_json()
        assert ack["command"] == "set_cursor_speed" and ack["ok"] is True and ack["speed"] == "1.25"

        ws.send_json({"type": "set_cursor_speed", "speed": "turbo"})
        ack = ws.receive_json()
        while ack["type"] != "ack":
            ack = ws.receive_json()
        assert ack["command"] == "set_cursor_speed" and ack["ok"] is False

    assert calls.count(("undo_last",)) == 2
    assert ("steer", "check Wikipedia instead", "redirect") in calls
    assert ("coaching_overlay_clear", {"id": "circle_1"}) in overlay_events
    assert saved_calls == [
        ("NIKKI_AGENT_CURSOR_SPEED", "fast"),
        ("NIKKI_AGENT_CURSOR_SPEED", "1.25"),
    ]
    store.close()


def test_ws_steer_backwards_compat_without_mode_arg(tmp_path):
    client, _app, store, _bus, _ctrl, calls, _ = _setup_app(tmp_path, with_mode_steer=False)
    with client.websocket_connect("/v1/ws?token=skydive-token") as ws:
        assert ws.receive_json()["type"] == "connected"
        ws.send_json({"type": "steer", "text": "scroll down", "mode": "redirect"})
        ack = ws.receive_json()
        while ack["type"] != "ack":
            ack = ws.receive_json()
        assert ack["ok"] is True
    assert ("steer", "scroll down") in calls
    store.close()


def test_main_wire_bus_forwards_all_skydive_events_over_ws(tmp_path):
    import nikki.main as nikki_main

    store = AgentStore(tmp_path / "nikki.db", key=b"k" * 32)
    audit = AuditLog(store.database, key=b"k" * 32)
    broker = ApprovalBroker(store)
    bus = FakeBus()
    app = create_app(
        token="skydive-token",
        store_getter=lambda: store,
        broker_getter=lambda: broker,
        audit_getter=lambda: audit,
    )
    server = SimpleNamespace(app=app)
    assert nikki_main.wire_bus_to_local_api(bus, server) is True
    # Second call for same bus is idempotent (no duplicate handlers)
    assert nikki_main.wire_bus_to_local_api(bus, server) is False

    client = TestClient(app)
    with client.websocket_connect("/v1/ws?token=skydive-token") as ws:
        assert ws.receive_json()["type"] == "connected"
        samples = [
            ("coaching_overlay_show", {"id": "c1", "kind": "circle", "x": 50, "y": 60}),
            ("coaching_overlay_clear", {"id": "c1"}),
            ("coaching_overlay_config", {"enabled": True, "text_color": "#FFFFFF"}),
            ("sensitive_window", {"sensitive": True, "app": "1password", "reason": "vault"}),
            ("mouse_override", {"paused": True, "resume_in_s": 4.0}),
            ("screen_visibility_changed", {"live": True, "source": "browser"}),
            ("kill_switch_triggered", {"via": "double_esc"}),
        ]
        for ev_name, payload in samples:
            bus.publish(ev_name, **payload)

        received = [ws.receive_json() for _ in samples]
        assert [(m["type"], m.get("id") or m.get("via") or m.get("source") or m.get("app") or m.get("paused") or m.get("enabled")) for m in received] == [
            ("coaching_overlay_show", "c1"),
            ("coaching_overlay_clear", "c1"),
            ("coaching_overlay_config", True),
            ("sensitive_window", "1password"),
            ("mouse_override", True),
            ("screen_visibility_changed", "browser"),
            ("kill_switch_triggered", "double_esc"),
        ]
    store.close()


def test_main_thumbnail_getter_handles_tool_outcome_dict_and_async(monkeypatch):
    import nikki.main as nikki_main
    from nikki.agent import task_runner

    getter = nikki_main._make_thumbnail_getter()

    # 1. No runner -> None
    monkeypatch.setattr(task_runner, "peek", lambda: None)
    assert getter() is None

    # 2. Sync BrowserAdapter returning ToolOutcome
    sync_browser = SimpleNamespace(
        screenshot=lambda full_page=False, annotate=False: ToolOutcome(
            True, "Captured.", {"image_b64": "c3luYy10aHVtYg==", "url": "https://example.test"}
        )
    )
    monkeypatch.setattr(
        task_runner,
        "peek",
        lambda: SimpleNamespace(active=True, adapters={"browser": sync_browser}),
    )
    assert getter() == "c3luYy10aHVtYg=="

    # 3. Failed ToolOutcome -> None
    fail_browser = SimpleNamespace(
        screenshot=lambda full_page=False, annotate=False: ToolOutcome(False, "err", {}, "failed")
    )
    monkeypatch.setattr(
        task_runner,
        "peek",
        lambda: SimpleNamespace(active=True, adapters={"browser": fail_browser}),
    )
    assert getter() is None

    # 4. Dict reply -> image_b64
    dict_browser = SimpleNamespace(
        screenshot=lambda: {"ok": True, "screenshot_b64": "ZGljdC10aHVtYg=="}
    )
    monkeypatch.setattr(
        task_runner,
        "peek",
        lambda: SimpleNamespace(active=True, adapters={"browser": dict_browser}),
    )
    assert getter() == "ZGljdC10aHVtYg=="

    # 5. Async coroutine screenshot -> awaited cleanly
    async def async_shot(full_page=False, annotate=False):
        return ToolOutcome(True, "Captured.", {"image_b64": "YXN5bmMtdGh1bWI="})

    async_browser = SimpleNamespace(screenshot=async_shot)
    monkeypatch.setattr(
        task_runner,
        "peek",
        lambda: SimpleNamespace(active=True, adapters={"browser": async_browser}),
    )
    assert getter() == "YXN5bmMtdGh1bWI="
