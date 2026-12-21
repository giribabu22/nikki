"""Observe, approve one exact intent, revalidate, dispatch once, and check its effect."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import secrets
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image

from nikki.agent import net_guard, policy_file, window_guard
from nikki.agent.approvals import ApprovalBroker, Outcome
from nikki.agent.policy import PolicyContext, classify
from nikki.agent.schemas import AgentAction
from nikki.agent.store import AgentStore
from nikki.perception import win32_windows

from .driver import DriverError, StaleReference, bind_tab, read_view, select_window, single, window_key
from .plan import Step, valid_name

SECRET = re.compile(r"\b(password|passcode|otp|cvv|pin|security code|credit card)\b", re.I)


def until(read, matches, seconds=4):
    """Retry observations, never repeat a potentially committed input."""
    deadline = time.monotonic() + seconds
    while True:
        value = read()
        if matches(value):
            return value
        if time.monotonic() >= deadline:
            raise DriverError("Could not verify the result. Input will not be repeated.")
        time.sleep(0.25)


def fingerprint(view, pixels=False):
    # CUA rotates refs and snapshot IDs on every read.
    stable = [
        (
            e["label"],
            e.get("role"),
            e["value"],
            e.get("frame"),
            e.get("enabled"),
            e.get("href"),
            e.get("selected"),
            e.get("focused"),
            e["secret"],
        )
        for e in view.elements
    ]
    payload = [view.window, view.hwnd, stable, view.raw.get("window_bounds"), view.screenshot_b64 if pixels else ""]
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def guard(win):
    info = win32_windows.window_info(int(win["window_id"]))
    if not info or info.pid != int(win["pid"]) or info.pid == os.getpid() or not info.process:
        raise DriverError("Window identity unavailable or changed.")
    if window_guard.classify_window(info).sensitive:
        raise DriverError("Protected or sensitive window.")
    return info


def note_title(title, path):
    document = title.lstrip("* ").removesuffix(" - Notepad").strip().casefold()
    return document in {path.name.casefold(), path.stem.casefold()}


def note_matches(win, path, expected):
    """Read the single visible Notepad editor. Hidden tabs are never read."""
    import ctypes

    import win32gui

    info = guard(win)
    if info.process.lower() != "notepad.exe" or not note_title(info.title, path):
        return False
    editors = []

    def collect(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd).lower() in ("richeditd2dpt", "edit"):
            editors.append(hwnd)

    win32gui.EnumChildWindows(info.hwnd, collect, None)
    if len(editors) != 1:
        return False
    text = ctypes.create_unicode_buffer(8192)
    # WM_GETTEXT with a bounded wait if Notepad hangs.
    ok = ctypes.windll.user32.SendMessageTimeoutW(editors[0], 13, len(text), text, 2, 750, None)
    return bool(ok and text.value == expected and note_title(guard(win).title, path))


def image_size(view):
    if not view.screenshot_b64:
        raise DriverError("No screenshot for this action.")
    with Image.open(io.BytesIO(base64.b64decode(view.screenshot_b64))) as image:
        return image.size


class Session:
    def __init__(self, driver, confirm, policy=None):
        self.driver = driver
        self.confirm = confirm
        self.policy = policy if policy is not None else policy_file.load()
        self.tmp = tempfile.TemporaryDirectory(prefix="nikki-cua-approvals-")
        self.store = AgentStore(Path(self.tmp.name) / "poc.db", key=secrets.token_bytes(32))
        self.broker = ApprovalBroker(self.store)
        self.task = self.store.create_task("Standalone CUA", "desktop")
        self.target = None
        self.web = False
        self.folder = None
        self.note = None
        self.view = None
        self.approval_time = 0.0

    def close(self):
        self.store.close()
        self.tmp.cleanup()

    def approve(self, tool, args, element=None, adapter="windows"):
        url = self.view.window if self.web and self.view else ""
        action = AgentAction(adapter, tool, args)
        decision = classify(action, element, PolicyContext(url), self.policy)
        if not decision.allowed:
            raise DriverError(decision.reason)
        origin = net_guard.origin(url)
        req = self.broker.request(self.task, action, origin, element, tool)
        start = time.perf_counter()
        # ASCII JSON escapes terminal controls in untrusted window titles and labels.
        answer = self.confirm(json.dumps({"action": tool, "args": args, "site": url}, ensure_ascii=True))
        self.approval_time += time.perf_counter() - start
        decided = self.broker.decide(req.approval_id, answer is True, "console")
        if answer is not True:
            raise DriverError(f"{tool} declined. Each approval needs its own yes.")
        if not decided:
            raise DriverError("Approval expired. Check the current state before starting again.")
        if self.broker.consume(req.approval_id, action, origin, element) != Outcome.APPROVED:
            raise DriverError("Approval is no longer valid.")

    def windows(self, pid=None):
        rows = self.driver.call("list_windows", **({"pid": pid} if pid else {})).get("windows")
        if not isinstance(rows, list):
            raise DriverError("CUA returned no window list. Run --check to verify the SDK.")
        return rows

    def observe(self):
        if self.target and not self.web:
            info = guard(self.target)
            self.target["title"] = info.title
            if self.note and (info.process.lower() != "notepad.exe" or not note_title(info.title, self.note)):
                raise DriverError("The scratch note is no longer selected.")
        view = read_view(self.driver, self.target, self.web)
        if self.web and view.window and view.window != "about:blank":
            if not net_guard.check(view.window)[0] or self.policy.blocks(view.window):
                raise DriverError("Browser reached a restricted destination.")
        self.view = view
        return view

    def select(self, win):
        guard(win)
        self.target, self.web, self.view, self.note = win, False, None, None

    def scratch(self, name, folder=False):
        valid_name(name)
        if not folder and not name.lower().endswith(".txt"):
            raise DriverError("Only new text files are supported.")
        if not self.folder:
            self.folder = Path(tempfile.gettempdir()) / ("nikki-cua-" + secrets.token_hex(8))
        path = self.folder / name
        # Additional local policy for the two exclusive-create operations.
        start = time.perf_counter()
        approved = self.confirm(json.dumps({"create new folder" if folder else "create empty file": str(path)}))
        self.approval_time += time.perf_counter() - start
        if approved is not True:
            raise DriverError("Creation declined.")
        self.folder.mkdir(exist_ok=True)
        if self.folder.resolve() != self.folder.absolute():
            raise DriverError("Unexpected scratch directory redirect.")
        if folder:
            path.mkdir()
        else:
            path.touch(exist_ok=False)
        return path

    def launch(self, app, note=None):
        params = {"name": app}
        if note:
            params["additional_arguments"] = [str(note)]
        self.approve("app_open", {"app": app, **params})
        if note and any(note_title(w["title"], note) for w in self.windows()):
            raise DriverError("A window already has this file name. Choose a unique scratch name.")
        result = self.driver.call("launch_app", **params)
        pid = result.get("pid")
        if not str(pid).isdigit() or int(pid) <= 0:
            raise DriverError(f"CUA returned no process ID for {app}. Use list windows to check whether it opened.")
        pid = int(pid)

        def candidates():
            if note:
                # Windows 11 can forward a .txt launch to an existing Notepad process.
                return [
                    w
                    for w in self.windows()
                    if note_title(w["title"], note) and guard(w).process.lower() == "notepad.exe"
                ]
            return [w for w in self.windows(pid) if str(w.get("pid")) == str(pid)]

        try:
            windows = until(candidates, bool, 8)
        except DriverError as exc:
            raise DriverError(
                f"Could not locate {app} under PID {pid}. Use list windows to check its title. {exc}"
            ) from exc
        self.select(single(windows, "launched window"))
        self.note = note
        return self.observe()

    def manage(self, verb):
        import win32gui

        win = self.target
        info = guard(win)
        key = window_key(win)
        self.approve("window_manage", {"app": info.title, "action": verb, **key})
        if guard(win).title != info.title:
            raise DriverError("Window changed while waiting.")
        if verb == "focus":
            self.driver.call("bring_to_front", **key)
            until(win32gui.GetForegroundWindow, lambda hwnd: hwnd == info.hwnd)
        else:
            # Cua has no Windows minimize/restore API. Address only the approved HWND.
            win32gui.ShowWindow(info.hwnd, {"minimize": 6, "maximize": 3, "restore": 9}[verb])
            until(
                lambda: win32_windows.window_geometry(info.hwnd),
                lambda g: g and g.minimized == (verb == "minimize") and g.maximized == (verb == "maximize"),
            )
        return None if verb == "minimize" else self.observe()

    def browse(self, url):
        if self.policy.blocks(url) or not net_guard.check(url)[0] or not net_guard.check_dns(url)[0]:
            raise DriverError("Blocked URL.")
        if not self.web:
            params = {"allow_launch": True, "profile": {"mode": "isolated_new"}}
            self.approve("app_open", {"app": "Chrome", "purpose": "isolated Chrome or Edge", **params})
            prepared = self.driver.call("browser_prepare", **params)
            pid = int(prepared["prepared_pid"])
            win = single(until(lambda: self.windows(pid), bool, 8), "isolated browser window")
            if int(win["pid"]) != pid:
                raise DriverError("Unexpected browser process.")
            self.target = bind_tab(self.driver.call("get_browser_state", **window_key(win)))
            self.web, self.note, self.view = True, None, None
        current_url = self.view.window if self.view else None
        self.approve("browser_open", {"url": url, **self.target}, adapter="browser")
        if current_url and self.observe().window != current_url:
            raise DriverError("The tab navigated during approval.")
        self.driver.call("browser_navigate", **self.target, url=url)
        return until(self.observe, lambda v: v.window.rstrip("/") == url.rstrip("/"), 8)

    def control(self, step, view):
        label = step.args[0]
        element = single(
            [
                e
                for e in view.elements
                if e["label"].casefold() == label.casefold()
                and e.get("enabled") is not False
                and (self.web or e.get("element_token"))
            ],
            "enabled control",
        )
        if element["secret"] or SECRET.search(label):
            raise DriverError("Sensitive field. Take over manually.")
        if self.web:
            action = "type" if step.verb == "fill" else "click"
            if action not in element.get("actions", []) or not element.get("ref"):
                raise DriverError("No usable browser reference.")
            return {"ref": element["ref"]}, element
        token = element.get("element_token")
        if not token:
            raise DriverError("Missing window element token.")
        return {"element_token": token}, element

    def interact(self, step, retry=True):
        verb, args = step.verb, step.args
        if not self.target:
            raise DriverError("First open, focus or inspect a specific window.")
        before = self.observe()
        named = verb in ("fill", "click", "double click", "right click") and isinstance(args[0], str)
        coords = not named and verb not in ("type", "press", "save")
        key = self.target if self.web else window_key(self.target)
        payload = {}
        element = None
        if named:
            payload, element = self.control(step, before)
        if self.web:
            if not named or verb not in ("fill", "click") or not urlsplit(before.window).hostname:
                raise DriverError("Use a named click or fill on a bound web page.")
            tool, policy = ("browser_type", "browser_fill") if verb == "fill" else ("browser_click", "browser_click")
            if verb == "fill":
                payload.update(text=args[1], replace=True)
            meta = {**key, **payload, "label": args[0], "href": element.get("href")}
            self.approve(policy, {**meta, "state": fingerprint(before)}, element, "browser")
        else:
            info = guard(self.target)
            meta = {"window": info.title, **key}
            if any(e["secret"] for e in before.elements):
                raise DriverError("Window contains a sensitive field.")
            if verb in ("type", "fill"):
                tool, policy = "type_text", "app_send_keys"
                payload.update(text=args[-1], literal=True)
                if named:
                    meta.update(control=args[0], replace=True)
            elif verb in ("press", "save"):
                keys = ["ctrl", "s"] if verb == "save" else list(args)
                tool, policy = ("hotkey" if len(keys) > 1 else "press_key"), "app_hotkey"
                payload = {"keys": keys} if len(keys) > 1 else {"key": keys[0]}
                meta.update(keys=keys)
            elif named:
                tool, policy = verb.replace(" ", "_"), "app_click"
                meta["control"] = args[0]
            else:
                width, height = image_size(before)
                if any(not 0 <= n < (width if i % 2 == 0 else height) for i, n in enumerate(args)):
                    raise DriverError("Point outside the observed window.")
                payload = {"x": args[0], "y": args[1]}
                if verb == "drag":
                    tool, policy = "drag", "mouse_drag"
                    payload = dict(zip(("from_x", "from_y", "to_x", "to_y"), args))
                    meta.update(zip(("x1", "y1", "x2", "y2"), args))
                elif verb.startswith("scroll"):
                    tool, policy = "scroll", "mouse_scroll"
                    payload.update(direction=verb.split()[1], amount=3, by="line")
                    meta["delta"] = 3 if "up" in verb else -3
                elif verb == "move to":
                    tool, policy = "move_cursor", "mouse_move"
                    bounds = before.raw.get("window_bounds") or self.target["bounds"]
                    payload.update(
                        x=int(bounds["x"] + args[0] * bounds["width"] / width),
                        y=int(bounds["y"] + args[1] * bounds["height"] / height),
                        scope="desktop",
                    )
                else:
                    tool = verb.replace(" ", "_")
                    policy = "mouse_" + tool
            if self.note and verb in ("type", "save"):
                # Windows 11 Notepad can ignore background WM_CHAR and shortcuts.
                payload["delivery_mode"] = "foreground"
                if verb == "type":
                    payload["delay_ms"] = 65
            meta.update(payload, operation=tool, state=fingerprint(before, coords))
            self.approve(policy, meta, vars(info))
        fresh = self.observe()
        if fingerprint(fresh, coords) != fingerprint(before, coords):
            raise DriverError("Target changed during approval. Inspect it again.")
        if named:
            new_ref, _ = self.control(step, fresh)
            payload.update(new_ref)
        if tool == "move_cursor":
            import win32gui

            point = (payload["x"], payload["y"])
            if win32_windows.root_window_at(*point) != before.hwnd:
                raise DriverError("Pointer target is obscured.")
            self.driver.call(tool, **payload)
            until(win32gui.GetCursorPos, lambda p: p == point)
            return fresh
        if verb == "save" and not note_matches(self.target, self.note, args[1]):
            raise DriverError("Scratch text changed. Save cancelled.")
        try:
            self.driver.call(tool, **({} if named and not self.web else key), **payload)
        except StaleReference:
            if not retry or not named:
                raise
            print("Reference expired before delivery. Rechecking the target and requesting fresh approval.")
            return self.interact(step, retry=False)
        if verb == "save":
            until(lambda: self.note.read_text(encoding="utf-8-sig"), lambda text: text == args[1])
            print(f"Verified saved file {self.note}")
            return self.observe()
        if verb in ("type", "fill"):
            if self.note and verb == "type":
                until(lambda: note_matches(self.target, self.note, args[-1]), bool)
                return self.observe()
            return until(self.observe, lambda v: args[-1] in v.summary and v.summary != fresh.summary)
        return until(self.observe, lambda v: fingerprint(v, True) != fingerprint(fresh, True))

    def run(self, step: Step):
        verb, args = step.verb, step.args
        if verb == "list windows":
            for row in self.windows():
                print(json.dumps([row["app_name"], row["title"]]))
            return None
        if verb == "observe desktop":
            self.target, self.web, self.note = None, False, None
            view = self.observe()
            view.summary = "\n".join(f"{w['app_name']} {w['title']}" for w in self.windows())
            print("Desktop capture", image_size(view))
            print(json.dumps(view.summary[:5000], ensure_ascii=True))
            return view
        if verb == "browse":
            return self.browse(args[0])
        if verb == "folder":
            print("Created", self.scratch(args[0], folder=True))
            return None
        if verb == "new note":
            return self.launch("Notepad", self.scratch(args[0]))
        if verb == "open":
            return self.launch(args[0])
        if verb in ("focus", "inspect", "restore", "minimize", "maximize"):
            if args:
                self.select(select_window(self.windows(), args[0]))
            if verb == "inspect":
                return self.observe()
            if not self.target or self.web:
                raise DriverError("Choose a window first, for example: inspect Calculator then maximize")
            return self.manage(verb)
        if verb == "verify":
            if not self.target:
                raise DriverError("Select a window or web page to verify.")
            return until(self.observe, lambda v: args[0].casefold() in v.summary.casefold())
        if verb == "save" and (not self.note or self.note.name != args[0]):
            raise DriverError("No matching scratch note.")
        return self.interact(step)
