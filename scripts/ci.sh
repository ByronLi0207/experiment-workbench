#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

mode=${1:-demo}
case "$mode" in
    fast|demo) ;;
    *) printf 'Usage: sh scripts/ci.sh [fast|demo]\n' >&2; exit 2 ;;
esac

mkdir -p .cache/tmp
export TMPDIR="$PWD/.cache/tmp"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$PWD/.cache/uv}"
export MPLCONFIGDIR="${MPLCONFIGDIR:-$PWD/.cache/matplotlib}"
uv sync --locked
if [ "$mode" = "demo" ]; then
    uv run --locked abtest-workbench demo
fi
uv run --locked pytest --basetemp .cache/pytest-tmp
uv run --locked python scripts/check-release.py
uv build --out-dir output/dist
