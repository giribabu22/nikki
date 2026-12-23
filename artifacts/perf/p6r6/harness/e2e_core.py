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
sys.path.insert(0, str(ROOT))

from nikki.core import config, keystore  # noqa: E402

keystore.ENV_PATH = SCRATCH / ".env"
config.WRITABLE_ROOT = SCRATCH
config.BROWSER_PROFILE_DIR = SCRATCH / ".browser_profile"
assert Path(config.DATA_DIR).resolve() == (SCRATCH / "data").resolve(), config.DATA_DIR
assert Path(keystore.ENV_PATH).resolve().is_relative_to(SCRATCH), keystore.ENV_PATH
assert not Path(config.DATA_DIR).resolve().is_relative_to(ROOT)

from nikki.automation import commands  # noqa: E402
from nikki.core.bus import EventBus  # noqa: E402
from nikki.core.state import NikkiState  # noqa: E402
from nikki.interaction import tts  # noqa: E402

assert tts.silent(), "silent mode is not on"

said: list[tuple[float, str]] = []
_lock = threading.Lock()


def _capture(text, *_a, **_k):
    with _lock:
        said.append((time.perf_counter(), str(text)))


state = NikkiState()
state.bus = EventBus()
tts.add_said_listener(state.record_spoken)
tts.add_said_listener(_capture)

results = []
latencies = []

from nikki.ai import local_brain  # noqa: E402

brain = {"enabled": local_brain.enabled(), "mode": local_brain.mode()}
if local_brain.enabled():
    tb = time.perf_counter()
    local_brain.start_in_background()
    while time.perf_counter() - tb < 180 and not local_brain.ready():
        time.sleep(0.25)
    brain.update(ready=local_brain.ready(), ready_s=round(time.perf_counter() - tb, 2), model=local_brain.model_id())
print("brain:", brain, flush=True)


def record(name, ok, evidence):
    results.append({"phase": PHASE, "check": name, "ok": bool(ok), "evidence": str(evidence)[:700]})
    print(("PASS " if ok else "FAIL ") + name + " :: " + str(evidence)[:400], flush=True)


def turn(text, source="typed", settle=2.5, limit=120.0):
    with _lock:
        start_n = len(said)
    t0 = time.perf_counter()
    err = None
    try:
        commands.handle(text, None, state, source=source)
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
    handled = time.perf_counter() - t0
    last = time.perf_counter()
    seen = start_n
    while time.perf_counter() - t0 < limit:
        with _lock:
            n = len(said)
        if n != seen:
            seen, last = n, time.perf_counter()
        if n > start_n and time.perf_counter() - last > settle:
            break
        time.sleep(0.1)
    with _lock:
        lines = said[start_n:]
    first = (lines[0][0] - t0) if lines else None
    reply = " ".join(t for _, t in lines)
    latencies.append({"text": text, "source": source, "handle_return_s": round(handled, 3),
                      "first_line_s": round(first, 3) if first is not None else None,
                      "lines": len(lines), "error": err})
    return reply, err


def asks(reply):
    return reply.strip().lower().startswith("do you want me to") or "shall i" in reply.lower()


def turn_confirmed(text, source="typed"):
    r, e = turn(text, source)
    if asks(r):
        r2, e2 = turn("yes", source)
        return f"{r} || yes -> {r2}", e or e2, True
    return r, e, False


def any_in(reply, words):
    low = reply.lower()
    return any(w in low for w in words)


def facts_with(word):
    return [f for f in state.semantic_memory.facts() if word in json.dumps(f, default=str).lower()]


if PHASE == "first":
    r, e, asked = turn_confirmed("remember that my favourite colour is teal")
    record("memory-save (typed, confirmed)", bool(facts_with("teal")) and e is None,
           f"asked_confirm={asked} reply={r!r} facts_with_teal={len(facts_with('teal'))}")

    r, e = turn("what is my favourite colour?")
    record("memory-retrieve-same-session", any_in(r, ["teal"]) and e is None, f"reply={r!r} err={e}")

    r, e, asked = turn_confirmed("I prefer short answers.")
    record("preference-save (typed, confirmed)", bool(facts_with("short")), f"asked_confirm={asked} reply={r!r}")

    r1, e1 = turn("tell me one fact about the Eiffel Tower")
    r2, e2 = turn("how tall is it?")
    record("follow-up-reference", any_in(r2, ["330", "324", "300", "metre", "meter", "feet", "ft"]) and e2 is None,
           f"first={r1[:200]!r} followup={r2!r}")

    r, e, asked = turn_confirmed("remind me in 30 minutes to stretch")
    active = state.reminders.list_active()
    hit = [a for a in active if "stretch" in json.dumps(a, default=str).lower()]
    record("reminder-create (typed, confirmed)", bool(hit), f"asked_confirm={asked} reply={r!r} stretch={len(hit)}")

    r, e = turn("remind me in 45 minutes to drink water", source="voice")
    active = state.reminders.list_active()
    hit = [a for a in active if "water" in json.dumps(a, default=str).lower()]
    record("reminder-create (voice, no confirm needed)", bool(hit) and not asks(r), f"reply={r!r} water={len(hit)}")

    r, e = turn("remind me in 50 minutes to call the bank")
    pending_ask = asks(r)
    r2, e2 = turn("what is the capital of France?")
    record("new-question-while-confirm-pending-is-answered", any_in(r2, ["paris"]),
           f"confirm_asked={pending_ask} first={r!r} second={r2!r}")
    bank = [a for a in state.reminders.list_active() if "bank" in json.dumps(a, default=str).lower()]
    record("unconfirmed-action-not-executed", not bank, f"bank_reminders={len(bank)}")

    convo = Path(config.DATA_DIR) / "conversation.jsonl"
    rows = [json.loads(x) for x in convo.read_text(encoding="utf-8").splitlines() if x.strip()] if convo.exists() else []
    roles = {r.get("role") for r in rows}
    record("conversation-persisted-both-roles", {"user"} <= roles and len(roles) >= 2,
           f"rows={len(rows)} roles={sorted(roles)}")

elif PHASE == "restart":
    record("memory-survives-restart", bool(facts_with("teal")), f"facts_with_teal={len(facts_with('teal'))}")
    r, e = turn("what is my favourite colour?")
    record("memory-retrieve-after-restart", any_in(r, ["teal"]) and e is None, f"reply={r!r} err={e}")
    record("preference-survives-restart", bool(facts_with("short")), f"prefs={len(facts_with('short'))}")
    active = state.reminders.list_active()
    stretch = [a for a in active if "stretch" in json.dumps(a, default=str).lower()]
    water = [a for a in active if "water" in json.dumps(a, default=str).lower()]
    record("reminders-survive-restart", bool(stretch) and bool(water), f"active={len(active)} stretch={len(stretch)} water={len(water)}")
    r, e = turn("what were we talking about a moment ago?")
    record("conversation-continuity-after-restart",
           any_in(r, ["eiffel", "tower", "teal", "colour", "color", "stretch", "remind", "france", "paris", "water"]) and e is None,
           f"reply={r!r} err={e}")
    r, e = turn("what time is it")
    record("local-command-after-restart", bool(r) and e is None, f"reply={r!r}")

OUT.parent.mkdir(parents=True, exist_ok=True)
prev = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"results": [], "latencies": []}
prev["results"] += results
prev["latencies"] += [dict(phase=PHASE, **x) for x in latencies]
prev.setdefault("brain", {})[PHASE] = brain
try:
    local_brain.stop()
except Exception as exc:
    print("brain stop failed:", exc, flush=True)
OUT.write_text(json.dumps(prev, indent=2), encoding="utf-8")
print(f"{PHASE}: {sum(r['ok'] for r in results)}/{len(results)} passed", flush=True)
os._exit(0)
