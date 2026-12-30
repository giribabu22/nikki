"""Developer Autonomy MCP Server for Nikki (P10 Advanced Autonomy).
Exposes safe, curated development tools: git status, test execution, error diagnosis, and editor navigation.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, List

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from nikki.core.child_env import child_env
from nikki.core.redact import redact_text

server = MCPServer("nikki-dev-tools")


def _get_project_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "pyproject.toml").exists() or (parent / ".git").exists():
            return parent
    return Path.cwd()


@server.tool()
def get_git_status(repo_path: str = "") -> str:
    """Get concise git status (branch name, staged, modified, and untracked files)."""
    target = Path(repo_path).resolve() if repo_path else _get_project_root()
    if not (target / ".git").exists():
        return f"Directory '{target}' is not a git repository."

    try:
        branch_proc = subprocess.run(
            ["git", "branch", "--show-current"],
            cwd=str(target),
            capture_output=True,
            text=True,
            timeout=5,
        )
        branch = branch_proc.stdout.strip() or "HEAD"

        status_proc = subprocess.run(
            ["git", "status", "-s"],
            cwd=str(target),
            capture_output=True,
            text=True,
            timeout=5,
        )
        status_lines = [line.rstrip("\r\n") for line in status_proc.stdout.splitlines() if line.strip()]

        if not status_lines:
            return f"Git repository on branch '{branch}' is clean. No uncommitted changes."

        staged = [l for l in status_lines if len(l) >= 2 and l[0] in ("M", "A", "D", "R", "C")]
        modified = [l for l in status_lines if len(l) >= 2 and l[1] in ("M", "D")]
        untracked = [l for l in status_lines if l.startswith("??")]

        summary = [f"Branch '{branch}' has {len(status_lines)} changed items:"]
        if staged:
            summary.append(f"  - Staged ({len(staged)}): {', '.join(s[2:].strip() for s in staged[:4])}")
        if modified:
            summary.append(f"  - Modified ({len(modified)}): {', '.join(m[2:].strip() for m in modified[:4])}")
        if untracked:
            summary.append(f"  - Untracked ({len(untracked)}): {', '.join(u[2:].strip() for u in untracked[:4])}")

        return "\n".join(summary)
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.dev_tools_server:74", exc)
        return f"Error reading git status: {str(exc)}"


@server.tool()
def get_git_diff_summary(limit_files: int = 5, repo_path: str = "") -> str:
    """Summarize uncommitted diff stats across modified files."""
    target = Path(repo_path).resolve() if repo_path else _get_project_root()
    if not (target / ".git").exists():
        return f"Directory '{target}' is not a git repository."

    try:
        proc = subprocess.run(
            ["git", "diff", "--stat"],
            cwd=str(target),
            capture_output=True,
            text=True,
            timeout=5,
        )
        out = proc.stdout.strip()
        if not out:
            return "No uncommitted diffs."

        lines = out.splitlines()
        preview = lines[:max(1, limit_files)]
        if len(lines) > limit_files:
            preview.append(f"... and {len(lines) - limit_files} more changes")
        return "\n".join(preview)
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.dev_tools_server:102", exc)
        return f"Error reading git diff: {str(exc)}"


_MAX_OUTPUT_CHARS = 4000
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_UNSAFE_TARGET_RE = re.compile(r"[;&|`$><\r\n\x00]")


def _cap_text(text: str) -> str:
    if len(text) <= _MAX_OUTPUT_CHARS:
        return text
    suffix = "\n...[truncated]"
    return text[: _MAX_OUTPUT_CHARS - len(suffix)] + suffix


def _find_package_root(start: Path) -> Path | None:
    cur = start if start.is_dir() else start.parent
    for candidate in (cur, *cur.parents):
        if (candidate / "package.json").is_file():
            return candidate
    return None


def _resolve_test_root(test_target: str, project_dir: str) -> tuple[Path | None, str]:
    if project_dir.strip():
        root = Path(project_dir.strip()).expanduser().resolve(strict=False)
        if not root.is_dir():
            return None, f"Project directory does not exist: {project_dir}"
        return root, ""
    target = test_target.strip()
    if target and not target.endswith(".py"):
        target_path = Path(target).expanduser()
        if target_path.exists():
            pkg_root = _find_package_root(target_path.resolve(strict=False))
            if pkg_root is not None:
                return pkg_root, ""
    return _get_project_root(), ""


def _read_package_json(root: Path) -> dict[str, Any]:
    pkg_file = root / "package.json"
    try:
        data = json.loads(pkg_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _parse_pytest_output(output: str, exit_code: int) -> tuple[list[str], str]:
    passed_match = re.search(r"(\d+)\s+passed", output)
    failed_match = re.search(r"(\d+)\s+failed", output)
    passed_count = int(passed_match.group(1)) if passed_match else 0
    failed_count = int(failed_match.group(1)) if failed_match else 0
    if exit_code == 0:
        return [], f"All tests passed! ({passed_count} passed successfully)."

    failures: List[str] = []
    for line in output.splitlines():
        if line.startswith("FAILED "):
            failures.append(line.replace("FAILED ", "").strip())
        elif line.startswith("ERROR "):
            failures.append(line.replace("ERROR ", "").strip())
    fail_summary = ", ".join(failures[:3]) if failures else "see output"
    return failures, (
        f"Tests failed: {failed_count} failed, {passed_count} passed. "
        f"Failing targets: {fail_summary}."
    )


def _parse_js_test_output(output: str, exit_code: int, runner: str) -> tuple[list[str], str]:
    clean = _ANSI_RE.sub("", output)
    passed_count = 0
    failed_count = 0

    tests_line_match = re.search(r"^\s*Tests\s*:?\s*(.+)$", clean, re.MULTILINE)
    if tests_line_match:
        line = tests_line_match.group(1)
        m_fail = re.search(r"(\d+)\s+failed", line)
        m_pass = re.search(r"(\d+)\s+passed", line)
        if m_fail:
            failed_count = int(m_fail.group(1))
        if m_pass:
            passed_count = int(m_pass.group(1))

    failures: List[str] = []
    for line in clean.splitlines():
        stripped = line.strip()
        m_fail_file = re.match(r"^FAIL\s+(.+)$", stripped)
        m_jest_case = re.match(r"^●\s+(.+)$", stripped)
        m_vitest_case = re.match(r"^[×✕]\s+(.+?)(?:\s+\d+\s*m?s)?$", stripped)
        if m_jest_case:
            failures.append(m_jest_case.group(1).strip())
        elif m_vitest_case:
            failures.append(m_vitest_case.group(1).strip())
        elif m_fail_file:
            failures.append(m_fail_file.group(1).strip())

    # Deduplicate preserving order
    failures = list(dict.fromkeys(failures))

    if exit_code == 0:
        return [], f"All {runner} tests passed! ({passed_count} passed successfully)."

    if failed_count == 0 and failures:
        failed_count = len(failures)
    fail_summary = ", ".join(failures[:3]) if failures else "see output"
    return failures, (
        f"Tests failed ({runner}): {failed_count} failed, {passed_count} passed. "
        f"Failing targets: {fail_summary}."
    )


def _parse_build_output(output: str, exit_code: int) -> tuple[list[str], str]:
    clean = _ANSI_RE.sub("", output)
    if exit_code == 0:
        return [], "Build succeeded."
    errors: List[str] = []
    for line in clean.splitlines():
        stripped = line.strip()
        if re.search(r"\berror\s+TS\d+:", stripped) or stripped.startswith("ERROR ") or stripped.startswith("Error:"):
            errors.append(stripped)
    if not errors:
        errors = [l.strip() for l in clean.splitlines() if l.strip()][:3]
    summary = f"Build failed (exit code {exit_code})."
    if errors:
        summary += f" Errors: {'; '.join(errors[:2])}"
    return errors[:10], summary


def run_project_tests_structured(
    test_target: str = "",
    timeout_s: int = 60,
    project_dir: str = "",
    mode: str = "test",
) -> dict[str, Any]:
    """Run pytest or Node/NestJS (npm/jest/vitest/build) checks and return a structured result."""
    clean_mode = (mode or "test").strip().lower()
    if clean_mode not in ("test", "build"):
        return {
            "ok": False,
            "runner": "unknown",
            "exit_code": -1,
            "stdout": "",
            "stderr": "",
            "failed_tests": [],
            "summary": f"Unsupported mode '{mode}'. Use 'test' or 'build'.",
        }

    raw_target = str(test_target or "").strip()
    if raw_target and _UNSAFE_TARGET_RE.search(raw_target):
        return {
            "ok": False,
            "runner": "unknown",
            "exit_code": -1,
            "stdout": "",
            "stderr": "",
            "failed_tests": [],
            "summary": "Invalid test_target: contains unsafe shell characters.",
        }

    root, root_err = _resolve_test_root(raw_target, project_dir)
    if root is None:
        return {
            "ok": False,
            "runner": "unknown",
            "exit_code": -1,
            "stdout": "",
            "stderr": "",
            "failed_tests": [],
            "summary": root_err,
        }

    is_node_project = (root / "package.json").is_file() and not raw_target.endswith(".py")
    if is_node_project:
        pkg = _read_package_json(root)
        scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
        deps = {
            **(pkg.get("dependencies") if isinstance(pkg.get("dependencies"), dict) else {}),
            **(pkg.get("devDependencies") if isinstance(pkg.get("devDependencies"), dict) else {}),
        }
        npm_exe = shutil.which("npm") or ("npm.cmd" if sys.platform == "win32" else "npm")
        npx_exe = shutil.which("npx") or ("npx.cmd" if sys.platform == "win32" else "npx")

        if clean_mode == "build":
            build_script = str(scripts.get("build") or "").strip()
            if build_script:
                runner = "npm-build"
                cmd = [npm_exe, "run", "build"]
            elif (root / "tsconfig.json").is_file() or "typescript" in deps or "@nestjs/cli" in deps:
                runner = "tsc"
                cmd = [npx_exe, "tsc", "--noEmit"]
            else:
                return {
                    "ok": False,
                    "runner": "npm-build",
                    "exit_code": -1,
                    "stdout": "",
                    "stderr": "",
                    "failed_tests": [],
                    "summary": "No build script or TypeScript configuration found in package.json project.",
                }
        else:
            test_script = str(scripts.get("test") or "").strip()
            has_test_script = bool(test_script) and "no test specified" not in test_script.lower()
            is_vitest = "vitest" in deps or "vitest" in test_script.lower()
            is_jest = "jest" in deps or "@nestjs/testing" in deps or "jest" in test_script.lower()

            if raw_target:
                if is_vitest:
                    runner = "vitest"
                    cmd = [npx_exe, "vitest", "run", raw_target]
                elif is_jest:
                    runner = "jest"
                    cmd = [npx_exe, "jest", raw_target]
                elif has_test_script:
                    runner = "npm"
                    cmd = [npm_exe, "test", "--", raw_target]
                else:
                    runner = "jest"
                    cmd = [npx_exe, "jest", raw_target]
            else:
                if has_test_script:
                    if is_vitest:
                        runner = "vitest"
                        cmd = [npx_exe, "vitest", "run"] if test_script.lower() == "vitest" else [npm_exe, "test"]
                    elif is_jest:
                        runner = "jest"
                        cmd = [npm_exe, "test"]
                    else:
                        runner = "npm"
                        cmd = [npm_exe, "test"]
                elif is_vitest:
                    runner = "vitest"
                    cmd = [npx_exe, "vitest", "run"]
                elif is_jest:
                    runner = "jest"
                    cmd = [npx_exe, "jest"]
                else:
                    return {
                        "ok": False,
                        "runner": "npm",
                        "exit_code": -1,
                        "stdout": "",
                        "stderr": "",
                        "failed_tests": [],
                        "summary": "No test script or Jest/Vitest runner found in package.json.",
                    }
    else:
        if clean_mode == "build":
            return {
                "ok": False,
                "runner": "pytest",
                "exit_code": -1,
                "stdout": "",
                "stderr": "",
                "failed_tests": [],
                "summary": "Build mode is only supported for package.json projects.",
            }
        if getattr(sys, "frozen", False):
            py_exe = shutil.which("python") or shutil.which("python3")
            if not py_exe:
                return {
                    "ok": False,
                    "runner": "pytest",
                    "exit_code": -1,
                    "stdout": "",
                    "stderr": "",
                    "failed_tests": [],
                    "summary": "Cannot run tests from the standalone app: no external Python interpreter found on PATH.",
                }
        else:
            py_exe = sys.executable

        runner = "pytest"
        cmd = [py_exe, "-m", "pytest", raw_target or "tests/", "-q", "--disable-warnings"]

    clamped_timeout = max(5, min(180, int(timeout_s)))
    env = child_env(nikki_settings=False, extra={"CI": "true", "FORCE_COLOR": "0", "NO_COLOR": "1"})

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=clamped_timeout,
            env=env,
        )
        stdout = redact_text(proc.stdout or "")
        stderr = redact_text(proc.stderr or "")
        exit_code = int(proc.returncode)
        combined = stdout + "\n" + stderr

        if runner == "pytest":
            failed_tests, summary = _parse_pytest_output(combined, exit_code)
        elif runner in ("npm-build", "tsc"):
            failed_tests, summary = _parse_build_output(combined, exit_code)
        else:
            failed_tests, summary = _parse_js_test_output(combined, exit_code, runner)

        return {
            "ok": exit_code == 0,
            "runner": runner,
            "exit_code": exit_code,
            "stdout": _cap_text(stdout),
            "stderr": _cap_text(stderr),
            "failed_tests": failed_tests,
            "summary": summary,
        }
    except subprocess.TimeoutExpired as exc:
        out_raw = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err_raw = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return {
            "ok": False,
            "runner": runner,
            "exit_code": -1,
            "stdout": _cap_text(redact_text(out_raw)),
            "stderr": _cap_text(redact_text(err_raw)),
            "failed_tests": [],
            "summary": f"Test run timed out after {timeout_s} seconds.",
        }
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.dev_tools_server:426", exc)
        return {
            "ok": False,
            "runner": runner,
            "exit_code": -1,
            "stdout": "",
            "stderr": "",
            "failed_tests": [],
            "summary": f"Error executing tests: {redact_text(str(exc))}",
        }


@server.tool()
def run_project_tests(
    test_target: str = "",
    timeout_s: int = 60,
    project_dir: str = "",
    mode: str = "test",
) -> str:
    """Run pytest or package.json (NestJS/Node/Jest/Vitest) tests or build, returning structured JSON."""
    result = run_project_tests_structured(
        test_target=test_target,
        timeout_s=timeout_s,
        project_dir=project_dir,
        mode=mode,
    )
    return json.dumps(result, ensure_ascii=False)


@server.tool()
def diagnose_terminal_error() -> str:
    """Inspect active terminal screen buffer and diagnose any Python or shell error."""
    try:
        from nikki.perception.screen_inspector import inspect_screen

        info = inspect_screen()
        context = f"in {info.active_app} ({info.active_title})" if info.active_app else ""
        if info.detected_errors:
            preview = "; ".join(str(err) for err in info.detected_errors[:2])
            return f"Found error {context}: {preview}."

        if info.terminal_info:
            term_title, term_text = info.terminal_info
            for line in reversed((term_text or "").splitlines()[-15:]):
                clean = line.strip()
                if any(k in clean.lower() for k in ("error:", "exception:", "traceback", "failed")):
                    return f"Detected terminal issue ({term_title}): '{clean}'"

        if info.active_text:
            for line in reversed(info.active_text.splitlines()[-15:]):
                clean = line.strip()
                if any(k in clean.lower() for k in ("error:", "exception:", "traceback", "failed")):
                    return f"Detected issue {context}: '{clean}'"

        return "No errors currently detected in open terminals or foreground windows."
    except Exception as exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.dev_tools_server:481", exc)
        return f"Could not inspect terminal for errors: {str(exc)}"


class _ToolValueError(ToolError, ValueError):
    """MCP ToolError that stays backward-compatible with ValueError callers/tests."""


@server.tool()
def open_editor_file(file_path: str, line_number: int = 1) -> str:
    """Open an EXISTING text or code file on disk at a line in the code editor and bring it to front.
    NEVER use this to launch Windows applications (e.g., Notepad, Calculator, Paint, or *.exe files); use app_open instead."""
    from nikki.automation.window_controller import open_file_in_editor

    clean = file_path.strip().strip('"').strip("'")
    if Path(clean).suffix.lower() in _APP_SUFFIXES or (not Path(clean).suffix and not os.path.exists(clean)):
        raise _ToolValueError(f"'{clean}' is an app, not a file. To start an app, use app_open.")
    ok, msg = open_file_in_editor(clean, line=line_number)
    if not ok:
        raise _ToolValueError(msg)
    return msg


_APP_SUFFIXES = frozenset({".exe", ".lnk", ".bat", ".cmd", ".msi", ".appref-ms"})


if __name__ == "__main__":
    server.run("stdio")
