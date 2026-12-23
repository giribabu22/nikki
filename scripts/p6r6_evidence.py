"""Read-only repository/protected-data inventory for P6-R6 review."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def snapshot(out):
    import psutil

    protected = {}
    candidates = [ROOT / ".env"]
    for folder in (ROOT / "data", ROOT / "memory"):
        if folder.exists():
            candidates.extend(p for p in folder.rglob("*") if p.is_file()
                              and "models" not in p.relative_to(folder).parts)
    local = Path(os.environ.get("LOCALAPPDATA", str(ROOT)))
    candidates.extend([local / "Programs/Nikki/.env", local / "Nikki/bootstrap_done.json"])
    for path in candidates:
        key = str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)
        try:
            protected[key] = {"size": path.stat().st_size, "sha256": digest(path)} if path.exists() else {"missing": True}
        except OSError as exc:
            protected[key] = {"error": type(exc).__name__}
    commands = {
        "head": ["git", "rev-parse", "HEAD"],
        "status": ["git", "status", "--porcelain=v1", "--untracked-files=all"],
        "worktree_check": ["git", "diff", "--check"],
        "index_check": ["git", "diff", "--cached", "--check"],
    }
    git = {}
    for name, command in commands.items():
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        git[name] = {"returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr}
    result = {"protected": protected, "git": git, "host": {
        "platform": platform.platform(), "python": sys.version,
        "logical_cpus": psutil.cpu_count(), "ram_bytes": psutil.virtual_memory().total,
        "available_ram_bytes": psutil.virtual_memory().available,
    }}
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Saved {len(protected)} protected-file records; {len(git['status']['stdout'].splitlines())} Git status entries to {out}")


def junit(path):
    root = ET.parse(path).getroot()
    cases = list(root.iter("testcase"))
    failures, errors, skipped = [], [], []
    for case in cases:
        name = case.get("classname", "") + "::" + case.get("name", "")
        for tag, bucket in (("failure", failures), ("error", errors), ("skipped", skipped)):
            child = case.find(tag)
            if child is not None:
                bucket.append({"name": name, "message": child.get("message", "")})
    return {"path": str(path), "total": len(cases),
            "passed": len(cases) - len(failures) - len(errors) - len(skipped),
            "failures": failures, "errors": errors, "skipped": skipped}


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("mode", choices=("snapshot", "junit"))
    parser.add_argument("paths", nargs="+", type=Path)
    args = parser.parse_args()
    if args.mode == "snapshot":
        snapshot(args.paths[0])
    else:
        print(json.dumps([junit(path) for path in args.paths], indent=2))


if __name__ == "__main__":
    main()
