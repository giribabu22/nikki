import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

from nikki.agent import approvals as approvals_mod
from nikki.agent import gateway
from nikki.agent import store as store_mod
from nikki.agent import tool_registry
from nikki.agent.approvals import ApprovalBroker, Outcome
from nikki.agent.gateway import Step
from nikki.agent.mouse_motion import MouseOverrideError
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionRequest, AgentAction, ToolOutcome
from nikki.agent.store import SCHEMA_VERSION, AgentStore, approval_state
from nikki.api.app import create_app
from nikki.automation import commands
from nikki.core import audit as audit_mod
from nikki.core import permissions
from nikki.core.db import Database
from nikki.core.intents import REGISTRY
from test_agent_task_runner import SHOP, FakeBrowser
from test_gateway import Host, run
from test_voice_safety_revalidation import _configure, _pending, _state, common, recorded

__all__ = ["common", "recorded"]

EVIL = "https://evil.example.test"
PLACE_ORDER = AgentAction("browser", "browser_click", {"ref": "e3"})
HDR = {"Authorization": "Bearer secret-token"}


@pytest.fixture(autouse=True)
def grants(monkeypatch, tmp_path):
    granted = {**permissions.DEFAULT_PERMISSIONS, "browser_agent": True}
    perms_file = tmp_path / "permissions.json"
    monkeypatch.setattr(permissions, "PERMISSIONS_FILE", perms_file)
    monkeypatch.setattr(permissions, "_cache", None)
    monkeypatch.setattr(permissions, "_cache_sig", None)
    monkeypatch.setattr(permissions, "_cache_path", None)
    permissions.save_permissions(granted)
    yield granted
    approvals_mod.reset_shared_for_tests(None)


@pytest.fixture
def shop(tmp_path):
    browser = FakeBrowser()
    browser.url = SHOP
    host = Host(tmp_path, {"browser": browser})
    approvals_mod.reset_shared_for_tests(host.broker)
    return host, browser


def _only_approval(host):
    rows = host.store.approvals(host.task_id)
    assert len(rows) == 1
    return rows[0]


def _revoke(name):
    perms = permissions.get_all_permissions()
    perms[name] = False
    permissions.save_permissions(perms)


def _grant(name):
    perms = permissions.get_all_permissions()
    perms[name] = True
    permissions.save_permissions(perms)


def test_an_approved_action_runs_exactly_once_and_completes(shop):
    host, browser = shop
    host.answer(True)
    result = run(host, "browser_click", {"ref": "e3"})
    assert result.step == Step.EXECUTED
    assert browser.ran("browser_click") == [{"ref": "e3", "allow_submit": True}]
    row = _only_approval(host)
    assert row["action_id"] == result.event_id
    assert row["tier"] == result.decision.tier
    assert host.broker.state(row["id"]) == "completed"


def test_a_failed_dispatch_is_recorded_as_failed_not_completed(shop):
    host, browser = shop
    browser.call = lambda action: browser.calls.append((action.tool, dict(action.args))) or ToolOutcome(
        False, "The button did nothing.", {"url": browser.url}, "no_effect")
    host.answer(True)
    result = run(host, "browser_click", {"ref": "e3"})
    assert len(browser.ran("browser_click")) == 1
    assert result.outcome is not None and result.outcome.ok is False
    assert host.broker.state(_only_approval(host)["id"]) == "failed"


@pytest.mark.parametrize("how,step,state", [
    ("deny", Step.REJECTED, "denied"),
    ("cancel", Step.CANCELLED, "cancelled"),
])
def test_denied_and_cancelled_actions_never_run(shop, how, step, state):
    host, browser = shop
    if how == "deny":
        host.answer(False)
    else:
        def cancel(req):
            host._cancel.set()
            host._interrupt.set()
        host.broker.add_presenter(cancel)
    assert run(host, "browser_click", {"ref": "e3"}).step == step
    assert browser.ran("browser_click") == []
    assert host.broker.state(_only_approval(host)["id"]) == state


def test_an_expired_approval_never_runs_and_cannot_be_approved_late(tmp_path):
    browser = FakeBrowser()
    browser.url = SHOP
    host = Host(tmp_path, {"browser": browser}, ttl_s=0.05)
    result = run(host, "browser_click", {"ref": "e3"})
    assert result.step == Step.NO_ANSWER and result.code == "expired"
    approval_id = _only_approval(host)["id"]
    assert host.broker.decide(approval_id, True, "dialog") is False
    assert host.broker.state(approval_id) == "expired"
    assert browser.ran("browser_click") == []


def test_a_consumed_approval_cannot_be_reused_or_decided_again(shop):
    host, browser = shop
    host.answer(True)
    result = run(host, "browser_click", {"ref": "e3"})
    approval_id = _only_approval(host)["id"]
    element = browser.elements["e3"]
    assert host.broker.consume(approval_id, result.action, SHOP, element) == Outcome.CONSUMED
    assert host.broker.decide(approval_id, True, "dialog") is False
    assert host.store.consume_approval(approval_id, _only_approval(host)["action_hash"]) is False
    assert len(browser.ran("browser_click")) == 1


def test_a_request_carrying_another_approval_id_is_asked_again(shop):
    host, browser = shop
    host.answer(True)
    run(host, "browser_click", {"ref": "e3"})
    used = _only_approval(host)["id"]
    host.broker._presenters.clear()
    host.answer(False)
    result = gateway.run_action(
        ActionRequest("browser_click", {"ref": "e3"}, "agent", task_id=host.task_id, approval_id=used), host,
        policy=AgentPolicy(), invoke=lambda adapter, action: adapter.call(action),
        interrupt=MouseOverrideError, page_url=SHOP,
    )
    assert result.step == Step.REJECTED
    assert len(browser.ran("browser_click")) == 1
    assert len(host.store.approvals(host.task_id)) == 2


def test_an_approval_does_not_transfer_to_a_different_action(shop):
    host, browser = shop
    req = host.broker.request(host.task_id, PLACE_ORDER, SHOP, browser.elements["e3"], "Place order")
    assert host.broker.decide(req.approval_id, True, "dialog")
    swapped = AgentAction("browser", "browser_click", {"ref": "e4"})
    assert host.broker.consume(req.approval_id, swapped, SHOP, browser.elements["e4"]) == Outcome.CHANGED
    assert host.broker.consume(req.approval_id, PLACE_ORDER, SHOP, browser.elements["e3"]) == Outcome.CHANGED
    assert host.broker.state(req.approval_id) == "changed"


def test_an_approval_does_not_transfer_to_another_origin(shop):
    host, browser = shop
    req = host.broker.request(host.task_id, PLACE_ORDER, SHOP, browser.elements["e3"], "Place order")
    assert host.broker.decide(req.approval_id, True, "dialog")
    assert host.broker.consume(req.approval_id, PLACE_ORDER, EVIL, browser.elements["e3"]) == Outcome.CHANGED


@pytest.mark.parametrize("change", [
    {"name": "Place order and subscribe yearly"},
    {"origin": EVIL, "url": f"{EVIL}/checkout.html"},
    {"url": f"{EVIL}/checkout.html", "origin": ""},
])
def test_a_materially_changed_target_needs_a_new_approval(shop, change):
    host, browser = shop
    browser.after_inspect["e3"] = change
    host.answer(True)
    result = run(host, "browser_click", {"ref": "e3"})
    assert result.step == Step.CHANGED and result.code == "changed"
    assert browser.ran("browser_click") == []
    assert host.broker.state(_only_approval(host)["id"]) == "changed"


def test_revoking_a_permission_voids_a_pending_approval(shop):
    host, browser = shop
    answers = []

    def revoke_then_yes(req):
        _revoke("browser_agent")
        answers.append(host.broker.decide(req.approval_id, True, "dialog"))

    host.broker.add_presenter(revoke_then_yes)
    result = run(host, "browser_click", {"ref": "e3"})
    assert answers == [False]
    assert result.step == Step.NO_ANSWER and result.code == "revoked"
    assert browser.ran("browser_click") == []
    assert host.broker.state(_only_approval(host)["id"]) == "revoked"


def test_revoke_then_regrant_after_yes_does_not_revive_the_approval(shop):
    host, browser = shop

    def yes_then_revoke_and_regrant(req):
        host.broker.decide(req.approval_id, True, "dialog")
        _revoke("browser_agent")
        _grant("browser_agent")

    host.broker.add_presenter(yes_then_revoke_and_regrant)
    result = run(host, "browser_click", {"ref": "e3"})
    assert result.step in (Step.NO_ANSWER, Step.CHANGED) and result.code == "revoked"
    assert browser.ran("browser_click") == []
    assert permissions.is_granted("browser_agent") is True


def test_revoking_after_yes_but_before_dispatch_blocks_the_dispatch(shop, monkeypatch):
    host, browser = shop
    real_inspect = browser.inspect
    seen = {"n": 0}

    def inspect_and_revoke(ref):
        seen["n"] += 1
        if seen["n"] == 2:
            _revoke("browser_agent")
            _grant("browser_agent")
        return real_inspect(ref)

    monkeypatch.setattr(browser, "inspect", inspect_and_revoke)
    host.answer(True)
    result = run(host, "browser_click", {"ref": "e3"})
    assert result.step == Step.CHANGED and result.code == "revoked"
    assert browser.ran("browser_click") == []


def test_a_grant_alone_never_voids_or_approves_anything(shop):
    host, browser = shop
    req = host.broker.request(host.task_id, PLACE_ORDER, SHOP, browser.elements["e3"], "Place order")
    _grant("network_lookup")
    assert host.broker.state(req.approval_id) == "pending"
    _revoke("network_lookup")
    assert host.broker.state(req.approval_id) == "revoked"


def test_a_permission_denial_is_never_overridden_by_an_approval(shop, grants):
    host, browser = shop
    pre = host.broker.request(host.task_id, PLACE_ORDER, SHOP, browser.elements["e3"], "Place order")
    assert host.broker.decide(pre.approval_id, True, "dialog")
    permissions._cache["browser_agent"] = False
    host.answer(True)
    result = run(host, "browser_click", {"ref": "e3"})
    assert result.step == Step.REFUSED and result.code == "permission_denied"
    assert browser.ran("browser_click") == []
    assert len(host.store.approvals(host.task_id)) == 1


def test_the_store_reports_every_lifecycle_state():
    now = 1000.0
    base = {"decision": "pending", "expires_at": now + 10, "consumed_at": None, "outcome": None}
    cases = {
        "pending": {},
        "approved": {"decision": "approved"},
        "denied": {"decision": "rejected"},
        "cancelled": {"decision": "cancelled"},
        "expired": {"expires_at": now - 1},
        "revoked": {"decision": "revoked"},
        "changed": {"decision": "changed"},
        "consumed": {"decision": "approved", "consumed_at": now - 2},
        "completed": {"decision": "approved", "consumed_at": now - 2, "outcome": "completed"},
        "failed": {"decision": "approved", "consumed_at": now - 2, "outcome": "failed"},
    }
    for state, overrides in cases.items():
        assert approval_state({**base, **overrides}, now) == state, state
    assert approval_state({**base, "decision": "approved", "expires_at": now - 1}, now) == "expired"
    assert approval_state({**base, "decision": "void"}, now) == "cancelled"
    assert approval_state(None, now) == "cancelled"
    assert set(cases) == set(store_mod.APPROVAL_STATES)


def test_finish_only_applies_to_a_consumed_approval_and_only_once(tmp_path):
    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    task = store.create_task("t", "form")
    aid = store.create_approval(task, "e1", "h", "Place order", 60.0, tier="high")
    assert store.finish_approval(aid, "completed") is False
    assert store.decide_approval(aid, True, "dialog")
    assert store.consume_approval(aid, "h")
    assert store.finish_approval(aid, "completed") is True
    assert store.finish_approval(aid, "failed") is False
    assert store.approval_state(aid) == "completed"
    with pytest.raises(ValueError):
        store.finish_approval(aid, "approved")
    store.close()


def test_the_v3_migration_keeps_existing_approvals_and_runs_once(tmp_path):
    db = Database(tmp_path / "nikki.db")
    db.ensure_schema(store_mod.COMPONENT, [store_mod._SCHEMA_V1, store_mod._SCHEMA_V2])
    now = time.time()
    with db.lock:
        db.conn.execute("INSERT INTO agent_tasks (id, user_request, task_type, status, created_at, updated_at)"
                        " VALUES ('t1', 'old', 'form', 'running', ?, ?)", (now, now))
        db.conn.execute("INSERT INTO action_approvals (id, task_id, action_id, action_hash, summary, decision,"
                        " expires_at, created_at) VALUES ('a1', 't1', 'x', 'h', 'Old', 'pending', ?, ?)",
                        (now + 60, now))
    first = AgentStore(database=db, key=b"k" * 32)
    assert first.schema_version == SCHEMA_VERSION == 3
    row = first.get_approval("a1")
    assert row["summary"] == "Old" and row["decision"] == "pending" and row["tier"] is None
    second = AgentStore(database=db, key=b"k" * 32)
    assert second.schema_version == 3 and second.get_approval("a1")["summary"] == "Old"
    cols = {r[1] for r in db.conn.execute("PRAGMA table_info(action_approvals)")}
    assert {"tier", "outcome", "outcome_at"} <= cols
    assert db.conn.execute("PRAGMA foreign_key_check").fetchall() == []
    db.close()


def test_a_v2_legacy_file_still_imports_after_the_migration(tmp_path, monkeypatch):
    old = tmp_path / "agent.db"
    con = sqlite3.connect(old)
    con.executescript(store_mod._SCHEMA_V1)
    now = time.time()
    con.execute("INSERT INTO agent_tasks (id, user_request, task_type, status, created_at, updated_at)"
                " VALUES ('t-old', 'old', 'form', 'completed', ?, ?)", (now, now))
    con.execute("INSERT INTO action_approvals (id, task_id, action_id, action_hash, summary, decision, expires_at,"
                " created_at) VALUES ('a-old', 't-old', 'x', 'h', 'Old', 'rejected', ?, ?)", (now, now))
    con.commit()
    con.close()
    db = Database(tmp_path / "nikki.db")
    monkeypatch.setattr(store_mod, "shared_database", lambda: db)
    monkeypatch.setattr(store_mod, "legacy_path", lambda: old)
    s = AgentStore(key=b"k" * 32)
    assert s.get_approval("a-old")["decision"] == "rejected"
    assert s.approval_state("a-old") == "denied"
    db.close()


def _api(tmp_path, *, broker=True, store=None, runner=None):
    store = store or AgentStore(tmp_path / "nikki.db", key=b"k" * 32)
    audit = audit_mod.AuditLog(store.database, key=b"k" * 32)
    shared = ApprovalBroker(store)

    class Mem:
        def __init__(self):
            self.facts = [{"predicate": "likes", "value": "coffee"}]

        def all_facts(self):
            return list(self.facts)

        def forget_matching(self, term):
            before = len(self.facts)
            self.facts = [f for f in self.facts if term not in str(f)]
            return before - len(self.facts)

    mem = Mem()
    kwargs = dict(token="secret-token", store_getter=lambda: store, audit_getter=lambda: audit,
                  memory_getter=lambda: mem, runner_getter=runner or (lambda: None))
    if broker:
        kwargs["broker_getter"] = lambda: shared
    return TestClient(create_app(**kwargs)), store, shared, mem


def test_api_without_a_broker_refuses_instead_of_writing_the_store(tmp_path):
    client, store, _shared, _mem = _api(tmp_path, broker=False)
    task = store.create_task("t", "form")
    aid = store.create_approval(task, "e1", "h", "Place order", 60.0)
    r = client.post(f"/v1/approvals/{aid}", json={"approve": True}, headers=HDR)
    assert r.status_code == 503
    assert store.get_approval(aid)["decision"] == "pending"
    store.close()


def test_high_api_approval_requires_local_confirmation(tmp_path):
    client, store, broker, _mem = _api(tmp_path)
    task = store.create_task("t", "form")
    aid = store.create_approval(task, "e1", "h", "Place order", 60.0, tier="high")
    assert client.post(f"/v1/approvals/{aid}", json={"approve": True}, headers=HDR).status_code == 403
    with client.websocket_connect("/v1/ws?token=secret-token") as ws:
        ws.receive_json()
        ws.send_json({"command": "approve", "approval_id": aid})
        ack = ws.receive_json()
        while ack.get("type") != "ack":
            ack = ws.receive_json()
        assert not ack["ok"] and ack["code"] == "local_required"
    assert broker.is_pending(aid)
    assert client.post(f"/v1/approvals/{aid}", json={"approve": False}, headers=HDR).status_code == 200
    assert broker.state(aid) == "denied"
    store.close()


def test_failed_permission_save_does_not_activate_grants(monkeypatch, tmp_path):
    from nikki.core import save

    before = permissions.get_all_permissions()
    before.update(network_lookup=False, files_write=True)
    permissions.save_permissions(before)
    original = permissions.PERMISSIONS_FILE.read_bytes()
    revoked = []
    monkeypatch.setattr(permissions, "_revoke_listeners", [lambda keys: revoked.extend(keys)])

    def fail_replace(*args):
        raise PermissionError("simulated denied write")

    monkeypatch.setattr(save.os, "replace", fail_replace)
    with pytest.raises(PermissionError):
        permissions.save_permissions({**before, "network_lookup": True, "files_write": False})
    assert not permissions.is_granted("network_lookup")
    assert not permissions.is_granted("files_write")
    assert "files_write" in revoked
    assert permissions.PERMISSIONS_FILE.read_bytes() == original


def test_api_reports_stale_and_missing_approvals_distinctly(tmp_path):
    client, store, broker, _mem = _api(tmp_path)
    task = store.create_task("t", "form")
    aid = store.create_approval(task, "e1", "h", "Place order", 60.0)
    assert broker.decide(aid, False, "dialog")
    assert client.post(f"/v1/approvals/{aid}", json={"approve": True}, headers=HDR).status_code == 409
    assert client.post("/v1/approvals/nope", json={"approve": True}, headers=HDR).status_code == 404
    assert store.get_approval(aid)["decision"] == "rejected"
    store.close()


def test_api_cannot_approve_a_revoked_approval(tmp_path):
    client, store, broker, _mem = _api(tmp_path)
    approvals_mod.reset_shared_for_tests(broker)
    task = store.create_task("t", "form")
    aid = store.create_approval(task, "e1", "h", "Place order", 60.0)
    _revoke("files_write")
    assert client.post(f"/v1/approvals/{aid}", json={"approve": True}, headers=HDR).status_code == 409
    assert broker.state(aid) == "revoked"
    store.close()


def test_api_uses_the_shared_broker_by_default_so_waiters_wake(tmp_path, monkeypatch):
    store = AgentStore(tmp_path / "nikki.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    closed = []
    broker.add_listener(lambda approval_id, outcome: closed.append((approval_id, outcome)))
    store_mod.reset_shared_for_tests(store)
    approvals_mod.reset_shared_for_tests(broker)
    try:
        audit = audit_mod.AuditLog(store.database, key=b"k" * 32)
        client = TestClient(create_app(token="secret-token", audit_getter=lambda: audit,
                                       runner_getter=lambda: None))
        task = store.create_task("t", "form")
        aid = store.create_approval(task, "e1", "h", "Place order", 60.0)
        assert client.post(f"/v1/approvals/{aid}", json={"approve": False}, headers=HDR).status_code == 200
        assert closed == [(aid, Outcome.REJECTED)]
    finally:
        store_mod.reset_shared_for_tests(None)
        store.close()


def test_websocket_decisions_need_an_explicit_approval_id(tmp_path):
    holder = {}

    class Runner:
        task_id = "t"
        active = False

        @property
        def pending_approval(self):
            return holder.get("aid")

        def view(self):
            return {"task_id": self.task_id, "status": "waiting_approval", "steps": []}

        def add_listener(self, fn):
            pass

    runner = Runner()
    client, store, _broker, _mem = _api(tmp_path, runner=lambda: runner)
    task = store.create_task("t", "form")
    holder["aid"] = store.create_approval(task, "e1", "h", "Place order", 60.0)
    with client.websocket_connect("/v1/ws?token=secret-token") as ws:
        ws.receive_json()
        ws.send_json({"command": "approve"})
        ack = ws.receive_json()
        while ack.get("type") != "ack":
            ack = ws.receive_json()
        assert ack["ok"] is False and ack["message"] == "approval_id is required"
    assert store.get_approval(holder["aid"])["decision"] == "pending"
    store.close()


@pytest.mark.parametrize("granted,status", [(True, 200), (False, 403)])
def test_api_memory_access_follows_the_personal_info_permission(tmp_path, granted, status):
    client, store, broker, mem = _api(tmp_path)
    broker.add_presenter(lambda req: broker.decide(req.approval_id, True, "dialog"))
    permissions.set_permission("personal_info", granted)
    assert client.get("/v1/memory/search?q=coffee", headers=HDR).status_code == status
    assert client.delete("/v1/memory/coffee", headers=HDR).status_code == status
    assert (mem.facts == []) is granted
    store.close()


@pytest.mark.parametrize("decision", ["deny", "revoke", "api"])
def test_memory_deletion_cannot_bypass_local_approval(tmp_path, decision):
    client, store, broker, mem = _api(tmp_path)
    requests = []

    def present(req):
        requests.append(req)
        if decision == "api":
            assert not broker.decide(req.approval_id, True, "api")
        if decision == "revoke":
            assert broker.decide(req.approval_id, True, "dialog")
            permissions._cache["personal_info"] = False
        else:
            broker.decide(req.approval_id, False, "dialog")

    broker.add_presenter(present)
    response = client.delete("/v1/memory/coffee", headers=HDR)
    assert response.status_code == (403 if decision == "revoke" else 409)
    assert len(requests) == 1 and requests[0].tier == "high"
    assert mem.facts == [{"predicate": "likes", "value": "coffee"}]
    store.close()


def test_network_lookup_stays_off_by_default():
    assert permissions.DEFAULT_PERMISSIONS["network_lookup"] is False


@pytest.mark.parametrize("source", ["voice", "text"])
@pytest.mark.parametrize("mode", ["offline", "router_none", "router_error"])
def test_a_high_risk_request_asks_on_voice_and_typed_and_runs_once(recorded, monkeypatch, mode, source):
    _configure(monkeypatch, mode)
    state = _state()
    commands.handle("forget everything about me", None, state, source=source)
    assert recorded.names() == [] and _pending(state) == "FORGET_ALL_MEMORY"
    commands.handle("yes", None, state, source=source)
    assert recorded.names() == ["FORGET_ALL_MEMORY"]
    commands.handle("yes", None, state, source=source)
    assert recorded.names() == ["FORGET_ALL_MEMORY"]


@pytest.mark.parametrize("source", ["voice", "text"])
@pytest.mark.parametrize("mode", ["offline", "router_error"])
def test_a_denied_request_is_never_asked_or_run_after_a_yes(recorded, monkeypatch, mode, source):
    _configure(monkeypatch, mode)
    permissions._cache["network_lookup"] = False
    state = _state()
    commands.handle("search the web for budget headphones", None, state, source=source)
    assert "WEB_SEARCH" not in recorded.names()
    commands.handle("yes", None, state, source=source)
    assert "WEB_SEARCH" not in recorded.names()


@pytest.mark.parametrize("source", ["voice", "text"])
def test_revoking_while_a_question_waits_blocks_the_yes(recorded, monkeypatch, source):
    _configure(monkeypatch, "router_error")
    intent = REGISTRY.get("FORGET_ALL_MEMORY")
    permission = tool_registry.intent_spec(intent).permission
    if permission == "none":
        pytest.skip("FORGET_ALL_MEMORY needs no permission")
    state = _state()
    commands.handle("forget everything about me", None, state, source=source)
    assert _pending(state) == "FORGET_ALL_MEMORY"
    permissions._cache[permission] = False
    commands.handle("yes", None, state, source=source)
    assert recorded.names() == []
