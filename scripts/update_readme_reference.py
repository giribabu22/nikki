"""Regenerate the reference sections of README.md from the code itself, so
they can't drift from what the app actually does:

  commands  every spoken phrase and menu feature (commands.HELP_SECTIONS /
            MENU_HELP_SECTIONS -- the same lists the in-app Help shows)
  actions   every avatar action, when she does it, and the clip each 3D
            model plays for it (avatar_3d._ACTIONS)
  modes     the Behavior Director's modes (director.PROFILES)
  voices    which voice each avatar speaks in (tts.VOICES)
  modules   every module under nikki/, from its own docstring

Each lives between <!-- BEGIN:name --> and <!-- END:name --> markers in
README.md; everything else in the file is left alone.

Run:  python scripts/update_readme_reference.py   (--check: exit 1 if stale)
"""
from __future__ import annotations

import argparse
import ast
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
sys.path.insert(0, str(ROOT))
# Importing the app must not touch the real data folder.
os.environ.setdefault("NIKKI_DATA_DIR", tempfile.mkdtemp(prefix="nikki-docs-"))

from nikki.automation.commands import HELP_SECTIONS, MENU_HELP_SECTIONS  # noqa: E402
from nikki.avatar import avatar_3d, director  # noqa: E402
from nikki.interaction import tts  # noqa: E402
from nikki.ui import ui_avatar_3d  # noqa: E402

# When each pet action happens -- the one hand-written part (the code
# decides these in many places; this is the plain-words summary).
ACTION_WHEN = {
    "idle": "standing around; her resting pose for most moods",
    "walk": "wandering to a new spot, following your cursor",
    "run": "chasing your cursor (play)",
    "dance": "music is playing, \"Hold a pose > Dance\", the DANCE activity",
    "sit_down": "settling in after a walk, resting, keeping you company (once -- then she stays seated)",
    "sitting": "seated: resting, on top of your window, while music/video plays",
    "stand_up": "getting up after a sit (once)",
    "wave": "hello / goodbye, waving at her with your hand",
    "cheer": "you won a game, you finished something, a line said excitedly",
    "bow": "a little flourish after an idle remark",
    "thank_you": "you praised or thanked her",
    "tease": "playful teasing, catching your cursor",
    "sad": "being ignored (a sulk), a sad line",
    "apology": "making up after she was grumpy with you",
    "stretch": "waking up, a stretch/yawn moment",
    "sleepy": "napping (you're away / OS idle, \"good night\")",
    "shocked": "a startled reaction",
    "grumpy": "after being teased (grumpy mood)",
    "turn": "a glance over her shoulder, turning around",
    "dead": "Quick Draw -- you got her!",
    "talk": "the start of a line that has no gesture of its own",
}
MODEL_COLUMNS = [("michelle", "Michelle"), ("robot", "Robot"), ("human", "CloneX*"), ("girl", "Anime Nikki*")]


def _commands() -> str:
    out = ["### Voice commands", "", "Tap her (or press **Ctrl+Alt+N**) and say any of these.", ""]
    for title, phrases in HELP_SECTIONS:
        out.append(f"<details><summary><b>{title}</b> ({len(phrases)})</summary>\n")
        out += [f"- \"{p}\"" for p in phrases]
        out.append("\n</details>\n")
    out += ["### Right-click menu", ""]
    for title, items in MENU_HELP_SECTIONS:
        out.append(f"<details><summary><b>{title}</b></summary>\n")
        out += [f"- {item}" for item in items]
        out.append("\n</details>\n")
    return "\n".join(out).rstrip()


def _actions() -> str:
    head = "| Action | When she does it | " + " | ".join(name for _, name in MODEL_COLUMNS) + " |"
    rows = [head, "|" + "---|" * (2 + len(MODEL_COLUMNS))]
    for action, when in ACTION_WHEN.items():
        clips = []
        for key, _name in MODEL_COLUMNS:
            table = avatar_3d._ACTIONS[key]
            clip = table.get(action)
            if action == "talk" and clip is None:
                clips.append("(glow only)")
            elif action == "turn":
                clips.append("turns her body")
            else:
                clip = clip or table["idle"]
                ends = clip in avatar_3d._SELF_ENDING[key]
                clips.append(f"`{clip}`" + (" once" if ends else ""))
        rows.append(f"| `{action}` | {when} | " + " | ".join(clips) + " |")
    rows += ["", "\\* not in the public repo (see THIRD_PARTY_NOTICES.md) -- used when installed locally.",
             "\"once\" = plays once, then she goes back to her resting pose."]
    return "\n".join(rows)


def _modes() -> str:
    rows = ["| Mode (highest priority first) | Nikki is... | Looks at | Fidgets | May wander | Idle remarks |", "|---|---|---|---|---|---|"]
    look_words = {"user": "you (eye contact)", "cursor": "your cursor", "near_cursor": "your cursor when it's near",
                  "ahead": "where she's going", "down": "down"}
    for mode in director.MODE_ORDER:
        p = director.PROFILES[mode]
        fidget = "--" if p.fidget_s is None else f"every {p.fidget_s[0]:.0f}-{p.fidget_s[1]:.0f}s: {', '.join(p.fidgets)}"
        rows.append(f"| `{mode}` | {p.label} | {look_words[p.look]} | {fidget} | {'yes' if p.wander else 'no'} | {'yes' if p.quips else 'no'} |")
    return "\n".join(rows)


def _voices() -> str:
    users = {}
    for model, voice in ui_avatar_3d._MODEL_VOICES.items():
        users.setdefault(voice, []).append(dict(avatar_3d.MODELS)[model])
    users.setdefault(tts.DEFAULT_VOICE, []).append("every 2D skin")
    rows = [
        "| Voice | Worn by | Kokoro voice (default) | OmniVoice design (opt-in) | OmniVoice saved to |",
        "|---|---|---|---|---|",
    ]
    for name, voice in tts.VOICES.items():
        extra = " + metallic robot effect" if voice.effect == "robot" else ""
        pitch = "" if voice.kokoro_pitch == 1.0 else f", pitch x{voice.kokoro_pitch:g}"
        rows.append(
            f"| `{name}` | {', '.join(users.get(name, []))} | `{voice.kokoro}`{pitch}{extra} "
            f"| \"{voice.instruct}\"{extra} | `data/{voice.prompt_file.name}` |"
        )
    return "\n".join(rows)


def _modules() -> str:
    out = []
    for pkg in sorted(p for p in (ROOT / "nikki").iterdir() if p.is_dir() and not p.name.startswith(("_", "assets"))):
        files = sorted(f for f in pkg.glob("*.py") if f.name != "__init__.py")
        if not files:
            continue
        out += [f"<details><summary><b>nikki/{pkg.name}/</b> ({len(files)} modules)</summary>\n", "| Module | What it does |", "|---|---|"]
        for f in files:
            doc = ast.get_docstring(ast.parse(f.read_text(encoding="utf-8"))) or ""
            first = " ".join(doc.split("\n\n")[0].split())
            sentence = re.split(r"(?<=[.!?:])\s", first, maxsplit=1)[0].rstrip(":")
            sentence = re.sub(r"\s*\((?:Phase|M)\s?\d[^)]*\)", "", sentence).replace("|", "/")
            out.append(f"| [`{f.name}`](nikki/{pkg.name}/{f.name}) | {sentence} |")
        out.append("\n</details>\n")
    return "\n".join(out).rstrip()


SECTIONS = {"commands": _commands, "actions": _actions, "modes": _modes, "voices": _voices, "modules": _modules}


def render(text: str) -> str:
    for name, build in SECTIONS.items():
        pattern = re.compile(rf"(<!-- BEGIN:{name} -->\n)(?:.*?\n)?(<!-- END:{name} -->)", re.S)
        if not pattern.search(text):
            raise SystemExit(f"README.md has no <!-- BEGIN:{name} --> ... <!-- END:{name} --> markers")
        text = pattern.sub(lambda m: m.group(1) + build() + "\n" + m.group(2), text)
    return text


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="exit 1 if README.md is out of date")
    args = ap.parse_args()
    current = README.read_text(encoding="utf-8")
    updated = render(current)
    if args.check:
        if updated != current:
            print("README.md reference sections are out of date: run scripts/update_readme_reference.py")
            return 1
        return 0
    README.write_text(updated, encoding="utf-8")
    print("README.md reference sections updated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
