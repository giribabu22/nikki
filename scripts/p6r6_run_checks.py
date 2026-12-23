"""Run existing validation commands with isolated, uniquely owned test output."""
from pathlib import Path
import json
import os
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts/perf/p6r6/revalidation"


def main():
    name = sys.argv[1]
    args = sys.argv[2:]
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HF_HUB_OFFLINE="1",
               TRANSFORMERS_OFFLINE="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    if args[0] == "pytest":
        args = ["-m", "pytest", *args[1:], "-p", "no:cacheprovider",
                f"--basetemp={ROOT / '.codex-tmp' / ('p6r6-review-' + uuid.uuid4().hex)}",
                f"--junitxml={OUT / (name + '.xml')}"]
    started = time.time()
    with (OUT / (name + ".log")).open("w", encoding="utf-8") as log:
        proc = subprocess.run([sys.executable, *args], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    result = {"command": [sys.executable, *args], "returncode": proc.returncode,
              "elapsed_s": time.time() - started, "started_epoch": started}
    (OUT / (name + ".run.json")).write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result))
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
