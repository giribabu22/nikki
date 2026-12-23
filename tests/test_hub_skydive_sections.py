from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication, QPushButton

from nikki.agent import policy_file
from nikki.agent.store import AgentStore
from nikki.core import settings
from nikki.core.bus import EventBus
from nikki.ui import ui_hub_help, ui_hub_shell
from nikki.ui.ui_agent_tasks import AgentTasksPage
from nikki.ui.ui_app_window import NikkiAppWindow


def _app():
    return QApplication.instance() or QApplication([])


class _Audit:
    def recent(self, _count):
        return []


class _Docker:
    SERVICES = {}
    SEARXNG_URL = "http://localhost:8080"

    def docker_state(self):
        return False, "Docker is unavailable."

    def status(self):
        return {}


class _Control:
    def __init__(self, bus):
        self._wired_state = SimpleNamespace(bus=bus)
        self.calls = []

    def queued_goals(self):
        return []

    def start(self, state, goal, kind):
        self.calls.append(("start", state, goal, kind))
        return True, "Started."

    def undo_last(self, state):
        self.calls.append(("undo_last", state))
        return True, "Undid the last supported action."


def _worker(bus):
    worker = MagicMock()
    worker.bus = bus
    worker.state.appearance.avatar_3d_model = "girl"
    worker.state.appearance.skin_name = "original"
    worker.state.appearance.size_scale = 1.0
    worker.state.muted = False
    worker.state.gestures.running = False
    worker.conversation_mode = True
    return worker


def test_tasks_page_skydive_controls_publish_save_undo_and_add_apps(monkeypatch, tmp_path):
    _app()
    bus = EventBus()
    events = []
    for name in ("cursor_speed_changed", "coaching_overlay_config", "hud_pin_changed",
                 "coaching_overlay_show", "coaching_overlay_clear"):
        bus.subscribe(name, lambda _name=name, **payload: events.append((_name, payload)))
    saved = []
    monkeypatch.setattr(settings, "save", lambda key, value: saved.append((key, value)) or True)
    store = AgentStore(tmp_path / "agent.db", key=b"k" * 32)
    control = _Control(bus)
    policy_path = tmp_path / "automation_policy.json"
    page = AgentTasksPage(
        runner_getter=lambda: None,
        store_getter=lambda: store,
        audit_getter=lambda: _Audit(),
        policy_path=policy_path,
        control=control,
        search_path=tmp_path / "search.json",
        brave_key_store=(lambda: "", lambda _value: True),
        docker=_Docker(),
        spawn=lambda work: work(),
        bus=bus,
    )
    try:
        assert page.skydive_group.title() == "Voice & desktop controls"
        assert page.skydive_group.parentWidget() is page
        assert "Currently allowed:" in page.allowed_apps_label.text()
        assert page.view_mode_combo.currentData() == "simple"
        assert page.advanced_toggle_btn.isHidden()
        assert set(page.task_category_combo.itemText(i) for i in range(page.task_category_combo.count())) == {
            "Website automation", "Desktop applications", "Files and folders",
            "Developer assistance", "Voice commands", "Multi-step automation",
        }
        page.task_category_combo.setCurrentText("Developer assistance")
        examples = [page.task_examples_list.item(i).text() for i in range(page.task_examples_list.count())]
        assert any("Docker logs" in example for example in examples)
        page.task_examples_list.setCurrentRow(next(i for i, text in enumerate(examples) if "Docker logs" in text))
        page.use_example_btn.click()
        assert "Docker logs" in page.task_edit.text()

        assert page.advanced_controls.isHidden()
        assert page.advanced_toggle_btn.text() == "Show agent, MCP & advanced settings"
        page.view_mode_combo.setCurrentIndex(page.view_mode_combo.findData("advanced"))
        assert not page.advanced_toggle_btn.isHidden()
        page.advanced_toggle_btn.click()
        assert not page.advanced_controls.isHidden()
        assert page.advanced_toggle_btn.text() == "Hide agent, MCP & advanced settings"
        assert page.agent_mcp_settings.title() == "Agent & MCP configuration"
        next_speed = "fast" if page._desktop_speed.currentData() != "fast" else "slow"
        page._desktop_speed.setCurrentIndex(page._desktop_speed.findData(next_speed))
        overlay = page._desktop_switches["NIKKI_OVERLAY_ENABLED"]
        overlay.setChecked(not overlay.isChecked())
        pinned = page._desktop_switches["NIKKI_HUD_PINNED"]
        pinned.setChecked(not pinned.isChecked())
        double_esc = page._desktop_switches["NIKKI_DOUBLE_ESC_KILL"]
        double_esc.setChecked(not double_esc.isChecked())

        buttons = {button.text(): button for button in page.skydive_group.findChildren(QPushButton)}
        buttons["Open Calculator"].click()
        buttons["Undo last action"].click()
        buttons["Preview guidance"].click()
        buttons["Clear guidance"].click()
        page.add_app_edit.setText("Blender")
        page.add_app_btn.click()

        assert ("NIKKI_AGENT_CURSOR_SPEED", next_speed) in saved
        assert any(key == "NIKKI_OVERLAY_ENABLED" for key, _value in saved)
        assert any(key == "NIKKI_HUD_PINNED" for key, _value in saved)
        assert any(key == "NIKKI_DOUBLE_ESC_KILL" for key, _value in saved)
        assert {name for name, _payload in events} >= {
            "cursor_speed_changed", "coaching_overlay_config", "hud_pin_changed",
            "coaching_overlay_show", "coaching_overlay_clear",
        }
        assert control.calls == [
            ("start", control._wired_state, "Open Calculator", None),
            ("undo_last", control._wired_state),
        ]
        assert "Blender" in policy_file.load(policy_path).launch_apps
        assert "Blender" in page.apps_edit.text()
    finally:
        page._timer.stop()
        page.close()
        page.deleteLater()
        store.close()


def test_help_and_settings_expose_skydive_try_preview_reset_and_navigation(monkeypatch, tmp_path):
    _app()
    bus = EventBus()
    overlay_events = []
    bus.subscribe("coaching_overlay_show", lambda **payload: overlay_events.append(payload))
    saved = []
    monkeypatch.setattr(settings, "save", lambda key, value: saved.append((key, value)) or True)
    win = NikkiAppWindow(worker=_worker(bus))
    try:
        sent = []
        win._execute_guide_prompt = sent.append
        win.show_guide()
        help_page = ui_hub_shell.page(win, 4)
        buttons = {button.accessibleName(): button for button in help_page.findChildren(QPushButton)}
        prompt = ui_hub_help.TRY_SKYDIVE[1][2]
        assert all(f"Try: {item[2]}" in buttons for item in ui_hub_help.TRY_SKYDIVE)
        buttons[f"Try: {prompt}"].click()
        assert sent == [prompt]

        win.tabs.setCurrentIndex(3)
        win._test_overlay_btn.click()
        assert overlay_events[-1]["kind"] == "text"
        win._overlay_text_color_input.setText("#123456")
        win._overlay_bg_color_input.setText("#654321AA")
        win._reset_overlay_colors_btn.click()
        assert win._overlay_text_color_input.text() == "#FFFFFF"
        assert win._overlay_bg_color_input.text() == "#0F172AD9"
        assert ("NIKKI_OVERLAY_TEXT_COLOR", "#FFFFFF") in saved
        assert ("NIKKI_OVERLAY_BG_COLOR", "#0F172AD9") in saved

        weights = tmp_path / "gui-controls.pt"
        weights.write_bytes(b"weights")
        win._yolo_model_input.setText(str(weights))
        win._yolo_model_input.editingFinished.emit()
        win._yolo_controls_chk.setChecked(True)
        assert ("NIKKI_YOLO_MODEL", str(weights)) in saved
        assert ("NIKKI_YOLO_CONTROLS", True) in saved
        assert "Weights found" in win._yolo_status_label.text() or "ready" in win._yolo_status_label.text()
        assert win._vision_advanced_box.isHidden()
        win._vision_advanced_btn.click()
        assert not win._vision_advanced_box.isHidden()

        win._open_desktop_controls_btn.click()
        assert win.tabs.currentIndex() == ui_hub_shell.TASKS_INDEX
        win._open_help_try_btn.click()
        assert win.tabs.currentIndex() == 4
    finally:
        win.close()
        win.deleteLater()


def test_existing_hub_connects_when_worker_arrives_later():
    _app()
    win = NikkiAppWindow()
    bus = EventBus()
    worker = _worker(bus)
    try:
        assert win._connected_worker_bus is None
        win._attach_companion(worker=worker)
        assert win._connected_worker_bus is bus

        bus.publish("state_changed", status="thinking")
        _app().processEvents()
        assert win._last_speech_status == "thinking"

        subscriptions = len(win._worker_bus_subscriptions)
        win._attach_companion(worker=worker)
        assert len(win._worker_bus_subscriptions) == subscriptions
    finally:
        win.close()
        assert win._connected_worker_bus is None
        assert win._worker_bus_subscriptions == []
        win.deleteLater()

