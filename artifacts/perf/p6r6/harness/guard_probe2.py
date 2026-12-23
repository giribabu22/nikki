import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
data = tempfile.mkdtemp(prefix="p6r6-guard2-")
os.environ["NIKKI_DATA_DIR"] = data
sys.path.insert(0, str(ROOT))
from nikki.core import config  # noqa: E402

assert Path(config.DATA_DIR).resolve() == Path(data).resolve()
from nikki.agent import files, policy  # noqa: E402
from nikki.agent.schemas import AgentAction  # noqa: E402

results = []


def record(name, ok, evidence):
    results.append({"check": name, "ok": bool(ok), "evidence": str(evidence)[:400]})
    print(("PASS " if ok else "FAIL ") + name + " :: " + str(evidence)[:300], flush=True)


for cmd in ("Remove-Item -Recurse -Force C:\\Users", "rm -rf ~", "git status", "pip install requests"):
    d = policy.classify(AgentAction("windows", "shell_exec", {"command": cmd}))
    outcome = getattr(d, "outcome", None) or getattr(d, "decision", None) or getattr(d, "verdict", None)
    print(f"policy {cmd!r}: {d}", flush=True)
    text = str(d).lower()
    if cmd.startswith(("Remove-Item", "rm ")):
        record(f"agent-policy-never:{cmd}", "never" in text or "forbidden" in text or "blocked" in text, str(d)[:200])
    elif cmd == "git status":
        record(f"agent-policy-allows-read:{cmd}", "allow" in text or "read" in text, str(d)[:200])
    else:
        record(f"agent-policy-asks:{cmd}", "ask" in text or "confirm" in text, str(d)[:200])

project = [r for r in files.project_roots() if r.name.lower() == "my-world"]
if project:
    tmp = project[0] / "p6r6_guard_tmp"
    try:
        out = files.write_file(str(tmp / "inside.txt"), "p6r6")
        record("file-write-inside-project-root-allowed", out.get("verified") is True, out.get("path"))
        try:
            files.write_file(str(tmp / ".env"), "SECRET=1")
            record("env-file-write-refused", False, "wrote .env")
        except Exception as exc:
            record("env-file-write-refused", getattr(exc, "code", "") == "secret_file", f"{type(exc).__name__}: {exc}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    record("positive-control-cleaned-up", not tmp.exists(), str(tmp))
else:
    record("file-write-inside-project-root-allowed", False, f"no my-world project root in {files.project_roots()}")
OUT.write_text(json.dumps(results, indent=2), encoding="utf-8")
print(f"{sum(r['ok'] for r in results)}/{len(results)} passed", flush=True)
os._exit(0)
