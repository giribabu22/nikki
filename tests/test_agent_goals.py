from __future__ import annotations

from nikki.agent import goals
from nikki.automation import commands


def test_web_goal_parses_through_goals():
    g = goals.parse("find the cheapest iPhone 15 on Flipkart and tell me the price")
    assert g.domain == "web"
    assert g.kind == "task"
    assert g.site == "flipkart"
    assert g.source == "web_goal"
    assert g.wants_action


def test_file_goal_parses_through_goals():
    g = goals.parse("rename the PDFs in Downloads by date")
    assert g.domain == "files"
    assert g.kind == "rename_by_date"
    assert g.source == "file_goal"
    assert g.wants_action


def test_meta_chat_is_not_an_action():
    g = goals.parse("what can you do?")
    assert g.domain == "chat"
    assert g.kind == "chat"
    assert not g.wants_action
    assert not commands._wants_action("what can you do?")


def test_classifier_fallback_handles_do_ask_chat():
    g_do = goals.parse("my desk is messy", allow_llm=True, classifier=lambda _: "do")
    assert g_do.kind == "do" and g_do.source == "classifier" and g_do.wants_action

    g_ask = goals.parse("handle that thing", allow_llm=True, classifier=lambda _: "ask")
    assert g_ask.kind == "ask" and g_ask.source == "classifier" and not g_ask.wants_action

    g_chat = goals.parse("hello there", allow_llm=True, classifier=lambda _: "nonsense")
    assert g_chat.kind == "chat" and not g_chat.wants_action


def test_apps_and_hybrid_goals_parse():
    g_app = goals.parse("open Notepad and type hello")
    assert g_app.domain == "apps" and g_app.kind == "task" and g_app.source == "app_goal" and g_app.wants_action

    g_win = goals.parse("list open windows")
    assert g_win.domain == "apps" and g_win.wants_action

    g_hybrid_web = goals.parse("download the invoice from amazon and move it to Documents/Invoices")
    assert g_hybrid_web.domain == "hybrid" and g_hybrid_web.wants_action

    g_hybrid_app = goals.parse("open flipkart and paste the price into Notepad")
    assert g_hybrid_app.domain == "hybrid" and g_hybrid_app.wants_action


def test_control_decouples_files_and_apps_from_browser_agent(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from nikki.agent import approvals, control, store as store_mod, task_runner
    from nikki.agent.approvals import ApprovalBroker
    from nikki.agent.policy_file import AgentPolicy
    from nikki.agent.store import AgentStore
    from nikki.agent.task_runner import TaskRunner
    from nikki.core import permissions
    from nikki.core.bus import EventBus
    from nikki.core.intents import REGISTRY
    from test_agent_task_runner import FakeBrowser, Script, finish

    perms = {"browser_agent": False, "personal_info": True, "win_control": True}
    monkeypatch.setattr(permissions, "get_all_permissions", lambda: dict(perms))
    monkeypatch.setattr(permissions, "is_granted", lambda k: bool(perms.get(k, False)))
    monkeypatch.setattr(control, "_brain_can_act", lambda: True)
    monkeypatch.setattr(control, "_wired_state", None)
    monkeypatch.setattr(control, "_speech_listener", None)
    monkeypatch.setattr(control, "_dialog_presenter", lambda b: (lambda req: None))
    monkeypatch.setattr(control, "_install_chip", lambda r, s: None)

    assert "run_task" in [t["function"]["name"] for t in control.planner_tools("rename the PDFs in Downloads by date")]
    assert "run_task" in [t["function"]["name"] for t in control.planner_tools("open Notepad and type hello")]
    assert "run_task" not in [t["function"]["name"] for t in control.planner_tools("set a timer")]

    cmd = control.command_text({"goal": "open Notepad and type hello", "kind": "interactive"})
    assert cmd == "agent task: open Notepad and type hello"
    matched = REGISTRY.match(cmd)
    assert matched is not None and matched[0].name == "AGENT_TASK"
    assert REGISTRY.match("start a desktop task: open Notepad and type hello")[0].name == "AGENT_TASK"

    st = AgentStore(tmp_path / "a.db", key=b"k" * 32)
    broker = ApprovalBroker(st)
    approvals.reset_shared_for_tests(broker)
    runner = TaskRunner(
        step_model=Script(finish("Done.")),
        adapters={"browser": FakeBrowser()},
        store=st,
        broker=broker,
        policy_loader=lambda: AgentPolicy(),
    )
    task_runner.reset_shared_for_tests(runner)
    hub = []
    bus = EventBus()
    bus.subscribe("open_hub", lambda **kw: hub.append(kw))
    state = SimpleNamespace(bus=bus, threads=None, muted=False)
    try:
        ok, msg, tid = control.start_for_api("rename PDFs in Downloads by date", state=state)
        assert ok and tid and "files" in msg.lower()
        assert runner.join(5)

        ok2, msg2 = control.start(state, "open Notepad and type hello")
        assert ok2 and "desktop apps" in msg2.lower()
        assert runner.join(5)

        perms["win_control"] = False
        ok3, _ = control.start(state, "open Notepad and type hello")
        assert not ok3 and hub[-1] == {"page": "permissions", "focus": "win_control"}

        ok4, _ = control.start(state, "download invoice from amazon and move it to Documents")
        assert not ok4 and hub[-1] == {"page": "permissions", "focus": "browser_agent"}
    finally:
        task_runner.reset_shared_for_tests(None)
        approvals.reset_shared_for_tests(None)


def test_desktop_routing_explicit_and_ambiguous_queries(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from nikki.agent import approvals, control, task_runner
    from nikki.agent.approvals import ApprovalBroker
    from nikki.agent.policy_file import AgentPolicy
    from nikki.agent.store import AgentStore
    from nikki.agent.task_runner import TaskRunner
    from nikki.core import permissions
    from nikki.core.bus import EventBus
    from test_agent_task_runner import FakeBrowser, Script, finish

    # Desktop phrases route to apps domain (never web research).
    for q in (
        "List the currently open desktop windows and tell me how many there are.",
        "Show open desktop windows",
        "Check my screen size",
        "Check display resolution",
        "Open Calculator",
        "Launch Paint",
    ):
        g = goals.parse(q)
        assert g.domain == "apps" and g.wants_action, f"{q!r} -> {g}"
        assert control.task_kind(q) == "interactive", f"{q!r} misrouted to research"

    # Informational / how-to questions stay chat (never trigger desktop automation).
    for q in (
        "How to see all open windows on Windows 11?",
        "How do I list open windows?",
        "What is the shortcut for Task View?",
    ):
        g = goals.parse(q)
        assert g.domain == "chat" and not g.wants_action, f"{q!r} -> {g}"

    # Web research queries remain research.
    assert control.task_kind("Compare the best laptops and tell me the prices") == "research"

    # control.start(..., kind="desktop") normalizes to interactive desktop task (not research).
    perms = {"browser_agent": False, "personal_info": True, "win_control": True}
    monkeypatch.setattr(permissions, "get_all_permissions", lambda: dict(perms))
    monkeypatch.setattr(permissions, "is_granted", lambda k: bool(perms.get(k, False)))
    monkeypatch.setattr(control, "_brain_can_act", lambda: True)
    monkeypatch.setattr(control, "_wired_state", None)
    monkeypatch.setattr(control, "_speech_listener", None)
    monkeypatch.setattr(control, "_dialog_presenter", lambda b: (lambda req: None))
    monkeypatch.setattr(control, "_install_chip", lambda r, s: None)

    st = AgentStore(tmp_path / "desktop_route.db", key=b"k" * 32)
    broker = ApprovalBroker(st)
    approvals.reset_shared_for_tests(broker)
    runner = TaskRunner(
        step_model=Script(finish("Done.")),
        adapters={"browser": FakeBrowser()},
        store=st,
        broker=broker,
        policy_loader=lambda: AgentPolicy(),
    )
    task_runner.reset_shared_for_tests(runner)
    state = SimpleNamespace(bus=EventBus(), threads=None, muted=False)
    try:
        ok, msg, tid = control.start_for_api(
            "List the currently open desktop windows and tell me how many there are.",
            kind="desktop",
            state=state,
        )
        assert ok and tid
        assert "desktop apps" in msg.lower()
        assert "browser" not in msg.lower()
        assert runner.join(5)
    finally:
        task_runner.reset_shared_for_tests(None)
        approvals.reset_shared_for_tests(None)
        st.close()
