import importlib
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import nikki.core.mcp as mcp_pkg

ROOT = Path(__file__).resolve().parent.parent

PUBLIC_NAMES = {
    "MCPClient", "ConnectionManager", "ToolRegistry", "ToolExecutor", "SchemaMapper", "MCPServerConfig",
    "get_default_server_configs", "RiskEngine", "RiskMode", "PermissionManager", "ConfirmationManager",
    "OutputSanitizer",
}

SUBMODULES = (
    "nikki.core.mcp.client", "nikki.core.mcp.connection_manager", "nikki.core.mcp.tool_executor",
    "nikki.core.mcp.tool_registry", "nikki.core.mcp.schema_mapper", "nikki.core.mcp.server_config",
    "nikki.core.mcp.security", "nikki.core.mcp.security.confirmation_manager",
)


def _env(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("NIKKI_")}
    env["NIKKI_DATA_DIR"] = str(tmp_path / "data")
    env["PYTEST_CURRENT_TEST"] = "fresh-interpreter"
    env["QT_QPA_PLATFORM"] = "offscreen"
    return env


def _fresh(code, tmp_path, timeout=180):
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=_env(tmp_path), capture_output=True,
                         text=True, timeout=timeout)
    assert out.returncode == 0, out.stdout + out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


_LOADED = ("import json, sys; print(json.dumps({name: name in sys.modules for name in "
           "('mcp', 'mcp_types', 'nikki.core.mcp.client', 'nikki.core.mcp.connection_manager')}))")


def test_the_gateway_no_longer_pulls_in_the_mcp_sdk(tmp_path):
    loaded = _fresh("import nikki.agent.gateway\n" + _LOADED, tmp_path)
    assert loaded == dict.fromkeys(loaded, False)


def test_the_startup_imports_do_not_load_the_mcp_sdk(tmp_path):
    code = "import nikki.core.config, PySide6.QtWidgets, nikki.ai.local_brain, nikki.ui.bubble, nikki.main\n" + _LOADED
    loaded = _fresh(code, tmp_path, timeout=300)
    assert loaded == dict.fromkeys(loaded, False)


def test_every_public_name_still_resolves_to_the_same_object():
    assert set(mcp_pkg.__all__) == PUBLIC_NAMES
    for name in PUBLIC_NAMES:
        module = importlib.import_module(mcp_pkg._EXPORTS[name])
        assert getattr(mcp_pkg, name) is getattr(module, name)


def test_from_imports_and_submodule_imports_keep_working():
    from nikki.core.mcp import MCPClient, RiskMode, ToolRegistry, client, server_config
    from nikki.core.mcp.security import RiskMode as SecurityRiskMode

    assert MCPClient is client.MCPClient
    assert RiskMode is SecurityRiskMode
    assert ToolRegistry.__module__ == "nikki.core.mcp.tool_registry"
    assert callable(server_config.bundled_provider)


def test_an_unknown_name_is_still_an_attribute_error():
    with pytest.raises(AttributeError, match="NotAThing"):
        mcp_pkg.NotAThing
    assert not hasattr(mcp_pkg, "NotAThing")


def test_dir_lists_the_lazy_names():
    assert PUBLIC_NAMES <= set(dir(mcp_pkg))


def test_a_missing_sdk_fails_at_first_use_not_at_startup(tmp_path):
    code = (
        "import json, sys\n"
        "sys.modules['mcp'] = None\n"
        "import nikki.agent.gateway\n"
        "from nikki.core.mcp.server_config import MCPServerConfig, bundled_provider\n"
        "from nikki.core.mcp import MCPServerConfig as Lazy, RiskMode\n"
        "errors = []\n"
        "for _ in range(2):\n"
        "    try:\n"
        "        from nikki.core.mcp import MCPClient\n"
        "        errors.append(None)\n"
        "    except ImportError as exc:\n"
        "        errors.append(type(exc).__name__)\n"
        "del sys.modules['mcp']\n"
        "from nikki.core.mcp import MCPClient\n"
        "print(json.dumps({'same_config': Lazy is MCPServerConfig, 'errors': errors,\n"
        "                  'recovered': MCPClient.__name__}))\n"
    )
    result = _fresh(code, tmp_path)
    assert result == {"same_config": True, "errors": ["ModuleNotFoundError"] * 2, "recovered": "MCPClient"}


def test_each_submodule_imports_on_its_own_without_a_cycle(tmp_path):
    procs = {
        name: subprocess.Popen([sys.executable, "-c", f"import importlib; importlib.import_module({name!r})"],
                               cwd=ROOT, env=_env(tmp_path), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True)
        for name in SUBMODULES
    }
    failures = {}
    for name, proc in procs.items():
        _out, err = proc.communicate(timeout=180)
        if proc.returncode != 0:
            failures[name] = err.strip().splitlines()[-1:]
    assert failures == {}


def test_the_hub_status_row_reports_servers_without_loading_the_sdk(tmp_path):
    code = ("import json, sys\n"
            "from nikki.ui import ui_hub_runtime\n"
            "servers = ui_hub_runtime._default_servers()\n"
            "print(json.dumps({'servers': servers, 'mcp': 'mcp' in sys.modules,\n"
            "                  'client': 'nikki.core.mcp.client' in sys.modules}))\n")
    result = _fresh(code, tmp_path)
    assert result["mcp"] is False and result["client"] is False
    assert result["servers"] and set(result["servers"].values()) <= {"idle", "disabled"}


def test_the_hub_status_before_first_use_matches_a_fresh_client(monkeypatch):
    from nikki.core.mcp.client import MCPClient
    from nikki.ui import ui_hub_runtime

    monkeypatch.setattr(MCPClient, "_instance", None)
    assert ui_hub_runtime._default_servers() == MCPClient().server_status()
    assert MCPClient._instance is None


def test_the_hub_status_uses_the_live_client_once_mcp_is_in_use(monkeypatch):
    from nikki.core.mcp.client import MCPClient
    from nikki.ui import ui_hub_runtime

    live = SimpleNamespace(server_status=lambda: {"windows_automation": "connected"})
    monkeypatch.setattr(MCPClient, "_instance", live)
    assert ui_hub_runtime._default_servers() == {"windows_automation": "connected"}


def test_the_planner_still_builds_its_tools_when_mcp_cannot_load(monkeypatch):
    from nikki.ai import planner

    monkeypatch.delitem(mcp_pkg.__dict__, "MCPClient", raising=False)
    monkeypatch.setitem(sys.modules, "nikki.core.mcp.client", None)
    tools = planner.tool_definitions("check my wifi")
    assert tools
    assert all("function" in t for t in tools)
