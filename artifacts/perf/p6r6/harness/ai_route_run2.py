import os
import runpy
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(r"C:\Users\durga\Desktop\my-world\nikki")
scratch = Path(tempfile.mkdtemp(prefix="p6r6-airoute2-"))
(scratch / "data").mkdir()
for name in ("permissions.json", "setup_done.json", "onboarding_done.json", "profile.json"):
    src = REPO / "data" / name
    if src.exists():
        shutil.copy2(src, scratch / "data" / name)
os.environ["NIKKI_DATA_DIR"] = str(scratch / "data")
sys.path.insert(0, str(REPO))
from nikki.core import config, keystore

assert Path(config.DATA_DIR).resolve() == (scratch / "data").resolve()
keystore.ENV_PATH = scratch / ".env"
config.WRITABLE_ROOT = scratch
sys.argv = [str(REPO / "scripts" / "ai_route_eval.py"), *sys.argv[1:]]
runpy.run_path(sys.argv[0], run_name="__main__")
