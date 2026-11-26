"""OS-level utility commands: clock, battery, screen lock, screenshot, volume,
media keys. Deliberately does NOT include shutdown/restart/sign-out -- those
are destructive and a single speech-recognition misfire ("shut down" heard
instead of something else) would be a bad time to discover that gap. Lock
screen is the one "safety" action included, since it's fully reversible with
your password/PIN and has no data-loss risk.
"""
from __future__ import annotations

import ctypes
import os
import socket
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psutil


class _LazyPyAutoGUI:
    """Proxy that defers importing pyautogui + pyscreeze until first used.
    Avoids ~385 ms dependency import on the main thread during startup."""

    def __init__(self) -> None:
        self.__dict__["_real"] = None
        self.__dict__["_pending"] = {}

    def _load(self):
        real = self.__dict__["_real"]
        if real is None:
            import pyautogui as real_pag
            self.__dict__["_real"] = real_pag
            for k, v in self.__dict__["_pending"].items():
                setattr(real_pag, k, v)
            return real_pag
        return real

    def size(self) -> tuple[int, int]:
        try:
            import ctypes
            w = ctypes.windll.user32.GetSystemMetrics(0)
            h = ctypes.windll.user32.GetSystemMetrics(1)
            if w > 0 and h > 0:
                return (w, h)
        except Exception:
            pass
        return getattr(self._load(), "size")()

    def __getattr__(self, name: str):
        return getattr(self._load(), name)

    def __setattr__(self, name: str, value: Any):
        if self.__dict__["_real"] is None:
            self.__dict__["_pending"][name] = value
        else:
            setattr(self.__dict__["_real"], name, value)


pyautogui: Any = _LazyPyAutoGUI()
import pyperclip

from nikki.interaction import tts


def say_current_time() -> None:
    tts.say(f"It's {datetime.now().strftime('%I:%M %p')}.")


def say_current_date() -> None:
    tts.say(f"Today is {datetime.now().strftime('%A, %B %d, %Y')}.")


def say_battery_status() -> None:
    battery = psutil.sensors_battery()
    if battery is None:
        tts.say("I can't read a battery on this machine -- probably a desktop.")
        return
    state = "plugged in and charging" if battery.power_plugged else "on battery"
    tts.say(f"Battery is at {int(battery.percent)} percent, {state}.")


def say_system_status() -> None:
    """CPU + memory load -- the "desktop awareness" the original project
    vision called for (mouse/keyboard/CPU/battery/...) but never actually
    read CPU/memory at all until now; battery already had its own command,
    this is the other half. cpu_percent(interval=...) blocks briefly to get
    a real (non-zero-on-first-call) reading -- fine for a voice command
    that already waits on TTS/mic round-trips of similar length."""
    cpu = psutil.cpu_percent(interval=0.3)
    mem = psutil.virtual_memory().percent
    tts.say(f"CPU is at {cpu:.0f} percent, memory at {mem:.0f} percent.")


def say_disk_status() -> None:
    """Report free vs total space for every physical disk partition.
    Skips unreadable partitions (e.g. empty optical drives) gracefully."""
    parts = []
    for partition in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(partition.mountpoint)
        except PermissionError:
            continue
        free_gb = usage.free / (1024 ** 3)
        total_gb = usage.total / (1024 ** 3)
        used_pct = usage.percent
        drive = partition.device.rstrip(":\\/") or partition.mountpoint
        parts.append(f"{drive}: {free_gb:.0f} GB free of {total_gb:.0f} GB ({used_pct:.0f}% used)")
    if not parts:
        tts.say("I couldn't read any disk information.")
        return
    tts.say("Disk status: " + "; ".join(parts) + ".")


def say_network_status() -> None:
    """Check internet connectivity with a fast socket connect to 8.8.8.8
    (Google DNS) -- no ICMP permission needed -- and report latency."""
    host, port, timeout = "8.8.8.8", 53, 3
    try:
        start = time.perf_counter()
        with socket.create_connection((host, port), timeout=timeout):
            latency_ms = (time.perf_counter() - start) * 1000
        tts.say(f"You're online. Network latency is about {latency_ms:.0f} milliseconds.")
    except OSError:
        tts.say("I can't reach the internet right now. You may be offline or on a restricted network.")


def say_top_processes() -> None:
    """Report the top 5 processes by CPU usage. cpu_percent(interval=0)
    on a fresh Process object returns 0.0 the first call, so we warm the
    counters with a short sleep rather than doing two full 1s polls."""
    procs = []
    for proc in psutil.process_iter(["pid", "name", "cpu_percent"]):
        try:
            proc.cpu_percent(interval=None)   # seed the counter
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    time.sleep(0.5)  # let the kernel accumulate a real delta
    for proc in psutil.process_iter(["pid", "name", "cpu_percent"]):
        try:
            cpu = proc.cpu_percent(interval=None)
            name = proc.info["name"] or "unknown"
            procs.append((cpu, name))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    procs.sort(reverse=True)
    top = procs[:5]
    if not top:
        tts.say("I couldn't read process information.")
        return
    items = ", ".join(f"{name} at {cpu:.0f} percent" for cpu, name in top)
    tts.say(f"Top processes by CPU: {items}.")


def say_uptime(state=None) -> None:
    """Report how long the system has been running since the screen was last unlocked."""
    from nikki.companion import session_watch

    unlocked_ts = session_watch.get_last_unlocked_time(fallback_fn=lambda: psutil.boot_time())
    elapsed = timedelta(seconds=int(max(0.0, time.time() - unlocked_ts)))
    hours, remainder = divmod(int(elapsed.total_seconds()), 3600)
    minutes = remainder // 60
    if hours > 0:
        if minutes > 0:
            uptime_str = f"{hours} hour{'s' if hours != 1 else ''} and {minutes} minute{'s' if minutes != 1 else ''}"
        else:
            uptime_str = f"{hours} hour{'s' if hours != 1 else ''}"
    elif minutes > 0:
        uptime_str = f"{minutes} minute{'s' if minutes != 1 else ''}"
    else:
        uptime_str = "less than a minute"
    tts.say(f"Your laptop has been running for {uptime_str} since last unlock.")


def say_full_status() -> None:
    """A single comprehensive system report covering CPU, RAM, disk, and
    network in one spoken pass -- the JARVIS-style 'full system report'."""
    cpu = psutil.cpu_percent(interval=0.3)
    mem = psutil.virtual_memory()
    battery = psutil.sensors_battery()

    lines = [f"System report. CPU at {cpu:.0f} percent, RAM at {mem.percent:.0f} percent ({mem.available // (1024**3)} GB free)."]

    # Disk: summarise all drives in one sentence
    disk_parts = []
    for partition in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(partition.mountpoint)
            drive = partition.device.rstrip(":\\/") or partition.mountpoint
            disk_parts.append(f"{drive}: {usage.free // (1024**3)} GB free")
        except PermissionError:
            pass
    if disk_parts:
        lines.append("Disk: " + ", ".join(disk_parts) + ".")

    # Battery
    if battery is not None:
        batt_state = "charging" if battery.power_plugged else "on battery"
        lines.append(f"Battery at {int(battery.percent)} percent, {batt_state}.")

    # Network
    try:
        start = time.perf_counter()
        with socket.create_connection(("8.8.8.8", 53), timeout=2):
            latency_ms = (time.perf_counter() - start) * 1000
        lines.append(f"Network online, latency {latency_ms:.0f} ms.")
    except OSError:
        lines.append("Network: offline or restricted.")

    tts.say(" ".join(lines))


def lock_screen() -> None:
    if os.name != "nt":
        tts.say("Screen locking isn't supported on this system.")
        return
    tts.say("Locking the screen.")
    ctypes.windll.user32.LockWorkStation()


def take_screenshot() -> None:
    pictures_dir = Path.home() / "Pictures" / "Nikki Screenshots"
    pictures_dir.mkdir(parents=True, exist_ok=True)
    path = pictures_dir / f"screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
    try:
        pyautogui.screenshot(str(path))
    except Exception:
        # A screen-capture failure (no display access, a locked session,
        # etc.) used to raise past this function -- ui.py's job loop would
        # swallow it silently and the user would just never hear anything.
        tts.say("Sorry, I couldn't take a screenshot just now.")
        return
    tts.say("Screenshot saved.")


def volume_up() -> None:
    for _ in range(5):
        pyautogui.press("volumeup")
    tts.say("Volume up.")


def volume_down() -> None:
    for _ in range(5):
        pyautogui.press("volumedown")
    tts.say("Volume down.")


def volume_mute_toggle() -> None:
    pyautogui.press("volumemute")
    tts.say("Toggled volume mute.")


def media_next() -> None:
    pyautogui.press("nexttrack")
    tts.say("Next track.")


def media_previous() -> None:
    pyautogui.press("prevtrack")
    tts.say("Previous track.")


def read_clipboard() -> None:
    try:
        text = (pyperclip.paste() or "").strip()
    except pyperclip.PyperclipException:
        # No clipboard mechanism available (rare, but real on some minimal
        # Linux setups pyperclip also has to support) -- used to raise
        # past this function with no spoken feedback at all.
        tts.say("Sorry, I can't access the clipboard on this system.")
        return
    if not text:
        tts.say("Your clipboard is empty.")
    elif len(text) > 300:
        tts.say(f"Your clipboard has {len(text)} characters -- starts with: {text[:300]}...")
    else:
        tts.say(f"Your clipboard has: {text}")


def copy_to_clipboard(text: str) -> None:
    text = text.strip()
    if not text:
        tts.say("There's nothing to copy.")
        return
    try:
        pyperclip.copy(text)
    except pyperclip.PyperclipException:
        tts.say("Sorry, I can't access the clipboard on this system.")
        return
    tts.say("Copied.")


def save_file(target_app: str = "") -> bool:
    """Save active document or targeted app's file via Ctrl+S."""
    import time
    from nikki.perception import win32_windows

    if target_app:
        win32_windows.focus_app(target_app)
        time.sleep(0.15)
    try:
        pyautogui.hotkey("ctrl", "s")
        label = f" in {target_app}" if target_app else ""
        tts.say(f"Saved the file{label}.")
        return True
    except Exception:
        tts.say("I couldn't trigger save.")
        return False


def scroll_screen(direction: str = "down", amount: int = 5) -> bool:
    """Scroll down or up in the active window."""
    try:
        clicks = -amount if direction.lower() in ("down", "d", "bottom") else amount
        pyautogui.scroll(clicks * 120)
        return True
    except Exception:
        return False


def send_keys_to_target(target_app: str, text: str, press_enter: bool = True) -> bool:
    """Focus target app (e.g. terminal) and type text, optionally pressing enter."""
    import time
    from nikki.perception import win32_windows

    if target_app:
        win32_windows.focus_app(target_app)
        time.sleep(0.15)
    try:
        pyautogui.write(text, interval=0.01)
        if press_enter:
            time.sleep(0.05)
            pyautogui.press("enter")
        return True
    except Exception:
        return False


def send_hotkey(target_app: str, keys: list[str]) -> bool:
    """Focus target app and trigger a key combination (e.g. ['ctrl', 'c'])."""
    import time
    from nikki.perception import win32_windows

    if target_app:
        win32_windows.focus_app(target_app)
        time.sleep(0.15)
    try:
        pyautogui.hotkey(*keys)
        return True
    except Exception:
        return False
