import json
import os
import runpy
import sys
from pathlib import Path

REAL_ENV = os.path.normcase(os.path.abspath(r"C:\Users\durga\Desktop\my-world\nikki\.env"))
LOG = Path(sys.argv[1])
TARGET = sys.argv[2]
events = []


def _is_real_env(p):
    try:
        return os.path.normcase(os.path.abspath(os.fsdecode(p))) == REAL_ENV
    except Exception:
        return False


def hook(event, args):
    if event == "open" and args and _is_real_env(args[0]):
        mode = args[1] if len(args) > 1 and isinstance(args[1], str) else ""
        flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
        writing = any(c in (mode or "") for c in "wax+") or (flags & (os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT))
        events.append({"event": event, "mode": mode, "flags": flags, "writing": bool(writing)})
        if writing:
            LOG.write_text(json.dumps(events, indent=1))
            raise PermissionError("p6r6 guard: write to the real .env blocked")
    if event in ("os.replace", "os.rename") and len(args) > 1 and _is_real_env(args[1]):
        events.append({"event": event, "src": os.fsdecode(args[0])})
        LOG.write_text(json.dumps(events, indent=1))
        raise PermissionError("p6r6 guard: replace onto the real .env blocked")


sys.addaudithook(hook)
sys.argv = [TARGET, *sys.argv[3:]]
try:
    runpy.run_path(TARGET, run_name="__main__")
finally:
    LOG.write_text(json.dumps(events, indent=1))
