from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from nikki.agent.approvals import ApprovalBroker
from nikki.agent.store import AgentStore
from nikki.api import create_app
from nikki.core.audit import AuditLog


def _client(tmp_path):
    store = AgentStore(tmp_path / "nikki.db", key=b"k" * 32)
    audit = AuditLog(store.database, key=b"k" * 32)
    broker = ApprovalBroker(store)
    calls = []

    class FakeControl:
        def __init__(self):
            self.runner = SimpleNamespace(
                task_id="t1",
                active=False,
                view=lambda: {"task_id": "t1", "status": "running", "steps": []},
                add_listener=lambda fn: None,
            )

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
        runner_getter=lambda: ctrl.runner,
        broker_getter=lambda: broker,
        audit_getter=lambda: audit,
        control=ctrl,
        chat_handler=lambda text: f"echo: {text}",
        memory_getter=FakeMem,
        health_getter=lambda: {"ok": True, "runtime": {"ram_gb": 8}},
    )
    return TestClient(app), store, audit, broker, ctrl, calls


def test_auth_required_on_all_routes(tmp_path):
    client, store, *_ = _client(tmp_path)
    assert client.get("/v1/health").status_code == 401
    assert client.get("/v1/health", headers={"Authorization": "Bearer wrong"}).status_code == 401
    r = client.get("/v1/health", headers={"Authorization": "Bearer secret-token"})
    assert r.status_code == 200 and r.json()["ok"] is True
    store.close()


def test_tasks_approvals_chat_memory_audit_and_events(tmp_path):
    client, store, audit, _broker, ctrl, calls = _client(tmp_path)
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
