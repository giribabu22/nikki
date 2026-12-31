"""Sanitized, high-performance Windows Automation MCP Server for Nikki.
Exposes curated, robust Windows automation tools using the official MCP SDK (MCPServer).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path

import psutil
from mcp.server.mcpserver import MCPServer

server = MCPServer("nikki-windows-automation")


@server.tool()
def get_wifi_details() -> str:
    """Get current WiFi connection status, SSID, and signal quality percentage."""
    try:
        proc = subprocess.run(
            ["netsh", "wlan", "show", "interfaces"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0:
            return "WiFi interface not available or Wi-Fi is turned off."

        output = proc.stdout
        ssid_match = re.search(r"^\s*SSID\s*:\s*(.+)$", output, re.MULTILINE)
        signal_match = re.search(r"^\s*Signal\s*:\s*(.+)$", output, re.MULTILINE)
        state_match = re.search(r"^\s*State\s*:\s*(.+)$", output, re.MULTILINE)
        radio_match = re.search(r"^\s*Radio type\s*:\s*(.+)$", output, re.MULTILINE)

        ssid = ssid_match.group(1).strip() if ssid_match else "Unknown"
        signal = signal_match.group(1).strip() if signal_match else "Unknown"
        state = state_match.group(1).strip() if state_match else "disconnected"
        radio = radio_match.group(1).strip() if radio_match else ""

        if state.lower() != "connected":
            return f"WiFi state is {state}. Not currently connected to a network."

        return (
            f"Connected to Wi-Fi network: '{ssid}' with {signal} signal quality "
            f"(State: {state}, Protocol: {radio})."
        )
    except Exception as e:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.windows_automation_server:51", e)
        return f"Error querying WiFi details: {str(e)}"


@server.tool()
def ping_host(host: str, count: int = 4) -> str:
    """Ping a network host or domain to test connectivity and packet latency."""
    if not re.match(r"^[a-zA-Z0-9.-]+$", host):
        return f"Invalid hostname or IP address: {host}"
    count = max(1, min(count, 10))
    try:
        proc = subprocess.run(
            ["ping", "-n", str(count), host],
            capture_output=True,
            text=True,
            timeout=10,
        )
        lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        summary = [l for l in lines if "Lost" in l or "Average" in l or "could not find" in l]
        if summary:
            return f"Ping results for {host}:\n" + "\n".join(summary)
        return f"Ping response for {host}:\n" + "\n".join(lines[-4:])
    except Exception as e:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.windows_automation_server:73", e)
        return f"Error pinging {host}: {str(e)}"


@server.tool()
def flush_dns_cache() -> str:
    """Flush the Windows local DNS resolver cache to fix domain resolution issues."""
    try:
        proc = subprocess.run(
            ["ipconfig", "/flushdns"],
            capture_output=True,
            text=True,
            timeout=6,
        )
        if proc.returncode == 0:
            return "Successfully flushed the Windows DNS Resolver Cache."
        return f"Failed to flush DNS cache:\n{proc.stdout}"
    except Exception as e:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.windows_automation_server:90", e)
        return f"Error flushing DNS cache: {str(e)}"


_ALLOWED_ROOTS = {
    "downloads": Path.home() / "Downloads",
    "documents": Path.home() / "Documents",
    "desktop": Path.home() / "Desktop",
    "projects": Path.home() / "Projects",
}
_BLOCKED_FILENAMES = frozenset({
    ".env",
    "secrets.json",
    "permissions.json",
    "crash_reports.json",
    "updater.json",
    "appearance.json",
    "history.txt",
    "events.jsonl",
    "id_rsa",
    "id_rsa.pub",
    "id_ed25519",
    "id_ed25519.pub",
    ".npmrc",
    ".pypirc",
    ".netrc",
})
_BLOCKED_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx", ".kdbx", ".sqlite", ".db"})
_BLOCKED_DIR_PARTS = frozenset({"data", ".browser_profile", ".git", ".ssh", ".aws", ".gnupg"})


def _is_sensitive_path(candidate: Path) -> bool:
    name = candidate.name.lower()
    if name in _BLOCKED_FILENAMES or ".env." in name or name.startswith(".env"):
        return True
    if candidate.suffix.lower() in _BLOCKED_SUFFIXES:
        return True
    if any(tok in name for tok in ("secret", "credential", "token", "private_key")):
        return True
    parts_lower = {p.lower() for p in candidate.parts}
    if parts_lower & _BLOCKED_DIR_PARTS:
        return True
    try:
        from nikki.core import config
        for protected_root in (config.DATA_DIR,):
            prot_resolved = protected_root.resolve()
            if candidate == prot_resolved or prot_resolved in candidate.parents:
                return True
    except Exception as _nikki_exc:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.windows_automation_server:138", _nikki_exc)
    return False


def _resolve_safe_dir(directory: str) -> Path | None:
    key = directory.strip().lower()
    if key in _ALLOWED_ROOTS:
        return _ALLOWED_ROOTS[key]
    p = Path(directory).expanduser().resolve()
    for root in _ALLOWED_ROOTS.values():
        try:
            if p == root or root in p.parents:
                return p
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("core.mcp.servers.windows_automation_server:152", _nikki_exc)
    return None


def _resolve_safe_file(file_path: str) -> Path | None:
    raw = str(file_path or "").strip()
    if not raw:
        return None
    candidate = Path(raw).expanduser()
    roots = list(_ALLOWED_ROOTS.values()) + [Path.cwd().resolve()]
    if not candidate.is_absolute():
        for root in [Path.cwd().resolve(), *_ALLOWED_ROOTS.values()]:
            joined = (root / candidate).resolve()
            if joined.is_file():
                candidate = joined
                break
        else:
            return None
    else:
        candidate = candidate.resolve()
    if _is_sensitive_path(candidate):
        return None
    for root in roots:
        try:
            root_resolved = root.resolve()
            if candidate == root_resolved or root_resolved in candidate.parents:
                return candidate
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("core.mcp.servers.windows_automation_server:180", _nikki_exc)
    return None


@server.tool()
def read_file(file_path: str, max_chars: int = 6000) -> str:
    """Safely read a UTF-8 text file in Desktop, Documents, Downloads, Projects, or workspace for summarization."""
    target = _resolve_safe_file(file_path)
    if target is None or not target.is_file():
        return f"Cannot access or find file '{file_path}'. Files must exist in Desktop, Documents, Downloads, Projects, or workspace (and secret files are restricted)."
    limit = max(200, min(16000, int(max_chars)))
    try:
        content = target.read_text(encoding="utf-8", errors="replace")
        truncated = len(content) > limit
        snippet = content[:limit]
        header = f"File: {target.name} ({len(content)} chars)"
        if truncated:
            header += f" [showing first {limit} chars]"
        return f"{header}\n{snippet}"
    except Exception as e:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.windows_automation_server:200", e)
        return f"Error reading file '{target.name}': {str(e)}"


@server.tool()
def search_files(pattern: str, directory: str = "Documents", max_results: int = 25) -> str:
    """Search for files by wildcard pattern (e.g. '*.pdf', '*resume*') in allowed folders."""
    target_dir = _resolve_safe_dir(directory)
    if not target_dir or not target_dir.is_dir():
        allowed_names = ", ".join(_ALLOWED_ROOTS.keys())
        return f"Directory '{directory}' is restricted or not found. Allowed directories: {allowed_names}"

    matches: list[str] = []
    try:
        for item in target_dir.rglob(pattern):
            if item.is_file() and not _is_sensitive_path(item):
                size_kb = item.stat().st_size / 1024
                mod_time = datetime.fromtimestamp(item.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
                matches.append(f"{item.name} ({size_kb:.1f} KB, modified {mod_time}) -> {item.parent}")
                if len(matches) >= max_results:
                    break

        if not matches:
            return f"No files matching '{pattern}' found in {target_dir.name}."
        header = f"Found {len(matches)} files matching '{pattern}' in {target_dir.name}:\n"
        return header + "\n".join(f"- {m}" for m in matches)
    except Exception as e:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.windows_automation_server:226", e)
        return f"Error searching files: {str(e)}"


@server.tool()
def create_folder_backup(source_dir: str, backup_name: str = "") -> str:
    """Create a compressed .zip archive of a folder in Documents/Backups."""
    target_dir = _resolve_safe_dir(source_dir)
    if not target_dir or not target_dir.is_dir():
        return f"Source directory '{source_dir}' is restricted or does not exist."

    usage = psutil.disk_usage(target_dir.drive or "C:\\")
    free_gb = usage.free / (1024 ** 3)
    if free_gb < 2.0:
        return f"Insufficient disk space ({free_gb:.1f} GB free). Minimum 2.0 GB required for backup."

    backup_folder = Path.home() / "Documents" / "Backups"
    backup_folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = (backup_name.strip() or target_dir.name) + f"_{stamp}.zip"
    archive_path = backup_folder / name

    try:
        with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for root, _, files in os.walk(target_dir):
                for file in files:
                    full_path = Path(root) / file
                    arcname = full_path.relative_to(target_dir.parent)
                    zf.write(full_path, arcname)

        size_mb = archive_path.stat().st_size / (1024 * 1024)
        return f"Backup created successfully: {archive_path.name} ({size_mb:.2f} MB) in Documents/Backups."
    except Exception as e:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.windows_automation_server:258", e)
        return f"Error creating backup: {str(e)}"


@server.tool()
def organize_downloads(dry_run: bool = True) -> str:
    """Preview (dry_run=True) or organize files in Downloads into categorized folders."""
    downloads = Path.home() / "Downloads"
    if not downloads.is_dir():
        return "Downloads folder not found."

    categories = {
        "Documents": {".pdf", ".docx", ".doc", ".txt", ".xlsx", ".pptx", ".csv"},
        "Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico"},
        "Media": {".mp4", ".mkv", ".mp3", ".wav", ".flac", ".avi"},
        "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
        "Installers": {".exe", ".msi", ".dmg", ".iso"},
    }

    planned_moves: list[tuple[Path, Path]] = []
    for item in downloads.iterdir():
        if item.is_file() and not item.name.startswith("."):
            ext = item.suffix.lower()
            for cat_name, ext_set in categories.items():
                if ext in ext_set:
                    dest_dir = downloads / cat_name
                    dest_file = dest_dir / item.name
                    planned_moves.append((item, dest_file))
                    break

    if not planned_moves:
        return "No files in Downloads need organizing."

    if dry_run:
        summary = [f"{src.name} -> {dst.parent.name}/" for src, dst in planned_moves[:20]]
        more = f"\n... and {len(planned_moves) - 20} more" if len(planned_moves) > 20 else ""
        return (
            f"Preview: {len(planned_moves)} files would be organized:\n"
            + "\n".join(summary)
            + more
            + "\n\nTo perform the moves, confirm execution."
        )

    from nikki.agent import files as agent_files

    moved_count = 0
    for src, dst in planned_moves:
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.exists():
                shutil.move(str(src), str(dst))
                agent_files._record_undo("move", source=str(src), destination=str(dst))
                moved_count += 1
        except Exception as _nikki_exc:
            from nikki.core.app_log import report_error as _nikki_report_error
            _nikki_report_error("core.mcp.servers.windows_automation_server:308", _nikki_exc)
            continue

    return f"Successfully organized {moved_count} files in Downloads."


@server.tool()
def detailed_system_summary() -> str:
    """Get a comprehensive health summary: CPU, memory, disk, uptime, processes, battery."""
    try:
        cpu = psutil.cpu_percent(interval=0.3)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("C:\\")
        procs = len(psutil.pids())

        boot_time = datetime.fromtimestamp(psutil.boot_time())
        uptime = datetime.now() - boot_time
        days = uptime.days
        hours = uptime.seconds // 3600
        mins = (uptime.seconds % 3600) // 60

        battery_info = "Desktop"
        batt = psutil.sensors_battery()
        if batt:
            state = "plugged in" if batt.power_plugged else "on battery"
            battery_info = f"{int(batt.percent)}% ({state})"

        return (
            f"System Health Status:\n"
            f"- CPU Load: {cpu:.0f}%\n"
            f"- RAM Usage: {mem.percent:.0f}% ({mem.used // (1024**3)} GB used of {mem.total // (1024**3)} GB)\n"
            f"- C: Drive: {disk.percent:.0f}% used ({disk.free // (1024**3)} GB free)\n"
            f"- Running Processes: {procs}\n"
            f"- System Uptime: {days}d {hours}h {mins}m\n"
            f"- Battery: {battery_info}"
        )
    except Exception as e:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.windows_automation_server:344", e)
        return f"Error retrieving system health: {str(e)}"


_PROTECTED_PROCESSES = {
    "system", "system idle process", "csrss.exe", "smss.exe", "wininit.exe",
    "services.exe", "lsass.exe", "explorer.exe", "svchost.exe", "winlogon.exe",
}


@server.tool()
def list_matching_processes(process_name: str) -> str:
    """Find active processes matching a name (e.g. 'python', 'node', 'chrome') with PID, memory, and command."""
    query = process_name.strip().lower()
    if not query:
        return "Please specify a process name to search."

    matches = []
    own_pid = os.getpid()

    for proc in psutil.process_iter(["pid", "name", "memory_info", "cmdline"]):
        try:
            pid = proc.info["pid"]
            if pid <= 4 or pid == own_pid:
                continue
            name = (proc.info["name"] or "").lower()
            if query in name:
                mem_mb = (proc.info["memory_info"].rss / (1024 * 1024)) if proc.info.get("memory_info") else 0
                cmdline = " ".join(proc.info.get("cmdline") or [])
                cmd_snippet = (cmdline[:40] + "...") if len(cmdline) > 40 else cmdline
                matches.append({
                    "pid": pid,
                    "name": proc.info["name"],
                    "memory_mb": round(mem_mb, 1),
                    "cmd": cmd_snippet,
                })
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    if not matches:
        return f"No active processes found matching '{process_name}'."

    lines = [f"Found {len(matches)} matching process(es) for '{process_name}':"]
    for m in matches[:15]:
        desc = f"- PID {m['pid']}: {m['name']} ({m['memory_mb']} MB RAM)"
        if m["cmd"]:
            desc += f" -> {m['cmd']}"
        lines.append(desc)

    return "\n".join(lines)


@server.tool()
def kill_process(pid: int, process_name: str = "") -> str:
    """Safely terminate a specific process by verified PID."""
    if pid <= 4 or pid == os.getpid():
        return f"Cannot terminate protected system process or self (PID {pid})."

    try:
        p = psutil.Process(pid)
        actual_name = p.name().lower()

        if actual_name in _PROTECTED_PROCESSES:
            return f"Refusing to terminate critical system process: {actual_name} (PID {pid})."

        if process_name and process_name.lower() not in actual_name:
            return f"Process name mismatch: PID {pid} is '{actual_name}', expected '{process_name}'."

        p.terminate()
        try:
            p.wait(timeout=3)
        except psutil.TimeoutExpired:
            p.kill()

        return f"Successfully terminated process '{actual_name}' (PID {pid})."
    except psutil.NoSuchProcess:
        return f"No running process found with PID {pid}."
    except psutil.AccessDenied:
        return f"Access denied when trying to terminate PID {pid}. Administrator rights may be required."
    except Exception as e:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.windows_automation_server:423", e)
        return f"Error terminating process: {str(e)}"


@server.tool()
def set_display_brightness(level: int) -> str:
    """Set the primary monitor screen brightness (0 to 100 percent)."""
    level = max(0, min(100, int(level)))
    script = (
        f"(Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightnessMethods)"
        f".WmiSetBrightness(1, {level})"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            return f"Display brightness set to {level}%."
        return "Could not adjust brightness (may be an external monitor or unsupported driver)."
    except Exception as e:
        from nikki.core.app_log import report_error as _nikki_report_error
        _nikki_report_error("core.mcp.servers.windows_automation_server:445", e)
        return f"Error setting brightness: {str(e)}"


if __name__ == "__main__":
    server.run("stdio")
