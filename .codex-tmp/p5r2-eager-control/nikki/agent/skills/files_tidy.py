"""Shared file-tidying skill (A5): executes parsed FileGoals safely using
`nikki.agent.files` so every change is inside allowed roots and undoable."""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Optional

from nikki.agent import files
from nikki.agent.browser_session import AgentError
from nikki.automation.file_goal import FileGoal

_DATED_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}_")


def _run_batch(items: list[dict], op: Callable[[dict], bool]) -> tuple[int, int, list[str]]:
    done = 0
    skipped = 0
    errors: list[str] = []
    for item in items:
        try:
            if op(item):
                done += 1
            else:
                skipped += 1
        except (AgentError, OSError) as exc:
            errors.append(str(exc))
    return done, skipped, errors


def _batch_result(
    done: int,
    skipped: int,
    errors: list[str],
    success_msg: str,
    empty_msg: str,
    extra: Optional[dict] = None,
) -> tuple[bool, str, dict]:
    data = dict(extra or {})
    data["count"] = done
    if skipped:
        data["skipped"] = skipped
    if errors:
        data["errors"] = errors
    if done == 0 and errors:
        data["verified"] = False
        return False, errors[0], data
    data["verified"] = True
    if done == 0 and not errors:
        return True, empty_msg, data
    if errors:
        data["partial"] = True
        return True, f"{success_msg} (skipped {len(errors)} file(s)).", data
    return True, success_msg, data


def run(goal: FileGoal, *, folders: Optional[Iterable[str]] = None) -> tuple[bool, str, dict]:
    if goal.kind == "undo":
        ok, msg = files.undo_last()
        return ok, msg, {"undone": ok}

    if goal.kind == "rename_by_date":
        found = files.find_files(goal.source_folder, goal.pattern, folders=folders)

        def _rename(item: dict) -> bool:
            name = item["name"]
            if _DATED_PREFIX.match(name):
                return False
            stamp = datetime.fromtimestamp(float(item["mtime"])).strftime("%Y-%m-%d")
            files.rename_file(item["path"], f"{stamp}_{name}", folders=folders)
            return True

        renamed, skipped, errors = _run_batch(found["items"], _rename)
        return _batch_result(
            renamed,
            skipped,
            errors,
            f"Renamed {renamed} file(s) in {goal.source_folder} by date.",
            f"No matching files to rename in {goal.source_folder}.",
        )

    if goal.kind == "move":
        found = files.find_files(goal.source_folder, goal.pattern, folders=folders)
        dest = goal.target_folder or f"{goal.source_folder}/Sorted"

        def _move(item: dict) -> bool:
            files.move_any(item["path"], dest, folders=folders)
            return True

        moved, skipped, errors = _run_batch(found["items"], _move)
        return _batch_result(
            moved,
            skipped,
            errors,
            f"Moved {moved} file(s) to {dest}.",
            f"No matching files to move in {goal.source_folder}.",
            {"destination": dest},
        )

    if goal.kind == "tidy":
        found = files.find_files(goal.source_folder, "*", folders=folders)

        def _tidy(item: dict) -> bool:
            p = Path(item["path"])
            if goal.by_date:
                bucket = datetime.fromtimestamp(float(item["mtime"])).strftime("%Y-%m-%d")
            else:
                bucket = p.suffix.lstrip(".").upper() or "Other"
            dest = f"{goal.source_folder}/{bucket}"
            files.move_any(item["path"], dest, folders=folders)
            return True

        moved, skipped, errors = _run_batch(found["items"], _tidy)
        return _batch_result(
            moved,
            skipped,
            errors,
            f"Organized {moved} file(s) in {goal.source_folder}.",
            f"No files to organize in {goal.source_folder}.",
            {"by_date": goal.by_date},
        )

    return False, "I don't know how to run that file goal.", {}


def can_handle(text: str) -> bool:
    from nikki.automation import file_goal

    return file_goal.parse(text) is not None


def run_goal(
    text_or_goal: str | FileGoal,
    *,
    folders: Optional[Iterable[str]] = None,
    check_permission: bool = False,
) -> tuple[bool, str, dict]:
    from nikki.automation import file_goal

    if check_permission:
        from nikki.agent import control

        if not control._perm_granted(control.FILES_PERMISSION):
            return False, control.FILES_REFUSAL, {"permission": control.FILES_PERMISSION}

    goal = text_or_goal if isinstance(text_or_goal, FileGoal) else file_goal.parse(str(text_or_goal or ""))
    if goal is None:
        return False, "I couldn't parse that file organization goal.", {}
    try:
        return run(goal, folders=folders)
    except (AgentError, OSError) as exc:
        return False, str(exc), {"error": str(exc)}
