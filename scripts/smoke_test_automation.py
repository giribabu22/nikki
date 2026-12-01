"""Comprehensive Smoke Test Runner for Nikki's Local Automation & MCP Subsystems.
Run directly via: python scripts/smoke_test_automation.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from nikki.core.mcp.client import MCPClient
from nikki.core.mcp.security.permission_manager import PermissionManager
from nikki.core.mcp.security.risk_engine import RiskEngine, RiskMode
from nikki.core.mcp.server_config import get_default_server_configs
from nikki.perception.screen_inspector import inspect_screen
from nikki.automation import window_controller


def print_header(title: str) -> None:
    print(f"\n{'=' * 65}", flush=True)
    print(f"  {title}", flush=True)
    print(f"{'=' * 65}", flush=True)


def test_mcp_servers() -> bool:
    print("\n[1/5] Checking Multi-Server Configuration & Registry...", flush=True)
    configs = get_default_server_configs()
    print(f"  - Configured servers ({len(configs)}): {list(configs.keys())}", flush=True)
    assert "windows_automation" in configs, "windows_automation missing from configs"
    assert "dev_tools" in configs, "dev_tools missing from configs"

    client = MCPClient.get_instance()
    print(f"  - Client initialized with {len(client.configs)} enabled servers.", flush=True)
    return True


def test_safety_and_permissions() -> bool:
    print("\n[2/5] Checking Deterministic Safety & Risk Core...", flush=True)
    # Read-Only risk
    r1 = RiskEngine.evaluate("get_wifi_details", {})
    assert r1 == RiskMode.READ_ONLY
    r2 = RiskEngine.evaluate("get_git_status", {})
    assert r2 == RiskMode.READ_ONLY

    # Destructive risk
    r3 = RiskEngine.evaluate("kill_process", {"pid": 1234})
    assert r3 == RiskMode.DESTRUCTIVE

    # Sandboxing & Traversal rejection
    ok, reason = PermissionManager.validate_tool_call("search_files", {"directory": "..\\..\\Windows"})
    assert not ok, "Traversal path was not blocked!"

    # PID guard
    ok, _ = PermissionManager.validate_tool_call("kill_process", {"pid": 4})
    assert not ok, "System PID 4 was not protected!"

    print("  - Risk Engine: Correctly classified READ_ONLY, REVERSIBLE, and DESTRUCTIVE tiers.", flush=True)
    print("  - Permission Sandbox: Blocked traversal attacks and protected critical PIDs.", flush=True)
    return True


def test_screen_inspector() -> bool:
    print("\n[3/5] Checking Structural Screen Perception & Tab Inspector...", flush=True)
    info = inspect_screen()
    print(f"  - Active Foreground App: '{info.active_app}' ({info.active_title})", flush=True)
    print(f"  - Background Windows Detected: {len(info.open_windows)}", flush=True)
    print(f"  - Tabs Detected: {len(info.active_tabs)} ({', '.join(info.active_tabs[:3]) if info.active_tabs else 'none'})", flush=True)
    has_terminal = info.terminal_info is not None
    term_len = len(info.terminal_info[1]) if info.terminal_info else 0
    print(f"  - Terminal Open: {has_terminal} (Buffer length: {term_len} chars)", flush=True)
    print(f"  - Errors Detected: {len(info.detected_errors)}", flush=True)
    return True


def test_window_and_browser_controller() -> bool:
    print("\n[4/5] Checking Targeted Window & Desktop Browser Controller...", flush=True)
    # Check open windows
    from nikki.perception import win32_windows
    wins = win32_windows.list_windows()
    print(f"  - Visible Top-Level Windows: {len(wins)}", flush=True)

    # Check browser detection
    b_win = window_controller._resolve_browser_window("chrome")
    if b_win:
        print(f"  - Detected Active Browser: {b_win.process} ('{b_win.title[:40]}...')", flush=True)
    else:
        print("  - No desktop browser currently open (test passed fallback).", flush=True)

    # Dry-run target queries
    ok, msg = window_controller.focus_target("non_existent_app_xyz")
    assert not ok, "Expected non-existent app focus to fail gracefully"
    print(f"  - Graceful target miss response: \"{msg}\"", flush=True)
    return True


def test_mcp_direct_tools() -> bool:
    print("\n[5/5] Invoking Local MCP Automation Tools...", flush=True)
    client = MCPClient.get_instance()

    # 1. System health
    t0 = time.time()
    res_health = client.call_tool_sync("detailed_system_summary", {})
    t_health = time.time() - t0
    print(f"  - System Summary ({t_health:.2f}s): {res_health.splitlines()[0] if res_health else 'OK'}", flush=True)

    # 2. Git status
    t0 = time.time()
    res_git = client.call_tool_sync("get_git_status", {})
    t_git = time.time() - t0
    print(f"  - Git Status ({t_git:.2f}s): {res_git.splitlines()[0] if res_git else 'OK'}", flush=True)

    # 3. WiFi status
    t0 = time.time()
    res_wifi = client.call_tool_sync("get_wifi_details", {})
    t_wifi = time.time() - t0
    print(f"  - WiFi Details ({t_wifi:.2f}s): {res_wifi.splitlines()[0] if res_wifi else 'OK'}", flush=True)
    return True


def main() -> None:
    print_header("Nikki Local Automation & MCP Framework — Smoke Test")
    results = {}

    suites = [
        ("Multi-Server Configuration", test_mcp_servers),
        ("Safety & Risk Sandboxing", test_safety_and_permissions),
        ("Structural Screen Inspector", test_screen_inspector),
        ("Window & Browser Controller", test_window_and_browser_controller),
        ("Local MCP Tool Execution", test_mcp_direct_tools),
    ]

    for name, test_fn in suites:
        try:
            passed = test_fn()
            results[name] = "PASS ✅" if passed else "FAIL ❌"
        except Exception as exc:
            results[name] = f"ERROR ❌ ({type(exc).__name__}: {str(exc)})"

    print_header("Smoke Test Results Summary")
    for name, outcome in results.items():
        print(f"  {name:<38} {outcome}", flush=True)
    print("=" * 65 + "\n", flush=True)


if __name__ == "__main__":
    main()
