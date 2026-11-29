
#!/usr/bin/env python3

import csv
import re
import shutil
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

# Files considered JavaScript source files.
JS_EXTENSIONS = {".js", ".mjs", ".cjs"}

# ============================================================
# Version handling
# ============================================================

def version_key(version):
	"""
	Extract numeric components from a version string.
	Examples:
		1.0.0 -> (1, 0, 0)
		2.1   -> (2, 1)
		10.0  -> (10, 0)

	This is intended for ordinary numeric npm package versions.
	"""

	numbers = re.findall(r"\d+", version)

	if not numbers:
		return None

	return tuple(int(n) for n in numbers)


def is_version_directory(path):
	return path.is_dir() and version_key(path.name) is not None


def find_package_root(version_dir):
	"""
	NPMAnalysis commonly uses:
		package-name/version/package/

	If the inner 'package' directory exists, use it.
	Otherwise, use the version directory itself.
	"""

	inner = version_dir / "package"

	if inner.is_dir():
		return inner

	return version_dir


# ============================================================
# Package validation
# ============================================================

def inspect_package(package_root):
	"""
	Returns:
		(status, reason)

	Status:
		True  = eligible
		False = excluded
	"""

	if not package_root.exists() or not package_root.is_dir():
		return False, "missing_package_directory"

	try:
		# Enumerate files without executing anything.
		files = list(package_root.rglob("*"))

		# Check whether the package contains any files.
		regular_files = [
			f for f in files
			if f.is_file() and not f.is_symlink()
		]

		if not regular_files:
			return False, "empty_package"

		# Check for JavaScript source files.
		js_files = [
			f for f in regular_files
			if f.suffix.lower() in JS_EXTENSIONS
		]

		if not js_files:
			return False, "no_javascript_source"

		# Check whether files can be opened and read.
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
			[p for p in package_name_dir.iterdir()
				if is_version_directory(p)],
			key=lambda p: version_key(p.name)
		)

		# Expected layout: package-name/version/package/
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
				f"older version"
			)

		version = latest_version_dir.name
		package_root = find_package_root(latest_version_dir)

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

		# Preserve the package/version/package structure.
		destination = output_root / package_name / version

		destination.mkdir(parents=True, exist_ok=True)

		if package_root == latest_version_dir:
			copy_source = package_root
			copy_destination = destination
		else:
			copy_source = package_root
			copy_destination = destination / "package"

		try:
			shutil.copytree(
				copy_source,
				copy_destination,
				symlinks=False,
				dirs_exist_ok=True,
			)

		except (OSError, shutil.Error) as e:
			# Remove incomplete copy.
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
			"reason": "eligible",
		})

		print(f"[INCLUDED] {package_name}/{version}")

	return report_rows


# ============================================================
# Main
# ============================================================

def main():

	BASE_DIR.mkdir(parents=True, exist_ok=True)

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

	print(f"\nReport: {REPORT_PATH}")
	print("Filtering complete.")


if __name__ == "__main__":
	main()
