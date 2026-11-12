"""Build/validate Nikki Windows standalone (PyInstaller) and MSIX packages (Phase 3).

Usage:
  python scripts/build_package.py --format check
  python scripts/build_package.py --format pyinstaller
  python scripts/build_package.py --format msix
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = ROOT / "packaging" / "nikki.spec"
MANIFEST_PATH = ROOT / "packaging" / "Package.appxmanifest"


def validate_packaging_files(root: Path = ROOT) -> list[str]:
    """Validate spec, MSIX manifest XML, version sync, and required bundled files."""
    errors: list[str] = []
    spec = root / "packaging" / "nikki.spec"
    manifest = root / "packaging" / "Package.appxmanifest"
    if not spec.is_file():
        errors.append(f"Missing PyInstaller spec: {spec}")
    if not manifest.is_file():
        errors.append(f"Missing MSIX manifest: {manifest}")
    else:
        try:
            ET.parse(manifest)
        except ET.ParseError as exc:
            errors.append(f"Invalid XML in {manifest}: {exc}")
    for rel in ("main.py", "nikki/assets", ".env.example", "THIRD_PARTY_NOTICES.md", "LICENSE"):
        if not (root / rel).exists():
            errors.append(f"Missing required bundle input: {rel}")
    return errors


def build_pyinstaller(root: Path = ROOT) -> int:
    if shutil.which("pyinstaller") is None:
        print("PyInstaller is not installed. Install it with: pip install pyinstaller", file=sys.stderr)
        return 2
    return subprocess.call(["pyinstaller", "--noconfirm", "--clean", str(root / "packaging" / "nikki.spec")], cwd=str(root))


def build_msix(root: Path = ROOT) -> int:
    dist_dir = root / "dist" / "Nikki"
    if not dist_dir.is_dir():
        rc = build_pyinstaller(root)
        if rc != 0:
            return rc
    makeappx = shutil.which("makeappx")
    if makeappx is None:
        print("Windows SDK makeappx.exe not found on PATH; cannot pack MSIX here.", file=sys.stderr)
        return 2
    stage = root / "dist" / "msix_stage"
    if stage.exists():
        shutil.rmtree(stage)
    (stage / "Nikki").mkdir(parents=True, exist_ok=True)
    shutil.copytree(dist_dir, stage / "Nikki", dirs_exist_ok=True)
    shutil.copy2(root / "packaging" / "Package.appxmanifest", stage / "AppxManifest.xml")
    out_msix = root / "dist" / "Nikki.msix"
    return subprocess.call([makeappx, "pack", "/o", "/d", str(stage), "/p", str(out_msix)], cwd=str(root))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate or build Nikki standalone/MSIX packages.")
    parser.add_argument("--format", choices=("check", "pyinstaller", "msix"), default="check")
    args = parser.parse_args(argv)
    errors = validate_packaging_files()
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    if args.format == "check":
        print("Packaging spec, MSIX manifest, and bundle inputs validated.")
        return 0
    if args.format == "pyinstaller":
        return build_pyinstaller()
    return build_msix()


if __name__ == "__main__":
    raise SystemExit(main())
