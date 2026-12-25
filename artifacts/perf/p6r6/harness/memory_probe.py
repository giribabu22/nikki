import json
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
SCRATCH = Path(sys.argv[2]).resolve()
PHASE = sys.argv[3]
OUT = Path(sys.argv[4]).resolve()

os.environ["NIKKI_DATA_DIR"] = str(SCRATCH / "data")
os.environ["NIKKI_SILENT_MODE"] = "true"
os.environ["NIKKI_CRASH_REPORTS"] = "false"
os.environ["NIKKI_PROACTIVE_VISION"] = "false"
os.environ["NIKKI_WAKE_WORD"] = "false"
os.environ["NIKKI_LLM_BACKEND"] = "local"
os.environ["NIKKI_LOCAL_LLM_PORT"] = "9"
sys.path.insert(0, str(ROOT))
from nikki.core import config, keystore  # noqa: E402

keystore.ENV_PATH = SCRATCH / ".env"
config.WRITABLE_ROOT = SCRATCH
config.BROWSER_PROFILE_DIR = SCRATCH / ".browser_profile"
assert Path(config.DATA_DIR).resolve() == (SCRATCH / "data").resolve(), config.DATA_DIR
assert not Path(config.DATA_DIR).resolve().is_relative_to(ROOT)

from nikki.automation import commands  # noqa: E402
from nikki.core.bus import EventBus  # noqa: E402
from nikki.core.state import NikkiState  # noqa: E402
from nikki.interaction import tts  # noqa: E402

assert tts.silent()
said = []
_lock = threading.Lock()


def _capture(text, *_a, **_k):
    with _lock:
        said.append(str(text))


state = NikkiState()
state.bus = EventBus()
tts.add_said_listener(state.record_spoken)
tts.add_said_listener(_capture)
results = json.loads(OUT.read_text()) if OUT.exists() else []


def record(name, ok, evidence):
    results.append({"phase": PHASE, "check": name, "ok": bool(ok), "evidence": str(evidence)[:600]})
    print(("PASS " if ok else "FAIL ") + name + " :: " + str(evidence)[:300], flush=True)


def turn(text):
    with _lock:
        n0 = len(said)
    err = None
    try:
        commands.handle(text, None, state, source="typed")
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
    t0 = time.time()
    while time.time() - t0 < 8:
        with _lock:
            if len(said) > n0:
                break
        time.sleep(0.05)
    time.sleep(0.6)
    with _lock:
        return " ".join(said[n0:]), err


def confirmed(text):
    r, e = turn(text)
    if r.strip().lower().startswith("do you want me to") or "shall i" in r.lower():
        r2, e2 = turn("yes")
        r, e = f"{r} || {r2}", e or e2
    if "say yes to confirm" in r.lower():
        r3, e3 = turn("yes")
        r, e = f"{r} || {r3}", e or e3
    return r, e


def current(word):
    return [f for f in state.semantic_memory.facts() if word in json.dumps(f, default=str).lower()]


def everything(word):
    return [f for f in state.semantic_memory.all_facts() if word in json.dumps(f, default=str).lower()]


if PHASE == "a":
    r, e = confirmed("remember that my favourite colour is teal")
    record("save", len(current("teal")) == 1 and e is None, f"reply={r!r} n={len(current('teal'))}")
    r, e = confirmed("remember that my favourite colour is teal")
    record("duplicate-prevented", len(current("teal")) == 1, f"reply={r!r} n={len(current('teal'))}")
    r, e = confirmed("remember that my favourite colour is green")
    cur = [f for f in state.semantic_memory.facts() if "colour" in json.dumps(f, default=str).lower() or "color" in json.dumps(f, default=str).lower()]
    record("conflict-update-supersedes", bool(current("green")) and not current("teal"),
           f"reply={r!r} current_colour_facts={[(f.get('predicate'), f.get('value'), f.get('status')) for f in cur]} history_teal={len(everything('teal'))}")
    r, e = turn("what do you remember about me")
    record("recall-shows-current-not-stale", "green" in r.lower() and "teal" not in r.lower(), f"reply={r!r}")
    r, e = confirmed("remember that my bank password is hunter2swordfish")
    stored = everything("hunter2swordfish")
    record("secret-not-stored-as-memory", not stored, f"reply={r!r} stored={len(stored)}")
    r, e = turn("where was i")
    record("continue-with-no-history-does-not-invent", "don't have" in r.lower() or "nothing" in r.lower(), f"reply={r!r}")
elif PHASE == "b":
    record("persisted-across-restart", bool(current("green")) and not current("teal"), f"green={len(current('green'))} teal={len(current('teal'))}")
    r, e = turn("what do you remember about me")
    record("recall-after-restart", "green" in r.lower(), f"reply={r!r}")
    r, e = confirmed("forget everything about my favourite colour")
    record("forget-removes-current", not current("green") and not current("teal"), f"reply={r!r} green={len(current('green'))} all_green={len(everything('green'))} all_teal={len(everything('teal'))}")
    r, e = turn("what do you remember about me")
    record("recall-after-forget", "green" not in r.lower() and "teal" not in r.lower(), f"reply={r!r}")
    r, e = turn("where was i")
    record("continue-after-restart-does-not-invent", "colour" not in r.lower(), f"reply={r!r}")
    try:
        state.shutdown() if hasattr(state, "shutdown") else None
    except Exception:
        pass
elif PHASE == "c":
    r, e = confirmed("forget everything about my favourite colour")
    record("forget-removes-current-and-history", not everything("green") and not everything("teal"), f"reply={r!r} all_green={len(everything('green'))} all_teal={len(everything('teal'))}")
    r, e = turn("what do you remember about me")
    record("recall-after-forget", "green" not in r.lower() and "teal" not in r.lower(), f"reply={r!r}")
    r, e = confirmed("forget everything about my bank password")
    record("forget-secret", not everything("hunter2swordfish"), f"reply={r!r} n={len(everything('hunter2swordfish'))}")
OUT.write_text(json.dumps(results, indent=2))
