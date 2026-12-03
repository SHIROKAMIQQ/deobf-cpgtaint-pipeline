#!/usr/bin/env python3
"""
Compare a run's packages_detail.csv with the committed reference run.

Timings differ between machines, so only outcome columns are compared:
deobfuscation status, slicer phase, CPG file/method/call counts, slice counts,
and slice LOC/token totals.

Usage (from the repo root or anywhere):
  python3 Pipeline/tests/synthetic/compare_results.py                # runs/synthetic
  python3 Pipeline/tests/synthetic/compare_results.py --run myrun
"""

import argparse
import csv
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent.parent
REFERENCE = REPO / "Results" / "synthetic-test-2026-12-03" / "packages_detail.csv"

COLUMNS = ["deobf_status", "slicer_phase", "cpg_files", "cpg_methods", "cpg_calls",
           "n_slices", "n_nonempty_slices", "slice_loc_total", "slice_tokens_total"]


def load(path):
	with open(path, newline="", encoding="utf-8") as f:
		return {(r["package_id"], r["condition"]): r for r in csv.DictReader(f)}


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--run", default="synthetic")
	ap.add_argument("--reference", default=str(REFERENCE))
	args = ap.parse_args()

	mine_path = REPO / "Pipeline" / "runs" / args.run / "packages_detail.csv"
	if not mine_path.exists():
		sys.exit(f"Not found: {mine_path}\nRun run_synthetic.sh first.")
	ref, mine = load(args.reference), load(mine_path)

	diffs = 0
	for key in sorted(ref):
		if key not in mine:
			print(f"MISSING  {key[0]} [{key[1]}]")
			diffs += 1
			continue
		for col in COLUMNS:
			a, b = ref[key].get(col, ""), mine[key].get(col, "")
			if a != b:
				print(f"DIFF     {key[0]} [{key[1]}] {col}: reference={a!r} yours={b!r}")
				diffs += 1

	if diffs:
		print(f"\n{diffs} difference(s). Timing columns are not compared.")
		sys.exit(1)
	print(f"All {len(ref)} package x condition rows match the reference run "
	      f"({len(COLUMNS)} outcome columns each; timings not compared).")


if __name__ == "__main__":
	main()
