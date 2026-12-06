"""Shared file-tidying skill (A5): executes parsed FileGoals safely using
`nikki.agent.files` so every change is inside allowed roots and undoable."""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

from nikki.agent import files
from nikki.automation.file_goal import FileGoal

_DATED_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}_")


def run(goal: FileGoal, *, folders: Optional[Iterable[str]] = None) -> tuple[bool, str, dict]:
    if goal.kind == "undo":
        ok, msg = files.undo_last()
        return ok, msg, {"undone": ok}

    if goal.kind == "rename_by_date":
        found = files.find_files(goal.source_folder, goal.pattern, folders=folders)
        renamed = 0
        for item in found["items"]:
            name = item["name"]
            if _DATED_PREFIX.match(name):
                continue
            stamp = datetime.fromtimestamp(float(item["mtime"])).strftime("%Y-%m-%d")
            files.rename_file(item["path"], f"{stamp}_{name}", folders=folders)
            renamed += 1
        return True, f"Renamed {renamed} file(s) in {goal.source_folder} by date.", {"count": renamed, "verified": True}

    if goal.kind == "move":
        found = files.find_files(goal.source_folder, goal.pattern, folders=folders)
        moved = 0
        dest = goal.target_folder or f"{goal.source_folder}/Sorted"
        for item in found["items"]:
            files.move_any(item["path"], dest, folders=folders)
            moved += 1
        return True, f"Moved {moved} file(s) to {dest}.", {"count": moved, "destination": dest, "verified": True}

    if goal.kind == "tidy":
        found = files.find_files(goal.source_folder, "*", folders=folders)
        moved = 0
        for item in found["items"]:
            p = Path(item["path"])
            ext = p.suffix.lstrip(".").upper() or "Other"
            dest = f"{goal.source_folder}/{ext}"
            files.move_any(item["path"], dest, folders=folders)
            moved += 1
        return True, f"Organized {moved} file(s) in {goal.source_folder}.", {"count": moved, "verified": True}

    return False, "I don't know how to run that file goal.", {}
