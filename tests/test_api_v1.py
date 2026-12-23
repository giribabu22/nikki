from __future__ import annotations

import json
import socket
import threading
import time
import urllib.request
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from nikki.agent.approvals import ApprovalBroker
from nikki.agent.store import AgentStore
from nikki.ai.semantic_memory import SemanticMemoryStore
from nikki.api import LocalAPIServer, create_app
from nikki.api.app import get_local_api_server, local_api_enabled, local_api_port, start_local_api, stop_local_api
from nikki.core.audit import AuditLog


def _client(tmp_path, *, runner_getter=None, memory_getter=None, thumbnail_getter=None):
    store = AgentStore(tmp_path / "nikki.db", key=b"k" * 32)
    audit = AuditLog(store.database, key=b"k" * 32)
    broker = ApprovalBroker(store)
    broker.add_presenter(lambda req: broker.decide(req.approval_id, True, "dialog")
                         if req.site == "memory" else None)
    calls = []

    class FakeRunner:
        def __init__(self, task_id="t1"):
            self.task_id = task_id
            self.active = False
            self.pending_approval = None
            self._listeners = []

        def view(self):
            return {"task_id": self.task_id, "status": "running", "steps": []}

        def add_listener(self, fn):
            if fn not in self._listeners:
                self._listeners.append(fn)

        def emit(self, event: dict):
            for fn in list(self._listeners):
                fn(event)

    class FakeControl:
        def __init__(self):
            self.runner = FakeRunner("t1")

        def start(self, _state, goal, kind):
            tid = store.create_task(goal, kind or "interactive")
            self.runner.task_id = tid
            calls.append(("start", goal, kind))
            return True, "On it."

        def pause(self):
            calls.append(("pause",))
            return True, "Paused."

        def resume(self):
            calls.append(("resume",))
            return True, "Resumed."

        def stop(self):
            calls.append(("stop",))
            return True, "Stopped."

        def steer(self, text):
            calls.append(("steer", text))
            return True, "Okay, doing that next."

        def stop_everything(self, via="voice"):
            calls.append(("stop_everything", via))
            return True, "Stopped everything."

    ctrl = FakeControl()

    class FakeMem:
        def __init__(self):
            self.facts = [{"predicate": "likes", "value": "coffee"}]

        def all_facts(self):
            return list(self.facts)

        def forget_matching(self, term):
            before = len(self.facts)
            self.facts = [f for f in self.facts if term not in str(f)]
            return before - len(self.facts)

    app = create_app(
        token="secret-token",
        store_getter=lambda: store,
        runner_getter=runner_getter if runner_getter is not None else (lambda: ctrl.runner),
        broker_getter=lambda: broker,
        audit_getter=lambda: audit,
        control=ctrl,
        chat_handler=lambda text: f"echo: {text}",
        memory_getter=memory_getter if memory_getter is not None else FakeMem,
        health_getter=lambda: {"ok": True, "runtime": {"ram_gb": 8}},
        thumbnail_getter=thumbnail_getter,
    )
    return TestClient(app), app, store, audit, broker, ctrl, calls, FakeRunner


def test_auth_required_on_all_routes(tmp_path):
    client, _app, store, *_ = _client(tmp_path)
    assert client.get("/v1/health").status_code == 401
    assert client.get("/v1/health", headers={"Authorization": "Bearer wrong"}).status_code == 401
    r = client.get("/v1/health", headers={"Authorization": "Bearer secret-token"})
    assert r.status_code == 200 and r.json()["ok"] is True
    store.close()


def test_tasks_approvals_chat_memory_audit_and_events(tmp_path):
    client, _app, store, audit, _broker, ctrl, calls, _ = _client(tmp_path)
    hdr = {"Authorization": "Bearer secret-token"}

    # Tasks
    r = client.post("/v1/tasks", json={"goal": "open example.com"}, headers=hdr)
    assert r.status_code == 200
    tid = r.json()["task_id"]
    assert client.get(f"/v1/tasks/{tid}", headers=hdr).status_code == 200
    assert client.post(f"/v1/tasks/{tid}/pause", headers=hdr).json()["ok"] is True
    assert client.post(f"/v1/tasks/{tid}/resume", headers=hdr).json()["ok"] is True
    assert client.post(f"/v1/tasks/{tid}/cancel", headers=hdr).json()["ok"] is True
    assert ("pause",) in calls and ("resume",) in calls and ("stop",) in calls
    assert client.post("/v1/stop").status_code == 401
    assert client.post("/v1/stop", headers=hdr).json() == {"ok": True, "message": "Stopped everything."}
    assert ("stop_everything", "api") in calls

    # Approvals
    aid = store.create_approval(tid, "a1", "hash1", "Submit order", 120.0)
    pending = client.get("/v1/approvals?state=pending", headers=hdr).json()["approvals"]
    assert len(pending) == 1 and pending[0]["id"] == aid
    dec = client.post(f"/v1/approvals/{aid}", json={"approve": True}, headers=hdr)
    assert dec.status_code == 200 and dec.json()["decided_via"] == "api"
    assert store.get_approval(aid)["decided_via"] == "api"

    # Chat
    c = client.post("/v1/chat", json={"text": "hello"}, headers=hdr)
    assert c.status_code == 200 and c.json()["reply"] == "echo: hello"

    # Memory
    m = client.get("/v1/memory/search?q=coffee", headers=hdr)
    assert m.status_code == 200 and len(m.json()["items"]) == 1
    d = client.delete("/v1/memory/coffee", headers=hdr)
    assert d.status_code == 200 and d.json()["removed"] == 1

    # Audit
    audit.record("task", "open_site", actor="agent", outcome="ok")
    a = client.get("/v1/audit", headers=hdr)
    assert a.status_code == 200 and len(a.json()["entries"]) >= 1
    v = client.get("/v1/audit/verify", headers=hdr)
    assert v.status_code == 200 and v.json()["ok"] is True

    # SSE Events
    ev = client.get("/v1/events?limit=1", headers=hdr)
    assert ev.status_code == 200 and '"connected"' in ev.text
    store.close()


def test_memory_uses_semantic_memory_store_and_custom_methods(tmp_path, monkeypatch):
    # Test default SemanticMemoryStore resolution (no memory_getter passed).
    mem_file = tmp_path / "semantic_memory.json"
    real_store = SemanticMemoryStore(mem_file)
    real_store.remember("likes", "espresso")
    real_store.remember("prefers", "vim")

    import nikki.ai.semantic_memory as sem_mod

    monkeypatch.setattr(sem_mod, "SemanticMemoryStore", lambda: SemanticMemoryStore(mem_file))
    store = AgentStore(tmp_path / "nikki.db", key=b"k" * 32)
    audit = AuditLog(store.database, key=b"k" * 32)
    broker = ApprovalBroker(store)
    broker.add_presenter(lambda req: broker.decide(req.approval_id, True, "dialog"))
    app = create_app(
        token="secret-token",
        store_getter=lambda: store,
        audit_getter=lambda: audit,
        memory_getter=None,
        broker_getter=lambda: broker,
    )
    client = TestClient(app)
    hdr = {"Authorization": "Bearer secret-token"}

    all_items = client.get("/v1/memory/search", headers=hdr)
    assert all_items.status_code == 200 and len(all_items.json()["items"]) == 2

    filtered = client.get("/v1/memory/search?q=espresso", headers=hdr)
    assert filtered.status_code == 200 and len(filtered.json()["items"]) == 1
    assert filtered.json()["items"][0]["value"] == "espresso"

    deleted = client.delete("/v1/memory/espresso", headers=hdr)
    assert deleted.status_code == 200 and deleted.json() == {"ok": True, "removed": 1}

    deleted_pred = client.delete("/v1/memory/prefers:vim", headers=hdr)
    assert deleted_pred.status_code == 200 and deleted_pred.json() == {"ok": True, "removed": 1}

    after = client.get("/v1/memory/search", headers=hdr)
    assert after.status_code == 200 and after.json()["items"] == []
    store.close()

    # Also test custom store exposing search() / delete().
    class SearchDeleteMem:
        def __init__(self):
            self.items = [{"id": "m1", "content": "uses pytest"}]

        def search(self, query):
            return [i for i in self.items if query.lower() in i["content"].lower()]

        def delete(self, item_id):
            before = len(self.items)
            self.items = [i for i in self.items if i["id"] != item_id]
            return before - len(self.items)

    sd_mem = SearchDeleteMem()
    client2, _app2, store2, *_ = _client(tmp_path / "sub", memory_getter=lambda: sd_mem)
    assert len(client2.get("/v1/memory/search?q=pytest", headers=hdr).json()["items"]) == 1
    assert client2.delete("/v1/memory/m1", headers=hdr).json() == {"ok": True, "removed": 1}
    assert client2.get("/v1/memory/search?q=pytest", headers=hdr).json()["items"] == []
    store2.close()


def test_sse_streams_across_sequential_tasks_and_runners(tmp_path):
    current_runner = {"r": None}
    client, _app, store, _audit, _broker, _ctrl, _calls, FakeRunner = _client(
        tmp_path,
        runner_getter=lambda: current_runner["r"],
    )
    hdr = {"Authorization": "Bearer secret-token"}

    def _run_two_tasks():
        time.sleep(0.08)
        r1 = FakeRunner("task-1")
        current_runner["r"] = r1
        time.sleep(0.08)
        r1.emit({"type": "step", "task_id": "task-1", "seq": 1})
        r1.emit({"type": "finished", "task_id": "task-1", "status": "completed"})

        time.sleep(0.08)
        r2 = FakeRunner("task-2")
        current_runner["r"] = r2
        time.sleep(0.08)
        r2.emit({"type": "step", "task_id": "task-2", "seq": 1})
        r2.emit({"type": "finished", "task_id": "task-2", "status": "completed"})

    t = threading.Thread(target=_run_two_tasks, daemon=True)
    t.start()
    resp = client.get("/v1/events?limit=5", headers=hdr)
    t.join(timeout=3.0)

    assert resp.status_code == 200
    events = [
        json.loads(line[len("data: ") :])
        for line in resp.text.splitlines()
        if line.startswith("data: ")
    ]
    types_tasks = [(e.get("type"), e.get("task_id")) for e in events]
    assert ("connected", None) in types_tasks
    assert ("step", "task-1") in types_tasks
    assert ("finished", "task-1") in types_tasks
    assert ("step", "task-2") in types_tasks
    assert ("finished", "task-2") in types_tasks
    store.close()


def test_ws_auth_rejected_and_accepted(tmp_path):
    client, _app, store, *_ = _client(tmp_path)

    with pytest.raises(WebSocketDisconnect) as exc_missing:
        with client.websocket_connect("/v1/ws"):
            pass
    assert exc_missing.value.code == 4401

    with pytest.raises(WebSocketDisconnect) as exc_bad_hdr:
        with client.websocket_connect("/v1/ws", headers={"Authorization": "Bearer wrong"}):
            pass
    assert exc_bad_hdr.value.code == 4401

    with pytest.raises(WebSocketDisconnect) as exc_bad_q:
        with client.websocket_connect("/v1/ws?token=wrong"):
            pass
    assert exc_bad_q.value.code == 4401

    with client.websocket_connect("/v1/ws", headers={"Authorization": "Bearer secret-token"}) as ws:
        hello = ws.receive_json()
        assert hello["type"] == "connected"

    with client.websocket_connect("/v1/ws?token=secret-token") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "connected"
    store.close()


def test_ws_streams_events_thumbnails_and_handles_commands(tmp_path):
    thumb_box = {"b64": "ZmFrZS1qcGVn"}
    client, app, store, _audit, broker, ctrl, calls, _ = _client(
        tmp_path,
        thumbnail_getter=lambda: thumb_box["b64"],
    )
    tid = store.create_task("demo ws task", "interactive")
    ctrl.runner.task_id = tid
    aid_approve = store.create_approval(tid, "a1", "h1", "Click Submit", 120.0)
    aid_deny = store.create_approval(tid, "a2", "h2", "Send Email", 120.0)

    with client.websocket_connect("/v1/ws?token=secret-token") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "connected"
        assert hello["task"]["task_id"] == tid

        # Commands
        ws.send_json({"command": "pause", "request_id": "r1"})
        ack = ws.receive_json()
        while ack["type"] != "ack":
            ack = ws.receive_json()
        assert ack == {"type": "ack", "command": "pause", "ok": True, "message": "Paused.", "request_id": "r1"}

        ws.send_json({"command": "resume"})
        ack = ws.receive_json()
        while ack["type"] != "ack":
            ack = ws.receive_json()
        assert ack["command"] == "resume" and ack["ok"] is True

        ws.send_json({"command": "steer", "text": "click the pricing tab"})
        ack = ws.receive_json()
        while ack["type"] != "ack":
            ack = ws.receive_json()
        assert ack["command"] == "steer" and ack["ok"] is True

        ws.send_json({"command": "approve", "approval_id": aid_approve})
        ack = ws.receive_json()
        while ack["type"] != "ack":
            ack = ws.receive_json()
        assert ack["command"] == "approve" and ack["ok"] is True and ack["approved"] is True
        assert store.get_approval(aid_approve)["decision"] == "approved"

        ws.send_json({"command": "deny", "approval_id": aid_deny})
        ack = ws.receive_json()
        while ack["type"] != "ack":
            ack = ws.receive_json()
        assert ack["command"] == "deny" and ack["ok"] is True and ack["approved"] is False
        assert store.get_approval(aid_deny)["decision"] == "rejected"

        ws.send_json({"command": "cancel"})
        ack = ws.receive_json()
        while ack["type"] != "ack":
            ack = ws.receive_json()
        assert ack["command"] == "cancel" and ack["ok"] is True

        ws.send_json({"command": "stop"})
        ack = ws.receive_json()
        while ack["type"] != "ack":
            ack = ws.receive_json()
        assert ack["command"] == "stop" and ack["ok"] is True

        ws.send_text("not-json")
        err = ws.receive_json()
        while err["type"] != "error":
            err = ws.receive_json()
        assert err["ok"] is False

        # Live events + thumbnails published by runner
        ctrl.runner.emit({"type": "step", "task_id": tid, "seq": 1, "summary": "Opened page"})
        app.state.publish_event({"type": "thumbnail", "task_id": tid, "image_b64": "aGVsbG8="})
        seen = []
        for _ in range(10):
            ev = ws.receive_json()
            seen.append(ev)
            if any(e.get("type") == "thumbnail" and e.get("image_b64") == "aGVsbG8=" for e in seen) and any(
                e.get("type") == "step" for e in seen
            ):
                break
        assert any(e.get("type") == "step" and e.get("summary") == "Opened page" for e in seen)
        assert any(e.get("type") == "thumbnail" for e in seen)

        # Broker-originated approval events also stream on /v1/ws
        broker.decide(aid_approve, True, "api")  # already decided, so request a fresh approval
        aid3 = store.create_approval(tid, "a3", "h3", "Delete draft", 120.0)
        broker._finish(aid3, __import__("nikki.agent.approvals", fromlist=["Outcome"]).Outcome.APPROVED)
        closed_seen = False
        for _ in range(8):
            ev = ws.receive_json()
            if ev.get("type") == "approval_closed" and ev.get("approval_id") == aid3:
                closed_seen = True
                break
        assert closed_seen is True

    assert ("pause",) in calls
    assert ("resume",) in calls
    assert ("steer", "click the pricing tab") in calls
    assert ("stop",) in calls
    assert ("stop_everything", "api") in calls

    # When thumbnails=false, frame events are filtered and screenshot_b64 is stripped.
    with client.websocket_connect("/v1/ws?token=secret-token&thumbnails=false") as ws:
        assert ws.receive_json()["type"] == "connected"
        app.state.publish_event({"type": "thumbnail", "task_id": tid, "image_b64": "c2tpcA=="})
        app.state.publish_event({"type": "step", "task_id": tid, "seq": 2, "screenshot_b64": "c2tpcA=="})
        ev = ws.receive_json()
        assert ev["type"] == "step" and ev["seq"] == 2
        assert "screenshot_b64" not in ev
    store.close()


def test_local_api_server_lifecycle_and_startup_wiring(tmp_path, monkeypatch):
    # Importing nikki.main and nikki.ui.bubble must never auto-start a server.
    import nikki.main as nikki_main
    import nikki.ui.bubble as nikki_bubble

    assert get_local_api_server() is None

    client, app, store, *_ = _client(tmp_path)
    srv = LocalAPIServer(app, host="0.0.0.0", port=0)
    assert srv.host == "127.0.0.1"
    assert srv.start() is True
    assert srv.running is True
    assert srv.port > 0

    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{srv.port}/v1/health",
            headers={"Authorization": "Bearer secret-token"},
        )
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            assert resp.status == 200
            assert json.loads(resp.read().decode("utf-8"))["ok"] is True

        # Occupied port must fail gracefully without crashing.
        colliding = LocalAPIServer(app, host="127.0.0.1", port=srv.port)
        assert colliding.start() is False
        assert colliding.running is False
        assert colliding.last_error
    finally:
        srv.stop()
        assert srv.running is False

    # NIKKI_LOCAL_API=false disables startup.
    monkeypatch.setenv("NIKKI_LOCAL_API", "false")
    assert local_api_enabled() is False
    assert start_local_api(app=app, port=0) is None
    assert nikki_main._start_local_api() is None
    assert nikki_bubble.start_local_api() is None

    # NIKKI_LOCAL_API=true + configured port starts via main and avoids double-start in bubble.
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(("127.0.0.1", 0))
    free_port = probe.getsockname()[1]
    probe.close()

    monkeypatch.setenv("NIKKI_LOCAL_API", "true")
    monkeypatch.setenv("NIKKI_LOCAL_API_PORT", str(free_port))
    assert local_api_enabled() is True
    assert local_api_port() == free_port

    started = start_local_api(app=app)
    assert started is not None and started.running is True and started.port == free_port
    try:
        # bubble.start_local_api sees the active server and returns None instead of double-binding.
        assert nikki_bubble.start_local_api() is None
    finally:
        nikki_main._stop_local_api(started)
        stop_local_api()
        assert get_local_api_server() is None

    # Standalone bubble.start_local_api starts and stops cleanly when nothing else started it.
    fake_bus = SimpleNamespace(subscribe=lambda *_a, **_kw: None)
    fake_worker = SimpleNamespace(bus=fake_bus)
    bubble_srv = nikki_bubble.start_local_api(fake_worker)
    assert bubble_srv is not None and bubble_srv.running is True and bubble_srv.port == free_port
    nikki_bubble.stop_local_api(bubble_srv)
    assert bubble_srv.running is False
    assert get_local_api_server() is None

    # nikki_main._start_local_api fails gracefully (returns None) if port is occupied.
    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blocker.bind(("127.0.0.1", free_port))
    blocker.listen(1)
    try:
        assert nikki_main._start_local_api() is None
    finally:
        blocker.close()
    store.close()
