import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
data = tempfile.mkdtemp(prefix="p6r6-uia-")
os.environ["NIKKI_DATA_DIR"] = data
sys.path.insert(0, str(ROOT))
from nikki.core import config  # noqa: E402

assert Path(config.DATA_DIR).resolve() == Path(data).resolve()
from nikki.agent import apps  # noqa: E402

for i in range(2):
    t0 = time.perf_counter()
    snap = apps.app_snapshot()
    dt = time.perf_counter() - t0
    print(f"run{i}: app_snapshot {dt:.2f}s foreground_app={snap.get('foreground_app')!r} "
          f"controls={len(snap.get('controls') or [])} elements={len(snap.get('elements') or [])} ok={snap.get('ok')}")
