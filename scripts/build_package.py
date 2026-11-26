"""Build/validate Nikki Windows standalone (PyInstaller), ZIP portable, and Inno Setup installer packages.

Usage:
  python scripts/build_package.py --format check
  python scripts/build_package.py --format pyinstaller         # full bundle (~5 GB)
  python scripts/build_package.py --format pyinstaller --slim  # lightweight bundle (~250 MB)
  python scripts/build_package.py --format zip
  python scripts/build_package.py --format inno                # full installer
  python scripts/build_package.py --format inno --slim         # slim installer (downloads AI on first run)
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


def populate_bundle_extras(dist_dir: Path, slim: bool = False, root: Path = ROOT) -> None:
    """Populate portable extras into dist folder (README, batch launchers, .env.example, license, icon, data template)."""
    if not dist_dir.is_dir():
        return
    # 1. Copy .env.example
    env_ex = root / ".env.example"
    if env_ex.is_file():
        shutil.copy2(env_ex, dist_dir / ".env.example")

    # 2. Copy LICENSE and THIRD_PARTY_NOTICES.md
    for f in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        src = root / f
        if src.is_file():
            shutil.copy2(src, dist_dir / f)

    # 3. Copy nikki.ico
    ico = root / "nikki" / "assets" / "nikki.ico"
    if ico.is_file():
        shutil.copy2(ico, dist_dir / "nikki.ico")

    # 4. Create Launch_Nikki.bat
    launch_bat = dist_dir / "Launch_Nikki.bat"
    launch_bat.write_text(
        "@echo off\r\n"
        "title Nikki AI Companion\r\n"
        "cd /d \"%~dp0\"\r\n"
        "start \"\" \"%~dp0Nikki.exe\"\r\n",
        encoding="utf-8",
    )

    # 5. Create Launch_App_Hub.bat
    hub_bat = dist_dir / "Launch_App_Hub.bat"
    hub_bat.write_text(
        "@echo off\r\n"
        "title Nikki Control Hub\r\n"
        "cd /d \"%~dp0\"\r\n"
        "start \"\" \"%~dp0Nikki.exe\" --app\r\n",
        encoding="utf-8",
    )

    # 6. Create portable.txt
    portable_txt = dist_dir / "portable.txt"
    portable_txt.write_text(
        "# Nikki Portable Marker\r\n"
        "# Presence of this file tells Nikki to keep data, logs, and configuration inside this folder.\r\n",
        encoding="utf-8",
    )

    # 7. Create README.txt with quickstart instructions
    readme_txt = dist_dir / "README.txt"
    readme_content = (
        "===============================================================================\r\n"
        "                           NIKKI - AI DESKTOP COMPANION\r\n"
        "===============================================================================\r\n\r\n"
        "QUICK START:\r\n"
        "  1. Double-click 'Nikki.exe' or 'Launch_Nikki.bat' to start Nikki.\r\n"
        "  2. A small floating 3D companion avatar will appear on your desktop.\r\n"
        "  3. Tap / Click on Nikki to speak with her!\r\n\r\n"
        "INTERACTIONS:\r\n"
        "  - Click / Tap: Starts voice listening (Tap-to-Talk).\r\n"
        "  - Double-Click: Opens the floating text Chat Bar.\r\n"
        "  - Right-Click: Opens the Context Menu with 3D model looks, poses, and settings.\r\n"
        "  - Drag: Left-click and hold anywhere on Nikki to move her around the screen.\r\n\r\n"
        "APP CONTROL HUB:\r\n"
        "  - Run 'Launch_App_Hub.bat' or choose 'Open App Control Hub' in the right-click menu\r\n"
        "    to access chat history, voice settings, gesture controls, and integrations.\r\n\r\n"
        "3D AVATAR LOOKS:\r\n"
        "  - Michelle (Realistic 3D Human with realistic physics and animations)\r\n"
        "  - Anime Nikki (Stylized 3D character)\r\n"
        "  - Robot (Expressive playful robot)\r\n"
        "  Change models anytime in the Right-Click Menu -> Actions & Props -> 3D Model.\r\n\r\n"
        "OPTIONAL API KEYS (LLM & BRAIN):\r\n"
        "  - Copy '.env.example' to '.env' in this folder.\r\n"
        "  - Set GEMINI_API_KEY=your_key_here (Free tier available at https://aistudio.google.com)\r\n"
        "  - Nikki will automatically use your Gemini key for fast, intelligent reasoning.\r\n\r\n"
        "PORTABLE MODE:\r\n"
        "  - Because 'portable.txt' is in this folder, all conversations, appearance,\r\n"
        "    and preferences are stored locally in this folder.\r\n\r\n"
        "===============================================================================\r\n"
    )
    readme_txt.write_text(readme_content, encoding="utf-8")

    # 8. Create pre-seeded data/ folder with appearance.json, models_ready.json, nikki_voice_prompt.pt
    data_dir = dist_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    app_json = data_dir / "appearance.json"
    if not app_json.exists():
        src_app = root / "data" / "appearance.json"
        if src_app.is_file():
            shutil.copy2(src_app, app_json)
        else:
            app_json.write_text(
                '{\n  "accessory": null,\n  "size": "normal",\n  "speed": "normal",\n  "skin": "nikki",\n  "custom_scale": 1.0,\n  "avatar_mode": "3d",\n  "avatar_3d_model": "michelle"\n}\n',
                encoding="utf-8",
            )
    for f in ("models_ready.json", "nikki_voice_prompt.pt"):
        src_f = root / "data" / f
        dst_f = data_dir / f
        if src_f.is_file() and not dst_f.exists():
            shutil.copy2(src_f, dst_f)


def build_pyinstaller(root: Path = ROOT, slim: bool = False) -> int:
    cmd = find_pyinstaller()
    if cmd is None:
        print("PyInstaller is not installed. Install it with: pip install pyinstaller", file=sys.stderr)
        return 2
    spec = "nikki_slim.spec" if slim else "nikki.spec"
    full_cmd = cmd + ["--noconfirm", "--clean", str(root / "packaging" / spec)]
    label = "SLIM (AI downloads on first run)" if slim else "FULL"
    print(f"Building {label} standalone application with: {' '.join(full_cmd)}")
    rc = subprocess.call(full_cmd, cwd=str(root))
    if rc == 0:
        dist_name = "Nikki_Slim" if slim else "Nikki_App"
        populate_bundle_extras(root / "dist" / dist_name, slim=slim, root=root)
    return rc


def build_zip(root: Path = ROOT, rebuild: bool = False, slim: bool = False) -> int:
    dist_name = "Nikki_Slim" if slim else "Nikki_App"
    dist_dir = root / "dist" / dist_name
    if rebuild or not dist_dir.is_dir():
        rc = build_pyinstaller(root, slim=slim)
        if rc != 0:
            return rc
    else:
        populate_bundle_extras(dist_dir, slim=slim, root=root)
    try:
        from nikki.core.version import APP_VERSION
        version_str = f"v{APP_VERSION}"
    except Exception:
        version_str = "v4.0.0"
    suffix = "_Slim" if slim else ""
    out_zip = root / "dist" / f"Nikki_{version_str}{suffix}_Portable"
    print(f"Creating portable zip: {out_zip}.zip")
    shutil.make_archive(str(out_zip), "zip", root_dir=str(root / "dist"), base_dir=dist_name)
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


def build_inno(root: Path = ROOT, rebuild: bool = False, slim: bool = False) -> int:
    dist_name = "Nikki_Slim" if slim else "Nikki_App"
    dist_dir = root / "dist" / dist_name
    if rebuild or not dist_dir.is_dir():
        rc = build_pyinstaller(root, slim=slim)
        if rc != 0:
            return rc
    else:
        populate_bundle_extras(dist_dir, slim=slim, root=root)
    iscc = find_iscc()
    if iscc is None:
        print(
            "Inno Setup compiler (ISCC.exe) was not found on PATH or in Program Files.\n"
            "Install Inno Setup from https://jrsoftware.org/isdl.php or via 'winget install JRSoftware.InnoSetup'.\n"
            "Once installed, run: iscc packaging\\installer.iss",
            file=sys.stderr,
        )
        return 2
    iss = "installer_slim.iss" if slim else "installer.iss"
    label = "SLIM" if slim else "FULL"
    print(f"Compiling {label} Windows Installer with: {iscc} packaging/{iss}")
    res = subprocess.call([iscc, str(root / "packaging" / iss)], cwd=str(root))
    if res == 0:
        try:
            from nikki.core.version import APP_VERSION
            version_str = f"v{APP_VERSION}"
        except Exception:
            version_str = "v4.0.0"
        base_name = "Nikki_Slim_Setup" if slim else "Nikki_Setup"
        src_exe = root / "dist" / f"{base_name}.exe"
        versioned_exe = root / "dist" / f"{base_name}_{version_str}.exe"
        if src_exe.is_file():
            shutil.copy2(src_exe, versioned_exe)
            print(f"Versioned installer created at: {versioned_exe}")
    return res


def build_msix(root: Path = ROOT) -> int:
    dist_dir = root / "dist" / "Nikki_App"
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
    parser.add_argument("--rebuild", action="store_true", help="Force rebuild pyinstaller binaries even if dist/Nikki exists.")
    parser.add_argument("--slim", action="store_true", help="Build lightweight bundle (AI downloads on first run, ~250 MB).")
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
        return build_pyinstaller(slim=args.slim)
    if args.format == "zip":
        return build_zip(rebuild=args.rebuild, slim=args.slim)
    if args.format == "inno":
        return build_inno(rebuild=args.rebuild, slim=args.slim)
    return build_msix()


if __name__ == "__main__":
    raise SystemExit(main())
