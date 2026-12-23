import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(r"C:\Users\durga\Desktop\my-world\nikki")
PY = REPO / ".venv" / "Scripts" / "python.exe"
MODE = sys.argv[1]

if MODE == "child":
    scratch = Path(sys.argv[2])
    os.environ["NIKKI_DATA_DIR"] = str(scratch / "data")
    sys.path.insert(0, str(REPO))
    from nikki.core import config, keystore

    assert Path(config.DATA_DIR).resolve() == (scratch / "data").resolve()
    keystore.ENV_PATH = scratch / ".env"
    from nikki.ai.semantic_memory import SemanticMemoryStore

    store = SemanticMemoryStore()
    print("READY", flush=True)
    i = 0
    while True:
        store.remember("note", f"kill probe fact number {i}")
        i += 1
        if i % 25 == 0:
            print("WROTE", i, flush=True)

if MODE == "check":
    scratch = Path(sys.argv[2])
    os.environ["NIKKI_DATA_DIR"] = str(scratch / "data")
    sys.path.insert(0, str(REPO))
    from nikki.core import config, keystore

    assert Path(config.DATA_DIR).resolve() == (scratch / "data").resolve()
    keystore.ENV_PATH = scratch / ".env"
    from nikki.ai.semantic_memory import SemanticMemoryStore
    from nikki.core.db import Database, default_path

    db = Database(default_path())
    integrity = db.query("PRAGMA integrity_check")
    fts = db.query("INSERT INTO memories_fts(memories_fts) VALUES('integrity-check')") if db.query(
        "SELECT name FROM sqlite_master WHERE name='memories_fts'") else "no fts"
    rows = db.query("SELECT COUNT(*) AS n FROM memories")[0]["n"]
    db.close()
    store = SemanticMemoryStore()
    facts = [f for f in store.all_facts() if "kill probe fact" in json.dumps(f, default=str)]
    store.remember("note", "written after the crash")
    after = [f for f in SemanticMemoryStore().all_facts() if "written after the crash" in json.dumps(f, default=str)]
    print(json.dumps({"db": str(default_path()), "integrity": integrity, "fts_integrity": str(fts)[:80],
                      "memory_rows": rows, "facts_visible": len(facts), "write_after_crash_ok": bool(after)}))
    sys.exit(0)

results = []
for kill_after in (1.5, 3.0, 4.5):
    scratch = Path(tempfile.mkdtemp(prefix="p6r6-kill-"))
    (scratch / "data").mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("NIKKI_")}
    child = subprocess.Popen([str(PY), __file__, "child", str(scratch)], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, env=env, text=True)
    first = child.stdout.readline().strip()
    time.sleep(kill_after)
    subprocess.run(["taskkill", "/F", "/PID", str(child.pid)], capture_output=True)
    child.wait(10)
    wrote = [ln for ln in child.stdout.read().splitlines() if ln.startswith("WROTE")]
    chk = subprocess.run([str(PY), __file__, "check", str(scratch)], capture_output=True, text=True, env=env)
    last = chk.stdout.strip().splitlines()[-1] if chk.stdout.strip() else chk.stderr[-400:]
    results.append({"kill_after_s": kill_after, "child_first_line": first, "last_progress": wrote[-1] if wrote else None,
                    "check": json.loads(last) if last.startswith("{") else last, "scratch": str(scratch)})
    print(json.dumps(results[-1]), flush=True)
Path(sys.argv[2]).write_text(json.dumps(results, indent=2))
