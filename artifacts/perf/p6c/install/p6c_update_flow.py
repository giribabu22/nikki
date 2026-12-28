import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

data_dir, installer_new, installer_old, install_dir = (Path(a) for a in sys.argv[1:5])
os.environ["NIKKI_DATA_DIR"] = str(data_dir)
sys.path.insert(0, r"C:\Users\durga\Desktop\my-world\nikki")
from nikki.core import config  # noqa: E402

assert Path(config.DATA_DIR).resolve() == data_dir.resolve(), config.DATA_DIR
assert "scratchpad" in str(config.DATA_DIR)
from nikki.core import updater  # noqa: E402

assert updater.UPDATER_STATE_FILE.parent.resolve() == data_dir.resolve()


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def silent(cmd):
    rc = subprocess.run([*cmd, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER",
                         f"/DIR={install_dir}", f"/LOG={data_dir.parent.parent.parent / 'setup_inapp_update.log'}"]).returncode
    if rc != 0:
        raise OSError(f"installer rc={rc}")


updater._update_state({"current_version": "4.1.1",
                       "installers": {"4.1.1": {"path": str(installer_old), "sha256": sha(installer_old)}}})
info = updater.UpdateInfo("4.2.2", "https://example.invalid/Nikki_Setup.exe", sha(installer_new))
record = updater.start_update(installer_new, info, current_version="4.1.1", launch=silent)
manifest = updater.verify_backup(Path(record["backup_dir"]))
print(json.dumps({"backup_dir": record["backup_dir"], "backup_files": len(manifest["files"]),
                  "backup_has_secrets": "secrets.json" in manifest["files"],
                  "backup_has_db": "nikki.db" in manifest["files"],
                  "marker": (data_dir / updater.PENDING_UPDATE_NAME).is_file()}))
