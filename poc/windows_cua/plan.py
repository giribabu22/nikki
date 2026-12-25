"""Small, deliberately closed vocabulary shared by the user and optional local planner."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PureWindowsPath

from nikki.agent import net_guard

APPS = ("Notepad", "Calculator", "File Explorer", "Settings", "Paint", "Chrome", "Edge")
EXAMPLES = (
    "list windows",
    "observe desktop",
    "open Calculator then inspect",
    "inspect Calculator then maximize then minimize then restore",
    "switch to Calculator then inspect",
    "open Paint then inspect",
    "open Settings then inspect",
    "create folder Meeting Notes",
    'open Notepad and write "Meeting at noon" and save as meeting.txt',
    'browse https://example.org then verify "Example Domain"',
)
COMMANDS = """
list windows | observe desktop | inspect | inspect APP | focus APP | open APP
minimize | maximize | restore | switch to APP
click LABEL | double click LABEL | right click LABEL | click X,Y | move to X,Y
drag X,Y to X,Y | scroll up/down at X,Y | press ctrl+s | type "TEXT"
create folder NAME | open Notepad and write "TEXT" and save as NAME.txt
browse https://example.org | fill "LABEL" with "TEXT" | click LABEL | verify "TEXT"
""".strip()


@dataclass(frozen=True)
class Step:
    verb: str
    args: tuple = ()


def valid_name(name: str) -> str:
    if (
        not re.fullmatch(r"[A-Za-z0-9][\w .-]{0,70}", name)
        or name.endswith((" ", "."))
        or PureWindowsPath(name).is_reserved()
    ):
        raise ValueError("Choose a plain name without a drive or directory.")
    return name


def parse(part: str) -> Step:
    def match(pattern):
        return re.fullmatch(pattern, part, re.I)

    if part.lower() in ("list windows", "observe desktop", "inspect", "minimize", "maximize", "restore"):
        return Step(part.lower())
    if part.lower() in ("show windows", "list open windows"):
        return Step("list windows")
    if part.lower() in ("inspect desktop", "observe screen"):
        return Step("observe desktop")
    if m := match(r"(open|launch|focus|switch to|inspect|minimize|maximize|restore) (.+)"):
        verb = {"switch to": "focus", "launch": "open"}.get(m[1].lower(), m[1].lower())
        if verb == "open":
            app = next((s for s in APPS if s.casefold() == m[2].casefold()), None)
            if not app:
                raise ValueError("Unknown launch target.")
            return Step(verb, (app,))
        return Step(verb, (m[2].strip('"'),))
    if m := match(r'(?:type|write) "([^"]+)"'):
        return Step("type", (m[1],))
    if m := match(r'fill "([^"]+)" with "([^"]+)"'):
        return Step("fill", m.groups())
    if m := match(r'create folder "?([^"]+)"?'):
        return Step("folder", (valid_name(m[1]),))
    if m := match(r"(?:browse|visit|go to) (https://\S+)"):
        ok, why = net_guard.check(m[1])
        if not ok or "@" in m[1] or "\\" in m[1]:
            raise ValueError(why or "Use a public HTTPS URL without credentials.")
        return Step("browse", (m[1],))
    if m := match(
        r"press ((?:(?:ctrl|shift|alt)\+){0,3}(?:[a-z0-9]|enter|tab|escape|space|backspace|home|end|up|down|left|right|f[1-9]))"
    ):
        return Step("press", tuple(m[1].lower().split("+")))
    point = r"(\d{1,5}),\s*(\d{1,5})"
    if m := match(rf"drag {point} to {point}"):
        return Step("drag", tuple(map(int, m.groups())))
    if m := match(rf"(move to|click|right[ -]click|double[ -]click|scroll (?:up|down) at) {point}"):
        return Step(m[1].lower().replace("-", " "), (int(m[2]), int(m[3])))
    if m := match(r'(click|double[ -]click|right[ -]click|verify) "?([^"]+)"?'):
        return Step(m[1].lower().replace("-", " "), (m[2],))
    raise ValueError(f"Unrecognized instruction {part!r}. See --help for supported phrases.")


def plan(goal: str) -> list[Step]:
    if not goal.strip() or len(goal) > 4000 or any(ord(c) < 32 for c in goal):
        raise ValueError("Use a single instruction line of up to 4000 characters.")
    parts = re.split(
        r'(?:,\s*(?:then\s+)?(?=[a-z])|\s+(?:and then|and|then)\s+)(?=(?:[^"]*"[^"]*")*[^"]*$)',
        goal.strip(),
        flags=re.I,
    )
    if len(parts) > 20:
        raise ValueError("Split this task into smaller instructions.")
    save = re.fullmatch(r'save(?: it)? as "?([^"]+\.txt)"?', parts[-1], re.I)
    steps = [parse(p) for p in (parts[:-1] if save else parts)]
    if save:
        if len(steps) != 2 or steps[0] != Step("open", ("Notepad",)) or steps[1].verb != "type":
            raise ValueError('Use open Notepad and write "TEXT" and save as NAME.txt.')
        name = valid_name(save[1])
        steps = [Step("new note", (name,)), steps[1], Step("save", (name, *steps[1].args))]
    return steps
