#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

if [ "$#" -gt 1 ] || { [ "$#" -eq 1 ] && [ "$1" != --offline ]; }; then
    printf 'Usage: sh scripts/refresh-demo.sh [--offline]\n' >&2
    exit 2
fi

mkdir -p .cache/tmp output
stage=$(mktemp -d output/demo-refresh.XXXXXX)
export TMPDIR="$PWD/.cache/tmp"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$PWD/.cache/uv}"
export UV_PYTHON="${UV_PYTHON:-3.13}"
export MPLCONFIGDIR="${MPLCONFIGDIR:-$PWD/.cache/matplotlib}"
uv sync --locked
uv run --locked abtest-workbench demo --output "$stage/demo" "$@"
uv run --locked python scripts/check-release.py --include "$stage/demo"
uv run --locked python scripts/verify-demo.py "$stage/demo" --refresh
printf 'Refreshed the four committed demo assets from %s/demo.\n' "$stage"
