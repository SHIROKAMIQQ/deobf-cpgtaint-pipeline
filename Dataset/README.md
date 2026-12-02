# Dataset Preparation


## 0. Prerequisites
Make sure you have installed the python3 requirements into your `.venv`.
```bash
# Create venv in project root directory
python3 -m venv .venv

# Use .venv
source .venv/bin/activate

# Install requirements into .venv. Only done once.
pip3 install -r requirements.txt
```


This directory contains the scripts and data used to prepare the experimental dataset for the JavaScript deobfuscation and CPG-based taint slicing study.

The dataset preparation process consists of five stages:

1. Fetch the original dataset archives.
2. Extract the malware and benign packages.
3. Filter invalid and unsuitable packages.
4. Group malware packages according to their evasion annotations.
5. Randomly sample the packages for experimentation.

## 1. Directory Structure

The expected directory structure is:

```text
Dataset/
├── fetch_dataset_zip.py
├── fetch_dataset_zip.sh
├── filter_dataset.py
├── generate_evasion_groups.py
├── sampling.py
│
├── zip_malware/
├── zip_benign/
│
├── unzip_malware/
├── unzip_benign/
│
├── filtered_malware/
├── filtered_benign/
│
├── experiment_malware/
├── experiment_benign/
│
├── filter_report.csv
└── evasion_groups.csv
```

### Directory descriptions

| Directory | Description |
|---|---|
| `zip_malware/` | Original compressed malware package archives. |
| `zip_benign/` | Original compressed benign package archives. |
| `unzip_malware/` | Extracted malware packages. |
| `unzip_benign/` | Extracted benign packages. |
| `filtered_malware/` | Valid malware packages retained after filtering. |
| `filtered_benign/` | Valid benign packages retained after filtering. |
| `experiment_malware/` | Sampled malware packages selected for experimentation. |
| `experiment_benign/` | Sampled benign packages selected for experimentation. |

## 2. Initialization

Run the following commands from the repository root.

### Step 1: Fetch the dataset

Execute the fetch script:

```bash
python3 Dataset/fetch_dataset_zip.py
```

This initializes the dataset by shallow-cloning the NPMAnalysis repository and copying the required malware and benign archives into the local Dataset directory.

Only the required dataset archive directories are copied.

Expected outputs:

```text
Dataset/
├── zip_malware/
└── zip_benign/
```

### Step 2: Extract the archives

Extract the malware and benign archives into their respective directories:
```bash
python3 Dataset/unzip_npm_packages.py
```

The resulting structure should be:

```text
Dataset/
├── unzip_malware/
└── unzip_benign/
```

Preserve the package and version directory structure when extracting the archives.

## 3. Dataset Preparation

Run the following scripts in order.

### Step 3: Filter the dataset

```bash
python3 Dataset/filter_dataset.py
```

This script processes the extracted malware and benign packages.

**Input:**
- `Dataset/unzip_malware/`
- `Dataset/unzip_benign/`

**Output:**
- `Dataset/filtered_malware/`
- `Dataset/filtered_benign/`
- `Dataset/filter_report.csv`

The filtering process:
- Retains the latest numeric package version.
- Excludes older package versions.
- Excludes corrupted or unreadable packages.
- Excludes empty packages.
- Excludes packages without JavaScript source files.
- Recognizes `.js` and `.ts` files.

For malware packages, packages without corresponding annotation records are also excluded so that the subsequent evasion grouping and sampling stages can use the available annotations.

The filtering report records the results of the filtering process.

### Step 4: Generate malware evasion groups

```bash
python3 Dataset/generate_evasion_groups.py
```

This script categorizes the filtered malware packages using their evasion technique annotations.

The classification distinguishes between:

- **Obfuscation:** Packages annotated with at least one of the selected obfuscation techniques:
  - `Encoding_Obfuscation`
  - `String_Obfuscation`
  - `Code_Structure_Obfuscation`

- **Non-obfuscation:** Packages with evasion annotations but without any of the selected obfuscation techniques.

- **Non-evasion:** Packages without an identified evasion technique.

A package may have multiple evasion technique annotations. Packages with multiple techniques are classified as obfuscated if they contain at least one of the selected obfuscation techniques.

**Output:**

```text
Dataset/malware_evasion_groups.csv
```

The CSV contains the malware package classifications used during experimental sampling.

### Step 5: Sample the experimental dataset

```bash
python3 Dataset/sampling.py
```

This script randomly selects packages from the filtered dataset using a fixed random seed to ensure reproducibility.

The target experimental dataset consists of:

**Benign packages:**
- 40 randomly selected benign packages.

**Malware packages:**
- 20 obfuscated packages.
- 20 non-obfuscated packages with evasion annotations.
- 20 non-evasion packages.

This produces a total of:

| Category | Sample Count |
|---|---:|
| Benign | 40 |
| Obfuscated malware | 20 |
| Non-obfuscated malware | 20 |
| Non-evasion malware | 20 |
| **Total** | **100** |

The script copies the selected packages rather than moving them, preserving the filtered dataset.

All sampled malware packages are placed directly inside `experiment_malware/`. Their respective classifications are maintained in the CSV report rather than through separate category directories.

The benign packages are placed inside `experiment_benign/`.

## 4. Execution Summary

To reproduce the dataset preparation process, execute the following commands from the repository root:

```bash
# 1. Fetch the original dataset
python3 Dataset/fetch_dataset_zip.py

# 2. Extract the archives
# Extract zip_malware into unzip_malware
# Extract zip_benign into unzip_benign
python3 Dataset/unzip_npm_packages.py

# 3. Filter invalid and unsuitable packages
python3 Dataset/filter_dataset.py

# 4. Generate malware evasion classifications
python3 Dataset/generate_evasion_groups.py

# 5. Generate the experimental sample
python3 Dataset/sampling.py
```

## 5. Important Notes

- Run the scripts in the specified order because each stage depends on the outputs of the preceding stage.
- Do not manually modify the generated filtered or experimental datasets unless necessary.
- Sampling uses a fixed random seed to ensure that repeated executions produce reproducible selections, provided the input dataset remains unchanged.
- The sampling script copies packages, preserving the original filtered dataset.
- The CSV reports should be retained because they provide the filtering and classification information needed to interpret the experimental dataset.
- If the original dataset changes, rerun the preparation pipeline to ensure consistency across all generated outputs.

## 6. Expected Final Output

After completing all preparation stages, the following directories should be available:

```text
Dataset/
├── filtered_malware/
├── filtered_benign/
├── experiment_malware/
├── experiment_benign/
├── filter_report.csv
└── evasion_groups.csv
```

The `experiment_malware/` and `experiment_benign/` directories contain the packages used in the preliminary experiments comparing the CPG-based taint slicer with and without JavaScript deobfuscation preprocessing.