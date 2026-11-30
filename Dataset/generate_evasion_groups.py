
#!/usr/bin/env python3

import csv
from pathlib import Path

# Paths relative to this script
BASE_DIR = Path(__file__).resolve().parent

print(BASE_DIR)
FILTERED_MALWARE = BASE_DIR / "filtered_malware"
SOURCE_CSV = BASE_DIR / "package_complexity_analysis.csv"

OUTPUT_CSV = BASE_DIR / "malware_evasion_groups.csv"

# Techniques considered obfuscation-related for this analysis
OBFUSCATION_TECHNIQUES = {
	"Encoding_Obfuscation",
	"String_Obfuscation",
	"Code_Structure_Obfuscation",
}

def normalize_package_id(package_name, version):
	"""Normalize a directory package name and version to the CSV package_id format."""
	if package_name.startswith("@") and "/" in package_name:
		package_name = package_name.replace("/", "##", 1)

	return f"{package_name}/{version}"


def get_filtered_package_ids(root):
	"""Identify package/version pairs in the normalized filtered dataset."""
	package_ids = set()

	if not root.exists():
		raise FileNotFoundError(f"Directory not found: {root}")

	for package_dir in root.iterdir():
		if not package_dir.is_dir():
			continue

		# Unscoped package: package/version
		for version_dir in package_dir.iterdir():
			if not version_dir.is_dir():
				continue

			# Only accept version directories containing package.json
			if not (version_dir / "package.json").is_file():
				continue

			package_id = normalize_package_id(
				package_dir.name,
				version_dir.name
			)

			package_ids.add(package_id)

	return package_ids

def main():
	if not SOURCE_CSV.exists():
		raise FileNotFoundError(f"Source CSV not found: {SOURCE_CSV}")

	filtered_ids = get_filtered_package_ids(FILTERED_MALWARE)

	with SOURCE_CSV.open("r", newline="", encoding="utf-8-sig") as infile:
		reader = csv.DictReader(infile)

		if not reader.fieldnames or "package_id" not in reader.fieldnames:
			raise ValueError("Source CSV must contain a package_id column.")

		source_rows = list(reader)

	matched_rows = []

	## Get unannotated
	annotated_package_ids = {
		row["package_id"] for row in source_rows
	}

	missing_ids = filtered_ids - annotated_package_ids

	missing_csv = BASE_DIR / "missing_annotation_ids.txt"

	with open(missing_csv, "w", encoding="utf-8") as f:
		for package_id in sorted(missing_ids):
			f.write(package_id + "\n")

	print(f"\nMissing annotation IDs: {len(missing_ids)}")
	print(f"Saved to: {missing_csv}")

	for package_id in sorted(missing_ids):
		print(package_id)	
	##

	for row in source_rows:
		package_id = row["package_id"].strip()

		if package_id not in filtered_ids:
			continue

		categories = [
			category.strip()
			for category in (row.get("categories") or "").split(";")
			if category.strip()
		]

		has_obfuscation = any(
			category in OBFUSCATION_TECHNIQUES
			for category in categories
		)

		has_non_obfuscation = any(
			category not in OBFUSCATION_TECHNIQUES
			for category in categories
		)

		has_annotations = len(categories) > 0

		row["obfuscation_group"] = (
			"1" if has_obfuscation else "0"
		)
		row["non_obfuscation_group"] = (
			"1" if has_non_obfuscation else "0"
		)
		row["annotation_status"] = (
			"Annotated" if has_annotations else "Unannotated"
		)

		matched_rows.append(row)

	# Preserve original columns and append group columns
	original_columns = reader.fieldnames
	output_columns = original_columns + [
		"obfuscation_group",
		"non_obfuscation_group",
		"annotation_status",
	]

	with OUTPUT_CSV.open("w", newline="", encoding="utf-8") as outfile:
		writer = csv.DictWriter(outfile, fieldnames=output_columns)
		writer.writeheader()
		writer.writerows(matched_rows)

	# Summary
	obfuscation_count = sum(
		row["obfuscation_group"] == "1"
		for row in matched_rows
	)

	non_obfuscation_count = sum(
		row["non_obfuscation_group"] == "1"
		for row in matched_rows
	)

	unannotated_count = sum(
		row["annotation_status"] == "Unannotated"
		for row in matched_rows
	)

	overlap_count = sum(
		row["obfuscation_group"] == "1"
		and row["non_obfuscation_group"] == "1"
		for row in matched_rows
	)

	print(f"Filtered malware packages found: {len(filtered_ids)}")
	print(f"Matched annotation rows: {len(matched_rows)}")
	print(f"Obfuscation group: {obfuscation_count}")
	print(f"Non-obfuscation group: {non_obfuscation_count}")
	print(f"Overlap: {overlap_count}")
	print(f"Unannotated: {unannotated_count}")
	print(f"Output: {OUTPUT_CSV}")


if __name__ == "__main__":
	main()
