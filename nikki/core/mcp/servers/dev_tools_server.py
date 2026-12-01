"""Developer Autonomy MCP Server for Nikki (P10 Advanced Autonomy).
Exposes safe, curated development tools: git status, test execution, error diagnosis, and editor navigation.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import List

from mcp.server.mcpserver import MCPServer

server = MCPServer("nikki-dev-tools")


def _get_project_root() -> Path:
    # Anchor to workspace project root
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "pyproject.toml").exists() or (parent / ".git").exists():
            return parent
    return Path.cwd()


# ---------------------------------------------------------------------------
# Git Tools
# ---------------------------------------------------------------------------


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
        return f"Error reading git diff: {str(exc)}"


# ---------------------------------------------------------------------------
# Test Execution & Diagnosis Tools
# ---------------------------------------------------------------------------


@server.tool()
def run_project_tests(test_target: str = "", timeout_s: int = 60) -> str:
    """Run pytest test suite or specific test file, reporting results and any failures."""
    root = _get_project_root()
    py_exe = sys.executable

    cmd = [py_exe, "-m", "pytest"]
    if test_target.strip():
        # Prevent shell injection
        clean_target = test_target.strip().replace(";", "").replace("&", "")
        cmd.append(clean_target)
    else:
        cmd.append("tests/")

    cmd.extend(["-q", "--disable-warnings"])

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=max(5, min(180, int(timeout_s))),
        )
        output = proc.stdout + "\n" + proc.stderr

        # Check for pytest outcome
        passed_match = re.search(r"(\d+)\s+passed", output)
        failed_match = re.search(r"(\d+)\s+failed", output)

        passed_count = int(passed_match.group(1)) if passed_match else 0
        failed_count = int(failed_match.group(1)) if failed_match else 0

        if proc.returncode == 0:
            return f"All tests passed! ({passed_count} passed successfully)."

        failures: List[str] = []
        for line in output.splitlines():
            if line.startswith("FAILED "):
                failures.append(line.replace("FAILED ", "").strip())

        fail_summary = ", ".join(failures[:3])
        return (
            f"Tests failed: {failed_count} failed, {passed_count} passed. "
            f"Failing targets: {fail_summary}."
        )
    except subprocess.TimeoutExpired:
        return f"Test run timed out after {timeout_s} seconds."
    except Exception as exc:
        return f"Error executing tests: {str(exc)}"


@server.tool()
def diagnose_terminal_error() -> str:
    """Inspect active terminal screen buffer and diagnose any Python or shell error."""
    try:
        from nikki.perception.screen_inspector import inspect_screen

        info = inspect_screen()
        if info.detected_errors:
            err = info.detected_errors[0]
            context = f"in {info.active_app} ({info.active_title})" if info.active_app else ""
            return f"Found error {context}: {err.error_type} - {err.message} (file: {err.file_path}, line: {err.line_number})."

        if info.terminal_buffer:
            for line in reversed(info.terminal_buffer.splitlines()[-15:]):
                clean = line.strip()
                if any(k in clean.lower() for k in ("error:", "exception:", "traceback", "failed")):
                    return f"Detected terminal issue: '{clean}'"

        return "No errors currently detected in open terminals or foreground windows."
    except Exception as exc:
        return f"Could not inspect terminal for errors: {str(exc)}"


@server.tool()
def open_editor_file(file_path: str, line_number: int = 1) -> str:
    """Open a file at a specific line in VS Code or Notepad and bring to front."""
    try:
        from nikki.automation.window_controller import open_file_in_editor

        ok, msg = open_file_in_editor(file_path, line=line_number)
        return msg
    except Exception as exc:
        return f"Error opening file: {str(exc)}"


# ---------------------------------------------------------------------------
# Main Entry Point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    server.run("stdio")
