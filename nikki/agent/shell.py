"""Safe, confined shell command classifier and runner for Nikki's agent."""
from __future__ import annotations

import os
import re
import shlex
import subprocess
from pathlib import Path
from typing import Optional

from nikki.agent import files
from nikki.core.child_env import child_env
from nikki.core.redact import redact_text

MAX_OUTPUT_CHARS = 4000
_DEFAULT_TIMEOUT_S = 30
_MIN_TIMEOUT_S = 0.05
_MAX_TIMEOUT_S = 300.0
DEFAULT_SANDBOX_IMAGE = "nikki-sandbox:latest"
SANDBOX_CONTAINER_NAME = "nikki-sandbox"
SANDBOX_WORKDIR = "/workspace"
_SANDBOX_MODES = frozenset({"local", "docker"})
_SANDBOX_IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,254}$")

_RISK_RANK = {
    "read": 0,
    "build_test": 1,
    "system": 2,
    "forbidden": 3,
}

# Patterns hard-blocked regardless of quoting or chaining.
_FORBIDDEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Recursive/forced rm targeting root, home, wildcard, system dirs, or --no-preserve-root
    re.compile(
        r"(?:^|[;&|`(\s])rm\s+(?:-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r|--recursive\s+--force|--force\s+--recursive)"
        r"(?:\s+[^\n;&|]*?)?(?:\s+(?:[/\\]+\*?|\*|~(?:/\*?)?|\.\.?|\$home|%userprofile%|[a-z]:\\?\*?|/(?:bin|boot|dev|etc|home|lib|opt|proc|root|sbin|sys|usr|var|System)\b))(?:\s|$|[;|&)])",
        re.IGNORECASE,
    ),
    re.compile(r"\brm\b[^\n;&|]*--no-preserve-root\b", re.IGNORECASE),
    # Windows recursive delete/rmdir on drive root or system paths
    re.compile(
        r"(?:^|[;&|(\s])(?:del|erase|rd|rmdir)\b[^\n;&|]*(?:/s|/q|/f)[^\n;&|]*"
        r"(?:[a-z]:\\(?:\s|$|\*)|\\windows\b|\\system32\b|\\program\s+files\b)",
        re.IGNORECASE,
    ),
    # PowerShell Remove-Item -Recurse on drive root or system paths
    re.compile(
        r"\b(?:remove-item|ri)\b[^\n;&|]*-recurse[^\n;&|]*(?:[a-z]:\\(?:\s|$|\*)|\\windows\b|\\system32\b)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:^|[;&|(\s])(?:remove-item|ri|rm|del|erase|rd|rmdir)\b[^\n;&|]*?(?:\s|['\"])"
        r"(?:[a-z]:[\\/]+users(?:[\\/]+[^\\/\s'\";&|]+)?|~|\$home|\$env:userprofile|%userprofile%"
        r"|[a-z]:[\\/]+program\s*files(?:\s*\(x86\))?)[\\/]*\*?['\"]?(?=\s|$|[;&|)])",
        re.IGNORECASE,
    ),
    # Disk format / partitioning / boot configuration / shadow copy deletion
    re.compile(
        r"(?:^|[;&|]\s*|cmd(?:\.exe)?\s+/c\s+)format(?:\.com|\.exe)?(?:\s+[a-z]:|\s+/[a-z]|\s*$)",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:diskpart|bcdedit)\b", re.IGNORECASE),
    re.compile(r"\b(?:vssadmin|wbadmin)\s+delete\b", re.IGNORECASE),
    re.compile(r"\bcipher\s+/w\b", re.IGNORECASE),
    # Registry modification, user/account manipulation, service tampering, shutdown
    re.compile(r"\breg(?:\.exe)?\s+(?:delete|add|import|restore)\b|\bregedit\b", re.IGNORECASE),
    re.compile(r"\bnet1?\s+(?:user|localgroup|group|accounts|share)\b", re.IGNORECASE),
    re.compile(r"(?:^|[;&|]\s*)sc(?:\.exe)?\s+(?:delete|create|config|stop)\b", re.IGNORECASE),
    re.compile(r"\b(?:shutdown|restart-computer|stop-computer|logoff)\b", re.IGNORECASE),
    re.compile(r"\b(?:takeown|icacls|cacls)\b", re.IGNORECASE),
    # PowerShell Invoke-Expression / iex and encoded commands
    re.compile(r"\b(?:invoke-expression|iex)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:powershell|pwsh)(?:\.exe)?\b[^\n;&|]*\s-(?:e|ec|en|enc|enco|encod|encode|encoded|encodedcommand)\b",
        re.IGNORECASE,
    ),
    # Remote download piped into a shell / interpreter
    re.compile(
        r"\b(?:curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)\b[^\n;]*\|\s*"
        r"(?:sh|bash|zsh|dash|ksh|cmd(?:\.exe)?|powershell(?:\.exe)?|pwsh(?:\.exe)?|python[23]?|node|iex|invoke-expression)\b",
        re.IGNORECASE,
    ),
    # POSIX privilege escalation, raw block device / filesystem wipe, fork bomb, reverse shells
    re.compile(r"\b(?:sudo|runas|mkfs(?:\.[a-z0-9]+)?)\b", re.IGNORECASE),
    re.compile(r"(?:^|[;&|\s])dd\s+if=", re.IGNORECASE),
    re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"),
    re.compile(r"/dev/(?:tcp|udp)/", re.IGNORECASE),
    re.compile(r"\bchmod\s+(?:-r\s+)?(?:777|a\+rwx)\s+/", re.IGNORECASE),
    re.compile(r"\bchown\s+-r\s+[^\n;&|]+\s+/(?:\s|$)", re.IGNORECASE),
)

_READ_COMMANDS = frozenset({
    "ls", "dir", "pwd", "get-location", "get-childitem", "get-content",
    "cat", "head", "tail", "type", "more", "findstr", "rg", "grep",
    "select-string", "tree", "wc", "stat", "file", "which", "where",
    "where.exe", "echo", "write-output", "hostname", "whoami",
})

_GIT_READ_SUBCOMMANDS = frozenset({
    "status", "diff", "log", "show", "rev-parse", "ls-files", "describe", "shortlog",
})

_PYTHON_BUILD_TEST_MODULES = frozenset({
    "pytest", "unittest", "mypy", "ruff", "flake8", "pyright", "py_compile", "compileall",
})

_DIRECT_BUILD_TEST_TOOLS = frozenset({
    "pytest", "py.test", "jest", "vitest", "tsc", "eslint", "ruff",
    "mypy", "pyright", "flake8", "isort",
})

_NPM_BUILD_TEST_SCRIPTS = frozenset({
    "test", "build", "lint", "typecheck", "check", "format:check",
})

_NPX_BUILD_TEST_TOOLS = frozenset({
    "jest", "vitest", "tsc", "eslint", "nest", "pytest",
})

_SAFE_REDIRECT_RE = re.compile(r"(?:^|\s)[12]?&?>&?[12](?:\s|$)")
_WRITE_REDIRECT_RE = re.compile(r"(?<![12&])>>?(?!&[12])")
_ENV_INSPECT_RE = re.compile(r"(?i)(?:\benv:|%[A-Za-z_][A-Za-z0-9_]*%)")


def _cap_output(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        text = value.decode("utf-8", errors="replace")
    else:
        text = str(value)
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    suffix = "\n...[truncated]"
    return text[: MAX_OUTPUT_CHARS - len(suffix)] + suffix


def _split_segments(command: str) -> list[str]:
    """Split a command line into top-level chained/piped segments, respecting quotes."""
    segments: list[str] = []
    buf: list[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if ch == "\\" and not in_single and i + 1 < n:
            buf.append(ch)
            buf.append(command[i + 1])
            i += 2
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
            i += 1
            continue
        if not in_single and not in_double:
            if ch in (";", "\n", "\r"):
                seg = "".join(buf).strip()
                if seg:
                    segments.append(seg)
                buf.clear()
                i += 1
                continue
            if ch in ("&", "|"):
                if i + 1 < n and command[i + 1] == ch:
                    seg = "".join(buf).strip()
                    if seg:
                        segments.append(seg)
                    buf.clear()
                    i += 2
                    continue
                if ch == "|":
                    seg = "".join(buf).strip()
                    if seg:
                        segments.append(seg)
                    buf.clear()
                    i += 1
                    continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        segments.append(tail)
    return segments


def _has_unquoted_subshell_or_redirect(segment: str) -> bool:
    in_single = False
    in_double = False
    i = 0
    n = len(segment)
    while i < n:
        ch = segment[i]
        if ch == "\\" and not in_single and i + 1 < n:
            i += 2
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            i += 1
            continue
        if not in_single:
            if ch == "`" or (ch == "$" and i + 1 < n and segment[i + 1] == "("):
                return True
        if not in_single and not in_double and ch == ">":
            # Allow stderr-to-stdout or stdout-to-stderr merges like 2>&1
            if i > 0 and segment[i - 1] in ("1", "2") and segment[i : i + 3] in (">&1", ">&2"):
                i += 3
                continue
            if segment[i : i + 3] in (">&1", ">&2"):
                i += 3
                continue
            return True
        i += 1
    return False


def _tokenize(segment: str) -> list[str]:
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


_PYTEST_COLLECT_SAFE_FLAGS = frozenset({
    "--collect-only", "--co", "--quiet", "--verbose", "--no-header", "--no-summary",
    "--noconftest", "--pyargs", "--strict-markers", "--strict-config",
})
_PYTEST_COLLECT_VALUE_FLAGS = frozenset({
    "-k", "-m", "-r", "--ignore", "--ignore-glob", "--deselect", "--tb", "--color",
})


def _is_pytest_collect_only(lower_args: list[str]) -> bool:
    """Return True if pytest args only collect tests without running or modifying state."""
    has_collect_only = False
    i = 0
    n = len(lower_args)
    while i < n:
        arg = lower_args[i]
        if arg in ("--collect-only", "--co"):
            has_collect_only = True
            i += 1
            continue
        if arg in _PYTEST_COLLECT_SAFE_FLAGS:
            i += 1
            continue
        if arg.startswith("-") and not arg.startswith("--") and len(arg) > 1 and set(arg[1:]) <= {"q", "v"}:
            i += 1
            continue
        flag_name, sep, _ = arg.partition("=")
        if flag_name in _PYTEST_COLLECT_VALUE_FLAGS:
            if sep:
                i += 1
                continue
            if i + 1 >= n:
                return False
            i += 2
            continue
        if (arg.startswith("-k") or arg.startswith("-m") or arg.startswith("-r")) and len(arg) > 2:
            i += 1
            continue
        if arg.startswith("-"):
            return False
        i += 1
    return has_collect_only


def _classify_segment(segment: str) -> str:
    if _has_unquoted_subshell_or_redirect(segment):
        return "system"
    if _ENV_INSPECT_RE.search(segment):
        return "system"
    tokens = _tokenize(segment)
    if not tokens:
        return "read"

    cmd = Path(tokens[0]).name.lower()
    if cmd.endswith(".exe") or cmd.endswith(".cmd") or cmd.endswith(".bat"):
        cmd_stem = cmd.rsplit(".", 1)[0]
    else:
        cmd_stem = cmd
    args = tokens[1:]
    lower_args = [a.lower() for a in args]

    if cmd_stem in _READ_COMMANDS:
        return "read"

    if cmd_stem == "find":
        if any(a in ("-delete", "-exec", "-execdir", "-ok", "-okdir") for a in lower_args):
            return "system"
        return "read"

    if cmd_stem == "git":
        if not lower_args:
            return "read"
        if lower_args[0] in ("--version", "-v", "--help", "-h"):
            return "read"
        sub = next((a for a in lower_args if not a.startswith("-")), "")
        if sub in _GIT_READ_SUBCOMMANDS:
            return "read"
        if sub == "branch":
            if any(a in ("-d", "-D", "-m", "-M", "--delete", "--move", "-c", "-C", "--copy") for a in args):
                return "system"
            return "read"
        if sub == "remote" and (len(lower_args) == 1 or "-v" in lower_args or "show" in lower_args):
            return "read"
        if sub == "tag" and not any(a in ("-d", "-a", "-s", "-f") for a in lower_args):
            return "read"
        return "system"

    if cmd_stem in ("python", "python3", "py"):
        if lower_args in (["--version"], ["-v"], ["-V"]):
            return "read"
        if len(lower_args) >= 2 and lower_args[0] == "-m" and lower_args[1] in _PYTHON_BUILD_TEST_MODULES:
            if lower_args[1] == "pytest" and _is_pytest_collect_only(lower_args[2:]):
                return "read"
            return "build_test"
        return "system"

    if cmd_stem in ("node", "npm", "npx", "pnpm", "yarn", "tsc", "pytest", "py.test", "ruff"):
        if lower_args in (["--version"], ["-v"]):
            return "read"

    if cmd_stem in ("pytest", "py.test") and _is_pytest_collect_only(lower_args):
        return "read"

    if cmd_stem in _DIRECT_BUILD_TEST_TOOLS:
        return "build_test"

    if cmd_stem == "ruff":
        if not lower_args or lower_args[0] == "check" or "--check" in lower_args:
            return "build_test"
        return "system"

    if cmd_stem in ("black", "isort", "prettier"):
        return "build_test" if "--check" in lower_args else "system"

    if cmd_stem == "nest":
        return "build_test" if (lower_args and lower_args[0] in ("build", "info")) else "system"

    if cmd_stem == "pip":
        if lower_args and lower_args[0] in ("list", "show", "freeze", "check"):
            return "read"
        return "system"

    if cmd_stem in ("npm", "pnpm", "yarn"):
        if not lower_args:
            return "read"
        sub = lower_args[0]
        if sub in ("list", "ls", "view", "info", "outdated", "--version", "-v"):
            return "read"
        if sub in ("test", "t"):
            return "build_test"
        if cmd_stem in ("pnpm", "yarn") and sub in _NPM_BUILD_TEST_SCRIPTS:
            return "build_test"
        if sub == "run" and len(lower_args) >= 2:
            script = lower_args[1]
            if script in _NPM_BUILD_TEST_SCRIPTS or script.startswith("test:") or script.startswith("lint:"):
                return "build_test"
        return "system"

    if cmd_stem == "npx":
        if lower_args:
            tool = Path(lower_args[0]).name.lower()
            if tool in _NPX_BUILD_TEST_TOOLS:
                if tool == "nest" and (len(lower_args) < 2 or lower_args[1] != "build"):
                    return "system"
                return "build_test"
        return "system"

    if cmd_stem == "cargo" and lower_args and lower_args[0] in ("test", "check", "build", "clippy"):
        return "build_test"
    if cmd_stem == "go" and lower_args and lower_args[0] in ("test", "vet", "build"):
        return "build_test"
    if cmd_stem == "make" and (not lower_args or lower_args[0] in ("test", "check", "build")):
        return "build_test"

    return "system"


def classify_shell_command(command: str) -> str:
    """Classify a shell command as 'read', 'build_test', 'system', or 'forbidden'."""
    text = str(command or "").strip()
    if not text or "\x00" in text:
        return "forbidden"

    for pattern in _FORBIDDEN_PATTERNS:
        if pattern.search(text):
            return "forbidden"

    segments = _split_segments(text)
    if not segments:
        return "forbidden"

    worst = "read"
    for seg in segments:
        tier = _classify_segment(seg)
        if _RISK_RANK[tier] > _RISK_RANK[worst]:
            worst = tier
        if worst == "forbidden":
            return "forbidden"
    return worst


def _allowed_shell_roots() -> list[Path]:
    return files.editable_roots()


def _resolve_confined_cwd(cwd: str) -> tuple[Optional[Path], str]:
    roots = _allowed_shell_roots()
    if not str(cwd or "").strip():
        # Prefer configured project roots first, then any existing allowed root.
        for candidate in [*files.project_roots(), *roots]:
            if candidate.is_dir():
                return candidate, ""
        return None, "No existing allowed folder or project root is available."

    raw = Path(str(cwd).strip()).expanduser()
    if not raw.is_absolute():
        raw = files.home() / str(cwd).strip().replace("\\", "/").strip("/")

    if raw.is_symlink():
        try:
            target = raw.readlink()
            target_path = target if target.is_absolute() else (raw.parent / target)
            target_resolved = target_path.resolve(strict=False)
        except OSError:
            return None, f"Working directory symlink '{raw.name}' cannot be resolved safely."
        if not any(files._inside(target_resolved, r) for r in roots):
            return None, "Working directory symlink escapes allowed folders and project roots."

    try:
        resolved = raw.resolve(strict=True)
    except (OSError, RuntimeError):
        return None, f"Working directory does not exist: {cwd}"

    if not resolved.is_dir():
        return None, f"Working directory is not a folder: {cwd}"
    if any(part.lower() == ".git" for part in resolved.parts):
        return None, "Working directory cannot be inside .git."
    if not any(files._inside(resolved, r) for r in roots):
        return None, "Working directory is outside allowed folders and project roots."
    return resolved, ""


def shell_sandbox() -> str:
    """Return the configured default shell execution sandbox ('local' or 'docker')."""
    return "docker" if os.getenv("NIKKI_AGENT_SANDBOX", "").strip().lower() == "docker" else "local"


def sandbox_image() -> tuple[Optional[str], str]:
    """Return the validated Docker sandbox image name or an error message."""
    raw = os.getenv("NIKKI_SANDBOX_IMAGE", "").strip()
    if not raw:
        return DEFAULT_SANDBOX_IMAGE, ""
    if not _SANDBOX_IMAGE_RE.fullmatch(raw):
        return None, f"Invalid NIKKI_SANDBOX_IMAGE value: {raw!r}."
    return raw, ""


def build_docker_command(
    command: str,
    cwd: Path,
    *,
    image: str = DEFAULT_SANDBOX_IMAGE,
    container_name: str = SANDBOX_CONTAINER_NAME,
    use_exec: bool = False,
) -> list[str]:
    """Build a hardened, shell=False Docker invocation for running a command in nikki-sandbox."""
    env_flags = [
        "-e", "CI=true",
        "-e", "FORCE_COLOR=0",
        "-e", "NO_COLOR=1",
    ]
    if use_exec:
        return [
            "docker",
            "exec",
            "-u", "10001:10001",
            "-w", SANDBOX_WORKDIR,
            *env_flags,
            container_name,
            "/bin/sh",
            "-c",
            str(command),
        ]
    return [
        "docker",
        "run",
        "--rm",
        "--init",
        "--label", f"nikki.service={container_name}",
        "--user", "10001:10001",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true",
        "--memory", "1024m",
        "--cpus", "2",
        "--pids-limit", "256",
        "--add-host", "host.docker.internal:host-gateway",
        "-w", SANDBOX_WORKDIR,
        "-v", f"{cwd}:{SANDBOX_WORKDIR}",
        *env_flags,
        image,
        "/bin/sh",
        "-c",
        str(command),
    ]


def _error_result(cwd: str, error: str, *, timed_out: bool = False, stdout: object = "", stderr: object = "") -> dict:
    return {
        "ok": False,
        "exit_code": -1,
        "stdout": _cap_output(redact_text(stdout.decode("utf-8", errors="replace") if isinstance(stdout, bytes) else str(stdout))) if stdout is not None else "",
        "stderr": _cap_output(redact_text(stderr.decode("utf-8", errors="replace") if isinstance(stderr, bytes) else str(stderr))) if stderr is not None else "",
        "cwd": cwd,
        "timed_out": timed_out,
        "verified": False,
        "error": redact_text(error) if error else "",
    }


def shell_exec(
    command: str,
    *,
    cwd: str = "",
    timeout_s: int = _DEFAULT_TIMEOUT_S,
    sandbox: Optional[str] = None,
) -> dict:
    """Execute a shell command confined to allowed folders/project roots."""
    tier = classify_shell_command(command)
    if tier == "forbidden":
        return _error_result(str(cwd or ""), "Command is forbidden by safety policy.")

    mode = shell_sandbox() if sandbox is None or not str(sandbox).strip() else str(sandbox).strip().lower()
    if mode not in _SANDBOX_MODES:
        return _error_result(str(cwd or ""), f"Unsupported sandbox mode '{sandbox}'. Expected 'local' or 'docker'.")

    resolved_cwd, cwd_err = _resolve_confined_cwd(cwd)
    if resolved_cwd is None:
        return _error_result(str(cwd or ""), cwd_err)

    try:
        timeout = max(_MIN_TIMEOUT_S, min(_MAX_TIMEOUT_S, float(timeout_s)))
    except (TypeError, ValueError):
        timeout = float(_DEFAULT_TIMEOUT_S)

    env = child_env(nikki_settings=False, extra={"CI": "true", "FORCE_COLOR": "0", "NO_COLOR": "1"})
    if mode == "docker":
        image, image_err = sandbox_image()
        if image is None:
            return _error_result(str(resolved_cwd), image_err)
        target: object = build_docker_command(str(command), resolved_cwd, image=image)
        use_shell = False
    else:
        target = str(command)
        use_shell = True

    try:
        proc = subprocess.run(
            target,
            shell=use_shell,
            cwd=str(resolved_cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        return _error_result(
            str(resolved_cwd),
            f"Command timed out after {timeout_s}s.",
            timed_out=True,
            stdout=exc.stdout,
            stderr=exc.stderr,
        )
    except OSError as exc:
        return _error_result(str(resolved_cwd), f"Failed to execute command: {redact_text(str(exc))}")

    stdout = _cap_output(redact_text(proc.stdout) if proc.stdout is not None else "")
    stderr = _cap_output(redact_text(proc.stderr) if proc.stderr is not None else "")
    exit_code = int(proc.returncode)
    ok = exit_code == 0
    return {
        "ok": ok,
        "exit_code": exit_code,
        "stdout": stdout,
        "stderr": stderr,
        "cwd": str(resolved_cwd),
        "timed_out": False,
        "verified": ok,
        "error": "" if ok else f"Command exited with code {exit_code}.",
    }
