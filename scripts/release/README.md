# Nikki Release Build Scripts

Separate scripts for building lightweight Nikki packages with your own **release name**, **git branch**, **size profile**, and **target platform**.

## Interactive launcher (recommended)

Works on Windows, macOS, and Linux:

```bash
python scripts/release/build_launcher.py
```

Non-interactive example:

```bash
python scripts/release/build_launcher.py --release-name v5.0.0-lite --branch main --platform windows --profile slim --format inno --rebuild
```

## Separate platform scripts

| Platform | Script | Supported formats |
| --- | --- | --- |
| Windows | `scripts/release/build_windows.ps1` | `inno`, `zip`, `pyinstaller`, `msix`, `check` |
| macOS | `scripts/release/build_macos.sh` | `dmg`, `zip`, `pyinstaller`, `check` |
| Linux | `scripts/release/build_linux.sh` | `deb`, `targz`, `zip`, `pyinstaller`, `check` |
| Android | `scripts/release/build_android.sh` | checks Android tooling (no Android project exists in this repo yet) |

### Windows (PowerShell)

```powershell
# Interactive prompts
.\scripts\release\build_windows.ps1

# Direct CLI
.\scripts\release\build_windows.ps1 -ReleaseName "v5.0.0-win" -Branch "main" -Profile slim -Format inno -Rebuild

# Ultra-slim (omits opengl32sw.dll, saves ~20 MB; requires hardware OpenGL drivers)
.\scripts\release\build_windows.ps1 -ReleaseName "v5.0.0-ultra" -Profile ultra-slim -Format zip -Rebuild
```

### macOS

```bash
bash scripts/release/build_macos.sh --release-name v5.0.0-mac --branch main --profile slim --format dmg --rebuild
```

### Linux (Ubuntu/Debian)

```bash
bash scripts/release/build_linux.sh --release-name v5.0.0-linux --branch main --profile slim --format deb --rebuild
```

### Android

```bash
bash scripts/release/build_android.sh v5.0.0-android main
```

> **Note:** Nikki is currently a Python + PySide6 desktop application (Windows, macOS, Linux). There is no `android/` project in the repository yet, so `build_android.sh` verifies installed Android tools and explains how to connect an Android client or mobile wrapper.

## Size profiles

- **`slim`** (default): Lightweight bundle. Excludes heavy ML/vision/voice extras (downloaded on demand) plus unused Qt6 modules, QML plugins, and build-time/other-OS assets. Keeps `opengl32sw.dll` for systems without hardware OpenGL.
- **`ultra-slim`**: Same as `slim`, and also sets `NIKKI_ULTRA_SLIM=1` to drop `opengl32sw.dll` (~19.7 MB saved on Windows).
- **`full`**: Full bundle with bundled extras (`packaging/nikki.spec`).
