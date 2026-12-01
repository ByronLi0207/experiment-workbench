#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

mode=${1:-demo}
case "$mode" in
    fast|demo) ;;
    *) printf 'Usage: sh scripts/ci.sh [fast|demo]\n' >&2; exit 2 ;;
esac

mkdir -p .cache/tmp output
ci_run=$(mktemp -d output/ci.XXXXXX)
archive_test=tests/test_data.py::test_publisher_csv_matches_challenge_table_if_cached
export TMPDIR="$PWD/.cache/tmp"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$PWD/.cache/uv}"
export MPLCONFIGDIR="${MPLCONFIGDIR:-$PWD/.cache/matplotlib}"
uv sync --locked
uv run --locked pytest --basetemp "$ci_run/pytest-core" --deselect "$archive_test"
if [ "$mode" = "demo" ]; then
    demo_dir=${WORKBENCH_CI_DEMO_OUTPUT:-$ci_run/demo}
    uv run --locked abtest-workbench demo --output "$demo_dir"
    uv run --locked pytest --basetemp "$ci_run/pytest-archive" "$archive_test"
    uv run --locked python scripts/check-release.py --include "$demo_dir"
else
    uv run --locked python scripts/check-release.py
fi
uv build --out-dir "$ci_run/dist"
