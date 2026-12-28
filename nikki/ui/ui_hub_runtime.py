from __future__ import annotations

import os
import sys
import threading
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QPushButton, QVBoxLayout, QWidget

from nikki.ui.ui_rows import Row, SwitchRow, group, section

AUTO = "Best installed (automatic)"
MEMORY_MODES = (("", "Automatic"), ("true", "On: one model at a time, small prompts"), ("false", "Off"))


def _default_summary() -> dict:
    from nikki.ai import smol_brain

    return smol_brain.runtime_summary()


def _default_servers() -> dict:
    client_module = sys.modules.get("nikki.core.mcp.client")
    client = getattr(getattr(client_module, "MCPClient", None), "_instance", None)
    if client is not None:
        return client.server_status()
    from nikki.core.mcp.server_config import get_default_server_configs

    return {name: "idle" if cfg.enabled else "disabled" for name, cfg in get_default_server_configs().items()}


def _default_lifecycle() -> dict:
    from nikki.core.lifecycle import lifecycle

    return lifecycle.snapshot()


_MAX_SHOWN_COMPONENTS = 5
_MB = float(2**20)
_GB = float(2**30)
_CPU_DELTA_PCT = 0.5
_RAM_DELTA_PCT = 0.5
_PROC_MEM_DELTA_PCT = 0.1
_PROC_RSS_DELTA_BYTES = 1024 * 1024
_RAM_AVAIL_DELTA_BYTES = 64 * 1024 * 1024


def _save_env(key: str, value: str) -> None:
    from nikki.core import settings

    settings.save(key, value)


def _repick() -> None:
    from nikki.ai import smol_brain

    smol_brain.repick_tools_model()


def chat_line(info: dict) -> str:
    return f"{info['chat']} answers first, on this PC" if info.get("chat") else "Not ready yet; Nikki uses her other brains"


def tools_line(info: dict) -> str:
    if info.get("tools"):
        return f"{info['tools']} plans tool calls and web tasks"
    if info.get("choices"):
        return "None picked yet"
    return "No installed model can use tools. Add Qwen 2.5 above."


def memory_line(info: dict) -> str:
    ram = f"{info['ram_gb']} GB RAM" if info.get("ram_gb") else "RAM unknown"
    if info.get("low_memory"):
        base = f"{ram}: one model loaded at a time, tool models up to {info['ceiling_gb']} GB, short prompts"
        if info.get("external_ollama"):
            return base + " (Ollama was started outside Nikki, so the one-model limit may not apply)"
        return base
    return f"{ram}: normal mode"


def servers_line(servers: dict) -> str:
    if not servers:
        return "None configured"
    names = {"windows_automation": "Windows", "browser_automation": "Browser tabs", "dev_tools": "Developer"}
    parts = [f"{names.get(n, n)} {state}" for n, state in servers.items() if state != "disabled"]
    return ", ".join(parts) + ". Idle helpers stop after a few minutes and start again when needed."


def _format_component_list(ids: list[str], count: int) -> str:
    if ids:
        shown = ids[:_MAX_SHOWN_COMPONENTS]
        extra = max(0, count - len(shown))
        text = ", ".join(shown)
        return f"{text} (+{extra} more)" if extra else text
    return f"{count} component{'s' if count != 1 else ''}" if count > 0 else ""


def health_tone(status: dict) -> str:
    if not isinstance(status, dict) or not status or status.get("available") is False:
        return "grey"
    overall = status.get("overall", "unknown")
    counts = status.get("counts") if isinstance(status.get("counts"), dict) else {}
    failed_count = int(counts.get("failed", 0) or 0)
    degraded_count = int(counts.get("degraded", 0) or 0)
    if overall == "failed" or status.get("failed") or failed_count > 0:
        return "red"
    if overall == "degraded" or status.get("degraded") or degraded_count > 0:
        return "orange"
    if overall in ("running", "idle", "busy", "paused"):
        return "green"
    return "grey"


def health_line(status: dict) -> str:
    if not isinstance(status, dict) or not status or status.get("available") is False:
        return "Health status unavailable"
    overall = str(status.get("overall") or "unknown")
    counts = status.get("counts") if isinstance(status.get("counts"), dict) else {}
    total = int(counts.get("total", 0) or 0)
    running = int(counts.get("running", 0) or 0)
    failed_ids = list(status.get("failed") or [])
    degraded_ids = list(status.get("degraded") or [])
    failed_count = max(int(counts.get("failed", 0) or 0), len(failed_ids))
    degraded_count = max(int(counts.get("degraded", 0) or 0), len(degraded_ids))

    parts: list[str] = []
    if failed_count > 0:
        parts.append(f"Failed: {_format_component_list(failed_ids, failed_count)}")
    if degraded_count > 0:
        parts.append(f"Degraded: {_format_component_list(degraded_ids, degraded_count)}")
    if parts:
        suffix = f" ({total} tracked)" if total > 0 else ""
        return " · ".join(parts) + suffix

    label = overall.replace("_", " ").capitalize()
    if overall in ("degraded", "failed"):
        return f"{label} ({total} tracked)" if total > 0 else label
    if total > 0:
        return f"{label} · {running} of {total} active"
    return label


def _to_resource_dict(stats: object) -> dict:
    if stats is None:
        return {}
    if hasattr(stats, "to_dict"):
        try:
            stats = stats.to_dict()
        except Exception:
            return {}
    return dict(stats) if isinstance(stats, dict) else {}


def _valid_num(value: object) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _format_bytes(num_bytes: float) -> str:
    if num_bytes >= _GB:
        return f"{num_bytes / _GB:.1f} GB"
    if num_bytes >= 10 * _MB:
        return f"{num_bytes / _MB:.0f} MB"
    return f"{num_bytes / _MB:.1f} MB"


def _resources_has_data(data: dict) -> bool:
    if not data:
        return False
    if data.get("available") is False:
        return False
    return any(
        _valid_num(data.get(key)) is not None
        for key in (
            "system_cpu_percent",
            "process_cpu_percent",
            "ram_total_bytes",
            "ram_available_bytes",
            "ram_used_percent",
            "process_rss_bytes",
        )
    )


def resources_tone(stats: object) -> str:
    data = _to_resource_dict(stats)
    if not _resources_has_data(data):
        return "grey"
    ram_pct = _valid_num(data.get("ram_used_percent"))
    sys_cpu = _valid_num(data.get("system_cpu_percent"))
    if ram_pct is not None and ram_pct >= 95.0:
        return "red"
    if (ram_pct is not None and ram_pct >= 85.0) or (sys_cpu is not None and sys_cpu >= 85.0):
        return "orange"
    return "blue"


def resources_line(stats: object) -> str:
    data = _to_resource_dict(stats)
    if not _resources_has_data(data):
        return "Resource usage unavailable"

    sys_cpu = _valid_num(data.get("system_cpu_percent"))
    proc_cpu = _valid_num(data.get("process_cpu_percent"))
    if sys_cpu is not None and proc_cpu is not None:
        cpu_text = f"CPU {sys_cpu:.1f}% (Nikki {proc_cpu:.1f}%)"
    elif sys_cpu is not None:
        cpu_text = f"CPU {sys_cpu:.1f}% (Nikki --)"
    elif proc_cpu is not None:
        cpu_text = f"CPU -- (Nikki {proc_cpu:.1f}%)"
    elif data.get("backend") == "unavailable" or data.get("error"):
        cpu_text = "CPU unavailable"
    else:
        cpu_text = "CPU --"

    ram_total = _valid_num(data.get("ram_total_bytes"))
    ram_avail = _valid_num(data.get("ram_available_bytes"))
    ram_pct = _valid_num(data.get("ram_used_percent"))
    if ram_total is not None and ram_total > 0 and ram_avail is not None:
        used = max(0.0, ram_total - min(ram_avail, ram_total))
        pct_val = ram_pct if ram_pct is not None else (used / ram_total) * 100.0
        ram_text = f"RAM {pct_val:.1f}% ({used / _GB:.1f} / {ram_total / _GB:.1f} GB, {ram_avail / _GB:.1f} GB free)"
    elif ram_pct is not None:
        ram_text = f"RAM {ram_pct:.1f}%"
    else:
        ram_text = "RAM unavailable"

    proc_rss = _valid_num(data.get("process_rss_bytes"))
    proc_mem_pct = _valid_num(data.get("process_memory_percent"))
    if proc_rss is not None and proc_rss >= 0:
        if proc_mem_pct is not None:
            proc_text = f"Nikki {_format_bytes(proc_rss)} ({proc_mem_pct:.1f}%)"
        else:
            proc_text = f"Nikki {_format_bytes(proc_rss)}"
    else:
        proc_text = "Nikki memory unavailable"

    return " · ".join((cpu_text, ram_text, proc_text))


def _metric_changed(prev: object, curr: object, threshold: float) -> bool:
    a = _valid_num(prev)
    b = _valid_num(curr)
    if (a is None) != (b is None):
        return True
    if a is None or b is None:
        return False
    return abs(a - b) >= threshold


def resources_changed(prev: Optional[object], curr: Optional[object]) -> bool:
    """Return True only when resource metrics cross a meaningful display threshold."""
    if prev is None:
        return True
    a = _to_resource_dict(prev)
    b = _to_resource_dict(curr)
    if _resources_has_data(a) != _resources_has_data(b):
        return True
    if not _resources_has_data(a) and not _resources_has_data(b):
        return False
    for flag in ("cpu_available", "ram_available", "process_memory_available"):
        if bool(a.get(flag)) != bool(b.get(flag)):
            return True
    if _valid_num(a.get("ram_total_bytes")) != _valid_num(b.get("ram_total_bytes")):
        return True
    if bool(a.get("error")) != bool(b.get("error")):
        return True
    if (a.get("backend") == "unavailable") != (b.get("backend") == "unavailable"):
        return True
    return (
        _metric_changed(a.get("system_cpu_percent"), b.get("system_cpu_percent"), _CPU_DELTA_PCT)
        or _metric_changed(a.get("process_cpu_percent"), b.get("process_cpu_percent"), _CPU_DELTA_PCT)
        or _metric_changed(a.get("ram_used_percent"), b.get("ram_used_percent"), _RAM_DELTA_PCT)
        or _metric_changed(a.get("process_memory_percent"), b.get("process_memory_percent"), _PROC_MEM_DELTA_PCT)
        or _metric_changed(a.get("process_rss_bytes"), b.get("process_rss_bytes"), _PROC_RSS_DELTA_BYTES)
        or _metric_changed(a.get("ram_available_bytes"), b.get("ram_available_bytes"), _RAM_AVAIL_DELTA_BYTES)
    )


class _Bridge(QObject):
    loaded = Signal(dict, dict, dict, dict)


class RuntimeSection(QWidget):
    def __init__(
        self,
        summary: Callable[[], dict] = _default_summary,
        servers: Callable[[], dict] = _default_servers,
        save_env: Callable[[str, str], None] = _save_env,
        repick: Callable[[], None] = _repick,
        lifecycle: Callable[[], dict] = _default_lifecycle,
        resources: Optional[Callable[[], dict]] = None,
        background: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._summary, self._servers, self._save_env, self._repick = summary, servers, save_env, repick
        self._lifecycle = lifecycle
        self._resources = resources
        self._uses_default_resources = resources is None
        self._owns_monitor = False
        self._last_resources: Optional[dict] = None
        self._resources_tone = "grey"
        self._health_tone = "grey"
        self._background = background
        self._busy = False
        self._filling = False
        self._bridge = _Bridge()
        self._bridge.loaded.connect(self.show_info)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        col.addWidget(section("How Nikki runs on this PC"))
        self.chat_row = Row("brain", "pink", "Chat model", "Checking…")
        self.tools_row = Row("tasks", "orange", "Tool and web-task model", "Checking…")
        self.tools_fix_btn = QPushButton("Fix")
        self.tools_fix_btn.setToolTip("Download a small tool-capable model (qwen2.5:1.5b)")
        self.tools_fix_btn.clicked.connect(self._fix_tools_model)
        self.tools_fix_btn.hide()
        self.tools_combo = QComboBox()
        self.tools_combo.setMinimumWidth(220)
        self.tools_combo.currentIndexChanged.connect(self._tools_picked)
        self.tools_row.trail(self.tools_fix_btn)
        self.tools_row.trail(self.tools_combo)
        self.memory_row = Row("flash", "green", "Low-memory mode", "Checking…")
        self.memory_fix_btn = QPushButton("Restart Ollama")
        self.memory_fix_btn.setToolTip("Restart Ollama under Nikki's one-model limit")
        self.memory_fix_btn.clicked.connect(self._restart_ollama)
        self.memory_fix_btn.hide()
        self.memory_combo = QComboBox()
        for _value, label in MEMORY_MODES:
            self.memory_combo.addItem(label)
        self.memory_combo.currentIndexChanged.connect(self._memory_picked)
        self.memory_row.trail(self.memory_fix_btn)
        self.memory_row.trail(self.memory_combo)
        self.cloud_chk = QCheckBox()
        self.cloud_chk.toggled.connect(self._cloud_toggled)
        self.cloud_row = SwitchRow(
            "flash", "blue", "Let hard tasks use the cloud brain",
            "When the PC's model gets stuck, a task may move to your cloud brain. Off: tasks stay on this PC.",
            switch=self.cloud_chk,
        )
        self.servers_row = Row("settings", "grey", "Tool helpers", "Checking…")
        self.resources_row = Row("chart", "grey", "System resources", "Checking…")
        self.health_row = Row("repair", "grey", "Component health", "Checking…")
        col.addLayout(group([
            self.chat_row,
            self.tools_row,
            self.memory_row,
            self.cloud_row,
            self.servers_row,
            self.resources_row,
            self.health_row,
        ]))
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(10_000)
        self.refresh()

    def _acquire_monitor(self) -> None:
        if not (self._background and self._uses_default_resources) or self._owns_monitor:
            return
        try:
            from nikki.core import resource_monitor

            resource_monitor.acquire_monitor()
            self._owns_monitor = True
        except Exception:
            pass

    def _release_monitor(self) -> None:
        if not self._owns_monitor:
            return
        self._owns_monitor = False
        try:
            from nikki.core import resource_monitor

            resource_monitor.release_monitor()
        except Exception:
            pass

    def showEvent(self, event) -> None:
        self._acquire_monitor()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._release_monitor()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:
        self._timer.stop()
        self._release_monitor()
        super().closeEvent(event)

    def _tick(self) -> None:
        if self.isVisible():
            self.refresh()

    def refresh(self) -> None:
        if self._busy:
            return
        self._busy = True
        if self._background:
            threading.Thread(target=self._load, name="hub-runtime", daemon=True).start()
        else:
            self._load()

    def _load(self) -> None:
        try:
            info = self._summary()
        except Exception:
            info = {}
        try:
            servers = self._servers()
        except Exception:
            servers = {}
        try:
            from nikki.core.lifecycle import health_summary

            health = health_summary(self._lifecycle)
        except Exception:
            health = {}
        try:
            if self._resources is not None:
                resources = _to_resource_dict(self._resources())
            else:
                from nikki.core import resource_monitor

                resources = _to_resource_dict(resource_monitor.get_snapshot())
        except Exception:
            resources = {}
        self._bridge.loaded.emit(info, servers, health, resources)

    def show_info(
        self,
        info: dict,
        servers: dict,
        health: Optional[dict] = None,
        resources: Optional[dict] = None,
    ) -> None:
        self._busy = False
        self._filling = True
        try:
            self.chat_row.sub.setText(chat_line(info))
            self.tools_row.sub.setText(tools_line(info))
            names = [AUTO] + [f"{name} · {size} GB" for name, size in info.get("choices", [])]
            if [self.tools_combo.itemText(i) for i in range(self.tools_combo.count())] != names:
                self.tools_combo.clear()
                self.tools_combo.addItems(names)
            preferred = info.get("preferred", "")
            index = next((i + 1 for i, (n, _s) in enumerate(info.get("choices", [])) if n == preferred), 0)
            self.tools_combo.setCurrentIndex(index)
            self.tools_fix_btn.setVisible(bool(info) and not info.get("tools") and not info.get("choices"))
            self.memory_row.sub.setText(memory_line(info))
            self.memory_fix_btn.setVisible(bool(info.get("low_memory") and info.get("external_ollama")))
            setting = info.get("low_memory_setting", "")
            mode = {"1": "true", "yes": "true", "on": "true", "0": "false", "no": "false", "off": "false"}.get(setting, setting)
            self.memory_combo.setCurrentIndex(next((i for i, (v, _l) in enumerate(MEMORY_MODES) if v == mode), 0))
            self.cloud_chk.setChecked(bool(info.get("cloud_escalate")))
            self.servers_row.sub.setText(servers_line(servers))
            if resources is not None:
                res_dict = _to_resource_dict(resources)
                if resources_changed(self._last_resources, res_dict):
                    text = resources_line(res_dict)
                    if text != self.resources_row.sub.text():
                        self.resources_row.sub.setText(text)
                    tone = resources_tone(res_dict)
                    if tone != self._resources_tone:
                        self._resources_tone = tone
                        self.resources_row.badge.set_icon("chart", tone)
                    self._last_resources = res_dict
            if health is not None:
                self.health_row.sub.setText(health_line(health))
                tone = health_tone(health)
                if tone != self._health_tone:
                    self._health_tone = tone
                    self.health_row.badge.set_icon("repair", tone)
        finally:
            self._filling = False

    def _tools_picked(self, index: int) -> None:
        if self._filling or index < 0:
            return
        text = self.tools_combo.itemText(index)
        self._save_env("NIKKI_TOOLS_MODEL", "" if index == 0 else text.split(" · ", 1)[0])
        self._after_change()

    def _memory_picked(self, index: int) -> None:
        if self._filling or index < 0:
            return
        self._save_env("NIKKI_LOW_MEMORY", MEMORY_MODES[index][0])
        self._after_change()

    def _cloud_toggled(self, on: bool) -> None:
        if self._filling:
            return
        self._save_env("NIKKI_AGENT_CLOUD_ESCALATE", "true" if on else "false")

    def _fix_tools_model(self) -> None:
        def run() -> None:
            try:
                from nikki.ai import ollama_manager

                ollama_manager.pull_model("qwen2.5:1.5b")
                self._repick()
            finally:
                self._load()

        self.tools_fix_btn.setEnabled(False)
        self.tools_row.sub.setText("Downloading qwen2.5:1.5b…")
        threading.Thread(target=run, name="hub-fix-tools", daemon=True).start()

    def _restart_ollama(self) -> None:
        def run() -> None:
            try:
                from nikki.ai import ollama_manager

                ollama_manager.restart_ollama()
            finally:
                self._load()

        self.memory_fix_btn.setEnabled(False)
        self.memory_row.sub.setText("Restarting Ollama…")
        threading.Thread(target=run, name="hub-restart-ollama", daemon=True).start()

    def _after_change(self) -> None:
        def run() -> None:
            try:
                self._repick()
            finally:
                self._load()

        self._busy = True
        if self._background:
            threading.Thread(target=run, name="hub-runtime-pick", daemon=True).start()
        else:
            run()


def add_section(win, col: QVBoxLayout) -> RuntimeSection:
    section_widget = RuntimeSection()
    win._runtime_section = section_widget
    col.addWidget(section_widget)
    return section_widget
