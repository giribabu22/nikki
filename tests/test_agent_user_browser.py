from __future__ import annotations

import pytest

from nikki.agent import user_browser as ub
from nikki.agent.approvals import ApprovalBroker
from nikki.agent.policy import classify
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionClass, AgentAction
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import TaskRunner
from test_agent_task_runner import FakeBrowser, Script, call, finish, run

SNAPSHOT = """### Page state
- Page URL: https://mail.example.com/inbox
- Page Title: Inbox
- Page Snapshot:
```yaml
- generic [ref=e1]:
  - textbox "Search mail" [ref=e5]
  - button "Search" [ref=e6] [cursor=pointer]
  - button "Delete all" [ref=e7]
  - textbox "Password" [ref=e8]
  - link "Say \\"hi\\"" [ref=e9]:
    - /url: /hi
  - 'button "Don''t: stop" [ref=e10]'
  - link /docs/ [ref=e11]
```"""


class FakeLink:
    def __init__(self, snapshot=SNAPSHOT):
        self.snapshot = snapshot
        self.calls = []
        self.status = "connected"

    def call(self, tool, arguments, timeout_s=60.0):
        self.calls.append((tool, dict(arguments)))
        if tool == "browser_snapshot":
            return {"ok": True, "for_model": self.snapshot}
        return {"ok": True, "for_model": f"Ran {tool}.\n{self.snapshot}"}

    def close(self):
        self.status = "closed"


def test_parse_refs_and_page_url():
    refs = ub.parse_refs(SNAPSHOT)
    assert refs["e6"] == {"ref": "e6", "role": "button", "name": "Search"}
    assert refs["e1"]["role"] == "generic" and refs["e1"]["name"] == ""
    assert refs["e9"]["name"] == 'Say "hi"'
    assert refs["e10"] == {"ref": "e10", "role": "button", "name": "Don't: stop"}
    assert refs["e11"]["name"] == "/docs/"
    assert ub.page_url(SNAPSHOT) == "https://mail.example.com/inbox"


@pytest.mark.parametrize("goal, mine", [
    ("archive the newsletter in my browser", True),
    ("in my chrome, open the second tab", True),
    ("reply to this tab's email", True),
    ("search flipkart for headphones", False),
    ("open my downloads folder", False),
])
def test_only_goals_that_name_the_users_browser_use_it(goal, mine):
    assert ub.mentions_own_browser(goal) is mine


def _el(adapter, ref):
    adapter.snapshot()
    element, _ = adapter.inspect(ref)
    return element


def test_policy_asks_before_every_click_and_type_and_never_types_secrets():
    adapter = ub.UserBrowserAdapter(FakeLink())
    pol = AgentPolicy()
    click = classify(AgentAction("user_browser", "mybrowser_click", {"ref": "e6"}), _el(adapter, "e6"), policy=pol)
    assert click.allowed and click.needs_approval and click.action_class == ActionClass.INPUT
    risky = classify(AgentAction("user_browser", "mybrowser_click", {"ref": "e7"}), _el(adapter, "e7"), policy=pol)
    assert risky.needs_approval and risky.action_class == ActionClass.CONSEQUENTIAL
    typed = classify(AgentAction("user_browser", "mybrowser_type", {"ref": "e5", "text": "card 4111 1111 1111 1111"}),
                     _el(adapter, "e5"), policy=pol)
    assert typed.needs_approval and "4111 1111" not in typed.reason
    secret = classify(AgentAction("user_browser", "mybrowser_type", {"ref": "e8", "text": "hunter2"}),
                      _el(adapter, "e8"), policy=pol)
    assert not secret.allowed and secret.category == "secret_field"
    lenient = AgentPolicy(desktop_needs_approval=False)
    assert classify(AgentAction("user_browser", "mybrowser_click", {"ref": "e6"}), _el(adapter, "e6"), policy=lenient).needs_approval


def test_policy_for_reading_navigation_and_keys():
    pol = AgentPolicy()
    assert not classify(AgentAction("user_browser", "mybrowser_snapshot", {}), policy=pol).needs_approval
    assert not classify(AgentAction("user_browser", "mybrowser_tabs", {"action": "list"}), policy=pol).needs_approval
    assert classify(AgentAction("user_browser", "mybrowser_navigate", {"url": "https://example.org"}), policy=pol).needs_approval
    assert not classify(AgentAction("user_browser", "mybrowser_navigate", {"url": "https://example.org"}),
                        policy=AgentPolicy(desktop_needs_approval=False)).needs_approval
    assert not classify(AgentAction("user_browser", "mybrowser_navigate", {"url": "http://192.168.0.1"}), policy=pol).allowed
    enter = classify(AgentAction("user_browser", "mybrowser_press", {"key": "Enter"}), policy=pol)
    assert enter.needs_approval and enter.action_class == ActionClass.CONSEQUENTIAL
    assert not classify(AgentAction("user_browser", "mybrowser_press", {"key": "Control+A"}), policy=pol).allowed
    assert not classify(AgentAction("user_browser", "mybrowser_click", {"ref": "e6"}), None, policy=pol).allowed


def test_adapter_maps_tools_onto_playwright_mcp():
    link = FakeLink()
    adapter = ub.UserBrowserAdapter(link)
    adapter.snapshot()
    assert adapter.call(AgentAction("user_browser", "mybrowser_click", {"ref": "e6"})).ok
    assert link.calls[-1] == ("browser_click", {"target": "e6", "element": 'button "Search"'})
    adapter.call(AgentAction("user_browser", "mybrowser_type", {"ref": "e5", "text": "invoices"}))
    assert link.calls[-1] == ("browser_type", {"target": "e5", "element": 'textbox "Search mail"', "text": "invoices",
                                               "submit": False})
    adapter.call(AgentAction("user_browser", "mybrowser_tabs", {"action": "select", "index": 2}))
    assert link.calls[-1] == ("browser_tabs", {"action": "select", "index": 2})
    adapter.call(AgentAction("user_browser", "mybrowser_navigate", {"url": "https://example.org"}))
    assert link.calls[-1] == ("browser_navigate", {"url": "https://example.org"})
    gone = adapter.call(AgentAction("user_browser", "mybrowser_click", {"ref": "e99"}))
    assert not gone.ok and gone.error == "stale_ref"


def test_runner_routes_my_browser_goals_and_waits_for_approval(tmp_path):
    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    broker = ApprovalBroker(store)
    asked = []

    def present(req):
        asked.append(req.summary)
        broker.decide(req.approval_id, True, "dialog")

    broker.add_presenter(present)
    link = FakeLink()
    script = Script(call("mybrowser_snapshot"), call("mybrowser_click", ref="e6"), finish("Searched."))
    runner = TaskRunner(step_model=script, adapters={"browser": FakeBrowser(), "user_browser": ub.UserBrowserAdapter(link)},
                        store=store, broker=broker, policy_loader=lambda: AgentPolicy(), max_steps=6)
    try:
        view = run(runner, goal="click search in my browser")
        offered = {t["function"]["name"] for t in runner._tools("web")}
    finally:
        store.close()
    assert view["verdict"] != "failed", view
    assert asked == ["Click 'Search' in your browser?"]
    assert ("browser_click", {"target": "e6", "element": 'button "Search"'}) in link.calls
    assert "mybrowser_click" in offered and not any(n.startswith("browser_") for n in offered)


def test_user_browser_is_never_offered_unless_the_goal_names_it(tmp_path):
    store = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    runner = TaskRunner(step_model=Script(), adapters={"browser": FakeBrowser(), "user_browser": ub.UserBrowserAdapter(FakeLink())},
                        store=store, broker=ApprovalBroker(store), policy_loader=lambda: AgentPolicy())
    runner.goal = "find headphones on flipkart"
    try:
        for domain in ("web", "general", "files"):
            names = {t["function"]["name"] for t in runner._tools(domain)}
            assert not any(n.startswith("mybrowser_") for n in names), domain
    finally:
        store.close()


def test_sync_adds_and_removes_the_bridge(monkeypatch):
    from types import SimpleNamespace

    from nikki.agent import control

    runner = SimpleNamespace(adapters={"browser": object()})
    monkeypatch.setattr(ub, "UserBrowserAdapter", lambda: SimpleNamespace(close=lambda: None))
    monkeypatch.setenv("NIKKI_USER_BROWSER", "extension")
    control.sync_user_browser(runner)
    assert "user_browser" in runner.adapters
    monkeypatch.setenv("NIKKI_USER_BROWSER", "off")
    control.sync_user_browser(runner)
    assert "user_browser" not in runner.adapters


def test_node_check_reports_missing_node(monkeypatch):
    monkeypatch.setattr(ub.shutil, "which", lambda name: None)
    ok, why = ub.node_ok()
    assert not ok and "Node.js 20" in why


def test_context_and_snapshot_populate_page_metadata():
    snap_two = SNAPSHOT.replace("https://mail.example.com/inbox", "https://mail.example.com/sent").replace("Inbox", "Sent Mail")
    link = FakeLink(SNAPSHOT)
    adapter = ub.UserBrowserAdapter(link)
    assert adapter.context() == {"alive": True, "url": "", "title": "", "has_page": False}

    snap = adapter.snapshot()
    assert snap.ok
    assert snap.data["url"] == "https://mail.example.com/inbox"
    assert snap.data["title"] == "Inbox"
    assert snap.data["has_page"] is True
    assert any(r["ref"] == "e6" for r in snap.data["refs"])
    assert adapter.context() == {
        "alive": True,
        "url": "https://mail.example.com/inbox",
        "title": "Inbox",
        "has_page": True,
    }

    link.snapshot = snap_two
    clicked = adapter.call(AgentAction("user_browser", "mybrowser_click", {"ref": "e6"}))
    assert clicked.ok
    assert clicked.data["url_changed"] is True
    assert clicked.data["changed"] is True
    assert adapter.context()["title"] == "Sent Mail"


def test_parity_tools_map_cleanly_to_playwright_mcp():
    snap_with_select = SNAPSHOT + (
        '\n  - combobox "Label" [ref=e12]:\n    - option "Home"\n    - option "Work" [selected]'
    )

    class ParityLink(FakeLink):
        def call(self, tool, arguments, timeout_s=60.0):
            self.calls.append((tool, dict(arguments)))
            if tool == "browser_take_screenshot":
                return {
                    "ok": True,
                    "for_model": "data:image/jpeg;base64,/9j/4AAQSkZJRg==",
                    "image_b64": "/9j/4AAQSkZJRg==",
                    "mime_type": "image/jpeg",
                }
            return super().call(tool, arguments, timeout_s)

    link = ParityLink(snap_with_select)
    adapter = ub.UserBrowserAdapter(link)
    offered = {s["function"]["name"] for s in adapter.tool_schemas()}
    assert {
        "mybrowser_scroll", "mybrowser_select", "mybrowser_hover",
        "mybrowser_wait", "mybrowser_screenshot", "mybrowser_tabs",
    }.issubset(offered)

    adapter.snapshot()

    sel = adapter.call(AgentAction("user_browser", "mybrowser_select", {"ref": "e12", "option": "Work"}))
    assert sel.ok and sel.data["selected"] == "Work" and sel.data["verified"] is True
    assert link.calls[-1] == ("browser_select_option", {"target": "e12", "element": 'combobox "Label"', "values": ["Work"]})

    hov = adapter.call(AgentAction("user_browser", "mybrowser_hover", {"ref": "e6"}))
    assert hov.ok
    assert link.calls[-1] == ("browser_hover", {"target": "e6", "element": 'button "Search"'})

    scr_down = adapter.call(AgentAction("user_browser", "mybrowser_scroll", {"direction": "down", "amount": 500}))
    assert scr_down.ok and scr_down.data["direction"] == "down"
    assert link.calls[-1] == ("browser_press_key", {"key": "PageDown"})

    scr_top = adapter.call(AgentAction("user_browser", "mybrowser_scroll", {"direction": "top"}))
    assert scr_top.ok and link.calls[-1] == ("browser_press_key", {"key": "Home"})

    bad_scr = adapter.call(AgentAction("user_browser", "mybrowser_scroll", {"direction": "left"}))
    assert not bad_scr.ok and bad_scr.error == "bad_direction"

    wait_txt = adapter.call(AgentAction("user_browser", "mybrowser_wait", {"text": "Loaded"}))
    assert wait_txt.ok and wait_txt.data["waited_for"] == "Loaded"
    assert link.calls[-1] == ("browser_wait_for", {"text": "Loaded"})

    wait_time = adapter.call(AgentAction("user_browser", "mybrowser_wait", {"timeout_ms": 1500}))
    assert wait_time.ok and link.calls[-1] == ("browser_wait_for", {"time": 1.5})

    shot = adapter.screenshot(full_page=True)
    assert shot.ok and shot.data["image_b64"] == "/9j/4AAQSkZJRg=="
    assert "data:image" not in shot.for_model and "/9j/" not in shot.for_model
    assert link.calls[-1] == ("browser_take_screenshot", {"type": "jpeg", "fullPage": True})

    tab_new = adapter.call(AgentAction("user_browser", "mybrowser_tabs", {"action": "new", "url": "https://example.org"}))
    assert tab_new.ok
    assert ("browser_tabs", {"action": "new"}) in link.calls
    assert link.calls[-1] == ("browser_navigate", {"url": "https://example.org"})

    tab_close = adapter.call(AgentAction("user_browser", "mybrowser_tabs", {"action": "close", "index": 1}))
    assert tab_close.ok
    assert link.calls[-1] == ("browser_tabs", {"action": "close", "index": 1})

    blocked_tab = adapter.call(AgentAction("user_browser", "mybrowser_tabs", {"action": "new", "url": "http://127.0.0.1/"}))
    assert not blocked_tab.ok and blocked_tab.error == "blocked_url"

    ok_combo = adapter.call(AgentAction("user_browser", "mybrowser_press", {"key": "Shift+Tab"}))
    assert ok_combo.ok and link.calls[-1] == ("browser_press_key", {"key": "Shift+Tab"})

    bad_combo = adapter.call(AgentAction("user_browser", "mybrowser_press", {"key": "Control+W"}))
    assert not bad_combo.ok and bad_combo.error == "key_not_allowed"
