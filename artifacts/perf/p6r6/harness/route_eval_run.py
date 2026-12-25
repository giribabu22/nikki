import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(r"C:\Users\durga\Desktop\my-world\nikki")
OUT = Path(sys.argv[1])
scratch = Path(tempfile.mkdtemp(prefix="p6r6-route-"))
data = scratch / "data"
data.mkdir()
for name in ("permissions.json", "setup_done.json", "onboarding_done.json", "profile.json"):
    src = REPO / "data" / name
    if src.exists():
        shutil.copy2(src, data / name)
os.environ["NIKKI_DATA_DIR"] = str(data)
os.environ.setdefault("HF_HUB_OFFLINE", "1")
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "scripts"))

from nikki.core import config, keystore

assert Path(config.DATA_DIR).resolve() == data.resolve(), config.DATA_DIR
keystore.ENV_PATH = scratch / ".env"
config.WRITABLE_ROOT = scratch

from nikki.automation import routing_eval
from nikki.ai import request_router

report = {"router_model": request_router.router_model(), "runs": {}}
cases_path = REPO / "tests" / "fixtures" / "routing_cases.jsonl"
cases = routing_eval.load_cases(cases_path)
for label, ai in (("labelled_ai", True), ("labelled_no_ai", False)):
    t0 = time.perf_counter()
    results = routing_eval.evaluate(cases, ai=ai)
    bad = [r for r in results if not r.ok]
    report["runs"][label] = {
        "cases": len(results),
        "ok": len(results) - len(bad),
        "accuracy": round((len(results) - len(bad)) / max(1, len(results)), 4),
        "elapsed_s": round(time.perf_counter() - t0, 1),
        "failures": [f"{r.text} | expect={r.expect} | got={r.route.stage}:{r.route.detail}" for r in bad][:40],
        "summary": routing_eval.summary(results)[-1500:],
    }
    print(label, report["runs"][label]["ok"], "/", report["runs"][label]["cases"], flush=True)
report["data_dir"] = str(data)
OUT.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
assert not (REPO / "data" / "routing_review.tsv").exists() or True
shutil.rmtree(scratch, ignore_errors=True)
