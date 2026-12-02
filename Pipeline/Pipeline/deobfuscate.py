#!/usr/bin/env python3
"""
Stage 1 (Condition 2 input): run JSimplifier over every JavaScript file of each
sampled package and rebuild the package as a mirror directory the slicer can
read.

Why a driver is needed
----------------------
JSimplifier is file-based; Nguyen's slicer is package-based (it hands one
directory to Joern's jssrc2cpg). This script bridges the two:

	Dataset/experiment_<dataset>/<pkg>/<ver>/            (original package)
	        lib/index.js, lib/util.js, package.json, ...
	                      |
	                      |  JSimplifier, one file at a time
	                      v
	runs/<run>/deobfuscated/<key>/                         (Condition 2 input)
	        lib/index.js, lib/util.js, package.json, ...

The mirror keeps every relative path and file name unchanged, so:
	* require('./util') still resolves between files in the CPG;
	* jssrc2cpg's default ignore rules (tests, *.min.js, ...) treat both
	  conditions the same way;
	* non-JS files (package.json etc.) are copied verbatim.

JSimplifier quirks handled here:
	* It overwrites its input file during preprocessing, so it only ever sees a
	  scratch copy, never the dataset file.
	* Output lands in <outputDir>/deobfuscated_<input path>/deobfuscated.js
	  (it splits paths on "\\", so on Linux the whole path is embedded); the
	  output is located by searching the scratch output directory.
	* If webcrack fails, JSimplifier continues from the original code and
	  writes deobfuscated_original_code.js instead (recorded as "ok_webcrack_fallback").
	* If webcrack unpacks a bundle, the extra module files are counted but not
	  added to the mirror (deobfuscated.js already contains the bundle code;
	  adding the modules would duplicate it). See --include-unpacked-modules.
	* Code containing "WebAssembly" is copied through unchanged ("skipped_wasm").

Per-file results go to runs/<run>/deobf_logs/<key>.json, outside the mirror,
so nothing extra ends up in the slicer's input.

SAFETY: JSimplifier's dynamic stage evaluates code from the sample inside
Node's vm module. Run this stage inside a container/VM with no network
(see README.md).
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from common import (
	DEFAULT_MANIFEST, DEFAULT_RUNS_DIR, JSIMPLIFIER_DIR,
	git_commit, is_js, iter_files, load_manifest, read_json,
	select_packages, write_json,
)

# Per-file statuses
OK = "ok"
OK_WEBCRACK_FALLBACK = "ok_webcrack_fallback"
SKIPPED_WASM = "skipped_wasm"
FAILED_EXIT = "failed_exit"
FAILED_TIMEOUT = "failed_timeout"
FAILED_NO_OUTPUT = "failed_no_output"
FAILED_EMPTY_OUTPUT = "failed_empty_output"

SUCCESS_STATUSES = {OK, OK_WEBCRACK_FALLBACK, SKIPPED_WASM}


# ============================================================
# Single-file JSimplifier call
# ============================================================

def run_jsimplifier(src_file, args):
	"""
	Deobfuscate one file in an isolated scratch directory.

	Returns (status, output_text_or_None, info_dict).
	"""
	with tempfile.TemporaryDirectory(prefix="jsimp_") as scratch:
		scratch = Path(scratch)
		in_file = scratch / "input.js"
		out_dir = scratch / "out"
		shutil.copyfile(src_file, in_file)

		cmd = [
			str(JSIMPLIFIER_DIR / "node_modules" / ".bin" / "tsx"),
			"src/index.ts", "deobfuscate",
			f"--model={args.model}",
			f"--outputDir={out_dir}",
		]
		if args.skip_dynamic:
			cmd += ["--skip-dynamic-analysis", "--skip-mixed-analysis"]
		cmd.append(str(in_file))

		env = dict(os.environ)
		env.setdefault("NODE_OPTIONS", f"--max-old-space-size={args.node_memory_mb}")

		t0 = time.monotonic()
		# cwd must be the JSimplifier repo: it forks
		# ./src/plugins/webcrack-worker.js by relative path.
		# New session so a timeout can kill tsx *and* the forked worker.
		proc = subprocess.Popen(
			cmd, cwd=JSIMPLIFIER_DIR, env=env,
			stdout=subprocess.PIPE, stderr=subprocess.PIPE,
			text=True, errors="replace", start_new_session=True,
		)
		try:
			stdout, stderr = proc.communicate(timeout=args.file_timeout)
		except subprocess.TimeoutExpired:
			_kill_group(proc)
			proc.communicate()
			return FAILED_TIMEOUT, None, {"seconds": round(time.monotonic() - t0, 2)}
		finally:
			_kill_group(proc)  # reap any leftover worker

		seconds = round(time.monotonic() - t0, 2)
		log_tail = (stdout + stderr)[-2000:]
		info = {"seconds": seconds, "exit_code": proc.returncode}

		if proc.returncode != 0:
			info["log_tail"] = log_tail
			return FAILED_EXIT, None, info

		outputs = sorted(p for p in out_dir.rglob("*.js") if p.is_file()) if out_dir.exists() else []
		main = [p for p in outputs if p.name in ("deobfuscated.js", "deobfuscated_original_code.js")]
		extra = [p for p in outputs if p not in main]
		info["unpacked_module_files"] = len(extra)

		if not main:
			info["log_tail"] = log_tail
			return FAILED_NO_OUTPUT, None, info

		# Prefer deobfuscated.js; deobfuscated_original_code.js means webcrack failed.
		main_file = next((p for p in main if p.name == "deobfuscated.js"), main[0])
		text = main_file.read_text(encoding="utf-8", errors="replace")

		if not text.strip():
			info["log_tail"] = log_tail
			return FAILED_EMPTY_OUTPUT, None, info

		if args.include_unpacked_modules and extra:
			info["unpacked_modules"] = {
				str(p.relative_to(main_file.parent)): p.read_text(encoding="utf-8", errors="replace")
				for p in extra
			}

		if "WASM code detected" in stdout:
			status = SKIPPED_WASM
		elif main_file.name == "deobfuscated_original_code.js":
			status = OK_WEBCRACK_FALLBACK
		else:
			status = OK

		return status, text, info


def _kill_group(proc):
	"""Kill tsx and anything it forked (webcrack worker)."""
	try:
		os.killpg(proc.pid, 9)
	except (ProcessLookupError, PermissionError):
		pass


# ============================================================
# Package-level processing
# ============================================================

def deobfuscate_package(pkg, run_dir, args):
	log_path = run_dir / "deobf_logs" / f"{pkg.key}.json"
	out_root = run_dir / "deobfuscated" / pkg.key

	if not args.force and (prev := read_json(log_path)) and prev.get("finished"):
		print(f"[skip] {pkg.key}: already deobfuscated ({prev['package_status']})")
		return prev

	src_root = pkg.source_dir
	if not src_root.is_dir():
		result = {
			"key": pkg.key, "package_id": pkg.package_id,
			"package_status": "missing_source", "finished": True,
			"source_dir": str(src_root), "files": [],
		}
		write_json(log_path, result)
		print(f"[MISSING] {pkg.key}: {src_root}")
		return result

	if out_root.exists():
		shutil.rmtree(out_root)
	out_root.mkdir(parents=True)

	files = list(iter_files(src_root))
	js_files = [f for f in files if is_js(f)]

	# Copy non-JS files verbatim.
	for rel in files:
		if not is_js(rel):
			dest = out_root / rel
			dest.parent.mkdir(parents=True, exist_ok=True)
			shutil.copy2(src_root / rel, dest)

	def handle(rel):
		src = src_root / rel
		size = src.stat().st_size
		entry = {"file": str(rel), "bytes": size}

		if args.max_file_bytes and size > args.max_file_bytes:
			status, text, info = "skipped_too_large", None, {}
		else:
			status, text, info = run_jsimplifier(src, args)

		entry.update({"status": status, **{k: v for k, v in info.items() if k != "unpacked_modules"}})
		dest = out_root / rel
		dest.parent.mkdir(parents=True, exist_ok=True)

		if text is not None:
			dest.write_text(text, encoding="utf-8")
			entry["output"] = "deobfuscated"
			for mod_rel, mod_text in info.get("unpacked_modules", {}).items():
				mod_dest = out_root / f"{rel}.unpacked" / mod_rel
				mod_dest.parent.mkdir(parents=True, exist_ok=True)
				mod_dest.write_text(mod_text, encoding="utf-8")
		elif args.on_file_failure == "keep-original":
			shutil.copy2(src, dest)
			entry["output"] = "original_copied"
		else:  # "drop"
			entry["output"] = "dropped"

		print(f"    {status:<22} {entry.get('seconds', '-'):>7}s  {rel}")
		return entry

	print(f"[{pkg.key}] {len(js_files)} JS file(s)")
	t0 = time.monotonic()
	with ThreadPoolExecutor(max_workers=args.jobs) as pool:
		entries = list(pool.map(handle, js_files))

	n_ok = sum(e["status"] in SUCCESS_STATUSES for e in entries)
	n_fail = len(entries) - n_ok

	if not js_files:
		package_status = "no_js_files"
	elif n_fail == 0:
		package_status = "ok"
	elif n_ok == 0:
		package_status = "failed"
	else:
		package_status = "partial"

	result = {
		"key": pkg.key,
		"package_id": pkg.package_id,
		"dataset": pkg.dataset,
		"group": pkg.group,
		"source_dir": str(src_root),
		"package_status": package_status,
		"js_files": len(js_files),
		"js_files_ok": n_ok,
		"js_files_failed": n_fail,
		"seconds": round(time.monotonic() - t0, 2),
		"on_file_failure": args.on_file_failure,
		"finished": True,
		"files": entries,
	}
	write_json(log_path, result)
	print(f"[{pkg.key}] -> {package_status} ({n_ok}/{len(js_files)} ok)")
	return result


# ============================================================
# Main
# ============================================================

def main():
	ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	ap.add_argument("--run", required=True, help="Run name; outputs go to Pipeline/runs/<run>/")
	ap.add_argument("--manifest", default=DEFAULT_MANIFEST, help="CSV with dataset,group,package_id")
	ap.add_argument("--only", nargs="*", help="Only packages whose id/key contains one of these strings")
	ap.add_argument("--limit", type=int, help="Only the first N packages of the manifest")
	ap.add_argument("--model", default="none",
		help="JSimplifier --model. 'none' = AST/dynamic stages only, no LLM renaming (default, deterministic). "
		     "e.g. gpt-4o-mini enables the Humanizer (needs OPENAI_API_KEY).")
	ap.add_argument("--skip-dynamic", action="store_true",
		help="Static-only JSimplifier (adds --skip-dynamic-analysis --skip-mixed-analysis)")
	ap.add_argument("--file-timeout", type=int, default=300, help="Seconds per JS file (default 300)")
	ap.add_argument("--max-file-bytes", type=int, default=0, help="Skip files larger than this (0 = no limit)")
	ap.add_argument("--on-file-failure", choices=["keep-original", "drop"], default="keep-original",
		help="What goes into the mirror when JSimplifier fails on a file (default keep-original)")
	ap.add_argument("--include-unpacked-modules", action="store_true",
		help="Also write webcrack-unpacked bundle modules next to the file (<file>.unpacked/...)")
	ap.add_argument("--jobs", type=int, default=2, help="Files processed in parallel (default 2)")
	ap.add_argument("--node-memory-mb", type=int, default=4096)
	ap.add_argument("--force", action="store_true", help="Redo packages that already finished")
	args = ap.parse_args()

	if not (JSIMPLIFIER_DIR / "node_modules" / ".bin" / "tsx").exists():
		sys.exit(f"JSimplifier not installed at {JSIMPLIFIER_DIR}. Run setup_tools.sh first.")

	run_dir = DEFAULT_RUNS_DIR / args.run
	run_dir.mkdir(parents=True, exist_ok=True)

	packages = select_packages(load_manifest(args.manifest), args.only, args.limit)

	node_version = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip()
	write_json(run_dir / "deobf_config.json", {
		"started_at": datetime.now(timezone.utc).isoformat(),
		"manifest": str(args.manifest),
		"packages": len(packages),
		"jsimplifier_dir": str(JSIMPLIFIER_DIR),
		"jsimplifier_commit": git_commit(JSIMPLIFIER_DIR),
		"node_version": node_version,
		**{k: v for k, v in vars(args).items() if k not in ("only",)},
		"only": args.only,
	})

	summary = {}
	for i, pkg in enumerate(packages, 1):
		print(f"\n=== [{i}/{len(packages)}] {pkg.package_id} ({pkg.dataset}/{pkg.group})")
		result = deobfuscate_package(pkg, run_dir, args)
		summary[result["package_status"]] = summary.get(result["package_status"], 0) + 1

	print("\n" + "=" * 60)
	print("DEOBFUSCATION SUMMARY")
	print("=" * 60)
	for status, n in sorted(summary.items()):
		print(f"  {status:<16} {n}")
	print(f"\nMirror: {run_dir / 'deobfuscated'}")
	print(f"Logs:   {run_dir / 'deobf_logs'}")


if __name__ == "__main__":
	main()
