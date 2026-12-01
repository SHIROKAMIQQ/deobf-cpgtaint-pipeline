#!/usr/bin/env python3
"""
Stage 3: collect per-package outcomes for both conditions into CSVs.

	runs/<run>/results_long.csv     one row per (package, condition)
	runs/<run>/results_paired.csv   one row per package, both conditions side by side
	runs/<run>/summary.csv          rates per group and overall

Metric definitions (methodology §4.4):

	cpg_success        The slicer got past CPG generation without error/timeout
	                   AND at least one source file made it into the CPG.
	                   (jssrc2cpg silently drops files astgen cannot parse, so
	                   a "successful" CPG can be empty.)
	slice_success      Slicing finished and produced >= 1 non-empty slice.
	slice_loc          Non-blank lines summed over the package's slices.
	slice_tokens       Tokens summed over the package's slices
	                   (--tokenizer, default: a JavaScript lexical tokenizer).

	outcome            Paired category (methodology §4.5):
	                   both | only_jsimplifier | only_original | neither

Failures (JSimplifier failed, CPG failed, timeouts) stay in every denominator.
"""

import argparse
import csv
import math
import re
import statistics
from pathlib import Path

from common import (
	CONDITION_JSIMPLIFIER, CONDITION_ORIGINAL, DEFAULT_MANIFEST, DEFAULT_RUNS_DIR,
	is_js, iter_files, load_manifest, read_json, select_packages,
)

CPG_DONE_PHASES = {"cpg_done", "slicing", "slicing_done", "done"}

# Rough JavaScript lexical tokens: strings, template literals, numbers,
# identifiers, multi-char operators, single punctuation.
JS_TOKEN_RE = re.compile(
	r"""
	"(?:\\.|[^"\\])*"  | '(?:\\.|[^'\\])*'  | `(?:\\.|[^`\\])*`
	| 0[xX][0-9a-fA-F]+ | \d+(?:\.\d+)?(?:[eE][+-]?\d+)?
	| [A-Za-z_$][\w$]*
	| ===|!==|\*\*=|>>>=|<<=|>>=|>>>|=>|\.\.\.|&&=|\|\|=|\?\?=|==|!=|<=|>=|&&|\|\||\?\?|\+\+|--|[+\-*/%&|^]=|<<|>>|\*\*
	| \S
	""",
	re.VERBOSE,
)


# JSimplifier inserts analysis annotations such as
#   /* Called:undefined | Scope Closed:false| writes:false*/
#   /*Scope Closed:false | writes:false*/
# into its output. They are not program code, so by default they are removed
# before counting slice LOC/tokens (otherwise Condition 2 is inflated).
JSIMPLIFIER_ANNOTATION_RE = re.compile(r"/\*\s*(?:Called:|Scope Closed:)[^*]*\*/")


def strip_annotations(text):
	return JSIMPLIFIER_ANNOTATION_RE.sub("", text)


def make_tokenizer(spec):
	if spec == "lexical":
		return lambda text: len(JS_TOKEN_RE.findall(text))
	if spec.startswith("hf:"):
		from transformers import AutoTokenizer  # optional dependency
		tok = AutoTokenizer.from_pretrained(spec[3:])
		return lambda text: len(tok.encode(text, add_special_tokens=False))
	if spec.startswith("tiktoken:"):
		import tiktoken  # optional dependency
		enc = tiktoken.get_encoding(spec[len("tiktoken:"):])
		return lambda text: len(enc.encode(text))
	raise ValueError(f"Unknown tokenizer {spec!r}")


def condition_row(pkg, condition, run_dir, count_tokens, keep_annotations=False):
	out_dir = run_dir / "slices" / condition / pkg.key
	status = read_json(out_dir / "status.json", default={})
	phase = status.get("phase", "not_run")

	if condition == CONDITION_ORIGINAL:
		input_dir = pkg.source_dir
		deobf_status = ""
	else:
		input_dir = run_dir / "deobfuscated" / pkg.key
		deobf = read_json(run_dir / "deobf_logs" / f"{pkg.key}.json", default={})
		deobf_status = deobf.get("package_status", "not_run")

	input_js = sum(1 for f in iter_files(input_dir) if is_js(f)) if input_dir.is_dir() else 0

	slices = [p.read_text(encoding="utf-8", errors="replace") for p in sorted(out_dir.glob("slice_*.txt"))]
	nonempty = [s for s in slices if s.strip()]

	error = status.get("error") or ""
	timed_out = bool(status.get("timed_out"))
	cpg_files = status.get("cpg_file_count")

	cpg_success = phase in CPG_DONE_PHASES and (cpg_files or 0) > 0
	completed = phase == "done" and not error and not timed_out
	slice_success = completed and len(nonempty) > 0

	if phase == "not_run":
		failure_stage = "not_run"
	elif not cpg_success:
		failure_stage = "cpg_timeout" if timed_out else ("cpg_empty" if phase in CPG_DONE_PHASES else "cpg_error")
	elif not completed:
		failure_stage = "slicing_timeout" if timed_out else "slicing_error"
	elif not slice_success:
		failure_stage = "no_slices"
	else:
		failure_stage = ""

	measured = nonempty if keep_annotations else [strip_annotations(s) for s in nonempty]
	loc = sum(1 for s in measured for line in s.splitlines() if line.strip())
	tokens = sum(count_tokens(s) for s in measured)

	return {
		"dataset": pkg.dataset,
		"group": pkg.group,
		"package_id": pkg.package_id,
		"key": pkg.key,
		"condition": condition,
		"deobf_status": deobf_status,
		"input_js_files": input_js,
		"slicer_phase": phase,
		"timed_out": int(timed_out),
		"error": error[:300],
		"cpg_file_count": "" if cpg_files is None else cpg_files,
		"cpg_seconds": status.get("cpg_seconds", ""),
		"slicing_seconds": status.get("slicing_seconds", ""),
		"cpg_success": int(cpg_success),
		"slice_success": int(slice_success),
		"failure_stage": failure_stage,
		"n_slices": len(slices),
		"n_nonempty_slices": len(nonempty),
		"slice_loc": loc,
		"slice_tokens": tokens,
	}


def outcome(c1, c2):
	if c1 and c2:
		return "both"
	if c2:
		return "only_jsimplifier"
	if c1:
		return "only_original"
	return "neither"


def mcnemar_exact_p(b, c):
	"""Two-sided exact McNemar p-value from the discordant counts."""
	n = b + c
	if n == 0:
		return ""
	k = min(b, c)
	p = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
	return round(min(1.0, 2 * p), 4)


def summarize(rows, label):
	n = len(rows)
	if n == 0:
		return None

	def rate(key):
		return round(sum(r[key] for r in rows) / n, 4)

	out = {"subset": label, "n_packages": n}
	for cond in ("original", "jsimplifier"):
		out[f"cpg_success_rate_{cond}"] = rate(f"cpg_success_{cond}")
		out[f"slice_success_rate_{cond}"] = rate(f"slice_success_{cond}")
		cpg_ok = [r for r in rows if r[f"cpg_success_{cond}"]]
		out[f"slice_success_given_cpg_{cond}"] = (
			round(sum(r[f"slice_success_{cond}"] for r in cpg_ok) / len(cpg_ok), 4) if cpg_ok else ""
		)

	for cat in ("both", "only_jsimplifier", "only_original", "neither"):
		out[f"outcome_{cat}"] = sum(r["outcome"] == cat for r in rows)

	# Discordant pairs -> McNemar (H1a on CPG success, H1b on slice success).
	for metric in ("cpg_success", "slice_success"):
		b = sum(r[f"{metric}_original"] and not r[f"{metric}_jsimplifier"] for r in rows)
		c = sum(r[f"{metric}_jsimplifier"] and not r[f"{metric}_original"] for r in rows)
		out[f"{metric}_only_original"] = b
		out[f"{metric}_only_jsimplifier"] = c
		out[f"{metric}_mcnemar_p"] = mcnemar_exact_p(b, c)

	# Slice size only on packages with non-empty slices in BOTH conditions.
	both = [r for r in rows if r["outcome"] == "both"]
	for cond in ("original", "jsimplifier"):
		for m in ("slice_loc", "slice_tokens"):
			vals = [r[f"{m}_{cond}"] for r in both]
			out[f"median_{m}_{cond}_on_both"] = statistics.median(vals) if vals else ""
	return out


def write_csv(path, rows):
	if not rows:
		return
	with Path(path).open("w", newline="", encoding="utf-8") as f:
		w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
		w.writeheader()
		w.writerows(rows)


def main():
	ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	ap.add_argument("--run", required=True)
	ap.add_argument("--manifest", default=DEFAULT_MANIFEST)
	ap.add_argument("--only", nargs="*")
	ap.add_argument("--limit", type=int)
	ap.add_argument("--tokenizer", default="lexical",
		help="lexical (default) | hf:<model id> e.g. hf:deepseek-ai/deepseek-coder-6.7b-instruct | tiktoken:<encoding>")
	ap.add_argument("--keep-jsimplifier-annotations", action="store_true",
		help="Count JSimplifier's /* Called:... */ annotations in slice LOC/tokens")
	args = ap.parse_args()

	run_dir = DEFAULT_RUNS_DIR / args.run
	packages = select_packages(load_manifest(args.manifest), args.only, args.limit)
	count_tokens = make_tokenizer(args.tokenizer)

	long_rows, paired_rows = [], []
	for pkg in packages:
		keep = args.keep_jsimplifier_annotations
		c1 = condition_row(pkg, CONDITION_ORIGINAL, run_dir, count_tokens, keep)
		c2 = condition_row(pkg, CONDITION_JSIMPLIFIER, run_dir, count_tokens, keep)
		long_rows += [c1, c2]

		paired = {k: c1[k] for k in ("dataset", "group", "package_id")}
		paired["deobf_status"] = c2["deobf_status"]
		for m in ("input_js_files", "cpg_file_count", "cpg_success", "slice_success",
		          "failure_stage", "n_nonempty_slices", "slice_loc", "slice_tokens"):
			paired[f"{m}_original"] = c1[m]
			paired[f"{m}_jsimplifier"] = c2[m]
		paired["outcome"] = outcome(c1["slice_success"], c2["slice_success"])
		paired_rows.append(paired)

	subsets = [("all", paired_rows)]
	for g in sorted({r["group"] for r in paired_rows}):
		subsets.append((f"group={g}", [r for r in paired_rows if r["group"] == g]))
	for d in sorted({r["dataset"] for r in paired_rows}):
		subsets.append((f"dataset={d}", [r for r in paired_rows if r["dataset"] == d]))
	summary_rows = [s for label, rows in subsets if (s := summarize(rows, label))]

	write_csv(run_dir / "results_long.csv", long_rows)
	write_csv(run_dir / "results_paired.csv", paired_rows)
	write_csv(run_dir / "summary.csv", summary_rows)

	# Console overview
	print(f"{'subset':<22}{'n':>4}  {'CPG orig/jsimp':>16}  {'slice orig/jsimp':>17}  both/onlyJ/onlyO/neither")
	for s in summary_rows:
		print(
			f"{s['subset']:<22}{s['n_packages']:>4}  "
			f"{s['cpg_success_rate_original']:>7.2f}/{s['cpg_success_rate_jsimplifier']:<7.2f}  "
			f"{s['slice_success_rate_original']:>8.2f}/{s['slice_success_rate_jsimplifier']:<7.2f}  "
			f"{s['outcome_both']}/{s['outcome_only_jsimplifier']}/{s['outcome_only_original']}/{s['outcome_neither']}"
		)
	print(f"\nWrote {run_dir}/results_long.csv, results_paired.csv, summary.csv")


if __name__ == "__main__":
	main()
