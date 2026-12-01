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
uv build --out-dir "$ci_run/dist"

checkout=$PWD
wheel_smoke=$checkout/$ci_run/wheel-smoke
project_python=$(uv run --locked python -c 'import sys; print(sys.executable)')
set -- "$ci_run/dist/"*.whl
if [ "$#" -ne 1 ] || [ ! -f "$1" ]; then
    printf 'Expected one built wheel.\n' >&2
    exit 1
fi
uv export --quiet --locked --no-dev --no-emit-project --output-file "$ci_run/runtime-requirements.txt"
uv venv --python "$project_python" "$wheel_smoke/environment"
uv pip install --python "$wheel_smoke/environment/bin/python" --requirement "$ci_run/runtime-requirements.txt" "$1"
(
    cd "$wheel_smoke"
    unset PYTHONPATH PYTHONHOME
    installed=./environment/bin/abtest-workbench
    "$installed" --version
    "$installed" analyze --input "$checkout/examples/experiment.csv" \
        --config "$checkout/examples/experiment.json" --assignments "$checkout/examples/experiment-assignments.csv" \
        --output independent
    "$installed" analyze --input "$checkout/examples/paired.csv" \
        --config "$checkout/examples/paired.json" --pair-roster "$checkout/examples/paired-roster.csv" \
        --output paired
    for bundle in independent paired; do
        for asset in index.html executive-summary.pdf results.json; do
            test -s "$bundle/$asset"
        done
    done
    ./environment/bin/python - <<'PY'
import json
from pathlib import Path

for bundle, decision, audit_scope in (
    ("independent", "Evidence of a higher rate", "assignment_ledger"),
    ("paired", "Sequential threshold crossed", "paired_roster"),
):
    report = json.loads(Path(bundle, "results.json").read_text(encoding="utf-8"))
    if report["decision"]["status"] != decision or report["assignment_audit"]["scope"] != audit_scope:
        raise SystemExit(f"Installed-wheel {bundle} example returned an unexpected decision or audit scope.")
    if bundle == "paired":
        sequence = report["sequential"]
        if sequence["trace_included"] or sequence["looks"] or sequence["first_crossing"] is not None:
            raise SystemExit("Installed-wheel paired example exposed an internal trace.")
PY
)
printf 'Installed-wheel smoke passed for both offline examples.\n'

if [ "$mode" = "demo" ]; then
    demo_dir=${WORKBENCH_CI_DEMO_OUTPUT:-$ci_run/demo}
    uv run --locked abtest-workbench demo --output "$demo_dir"
    uv run --locked pytest --basetemp "$ci_run/pytest-archive" "$archive_test"
    uv run --locked python scripts/check-release.py --include "$demo_dir"
    uv run --locked python scripts/verify-demo.py "$demo_dir"
else
    uv run --locked python scripts/check-release.py
fi
