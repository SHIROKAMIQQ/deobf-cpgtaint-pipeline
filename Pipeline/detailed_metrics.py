#!/usr/bin/env python3
"""
detailed_metrics.py

Per-slice and per-package detail for one run, to complement collect_results.py.

Writes to runs/<run>/:
  slices_detail.csv    one row per slice file (package x condition x slice)
  packages_detail.csv  one row per package x condition: input size, CPG stats,
                       timings, slice counts, LOC/token totals, slice-token
                       ratio, and how much the slices overlap.

LOC = non-blank lines. Tokens use the same tokenizer as collect_results.py
(lexical by default). JSimplifier's /* Called:... */ annotations are stripped
from both the deobfuscated package and its slices before counting, unless
--keep-jsimplifier-annotations is given.

Usage:
  python3 detailed_metrics.py --run test4 --manifest path/to/manifest.csv
"""

import argparse
import csv
import json
import statistics
from pathlib import Path

from common import (CONDITIONS, CONDITION_ORIGINAL, DEFAULT_MANIFEST, DEFAULT_RUNS_DIR,
                    JS_EXTENSIONS, load_manifest, select_packages)
from collect_results import make_tokenizer, strip_annotations


def read_json(path, default=None):
	try:
		return json.loads(Path(path).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return default


def loc(text):
	return sum(1 for line in text.splitlines() if line.strip())


def js_files(root):
	if not root.is_dir():
		return []
	return sorted(p for p in root.rglob("*") if p.is_file() and p.suffix in JS_EXTENSIONS
	              and "node_modules" not in p.parts)


def main():
	ap = argparse.ArgumentParser()
	ap.add_argument("--run", required=True)
	ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
	ap.add_argument("--runs-dir", default=str(DEFAULT_RUNS_DIR))
	ap.add_argument("--only", nargs="*")
	ap.add_argument("--limit", type=int)
	ap.add_argument("--tokenizer", default="lexical")
	ap.add_argument("--keep-jsimplifier-annotations", action="store_true")
	args = ap.parse_args()

	run_dir = Path(args.runs_dir) / args.run
	count_tokens = make_tokenizer(args.tokenizer)
	clean = (lambda t: t) if args.keep_jsimplifier_annotations else strip_annotations
	packages = select_packages(load_manifest(args.manifest), args.only, args.limit)

	slice_rows, pkg_rows = [], []
	for pkg in packages:
		deobf = read_json(run_dir / "deobf_logs" / f"{pkg.key}.json", default={})
		# Original package size is the denominator for both conditions' ratio
		# against the original; each condition also gets a ratio against its own input.
		orig_text = "\n".join(p.read_text(encoding="utf-8", errors="replace")
		                      for p in js_files(pkg.source_dir))
		orig_loc, orig_tok = loc(orig_text), count_tokens(orig_text)

		for cond in CONDITIONS:
			in_dir = pkg.source_dir if cond == CONDITION_ORIGINAL else run_dir / "deobfuscated" / pkg.key
			files = js_files(in_dir)
			in_text = "\n".join(clean(p.read_text(encoding="utf-8", errors="replace")) for p in files)
			in_loc, in_tok = loc(in_text), count_tokens(in_text)

			out_dir = run_dir / "slices" / cond / pkg.key
			st = read_json(out_dir / "status.json", default={})
			slices = []
			for i, p in enumerate(sorted(out_dir.glob("slice_*.txt"))):
				text = clean(p.read_text(encoding="utf-8", errors="replace"))
				lines = [l.strip() for l in text.splitlines() if l.strip()]
				slices.append((p.name, text, lines))
				slice_rows.append({
					"package_id": pkg.package_id, "group": pkg.group, "condition": cond,
					"slice_file": p.name, "slice_index": i,
					"slice_loc": len(lines), "slice_tokens": count_tokens(text),
					"first_line": lines[0] if lines else "", "last_line": lines[-1] if lines else "",
					"slice_text": text.strip(),
				})

			nonempty = [s for s in slices if s[2]]
			locs = [len(s[2]) for s in nonempty]
			toks = [count_tokens(s[1]) for s in nonempty]
			all_lines = [l for s in nonempty for l in s[2]]
			uniq = len(set(all_lines))
			tot_tok = sum(toks)
			if cond == CONDITION_ORIGINAL:
				deobf_status, deobf_s = "", ""
			else:
				deobf_status = deobf.get("package_status", "not_run")
				deobf_s = deobf.get("seconds", "")

			pkg_rows.append({
				"package_id": pkg.package_id, "dataset": pkg.dataset, "group": pkg.group,
				"condition": cond,
				"deobf_status": deobf_status, "deobf_seconds": deobf_s,
				"input_js_files": len(files), "input_loc": in_loc if files else "",
				"input_tokens": in_tok if files else "",
				"slicer_phase": st.get("phase", "not_run"),
				"cpg_files": st.get("cpg_file_count", ""), "cpg_methods": st.get("cpg_method_count", ""),
				"cpg_calls": st.get("cpg_call_count", ""),
				"cpg_seconds": st.get("cpg_seconds", ""), "slicing_seconds": st.get("slicing_seconds", ""),
				"slicer_wall_seconds": st.get("wall_seconds", ""),
				"n_slices": len(slices), "n_nonempty_slices": len(nonempty),
				"slice_loc_total": sum(locs), "slice_loc_mean": round(statistics.mean(locs), 2) if locs else "",
				"slice_loc_median": statistics.median(locs) if locs else "",
				"slice_loc_min": min(locs) if locs else "", "slice_loc_max": max(locs) if locs else "",
				"slice_tokens_total": tot_tok,
				"slice_tokens_mean": round(statistics.mean(toks), 2) if toks else "",
				"slice_tokens_median": statistics.median(toks) if toks else "",
				"unique_slice_lines": uniq,
				"slice_line_redundancy": round(1 - uniq / len(all_lines), 3) if all_lines else "",
				"slice_token_ratio_vs_own_input": round(tot_tok / in_tok, 3) if files and in_tok else "",
				"slice_token_ratio_vs_original": round(tot_tok / orig_tok, 3) if orig_tok else "",
				"original_loc": orig_loc, "original_tokens": orig_tok,
			})

	for name, rows in (("slices_detail.csv", slice_rows), ("packages_detail.csv", pkg_rows)):
		if not rows:
			continue
		with (run_dir / name).open("w", newline="", encoding="utf-8") as f:
			w = csv.DictWriter(f, fieldnames=list(rows[0]))
			w.writeheader()
			w.writerows(rows)
	print(f"Wrote {run_dir / 'slices_detail.csv'} ({len(slice_rows)} slices), "
	      f"{run_dir / 'packages_detail.csv'} ({len(pkg_rows)} rows)")


if __name__ == "__main__":
	main()
