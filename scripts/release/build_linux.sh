#!/usr/bin/env bash
# Build Nikki for Linux (Ubuntu/Debian) with selectable release name, git branch, size profile, and format.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

RELEASE_NAME=""
BRANCH=""
PROFILE=""
FORMAT=""
REBUILD=false
SKIP_CHECKOUT=false

usage() {
    cat <<EOF
Usage: $0 [options]

Options:
  --release-name NAME   Custom release label for output filenames
  --branch BRANCH       Git branch to build from
  --profile PROFILE     slim (default), ultra-slim, or full
  --format FORMAT       deb (default), targz, zip, pyinstaller, or check
  --rebuild             Force rebuild PyInstaller binaries
  --skip-checkout       Do not switch git branch even if --branch differs
  -h, --help            Show this help
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --release-name) RELEASE_NAME="$2"; shift 2 ;;
        --branch) BRANCH="$2"; shift 2 ;;
        --profile) PROFILE="$2"; shift 2 ;;
        --format) FORMAT="$2"; shift 2 ;;
        --rebuild) REBUILD=true; shift ;;
        --skip-checkout) SKIP_CHECKOUT=true; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage; exit 1 ;;
    esac
done

CURRENT_BRANCH="$(git rev-parse --abbrev-ref HEAD)"
DEFAULT_VERSION="v$(sed -n 's/^APP_VERSION[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' nikki/core/version.py | head -n1)"

prompt_if_empty() {
    local current="$1" label="$2" fallback="$3"
    if [[ -n "$current" ]]; then
        printf '%s' "$current"
        return
    fi
    local ans
    read -r -p "$label [$fallback]: " ans
    printf '%s' "${ans:-$fallback}"
}

echo "=== Nikki Linux Build Script ==="
RELEASE_NAME="$(prompt_if_empty "$RELEASE_NAME" "Release name" "$DEFAULT_VERSION")"
BRANCH="$(prompt_if_empty "$BRANCH" "Git branch to build from" "$CURRENT_BRANCH")"
PROFILE="$(prompt_if_empty "$PROFILE" "Bundle profile (slim / ultra-slim / full)" "slim")"
FORMAT="$(prompt_if_empty "$FORMAT" "Build format (deb / targz / zip / pyinstaller / check)" "deb")"

if [[ "$SKIP_CHECKOUT" == false && "$BRANCH" != "$CURRENT_BRANCH" ]]; then
    if [[ -n "$(git status --porcelain)" ]]; then
        echo "Error: working tree has uncommitted changes. Commit/stash or pass --skip-checkout." >&2
        exit 1
    fi
    git checkout "$BRANCH"
fi

if [[ "$OSTYPE" != linux* && "$FORMAT" != "check" ]]; then
    echo "Warning: Linux builds (.deb / .tar.gz) must run on Linux." >&2
    echo "Use GitHub Actions (.github/workflows/build.yml) or run this script on Ubuntu 22.04+." >&2
    exit 2
fi

PYTHON="${PYTHON:-python3}"
[[ -x "$ROOT/.venv/bin/python" ]] && PYTHON="$ROOT/.venv/bin/python"

ARGS=("scripts/build_package.py" "--format" "$FORMAT")
if [[ "$PROFILE" == "slim" || "$PROFILE" == "ultra-slim" ]]; then
    ARGS+=("--slim")
fi
if [[ "$PROFILE" == "ultra-slim" ]]; then
    export NIKKI_ULTRA_SLIM=1
fi
if [[ "$REBUILD" == true ]]; then
    ARGS+=("--rebuild")
fi
if [[ "$FORMAT" != "check" && "$FORMAT" != "pyinstaller" ]]; then
    ARGS+=("--release-name" "$RELEASE_NAME")
fi

echo ""
echo "Build Summary:"
echo "  Release : $RELEASE_NAME"
echo "  Branch  : $BRANCH"
echo "  Profile : $PROFILE"
echo "  Format  : $FORMAT"
echo "  Command : $PYTHON ${ARGS[*]}"
echo ""

"$PYTHON" "${ARGS[@]}"
