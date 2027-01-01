"""Generate Native Messaging manifest and print Chrome/Edge registry commands.

Dry-run by default so running this script never modifies the system registry
or user files unless `--write` is explicitly passed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from nikki.agent.browser_bridge import DEFAULT_HOST_NAME, build_native_host_manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepare optional Nikki MV3 Browser Bridge host manifest.")
    parser.add_argument("--extension-id", action="append", required=True, help="32-char Chrome/Edge extension ID")
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parents[1] / "data" / "browser_bridge")
    parser.add_argument("--write", action="store_true", help="Write launcher and manifest JSON to --output-dir")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[1]
    out_dir = args.output_dir.resolve()
    launcher = out_dir / ("nikki_browser_bridge.bat" if sys.platform == "win32" else "nikki_browser_bridge.sh")
    manifest_path = out_dir / f"{DEFAULT_HOST_NAME}.json"
    manifest = build_native_host_manifest(launcher, args.extension_id)

    if sys.platform == "win32":
        launcher_text = f'@echo off\r\n"{sys.executable}" -m nikki.agent.browser_bridge_host\r\n'
    else:
        launcher_text = f'#!/bin/sh\nPYTHONPATH="{repo_root}" exec "{sys.executable}" -m nikki.agent.browser_bridge_host\n'

    print(json.dumps(manifest, indent=2))
    print("\nChrome registry command (Windows):")
    print(f'  reg add "HKCU\\Software\\Google\\Chrome\\NativeMessagingHosts\\{DEFAULT_HOST_NAME}" /ve /t REG_SZ /d "{manifest_path}" /f')
    print("Edge registry command (Windows):")
    print(f'  reg add "HKCU\\Software\\Microsoft\\Edge\\NativeMessagingHosts\\{DEFAULT_HOST_NAME}" /ve /t REG_SZ /d "{manifest_path}" /f')

    if args.write:
        out_dir.mkdir(parents=True, exist_ok=True)
        launcher.write_text(launcher_text, encoding="utf-8")
        if sys.platform != "win32":
            launcher.chmod(0o755)
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(f"\nWrote {manifest_path} and {launcher}")
    else:
        print("\nDry run only. Re-run with --write to save files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
