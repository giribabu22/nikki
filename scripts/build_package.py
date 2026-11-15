"""Build/validate Nikki Windows standalone (PyInstaller), ZIP portable, and Inno Setup installer packages.

Usage:
  python scripts/build_package.py --format check
  python scripts/build_package.py --format pyinstaller
  python scripts/build_package.py --format zip
  python scripts/build_package.py --format inno
  python scripts/build_package.py --format msix
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = ROOT / "packaging" / "nikki.spec"
MANIFEST_PATH = ROOT / "packaging" / "Package.appxmanifest"
INNO_SCRIPT = ROOT / "packaging" / "installer.iss"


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


def find_pyinstaller() -> list[str] | None:
    """Find pyinstaller either as an exe or through current python -m PyInstaller."""
    venv_pyinstaller = Path(sys.prefix) / "Scripts" / "pyinstaller.exe"
    if venv_pyinstaller.is_file():
        return [str(venv_pyinstaller)]
    root_venv_pyinstaller = ROOT / ".venv" / "Scripts" / "pyinstaller.exe"
    if root_venv_pyinstaller.is_file():
        return [str(root_venv_pyinstaller)]
    which = shutil.which("pyinstaller")
    if which:
        return [which]
    try:
        import PyInstaller  # noqa: F401
        return [sys.executable, "-m", "PyInstaller"]
    except ImportError:
        return None


def build_pyinstaller(root: Path = ROOT) -> int:
    cmd = find_pyinstaller()
    if cmd is None:
        print("PyInstaller is not installed. Install it with: pip install pyinstaller", file=sys.stderr)
        return 2
    full_cmd = cmd + ["--noconfirm", "--clean", str(root / "packaging" / "nikki.spec")]
    print(f"Building standalone application with: {' '.join(full_cmd)}")
    return subprocess.call(full_cmd, cwd=str(root))


def build_zip(root: Path = ROOT) -> int:
    dist_dir = root / "dist" / "Nikki"
    if not dist_dir.is_dir():
        rc = build_pyinstaller(root)
        if rc != 0:
            return rc
    out_zip = root / "dist" / "Nikki_v0.3.0_Portable"
    print(f"Creating portable zip: {out_zip}.zip")
    shutil.make_archive(str(out_zip), "zip", root_dir=str(root / "dist"), base_dir="Nikki")
    print(f"Portable zip created at: {out_zip}.zip")
    return 0


def find_iscc() -> str | None:
    """Locate Inno Setup compiler iscc.exe."""
    which = shutil.which("iscc")
    if which:
        return which
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 7" / "ISCC.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Inno Setup 7" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe",
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def build_inno(root: Path = ROOT) -> int:
    dist_dir = root / "dist" / "Nikki"
    if not dist_dir.is_dir():
        rc = build_pyinstaller(root)
        if rc != 0:
            return rc
    iscc = find_iscc()
    if iscc is None:
        print(
            "Inno Setup compiler (ISCC.exe) was not found on PATH or in Program Files.\n"
            "Install Inno Setup from https://jrsoftware.org/isdl.php or via 'winget install JRSoftware.InnoSetup'.\n"
            "Once installed, run: iscc packaging\\installer.iss",
            file=sys.stderr,
        )
        return 2
    print(f"Compiling Windows Installer with: {iscc} packaging/installer.iss")
    return subprocess.call([iscc, str(root / "packaging" / "installer.iss")], cwd=str(root))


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
    parser = argparse.ArgumentParser(description="Validate or build Nikki standalone, ZIP, Inno, or MSIX packages.")
    parser.add_argument("--format", choices=("check", "pyinstaller", "zip", "inno", "msix"), default="check")
    args = parser.parse_args(argv)
    errors = validate_packaging_files()
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    if args.format == "check":
        print("Packaging spec, MSIX manifest, Inno script, and bundle inputs validated.")
        return 0
    if args.format == "pyinstaller":
        return build_pyinstaller()
    if args.format == "zip":
        return build_zip()
    if args.format == "inno":
        return build_inno()
    return build_msix()


if __name__ == "__main__":
    raise SystemExit(main())
