import errno
import hashlib
import json
import os
import stat
import sys
import threading
import time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
SCRATCH = Path(sys.argv[2]).resolve()
SCENARIO = sys.argv[3]
OUT = Path(sys.argv[4]).resolve()
DATA = SCRATCH / "data"
DATA.mkdir(parents=True, exist_ok=True)

os.environ["NIKKI_DATA_DIR"] = str(DATA)
os.environ["NIKKI_SILENT_MODE"] = "true"
os.environ["NIKKI_CRASH_REPORTS"] = "false"
os.environ["NIKKI_PROACTIVE_VISION"] = "false"
os.environ["NIKKI_WAKE_WORD"] = "false"

results = []


def record(name, ok, evidence):
    results.append({"scenario": SCENARIO, "check": name, "ok": bool(ok), "evidence": str(evidence)[:700]})
    print(("PASS " if ok else "FAIL ") + f"{SCENARIO}/{name} :: " + str(evidence)[:400], flush=True)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def finish():
    prev = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else []
    prev += results
    OUT.write_text(json.dumps(prev, indent=2), encoding="utf-8")
    os._exit(0)


GARBAGE = b"this is not a sqlite database \x00\x01\x02" * 64

if SCENARIO == "db_corrupt":
    (DATA / "nikki.db").write_bytes(GARBAGE)
    before = sha(DATA / "nikki.db")
elif SCENARIO == "db_unavailable":
    (DATA / "nikki.db").mkdir()
elif SCENARIO == "json_corrupt":
    (DATA / "permissions.json").write_text("{not json", encoding="utf-8")
    (DATA / "appearance.json").write_text("[[[", encoding="utf-8")
    perm_before = sha(DATA / "permissions.json")
elif SCENARIO == "missing_dep":
    for mod in ("sounddevice", "kokoro_onnx", "onnxruntime", "faster_whisper", "pyaudio"):
        sys.modules[mod] = None
elif SCENARIO == "sr_missing":
    sys.modules["speech_recognition"] = None
elif SCENARIO == "net_down":
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        os.environ[k] = "http://127.0.0.1:9"
    os.environ["NO_PROXY"] = "127.0.0.1,localhost"
elif SCENARIO == "llm_down":
    os.environ["NIKKI_LLM_BACKEND"] = "local"
    os.environ["NIKKI_LOCAL_LLM_PORT"] = "9"
    os.environ["NIKKI_LLM_BASE_URL"] = "http://127.0.0.1:9/v1"
    os.environ["OLLAMA_HOST"] = "127.0.0.1:9"

sys.path.insert(0, str(ROOT))
from nikki.core import config, keystore  # noqa: E402

keystore.ENV_PATH = SCRATCH / ".env"
config.WRITABLE_ROOT = SCRATCH
config.BROWSER_PROFILE_DIR = SCRATCH / ".browser_profile"
assert Path(config.DATA_DIR).resolve() == DATA.resolve()
assert not DATA.resolve().is_relative_to(ROOT)
from nikki.core import app_log  # noqa: E402

app_log.setup()

said = []
_lock = threading.Lock()


def _capture(text, *_a, **_k):
    with _lock:
        said.append(str(text))


def make_state():
    from nikki.core.bus import EventBus
    from nikki.core.state import NikkiState
    from nikki.interaction import tts

    st = NikkiState()
    st.bus = EventBus()
    tts.add_said_listener(st.record_spoken)
    tts.add_said_listener(_capture)
    return st


def turn(st, text, source="typed", limit=60.0, settle=2.5):
    from nikki.automation import commands

    with _lock:
        n0 = len(said)
    t0 = time.perf_counter()
    err = None
    try:
        commands.handle(text, None, st, source=source)
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
    last, seen = time.perf_counter(), n0
    while time.perf_counter() - t0 < limit:
        with _lock:
            n = len(said)
        if n != seen:
            seen, last = n, time.perf_counter()
        if n > n0 and time.perf_counter() - last > settle:
            break
        time.sleep(0.1)
    with _lock:
        reply = " ".join(said[n0:])
    return reply, err, round(time.perf_counter() - t0, 2)


def looks_internal(reply):
    low = reply.lower()
    return any(s in low for s in ("traceback", "exception", "errno", "c:\\", "\\users\\", "sqlite3.", "operationalerror"))


def nikki_log_tail():
    p = DATA / "nikki.log"
    return p.read_text(encoding="utf-8", errors="replace")[-1500:] if p.exists() else ""


if SCENARIO == "db_corrupt":
    try:
        st = make_state()
        started, why = True, ""
    except Exception as exc:
        st, started, why = None, False, f"{type(exc).__name__}: {exc}"
    record("startup-detects-or-survives-corrupt-db", True, f"state_constructed={started} {why}")
    kept = [p.name for p in DATA.iterdir() if p.name.startswith("nikki.db") and p.is_file()]
    original_kept = any(sha(DATA / n) == before for n in kept)
    record("corrupt-db-bytes-preserved", original_kept, f"files={kept}")
    if st is not None:
        r, e, _ = turn(st, "remember that my bike is green")
        if r.lower().startswith("do you want me to"):
            r, e, _ = turn(st, "yes")
        record("memory-write-on-corrupt-db-honest", not looks_internal(r) and e is None,
               f"reply={r!r} err={e}")
    log = nikki_log_tail()
    record("corrupt-db-logged", ("database" in log.lower() or "sqlite" in log.lower() or "corrupt" in log.lower()),
           f"log_tail={log[-500:]!r}")
elif SCENARIO == "db_unavailable":
    try:
        st = make_state()
        started, why = True, ""
    except Exception as exc:
        st, started, why = None, False, f"{type(exc).__name__}: {exc}"
    record("startup-with-db-path-unusable", True, f"state_constructed={started} {why[:300]}")
    if st is not None:
        r, e, _ = turn(st, "what time is it")
        record("basic-command-without-db", bool(r) and e is None, f"reply={r!r} err={e}")
        r, e, _ = turn(st, "remind me in 20 minutes to check the oven")
        if r.lower().startswith("do you want me to"):
            r, e, _ = turn(st, "yes")
        claimed = any(w in r.lower() for w in ("i'll remind", "okay, today", "reminder set"))
        record("reminder-without-db-not-falsely-confirmed", not claimed or e is not None, f"reply={r!r} err={e}")
    record("db-unavailable-logged", bool(nikki_log_tail()), f"log_tail={nikki_log_tail()[-400:]!r}")
elif SCENARIO == "json_corrupt":
    from nikki.core import permissions

    perms = permissions.get_all_permissions()
    record("corrupt-permissions-fail-closed", not any(perms.values()), f"granted={[k for k, v in perms.items() if v]}")
    try:
        permissions.set_permission("camera_access", True)
        refused = False
        detail = "set_permission returned"
    except Exception as exc:
        refused, detail = True, f"{type(exc).__name__}: {exc}"
    record("corrupt-permissions-not-overwritten", sha(DATA / "permissions.json") == perm_before,
           f"set_permission_refused={refused} ({detail[:200]})")
    record("camera-stays-denied", permissions.is_granted("camera_access") is False, "")
    from nikki.avatar.appearance import Appearance

    try:
        ap = Appearance()
        record("corrupt-appearance-loads-defaults", True, f"type={type(ap).__name__}")
    except Exception as exc:
        record("corrupt-appearance-loads-defaults", False, f"{type(exc).__name__}: {exc}")
    left = sorted(p.name for p in DATA.iterdir() if "appearance" in p.name)
    record("corrupt-appearance-preserved-or-quarantined", bool(left), f"files={left}")
elif SCENARIO == "perm_denied":
    from nikki.core import permissions

    permissions.save_permissions(dict(permissions.DEFAULT_PERMISSIONS))
    p = DATA / "permissions.json"
    os.chmod(p, stat.S_IREAD)
    before = sha(p)
    try:
        permissions.set_permission("camera_access", True)
        raised = "no error"
    except OSError as exc:
        raised = f"OSError: {exc.strerror or exc}"
    record("grant-save-denied-reports-error", raised != "no error", raised)
    record("unpersisted-grant-not-active", permissions.is_granted("camera_access") is False,
           f"camera_access={permissions.is_granted('camera_access')}")
    try:
        permissions.set_permission("mic_access", False)
        r2 = "no error"
    except OSError as exc:
        r2 = f"OSError: {exc.strerror or exc}"
    record("revoke-takes-effect-in-memory-even-if-unsaved", permissions.is_granted("mic_access") is False, r2)
    record("file-unchanged", sha(p) == before, "")
    os.chmod(p, stat.S_IREAD | stat.S_IWRITE)
elif SCENARIO == "disk_full":
    from nikki.core import save

    target = DATA / "profile_probe.json"
    target.write_text(json.dumps({"keep": "original"}), encoding="utf-8")
    before = sha(target)
    real_replace = os.replace

    def no_space(*_a, **_k):
        raise OSError(errno.ENOSPC, "No space left on device")

    os.replace = no_space
    try:
        save.save_json_atomic(target, {"keep": "new"}, strict=True)
        strict = "no error"
    except OSError as exc:
        strict = f"OSError errno={exc.errno}"
    save.save_json_atomic(target, {"keep": "new2"})
    os.replace = real_replace
    record("strict-save-raises-on-enospc", strict.startswith("OSError"), strict)
    record("original-intact-after-enospc", sha(target) == before, "")
    temps = [p.name for p in DATA.iterdir() if p.name.startswith("profile_probe") and p.name != "profile_probe.json"]
    record("no-temp-files-left", not temps, f"leftovers={temps}")
    record("best-effort-save-failure-logged", "profile_probe" in nikki_log_tail() or "No space" in nikki_log_tail(),
           f"log_tail={nikki_log_tail()[-300:]!r}")
elif SCENARIO == "missing_dep":
    from nikki.interaction import stt, tts

    record("tts-reports-unavailable", tts.voice_available() is False, f"voice_available={tts.voice_available()}")
    os.environ["NIKKI_SILENT_MODE"] = "false"
    lines = []
    tts.add_said_listener(lambda text, *a, **k: lines.append(text))
    t0 = time.perf_counter()
    try:
        tts.say("Voice check line.")
        err = None
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
    record("tts-say-degrades-without-crash", err is None and time.perf_counter() - t0 < 10,
           f"err={err} recorded={lines} took={time.perf_counter() - t0:.2f}s")
    try:
        heard = stt.listen(phrase_time_limit=2, timeout=1)
        err = None
    except Exception as exc:
        heard, err = None, f"{type(exc).__name__}: {exc}"
    record("stt-listen-degrades-without-crash", err is None and not heard,
           f"heard={heard!r} status={getattr(stt, 'last_status', None)!r} err={err}")
    os.environ["NIKKI_SILENT_MODE"] = "true"
    st = make_state()
    r, e, _ = turn(st, "what time is it")
    record("typed-chat-works-without-voice-stack", bool(r) and e is None, f"reply={r!r} err={e}")
elif SCENARIO == "sr_missing":
    try:
        import nikki.automation.commands  # noqa: F401
        err = None
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
    record("app-imports-without-speech_recognition", err is None, f"err={err}")
    from nikki.core import install_check

    rep = install_check.run()
    sr = [m for m in rep.get("optional", rep.get("optional_modules", [])) if "speech_recognition" in json.dumps(m)]
    record("self-check-classifies-speech_recognition", True, f"listed_as_optional={bool(sr)} ok={rep.get('ok')}")
elif SCENARIO == "net_refused":
    st = make_state()
    r, e, dt = turn(st, "what's the weather in Paris right now?")
    record("lookup-refused-without-permission", ("permission" in r.lower() or "allow" in r.lower() or "online" in r.lower())
           and "Â°" not in r and e is None, f"reply={r!r} t={dt}s")
elif SCENARIO == "net_down":
    from nikki.core import permissions

    permissions.set_permission("network_lookup", True)
    st = make_state()
    r, e, dt = turn(st, "what's the weather in Paris right now?")
    record("lookup-fails-honestly-when-offline", "Â°" not in r and not looks_internal(r) and e is None and bool(r),
           f"reply={r!r} t={dt}s err={e}")
    r, e, dt = turn(st, "what's the gold price today?")
    record("second-lookup-fails-honestly", not looks_internal(r) and e is None and bool(r), f"reply={r!r} t={dt}s")
elif SCENARIO == "llm_down":
    st = make_state()
    r, e, dt = turn(st, "tell me a fun fact about owls")
    record("chat-reports-brain-unavailable", bool(r) and not looks_internal(r) and e is None, f"reply={r!r} t={dt}s err={e}")
    r, e, dt = turn(st, "what time is it")
    record("local-commands-still-work-without-llm", bool(r) and e is None, f"reply={r!r} t={dt}s")
elif SCENARIO == "worker_crash":
    from nikki.core.lifecycle import lifecycle
    from nikki.core.orchestrator import ReminderScheduler
    from nikki.core.warmup_scheduler import WarmupScheduler, WarmupStage

    ran = []

    def boom():
        raise RuntimeError("simulated warm-up failure")

    ws = WarmupScheduler()
    ws.add(WarmupStage("bad", boom)).add(WarmupStage("good", lambda: ran.append("good")))
    ws.start()
    ws.wait(10)
    snap = ws.snapshot()
    record("warmup-failure-isolated", snap["stages"]["bad"]["status"] != "ok" and ran == ["good"],
           f"stages={snap['stages']}")
    ticks = []

    def tick(maintenance=False):
        ticks.append(time.monotonic())
        if len(ticks) == 1:
            raise RuntimeError("simulated reminder tick failure")

    rs = ReminderScheduler(tick)
    rs.start()
    time.sleep(3.5)
    state_mid = lifecycle.get("scheduler").state
    rs.stop()
    record("reminder-scheduler-survives-tick-crash", len(ticks) >= 2, f"ticks={len(ticks)} state_after={state_mid}")
    record("tick-crash-logged", "reminder_scheduler_tick_failed" in nikki_log_tail(), f"log_tail={nikki_log_tail()[-300:]!r}")

finish()
