from __future__ import annotations

from types import SimpleNamespace

import pytest

from agent_harness import BASE, open_site
from nikki.agent import user_browser as ub
from nikki.agent.policy import classify
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.schemas import ActionClass, AgentAction, Verdict
from nikki.agent.verifier import Verifier


@pytest.fixture
def page(monkeypatch):
    site = open_site(monkeypatch)
    adapter = ub.UserBrowserAdapter()
    adapter.browser = site.browser
    return SimpleNamespace(driver=site.driver, adapter=adapter)


def use(page, tool, **args):
    return page.adapter.call(AgentAction("user_browser", tool, args))


def element(page, name):
    ref = next(n["id"] for n in page.driver.page["nodes"] if n["name"] == name)
    return ref, page.adapter.inspect(ref)[0]


@pytest.mark.parametrize("goal, mine", [
    ("archive the newsletter in my browser", True),
    ("in my chrome, open the second tab", True),
    ("reply to this tab's email", True),
    ("search flipkart for headphones", False),
    ("open my downloads folder", False),
])
def test_only_goals_that_name_the_users_browser_use_it(goal, mine):
    assert ub.mentions_own_browser(goal) is mine


def test_policy_asks_before_every_click_and_type_and_never_types_secrets(page):
    assert use(page, "mybrowser_navigate", url=f"{BASE}/login.html").ok
    page.driver.page["nodes"] = [
        {"id": "e5", "role": "edit", "name": "Search mail"}, {"id": "e6", "role": "btn", "name": "Search"},
        {"id": "e7", "role": "btn", "name": "Delete all"}, {"id": "e8", "role": "edit", "name": "[protected]", "is_protected": True},
    ]
    assert use(page, "mybrowser_snapshot").ok
    pol = AgentPolicy()

    def decide(tool, name, policy=pol, **extra):
        ref, shown = element(page, name)
        return classify(AgentAction("user_browser", tool, {"ref": ref, **extra}), shown, policy=policy)

    click = decide("mybrowser_click", "Search")
    assert click.allowed and click.needs_approval and click.action_class == ActionClass.INPUT
    risky = decide("mybrowser_click", "Delete all")
    assert risky.needs_approval and risky.action_class == ActionClass.CONSEQUENTIAL
    typed = decide("mybrowser_type", "Search mail", text="card 4111 1111 1111 1111")
    assert typed.needs_approval and "4111 1111" not in typed.reason
    secret = decide("mybrowser_type", "[protected]", text="hunter2")
    assert not secret.allowed and secret.category == "secret_field"
    assert decide("mybrowser_click", "Search", AgentPolicy(desktop_needs_approval=False)).needs_approval


def test_policy_for_reading_navigation_and_keys():
    pol = AgentPolicy()
    lenient = AgentPolicy(desktop_needs_approval=False)
    assert not classify(AgentAction("user_browser", "mybrowser_snapshot", {}), policy=pol).needs_approval
    go = AgentAction("user_browser", "mybrowser_navigate", {"url": "https://example.org"})
    assert classify(go, policy=pol).allowed and classify(go, policy=lenient).allowed
    assert not classify(AgentAction("user_browser", "mybrowser_navigate", {"url": "http://192.168.0.1"}), policy=pol).allowed
    enter = classify(AgentAction("user_browser", "mybrowser_press", {"key": "Enter"}), policy=pol)
    assert enter.needs_approval and enter.action_class == ActionClass.CONSEQUENTIAL


def test_the_browser_is_added_to_a_running_agent_only_where_it_works(monkeypatch):
    from nikki.agent import control, open_browser

    runner = SimpleNamespace(adapters={"browser": object()})
    monkeypatch.setattr(open_browser, "active", lambda: False)
    control.sync_user_browser(runner)
    assert "user_browser" not in runner.adapters
    monkeypatch.setattr(open_browser, "active", lambda: True)
    control.sync_user_browser(runner)
    kept = runner.adapters["user_browser"]
    control.sync_user_browser(runner)
    assert runner.adapters["user_browser"] is kept


def test_context_and_snapshot_populate_page_metadata(page):
    assert page.adapter.context()["has_page"] is False
    opened = use(page, "mybrowser_navigate", url=f"{BASE}/search.html")
    assert opened.ok and opened.data["url"] == f"{BASE}/search.html" and opened.data["title"] == "Search results"
    snap = page.adapter.snapshot()
    assert snap.ok and {"Settings", "Help"} <= {r["name"] for r in snap.data["refs"]}
    assert page.adapter.context()["title"] == "Search results"
    clicked = use(page, "mybrowser_click", ref=element(page, "Help")[0])
    assert clicked.ok and clicked.data["url_changed"] is True and clicked.data["changed"] is True
    assert page.adapter.context()["url"] == f"{BASE}/about.html"


def test_every_offered_tool_is_handled():
    adapter = ub.UserBrowserAdapter()
    offered = {s["function"]["name"] for s in adapter.tool_schemas()}
    assert {
        "mybrowser_scroll", "mybrowser_select", "mybrowser_hover",
        "mybrowser_wait", "mybrowser_screenshot", "mybrowser_tabs",
    } <= offered and all(adapter.handles(name) for name in offered)


@pytest.mark.parametrize("read_back,verdict", [(True, Verdict.VERIFIED), (False, Verdict.FAILED), (None, Verdict.UNCERTAIN)])
@pytest.mark.parametrize("tool,args", [("mybrowser_type", {"text": "me@x.test"}), ("mybrowser_select", {"option": "Large"})])
def test_typing_and_choosing_count_only_when_the_engine_read_them_back(page, tool, args, read_back, verdict):
    assert use(page, "mybrowser_navigate", url=f"{BASE}/checkout.html").ok
    page.driver.page_input = lambda node, event, text="", **_kw: {"sent": True, "verified": read_back}
    ref = page.driver.page["nodes"][0]["id"]
    action = AgentAction("user_browser", tool, {"ref": ref, **args})
    assert Verifier().step(action, page.adapter.call(action), ActionClass.INPUT).verdict == verdict


def test_a_wait_that_checked_nothing_is_not_a_match(page):
    assert use(page, "mybrowser_navigate", url=f"{BASE}/search.html").ok
    assert "matched" not in use(page, "mybrowser_wait", timeout_ms=1500).data
    assert use(page, "mybrowser_wait", text="Settings").data["matched"] is True
    assert use(page, "mybrowser_wait", text="No such words").data["matched"] is False


@pytest.mark.parametrize("windows, blocked", [
    ([{"hwnd": 11, "pid": 110, "title": "Shop - Browser", "process_name": "chrome.exe"}], False),
    ([{"hwnd": 11, "pid": 110, "title": "New InPrivate tab - Microsoft Edge InPrivate", "process_name": "msedge.exe"}], True),
    ([], True),
])
def test_a_link_is_judged_by_the_window_its_page_is_in(windows, blocked):
    from types import SimpleNamespace

    from nikki.agent import gateway
    from nikki.agent.schemas import AgentAction

    adapter = SimpleNamespace(windows_in_reach=lambda _action: list(windows))
    link = {"ref": "e7", "role": "link", "name": "Help", "url": "https://shop.example.test/", "origin": "https://shop.example.test"}
    status = gateway._blocked_window(adapter, AgentAction("user_browser", "mybrowser_click", {"ref": "e7"}), link)
    assert (status is not None and status.blocked) is blocked
