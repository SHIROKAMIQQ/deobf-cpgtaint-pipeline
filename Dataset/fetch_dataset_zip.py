
#!/usr/bin/env python3

import shutil
import subprocess
import tempfile
from pathlib import Path

# Source repository
SOURCE_REPO = "https://github.com/lxyeternal/NPMAnalysis.git"

# Resolve the Dataset directory containing this script
DATASET_DIR = Path(__file__).resolve().parent

SOURCE_DIRS = ("zip_malware", "zip_benign")


def main():
	with tempfile.TemporaryDirectory(prefix="npmanalysis_") as temp_dir:
		temp_path = Path(temp_dir)
		clone_path = temp_path / "NPMAnalysis"


		print("Downloading NPMAnalysis dataset directories...")

		subprocess.run([
			"git",
			"clone",
			"--depth",
			"1",
			"--filter=blob:none",
			"--no-checkout",
			SOURCE_REPO,
			str(clone_path),
		], check=True)

		subprocess.run([
			"git",
			"-C",
			str(clone_path),
			"sparse-checkout",
			"init",
			"--cone",
		], check=True)

		subprocess.run([
			"git",
			"-C",
			str(clone_path),
			"sparse-checkout",
			"set",
			"Dataset/zip_malware",
			"Dataset/zip_benign",
			], check=True)

		subprocess.run([
			"git",
			"-C",
			str(clone_path),
			"checkout",
			], check=True)


		source_dataset = clone_path / "Dataset"

		# Verify both source directories exist before modifying anything.
		for directory in SOURCE_DIRS:
			source = source_dataset / directory

			if not source.is_dir():
				raise FileNotFoundError(
					f"Missing source directory: {source}"
				)

		# Stage both directories inside the destination Dataset directory.
		staging_dir = DATASET_DIR / ".dataset_staging"

		if staging_dir.exists():
			shutil.rmtree(staging_dir)

		staging_dir.mkdir()

		try:
			for directory in SOURCE_DIRS:
				shutil.copytree(
					source_dataset / directory,
					staging_dir / directory,
				)

			# Replace the existing dataset directories, if any.
			for directory in SOURCE_DIRS:
				destination = DATASET_DIR / directory
				staged = staging_dir / directory

				if destination.exists():
					shutil.rmtree(destination)

				staged.rename(destination)

		finally:
			# Remove staging files, even if copying or replacement fails.
			if staging_dir.exists():
				shutil.rmtree(staging_dir)

	# Temporary clone is automatically removed when TemporaryDirectory exits.
	print("\nDataset retrieval complete.")
	print(f"Location: {DATASET_DIR}")

	for directory in SOURCE_DIRS:
		print(f"  {directory}/")


if __name__ == "__main__":
	main()
