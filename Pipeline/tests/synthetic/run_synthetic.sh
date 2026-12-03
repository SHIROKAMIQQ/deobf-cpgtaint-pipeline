#!/usr/bin/env bash
# Runs the whole pipeline on the synthetic test packages in this folder.
# Run from anywhere, after Pipeline/setup_tools.sh has been run once:
#
#   bash Pipeline/tests/synthetic/run_synthetic.sh [--force] [--heap 2G] [--only NAME ...] [--run NAME]
#
#   --force       redo stages 1-2 even if outputs exist
#   --heap SIZE   Java heap for the slicer (default 3G; use 2G on an 8 GB Mac)
#   --only NAME   only packages whose id contains NAME (repeatable)
#   --run NAME    output folder under Pipeline/runs/ (default: synthetic)
#
# Output: Pipeline/runs/<run>/ (gitignored). Copy what you want to keep into
# Results/ to commit it.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PIPELINE_DIR="$(cd "$HERE/../.." && pwd)"

RUN="synthetic"
HEAP="3G"
FORCE=""
ONLY=()
while [ $# -gt 0 ]; do
	case "$1" in
		--force) FORCE="--force"; shift ;;
		--heap)  HEAP="$2"; shift 2 ;;
		--only)  ONLY+=("$2"); shift 2 ;;
		--run)   RUN="$2"; shift 2 ;;
		-h|--help) sed -n '2,13p' "$0"; exit 0 ;;
		*) echo "Unknown option: $1 (see --help)" >&2; exit 1 ;;
	esac
done
ONLY_ARGS=()
if [ ${#ONLY[@]} -gt 0 ]; then ONLY_ARGS=(--only "${ONLY[@]}"); fi

export DATASET_DIR="$HERE"          # common.py reads packages from here
MANIFEST="$HERE/manifest.csv"
COMMON=(--run "$RUN" --manifest "$MANIFEST")

cd "$PIPELINE_DIR"
echo "### 1/4 JSimplifier (Condition 2 inputs)"
python3 deobfuscate.py      "${COMMON[@]}" ${FORCE:+"$FORCE"} ${ONLY_ARGS[@]+"${ONLY_ARGS[@]}"}
echo "### 2/4 Slicer on both conditions"
python3 run_slicer.py       "${COMMON[@]}" --heap "$HEAP" ${FORCE:+"$FORCE"} ${ONLY_ARGS[@]+"${ONLY_ARGS[@]}"}
echo "### 3/4 RQ1 tables"
python3 collect_results.py  "${COMMON[@]}" ${ONLY_ARGS[@]+"${ONLY_ARGS[@]}"}
echo "### 4/4 Detailed slice metrics"
python3 detailed_metrics.py "${COMMON[@]}" ${ONLY_ARGS[@]+"${ONLY_ARGS[@]}"}

echo
echo "Results in $PIPELINE_DIR/runs/$RUN/"
