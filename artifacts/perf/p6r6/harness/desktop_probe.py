import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import psutil

REPO = Path(r"C:\Users\durga\Desktop\my-world\nikki")
OUT = Path(sys.argv[1])
scratch = Path(tempfile.mkdtemp(prefix="p6r6-desktop-"))
(scratch / "data").mkdir()
os.environ["NIKKI_DATA_DIR"] = str(scratch / "data")
os.environ["NIKKI_SILENT_MODE"] = "true"
os.environ["NIKKI_CRASH_REPORTS"] = "false"
os.environ["NIKKI_LLM_BACKEND"] = "local"
os.environ["NIKKI_LOCAL_LLM_PORT"] = "9"
sys.path.insert(0, str(REPO))
from nikki.core import config, keystore  # noqa: E402

assert Path(config.DATA_DIR).resolve() == (scratch / "data").resolve()
keystore.ENV_PATH = scratch / ".env"
config.WRITABLE_ROOT = scratch
config.BROWSER_PROFILE_DIR = scratch / ".browser_profile"

CALC = {"calculatorapp.exe", "calculator.exe", "win32calc.exe", "calc.exe"}
t_start = time.time()
pre_existing = {p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() in CALC}
assert not pre_existing, f"Calculator already running: {pre_existing}"

from nikki.agent import apps  # noqa: E402
from nikki.automation import commands, ui_automation  # noqa: E402
from nikki.core import permissions  # noqa: E402
from nikki.core.bus import EventBus  # noqa: E402
from nikki.core.state import NikkiState  # noqa: E402
from nikki.interaction import tts  # noqa: E402

assert Path(permissions.PERMISSIONS_FILE).resolve().is_relative_to(scratch)
said = []
lock = threading.Lock()
tts.add_said_listener(lambda text, *a, **k: said.append(str(text)))
state = NikkiState()
state.bus = EventBus()
results = []


def record(scenario, check, ok, evidence):
    results.append({"scenario": scenario, "check": check, "ok": bool(ok), "evidence": str(evidence)[:600]})
    print(("PASS " if ok else "FAIL ") + f"[{scenario}] {check} :: {str(evidence)[:300]}", flush=True)


def turn(text):
    n0 = len(said)
    err = None
    try:
        commands.handle(text, None, state, source="typed")
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
    t0 = time.time()
    while time.time() - t0 < 6 and len(said) == n0:
        time.sleep(0.05)
    time.sleep(0.4)
    return " ".join(said[n0:]), err


def calc_pids():
    return [p.pid for p in psutil.process_iter(["name", "create_time"])
            if (p.info["name"] or "").lower() in CALC and p.info["create_time"] >= t_start - 1]


def wait_for(pred, timeout=12.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if pred():
            return True
        time.sleep(0.25)
    return False


def display():
    res = ui_automation.read_control("Calculator", "Display is")
    return res.ok, res.message, res.data


try:
    r, e = turn("open calculator")
    if r.lower().startswith("do you want me to"):
        r2, e2 = turn("yes")
        r, e = f"{r} || {r2}", e or e2
    launched = wait_for(lambda: bool(calc_pids()))
    win = None
    if launched:
        wait_for(lambda: apps._find_window("calculator") is not None)
        win = apps._find_window("calculator")
    record("6-desktop", "launch-via-pipeline", launched and win is not None and e is None,
           f"reply={r!r} pids={calc_pids()} window={getattr(win, 'title', None)}")

    steps = []
    for name in ("Clear", "Seven", "Plus", "Five", "Equals"):
        res = ui_automation.click_control("Calculator", name)
        steps.append((name, res.ok, res.verified, res.message))
    ok, msg, data = display()
    record("6-desktop", "interact-and-verify-final-ui-state", ok and "12" in msg and all(s[1] for s in steps),
           f"steps={steps} display={msg!r}")

    permissions.set_permission("win_control", False)
    res = ui_automation.click_control("Calculator", "Nine")
    ok2, msg2, _ = display()
    record("8-permission-denial", "click-refused-when-win_control-off", (not res.ok) and "12" in msg2,
           f"click_ok={res.ok} message={res.message!r} display_after={msg2!r}")
    r, e = turn("click nine in calculator")
    ok3, msg3, _ = display()
    record("8-permission-denial", "spoken-click-refused-and-explained", "12" in msg3 and ("permission" in r.lower() or "not been granted" in r.lower() or "can't" in r.lower()),
           f"reply={r!r} display_after={msg3!r}")
    permissions.set_permission("win_control", True)

    res = ui_automation.click_control("Calculator", "Nonexistent Button Xyz")
    record("7-observe-not-assume", "missing-control-reported-not-claimed", not res.ok,
           f"ok={res.ok} message={res.message!r}")

    out = apps.close_app("calculator")
    gone = wait_for(lambda: apps._find_window("calculator") is None, 8)
    record("7-observe-not-assume", "close-verified-by-observation", out.get("verified") is True and gone,
           f"result={out} window_gone={gone}")
finally:
    leftover = calc_pids()
    for pid in leftover:
        try:
            psutil.Process(pid).terminate()
        except psutil.Error:
            pass
    results.append({"scenario": "cleanup", "check": "calculator-processes-terminated", "ok": True,
                    "evidence": f"started_by_probe_still_running={leftover}"})
    OUT.write_text(json.dumps(results, indent=2))
