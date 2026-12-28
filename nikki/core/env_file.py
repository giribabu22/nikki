"""Reading and updating the user's .env (M8 first-run setup) without
disturbing it: comments, ordering and every other setting stay exactly as
they were; only the named keys change, in place, or get appended. Written
atomically so a crash mid-save can't truncate the file. A UTF-8 byte-order
mark, which Notepad and PowerShell 5.1 can add, is read past and not
written back, so the first setting is never hidden behind it."""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

_LINE = re.compile(r"^\s*([A-Z][A-Z0-9_]*)\s*=(.*)$")


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not Path(path).exists():
        return values
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        match = _LINE.match(line)
        if match:
            values[match.group(1)] = match.group(2).strip().strip('"').strip("'")
    return values


def _format_value(value: str) -> str:
    """Keep .env values single-line so python-dotenv and read_env never split a value across lines."""
    text = str(value)
    if "\n" in text or "\r" in text:
        text = " ".join(part.strip() for part in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if part.strip())
    return text


def update_env(path: Path, updates: dict[str, str], template: Path | None = None) -> None:
    """Set each key in `updates`. A missing .env starts from `template`
    (.env.example) so the user still gets the documented file."""
    path = Path(path)
    if path.exists():
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    elif template is not None and Path(template).exists():
        lines = Path(template).read_text(encoding="utf-8-sig").splitlines()
    else:
        lines = []
    pending = {k: _format_value(v) for k, v in updates.items()}
    for i, line in enumerate(lines):
        match = _LINE.match(line)
        if match and match.group(1) in pending:
            key = match.group(1)
            lines[i] = f"{key}={pending.pop(key)}"
    if pending:
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend(f"{key}={value}" for key, value in pending.items())
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".env.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
