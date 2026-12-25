#!/usr/bin/env bash
# Build script for macOS and Linux

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

SLIM=false
FORMAT="check"
REBUILD=false

usage() {
    cat <<EOF
Usage: $0 [options]

Options:
  --format FORMAT    Build format: check, pyinstaller, zip, targz, deb, dmg, inno, msix (default: check)
  --slim             Build lightweight bundle (AI downloads on first run)
  --rebuild          Force rebuild pyinstaller binaries
  -h, --help         Show this help

Examples:
  $0 --format check
  $0 --format pyinstaller --slim
  $0 --format dmg --slim
  $0 --format zip
EOF
}

while [[ $# -gt 0 ]]; do
    case $1 in
        --format)
            FORMAT="$2"
            shift 2
            ;;
        --slim)
            SLIM=true
            shift
            ;;
        --rebuild)
            REBUILD=true
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            usage
            exit 1
            ;;
    esac
done

PYTHON="${PYTHON:-python3}"

if ! command -v "$PYTHON" &> /dev/null; then
    echo "Error: $PYTHON not found in PATH"
    exit 1
fi

ARGS=("--format" "$FORMAT")
if [[ "$SLIM" == true ]]; then
    ARGS+=("--slim")
fi
if [[ "$REBUILD" == true ]]; then
    ARGS+=("--rebuild")
fi

echo "Building with: $PYTHON scripts/build_package.py ${ARGS[*]}"
"$PYTHON" scripts/build_package.py "${ARGS[@]}"