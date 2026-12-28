from __future__ import annotations

import json
import os
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from nikki.agent.approvals import ApprovalBroker
from nikki.agent.policy_file import AgentPolicy
from nikki.agent.store import AgentStore
from nikki.agent.task_runner import TaskRunner
from nikki.ui.ui_agent_tasks import AgentTasksPage, limits_text
from test_agent_task_runner import FakeBrowser, Script, call, finish

pytestmark = pytest.mark.usefixtures("web_task_permission")

SHOP = "https://shop.example.test"


def _app():
    return QApplication.instance() or QApplication([])


def _pump(seconds=0.2):
    app = _app()
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


class FakeControl:
    def __init__(self):
        self.calls = []

    def _record(self, name):
        self.calls.append(name)
        return True, f"{name} ok"

    def pause(self):
        return self._record("pause")

    def resume(self):
        return self._record("resume")

    def stop(self):
        return self._record("stop")

    def take_control(self):
        return self._record("take_control")

    def stop_everything(self, via="voice"):
        return self._record(f"stop_everything:{via}")

    def restart_browser_helper(self):
        self.calls.append("restart_browser_helper")
        return True

    _wired_state = "STATE"
    queue: list = []

    def start(self, state, goal, kind=None):
        self.calls.append(("start", state, goal, kind))
        return True, "On it."

    def research_next(self, state, goal, mode="after"):
        self.calls.append(("next", goal, mode))
        self.queue = [*self.queue, goal]
        return True, f"Got it. I'll do '{goal}' next."

    def steer(self, text):
        self.calls.append(("steer", text))
        return True, "Okay, doing that next."

    def go_back(self, state):
        self.calls.append(("back", state))
        return True, "Going back."

    def open_link(self, state, which):
        self.calls.append(("open_link", which))
        return True, "Opening it."

    def queued_goals(self):
        return list(self.queue)

    def clear_queue(self):
        self.calls.append("clear_queue")
        self.queue = []
        return True, "Cleared."


class FakeDocker:
    SERVICES = {"nikki-browser": "Isolated browser", "nikki-search": "Search (SearXNG)"}
    SEARXNG_URL = "http://localhost:8080"

    def __init__(self):
        self.up = False
        self.running = set()
        self.calls = []

    def docker_state(self):
        return (True, "Docker 27.5.1 is running.") if self.up else (False, "Docker is installed but not running.")

    def status(self):
        return {n: ("running" if n in self.running else "stopped") for n in self.SERVICES}

    def start(self, name):
        self.calls.append(("start", name))
        self.running.add(name)
        return True, f"{self.SERVICES[name]} is running."

    def stop(self, name):
        self.calls.append(("stop", name))
        self.running.discard(name)
        return True, f"{self.SERVICES[name]} stopped."


@pytest.fixture
def env(tmp_path):
    _app()
    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    holder = {"runner": None}
    control = FakeControl()
    policy_path = tmp_path / "automation_policy.json"
    search_path = tmp_path / "search_provider.json"
    keys = {}
    key_store = (lambda: keys.get("brave", ""), lambda v: keys.__setitem__("brave", v) or True)
    env_writes = []
    docker = FakeDocker()
    saved_where = os.environ.pop("NIKKI_AGENT_BROWSER", None)
    saved_own = os.environ.pop("NIKKI_USER_BROWSER", None)

    def write_env(key, value):
        env_writes.append((key, value))
        os.environ[key] = value

    page = AgentTasksPage(runner_getter=lambda: holder["runner"], store_getter=lambda: store,
                          policy_path=policy_path, control=control, search_path=search_path, brave_key_store=key_store,
                          env_writer=write_env, node_check=lambda: (False, "Node.js 20 or newer isn't installed."),
                          docker=docker, spawn=lambda work: work())
    yield SimpleNamespace(store=store, holder=holder, control=control, page=page, policy_path=policy_path,
                          search_path=search_path, keys=keys, env_writes=env_writes, docker=docker)
    os.environ.pop("NIKKI_AGENT_BROWSER", None)
    if saved_where is not None:
        os.environ["NIKKI_AGENT_BROWSER"] = saved_where
    os.environ.pop("NIKKI_USER_BROWSER", None)
    if saved_own is not None:
        os.environ["NIKKI_USER_BROWSER"] = saved_own
    page._timer.stop()
    page.deleteLater()
    runner = holder["runner"]
    if runner is not None and runner.active:
        runner.cancel()
        runner.join(5)
    store.close()


def test_stop_everything_button_is_always_available(env):
    assert env.page.stop_all_btn.isEnabled()
    env.page.stop_all_btn.click()
    assert env.control.calls == ["stop_everything:hub"]
    assert env.page.action_label.text() == "stop_everything:hub ok"


def test_empty_page_has_nothing_to_control(env):
    p = env.page
    assert p.goal_label.text() == "No task is running."
    assert not any(b.isEnabled() for b in (p.pause_btn, p.resume_btn, p.stop_btn, p.take_btn))
    assert p.history_list.count() == 0


def test_live_task_steps_status_and_buttons(env):
    release = threading.Event()
    runner = TaskRunner(step_model=Script(call("browser_open", url=SHOP), call("browser_fill", ref="e1", text="Prem"), finish(),
                                          gate=lambda n: release.wait(5) if n == 3 else None),
                        text_model=lambda m, n: None, adapters={"browser": FakeBrowser()}, store=env.store,
                        broker=ApprovalBroker(env.store), policy_loader=lambda: AgentPolicy(), max_steps=10)
    env.holder["runner"] = runner
    runner.start("fill my name on shop.example.test")
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and len(runner.view()["steps"]) < 2:
        time.sleep(0.02)
    _pump()
    env.page.refresh()
    p = env.page
    assert p.goal_label.text() == "fill my name on shop.example.test"
    assert p.status_label.text() == "Working"
    items = [p.steps_list.item(i).text() for i in range(p.steps_list.count())]
    assert len(items) == 2 and items[1].startswith("✓ 2.") and "Prem" not in " ".join(items)
    assert p.pause_btn.isEnabled() and p.stop_btn.isEnabled() and not p.resume_btn.isEnabled()
    p.pause_btn.click()
    p.take_btn.click()
    p.stop_btn.click()
    assert env.control.calls == ["pause", "take_control", "stop"]
    assert p.action_label.text() == "stop ok"
    release.set()
    assert runner.join(5)
    _pump(0.3)
    env.page.refresh()
    assert p.status_label.text() == "Done"
    assert "checked" in p.reason_label.text()
    assert not p.stop_btn.isEnabled()


def test_history_shows_verdicts_and_details(env):
    a = env.store.create_task("compare event platforms", "research")
    ev = env.store.add_event(a, "browser", "browser_open", {"url": "https://example.com"}, "navigate")
    env.store.finish_event(ev, "ok", verdict="verified", result_summary="Opened example.com")
    ap = env.store.create_approval(a, ev, "h1", "Submit form", 120)
    env.store.decide_approval(ap, True, "dialog")
    env.store.update_task(a, status="completed", verdict="verified", result_summary="Beta is cheapest at $29.")
    b = env.store.create_task("place my order", "interactive")
    env.store.update_task(b, status="completed", verdict="uncertain", result_summary="I couldn't confirm step 3")
    c = env.store.create_task("sign me up", "interactive")
    env.store.update_task(c, status="cancelled")
    env.page.refresh()
    env.page.history_list.setCurrentRow(2)
    detail = env.page.history_detail.text()
    assert "Beta is cheapest at $29." in detail
    assert "Opened example.com" in detail
    assert "Submit form (approved)" in detail
    rows = [env.page.history_list.item(i).text() for i in range(env.page.history_list.count())]
    assert len(rows) == 3
    assert "Cancelled" in rows[0] and "not confirmed" in rows[1] and "checked" in rows[2]
    env.page.history_list.setCurrentRow(2)
    assert "Beta is cheapest at $29." in env.page.history_detail.text()


def test_undo_button_and_allowed_folders_ui(env, tmp_path, monkeypatch):
    from nikki.agent import files, policy_file

    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    (home / "Pictures").mkdir(parents=True)
    monkeypatch.setattr(files, "home", lambda: home)
    monkeypatch.setattr(files, "_undo_log_path", lambda: tmp_path / "file_undo.json")

    p = env.page
    assert "Downloads" in p.folders_edit.text()
    p.folders_edit.setText("Downloads, Pictures")
    p.save_policy()
    saved = policy_file.load(env.policy_path)
    assert saved.allowed_folders == ("Downloads", "Pictures")

    src = home / "Downloads" / "a.txt"
    src.write_text("hi", encoding="utf-8")
    files.rename_file("Downloads/a.txt", "b.txt", folders=("Downloads", "Pictures"))
    assert (home / "Downloads" / "b.txt").exists()

    p.refresh()
    assert p.undo_file_btn.isEnabled()
    p.undo_file_btn.click()
    assert "Moved 'b.txt' back" in p.undo_label.text()
    assert src.exists()
    assert not p.undo_file_btn.isEnabled()


def test_policy_toggles_save_tighten_only_file(env):
    p = env.page
    assert not p.fill_chk.isChecked() and not p.download_chk.isChecked()
    assert p.desktop_chk.isChecked()
    p.desktop_chk.setChecked(False)
    assert "VS Code" in p.apps_edit.text()
    p.apps_edit.setText("Notepad; Spotify, ")
    p.fill_chk.setChecked(True)
    p.download_chk.setChecked(True)
    p.domains_edit.setText("https://www.Facebook.com/login, not a domain; tiktok.com")
    p.save_policy()
    saved = json.loads(env.policy_path.read_text(encoding="utf-8"))
    assert saved == {"fill_needs_approval": True, "click_needs_approval": False, "download": "auto",
                     "blocked_domains": ["facebook.com", "tiktok.com"],
                     "allowed_folders": ["Downloads", "Documents", "Desktop"],
                     "desktop_needs_approval": False,
                     "launch_apps": ["Notepad", "Spotify"]}
    assert p.domains_edit.text() == "facebook.com, tiktok.com"
    assert not p.desktop_chk.isChecked()
    assert p.policy_note.text().startswith("Saved")


def test_limits_are_listed():
    lines = limits_text()
    assert any("steps per task" in line for line in lines)
    assert any("minutes per task" in line for line in lines)


def test_hub_sidebar_has_a_tasks_page():
    from unittest.mock import MagicMock

    from nikki.core.bus import EventBus
    from nikki.ui import ui_hub_shell
    from nikki.ui.ui_app_window import NikkiAppWindow

    _app()
    worker = MagicMock()
    worker.bus = EventBus()
    worker.state.appearance.avatar_3d_model = "girl"
    worker.state.appearance.skin_name = "original"
    worker.state.appearance.size_scale = 1.0
    worker.state.muted = False
    worker.state.gestures.running = False
    win = NikkiAppWindow(worker=worker)
    try:
        button = win._nav_buttons[ui_hub_shell.TASKS_INDEX]
        button.click()
        assert win.tabs.currentIndex() == ui_hub_shell.TASKS_INDEX
        assert win._page_title.text() == "Voice & desktop controls"
        page = ui_hub_shell.page(win, ui_hub_shell.TASKS_INDEX).widget()
        assert isinstance(page, AgentTasksPage)
        page._timer.stop()
    finally:
        win.close()
        win.deleteLater()
        NikkiAppWindow._instance = None



def test_web_search_section_saves_provider_and_keeps_the_key_out_of_the_file(env):
    from nikki.agent import search as web_search

    p = env.page
    assert p.search_combo.currentData() == "browser"
    p.search_combo.setCurrentIndex(p.search_combo.findData("brave"))
    p.save_search()
    assert "needs a key" in p.search_note.text()
    p.brave_key_edit.setText("  secret-123 ")
    p.save_search()
    assert env.keys["brave"] == "secret-123"
    assert "needs a key" not in p.search_note.text() and p.search_note.text().startswith("Saved")
    assert p.brave_key_edit.text() == "" and "saved" in p.brave_key_edit.placeholderText()
    raw = env.search_path.read_text(encoding="utf-8")
    assert "secret-123" not in raw
    assert web_search.load_config(env.search_path).provider == "brave"


def test_web_search_section_refuses_a_plain_http_searxng_address(env):
    from nikki.agent import search as web_search

    p = env.page
    p.search_combo.setCurrentIndex(p.search_combo.findData("searxng"))
    p.searxng_edit.setText("http://searx.example.org")
    p.save_search()
    assert "isn't allowed" in p.search_note.text()
    assert web_search.load_config(env.search_path) == web_search.SearchConfig("searxng", "")
    p.searxng_edit.setText("http://localhost:8080/")
    p.save_search()
    assert web_search.load_config(env.search_path).searxng_url == "http://localhost:8080"
    assert p.searxng_edit.text() == "http://localhost:8080"



def test_switching_where_the_browser_runs_writes_the_setting_and_restarts_the_helper(env):
    p = env.page
    assert p.where_combo.currentData() == "local"
    p.save_search()
    assert env.env_writes == []
    p.where_combo.setCurrentIndex(p.where_combo.findData("docker"))
    p.save_search()
    assert env.env_writes == [("NIKKI_AGENT_BROWSER", "docker")]
    assert "restart_browser_helper" in env.control.calls
    assert "infrastructure/docker" in p.search_note.text()
    assert p.where_combo.currentData() == "docker"


def test_letting_tasks_use_my_own_browser_writes_the_setting_and_warns_without_node(env):
    p = env.page
    assert not p.own_browser_chk.isChecked()
    p.own_browser_chk.setChecked(True)
    p.save_search()
    assert ("NIKKI_USER_BROWSER", "extension") in env.env_writes
    assert "Node.js 20" in p.search_note.text()
    p.own_browser_chk.setChecked(False)
    p.save_search()
    assert env.env_writes[-1] == ("NIKKI_USER_BROWSER", "off")


def test_docker_panel_checks_starts_and_stops_services_only_when_asked(env):
    p = env.page
    assert env.docker.calls == [] and not p.service_buttons["nikki-search"].isEnabled()
    p.check_docker()
    assert "not running" in p.docker_state_label.text()
    assert not p.service_buttons["nikki-search"].isEnabled()
    env.docker.up = True
    p.check_docker()
    assert p.service_labels["nikki-search"].text() == "stopped"
    assert p.service_buttons["nikki-search"].text() == "Start" and p.service_buttons["nikki-search"].isEnabled()
    p.toggle_service("nikki-search")
    assert env.docker.calls == [("start", "nikki-search")]
    assert p.service_labels["nikki-search"].text() == "running" and p.service_buttons["nikki-search"].text() == "Stop"
    assert p.docker_state_label.text() == "Search (SearXNG) is running."
    p.toggle_service("nikki-search")
    assert env.docker.calls[-1] == ("stop", "nikki-search")


def test_use_local_searxng_sets_the_search_provider(env):
    from nikki.agent import search as web_search

    p = env.page
    p.use_local_searxng()
    cfg = web_search.load_config(env.search_path)
    assert cfg.provider == "searxng" and cfg.searxng_url == "http://localhost:8080"
    assert "Start Search (SearXNG)" in p.search_note.text()


def make_runner(env, script):
    return TaskRunner(step_model=script, text_model=lambda m, n: None, adapters={"browser": FakeBrowser()},
                      store=env.store, broker=ApprovalBroker(env.store), policy_loader=lambda: AgentPolicy(), max_steps=10)


def _wait_ui(pred, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        _pump(0.05)
    return False


def test_typing_a_task_starts_it_or_lines_it_up(env):
    page = env.page
    page.start_typed_task()
    assert "Type what" in page.action_label.text() and env.control.calls == []
    page.task_edit.setText("compare the pixel 10 and iphone 17")
    page.kind_combo.setCurrentIndex(page.kind_combo.findData("research"))
    page.start_task_btn.click()
    assert env.control.calls[-1] == ("start", "STATE", "compare the pixel 10 and iphone 17", "research")
    assert page.task_edit.text() == ""
    page.task_edit.setText("research cheap flights to goa")
    page.queue_task_btn.click()
    assert env.control.calls[-1] == ("next", "research cheap flights to goa", "after")
    assert "research cheap flights to goa" in page.queue_label.text()
    page.clear_queue_btn.click()
    assert "clear_queue" in env.control.calls and page.queue_label.text() == "Up next: nothing"


def test_steering_and_going_back_need_a_running_browser_task(env):
    page = env.page
    assert not page.steer_btn.isEnabled() and not page.back_btn.isEnabled()
    release = threading.Event()
    runner = make_runner(env, Script(call("browser_open", url=SHOP), finish(), gate=lambda n: release.wait(5)))
    env.holder["runner"] = runner
    runner.start("browse the shop", task_type="interactive")
    try:
        assert _wait_ui(lambda: page.refresh() or page.steer_btn.isEnabled())
        page.steer_edit.setText("click the reviews tab")
        page.steer_btn.click()
        assert ("steer", "click the reviews tab") in env.control.calls and page.steer_edit.text() == ""
        page.back_btn.click()
        assert ("back", "STATE") in env.control.calls
    finally:
        release.set()
        runner.join(5)


def test_links_from_the_last_search_can_be_read_or_opened(env, monkeypatch):
    page = env.page
    view = {"links": [{"url": "https://www.alpha.example.test/a", "title": "Alpha", "tried": True},
                      {"url": "https://beta.example.test/b", "title": "", "tried": False}]}
    view.update(task_id="t1", goal="compare", status="completed", reason="", steps=[], step_count=0, budget=10,
                verdict="verified", summary="", pending_approval=None, task_type="research", sources=[])
    env.holder["runner"] = SimpleNamespace(task_id="t1", active=False, view=lambda: dict(view), add_listener=lambda fn: None)
    page.refresh()
    assert [page.links_list.item(i).text() for i in range(2)] == [
        "✓ 1. Alpha  —  alpha.example.test", "○ 2. beta.example.test"]
    assert page.open_other_btn.isEnabled()
    page.open_link_btn.click()
    assert "Pick a link" in page.action_label.text()
    page.links_list.setCurrentRow(1)
    page.open_link_btn.click()
    assert ("open_link", 1) in env.control.calls
    page.open_other_btn.click()
    assert ("open_link", "other") in env.control.calls
    opened = []
    import webbrowser

    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url))
    page.show_link_btn.click()
    assert opened == ["https://beta.example.test/b"]
    view["links"] = []
    page.refresh()
    assert page.links_list.count() == 0 and not page.open_link_btn.isEnabled()


def test_limits_are_editable_and_reach_the_runner(env, monkeypatch):
    for key in ("NIKKI_AGENT_MAX_STEPS", "NIKKI_AGENT_TIME_CAP_S", "NIKKI_AGENT_RESEARCH_PAGES"):
        monkeypatch.delenv(key, raising=False)
    runner = make_runner(env, Script(finish()))
    env.holder["runner"] = runner
    page = env.page
    page.limit_spins["NIKKI_AGENT_MAX_STEPS"].setValue(12)
    page.limit_spins["NIKKI_AGENT_TIME_CAP_S"].setValue(4)
    page.limit_spins["NIKKI_AGENT_RESEARCH_PAGES"].setValue(5)
    page.save_limits_btn.click()
    assert ("NIKKI_AGENT_TIME_CAP_S", "240") in env.env_writes
    assert runner.max_steps == 12 and runner.time_cap_s == 240.0 and runner.research_pages == 5
    assert "Saved" in page.limits_note.text()
    assert any("5 pages" in lbl.text() for lbl in page.limit_labels)


@pytest.mark.parametrize("task_type", ["research", "files", "apps"])
def test_steer_enabled_for_research_files_and_apps_tasks(env, task_type):
    page = env.page
    view = {
        "task_id": f"t-{task_type}",
        "goal": f"handle {task_type}",
        "status": "running",
        "reason": "",
        "steps": [],
        "step_count": 0,
        "budget": 10,
        "verdict": None,
        "summary": "",
        "pending_approval": None,
        "task_type": task_type,
        "sources": [],
        "links": [],
    }
    env.holder["runner"] = SimpleNamespace(
        task_id=view["task_id"],
        active=True,
        task_type=task_type,
        view=lambda: dict(view),
        add_listener=lambda fn: None,
        cancel=lambda: True,
        join=lambda t=None: True,
    )
    page.refresh()
    assert page.steer_edit.isEnabled() and page.steer_btn.isEnabled()
    page.steer_edit.setText("focus on pricing")
    page.steer_btn.click()
    assert ("steer", "focus on pricing") in env.control.calls
    assert page.steer_edit.text() == ""


def test_research_steer_fallback_attaches_to_runner_when_control_rejects_research(env):
    from collections import deque

    page = env.page
    view = {
        "task_id": "t-res-fb",
        "goal": "compare laptops",
        "status": "running",
        "reason": "",
        "steps": [],
        "step_count": 0,
        "budget": 10,
        "verdict": None,
        "summary": "",
        "pending_approval": None,
        "task_type": "research",
        "sources": [],
        "links": [],
    }
    runner = SimpleNamespace(
        task_id="t-res-fb",
        active=True,
        task_type="research",
        _steer=deque(maxlen=3),
        _pause=threading.Event(),
        pending_approval=None,
        view=lambda: dict(view),
        add_listener=lambda fn: None,
        cancel=lambda: True,
        join=lambda t=None: True,
    )
    env.holder["runner"] = runner
    env.control.steer = lambda text: (False, "can't steer research")
    page.refresh()
    assert page.steer_edit.isEnabled()
    page.steer_edit.setText("prefer gamma")
    page.steer_btn.click()
    assert list(runner._steer) == ["prefer gamma"]
    assert page.steer_edit.text() == ""


def test_collapsible_live_preview_thumbnail_updates_safely(env):
    import base64
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage
    from nikki.core.bus import EventBus

    bus = EventBus()
    page = AgentTasksPage(
        runner_getter=lambda: env.holder["runner"],
        store_getter=lambda: env.store,
        policy_path=env.policy_path,
        control=env.control,
        search_path=env.search_path,
        brave_key_store=(lambda: "", lambda v: True),
        bus=bus,
    )
    try:
        assert page.preview_container.isHidden()
        assert not page.preview_toggle_btn.isChecked()
        page.preview_toggle_btn.click()
        assert not page.preview_container.isHidden()
        assert page.preview_toggle_btn.isChecked()

        img = QImage(32, 24, QImage.Format_RGB32)
        img.fill(0xFF3B82F6)
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        b64 = base64.b64encode(bytes(buf.data())).decode("ascii")

        bus.publish("observation", screenshot_b64=b64, url="https://example.test/live")
        _pump(0.1)
        assert not page.preview_label.pixmap().isNull()
        assert "example.test/live" in page.preview_meta_label.text()

        # Malformed frame must not crash or discard the valid thumbnail
        bus.publish("task_frame", frame="not-valid-base64!!!")
        _pump(0.1)
        assert not page.preview_label.pixmap().isNull()

        page.preview_toggle_btn.click()
        assert page.preview_container.isHidden()
    finally:
        page._timer.stop()
        page.deleteLater()


def test_unified_live_step_feed_renders_everyday_and_planner_steps(env):
    from nikki.core.bus import EventBus

    bus = EventBus()
    page = AgentTasksPage(
        runner_getter=lambda: env.holder["runner"],
        store_getter=lambda: env.store,
        policy_path=env.policy_path,
        control=env.control,
        search_path=env.search_path,
        brave_key_store=(lambda: "", lambda v: True),
        bus=bus,
    )
    try:
        bus.publish("everyday_steps", type="started", steps=["open notepad", "snap left"])
        bus.publish("everyday_steps", type="step", index=0, total=2, command="open notepad")
        bus.publish("planner_step", index=1, summary="check calendar", ok=True)
        _pump(0.1)
        items = [page.steps_list.item(i).text() for i in range(page.steps_list.count())]
        assert any("[everyday]" in it and "open notepad" in it for it in items)
        assert any("[planner]" in it and "check calendar" in it for it in items)
        assert page.status_label.text() == "Working"

        bus.publish("everyday_steps", type="finished", results=["ok", "ok"])
        _pump(0.1)
        items = [page.steps_list.item(i).text() for i in range(page.steps_list.count())]
        assert items[0].startswith("✓ [everyday]")
    finally:
        page._timer.stop()
        page.deleteLater()


def test_task_chip_steer_for_research_and_unified_bus_feed(env):
    from nikki.core.bus import EventBus
    from nikki.ui.ui_task_chip import TaskChip

    bus = EventBus()
    view = {
        "task_id": "t-chip-res",
        "goal": "compare laptops",
        "status": "running",
        "reason": "",
        "steps": [],
        "step_count": 1,
        "budget": 3,
        "verdict": None,
        "summary": "",
        "pending_approval": None,
        "task_type": "research",
        "sources": [],
        "links": [],
    }
    runner = SimpleNamespace(
        task_id="t-chip-res",
        active=True,
        task_type="research",
        view=lambda: dict(view),
        add_listener=lambda fn: None,
    )
    chip = TaskChip(runner, control=env.control, bus=bus)
    try:
        assert chip.steer_edit.isEnabled() and chip.steer_btn.isEnabled()
        chip.steer_edit.setText("check battery life")
        chip.steer_btn.click()
        assert ("steer", "check battery life") in env.control.calls
        assert chip.steer_edit.text() == ""

        # Switch runner idle and verify unified everyday_steps feed on TaskChip
        runner.task_id = None
        runner.active = False
        chip.refresh()
        bus.publish("everyday_steps", type="started", steps=["open spotify", "play music"])
        bus.publish("everyday_steps", type="step", index=1, total=2, command="play music")
        _pump(0.1)
        assert "Step 2 of 2: play music" in chip.label.text()
    finally:
        chip.close()
        chip.deleteLater()


def test_wake_word_opt_in_and_non_blocking_stop_interrupt(monkeypatch):
    import speech_recognition as sr
    from nikki.agent import everyday
    from nikki.interaction import follow_up, stt

    monkeypatch.delenv("NIKKI_WAKE_WORD", raising=False)
    assert follow_up.wake_word_enabled() is False
    assert stt.wake_word_enabled() is False

    monkeypatch.setenv("NIKKI_WAKE_WORD", "true")
    assert follow_up.wake_word_enabled() is True
    assert stt.matches_wake_word("Hey Nikki, check my schedule") is True
    assert stt.matches_wake_word("random background speech") is False

    assert follow_up.is_stop_interrupt("stop") is True
    assert follow_up.is_stop_interrupt("Hey Nikki, stop everything!") is True
    assert follow_up.is_stop_interrupt("where is the bus stop") is False

    class _DummyMic:
        stream = None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    # stt.listen with require_wake_word=True drops chatter without wake word,
    # but lets spoken stop commands through while something is running
    monkeypatch.setattr(stt, "STT_BACKEND", "google")
    monkeypatch.setattr(stt, "_microphone", lambda: _DummyMic())
    monkeypatch.setattr(stt._recognizer, "listen", lambda *a, **kw: sr.AudioData(b"\x01\x00" * 100, 16000, 2))
    monkeypatch.setattr(stt._recognizer, "recognize_google", lambda audio, **kw: "open notepad")
    assert stt.listen(require_wake_word=True) is None
    assert stt.last_status == "wake_word_missed"

    monkeypatch.setattr(stt._recognizer, "recognize_google", lambda audio, **kw: "stop")
    stt.clear_stop_interrupt()
    assert stt.listen(require_wake_word=True) is None
    assert stt.stop_interrupt_detected() is False
    monkeypatch.setattr(stt, "something_to_stop", lambda: True)
    assert stt.listen(require_wake_word=True) == "stop"
    assert stt.stop_interrupt_detected() is True
    assert stt.consume_stop_interrupt() == "stop"

    # Non-blocking StopInterruptMonitor cancels a running multi-step everyday chain
    step_started = threading.Event()
    release_step = threading.Event()
    ran = []

    def fake_dispatch_checked(state, cmd, **_kw):
        ran.append(cmd)
        if cmd == "step one":
            step_started.set()
            release_step.wait(2.0)
        return everyday.StepResult("TEST", cmd, "ok")

    monkeypatch.setattr(everyday, "dispatch_checked", fake_dispatch_checked)
    heard_seq = iter(["hello there", "stop now"])
    caught = []

    def _listen_for_stop():
        step_started.wait(1.0)
        return next(heard_seq, None)

    mon = stt.start_stop_monitor(
        on_interrupt=lambda txt: (caught.append(txt), release_step.set()),
        listen_fn=_listen_for_stop,
    )
    try:
        results = everyday.run_steps(None, [("TEST", "step one"), ("TEST", "step two")])
        assert [r.command for r in results] == ["step one"]
        assert ran == ["step one"]
        assert mon.triggered is True
        assert caught == ["stop now"]
    finally:
        release_step.set()
        stt.stop_stop_monitor()


