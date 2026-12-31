#!/usr/bin/env bash
# Android build helper for Nikki (checks tooling and reports Android packaging status).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

RELEASE_NAME="${1:-}"
BRANCH="${2:-$(git rev-parse --abbrev-ref HEAD)}"
DEFAULT_VERSION="v$(sed -n 's/^APP_VERSION[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' nikki/core/version.py | head -n1)"
RELEASE_NAME="${RELEASE_NAME:-$DEFAULT_VERSION}"

echo "=== Nikki Android Build Script ==="
echo "  Release : $RELEASE_NAME"
echo "  Branch  : $BRANCH"
echo ""

if [[ -f "android/build.gradle" || -f "android/build.gradle.kts" ]]; then
    echo "Android project detected under android/."
    (cd android && ./gradlew assembleRelease)
    exit $?
fi

echo "STATUS: No Android app project exists in this repository yet."
echo "Nikki is currently a Python + PySide6 desktop app (Windows, macOS, Linux)."
echo ""
echo "Tooling check:"
for tool in java gradle sdkmanager adb flet briefcase buildozer; do
    if command -v "$tool" >/dev/null 2>&1; then
        echo "  [OK]      $tool ($(command -v "$tool"))"
    else
        echo "  [missing] $tool"
    fi
done
echo ""
echo "To ship an Android APK/AAB for Nikki, choose one of these paths:"
echo "  1. Create a lightweight Android client in android/ (Kotlin/Compose or Tauri Mobile)"
echo "     that connects to Nikki's FastAPI backend over LAN/tunnel."
echo "  2. Package a mobile UI using Flet, BeeWare Briefcase, or Kivy/Buildozer."
echo ""
echo "Once android/gradlew exists, this script will build the release APK automatically."
exit 2
