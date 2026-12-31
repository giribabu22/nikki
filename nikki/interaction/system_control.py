"""OS-level utility commands: clock, battery, screen lock, screenshot, webcam
photo, screen recording, volume, media keys. Deliberately does NOT include
shutdown/restart/sign-out -- those are destructive and a single
speech-recognition misfire ("shut down" heard instead of something else) would
be a bad time to discover that gap. Lock screen is the one "safety" action
included, since it's fully reversible with your password/PIN and has no
data-loss risk.
"""
from __future__ import annotations

import ctypes
import os
import shutil
import socket
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psutil


_FALLBACK_SIZE = (1920, 1080)
_MISSING = object()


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
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.system_control:54", _nikki_exc)
        try:
            return getattr(self._load(), "size")()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.system_control:58", _nikki_exc)
            return _FALLBACK_SIZE

    def __getattr__(self, name: str):
        return getattr(self._load(), name)

    def __setattr__(self, name: str, value: Any):
        if self.__dict__["_real"] is None:
            self.__dict__["_pending"][name] = value
            return
        real = self.__dict__["_real"]
        originals = self.__dict__.setdefault("_originals", {})
        if name not in originals:
            originals[name] = getattr(real, name, _MISSING)
        setattr(real, name, value)

    def __delattr__(self, name: str):
        if self.__dict__["_real"] is None and name in self.__dict__["_pending"]:
            del self.__dict__["_pending"][name]
            return
        real = self._load()
        original = self.__dict__.setdefault("_originals", {}).pop(name, _MISSING)
        if original is _MISSING:
            delattr(real, name)
        else:
            setattr(real, name, original)


pyautogui: Any = _LazyPyAutoGUI()
import pyperclip

from nikki.core import debug_log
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
            proc.cpu_percent(interval=None)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    time.sleep(0.5)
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

    if battery is not None:
        batt_state = "charging" if battery.power_plugged else "on battery"
        lines.append(f"Battery at {int(battery.percent)} percent, {batt_state}.")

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


def take_screenshot() -> bool:
    pictures_dir = Path.home() / "Pictures" / "Nikki Screenshots"
    pictures_dir.mkdir(parents=True, exist_ok=True)
    driver = _native_driver()
    if driver is not None and callable(getattr(driver, "screenshot", None)):
        try:
            res = driver.screenshot("", mode="full_png_file", out_dir=str(pictures_dir), max_edge=4096)
            if isinstance(res, dict) and res.get("path"):
                tts.say("Screenshot saved.")
                return True
        except Exception as exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.system_control:take_screenshot", exc)
            tts.say("Sorry, I couldn't take a screenshot of that window right now.")
            return False
        tts.say("Sorry, I couldn't take a screenshot just now.")
        return False
    path = pictures_dir / f"screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
    try:
        pyautogui.screenshot(str(path))
    except Exception:
        tts.say("Sorry, I couldn't take a screenshot just now.")
        return False
    tts.say("Screenshot saved.")
    return True


def take_photo() -> Path | None:
    """Capture a single webcam frame and save it under Pictures/Nikki."""
    try:
        import cv2
    except ImportError:
        tts.say("Sorry, I can't take a photo because OpenCV isn't available.")
        return None

    from nikki.perception import camera as _camera

    with _camera.camera_turn(timeout=3.0):
        cap = None
        try:
            if os.name == "nt" and hasattr(cv2, "CAP_DSHOW"):
                cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
                if not cap or not cap.isOpened():
                    if cap is not None:
                        cap.release()
                    cap = cv2.VideoCapture(0)
            else:
                cap = cv2.VideoCapture(0)
            if not cap or not cap.isOpened():
                tts.say("Sorry, I couldn't find a webcam to take a photo.")
                return None
            ok, frame = cap.read()
            if not ok or frame is None:
                tts.say("Sorry, I couldn't capture a photo from the webcam.")
                return None
            pictures_dir = Path.home() / "Pictures" / "Nikki"
            pictures_dir.mkdir(parents=True, exist_ok=True)
            path = pictures_dir / f"photo_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
            if not cv2.imwrite(str(path), frame):
                tts.say("Sorry, I couldn't save the photo just now.")
                return None
        except Exception:
            tts.say("Sorry, I couldn't take a photo just now.")
            return None
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception as _nikki_exc:
                    from nikki.core.app_log import report_error as _nikki_report_error
                    _nikki_report_error("interaction.system_control:299", _nikki_exc)
    tts.say("Photo saved.")
    return path


class _ScreenRecorder:
    """Background screen recorder state for start/stop_screen_recording."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.proc: subprocess.Popen | None = None
        self.error: str | None = None


_RECORDING_LOCK = threading.Lock()
_ACTIVE_RECORDER: _ScreenRecorder | None = None


def is_screen_recording() -> bool:
    with _RECORDING_LOCK:
        return _ACTIVE_RECORDER is not None


def _grab_frame_mss(sct: Any, monitor: Any, np: Any) -> Any:
    raw = sct.grab(monitor)
    return np.asarray(raw)[:, :, :3].copy()


def _grab_frame_pil(image_grab: Any, cv2: Any, np: Any) -> Any:
    img = image_grab.grab()
    return cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)


def _open_video_writer(cv2: Any, base_path: Path, width: int, height: int, fps: float) -> tuple[Any, Path]:
    for codec, suffix in (("mp4v", ".mp4"), ("XVID", ".avi")):
        candidate = base_path.with_suffix(suffix)
        fourcc = cv2.VideoWriter_fourcc(*codec)
        writer = cv2.VideoWriter(str(candidate), fourcc, fps, (width, height))
        if writer is not None and writer.isOpened():
            return writer, candidate
        if writer is not None:
            writer.release()
    raise RuntimeError("Could not open a video writer for screen recording.")


def _record_frames_loop(recorder: _ScreenRecorder, use_mss: bool, fps: float = 10.0) -> None:
    import cv2
    import numpy as np

    sct = None
    monitor = None
    image_grab = None
    writer = None
    try:
        if use_mss:
            import mss
            sct = mss.mss()
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            first_frame = _grab_frame_mss(sct, monitor, np)
        else:
            from PIL import ImageGrab
            image_grab = ImageGrab
            first_frame = _grab_frame_pil(image_grab, cv2, np)

        height, width = first_frame.shape[:2]
        writer, final_path = _open_video_writer(cv2, recorder.path, width, height, fps)
        recorder.path = final_path
        writer.write(first_frame)

        interval = 1.0 / fps
        while not recorder.stop_event.is_set():
            t0 = time.monotonic()
            frame = _grab_frame_mss(sct, monitor, np) if use_mss else _grab_frame_pil(image_grab, cv2, np)
            writer.write(frame)
            remaining = interval - (time.monotonic() - t0)
            if recorder.stop_event.wait(max(0.0, remaining)):
                break
    except Exception as exc:
        recorder.error = str(exc) or type(exc).__name__
    finally:
        if writer is not None:
            try:
                writer.release()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.system_control:385", _nikki_exc)
        if sct is not None:
            try:
                sct.close()
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.system_control:390", _nikki_exc)


def _probe_screen_backend() -> str | None:
    """Return 'mss', 'pil', 'ffmpeg', or None if no recording backend works."""
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
        try:
            import mss  # noqa: F401
            return "mss"
        except ImportError:
            try:
                from PIL import ImageGrab  # noqa: F401
                return "pil"
            except ImportError:
                pass
    except ImportError:
        pass
    if shutil.which("ffmpeg"):
        return "ffmpeg"
    return None


def start_screen_recording() -> Path | None:
    """Start recording the screen in the background to Videos/Nikki."""
    global _ACTIVE_RECORDER
    with _RECORDING_LOCK:
        if _ACTIVE_RECORDER is not None:
            tts.say("I'm already recording your screen.")
            return None

        backend = _probe_screen_backend()
        if backend is None:
            tts.say("Sorry, screen recording isn't available on this system.")
            return None

        videos_dir = Path.home() / "Videos" / "Nikki"
        videos_dir.mkdir(parents=True, exist_ok=True)
        path = videos_dir / f"recording_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4"
        recorder = _ScreenRecorder(path)

        if backend == "ffmpeg":
            input_fmt = "gdigrab" if os.name == "nt" else "x11grab"
            input_src = "desktop" if os.name == "nt" else os.environ.get("DISPLAY", ":0.0")
            try:
                recorder.proc = subprocess.Popen(
                    ["ffmpeg", "-y", "-f", input_fmt, "-framerate", "15", "-i", input_src,
                     "-pix_fmt", "yuv420p", str(path)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                tts.say("Sorry, I couldn't start screen recording just now.")
                return None
        else:
            thread = threading.Thread(
                target=_record_frames_loop,
                args=(recorder, backend == "mss"),
                name="nikki-screen-record",
                daemon=True,
            )
            recorder.thread = thread
            thread.start()

        _ACTIVE_RECORDER = recorder

    tts.say("Screen recording started.")
    return recorder.path


def stop_screen_recording() -> Path | None:
    """Stop the active background screen recording and save the video."""
    global _ACTIVE_RECORDER
    with _RECORDING_LOCK:
        recorder = _ACTIVE_RECORDER
        _ACTIVE_RECORDER = None

    if recorder is None:
        tts.say("No screen recording is currently running.")
        return None

    recorder.stop_event.set()
    if recorder.thread is not None:
        recorder.thread.join(timeout=5.0)
    if recorder.proc is not None:
        try:
            if recorder.proc.stdin is not None:
                recorder.proc.stdin.write(b"q\n")
                recorder.proc.stdin.flush()
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("interaction.system_control:482", _nikki_exc)
        try:
            recorder.proc.wait(timeout=5.0)
        except Exception:
            try:
                recorder.proc.terminate()
                recorder.proc.wait(timeout=2.0)
            except Exception as _nikki_exc:
                from nikki.core.app_log import report_error as _nikki_report_error
                _nikki_report_error("interaction.system_control:490", _nikki_exc)

    if recorder.error:
        tts.say("Sorry, the screen recording ran into an error.")
        return None

    tts.say("Screen recording saved.")
    return recorder.path


_SYSTEM_KEYS = {
    "volumeup": "volume_up", "volumedown": "volume_down", "volumemute": "volume_mute",
    "nexttrack": "media_next", "prevtrack": "media_previous",
}


def _native_driver():
    from nikki.agent import drivers

    return drivers.get_driver() if drivers.native_selected() else None


def _native_keys(window, target_app: str, send) -> bool:
    from nikki.perception import win32_windows

    if window is None:
        found = win32_windows.find_windows(target_app) if target_app else []
        window = found[0] if found else None
        if window is None and not target_app:
            from nikki.agent.window_guard import foreground_window

            window = foreground_window()
    if window is None:
        return False
    try:
        send(str(window.title), expected_hwnd=int(window.hwnd), expected_pid=int(window.pid))
        return True
    except Exception as exc:
        debug_log.log("system_control", action="native_keys_failed", error=type(exc).__name__)
        return False


def _native_key_report(key: str, done: str, result: dict) -> str:
    if result.get("verified") is not True:
        if key.startswith("media_") and result.get("playing") is None:
            return "I don't see anything playing that I can control."
        return "I pressed the key, but I couldn't confirm it worked."
    if key == "volume_mute":
        return "Muted." if result.get("muted") else "Unmuted."
    if key.startswith("volume_") and result.get("volume") is not None:
        return f"{done.rstrip('.')}, now {result['volume']} percent."
    return done


def media_playback(want: str = "toggle") -> bool:
    """Plays or pauses with the media key, and says what the PC reports afterwards."""
    if _native_driver() is None:
        return _press_system_key("playpause", 1, "Done.")
    key = {"play": "media_play", "pause": "media_pause"}.get(want, "media_play_pause")
    try:
        result = _native_driver().system_key(key)
    except Exception as exc:
        debug_log.log("system_control", action="system_key_failed", key=key, error=type(exc).__name__)
        tts.say("Sorry, I couldn't press that key just now.")
        return False
    tts.say(_native_key_report(key, "Playing." if result.get("playing") else "Paused.", result))
    return result.get("verified") is True


def _press_system_key(key: str, presses: int, done: str) -> bool:
    driver = _native_driver()
    try:
        if driver is not None:
            result = driver.system_key(_SYSTEM_KEYS[key], presses)
            tts.say(_native_key_report(_SYSTEM_KEYS[key], done, result))
            return result.get("verified") is True
        else:
            for _ in range(presses):
                pyautogui.press(key)
    except Exception as exc:
        debug_log.log("system_control", action="system_key_failed", key=key, error=type(exc).__name__)
        tts.say("Sorry, I couldn't press that key just now.")
        return False
    tts.say(done)
    return True


def volume_up() -> bool:
    return _press_system_key("volumeup", 5, "Volume up.")


def volume_down() -> bool:
    return _press_system_key("volumedown", 5, "Volume down.")


def volume_mute_toggle() -> bool:
    return _press_system_key("volumemute", 1, "Toggled volume mute.")


def media_next() -> bool:
    return _press_system_key("nexttrack", 1, "Next track.")


def media_previous() -> bool:
    return _press_system_key("prevtrack", 1, "Previous track.")


def read_clipboard() -> None:
    driver = _native_driver()
    if driver is not None and callable(getattr(driver, "clipboard_read", None)):
        try:
            res = driver.clipboard_read() or {}
            text = str(res.get("text") or "").strip()
        except Exception:
            tts.say("Sorry, I can't access the clipboard for that window right now.")
            return
    else:
        try:
            text = (pyperclip.paste() or "").strip()
        except pyperclip.PyperclipException:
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
    driver = _native_driver()
    if driver is not None and callable(getattr(driver, "clipboard_write", None)):
        try:
            driver.clipboard_write(text)
            tts.say("Copied.")
            return
        except Exception:
            tts.say("Sorry, I can't access the clipboard on this system.")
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

    driver = _native_driver()
    if driver is not None:
        sent = _native_keys(None, target_app, lambda name, **pin: driver.hotkey(name, "ctrl+s", **pin))
        where = target_app or "the window in front"
        tts.say(f"I pressed Ctrl+S in {where}, but I can't confirm the file was saved." if sent
                else f"I couldn't press save in {where}.")
        return sent
    if target_app:
        if not win32_windows.focus_app(target_app):
            tts.say(f"I couldn't bring {target_app} to the front, so I didn't save anything.")
            return False
        time.sleep(0.15)
    try:
        pyautogui.hotkey("ctrl", "s")
        label = f" in {target_app}" if target_app else ""
        tts.say(f"Saved the file{label}.")
        return True
    except Exception:
        tts.say("I couldn't trigger save.")
        return False


def send_keys_to_target(target_app: str, text: str, press_enter: bool = True, *, expected_window=None) -> bool:
    """Focus target app (e.g. terminal) and type text, optionally pressing enter."""
    import time
    from nikki.perception import win32_windows

    driver = _native_driver()
    if driver is not None:
        return _native_keys(expected_window, target_app,
                            lambda name, **pin: driver.send_keys(name, text, press_enter=press_enter, **pin))

    def still_focused():
        from nikki.agent.window_guard import foreground_window

        active = foreground_window()
        return active and active.hwnd == expected_window.hwnd and active.pid == expected_window.pid

    if expected_window is not None:
        if not win32_windows.focus_window(expected_window.hwnd):
            return False
        time.sleep(0.15)
        if not still_focused():
            return False
    elif target_app:
        win32_windows.focus_app(target_app)
        time.sleep(0.15)
    try:
        if expected_window is None:
            pyautogui.write(text, interval=0.01)
        else:
            for char in text:
                if not still_focused():
                    return False
                pyautogui.write(char, interval=0.01, _pause=False)
        if press_enter:
            time.sleep(0.05)
            if expected_window is not None and not still_focused():
                return False
            pyautogui.press("enter")
        return True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.system_control:691", _nikki_exc)
        return False


def send_hotkey(target_app: str, keys: list[str], *, expected_window=None) -> bool:
    """Focus target app and trigger a key combination (e.g. ['ctrl', 'c'])."""
    import time
    from nikki.perception import win32_windows

    driver = _native_driver()
    if driver is not None:
        return _native_keys(expected_window, target_app, lambda name, **pin: driver.hotkey(name, list(keys), **pin))
    if expected_window is not None:
        from nikki.agent.window_guard import foreground_window

        active = foreground_window()
        if not active or (active.hwnd, active.pid) != (expected_window.hwnd, expected_window.pid):
            if not win32_windows.focus_window(expected_window.hwnd):
                return False
            time.sleep(0.1)
            active = foreground_window()
            if not active or (active.hwnd, active.pid) != (expected_window.hwnd, expected_window.pid):
                return False
    elif target_app:
        if not win32_windows.focus_app(target_app):
            return False
        time.sleep(0.15)
    try:
        pyautogui.hotkey(*keys, interval=0.04 if expected_window is not None and len(keys) > 1 else 0)
        return True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("interaction.system_control:721", _nikki_exc)
        return False
