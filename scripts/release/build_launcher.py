#!/usr/bin/env python3
"""Interactive cross-platform release build launcher for Nikki.

Lets you choose:
  1. Release name (used in output artifact filenames)
  2. Git branch to build from
  3. Target platform (windows, macos, linux, android, check)
  4. Bundle size profile (slim, ultra-slim, full)
  5. Output format (inno, zip, dmg, deb, targz, pyinstaller, msix, check)

Usage:
  python scripts/release/build_launcher.py
  python scripts/release/build_launcher.py --release-name v5.0.0-win --platform windows --profile slim --format inno
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
BUILD_PACKAGE = ROOT / "scripts" / "build_package.py"

PLATFORM_FORMATS = {
    "windows": ("inno", "zip", "pyinstaller", "msix", "check"),
    "macos": ("dmg", "zip", "pyinstaller", "check"),
    "linux": ("deb", "targz", "zip", "pyinstaller", "check"),
    "android": ("apk", "aab", "check"),
    "check": ("check",),
}


def _default_release_name() -> str:
    version_py = ROOT / "nikki" / "core" / "version.py"
    if version_py.is_file():
        m = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', version_py.read_text(encoding="utf-8"), re.MULTILINE)
        if m:
            return f"v{m.group(1)}"
    return "v5.0.0"


def _git_branches() -> tuple[str, list[str]]:
    current = subprocess.check_output(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT, text=True).strip()
    out = subprocess.check_output(["git", "branch", "--format=%(refname:short)"], cwd=ROOT, text=True)
    branches = [line.strip() for line in out.splitlines() if line.strip()]
    return current, branches


def _prompt_choice(title: str, options: tuple[str, ...] | list[str], default: str) -> str:
    print(f"\n{title}")
    for idx, opt in enumerate(options, start=1):
        marker = " (default)" if opt == default else ""
        print(f"  {idx}. {opt}{marker}")
    raw = input(f"Select [1-{len(options)}] or type name [{default}]: ").strip()
    if not raw:
        return default
    if raw.isdigit():
        idx = int(raw)
        if 1 <= idx <= len(options):
            return options[idx - 1]
    if raw in options:
        return raw
    raise SystemExit(f"Invalid choice: {raw}")


def _prompt_text(label: str, default: str) -> str:
    raw = input(f"{label} [{default}]: ").strip()
    return raw or default


def _host_platform() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def _android_status(release_name: str, branch: str) -> int:
    android_dir = ROOT / "android"
    if (android_dir / "build.gradle").is_file() or (android_dir / "build.gradle.kts").is_file():
        gradlew = android_dir / ("gradlew.bat" if sys.platform == "win32" else "gradlew")
        if gradlew.is_file():
            return subprocess.call([str(gradlew), "assembleRelease"], cwd=str(android_dir))
    print(f"\n=== Android Build Check (release={release_name}, branch={branch}) ===")
    print("No Android project (android/build.gradle) exists in this repository yet.")
    print("Nikki is currently a Python + PySide6 desktop app (Windows, macOS, Linux).\n")
    print("Detected mobile/Android tooling:")
    for tool in ("java", "gradle", "sdkmanager", "adb", "flet", "briefcase", "buildozer"):
        found = shutil.which(tool)
        print(f"  {'[OK]     ' if found else '[missing]'} {tool}" + (f" ({found})" if found else ""))
    print("\nTo build an Android APK/AAB, either:")
    print("  1. Add a lightweight Android client under android/ (Kotlin/Compose or Tauri Mobile)")
    print("     that connects to Nikki's FastAPI backend.")
    print("  2. Port the mobile UI using Flet, BeeWare Briefcase, or Kivy/Buildozer.")
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Interactive Nikki release builder.")
    parser.add_argument("--release-name", default="")
    parser.add_argument("--branch", default="")
    parser.add_argument("--platform", choices=tuple(PLATFORM_FORMATS.keys()), default="")
    parser.add_argument("--profile", choices=("slim", "ultra-slim", "full"), default="")
    parser.add_argument("--format", default="")
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--skip-checkout", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="Print the build command without running it.")
    args = parser.parse_args(argv)

    default_release = _default_release_name()
    current_branch, branches = _git_branches()
    host = _host_platform()

    print("=== Nikki Cross-Platform Release Launcher ===")
    release_name = args.release_name or _prompt_text("Release name", default_release)
    branch = args.branch or _prompt_choice("Choose git branch:", branches or [current_branch], current_branch)
    target = args.platform or _prompt_choice(
        "Choose target platform:", ("windows", "macos", "linux", "android", "check"), host
    )
    if target == "android":
        return _android_status(release_name, branch)

    profile = args.profile or (
        "slim"
        if target == "check"
        else _prompt_choice(
            "Choose bundle size profile (slim = smallest safe, ultra-slim = drops opengl32sw.dll):",
            ("slim", "ultra-slim", "full"),
            "slim",
        )
    )
    formats = PLATFORM_FORMATS[target]
    fmt = args.format or _prompt_choice(f"Choose {target} build format:", formats, formats[0])

    if target != host and fmt != "check":
        print(
            f"\nNote: You are on '{host}', and native '{target}' ({fmt}) packages must be built on '{target}'.\n"
            f"Run this launcher on {target}, or trigger the matching GitHub Actions workflow:\n"
            "  - windows : .github/workflows/build.yml (build-windows)\n"
            "  - macos   : .github/workflows/build-macos.yml\n"
            "  - linux   : .github/workflows/build.yml (build-ubuntu)"
        )
        return 2

    if not args.skip_checkout and branch != current_branch:
        dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip()
        if dirty:
            print("Error: working tree has uncommitted changes. Commit/stash or pass --skip-checkout.", file=sys.stderr)
            return 1
        if not args.dry_run:
            subprocess.check_call(["git", "checkout", branch], cwd=ROOT)

    env = os.environ.copy()
    cmd = [sys.executable, str(BUILD_PACKAGE), "--format", fmt]
    if profile in ("slim", "ultra-slim"):
        cmd.append("--slim")
    if profile == "ultra-slim":
        env["NIKKI_ULTRA_SLIM"] = "1"
    else:
        env.pop("NIKKI_ULTRA_SLIM", None)
    if args.rebuild:
        cmd.append("--rebuild")
    if fmt not in ("check", "pyinstaller"):
        cmd.extend(["--release-name", release_name])

    print("\nBuild Summary:")
    print(f"  Release  : {release_name}")
    print(f"  Branch   : {branch}")
    print(f"  Platform : {target}")
    print(f"  Profile  : {profile}")
    print(f"  Format   : {fmt}")
    print(f"  Command  : {' '.join(cmd)}")
    if env.get("NIKKI_ULTRA_SLIM") == "1":
        print("  Env      : NIKKI_ULTRA_SLIM=1")

    if args.dry_run:
        return 0
    return subprocess.call(cmd, cwd=str(ROOT), env=env)


if __name__ == "__main__":
    raise SystemExit(main())
