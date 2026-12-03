#!/usr/bin/env python3
"""
Shared paths and helpers for the deobfuscation -> CPG taint slicing pipeline.

Package identity follows Dataset/sampling.py:
	unscoped  package/version          -> Dataset/experiment_<dataset>/package/version
	scoped    @scope##package/version  -> Dataset/experiment_<dataset>/@scope/package/version
"""

import csv
import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

# ============================================================
# Paths
# ============================================================

PIPELINE_DIR = Path(__file__).resolve().parent
REPO_DIR = PIPELINE_DIR.parent
DATASET_DIR = Path(os.environ.get("DATASET_DIR", REPO_DIR / "Dataset"))

TOOLS_DIR = Path(os.environ.get("TOOLS_DIR", PIPELINE_DIR / "tools"))
JSIMPLIFIER_DIR = Path(os.environ.get("JSIMPLIFIER_DIR", TOOLS_DIR / "JSIMPLIFIER"))
def astgen_binary_name():
	"""astgen release file for this OS/CPU (must match setup_tools.sh)."""
	import platform
	import sys
	arm = platform.machine().lower() in ("arm64", "aarch64")
	if sys.platform == "darwin":
		return "astgen-macos-arm" if arm else "astgen-macos"
	return "astgen-linux-arm" if arm else "astgen-linux"


ASTGEN_BIN = Path(os.environ.get("ASTGEN_BIN", TOOLS_DIR / astgen_binary_name()))
SLICER_CLASSPATH_FILE = PIPELINE_DIR / "slicer_wrapper" / "build" / "classpath.txt"

DEFAULT_MANIFEST = DATASET_DIR / "sampling_report.csv"
DEFAULT_RUNS_DIR = PIPELINE_DIR / "runs"

# File extensions treated as JavaScript source.
JS_EXTENSIONS = {".js", ".mjs", ".cjs"}

# Experimental conditions (methodology §4.3).
CONDITION_ORIGINAL = "original"        # Condition 1: no deobfuscator
CONDITION_JSIMPLIFIER = "jsimplifier"  # Condition 2: JSimplifier output
CONDITIONS = (CONDITION_ORIGINAL, CONDITION_JSIMPLIFIER)


# ============================================================
# Package records
# ============================================================

@dataclass(frozen=True)
class Package:
	dataset: str      # "malware" | "benign"
	group: str        # "deobf" | "nondeobf" | "non_evasion" | "benign"
	package_id: str   # e.g. "@scope##name/1.0.0"

	@property
	def key(self):
		"""Filesystem-safe, unique folder name used for every pipeline output."""
		return f"{self.dataset}__{self.package_id.replace('/', '__')}"

	@property
	def source_dir(self):
		"""Original package directory produced by Dataset/sampling.py."""
		name, version = self.package_id.rsplit("/", 1)
		rel = Path(*name.split("##", 1)) if name.startswith("@") else Path(name)
		return DATASET_DIR / f"experiment_{self.dataset}" / rel / version


def load_manifest(path=DEFAULT_MANIFEST):
	with Path(path).open(newline="", encoding="utf-8") as f:
		return [
			Package(row["dataset"].strip(), row["group"].strip(), row["package_id"].strip())
			for row in csv.DictReader(f)
		]


def select_packages(packages, only=None, limit=None):
	"""Filter by --only (package_id or key substrings) and --limit."""
	if only:
		packages = [p for p in packages if any(o in p.package_id or o in p.key for o in only)]
	if limit:
		packages = packages[:limit]
	return packages


def iter_files(root):
	"""Regular files under root (no symlinks followed), as paths relative to root."""
	root = Path(root)
	for current, dirs, files in os.walk(root, followlinks=False):
		dirs.sort()
		for name in sorted(files):
			p = Path(current) / name
			if p.is_symlink() or not p.is_file():
				continue
			yield p.relative_to(root)


def is_js(rel_path):
	return Path(rel_path).suffix.lower() in JS_EXTENSIONS


# ============================================================
# Small I/O helpers
# ============================================================

def read_json(path, default=None):
	try:
		return json.loads(Path(path).read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return default


def write_json(path, data):
	path = Path(path)
	path.parent.mkdir(parents=True, exist_ok=True)
	tmp = path.with_suffix(path.suffix + ".tmp")
	tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
	tmp.replace(path)


def git_commit(path):
	try:
		return subprocess.run(
			["git", "-C", str(path), "rev-parse", "HEAD"],
			capture_output=True, text=True, check=True
		).stdout.strip()
	except (OSError, subprocess.CalledProcessError):
		return None
