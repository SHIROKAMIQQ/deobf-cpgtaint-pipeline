
#!/usr/bin/env python3

import csv
import re
import shutil
import os
from pathlib import Path

# ============================================================
# Configuration
# ============================================================

BASE_DIR = Path.home() / "deobf-cpgtaint-pipeline" / "Dataset"

SOURCE_DIRS = {
	"malware": BASE_DIR / "unzip_malware",
	"benign": BASE_DIR / "unzip_benign",
}

OUTPUT_DIRS = {
	"malware": BASE_DIR / "filtered_malware",
	"benign": BASE_DIR / "filtered_benign",
}

REPORT_PATH = BASE_DIR / "filter_report.csv"
ANNOTATION_PATH = BASE_DIR / "package_complexity_analysis.csv"

JS_EXTENSIONS = {".js", ".mjs", ".cjs"}

ANNOTATED_PACKAGE_IDS = set()

# ============================================================
# Version handling
# ============================================================

def version_key(version):
	numbers = re.findall(r"\d+", version)

	if not numbers:
		return None

	return tuple(int(n) for n in numbers)


def is_version_directory(path):
	return path.is_dir() and version_key(path.name) is not None


# ============================================================
# Annotation lookup
# ============================================================

def normalize_package_id(package_name, version):
	"""
	Normalize package/version IDs to match the annotation CSV.

	Scoped packages:
		@scope/package -> @scope##package
	"""

	if package_name.startswith("@") and "/" in package_name:
		package_name = package_name.replace("/", "##", 1)

	return f"{package_name}/{version}"


def load_annotations():
	"""
	Load package/version IDs present in the annotation CSV.
	"""

	annotated_ids = set()

	if not ANNOTATION_PATH.exists():
		raise FileNotFoundError(
			f"Annotation CSV not found: {ANNOTATION_PATH}"
		)

	with ANNOTATION_PATH.open(
		"r",
		newline="",
		encoding="utf-8"
	) as f:

		reader = csv.DictReader(f)

		if "package_id" not in (reader.fieldnames or []):
			raise ValueError(
				"Annotation CSV does not contain a package_id column."
			)

		for row in reader:
			package_id = row.get("package_id", "").strip()

			if package_id:
				annotated_ids.add(package_id)

	print(
		f"Loaded {len(annotated_ids)} package IDs "
		"from annotation CSV"
	)

	return annotated_ids


# ============================================================
# Package root detection and normalization
# ============================================================

def find_package_root(version_dir):
	"""
	Identify the actual npm package root.

	Preferred layout:
		version_dir/.../package/package.json

	Also supports:
		version_dir/package.json

	Returns:
		(package_root, reason)

	package_root is None if no unique root can be identified.
	"""

	package_json_files = []

	# Recursively search while skipping inaccessible directories.
	try:
		for current_root, dirs, files in os.walk(
			version_dir,
			onerror=lambda e: None
		):
			current_root = Path(current_root)

			for filename in files:
				if filename != "package.json":
					continue

				p = current_root / filename

				try:
					if p.is_file() and not p.is_symlink():
						package_json_files.append(p)
				except (OSError, PermissionError):
					continue

	except (OSError, PermissionError):
		return None, "unreadable_package"

	if not package_json_files:
		return None, "missing_package_json"

	# Prefer directories literally named "package".
	package_candidates = [
		p.parent
		for p in package_json_files
		if p.parent.name == "package"
	]

	if len(package_candidates) == 1:
		return package_candidates[0], "eligible"

	if len(package_candidates) > 1:
		return None, "ambiguous_package_roots"

	# Fallback: package.json directly inside the version directory.
	direct_package_json = version_dir / "package.json"

	try:
		if direct_package_json.is_file() and not direct_package_json.is_symlink():
			return version_dir, "eligible"
	except (OSError, PermissionError):
		return None, "unreadable_package"

	return None, "package_directory_not_found"


# ============================================================
# Package validation
# ============================================================

def inspect_package(package_root):
	"""
	Returns: (status, reason)

	Status:
		True  = eligible
		False = excluded
	"""

	if not package_root.exists() or not package_root.is_dir():
		return False, "missing_package_directory"

	if not (package_root / "package.json").is_file():
		return False, "missing_package_json"

	try:
		files = list(package_root.rglob("*"))

		# Ignore symbolic links when inspecting files.
		regular_files = [
			f for f in files
			if f.is_file() and not f.is_symlink()
		]

		if not regular_files:
			return False, "empty_package"

		js_files = [
			f for f in regular_files
			if f.suffix.lower() in JS_EXTENSIONS
		]

		if not js_files:
			return False, "no_javascript_source"

		# Check readability without executing files.
		for file_path in regular_files:
			try:
				with file_path.open("rb") as f:
					f.read(1)

			except (OSError, PermissionError):
				return False, "unreadable_package"

		return True, "eligible"

	except (OSError, PermissionError):
		return False, "unreadable_package"


# ============================================================
# Dataset processing
# ============================================================

def process_category(category):

	source_root = SOURCE_DIRS[category]
	output_root = OUTPUT_DIRS[category]

	if not source_root.exists():
		print(f"[ERROR] Source directory not found: {source_root}")
		return []

	# Reset output directory for a reproducible run.
	if output_root.exists():
		shutil.rmtree(output_root)

	output_root.mkdir(parents=True, exist_ok=True)

	report_rows = []

	package_names = sorted(
		p.name for p in source_root.iterdir()
		if p.is_dir()
	)

	print(f"\nProcessing {category}: {len(package_names)} package names")

	for package_name in package_names:

		package_name_dir = source_root / package_name

		version_dirs = sorted(
			[
				p for p in package_name_dir.iterdir()
				if is_version_directory(p)
			],
			key=lambda p: version_key(p.name)
		)

		if not version_dirs:
			report_rows.append({
				"category": category,
				"package": package_name,
				"version": "",
				"status": "excluded",
				"reason": "no_version_directory",
			})

			print(f"[EXCLUDED] {package_name}: no version directory")
			continue

		# Keep only the latest numeric version.
		latest_version_dir = version_dirs[-1]

		for version_dir in version_dirs[:-1]:
			report_rows.append({
				"category": category,
				"package": package_name,
				"version": version_dir.name,
				"status": "excluded",
				"reason": "older_version",
			})

			print(
				f"[EXCLUDED] {package_name}/{version_dir.name}: "
				"older version"
			)

		version = latest_version_dir.name

		# Require annotation coverage for malware samples.
		if category == "malware":
			package_id = normalize_package_id(
				package_name,
				version
			)

			if package_id not in ANNOTATED_PACKAGE_IDS:
				report_rows.append({
					"category": category,
					"package": package_name,
					"version": version,
					"status": "excluded",
					"reason": "missing_annotation",
				})

				print(
					f"[EXCLUDED] {package_name}/{version}: "
					"missing_annotation"
				)
				continue

		# Locate the actual package root recursively.
		package_root, root_reason = find_package_root(
			latest_version_dir
		)

		if package_root is None:
			report_rows.append({
				"category": category,
				"package": package_name,
				"version": version,
				"status": "excluded",
				"reason": root_reason,
			})

			print(f"[EXCLUDED] {package_name}/{version}: {root_reason}")
			continue

		eligible, reason = inspect_package(package_root)

		if not eligible:
			report_rows.append({
				"category": category,
				"package": package_name,
				"version": version,
				"status": "excluded",
				"reason": reason,
			})

			print(f"[EXCLUDED] {package_name}/{version}: {reason}")
			continue

		# Normalized output: only actual package contents.
		destination = output_root / package_name / version

		destination.parent.mkdir(parents=True, exist_ok=True)

		try:
			shutil.copytree(
				package_root,
				destination,
				symlinks=True,
			)

		except (OSError, shutil.Error) as e:
			if destination.exists():
				shutil.rmtree(destination)

			report_rows.append({
				"category": category,
				"package": package_name,
				"version": version,
				"status": "excluded",
				"reason": f"copy_error: {e}",
			})

			print(f"[EXCLUDED] {package_name}/{version}: copy error")
			continue

		report_rows.append({
			"category": category,
			"package": package_name,
			"version": version,
			"status": "included",
			"reason": "eligible_normalized",
		})

		print(f"[INCLUDED] {package_name}/{version}")

	return report_rows


# ============================================================
# Main
# ============================================================

def main():

	global ANNOTATED_PACKAGE_IDS

	BASE_DIR.mkdir(parents=True, exist_ok=True)

	ANNOTATED_PACKAGE_IDS = load_annotations()

	all_rows = []

	for category in ("malware", "benign"):
		rows = process_category(category)
		all_rows.extend(rows)

	# Generate CSV report.
	fieldnames = [
		"category",
		"package",
		"version",
		"status",
		"reason",
	]

	with REPORT_PATH.open("w", newline="", encoding="utf-8") as f:
		writer = csv.DictWriter(f, fieldnames=fieldnames)
		writer.writeheader()
		writer.writerows(all_rows)

	# Summary.
	print("\n" + "=" * 60)
	print("FILTERING SUMMARY")
	print("=" * 60)

	for category in ("malware", "benign"):

		rows = [
			r for r in all_rows
			if r["category"] == category
		]

		included = sum(r["status"] == "included" for r in rows)
		excluded = sum(r["status"] == "excluded" for r in rows)

		print(f"{category.capitalize()}:")
		print(f"  Included: {included}")
		print(f"  Excluded: {excluded}")

		if category == "malware":
			missing_annotations = sum(
				r["reason"] == "missing_annotation"
				for r in rows
			)

			print(
				f"  Missing annotations: "
				f"{missing_annotations}"
			)

	print(f"\nReport: {REPORT_PATH}")
	print("Filtering and normalization complete.")


if __name__ == "__main__":
	main()
