"""Build/validate Nikki standalone (PyInstaller), ZIP/TAR.GZ portable, Inno Setup (Windows), DEB (Ubuntu), and DMG (macOS) packages.

Usage:
  python scripts/build_package.py --format check
  python scripts/build_package.py --format check --slim        # also audit dist/Nikki_Slim
  python scripts/build_package.py --format pyinstaller         # full bundle
  python scripts/build_package.py --format pyinstaller --slim  # lightweight bundle
  python scripts/build_package.py --format zip
  python scripts/build_package.py --format targz               # Linux / macOS portable archive
  python scripts/build_package.py --format deb                 # Ubuntu / Debian .deb package
  python scripts/build_package.py --format dmg                 # macOS .dmg disk image
  python scripts/build_package.py --format inno                # Windows full installer
  python scripts/build_package.py --format inno --slim         # Windows slim installer
  python scripts/build_package.py --format msix                # Windows MSIX
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = ROOT / "packaging" / "nikki.spec"
MANIFEST_PATH = ROOT / "packaging" / "Package.appxmanifest"
INNO_SCRIPT = ROOT / "packaging" / "installer.iss"

SLIM_EXCLUDED_PACKAGES = (
    "cv2",
    "mediapipe",
    "playwright",
    "torch",
    "torchaudio",
    "torchvision",
    "transformers",
    "omnivoice",
    "numba",
    "llvmlite",
    "jax",
    "jaxlib",
    "matplotlib",
    "pandas",
    "sklearn",
    "PySide6.QtWebEngineCore",
)
SLIM_FORBIDDEN_PATHS = (
    "cv2",
    "mediapipe",
    "playwright",
    "torch",
    "torchaudio",
    "torchvision",
    "transformers",
    "omnivoice",
    "numba",
    "llvmlite",
    "jax",
    "jaxlib",
    "matplotlib",
    "pandas",
    "sklearn",
    "speech_recognition/pocketsphinx-data",
    "PySide6/Qt6WebEngineCore.dll",
    "PySide6/QtWebEngineProcess.exe",
    "PySide6/translations",
)
SLIM_BUNDLE_BUDGET_MB = {"win32": 450, "darwin": 600, "linux": 600}
SLIM_SETUP_BUDGET_MB = 130
DEB_DEPENDS = (
    "libc6 (>= 2.35)",
    "ca-certificates",
    "libasound2-data",
    "libegl1",
    "libgl1",
    "libpulse0",
    "libwayland-client0",
    "libwayland-cursor0",
    "libwayland-egl1",
    "libwayland-server0",
)
DEB_RECOMMENDS = ("libgtk-3-0 | libgtk-3-0t64", "fonts-noto-color-emoji")


def _budget_mb(env_name: str, default: int) -> int:
    try:
        return int(os.environ.get(env_name, "") or default)
    except ValueError:
        return default


def _tree_size(path: Path) -> int:
    total = 0
    for p in path.rglob("*"):
        try:
            if p.is_file() and not p.is_symlink():
                total += p.stat().st_size
        except OSError:
            pass
    return total


def audit_slim_bundle(dist_dir: Path) -> list[str]:
    """Fail the slim build if a heavy package slipped in or the bundle grew past its budget."""
    errors: list[str] = []
    if not dist_dir.is_dir():
        return [f"Slim bundle not found: {dist_dir}"]
    internal = dist_dir / "_internal"
    if not internal.is_dir():
        internal = dist_dir
    if sys.platform == "win32" and not (internal / "nikki-ctl.exe").is_file():
        errors.append("Slim bundle has no nikki-ctl.exe: Nikki couldn't control the desktop or the browser")
    for rel in SLIM_FORBIDDEN_PATHS:
        if (internal / rel).exists():
            errors.append(f"Slim bundle contains {rel}: it must be an on-demand pack, not bundled")
    platform_key = "linux" if sys.platform.startswith("linux") else sys.platform
    budget = _budget_mb("NIKKI_SLIM_BUNDLE_BUDGET_MB", SLIM_BUNDLE_BUDGET_MB.get(platform_key, 600))
    size_mb = _tree_size(dist_dir) / (1024 * 1024)
    sizes = sorted(((_tree_size(c) if c.is_dir() else c.stat().st_size, c.name) for c in internal.iterdir()), reverse=True)
    for size, name in sizes[:12]:
        print(f"  {size / (1024 * 1024):7.1f} MB  {name}")
    if size_mb > budget:
        errors.append(f"Slim bundle is {size_mb:.0f} MB, over the {budget} MB budget")
    print(f"Slim bundle size: {size_mb:.0f} MB (budget {budget} MB)")
    return errors


def audit_slim_setup(setup_exe: Path) -> list[str]:
    if not setup_exe.is_file():
        return [f"Slim installer not found: {setup_exe}"]
    budget = _budget_mb("NIKKI_SLIM_SETUP_BUDGET_MB", SLIM_SETUP_BUDGET_MB)
    size_mb = setup_exe.stat().st_size / (1024 * 1024)
    print(f"Slim installer size: {size_mb:.1f} MB (budget {budget} MB)")
    if size_mb > budget:
        return [f"Slim installer is {size_mb:.1f} MB, over the {budget} MB budget"]
    return []


def _report(errors: list[str]) -> int:
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    return 1 if errors else 0


def _slim_dist_ok(dist_dir: Path, slim: bool) -> int:
    return _report(audit_slim_bundle(dist_dir)) if slim else 0


INNO_REQUIRED_EXCLUDES = (".env", "\\data", "\\data\\*", "\\.browser_profile", "\\.browser_profile\\*")
INNO_MUST_SHIP = (".env.example", "_internal\\.env.example", "_internal\\somepkg\\data\\file.json")
INNO_INSTALL_DELETE_ALLOWED = ("{app}\\_internal",)


def _inno_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip().lower()
            sections.setdefault(current, [])
            continue
        sections.setdefault(current, []).append(line)
    return sections


def _inno_excludes(pattern: str, rel_path: str) -> bool:
    """Inno Setup's rule: a pattern starting with a backslash matches from the
    bundle root, any other pattern matches the end of a path, at any depth.
    A pattern that matches a folder drops everything inside it."""
    parts = rel_path.split("\\")
    prefixes = ["\\".join(parts[: i + 1]) for i in range(len(parts))]
    if pattern.startswith("\\"):
        return any(fnmatch.fnmatchcase(p, pattern[1:]) for p in prefixes)
    return any(fnmatch.fnmatchcase(p, pattern) or fnmatch.fnmatchcase(p, "*\\" + pattern) for p in prefixes)


def validate_inno_script(text: str, name: str = "installer.iss") -> list[str]:
    """User data, .env and the browser profile must never ship in, or be removed by, an installer."""
    errors: list[str] = []
    sections = _inno_sections(text)
    setup = {k.strip().lower(): v.strip() for k, _s, v in (line.partition("=") for line in sections.get("setup", []))}
    if setup.get("privilegesrequired", "").lower() != "lowest":
        errors.append(f"{name} must install per-user (PrivilegesRequired=lowest)")
    if "{localappdata}" not in setup.get("defaultdirname", "").lower():
        errors.append(f"{name} must install under {{localappdata}} so a standard user can update it")
    file_lines = [line for line in sections.get("files", []) if line.lower().startswith("source:")]
    if not file_lines:
        errors.append(f"{name} has no [Files] Source entry")
    for line in file_lines:
        match = re.search(r'Excludes:\s*"([^"]*)"', line, re.IGNORECASE)
        tokens = {t.strip().lower() for t in match.group(1).split(",")} if match else set()
        for required in INNO_REQUIRED_EXCLUDES:
            if required.lower() not in tokens:
                errors.append(f"{name} must exclude {required} to protect user data and secrets")
        for shipped in INNO_MUST_SHIP:
            hit = sorted(t for t in tokens if t and _inno_excludes(t, shipped.lower()))
            if hit:
                errors.append(f"{name} Excludes {', '.join(hit)} would also drop {shipped}; anchor it with a leading backslash")
    if sections.get("uninstalldelete"):
        errors.append(f"{name} must not have [UninstallDelete]: uninstalling keeps the user's data")
    for line in sections.get("installdelete", []):
        match = re.search(r'Name:\s*"([^"]*)"', line, re.IGNORECASE)
        target = match.group(1).strip().lower() if match else ""
        if target not in {t.lower() for t in INNO_INSTALL_DELETE_ALLOWED}:
            errors.append(f"{name} [InstallDelete] may only clear {INNO_INSTALL_DELETE_ALLOWED[0]}, not {target or line!r}")
    return errors


def validate_packaging_files(root: Path = ROOT) -> list[str]:
    """Validate spec, MSIX manifest XML, asset/license exclusions, and required bundled files."""
    errors: list[str] = version_errors(root)
    spec = root / "packaging" / "nikki.spec"
    slim_spec = root / "packaging" / "nikki_slim.spec"
    manifest = root / "packaging" / "Package.appxmanifest"
    for spec_path in (spec, slim_spec):
        if not spec_path.is_file():
            errors.append(f"Missing PyInstaller spec: {spec_path}")
        else:
            txt = spec_path.read_text(encoding="utf-8")
            before_excludes, sep, excludes_part = txt.partition("excludes =")
            if not sep:
                errors.append(f"Missing excludes list in {spec_path}")
            else:
                for gpl_pkg in ("phonemizer", "espeakng_loader"):
                    if gpl_pkg in before_excludes:
                        errors.append(f"{spec_path.name} references {gpl_pkg} before excludes")
                    if gpl_pkg not in excludes_part:
                        errors.append(f"{spec_path.name} does not exclude {gpl_pkg}")
                if spec_path == slim_spec:
                    for heavy in SLIM_EXCLUDED_PACKAGES:
                        if f'"{heavy}"' not in excludes_part:
                            errors.append(f"{spec_path.name} does not exclude heavy package {heavy}")
                for restricted in ("nikki/assets/3d/michelle", "nikki/assets/3d/clonex", "nikki/assets/3d/mira"):
                    if restricted not in txt:
                        errors.append(f"{spec_path.name} missing restricted asset filter: {restricted}")
    if not manifest.is_file():
        errors.append(f"Missing MSIX manifest: {manifest}")
    else:
        try:
            ET.parse(manifest)
        except ET.ParseError as exc:
            errors.append(f"Invalid XML in {manifest}: {exc}")
    entitlements = root / "packaging" / "nikki.entitlements"
    if not entitlements.is_file():
        errors.append(f"Missing macOS entitlements: {entitlements}")
    else:
        try:
            ET.parse(entitlements)
        except ET.ParseError as exc:
            errors.append(f"Invalid XML in {entitlements}: {exc}")
    icns = root / "nikki" / "assets" / "nikki.icns"
    if not icns.is_file():
        errors.append(f"Missing macOS icon: {icns}")
    elif icns.read_bytes()[:4] != b"icns":
        errors.append(f"Invalid macOS .icns header in {icns}")
    for iss_name in ("installer.iss", "installer_slim.iss"):
        iss_path = root / "packaging" / iss_name
        if not iss_path.is_file():
            errors.append(f"Missing Inno Setup script: {iss_path}")
        else:
            errors.extend(validate_inno_script(iss_path.read_text(encoding="utf-8"), iss_name))
    for rel in ("main.py", "nikki/assets", ".env.example", "THIRD_PARTY_NOTICES.md", "LICENSE"):
        if not (root / rel).exists():
            errors.append(f"Missing required bundle input: {rel}")
    return errors


def find_pyinstaller() -> list[str] | None:
    """Find pyinstaller either as a binary or through current python -m PyInstaller."""
    exe_name = "pyinstaller.exe" if sys.platform == "win32" else "pyinstaller"
    scripts_dir = "Scripts" if sys.platform == "win32" else "bin"
    venv_pyinstaller = Path(sys.prefix) / scripts_dir / exe_name
    if venv_pyinstaller.is_file():
        return [str(venv_pyinstaller)]
    root_venv_pyinstaller = ROOT / ".venv" / scripts_dir / exe_name
    if root_venv_pyinstaller.is_file():
        return [str(root_venv_pyinstaller)]
    which = shutil.which("pyinstaller")
    if which:
        return [which]
    try:
        import PyInstaller
        return [sys.executable, "-m", "PyInstaller"]
    except ImportError:
        return None


def populate_bundle_extras(
    dist_dir: Path,
    slim: bool = False,
    portable: bool = False,
    root: Path = ROOT,
) -> None:
    """Populate clean bundle extras (README, .env.example, license, icon) and optionally portable markers/folders."""
    if not dist_dir.is_dir():
        return
    env_ex = root / ".env.example"
    if env_ex.is_file():
        shutil.copy2(env_ex, dist_dir / ".env.example")

    for f in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        src = root / f
        if src.is_file():
            shutil.copy2(src, dist_dir / f)

    _icon_names = ("nikki.png", "nikki.ico") if sys.platform == "win32" else (
        ("nikki.png", "nikki.icns") if sys.platform == "darwin" else ("nikki.png",)
    )
    for asset_name in _icon_names:
        asset_src = root / "nikki" / "assets" / asset_name
        if asset_src.is_file():
            shutil.copy2(asset_src, dist_dir / asset_name)

    for stale_dir in ("data", ".browser_profile"):
        stale_path = dist_dir / stale_dir
        if stale_path.exists():
            shutil.rmtree(stale_path, ignore_errors=True)

    launch_bat = dist_dir / "Launch_Nikki.bat"
    hub_bat = dist_dir / "Launch_App_Hub.bat"
    launch_sh = dist_dir / "launch_nikki.sh"
    hub_sh = dist_dir / "launch_app_hub.sh"
    desktop_file = dist_dir / "nikki.desktop"
    portable_txt = dist_dir / "portable.txt"

    if portable:
        if sys.platform == "win32":
            launch_bat.write_text(
                "@echo off\r\n"
                "title Nikki AI Companion\r\n"
                "cd /d \"%~dp0\"\r\n"
                "start \"\" \"%~dp0Nikki.exe\"\r\n",
                encoding="utf-8",
            )
            hub_bat.write_text(
                "@echo off\r\n"
                "title Nikki Control Hub\r\n"
                "cd /d \"%~dp0\"\r\n"
                "start \"\" \"%~dp0Nikki.exe\" --app\r\n",
                encoding="utf-8",
            )
        else:
            launch_sh.write_text(
                "#!/usr/bin/env bash\n"
                "DIR=\"$(cd \"$(dirname \"${BASH_SOURCE[0]}\")\" && pwd)\"\n"
                "exec \"$DIR/Nikki\" \"$@\"\n",
                encoding="utf-8",
            )
            hub_sh.write_text(
                "#!/usr/bin/env bash\n"
                "DIR=\"$(cd \"$(dirname \"${BASH_SOURCE[0]}\")\" && pwd)\"\n"
                "exec \"$DIR/Nikki\" --app \"$@\"\n",
                encoding="utf-8",
            )
            for sh_path in (launch_sh, hub_sh):
                sh_path.chmod(sh_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            if sys.platform.startswith("linux"):
                desktop_file.write_text(
                    "[Desktop Entry]\n"
                    "Type=Application\n"
                    "Name=Nikki\n"
                    "Comment=AI Desktop Companion\n"
                    "Exec=./launch_nikki.sh\n"
                    "Icon=nikki\n"
                    "Terminal=false\n"
                    "Categories=Utility;ArtificialIntelligence;\n",
                    encoding="utf-8",
                )
        portable_txt.write_text(
            "# Nikki Portable Marker\r\n"
            "# Presence of this file tells Nikki to keep data, logs, and configuration inside this folder.\r\n",
            encoding="utf-8",
        )
        data_dir = dist_dir / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "appearance.json").write_text(
            '{\n  "accessory": null,\n  "size": "normal",\n  "speed": "normal",\n  "skin": "nikki",\n  "custom_scale": 1.0,\n  "avatar_mode": "3d",\n  "avatar_3d_model": "robot"\n}\n',
            encoding="utf-8",
        )
    else:
        for extra in (launch_bat, hub_bat, launch_sh, hub_sh, desktop_file, portable_txt):
            extra.unlink(missing_ok=True)

    readme_txt = dist_dir / "README.txt"
    newline = "\r\n" if sys.platform == "win32" else "\n"
    exe_label = "Nikki.exe" if sys.platform == "win32" else "./Nikki"
    data_loc = (
        "%LOCALAPPDATA%\\Nikki"
        if sys.platform == "win32"
        else ("~/Library/Application Support/Nikki" if sys.platform == "darwin" else "~/.local/share/Nikki")
    )
    mode_note = (
        f"PORTABLE MODE:{newline}"
        f"  - Because 'portable.txt' is in this folder, all conversations, appearance,{newline}"
        f"    and preferences are stored locally alongside {exe_label}.{newline}{newline}"
        if portable
        else f"DATA & PRIVACY:{newline}"
        f"  - Installed builds store user data, preferences, and encrypted API keys under{newline}"
        f"    {data_loc} (never inside the program install directory).{newline}{newline}"
    )
    readme_content = (
        "===============================================================================\n"
        "                           NIKKI - AI DESKTOP COMPANION\n"
        "===============================================================================\n\n"
        "QUICK START:\n"
        f"  1. Launch Nikki ({exe_label}, or Nikki.app on macOS).\n"
        "  2. Complete the first-run Permissions & Setup dialogs (name, city, optional API key).\n"
        "  3. Tap / Click on Nikki to speak with her, or double-click for text chat.\n\n"
        "INTERACTIONS:\n"
        "  - Click / Tap: Starts voice listening (Tap-to-Talk).\n"
        "  - Double-Click: Opens the floating text Chat Bar.\n"
        "  - Right-Click: Opens the Context Menu (Appearance, Setup, Hub, Settings).\n"
        "  - Drag: Left-click and hold anywhere on Nikki to move her around the screen.\n\n"
        "APP CONTROL HUB:\n"
        f"  - Choose 'Open App Control Hub' in the right-click menu or run '{exe_label} --app'\n"
        "    to manage chat history, voice settings, permissions, and AI providers.\n\n"
        "3D & 2D AVATARS:\n"
        "  - Ships with Robot (3D, CC0 1.0) as the default 3D companion plus 2D sprite skins.\n"
        "  - See THIRD_PARTY_NOTICES.md for asset and dependency license details.\n\n"
        "OPTIONAL AI SETUP (CLOUD OR LOCAL):\n"
        "  - Enter an OpenAI / Gemini / Ollama endpoint & key directly in Setup or Control Hub.\n"
        "    No manual .env editing needed.\n\n"
    ).replace("\n", newline) + mode_note + (
        "===============================================================================\n"
    ).replace("\n", newline)
    readme_txt.write_text(readme_content, encoding="utf-8")


def build_rust_engine(root: Path = ROOT) -> int:
    """The Windows app controls the desktop and the browser through nikki-ctl.exe, so every bundle carries it."""
    if sys.platform != "win32":
        return 0
    exe = root / "native" / "target" / "release" / "nikki-ctl.exe"
    cargo = shutil.which("cargo")
    if cargo is None:
        if exe.is_file():
            print(f"cargo isn't installed; using the existing {exe}")
            return 0
        print("cargo isn't installed and nikki-ctl.exe hasn't been built. Install Rust from https://rustup.rs", file=sys.stderr)
        return 1
    rc = subprocess.call([cargo, "build", "--release", "--locked", "-p", "nikki-ctl"], cwd=str(root / "native"))
    if rc != 0:
        print("nikki-ctl didn't build. If the file is in use, quit Nikki and try again.", file=sys.stderr)
    return rc


def build_pyinstaller(root: Path = ROOT, slim: bool = False, portable: bool = False) -> int:
    cmd = find_pyinstaller()
    if cmd is None:
        print("PyInstaller is not installed. Install it with: pip install pyinstaller", file=sys.stderr)
        return 2
    spec = "nikki_slim.spec" if slim else "nikki.spec"
    full_cmd = cmd + ["--noconfirm", "--clean", str(root / "packaging" / spec)]
    label = "SLIM (AI downloads on first run)" if slim else "FULL"
    print(f"Building {label} standalone application with: {' '.join(full_cmd)}")
    rc = build_rust_engine(root)
    if rc != 0:
        return rc
    rc = subprocess.call(full_cmd, cwd=str(root))
    if rc == 0:
        dist_name = "Nikki_Slim" if slim else "Nikki_App"
        populate_bundle_extras(root / "dist" / dist_name, slim=slim, portable=portable, root=root)
        rc = _slim_dist_ok(root / "dist" / dist_name, slim)
    return rc


_VERSION_FILES = (
    ("pyproject.toml", r'^version\s*=\s*"([^"]+)"', ""),
    ("packaging/installer.iss", r'^#define MyAppVersion "([^"]+)"', ""),
    ("packaging/installer_slim.iss", r'^#define MyAppVersion "([^"]+)"', ""),
    ("packaging/Package.appxmanifest", r'\bVersion="([0-9.]+)"', ".0"),
)


_VERSION_FILES = (
    ("pyproject.toml", r'^version\s*=\s*"([^"]+)"', ""),
    ("packaging/installer.iss", r'^#define MyAppVersion "([^"]+)"', ""),
    ("packaging/installer_slim.iss", r'^#define MyAppVersion "([^"]+)"', ""),
    ("packaging/Package.appxmanifest", r'\bVersion="([0-9.]+)"', ".0"),
)


def _get_version_str(root: Path = ROOT) -> str:
    text = (root / "nikki" / "core" / "version.py").read_text(encoding="utf-8")
    m = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not m:
        raise RuntimeError("APP_VERSION not found in nikki/core/version.py")
    return m.group(1)


def version_errors(root: Path = ROOT, env: dict | None = None) -> list[str]:
    env = os.environ if env is None else env
    try:
        version = _get_version_str(root)
    except OSError:
        return ["Missing or unreadable nikki/core/version.py: the release version cannot be checked"]
    except RuntimeError as exc:
        return [str(exc)]
    errors = []
    for rel, pattern, suffix in _VERSION_FILES:
        path = root / rel
        if not path.is_file():
            continue
        m = re.search(pattern, path.read_text(encoding="utf-8"), re.MULTILINE)
        if m and m.group(1) != version + suffix:
            errors.append(f"{rel} says {m.group(1)}, nikki/core/version.py says {version}")
    tag = env.get("GITHUB_REF_NAME", "") if env.get("GITHUB_REF_TYPE") == "tag" else ""
    if tag.startswith("v") and tag != f"v{version}":
        errors.append(f"tag {tag} does not match nikki/core/version.py ({version})")
    return errors


def _platform_tag() -> str:
    os_name = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    arch = platform.machine().lower() or "x86_64"
    return f"{os_name}_{arch}"


def _sanitize_release_name(release_name: str | None) -> str:
    """Return a filesystem-safe release tag for artifact filenames."""
    raw = (release_name or "").strip()
    if not raw:
        return f"v{_get_version_str()}"
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip("-._")
    return cleaned or f"v{_get_version_str()}"


def build_zip(root: Path = ROOT, rebuild: bool = False, slim: bool = False, release_name: str | None = None) -> int:
    dist_name = "Nikki_Slim" if slim else "Nikki_App"
    dist_dir = root / "dist" / dist_name
    if rebuild or not dist_dir.is_dir():
        rc = build_pyinstaller(root, slim=slim, portable=True)
        if rc != 0:
            return rc
    else:
        populate_bundle_extras(dist_dir, slim=slim, portable=True, root=root)
        rc = _slim_dist_ok(dist_dir, slim)
        if rc != 0:
            return rc
    version_str = _sanitize_release_name(release_name)
    suffix = "_Slim" if slim else ""
    out_zip = root / "dist" / f"Nikki_{version_str}{suffix}_Portable_{_platform_tag()}"
    app_bundle = root / "dist" / "Nikki.app"
    if sys.platform == "darwin" and app_bundle.is_dir():
        ditto = shutil.which("ditto")
        zip_path = Path(f"{out_zip}.zip")
        if ditto:
            print(f"Creating macOS app zip with ditto: {zip_path}")
            return subprocess.call([ditto, "-c", "-k", "--sequesterRsrc", "--keepParent", str(app_bundle), str(zip_path)], cwd=str(root))
    print(f"Creating portable zip: {out_zip}.zip")
    shutil.make_archive(str(out_zip), "zip", root_dir=str(root / "dist"), base_dir=dist_name)
    print(f"Portable zip created at: {out_zip}.zip")
    return 0


def build_targz(root: Path = ROOT, rebuild: bool = False, slim: bool = False, release_name: str | None = None) -> int:
    """Create a .tar.gz archive preserving executable permissions (for Ubuntu/Linux & macOS)."""
    dist_name = "Nikki_Slim" if slim else "Nikki_App"
    dist_dir = root / "dist" / dist_name
    if rebuild or not dist_dir.is_dir():
        rc = build_pyinstaller(root, slim=slim, portable=True)
        if rc != 0:
            return rc
    else:
        populate_bundle_extras(dist_dir, slim=slim, portable=True, root=root)
        rc = _slim_dist_ok(dist_dir, slim)
        if rc != 0:
            return rc
    version_str = _sanitize_release_name(release_name)
    suffix = "_Slim" if slim else ""
    out_tar = root / "dist" / f"Nikki_{version_str}{suffix}_{_platform_tag()}.tar.gz"
    print(f"Creating tar.gz archive: {out_tar}")
    with tarfile.open(out_tar, "w:gz") as tar:
        tar.add(dist_dir, arcname=dist_name)
    print(f"Archive created at: {out_tar}")
    return 0


def build_deb(root: Path = ROOT, rebuild: bool = False, slim: bool = False, release_name: str | None = None) -> int:
    """Build an Ubuntu/Debian .deb package installing Nikki to /opt/nikki."""
    if not sys.platform.startswith("linux"):
        print("--format deb is only supported on Linux (Ubuntu/Debian).", file=sys.stderr)
        return 2
    dpkg_deb = shutil.which("dpkg-deb")
    if dpkg_deb is None:
        print("dpkg-deb not found on PATH; cannot build .deb package.", file=sys.stderr)
        return 2
    dist_name = "Nikki_Slim" if slim else "Nikki_App"
    dist_dir = root / "dist" / dist_name
    if rebuild or not dist_dir.is_dir():
        rc = build_pyinstaller(root, slim=slim, portable=False)
        if rc != 0:
            return rc
    else:
        populate_bundle_extras(dist_dir, slim=slim, portable=False, root=root)
        rc = _slim_dist_ok(dist_dir, slim)
        if rc != 0:
            return rc

    version = _get_version_str()
    release_label = _sanitize_release_name(release_name)
    machine = platform.machine().lower()
    deb_arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(machine, "amd64")
    pkg_name = "nikki-slim" if slim else "nikki"
    stage = root / "dist" / f"{pkg_name}_{release_label}_{deb_arch}"
    if stage.exists():
        shutil.rmtree(stage)

    opt_dir = stage / "opt" / "nikki"
    bin_dir = stage / "usr" / "local" / "bin"
    apps_dir = stage / "usr" / "share" / "applications"
    icon_dir = stage / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps"
    debian_dir = stage / "DEBIAN"
    for d in (opt_dir, bin_dir, apps_dir, icon_dir, debian_dir):
        d.mkdir(parents=True, exist_ok=True)

    shutil.copytree(dist_dir, opt_dir, dirs_exist_ok=True, symlinks=True)
    nikki_bin = opt_dir / "Nikki"
    if nikki_bin.is_file():
        nikki_bin.chmod(nikki_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    wrapper = bin_dir / "nikki"
    wrapper.write_text("#!/usr/bin/env bash\nexec /opt/nikki/Nikki \"$@\"\n", encoding="utf-8")
    wrapper.chmod(0o755)

    for size in (16, 24, 32, 48, 64, 128, 256, 512):
        sized_src = root / "nikki" / "assets" / "logo" / f"nikki-{size}.png"
        if sized_src.is_file():
            sized_dir = stage / "usr" / "share" / "icons" / "hicolor" / f"{size}x{size}" / "apps"
            sized_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sized_src, sized_dir / "nikki.png")
    png_src = root / "nikki" / "assets" / "nikki.png"
    if png_src.is_file() and not (icon_dir / "nikki.png").is_file():
        shutil.copy2(png_src, icon_dir / "nikki.png")

    (apps_dir / "nikki.desktop").write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Nikki\n"
        "Comment=AI Desktop Companion\n"
        "Exec=/usr/local/bin/nikki\n"
        "Icon=nikki\n"
        "Terminal=false\n"
        "Categories=Utility;ArtificialIntelligence;\n",
        encoding="utf-8",
    )

    control_text = (
        f"Package: {pkg_name}\n"
        f"Version: {version}\n"
        "Section: utils\n"
        "Priority: optional\n"
        f"Architecture: {deb_arch}\n"
        f"Depends: {', '.join(DEB_DEPENDS)}\n"
        f"Recommends: {', '.join(DEB_RECOMMENDS)}\n"
        "Maintainer: Nikki Contributors <noreply@example.com>\n"
        "Description: Nikki AI Desktop Companion\n"
        " Interactive 3D/2D desktop companion with voice, chat, and automation.\n"
    )
    (debian_dir / "control").write_text(control_text, encoding="utf-8")

    out_deb = root / "dist" / f"{pkg_name}_{release_label}_{deb_arch}.deb"
    print(f"Building Debian package: {out_deb}")
    return subprocess.call([dpkg_deb, "--build", "--root-owner-group", str(stage), str(out_deb)], cwd=str(root))


def build_dmg(root: Path = ROOT, rebuild: bool = False, slim: bool = False, release_name: str | None = None) -> int:
    """Build a macOS .dmg disk image containing Nikki.app."""
    if sys.platform != "darwin":
        print("--format dmg is only supported on macOS.", file=sys.stderr)
        return 2
    hdiutil = shutil.which("hdiutil")
    if hdiutil is None:
        print("hdiutil not found on PATH; cannot create .dmg.", file=sys.stderr)
        return 2
    app_bundle = root / "dist" / "Nikki.app"
    if rebuild or not app_bundle.is_dir():
        rc = build_pyinstaller(root, slim=slim, portable=False)
        if rc != 0:
            return rc
    if not app_bundle.is_dir():
        print(f"Expected macOS app bundle at {app_bundle}, but it was not found.", file=sys.stderr)
        return 1

    version_str = _sanitize_release_name(release_name)
    suffix = "_Slim" if slim else ""
    arch = platform.machine().lower() or "universal"
    stage = root / "dist" / "dmg_stage"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True, exist_ok=True)
    try:
        ditto = shutil.which("ditto")
        staged_app = stage / "Nikki.app"
        if ditto:
            rc = subprocess.call([ditto, str(app_bundle), str(staged_app)], cwd=str(root))
            if rc != 0:
                return rc
        else:
            shutil.copytree(app_bundle, staged_app, symlinks=True)
        apps_link = stage / "Applications"
        if not apps_link.exists():
            apps_link.symlink_to("/Applications")

        out_dmg = root / "dist" / f"Nikki_{version_str}{suffix}_macOS_{arch}.dmg"
        if out_dmg.exists():
            out_dmg.unlink()
        print(f"Creating macOS DMG: {out_dmg}")
        rc = 1
        for attempt in range(1, 4):
            rc = subprocess.call(
                [hdiutil, "create", "-volname", "Nikki", "-srcfolder", str(stage), "-ov", "-format", "UDZO", str(out_dmg)],
                cwd=str(root),
            )
            if rc == 0:
                break
            if attempt < 3:
                print(f"hdiutil create failed (attempt {attempt}/3, exit {rc}); retrying...", file=sys.stderr)
                time.sleep(3)
        return rc
    finally:
        shutil.rmtree(stage, ignore_errors=True)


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


def build_inno(root: Path = ROOT, rebuild: bool = False, slim: bool = False, release_name: str | None = None) -> int:
    dist_name = "Nikki_Slim" if slim else "Nikki_App"
    dist_dir = root / "dist" / dist_name
    if rebuild or not dist_dir.is_dir():
        rc = build_pyinstaller(root, slim=slim, portable=False)
        if rc != 0:
            return rc
    else:
        populate_bundle_extras(dist_dir, slim=slim, portable=False, root=root)
        rc = _slim_dist_ok(dist_dir, slim)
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
    iss = "installer_slim.iss" if slim else "installer.iss"
    label = "SLIM" if slim else "FULL"
    print(f"Compiling {label} Windows Installer with: {iscc} packaging/{iss}")
    res = subprocess.call([iscc, f"/DMyAppVersion={_get_version_str()}", str(root / "packaging" / iss)], cwd=str(root))
    if res == 0:
        version_str = _sanitize_release_name(release_name)
        base_name = "Nikki_Slim_Setup" if slim else "Nikki_Setup"
        src_exe = root / "dist" / f"{base_name}.exe"
        versioned_exe = root / "dist" / f"{base_name}_{version_str}.exe"
        if slim and _report(audit_slim_setup(src_exe)):
            return 1
        if src_exe.is_file():
            shutil.copy2(src_exe, versioned_exe)
            print(f"Versioned installer created at: {versioned_exe}")
    return res


def _populate_msix_assets(assets_dir: Path, root: Path = ROOT) -> None:
    assets_dir.mkdir(parents=True, exist_ok=True)
    targets = {
        "StoreLogo.png": (50, root / "nikki" / "assets" / "logo" / "nikki-48.png"),
        "Square44x44Logo.png": (44, root / "nikki" / "assets" / "logo" / "nikki-48.png"),
        "Square150x150Logo.png": (150, root / "nikki" / "assets" / "logo" / "nikki-256.png"),
    }
    master = root / "nikki" / "assets" / "logo" / "nikki-logo-master.png"
    src_img = master if master.is_file() else (root / "nikki" / "assets" / "nikki.png")
    try:
        from PIL import Image

        if src_img.is_file():
            with Image.open(src_img) as im:
                rgba = im.convert("RGBA")
                for name, (px, _fallback) in targets.items():
                    rgba.resize((px, px), Image.Resampling.LANCZOS).save(assets_dir / name)
            return
    except Exception:
        pass
    for name, (_px, fallback) in targets.items():
        if fallback.is_file():
            shutil.copy2(fallback, assets_dir / name)


def build_msix(root: Path = ROOT, release_name: str | None = None) -> int:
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
    _populate_msix_assets(stage / "Assets", root)
    out_msix = root / "dist" / (f"Nikki_{_sanitize_release_name(release_name)}.msix" if release_name else "Nikki.msix")
    return subprocess.call([makeappx, "pack", "/o", "/d", str(stage), "/p", str(out_msix)], cwd=str(root))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate or build Nikki standalone, ZIP, TAR.GZ, DEB (Ubuntu), DMG (macOS), Inno, or MSIX packages."
    )
    parser.add_argument(
        "--format",
        choices=("check", "pyinstaller", "zip", "targz", "deb", "dmg", "inno", "msix"),
        default="check",
    )
    parser.add_argument("--rebuild", action="store_true", help="Force rebuild pyinstaller binaries even if dist/Nikki exists.")
    parser.add_argument("--slim", action="store_true", help="Build lightweight bundle (add-ons and models download on use); fails if it goes over its size budget.")
    parser.add_argument("--release-name", default=None, help="Custom release label used in output artifact filenames (defaults to v<APP_VERSION>).")
    args = parser.parse_args(argv)
    errors = validate_packaging_files()
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    if args.format == "check":
        if args.slim and (ROOT / "dist" / "Nikki_Slim").is_dir():
            rc = _slim_dist_ok(ROOT / "dist" / "Nikki_Slim", True)
            if rc != 0:
                return rc
        print("Packaging spec, MSIX manifest, Inno script, and bundle inputs validated.")
        return 0
    if args.format == "pyinstaller":
        return build_pyinstaller(slim=args.slim)
    if args.format == "zip":
        return build_zip(rebuild=args.rebuild, slim=args.slim, release_name=args.release_name)
    if args.format == "targz":
        return build_targz(rebuild=args.rebuild, slim=args.slim, release_name=args.release_name)
    if args.format == "deb":
        return build_deb(rebuild=args.rebuild, slim=args.slim, release_name=args.release_name)
    if args.format == "dmg":
        return build_dmg(rebuild=args.rebuild, slim=args.slim, release_name=args.release_name)
    if args.format == "inno":
        return build_inno(rebuild=args.rebuild, slim=args.slim, release_name=args.release_name)
    return build_msix(release_name=args.release_name)


if __name__ == "__main__":
    raise SystemExit(main())
