"""Clean Windows runner helper for the Phase 6 install matrix (.github/workflows/p6-clean-install.yml).

Every mode that writes refuses to run outside GitHub Actions, so it can never
touch a developer's real Nikki data folder.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SYNTHETIC_KEY = "sk-p6ci-SYNTHETIC-not-a-real-key-0123456789"
WRITE_MODES = {"seed", "drift", "update"}


def _require_ci(mode: str) -> None:
    if mode in WRITE_MODES and os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit(f"{mode} writes user data and only runs on a GitHub Actions runner")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seed(db_path: Path) -> dict:
    con = sqlite3.connect(db_path)
    now = time.time()
    con.execute("INSERT OR REPLACE INTO memories (id, content, predicate, value, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?)", ("p6ci-seed-1", "favourite mug is blue", "favourite mug", "blue", now, now))
    con.execute("INSERT OR REPLACE INTO episodic_memories (id, kind, content, created_at) VALUES (?,?,?,?)",
                ("p6ci-seed-2", "note", "installed the old version for the p6 ci test", now))
    rows = [
        ("p6ci-pending", "water the plants", "once", "pending", now + 86400, None),
        ("p6ci-recurring", "drink water", "recurring", "pending", now + 3600, 3600.0),
        ("p6ci-done", "call the bank", "once", "acknowledged", now - 3600, None),
    ]
    for rid, what, kind, status, due, repeat in rows:
        con.execute("INSERT OR REPLACE INTO reminders (id, what, kind, status, due_at, original_due_at, "
                    "repeat_seconds, dedupe_key, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (rid, what, kind, status, due, due, repeat, rid, now, now))
    con.commit()
    con.close()
    return count(db_path)


def drift(db_path: Path) -> dict:
    con = sqlite3.connect(db_path)
    cols = [r[1] for r in con.execute("PRAGMA table_info(reminders)")]
    dropped = False
    if "retry_anchor" in cols:
        con.execute("ALTER TABLE reminders DROP COLUMN retry_anchor")
        dropped = True
    con.commit()
    con.close()
    return {"dropped_retry_anchor": dropped, **count(db_path)}


def count(db_path: Path) -> dict:
    con = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                            "AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '%fts%'")]
        seed1 = con.execute("SELECT content FROM memories WHERE id='p6ci-seed-1'").fetchone()
        seed2 = con.execute("SELECT content FROM episodic_memories WHERE id='p6ci-seed-2'").fetchone()
        reminders = {r[0]: {"status": r[1], "kind": r[2]} for r in
                     con.execute("SELECT id, status, kind FROM reminders WHERE id LIKE 'p6ci-%' "
                                 "OR parent_id LIKE 'p6ci-%'")}
        cols = [r[1] for r in con.execute("PRAGMA table_info(reminders)")]
        versions = {r[0]: r[1] for r in con.execute("SELECT component, version FROM schema_versions")}
        return {
            "integrity": con.execute("PRAGMA integrity_check").fetchone()[0],
            "seed_found": bool(seed1 and seed1[0] == "favourite mug is blue" and seed2),
            "reminders": reminders,
            "reminders_seeded_intact": {"p6ci-pending", "p6ci-recurring", "p6ci-done"} <= set(reminders),
            "reminders_has_retry_anchor": "retry_anchor" in cols,
            "schema_versions": versions,
            "tables": len(tables),
        }
    finally:
        con.close()


def update(data_dir: Path, new_setup: Path, old_setup: Path, old_version: str, new_version: str) -> dict:
    os.environ["NIKKI_DATA_DIR"] = str(data_dir)
    sys.path.insert(0, str(REPO))
    from nikki.core import config

    assert Path(config.DATA_DIR).resolve() == data_dir.resolve(), config.DATA_DIR
    from nikki.core import updater

    def launch(cmd):
        rc = subprocess.run([*cmd, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER",
                             f"/LOG={data_dir.parent / 'setup_inapp_update.log'}"]).returncode
        if rc != 0:
            raise OSError(f"installer rc={rc}")

    updater._update_state({"current_version": old_version,
                           "installers": {old_version: {"path": str(old_setup), "sha256": _sha(old_setup)}}})
    info = updater.UpdateInfo(new_version, "https://example.invalid/Nikki_Slim_Setup.exe", _sha(new_setup))
    record = updater.start_update(new_setup, info, current_version=old_version, launch=launch)
    manifest = updater.verify_backup(Path(record["backup_dir"]))
    return {"backup_dir": record["backup_dir"], "backup_files": len(manifest["files"]),
            "backup_has_secrets": "secrets.json" in manifest["files"],
            "backup_has_db": "nikki.db" in manifest["files"],
            "marker": (data_dir / updater.PENDING_UPDATE_NAME).is_file()}


def secret(store: Path) -> dict:
    import tempfile

    os.environ["NIKKI_DATA_DIR"] = tempfile.mkdtemp(prefix="p6ci-")
    sys.path.insert(0, str(REPO))
    from nikki.core import keystore

    value = keystore.get_secret(keystore.API_KEY, store)
    raw = store.read_text(encoding="utf-8") if store.is_file() else ""
    return {"store_exists": store.is_file(), "decrypts_to_synthetic": value == SYNTHETIC_KEY,
            "store_has_plaintext": SYNTHETIC_KEY in raw}


def scan(root: Path) -> dict:
    hits = []
    needles = (SYNTHETIC_KEY.encode(), SYNTHETIC_KEY.encode("utf-16-le"), SYNTHETIC_KEY[:20].encode())
    scanned = 0
    for p in root.rglob("*"):
        if not p.is_file() or p.name in (".env", "secrets.json") or ".env.pre_rollback" in p.name:
            continue
        try:
            data = p.read_bytes()
        except OSError:
            continue
        scanned += 1
        if any(n in data for n in needles):
            hits.append(str(p.relative_to(root)))
    return {"scanned": scanned, "files_with_secret": hits}


def main(argv: list[str]) -> int:
    mode = argv[0]
    _require_ci(mode)
    if mode == "seed":
        out = seed(Path(argv[1]))
    elif mode == "drift":
        out = drift(Path(argv[1]))
    elif mode == "count":
        out = count(Path(argv[1]))
    elif mode == "update":
        out = update(Path(argv[1]), Path(argv[2]), Path(argv[3]), argv[4], argv[5])
    elif mode == "secret":
        out = secret(Path(argv[1]))
    elif mode == "scan":
        out = scan(Path(argv[1]))
    elif mode == "key":
        out = {"key": SYNTHETIC_KEY}
    else:
        raise SystemExit(f"unknown mode {mode}")
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
