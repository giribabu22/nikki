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
import subprocess
import time
from typing import List, Optional, Tuple

from nikki.automation import ui_automation, ui_policy
from nikki.core import debug_log
from nikki.interaction import system_control
from nikki.perception import win32_windows
from nikki.perception.win32_windows import WindowInfo

BROWSER_ALIASES = ("chrome", "google chrome", "msedge", "edge", "brave", "firefox", "browser")
TERMINAL_ALIASES = ("terminal", "windows terminal", "powershell", "cmd", "command prompt", "pwsh")


# ── Targeted Window Controls ────────────────────────────────────────────────


def focus_target(target: str) -> Tuple[bool, str]:
    """Bring target application window to front and restore if minimized."""
    target_clean = target.strip().lower()
    if not target_clean:
        return False, "Which application would you like me to focus?"

    wins = win32_windows.find_windows(target_clean)
    if not wins:
        return False, f"I couldn't find an open window for '{target}'."

    win = wins[0]
    ok = win32_windows.focus_window(win.hwnd)
    if ok:
        app_name = ui_policy.app_label(win)
        return True, f"Switched to {app_name}."
    return False, f"I couldn't bring {target} to the front."


def maximize_target(target: str = "") -> Tuple[bool, str]:
    """Maximize target application or the active foreground window."""
    target_clean = target.strip().lower()
    if not target_clean or target_clean in ("window", "this window", "current window", "the window", "active window"):
        try:
            import win32gui
            hwnd = win32gui.GetForegroundWindow()
            if hwnd and win32_windows.maximize_window(hwnd):
                return True, "Maximized the active window."
        except Exception:
            pass
        return False, "I couldn't maximize the current window."

    if win32_windows.maximize_app(target_clean):
        return True, f"Maximized {target}."
    return False, f"I couldn't find an open window for {target} to maximize."


def minimize_target(target: str = "") -> Tuple[bool, str]:
    """Minimize target application or the active foreground window."""
    target_clean = target.strip().lower()
    if not target_clean or target_clean in ("window", "this window", "current window", "the window", "active window"):
        try:
            import win32gui
            hwnd = win32gui.GetForegroundWindow()
            if hwnd and win32_windows.minimize_window(hwnd):
                return True, "Minimized the active window."
        except Exception:
            pass
        return False, "I couldn't minimize the current window."

    if win32_windows.minimize_app(target_clean):
        return True, f"Minimized {target}."
    return False, f"I couldn't find an open window for {target} to minimize."


def restore_target(target: str = "") -> Tuple[bool, str]:
    """Restore target application from minimized state."""
    target_clean = target.strip().lower()
    if not target_clean or target_clean in ("window", "this window", "current window", "the window", "active window"):
        target_clean = "window"

    if win32_windows.restore_app(target_clean):
        return True, f"Restored {target}."
    return False, f"I couldn't find an open window for {target} to restore."


def close_target(target: str = "") -> Tuple[bool, str]:
    """Close target application or the active foreground window."""
    target_clean = target.strip().lower()
    if not target_clean or target_clean in ("window", "this window", "current window", "the window", "active window"):
        try:
            import win32gui
            hwnd = win32gui.GetForegroundWindow()
            if hwnd and win32_windows.close_window(hwnd):
                return True, "Closed the active window."
        except Exception:
            pass
        return False, "I couldn't close the current window."

    if win32_windows.close_app(target_clean):
        return True, f"Closed {target}."
    return False, f"I couldn't find an open window for {target} to close."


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
    if win32_windows.snap_window(win.hwnd, side=side_clean):
        app_name = ui_policy.app_label(win)
        return True, f"Snapped {app_name} to the {side_clean}."
    return False, f"I couldn't snap {target}."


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
                subprocess.Popen([code_bin, "-g", arg], shell=True)
                time.sleep(0.3)
                focus_target("code")
                return True, f"Opened {os.path.basename(full_path)} at line {line} in VS Code."
        except Exception:
            pass

    # Fallback to notepad
    try:
        import subprocess
        subprocess.Popen(["notepad.exe", full_path])
        time.sleep(0.3)
        focus_target("notepad")
        return True, f"Opened {os.path.basename(full_path)} in Notepad."
    except Exception as exc:
        return False, f"Could not open file: {str(exc)}"


# ── Desktop Browser Controls (Chrome, Edge, Brave) ──────────────────────────


def _resolve_browser_window(browser_app: str = "chrome") -> Optional[WindowInfo]:
    """Locate the best matching desktop browser window."""
    b_clean = browser_app.strip().lower()
    wins = win32_windows.find_windows(b_clean)
    if wins:
        return wins[0]

    for alias in BROWSER_ALIASES:
        wins = win32_windows.find_windows(alias)
        if wins:
            return wins[0]
    return None


def switch_browser_tab(tab_query: str, browser_app: str = "chrome") -> Tuple[bool, str]:
    """Finds a matching tab in the browser and switches directly to it."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."

    # Bring browser to front first
    win32_windows.focus_window(win.hwnd)
    time.sleep(0.1)

    query_clean = tab_query.strip().lower()
    if not query_clean:
        return False, "Which tab would you like to switch to?"

    # Attempt UI Automation selection on TabItem controls
    selected = False
    if ui_automation.available():
        try:
            import uiautomation as uia

            root = uia.ControlFromHandle(win.hwnd)
            if root:
                for ctrl, depth in uia.WalkControl(root, maxDepth=10):
                    c_type = (ctrl.ControlTypeName or "").removesuffix("Control")
                    if c_type == "TabItem":
                        name = (ctrl.Name or "").strip()
                        if query_clean in name.lower():
                            sel_pattern = ctrl.GetPattern(uia.PatternId.SelectionItemPattern)
                            if sel_pattern:
                                sel_pattern.Select()
                                selected = True
                                break
                            else:
                                ctrl.Click()
                                selected = True
                                break
        except Exception as exc:
            debug_log.log("browser_ctrl", action="tab_select_uia_failed", error=type(exc).__name__)

    if selected:
        return True, f"Switched to '{tab_query}' tab."

    # Fallback: Chrome/Edge Tab Search popup (Ctrl+Shift+A)
    try:
        from nikki.interaction.system_control import pyautogui
        pyautogui.hotkey("ctrl", "shift", "a")
        time.sleep(0.15)
        pyautogui.write(query_clean, interval=0.01)
        time.sleep(0.1)
        pyautogui.press("enter")
        return True, f"Searched and switched to '{tab_query}' tab."
    except Exception:
        return False, f"I couldn't find a tab matching '{tab_query}' in your browser."


def new_browser_tab(url: str = "", browser_app: str = "chrome") -> Tuple[bool, str]:
    """Open a new tab in the user's browser, optionally navigating to a URL."""
    win = _resolve_browser_window(browser_app)
    if win:
        win32_windows.focus_window(win.hwnd)
        time.sleep(0.1)
    else:
        # Launch browser if not open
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
    except Exception:
        return False, "I couldn't open a new browser tab."


def close_browser_tab(browser_app: str = "chrome") -> Tuple[bool, str]:
    """Close the current tab in the browser (Ctrl+W)."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."

    win32_windows.focus_window(win.hwnd)
    time.sleep(0.1)
    try:
        from nikki.interaction.system_control import pyautogui
        pyautogui.hotkey("ctrl", "w")
        return True, "Closed the browser tab."
    except Exception:
        return False, "I couldn't close the browser tab."


def refresh_browser(browser_app: str = "chrome") -> Tuple[bool, str]:
    """Reload / refresh current page in the browser (Ctrl+R)."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."

    win32_windows.focus_window(win.hwnd)
    time.sleep(0.1)
    try:
        from nikki.interaction.system_control import pyautogui
        pyautogui.hotkey("ctrl", "r")
        return True, "Refreshed the page."
    except Exception:
        return False, "I couldn't refresh the browser page."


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

    win32_windows.focus_window(win.hwnd)
    time.sleep(0.1)
    try:
        from nikki.interaction.system_control import pyautogui
        pyautogui.hotkey("ctrl", "l")
        time.sleep(0.1)
        pyautogui.write(clean_url, interval=0.01)
        pyautogui.press("enter")
        return True, f"Navigating to {clean_url}."
    except Exception:
        return False, f"I couldn't navigate to {clean_url}."


def reopen_browser_tab(browser_app: str = "chrome") -> Tuple[bool, str]:
    """Reopen the last closed tab in the browser (Ctrl+Shift+T)."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."

    win32_windows.focus_window(win.hwnd)
    time.sleep(0.1)
    try:
        from nikki.interaction.system_control import pyautogui
        pyautogui.hotkey("ctrl", "shift", "t")
        return True, "Reopened the closed tab."
    except Exception:
        return False, "I couldn't reopen the closed tab."


def zoom_browser(direction: str = "in", browser_app: str = "chrome") -> Tuple[bool, str]:
    """Zoom in, zoom out, or reset zoom in the browser."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."

    win32_windows.focus_window(win.hwnd)
    time.sleep(0.1)
    try:
        from nikki.interaction.system_control import pyautogui
        d = direction.lower()
        if d in ("in", "larger", "plus"):
            pyautogui.hotkey("ctrl", "+")
            return True, "Zoomed in."
        elif d in ("out", "smaller", "minus"):
            pyautogui.hotkey("ctrl", "-")
            return True, "Zoomed out."
        else:
            pyautogui.hotkey("ctrl", "0")
            return True, "Reset zoom."
    except Exception:
        return False, "I couldn't adjust browser zoom."


def list_browser_tabs(browser_app: str = "chrome") -> Tuple[bool, List[str], str]:
    """List open tabs in the browser using UI Automation."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, [], "I couldn't find an open browser window."

    tab_names: List[str] = []
    if ui_automation.available():
        try:
            import uiautomation as uia

            root = uia.ControlFromHandle(win.hwnd)
            if root:
                for ctrl, depth in uia.WalkControl(root, maxDepth=10):
                    c_type = (ctrl.ControlTypeName or "").removesuffix("Control")
                    if c_type == "TabItem":
                        name = (ctrl.Name or "").strip()
                        clean_name = name.removesuffix(" Tab").removesuffix(" tab").strip()
                        if clean_name and clean_name not in tab_names:
                            tab_names.append(clean_name)
        except Exception as exc:
            debug_log.log("browser_ctrl", action="list_tabs_uia_failed", error=type(exc).__name__)

    if not tab_names:
        title = win.title
        for b_name in (" - Google Chrome", " and 1 more page - Google Chrome", " - Personal - Microsoft​ Edge", " - Microsoft​ Edge", " - Brave"):
            title = title.replace(b_name, "")
        clean_title = title.strip()
        tab_names = [clean_title] if clean_title else ["Active Tab"]

    count = len(tab_names)
    if count == 1:
        speech = f"You have 1 open tab: {tab_names[0]}."
    elif count <= 4:
        preview = ", ".join(tab_names[:-1]) + f", and {tab_names[-1]}"
        speech = f"You have {count} open tabs: {preview}."
    else:
        preview = ", ".join(tab_names[:3])
        speech = f"You have {count} open tabs, including {preview}."
    return True, tab_names, speech


def next_browser_tab(browser_app: str = "chrome") -> Tuple[bool, str]:
    """Switch to the next tab in the browser (Ctrl+Tab)."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."
    win32_windows.focus_window(win.hwnd)
    time.sleep(0.1)
    try:
        from nikki.interaction.system_control import pyautogui
        pyautogui.hotkey("ctrl", "tab")
        return True, "Switched to next tab."
    except Exception:
        return False, "I couldn't switch to the next tab."


def previous_browser_tab(browser_app: str = "chrome") -> Tuple[bool, str]:
    """Switch to the previous tab in the browser (Ctrl+Shift+Tab)."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."
    win32_windows.focus_window(win.hwnd)
    time.sleep(0.1)
    try:
        from nikki.interaction.system_control import pyautogui
        pyautogui.hotkey("ctrl", "shift", "tab")
        return True, "Switched to previous tab."
    except Exception:
        return False, "I couldn't switch to the previous tab."


def browser_go_back(browser_app: str = "chrome") -> Tuple[bool, str]:
    """Navigate back in browser history (Alt+Left)."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."
    win32_windows.focus_window(win.hwnd)
    time.sleep(0.1)
    try:
        from nikki.interaction.system_control import pyautogui
        pyautogui.hotkey("alt", "left")
        return True, "Navigated back."
    except Exception:
        return False, "I couldn't navigate back."


def browser_go_forward(browser_app: str = "chrome") -> Tuple[bool, str]:
    """Navigate forward in browser history (Alt+Right)."""
    win = _resolve_browser_window(browser_app)
    if not win:
        return False, "I couldn't find an open browser window."
    win32_windows.focus_window(win.hwnd)
    time.sleep(0.1)
    try:
        from nikki.interaction.system_control import pyautogui
        pyautogui.hotkey("alt", "right")
        return True, "Navigated forward."
    except Exception:
        return False, "I couldn't navigate forward."
