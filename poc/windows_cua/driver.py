"""Isolated in-process TryCua transport. There is no direct model-to-SDK interface."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

from nikki.agent.drivers.base import Observation

READS = {"get_desktop_state", "list_windows", "get_window_state", "get_browser_state"}
ACTIONS = {
    "launch_app",
    "bring_to_front",
    "click",
    "double_click",
    "right_click",
    "type_text",
    "press_key",
    "hotkey",
    "drag",
    "move_cursor",
    "scroll",
    "browser_prepare",
    "browser_navigate",
    "browser_click",
    "browser_type",
}


class DriverError(RuntimeError):
    pass


class StaleReference(DriverError):
    """The driver explicitly rejected the reference before delivery."""


class Cua:
    def __init__(self):
        if sys.platform != "win32":
            raise DriverError("The POC requires Windows.")
        # The separate wheel directory isn't on Nikki's import path.
        package = Path(sys.prefix) / "cua-poc"
        sys.path.insert(0, str(package))
        os.environ["DO_NOT_TRACK"] = "1"
        os.environ["CUA_DRIVER_TELEMETRY"] = "0"
        try:
            from cua_driver import CuaDriver
        except ImportError as exc:
            try:
                (package / "cua_driver" / "__init__.py").stat()
            except PermissionError:
                raise DriverError(f"Access denied reading {package}. Run from your normal Windows terminal.") from exc
            except FileNotFoundError:
                raise DriverError(f"Missing CUA SDK in {package}. See the installation command in README.md.") from exc
            raise DriverError(f"Could not import the CUA SDK ({exc}).") from exc
        self.runner = asyncio.Runner()
        self.sdk = CuaDriver.create(embedded=True)
        self.timings = []
        self.schemas = {}

    def check(self):
        tools = json.loads(self.runner.run(self.sdk.list_tools_json()))["tools"]
        self.schemas = {t["name"]: t["inputSchema"] for t in tools}
        missing = (READS | ACTIONS) - self.schemas.keys()
        if missing:
            raise DriverError(f"Unsupported driver, missing {sorted(missing)}")

    def close(self):
        try:
            self.runner.run(self.sdk.shutdown())
        finally:
            self.runner.close()

    def call(self, tool, **args):
        if tool not in READS | ACTIONS:
            raise DriverError("Unknown driver operation.")
        schema = self.schemas[tool]
        if args.keys() - schema["properties"].keys() or set(schema.get("required", [])) - args.keys():
            raise DriverError(f"Incompatible arguments for {tool}.")
        start = time.perf_counter()
        try:
            result = self.runner.run(asyncio.wait_for(self.sdk.call_tool(tool, json.dumps(args)), 30))
        finally:
            self.timings.append((tool, time.perf_counter() - start))
        if result.is_error:
            if result.error_code in {"browser_ref_stale", "stale_revision"}:
                raise StaleReference(result.error_code)
            detail = str(getattr(result, "text", "") or "")[:350]
            raise DriverError(f"{tool} failed ({result.error_code or 'unknown'}). {detail}".strip())
        try:
            data = json.loads(result.structured_json or "{}")
        except (TypeError, ValueError) as exc:
            raise DriverError(f"{tool} returned malformed structured data.") from exc
        if not isinstance(data, dict) or data.get("error") or data.get("committed") is False:
            raise DriverError(f"{tool} did not commit.")
        if result.images:
            data["_image"] = result.images[0].data_base64
            data["_mime"] = result.images[0].mime_type
        return data


def window_key(win):
    return {"pid": int(win["pid"]), "window_id": int(win["window_id"])}


def single(items, label):
    if len(items) != 1:
        raise DriverError(f"Expected one {label}, found {len(items)}. Choose a unique label or window title.")
    return items[0]


def select_window(rows, query):
    def names(row):
        return {str(row.get(k, "")).lower().removesuffix(".exe") for k in ("title", "app_name")}

    q = query.casefold()
    exact = [row for row in rows if q in names(row)]
    return single(exact or [row for row in rows if q in row["title"].casefold()], "window")


def bind_tab(data):
    binding = data.get("binding") or data
    target = binding.get("target_id") or data.get("target_id")
    if (binding.get("binding_quality") or data.get("binding_quality")) != "exact" or not target:
        raise DriverError("No exact browser binding.")
    tabs = binding.get("tabs") or data.get("tabs") or []
    active = single([t for t in tabs if t.get("active") is True], "active tab")
    return {"target_id": target, "tab_id": active["tab_id"]}


def observation(data, window=None, web=False):
    snap = data.get("snapshot") or data
    items = (snap.get("refs") if web else data.get("elements")) or []
    if not web:
        items = items + (data.get("observations") or [])
    if isinstance(items, dict):
        items = [dict(item, ref=ref) for ref, item in items.items()]
    elements = []
    for item in items:
        label = item.get("label") or item.get("name") or item.get("text") or ""
        secret = item.get("is_password") or item.get("type") == "password" or item.get("secret")
        elements.append(
            {**item, "label": label, "secret": bool(secret), "value": "" if secret else item.get("value") or ""}
        )
    url = data.get("url") or (data.get("tab") or {}).get("url") or snap.get("url") or data.get("page_url") or ""
    title = url if web else (window or {}).get("title", "Desktop")
    summary = "\n".join(f"{e.get('role', '')} {e['label']} {e['value']}" for e in elements if not e["secret"])
    if web:
        summary += "\n" + str(snap.get("outline") or snap.get("text") or "")
    return Observation(
        window=title,
        hwnd=int(window["window_id"]) if window else None,
        summary=summary,
        elements=tuple(elements),
        screenshot_b64=data.get("_image", ""),
        raw=data,
    )


def read_view(driver, target, web=False):
    if web:
        data = driver.call(
            "get_browser_state", **target, include_snapshot=True, snapshot_format="semantic_v2", include_screenshot=True
        )
        return observation(data, web=True)
    if not target:
        return observation(driver.call("get_desktop_state"))
    data = driver.call(
        "get_window_state",
        **window_key(target),
        include_screenshot=True,
        max_image_dimension=0,
        include_accessibility_tree=True,
        tree_format="elements",
        max_elements=500,
    )
    if data.get("screenshot_frame_valid") is False:
        raise DriverError("Window capture is invalid.")
    return observation(data, target)
