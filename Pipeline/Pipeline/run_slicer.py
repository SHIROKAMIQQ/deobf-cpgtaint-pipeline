#!/usr/bin/env python3
"""
Stage 2: run Nguyen et al.'s CPG-based taint slicer on each package, under
both experimental conditions (methodology §4.3):

	original     Dataset/experiment_<dataset>/<pkg>/<ver>/      (Condition 1)
	jsimplifier  runs/<run>/deobfuscated/<key>/                 (Condition 2)

Each (package, condition) runs in its own JVM via slicer_wrapper/PipelineMain,
which calls the slicer's JoernDataFlowAnalysis unchanged. Same Joern version,
same sources/sinks, same 180 s per-package timeout for both conditions.

Output per (package, condition):
	runs/<run>/slices/<condition>/<key>/status.json     phase reached, CPG stats
	runs/<run>/slices/<condition>/<key>/slice_NNNN.txt  extracted slices
	runs/<run>/slices/<condition>/<key>/slicer.log      slicer stdout/stderr
"""

import argparse
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from common import (
	ASTGEN_BIN, CONDITIONS, CONDITION_JSIMPLIFIER, CONDITION_ORIGINAL,
	DEFAULT_MANIFEST, DEFAULT_RUNS_DIR, SLICER_CLASSPATH_FILE, TOOLS_DIR,
	git_commit, load_manifest, read_json, select_packages, write_json,
)

# Extra seconds the outer process waits beyond the slicer's own timeout
# (JVM start-up, writing cpg.bin) before it is killed.
KILL_GRACE_SECONDS = 60


def slicer_input_dir(pkg, condition, run_dir):
	if condition == CONDITION_ORIGINAL:
		return pkg.source_dir
	return run_dir / "deobfuscated" / pkg.key


def run_slicer(pkg, condition, run_dir, args, classpath):
	out_dir = run_dir / "slices" / condition / pkg.key
	status_path = out_dir / "status.json"

	if not args.force and (prev := read_json(status_path)) and prev.get("runner_finished"):
		print(f"[skip] {condition:<11} {pkg.key}")
		return

	input_dir = slicer_input_dir(pkg, condition, run_dir)

	if out_dir.exists():
		shutil.rmtree(out_dir)
	out_dir.mkdir(parents=True)

	# Condition 2 needs a finished deobfuscation; otherwise record why not.
	if condition == CONDITION_JSIMPLIFIER:
		deobf = read_json(run_dir / "deobf_logs" / f"{pkg.key}.json")
		if not deobf or not deobf.get("finished"):
			write_json(status_path, {"phase": "not_run", "error": "deobfuscation not run", "runner_finished": True})
			print(f"[!] {condition:<11} {pkg.key}: deobfuscation not run yet")
			return
		if deobf["package_status"] in ("failed", "missing_source") and args.deobf_failure == "skip":
			write_json(status_path, {
				"phase": "not_run",
				"error": f"deobfuscation {deobf['package_status']}",
				"runner_finished": True,
			})
			print(f"[!] {condition:<11} {pkg.key}: deobfuscation {deobf['package_status']}, not sliced")
			return

	if not input_dir.is_dir():
		write_json(status_path, {"phase": "not_run", "error": f"missing input {input_dir}", "runner_finished": True})
		print(f"[!] {condition:<11} {pkg.key}: missing input")
		return

	cmd = [
		"java", f"-Xmx{args.heap}", "-Xss16m",
		"-cp", classpath,
		"PipelineMain", str(input_dir), str(out_dir), str(args.timeout),
	]
	env = dict(os.environ, ASTGEN_BIN=str(ASTGEN_BIN))

	t0 = time.monotonic()
	killed = False
	with (out_dir / "slicer.log").open("w", encoding="utf-8") as log:
		proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, cwd=out_dir)
		try:
			proc.wait(timeout=args.timeout + KILL_GRACE_SECONDS)
		except subprocess.TimeoutExpired:
			proc.kill()
			proc.wait()
			killed = True

	status = read_json(status_path, default={"phase": "not_started"})
	status.update({
		"condition": condition,
		"exit_code": proc.returncode,
		"killed_by_runner": killed,
		"wall_seconds": round(time.monotonic() - t0, 2),
		"runner_finished": True,
	})
	if killed:
		status["timed_out"] = True

	# The CPG is large and not needed for the metrics.
	cpg_bin = out_dir / "cpg.bin"
	if cpg_bin.exists() and not args.keep_cpg:
		cpg_bin.unlink()

	write_json(status_path, status)

	label = "TIMEOUT" if status.get("timed_out") else ("ERROR" if status.get("error") else status["phase"])
	print(
		f"[{label:<10}] {condition:<11} {pkg.key}  "
		f"cpg_files={status.get('cpg_file_count', '-')} "
		f"slices={status.get('nonempty_slice_count', '-')} "
		f"({status['wall_seconds']}s)"
	)


def main():
	ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	ap.add_argument("--run", required=True)
	ap.add_argument("--manifest", default=DEFAULT_MANIFEST)
	ap.add_argument("--only", nargs="*")
	ap.add_argument("--limit", type=int)
	ap.add_argument("--conditions", nargs="+", choices=CONDITIONS, default=list(CONDITIONS))
	ap.add_argument("--timeout", type=int, default=180,
		help="Per-package slicer timeout in seconds (Nguyen et al. use 180)")
	ap.add_argument("--heap", default="6G", help="JVM -Xmx per slicer process (slicer's build.sbt uses 16G)")
	ap.add_argument("--jobs", type=int, default=1, help="Slicer JVMs in parallel (each needs --heap of RAM)")
	ap.add_argument("--deobf-failure", choices=["skip", "slice-anyway"], default="skip",
		help="Condition 2 when JSimplifier failed on every file: skip (record as failure, default) "
		     "or slice the mirror anyway (it then holds original copies, see --on-file-failure)")
	ap.add_argument("--keep-cpg", action="store_true", help="Keep cpg.bin files")
	ap.add_argument("--force", action="store_true", help="Re-run finished (package, condition) pairs")
	args = ap.parse_args()

	if not SLICER_CLASSPATH_FILE.exists():
		sys.exit(f"{SLICER_CLASSPATH_FILE} not found. Run setup_tools.sh first.")
	if not ASTGEN_BIN.exists():
		sys.exit(f"astgen not found at {ASTGEN_BIN}. Run setup_tools.sh or set ASTGEN_BIN.")
	classpath = SLICER_CLASSPATH_FILE.read_text().strip()

	run_dir = DEFAULT_RUNS_DIR / args.run
	run_dir.mkdir(parents=True, exist_ok=True)
	packages = select_packages(load_manifest(args.manifest), args.only, args.limit)

	write_json(run_dir / "slice_config.json", {
		"started_at": datetime.now(timezone.utc).isoformat(),
		"slicer_commit": git_commit(TOOLS_DIR / "replication_package_JSCodeSlicing"),
		"joern_version": "v4.0.436",
		"packages": len(packages),
		**vars(args),
	})

	jobs = [(p, c) for p in packages for c in args.conditions]
	print(f"{len(packages)} package(s) x {len(args.conditions)} condition(s) = {len(jobs)} slicer runs\n")

	with ThreadPoolExecutor(max_workers=args.jobs) as pool:
		list(pool.map(lambda pc: run_slicer(pc[0], pc[1], run_dir, args, classpath), jobs))

	print(f"\nDone. Next: python3 collect_results.py --run {args.run}")


if __name__ == "__main__":
	main()
