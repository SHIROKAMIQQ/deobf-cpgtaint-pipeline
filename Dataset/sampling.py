
#!/usr/bin/env python3

import csv
import random
import shutil
from pathlib import Path

# ============================================================
# Configuration
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

FILTERED_BENIGN = BASE_DIR / "filtered_benign"
FILTERED_MALWARE = BASE_DIR / "filtered_malware"

EXPERIMENT_BENIGN = BASE_DIR / "experiment_benign"
EXPERIMENT_MALWARE = BASE_DIR / "experiment_malware"

EVASION_CSV = BASE_DIR / "malware_evasion_groups.csv"
REPORT_PATH = BASE_DIR / "sampling_report.csv"

RANDOM_SEED = 42

BENIGN_SAMPLE_SIZE = 40
MALWARE_GROUP_SAMPLE_SIZE = 20

# ============================================================
# Package identification
# ============================================================

def get_package_id_from_version_dir(version_dir, dataset_root):
	"""
	Convert a normalized package/version directory into a package ID.

	Unscoped:
		package/version
		-> package/version

	Scoped:
		@scope/package/version
		-> @scope##package/version
	"""

	relative_path = version_dir.relative_to(dataset_root)
	parts = relative_path.parts

	if len(parts) == 2:
		package_name = parts[0]
		version = parts[1]

	elif len(parts) == 3 and parts[0].startswith("@"):
		package_name = f"{parts[0]}##{parts[1]}"
		version = parts[2]

	else:
		return None

	return f"{package_name}/{version}"


def get_packages(root):
	"""
	Identify normalized package/version directories.

	Only directories containing package.json directly are considered.
	"""

	if not root.exists():
		raise FileNotFoundError(f"Directory not found: {root}")

	packages = {}

	for manifest in root.rglob("package.json"):

		if manifest.is_symlink() or not manifest.is_file():
			continue

		version_dir = manifest.parent

		package_id = get_package_id_from_version_dir(
			version_dir,
			root
		)

		if package_id is None:
			continue

		packages[package_id] = version_dir

	return packages


# ============================================================
# Evasion group loading
# ============================================================

def load_evasion_groups():

	if not EVASION_CSV.exists():
		raise FileNotFoundError(
			f"Evasion group CSV not found: {EVASION_CSV}"
		)

	groups = {
		"deobf": set(),
		"nondeobf": set(),
		"non_evasion": set(),
	}

	with EVASION_CSV.open(
		"r",
		newline="",
		encoding="utf-8"
	) as f:

		reader = csv.DictReader(f)

		required_columns = {
			"package_id",
			"obfuscation_group",
			"non_obfuscation_group",
			"annotation_status",
		}

		if not required_columns.issubset(reader.fieldnames or []):
			raise ValueError(
				"malware_evasion_groups.csv is missing required columns."
			)

		for row in reader:

			package_id = row["package_id"].strip()

			obfuscation = row["obfuscation_group"] == "1"
			non_obfuscation = row["non_obfuscation_group"] == "1"
			annotation_status = row["annotation_status"].strip()

			# Obfuscation-only group.
			if obfuscation and not non_obfuscation:
				groups["deobf"].add(package_id)

			# Non-obfuscation-only group.
			elif non_obfuscation and not obfuscation:
				groups["nondeobf"].add(package_id)

			# Annotation exists, but no recorded evasion techniques.
			elif annotation_status == "Unannotated":
				groups["non_evasion"].add(package_id)

	return groups


# ============================================================
# Sampling
# ============================================================

def sample_packages(package_pool, sample_size, group_name, seed):

	available = sorted(package_pool)

	if len(available) < sample_size:
		raise ValueError(
			f"Insufficient packages for {group_name}: "
			f"requested {sample_size}, available {len(available)}"
		)

	rng = random.Random(seed)

	return rng.sample(available, sample_size)


# ============================================================
# Copying sampled packages
# ============================================================

def copy_samples(
	selected_ids,
	package_map,
	dataset_root,
	output_root,
	dataset_label,
	group_label
):

	report_rows = []
	failed_packages = []

	for package_id in sorted(selected_ids):

		source = package_map.get(package_id)

		if source is None:
			failed_packages.append(package_id)
			print(f"[FAILED] {package_id}: source not found")
			continue

		relative_path = source.relative_to(dataset_root)
		destination = output_root / relative_path

		destination.parent.mkdir(parents=True, exist_ok=True)

		try:
			shutil.copytree(
				source,
				destination,
				symlinks=True,
			)

		except (OSError, shutil.Error) as e:

			if destination.exists():
				shutil.rmtree(destination)

			failed_packages.append(package_id)
			print(f"[FAILED] {package_id}: {e}")
			continue

		report_rows.append({
			"dataset": dataset_label,
			"group": group_label,
			"package_id": package_id,
		})

		print(f"[SAMPLED] {group_label}: {package_id}")

	if failed_packages:
		raise RuntimeError(
			f"{len(failed_packages)} package(s) failed to copy "
			"for group {group_label}. See terminal output."
		)

	return report_rows


# ============================================================
# Main
# ============================================================

def main():

	# Reset experiment directories.
	for output_dir in (
		EXPERIMENT_BENIGN,
		EXPERIMENT_MALWARE,
	):

		if output_dir.exists():
			shutil.rmtree(output_dir)

		output_dir.mkdir(parents=True, exist_ok=True)

	# Load available packages.
	benign_package_map = get_packages(FILTERED_BENIGN)
	malware_package_map = get_packages(FILTERED_MALWARE)

	print(f"Benign packages found: {len(benign_package_map)}")
	print(f"Malware packages found: {len(malware_package_map)}")

	# Load evasion group annotations.
	evasion_groups = load_evasion_groups()

	# Intersect annotation groups with actual filtered packages.
	deobf_pool = (
		evasion_groups["deobf"]
		& malware_package_map.keys()
	)

	nondeobf_pool = (
		evasion_groups["nondeobf"]
		& malware_package_map.keys()
	)

	non_evasion_pool = (
		evasion_groups["non_evasion"]
		& malware_package_map.keys()
	)

	print("\nAvailable malware pools:")
	print(f"  Deobf: {len(deobf_pool)}")
	print(f"  Nondeobf: {len(nondeobf_pool)}")
	print(f"  Non-evasion: {len(non_evasion_pool)}")

	# --------------------------------------------------------
	# Sample benign packages
	# --------------------------------------------------------

	benign_selected = sample_packages(
		benign_package_map.keys(),
		BENIGN_SAMPLE_SIZE,
		"benign",
		RANDOM_SEED
	)

	# --------------------------------------------------------
	# Sample malware packages
	# --------------------------------------------------------

	deobf_selected = sample_packages(
		deobf_pool,
		MALWARE_GROUP_SAMPLE_SIZE,
		"deobf",
		RANDOM_SEED
	)

	nondeobf_selected = sample_packages(
		nondeobf_pool,
		MALWARE_GROUP_SAMPLE_SIZE,
		"nondeobf",
		RANDOM_SEED
	)

	non_evasion_selected = sample_packages(
		non_evasion_pool,
		MALWARE_GROUP_SAMPLE_SIZE,
		"non_evasion",
		RANDOM_SEED
	)

	# --------------------------------------------------------
	# Copy benign samples
	# --------------------------------------------------------

	report_rows = copy_samples(
		benign_selected,
		benign_package_map,
		FILTERED_BENIGN,
		EXPERIMENT_BENIGN,
		"benign",
		"benign"
	)

	# --------------------------------------------------------
	# Copy malware samples into a single directory
	# --------------------------------------------------------

	report_rows.extend(
		copy_samples(
			deobf_selected,
			malware_package_map,
			FILTERED_MALWARE,
			EXPERIMENT_MALWARE,
			"malware",
			"deobf"
		)
	)

	report_rows.extend(
		copy_samples(
			nondeobf_selected,
			malware_package_map,
			FILTERED_MALWARE,
			EXPERIMENT_MALWARE,
			"malware",
			"nondeobf"
		)
	)

	report_rows.extend(
		copy_samples(
			non_evasion_selected,
			malware_package_map,
			FILTERED_MALWARE,
			EXPERIMENT_MALWARE,
			"malware",
			"non_evasion"
		)
	)

	# --------------------------------------------------------
	# Generate sampling report
	# --------------------------------------------------------

	fieldnames = [
		"dataset",
		"group",
		"package_id",
	]

	with REPORT_PATH.open(
		"w",
		newline="",
		encoding="utf-8"
	) as f:

		writer = csv.DictWriter(
			f,
			fieldnames=fieldnames
		)

		writer.writeheader()
		writer.writerows(report_rows)

	# --------------------------------------------------------
	# Summary
	# --------------------------------------------------------

	print("\n" + "=" * 60)
	print("SAMPLING SUMMARY")
	print("=" * 60)

	print(f"Benign: {len(benign_selected)}")
	print(f"Deobf: {len(deobf_selected)}")
	print(f"Nondeobf: {len(nondeobf_selected)}")
	print(f"Non-evasion: {len(non_evasion_selected)}")
	print(
		f"Total malware: ",
		{len(deobf_selected) + len(nondeobf_selected) + len(non_evasion_selected)}
	)

	print(f"\nBenign output: {EXPERIMENT_BENIGN}")
	print(f"Malware output: {EXPERIMENT_MALWARE}")
	print(f"Report: {REPORT_PATH}")

	print("\nSampling complete.")


if __name__ == "__main__":
	main()
