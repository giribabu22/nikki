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
from datetime import datetime
from pathlib import Path

import psutil
import pyautogui
import pyperclip

from . import tts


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
