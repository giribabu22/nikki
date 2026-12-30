"""Targeted Window & Desktop Browser Controller for Nikki.

Provides reliable, end-to-end window manipulation and browser control:
  - Targeted Window Operations:
      - focus / bring to front (with iconic un-minimize & restore)
      - maximize / restore / minimize / close
      - snap window to left or right half of the monitor
      - trigger save (Ctrl+S) in active or target application
      - execute shell command in terminal (PowerShell, Windows Terminal, CMD)
      - cancel/interrupt command in terminal (Ctrl+C)
      - type or paste text into target window
  - Desktop Browser Controls (Chrome, Edge, Brave, Firefox):
      - switch to specific tab by name (UI Automation TabItem selection or search)
      - open new tab (optionally navigating to URL)
      - close current tab (Ctrl+W)
      - refresh / reload page (Ctrl+R / F5)
      - navigate to URL (Ctrl+L + URL + Enter)
      - reopen closed tab (Ctrl+Shift+T)
      - zoom in / zoom out (Ctrl+Plus / Ctrl+Minus)
"""
from __future__ import annotations

import os
import time
from typing import List, Optional, Tuple

from nikki.automation import ui_policy
from nikki.core import debug_log
from nikki.interaction import system_control
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo


def _rust_driver():
    """The Rust desktop engine. Off Windows it is a stand-in that refuses every action."""
    from nikki.agent import drivers

    return drivers.get_driver()


def _check_window_allowed(win: WindowInfo) -> Optional[str]:
    """Fail closed if a target window is private or protected."""
    try:
        from nikki.agent import window_guard

        status = window_guard.classify_window(win, block_private=True)
        if status.blocked:
            return status.reason or "That window is protected, so I won't touch it."
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.window_controller:49", _nikki_exc)
        return "I couldn't verify that window safely, so I won't touch it."
    return None


def _rust_browser(drv, win: WindowInfo, command: str, ok_msg: str, fail_msg: str, text: str = "",
                  sent_msg: str = "I sent that to your browser, but I can't confirm the result.") -> Tuple[bool, str]:
    blocked = _check_window_allowed(win)
    if blocked:
        return False, blocked
    try:
        done = drv.browser_command(str(win.hwnd), command, text)
    except Exception as exc:
        debug_log.log("browser_ctrl", action="rust_browser_failed", command=command, error=type(exc).__name__)
        return False, f"{fail_msg} ({exc})"
    return True, ok_msg if done.get("verified") is True else sent_msg


def focus_handle(hwnd: int) -> bool:
    drv = _rust_driver()
    win = win32_windows.window_info(hwnd)
    if win is None or _check_window_allowed(win):
        return False
    try:
        return drv.focus(str(hwnd)).get("verified") is not False
    except Exception as exc:
        debug_log.log("window_ctrl", action="rust_focus_failed", error=type(exc).__name__)
        return False


def find_in_window(hwnd: int, query: str) -> Tuple[bool, str]:
    drv = _rust_driver()
    win = win32_windows.window_info(hwnd) if hwnd else None
    if win is None:
        return False, "I couldn't tell which window to search in."
    blocked = _check_window_allowed(win)
    if blocked:
        return False, blocked
    try:
        drv.find_text(str(hwnd), query)
        return True, f"I typed {query} into the search box there."
    except Exception as exc:
        debug_log.log("window_ctrl", action="rust_find_failed", error=type(exc).__name__)
        return False, f"I couldn't search in this window ({exc})."


BROWSER_ALIASES = ("chrome", "google chrome", "msedge", "edge", "brave", "firefox", "browser")
TERMINAL_ALIASES = ("terminal", "windows terminal", "powershell", "cmd", "command prompt", "pwsh")


def focus_target(target: str) -> Tuple[bool, str]:
    """Bring target application window to front and restore if minimized."""
    target_clean = target.strip().lower()
    if not target_clean:
        return False, "Which application would you like me to focus?"

    wins = win32_windows.find_windows(target_clean)
    if not wins:
        return False, f"I couldn't find an open window for '{target}'."

    win = wins[0]
    drv = _rust_driver()
    blocked = _check_window_allowed(win)
    if blocked:
        return False, blocked
    try:
        drv.focus(str(win.hwnd))
        return True, f"Switched to {ui_policy.app_label(win)}."
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.window_controller:117", exc)
        return False, f"I couldn't bring {target} to the front ({exc})."


def maximize_target(target: str = "") -> Tuple[bool, str]:
    """Maximize target application or the active foreground window."""
    target_clean = target.strip().lower()
    if not target_clean or target_clean in ("window", "this window", "current window", "the window", "active window"):
        try:
            import win32gui
            hwnd = win32gui.GetForegroundWindow()
            if hwnd and win32_windows.maximize_window(hwnd):
                return True, "Maximized the active window."
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.window_controller:130", _nikki_exc)
        return False, "I couldn't maximize the current window."

    drv = _rust_driver()
    wins = win32_windows.find_windows(target_clean)
    if not wins:
        return False, f"I couldn't find an open window for {target} to maximize."
    blocked = _check_window_allowed(wins[0])
    if blocked:
        return False, blocked
    try:
        drv.manage_window(str(wins[0].hwnd), "maximize")
        return True, f"Maximized {target}."
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.window_controller:144", exc)
        return False, f"I couldn't maximize {target} ({exc})."


def minimize_target(target: str = "") -> Tuple[bool, str]:
    """Minimize target application or the active foreground window."""
    target_clean = target.strip().lower()
    if not target_clean or target_clean in ("window", "this window", "current window", "the window", "active window"):
        try:
            import win32gui
            hwnd = win32gui.GetForegroundWindow()
            if hwnd and win32_windows.minimize_window(hwnd):
                return True, "Minimized the active window."
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.window_controller:157", _nikki_exc)
        return False, "I couldn't minimize the current window."

    drv = _rust_driver()
    wins = win32_windows.find_windows(target_clean)
    if not wins:
        return False, f"I couldn't find an open window for {target} to minimize."
    blocked = _check_window_allowed(wins[0])
    if blocked:
        return False, blocked
    try:
        drv.manage_window(str(wins[0].hwnd), "minimize")
        return True, f"Minimized {target}."
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.window_controller:171", exc)
        return False, f"I couldn't minimize {target} ({exc})."


def restore_target(target: str = "") -> Tuple[bool, str]:
    """Restore target application from minimized state."""
    target_clean = target.strip().lower()
    if not target_clean or target_clean in ("window", "this window", "current window", "the window", "active window"):
        target_clean = "window"

    drv = _rust_driver()
    wins = win32_windows.find_windows(target_clean)
    if not wins:
        return False, f"I couldn't find an open window for {target} to restore."
    blocked = _check_window_allowed(wins[0])
    if blocked:
        return False, blocked
    try:
        drv.manage_window(str(wins[0].hwnd), "restore")
        return True, f"Restored {target}."
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.window_controller:191", exc)
        return False, f"I couldn't restore {target} ({exc})."


def close_target(target: str = "") -> Tuple[bool, str]:
    """Close target application or the active foreground window."""
    target_clean = target.strip().lower()
    if not target_clean or target_clean in ("window", "this window", "current window", "the window", "active window"):
        try:
            import win32gui
            hwnd = win32gui.GetForegroundWindow()
            if hwnd and win32_windows.close_window(hwnd):
                return True, "Closed the active window."
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.window_controller:204", _nikki_exc)
        return False, "I couldn't close the current window."

    drv = _rust_driver()
    wins = win32_windows.find_windows(target_clean)
    if not wins:
        return False, f"I couldn't find an open window for {target} to close."
    blocked = _check_window_allowed(wins[0])
    if blocked:
        return False, blocked
    try:
        drv.close_app(str(wins[0].hwnd))
        return True, f"Closed {target}."
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.window_controller:218", exc)
        return False, f"I couldn't close {target} ({exc})."


def snap_target(target: str, side: str = "left") -> Tuple[bool, str]:
    """Snap target application window to left or right half of the monitor."""
    target_clean = target.strip().lower()
    side_clean = side.strip().lower()
    if side_clean not in ("left", "right"):
        side_clean = "left"

    wins = win32_windows.find_windows(target_clean)
    if not wins:
        return False, f"I couldn't find an open window for '{target}' to snap."

    win = wins[0]
    drv = _rust_driver()
    blocked = _check_window_allowed(win)
    if blocked:
        return False, blocked
    try:
        drv.manage_window(str(win.hwnd), "snap", side=side_clean)
        return True, f"Snapped {ui_policy.app_label(win)} to the {side_clean}."
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.window_controller:241", exc)
        return False, f"I couldn't snap {target} ({exc})."


def save_in_target(target: str = "") -> Tuple[bool, str]:
    """Trigger Ctrl+S save in target application or active window."""
    ok = system_control.save_file(target)
    if ok:
        label = f" in {target}" if target else ""
        return True, f"Saved the file{label}."
    return False, "I couldn't trigger save."


def execute_in_terminal(command: str, terminal_type: str = "") -> Tuple[bool, str]:
    """Focus open terminal and execute a shell command."""
    cmd_clean = command.strip()
    if not cmd_clean:
        return False, "What command would you like me to run in the terminal?"

    target = terminal_type.strip().lower()
    if not target:
        if win32_windows.find_windows("powershell"):
            target = "powershell"
        elif win32_windows.find_windows("windowsterminal"):
            target = "windowsterminal"
        else:
            target = "cmd"

    ok = system_control.send_keys_to_target(target, cmd_clean, press_enter=True)
    if ok:
        return True, f"Ran '{cmd_clean}' in {target}."
    return False, f"I couldn't find an open terminal window to run '{cmd_clean}'."


def interrupt_terminal(terminal_type: str = "") -> Tuple[bool, str]:
    """Send Ctrl+C to terminal to cancel running command."""
    target = terminal_type.strip().lower()
    if not target:
        if win32_windows.find_windows("powershell"):
            target = "powershell"
        elif win32_windows.find_windows("windowsterminal"):
            target = "windowsterminal"
        else:
            target = "cmd"

    ok = system_control.send_hotkey(target, ["ctrl", "c"])
    if ok:
        return True, f"Sent Ctrl C to {target}."
    return False, "I couldn't find an open terminal to interrupt."


def send_keys_to_window(target: str, text: str, press_enter: bool = True) -> Tuple[bool, str]:
    """Focus target application and type text."""
    ok = system_control.send_keys_to_target(target, text, press_enter=press_enter)
    if ok:
        return True, f"Entered text into {target}."
    return False, f"I couldn't send keys to {target}."


def open_file_in_editor(file_path: str, line: int = 1, editor: str = "code") -> Tuple[bool, str]:
    """Open a file at a specific line in VS Code or system editor, and bring to front."""
    clean_path = file_path.strip().strip('"').strip("'")
    if not clean_path:
        return False, "Which file would you like me to open?"

    full_path = os.path.abspath(clean_path)
    if not os.path.exists(full_path):
        return False, f"File not found: '{clean_path}'."

    ed = editor.strip().lower()
    if ed in ("code", "vscode", "vs code"):
        try:
            import shutil
            import subprocess

            code_bin = shutil.which("code") or shutil.which("code.cmd")
            if code_bin:
                arg = f"{full_path}:{max(1, int(line))}"
                subprocess.Popen([code_bin, "-g", arg])
                time.sleep(0.3)
                focus_target("code")
                return True, f"Opened {os.path.basename(full_path)} at line {line} in VS Code."
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.window_controller:323", _nikki_exc)

    try:
        import subprocess
        subprocess.Popen(["notepad.exe", full_path])
        time.sleep(0.3)
        focus_target("notepad")
        return True, f"Opened {os.path.basename(full_path)} in Notepad."
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.window_controller:332", exc)
        return False, f"Could not open file: {str(exc)}"


def _resolve_browser_window(browser_app: str = "chrome") -> Optional[WindowInfo]:
    """Locate the best matching desktop browser window."""
    b_clean = browser_app.strip().lower()
    drv = _rust_driver()
    named = "".join(c for c in b_clean if c.isalnum())
    for wanted in dict.fromkeys((named if named not in ("", "chrome", "browser") else "", "")):
        try:
            found = drv.find_browser(wanted)
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("automation.window_controller:344", _nikki_exc)
            continue
        return WindowInfo(int(found["hwnd"]), str(found["title"]), str(found["process_name"]),
                          int(found["pid"]), "Chrome_WidgetWin_1", bool(found["is_minimized"]))
    return None


def switch_browser_tab(tab_query: str, browser_app: str = "chrome") -> Tuple[bool, str]:
    """Finds a matching tab in the browser and switches directly to it."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."

    query_clean = tab_query.strip().lower()
    if not query_clean:
        return False, "Which tab would you like to switch to?"

    drv = _rust_driver()
    blocked = _check_window_allowed(win)
    if blocked:
        return False, blocked
    try:
        drv.activate_browser_tab(str(win.hwnd), tab_query.strip())
        return True, f"Switched to '{tab_query}' tab."
    except Exception as exc:
        debug_log.log("browser_ctrl", action="rust_tab_select_failed", error=type(exc).__name__)
        return False, f"I couldn't switch to tab '{tab_query}' ({exc})."


def new_browser_tab(url: str = "", browser_app: str = "chrome") -> Tuple[bool, str]:
    """Open a new tab in the user's browser, optionally navigating to a URL."""
    win = _resolve_browser_window(browser_app)
    if win:
        drv = _rust_driver()
        address = url.strip()
        if address and not address.startswith(("http://", "https://")):
            address = "https://" + address
        label = f" for {url}" if url else ""
        return _rust_browser(drv, win, "new_tab", f"Opened new browser tab{label}.",
                             "I couldn't open a new browser tab.", address)
    else:
        import webbrowser
        webbrowser.open(url or "https://google.com")
        return True, f"Opened new browser tab{' for ' + url if url else ''}."

    try:
        from nikki.interaction.system_control import pyautogui
        pyautogui.hotkey("ctrl", "t")
        if url:
            time.sleep(0.15)
            clean_url = url.strip()
            if not clean_url.startswith(("http://", "https://")):
                clean_url = "https://" + clean_url
            pyautogui.write(clean_url, interval=0.01)
            pyautogui.press("enter")
        label = f" for {url}" if url else ""
        return True, f"Opened new browser tab{label}."
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("automation.window_controller:401", _nikki_exc)
        return False, "I couldn't open a new browser tab."


def close_browser_tab(browser_app: str = "chrome") -> Tuple[bool, str]:
    """Close the current tab in the browser (Ctrl+W)."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."

    drv = _rust_driver()
    return _rust_browser(drv, win, "close_tab", "Closed the browser tab.", "I couldn't close the browser tab.")


def refresh_browser(browser_app: str = "chrome") -> Tuple[bool, str]:
    """Reload / refresh current page in the browser (Ctrl+R)."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."

    drv = _rust_driver()
    return _rust_browser(drv, win, "reload", "Refreshed the page.", "I couldn't refresh the browser page.")


def navigate_browser(url: str, browser_app: str = "chrome") -> Tuple[bool, str]:
    """Focus address bar (Ctrl+L) and navigate to target URL in browser."""
    clean_url = url.strip()
    if not clean_url:
        return False, "What website or URL would you like me to open?"

    if not clean_url.startswith(("http://", "https://")):
        clean_url = "https://" + clean_url

    win = _resolve_browser_window(browser_app)
    if not win:
        import webbrowser
        webbrowser.open(clean_url)
        return True, f"Navigating to {clean_url} in your browser."

    drv = _rust_driver()
    return _rust_browser(drv, win, "navigate", f"Navigating to {clean_url}.",
                         f"I couldn't navigate to {clean_url}.", clean_url,
                         f"I asked your browser to go to {clean_url}, but I haven't checked that it loaded.")


def reopen_browser_tab(browser_app: str = "chrome") -> Tuple[bool, str]:
    """Reopen the last closed tab in the browser (Ctrl+Shift+T)."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."

    drv = _rust_driver()
    return _rust_browser(drv, win, "reopen_tab", "Reopened the closed tab.", "I couldn't reopen the closed tab.")


def zoom_browser(direction: str = "in", browser_app: str = "chrome") -> Tuple[bool, str]:
    """Zoom in, zoom out, or reset zoom in the browser."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."

    d = direction.lower()
    drv = _rust_driver()
    if d in ("in", "larger", "plus"):
        return _rust_browser(drv, win, "zoom_in", "Zoomed in.", "I couldn't adjust browser zoom.")
    if d in ("out", "smaller", "minus"):
        return _rust_browser(drv, win, "zoom_out", "Zoomed out.", "I couldn't adjust browser zoom.")
    return _rust_browser(drv, win, "zoom_reset", "Reset zoom.", "I couldn't adjust browser zoom.")


def list_browser_tabs(browser_app: str = "chrome") -> Tuple[bool, List[str], str]:
    """List open tabs in the browser using UI Automation."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, [], "I couldn't find an open browser window."

    drv = _rust_driver()
    blocked = _check_window_allowed(win)
    if blocked:
        return False, [], blocked
    try:
        res = drv.list_browser_tabs(str(win.hwnd))
        tabs = [str(t.get("title") or "").strip() for t in (res.get("tabs") or []) if str(t.get("title") or "").strip()]
        count = len(tabs)
        if count == 0:
            return True, [], "I couldn't read any open tab titles."
        if count == 1:
            speech = f"You have 1 open tab: {tabs[0]}."
        elif count <= 4:
            speech = f"You have {count} open tabs: {', '.join(tabs[:-1])}, and {tabs[-1]}."
        else:
            speech = f"You have {count} open tabs, including {', '.join(tabs[:3])}."
        return True, tabs, speech
    except Exception as exc:
        debug_log.log("browser_ctrl", action="rust_list_tabs_failed", error=type(exc).__name__)
        return False, [], f"I couldn't list open browser tabs ({exc})."


def next_browser_tab(browser_app: str = "chrome") -> Tuple[bool, str]:
    """Switch to the next tab in the browser (Ctrl+Tab)."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."
    drv = _rust_driver()
    return _rust_browser(drv, win, "next_tab", "Switched to next tab.", "I couldn't switch to the next tab.")


def previous_browser_tab(browser_app: str = "chrome") -> Tuple[bool, str]:
    """Switch to the previous tab in the browser (Ctrl+Shift+Tab)."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."
    drv = _rust_driver()
    return _rust_browser(drv, win, "previous_tab", "Switched to previous tab.", "I couldn't switch to the previous tab.")


def browser_go_back(browser_app: str = "chrome") -> Tuple[bool, str]:
    """Navigate back in browser history (Alt+Left)."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."
    drv = _rust_driver()
    return _rust_browser(drv, win, "back", "Navigated back.", "I couldn't navigate back.")


def browser_go_forward(browser_app: str = "chrome") -> Tuple[bool, str]:
    """Navigate forward in browser history (Alt+Right)."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."
    drv = _rust_driver()
    return _rust_browser(drv, win, "forward", "Navigated forward.", "I couldn't navigate forward.")
