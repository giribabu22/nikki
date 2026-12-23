"""Measure isolated, silent 2D/3D startup without models or real user settings.

Uses the existing performance probes and unchanged ready/lag boundaries.
Only the child process tree created by this script is stopped.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

import psutil

import perf_baseline as perf

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts/perf/p6r6/revalidation"


def main():
    mode = sys.argv[1]
    blockers = perf.live_blockers()
    if blockers:
        raise SystemExit("Live validation blocked: " + "; ".join(blockers))
    fixture = Path(tempfile.mkdtemp(prefix="nikki-p6r6-fixture-"))
    (fixture / ".env").write_text("", encoding="utf-8")
    keys = ("win_control", "browser_tabs", "browser_agent", "personal_info", "files_read",
            "files_write", "comms_send", "mic_access", "camera_access", "screen_inspection", "network_lookup")
    (fixture / "permissions.json").write_text(json.dumps({"prompted": True, "permissions": dict.fromkeys(keys, False)}))
    for name in ("setup_done.json", "onboarding_done.json"):
        (fixture / name).write_text('{"done": true}')
    (fixture / "appearance.json").write_text(json.dumps({"avatar_mode": mode, "avatar_3d_model": "michelle"}))
    tree = perf.prepare_tree(ROOT, link_models=False, env_file=fixture / ".env", data_dir=fixture)
    # Keep this unique tree as evidence; no stale-tree sweeps or model unloading.
    before = perf.fingerprint_user_files()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("NIKKI_", "PYTHONPATH"))}
    env.pop("QT_QPA_PLATFORM", None)
    env.update(perf.PRIVACY_ENV)
    env.update(perf.MEASURE_ENV)
    env.update(perf.LIGHTWEIGHT_ENV)
    env.update({"NIKKI_SILENT_MODE": "true", "NIKKI_EMBED_MODEL": "off",
                "NIKKI_DATA_DIR": str(tree.root / "data"),
                "NIKKI_WRITABLE_ROOT": str(tree.root),
                "NIKKI_PERF_PROBE": str(tree.scratch / "probe.jsonl"),
                "NIKKI_PERF_WATCH": ",".join(perf.WATCHED_MODULES),
                "NIKKI_PERF_LAG_S": "0.25", "NIKKI_PERF_STACK_S": "0.1"})
    t0 = time.time()
    env["NIKKI_PERF_T0"] = repr(t0)
    proc = subprocess.Popen([sys.executable, str(tree.root / "_perf_boot.py")], cwd=tree.root,
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    lines = []

    def read():
        for raw in iter(proc.stdout.readline, b""):
            lines.append((round(time.time() - t0, 3), raw.decode("utf-8", errors="replace").rstrip()))

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    samples, previous = [], {}
    try:
        child = psutil.Process(proc.pid)
        while proc.poll() is None and time.time() - t0 < 65:
            samples.append(perf.sample_tree(child, previous, True, t0, []))
            time.sleep(1)
    finally:
        stopped = perf._kill_tree(proc.pid)
        reader.join(10)
    probe = tree.scratch / "probe.jsonl"
    rows = [json.loads(line) for line in probe.read_text(encoding="utf-8").splitlines()] if probe.exists() else []
    result = perf.analyze_live(lines, samples, [], rows, 45, 0.1)
    result.update({"mode": mode, "profile": "synthetic silent low; all permissions denied; no models",
                   "elapsed_s": time.time() - t0, "stopped_processes": stopped,
                   "scratch": str(tree.scratch), "safety": perf.diff_fingerprints(before, perf.fingerprint_user_files()),
                   "limits": "Single run; concurrent regression-suite load; no live voice, model, or GPU throughput validation."})
    (OUT / f"fresh_live_{mode}.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (OUT / f"fresh_live_{mode}.log").write_text("\n".join(f"{t} {line}" for t, line in lines), encoding="utf-8")
    print(json.dumps({"milestones": result["milestones"], "metrics": result["metrics"], "safety": result["safety"]}))


if __name__ == "__main__":
    main()
