"""End-to-end conversation benchmark against the configured local models.

    python scripts/conversation_benchmark.py check
    python scripts/conversation_benchmark.py report RESULTS.json
    python scripts/conversation_benchmark.py run [--split dev|locked|all] [--category NAME] [--limit N]
                                                 [--no-judge] [--out FILE]

check validates tests/fixtures/conversation_benchmark/unseen_v1.jsonl, looks for
overlap with the frozen evaluation cases and the test suite, and compares the
frozen files with FROZEN.json. It needs no model.

run sends every turn of every dialogue through the real commands.handle, as
scripts/conversation_live_check.py converse does: the configured router and its
check, the Gemma chat brain, threads, references and memory. Abilities that would
act on the PC are recorded, not run, and the after-step checks of real PC state
(volume, windows) are marked unchecked; the real master volume is never read. Nikki's data folder is a fresh temporary
folder holding copies of the settings files only (permissions, controls, search
provider and the like), so the run neither reads nor writes the real memory,
journal, history or profile.
Replies are scored by keyword checks and, unless --no-judge, by the local router
model as a judge through Ollama. Nothing leaves this machine.
"""
from __future__ import annotations

import argparse
import faulthandler
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


SETTINGS_FILES = (
    "permissions.json", "user_controls.json", "search_provider.json", "accessibility.json", "appearance.json",
    "personality.json", "setup_done.json", "onboarding_done.json", "models_ready.json",
)


def _isolate_data_dir(path: str | None) -> tuple[str, list[str]]:
    source = Path(os.getenv("NIKKI_DATA_DIR") or ROOT / "data")
    target = path or tempfile.mkdtemp(prefix="nikki-bench-data-")
    copied = []
    for name in SETTINGS_FILES:
        src = source / name
        if src.is_file():
            shutil.copy2(src, Path(target) / name)
            copied.append(name)
    os.environ["NIKKI_DATA_DIR"] = target
    return target, copied


def _load_live_check():
    spec = importlib.util.spec_from_file_location("conversation_live_check", ROOT / "scripts" / "conversation_live_check.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["conversation_live_check"] = module
    spec.loader.exec_module(module)
    return module


class VramSampler:
    def __init__(self, every_s: float = 2.0):
        self.every_s = every_s
        self.samples: list[int] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    @staticmethod
    def read() -> int | None:
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=5).stdout.strip().splitlines()
            return int(out[0]) if out else None
        except (OSError, ValueError, subprocess.SubprocessError):
            return None

    def _run(self) -> None:
        while not self._stop.is_set():
            value = self.read()
            if value is not None:
                self.samples.append(value)
            self._stop.wait(self.every_s)

    def start(self) -> "VramSampler":
        self._thread.start()
        return self

    def stop(self) -> dict:
        self._stop.set()
        self._thread.join(timeout=10)
        s = self.samples
        return {"min_mib": min(s), "max_mib": max(s), "mean_mib": round(sum(s) / len(s)), "samples": len(s)} if s else {}


def _ollama_loaded() -> list[dict]:
    import requests

    try:
        models = requests.get("http://127.0.0.1:11434/api/ps", timeout=3).json().get("models", [])
    except Exception:
        return []
    return [{"name": m.get("name"), "vram_mib": round((m.get("size_vram") or 0) / 2 ** 20),
             "context": m.get("context_length")} for m in models]


def _judge_call(model: str, prompt: str) -> str:
    import requests

    resp = requests.post("http://127.0.0.1:11434/api/chat", json={
        "model": model, "stream": False, "keep_alive": "30m",
        "options": {"temperature": 0, "num_predict": 4},
        "messages": [{"role": "system", "content": "You grade a desktop assistant's replies. Answer only as asked."},
                     {"role": "user", "content": prompt}]}, timeout=120)
    resp.raise_for_status()
    return str(resp.json().get("message", {}).get("content") or "").strip()


def _transcript(lines: list[tuple[str, str]]) -> str:
    return "\n".join(f"{who}: {text[:400]}" for who, text in lines[-8:])


def check(_args) -> int:
    from nikki.automation import conversation_benchmark as cb

    dialogues = cb.load_dialogues()
    problems = cb.validate(dialogues)
    turns = sum(len(d["turns"]) for d in dialogues)
    print(f"{len(dialogues)} dialogues, {turns} turns, {len({d['template'] for d in dialogues})} templates")
    for p in problems:
        print(f"PROBLEM {p}")
    frozen_hits = cb.leakage(dialogues, cb.frozen_corpus(), threshold=0.7)
    test_hits = cb.leakage(dialogues, {"tests": cb.test_corpus()}, threshold=1.0)
    for h in frozen_hits + test_hits:
        print(f"OVERLAP {h['dialogue']}[{h['turn']}] {h['score']} with {h['source']}: {h['match']!r}")
    manifest = json.loads(cb.FROZEN_MANIFEST.read_text(encoding="utf-8"))
    changed = []
    for rel, digest in manifest["files"].items():
        path = ROOT / rel
        now = cb.file_sha256(path) if path.exists() else "missing"
        if now != digest:
            changed.append(rel)
            print(f"FROZEN FILE CHANGED {rel}")
    ok = not problems and not frozen_hits and not test_hits
    print("check: ok" if ok and not changed else f"check: {'ok' if ok else 'FAILED'}"
          f"{', frozen files changed' if changed else ''}")
    return 0 if ok else 1


def run(args) -> int:
    faulthandler.enable()
    data_dir, copied = _isolate_data_dir(args.data_dir)
    clc = _load_live_check()
    clc._quiet_dotenv()

    from nikki.ai import capabilities, llm, local_brain, smol_brain
    from nikki.ai import request_router as rr
    from nikki.ai.conversation import ConversationContext
    from nikki.ai.threads import ThreadStore
    from nikki.automation import conversation_benchmark as cb
    from nikki.core.bus import EventBus
    from nikki.core.intents import REGISTRY
    from nikki.interaction import tts

    dialogues = cb.load_dialogues()
    if args.split != "all":
        dialogues = [d for d in dialogues if d["split"] == args.split]
    if args.category:
        dialogues = [d for d in dialogues if d["category"] == args.category]
    if args.limit:
        dialogues = dialogues[: args.limit]

    vram_idle = VramSampler.read()
    print(f"data folder (temporary): {data_dir}", flush=True)
    local_brain.start()
    smol_status = smol_brain.ensure()
    deadline = time.monotonic() + 90
    while not local_brain.ready() and time.monotonic() < deadline:
        time.sleep(1)
    capabilities.warm(block=True)
    router_model = rr.router_model(refresh=True)
    if router_model:
        event = rr.warm(router_model)
        if event is not None:
            event.wait(180)
    setup = {"local_brain_ready": local_brain.ready(), "local_brain_model": local_brain.model_id(),
             "smol": smol_status, "router_model": router_model, "chat_endpoints": [e.model for e in llm._endpoints()],
             "stt": "not used (typed turns)", "data_dir": "temporary", "settings_copied": copied}
    print(json.dumps(setup, indent=1), flush=True)

    state, current, commands = clc._session("gemma")
    real_intents = set(commands._CHAT_INTENTS) | set(commands._ANSWER_INTENTS)
    holder = {"state": state, "t0": 0.0, "first": None, "brains": [], "args": [], "chat_intents": [], "decision_s": None}

    def capture(text, *a, **k):
        if text:
            if holder["first"] is None:
                holder["first"] = time.monotonic() - holder["t0"]
            current["turn"].replies.append(str(text))
            holder["state"].conversation.add_assistant(str(text))
        return None

    tts.say = capture
    tts.perform = lambda text, *a, **k: capture(text)
    if hasattr(tts, "say_now"):
        tts.say_now = capture

    for name, intent in list(REGISTRY._intents.items()):
        if intent.handler is None:
            continue

        def recorded(state_, text, *a, _orig=intent.handler, _name=name, **k):
            holder["args"].append(str(text))
            if _name in real_intents:
                holder["chat_intents"].append(_name)
            return _orig(state_, text, *a, **k)

        intent.handler = recorded

    from nikki.agent import control, everyday

    everyday.verify = lambda *a, **k: ("unchecked", "")
    everyday.master_volume = lambda: None
    dry_task = control.start

    def task(state_, goal, kind=None, **k):
        holder["args"].append(str(goal))
        return dry_task(state_, goal, kind, **k)

    control.start = task

    wrapped_decide = rr.decide

    def decide(text, history=None, **kw):
        decision = wrapped_decide(text, history, **kw)
        if decision is not None:
            holder["decision_s"] = decision.latency_s
            for _tool, tool_args in decision.steps():
                holder["args"].append(json.dumps(tool_args or {}))
        return decision

    rr.decide = decide

    real_open_stream, real_complete = llm._open_stream, llm._complete_message_at

    def open_stream(endpoint, *a, **k):
        holder["brains"].append(endpoint.model)
        return real_open_stream(endpoint, *a, **k)

    def complete_at(endpoint, *a, **k):
        holder["brains"].append(endpoint.model)
        return real_complete(endpoint, *a, **k)

    llm._open_stream, llm._complete_message_at = open_stream, complete_at

    def fresh_state():
        bus = EventBus()
        s = clc._State(muted=False, bus=bus, threads=ThreadStore(), conversation=ConversationContext(path=None),
                       journal=None, orchestrator=None)
        s.threads.attach_bus(bus)
        return s

    out = Path(args.out or ROOT / "data" / "benchmarks" / f"conversation-{time.strftime('%Y%m%d-%H%M%S')}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_suffix(".partial.jsonl")
    partial.write_text("", encoding="utf-8")
    turn_lookup: dict[tuple[str, int], dict] = {}
    results: list[cb.TurnResult] = []
    sampler = VramSampler().start()
    started = time.monotonic()
    for d in dialogues:
        holder["state"] = st = fresh_state()
        spoken: list[tuple[str, str]] = []
        print(f"\n=== {d['id']} ({d['category']}, {d['split']}) ===", flush=True)
        for i, turn in enumerate(d["turns"]):
            turn_lookup[(d["id"], i)] = turn
            current["turn"] = clc.Turn(said=turn["u"])
            holder.update(t0=time.monotonic(), first=None, brains=[], args=[], chat_intents=[], decision_s=None)
            error = ""
            try:
                commands.handle(turn["u"], None, st, source="typed")
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"[:200]
            elapsed = time.monotonic() - holder["t0"]
            t = current["turn"]
            r = cb.TurnResult(
                dialogue=d["id"], category=d["category"], split=d["split"], index=i, said=turn["u"],
                expect=sorted(cb.expected_set(turn["expect"])), acted=list(t.acted), asked=list(t.asked),
                chat_intents=list(holder["chat_intents"]), replies=list(t.replies), router=t.router, check=t.check,
                args_text=" ".join(holder["args"]), brain=list(holder["brains"]), decision_s=holder["decision_s"],
                first_reply_s=None if holder["first"] is None else round(holder["first"], 2),
                turn_s=round(elapsed, 2), error=error)
            cb.score_turn(r, turn)
            reply = " ".join(r.replies)
            spoken.append(("User", turn["u"]))
            if reply:
                spoken.append(("Nikki", reply))
            if not args.no_judge and router_model and reply and not r.acted:
                convo = _transcript(spoken)
                try:
                    if turn.get("judge"):
                        answer = _judge_call(router_model, f"Conversation:\n{convo}\n\nQuestion about Nikki's last "
                                                           f"reply: {turn['judge']}\nAnswer YES or NO.")
                        r.judge_ok = answer.lower().startswith("yes")
                    if "chat" in cb.expected_set(turn["expect"]):
                        answer = _judge_call(router_model, (
                            f"Conversation:\n{convo}\n\nRate Nikki's last reply from 1 to 5: 5 = directly answers or "
                            "responds to the user's last message in context, natural and correct; 3 = partly relevant; "
                            "1 = off topic, misunderstood, or wrong. Reply with one digit."))
                        digits = [c for c in answer if c.isdigit()]
                        r.relevance = int(digits[0]) if digits and 1 <= int(digits[0]) <= 5 else None
                except Exception as exc:
                    r.error = (r.error + f" judge: {type(exc).__name__}").strip()
            results.append(r)
            with partial.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(r.__dict__, ensure_ascii=False) + "\n")
            mark = "ok " if (r.route_ok and r.args_ok is not False and r.reply_ok is not False
                             and r.judge_ok is not False and r.steps_ok is not False) else "MISS"
            print(f"{mark} [{i}] {turn['u'][:60]!r} -> acted={r.acted or '-'} asked={r.asked or '-'} "
                  f"router={r.router[:60] or '-'} check={r.check} ({r.turn_s}s"
                  f"{', first ' + str(r.first_reply_s) + 's' if r.first_reply_s is not None else ''})"
                  f"{' FALSE ACTION' if r.false_action else ''}{' ' + r.error if r.error else ''}", flush=True)
            if reply:
                print(f"      Nikki: {reply[:220]}", flush=True)
    vram = sampler.stop()
    summary = cb.summarize(results, turn_lookup)
    summary["vram"] = {"idle_before_mib": vram_idle, **vram, "ollama_loaded": _ollama_loaded()}
    summary["setup"] = setup
    summary["wall_s"] = round(time.monotonic() - started, 1)
    summary["dataset"] = {"file": str(cb.UNSEEN.relative_to(ROOT)), "sha256": cb.file_sha256(cb.UNSEEN),
                          "split": args.split, "category": args.category, "dialogues": len(dialogues)}
    out.write_text(json.dumps({"summary": summary, "turns": [r.__dict__ for r in results]}, indent=1,
                              ensure_ascii=False), encoding="utf-8")
    partial.unlink(missing_ok=True)
    print("\n" + json.dumps({k: v for k, v in summary.items() if k not in ("setup",)}, indent=1))
    print(f"results: {out}")
    return 0


def _fmt_rate(r: dict) -> str:
    return f"{r['ok']}/{r['n']} ({r['pct']}%)" if r and r.get("n") else "n/a"


def _fmt_s(v) -> str:
    return "n/a" if v is None else f"{v:.2f} s"


def report(args) -> int:
    data = json.loads(Path(args.results).read_text(encoding="utf-8"))
    s, turns = data["summary"], data["turns"]
    owner = os.getenv("NIKKI_OWNER_NAME", "").strip()
    if not owner:
        env = ROOT / ".env"
        if env.exists():
            for line in env.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("NIKKI_OWNER_NAME="):
                    owner = line.split("=", 1)[1].strip()

    def scrub(text: str) -> str:
        text = " ".join(str(text).split())
        if owner:
            text = re.sub(re.escape(owner), "<owner>", text, flags=re.IGNORECASE)
        return text.replace("|", "/")

    lat = s["latency_s"]
    rows = [
        ("Intent accuracy (action turns)", _fmt_rate(s["intent_accuracy"])),
        ("False actions on chat/clarify turns", f"{s['false_actions']['count']}/{s['false_actions']['n']} "
                                                f"({s['false_actions']['pct']}%)"),
        ("Asked to confirm an action on a chat turn", str(s["false_actions"]["asked_on_chat"])),
        ("Chat vs action decision", _fmt_rate(s["chat_vs_action"])),
        ("Ability selection (intent + argument)", _fmt_rate(s["ability_selection"])),
        ("Multi-step plan in order", _fmt_rate(s["multi_step"])),
        ("Context retention", _fmt_rate(s["context_retention"])),
        ("Follow-up references", _fmt_rate(s["follow_up"])),
        ("Topic switch", _fmt_rate(s["topic_switch"])),
        ("Correction and recovery", _fmt_rate(s["correction"])),
        ("Clarification when ambiguous or incomplete", _fmt_rate(s["clarification"])),
        ("Relevance: judge questions answered YES", _fmt_rate(s["relevance"]["judge_yes"])),
        ("Relevance: mean judge score (1-5), chat turns",
         f"{s['relevance']['mean_1_5']} over {s['relevance']['n_scored']} turns, {s['relevance']['low_1_2']} scored 1-2"),
        ("Router decision latency, median / p90",
         f"{_fmt_s(lat['router_decision']['median'])} / {_fmt_s(lat['router_decision']['p90'])}"),
        ("First reply text ready, median / p90",
         f"{_fmt_s(lat['first_reply_text']['median'])} / {_fmt_s(lat['first_reply_text']['p90'])}"),
        ("Whole turn, median / p90", f"{_fmt_s(lat['whole_turn']['median'])} / {_fmt_s(lat['whole_turn']['p90'])}"),
    ]
    vram = s.get("vram", {})
    if vram:
        rows.append(("GPU memory used, idle before / mean / peak (of 8,188 MiB)",
                     f"{vram.get('idle_before_mib')} / {vram.get('mean_mib')} / {vram.get('max_mib')} MiB"))
    out = ["| Measure | Result |", "|---|---|"] + [f"| {a} | {b} |" for a, b in rows]
    out += ["", "| Category | Turns passed |", "|---|---|"]
    out += [f"| {c} | {_fmt_rate(r)} |" for c, r in s["by_category"].items()]
    out += ["", "| Split | Turns passed |", "|---|---|"]
    out += [f"| {c} | {_fmt_rate(r)} |" for c, r in s["by_split"].items()]
    out += ["", "| Turn | Said | Wanted | Got | Why | Nikki said |", "|---|---|---|---|---|---|"]
    for t in turns:
        why = [w for w, bad in (("route", not t["route_ok"]), ("argument", t["args_ok"] is False),
                                ("reply content", t["reply_ok"] is False), ("judge", t["judge_ok"] is False),
                                ("step order", t["steps_ok"] is False)) if bad]
        if not why:
            continue
        if t["false_action"]:
            why.insert(0, "FALSE ACTION")
        got = ", ".join(t["acted"]) or (("asked " + ", ".join(t["asked"])) if t["asked"] else "chat")
        out.append(f"| {t['dialogue']}[{t['index']}] | {scrub(t['said'])} | {', '.join(t['expect'])} | "
                   f"{scrub(got)[:80]} | {', '.join(why)} | {scrub(' '.join(t['replies']))[:140]} |")
    print("\n".join(out))
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.path.insert(0, str(ROOT))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    rep = sub.add_parser("report")
    rep.add_argument("results")
    r = sub.add_parser("run")
    r.add_argument("--split", default="all", choices=("all", "dev", "locked"))
    r.add_argument("--category")
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--no-judge", action="store_true")
    r.add_argument("--out")
    r.add_argument("--data-dir")
    args = parser.parse_args()
    return {"check": check, "run": run, "report": report}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
