# Running the pipeline on a Mac (synthetic test packages)

This runs the full pipeline (JSimplifier → Nguyen et al. slicer → CSVs) on the
10 synthetic packages in this folder, on your own Mac. It is fine to run these
locally because they contain no real malware. **Do not run the real NPMAnalysis
dataset this way**: `deobfuscate.py` executes parts of each package's code, and
real malware belongs on an isolated machine.

Written for Apple Silicon (M1/M2/M3/M4) running macOS. The pipeline was tested on Linux; the
macOS-specific parts (Homebrew packages, the `astgen-macos-arm` binary, BSD `sed`)
follow the tools' own documentation but haven't been run on a Mac yet. If a step
fails, see Troubleshooting at the end.

Time: about 15 minutes the first time (mostly downloads), then about 3 minutes per run.
Disk: about 1 GB in `Pipeline/tools/`.

---

## 1. Install the command-line tools

### 1a. Xcode Command Line Tools

```bash
xcode-select --install
```

This gives you `git`, `make` and a C++ compiler. JSimplifier depends on
`isolated-vm`, a native Node module that is compiled on your machine during
`npm install`, so the compiler is required. If it says they're already
installed, carry on.

### 1b. Homebrew

```bash
brew --version
```

If that says `command not found`, install Homebrew with the command on
https://brew.sh, then follow the "Next steps" it prints (two lines that add
`brew` to your PATH).

### 1c. Java 21 and Node 22

```bash
brew install openjdk@21 node@22
```

- **Java (JDK) 21** runs Joern, the tool that builds the Code Property Graph (CPG), and
  compiles Nguyen's Scala slicer. You need the full JDK, because the setup script
  calls `javac`.
- **Node 22** runs JSimplifier. Use 22 even if you already have a newer Node:
  `isolated-vm` is a native module, and 22 is the version this was tested with.

Homebrew installs both as "keg-only", meaning they're not put on your PATH
automatically, so they can't clash with other versions. Add them to your PATH:

```bash
echo 'export PATH="$(brew --prefix openjdk@21)/bin:$(brew --prefix node@22)/bin:$PATH"' >> ~/.zshrc
source ~/.zshrc
```

`~/.zshrc` runs every time you open a terminal. Putting the export there makes
the change permanent, and `source` applies it to the current window.

Check that the right versions are found:

```bash
java -version     # openjdk version "21..."
javac -version    # javac 21...
node -v           # v22...
python3 --version # 3.9 or newer (the macOS one is fine)
```

The Python scripts use only the standard library, so you don't need `pip install`.

---

## 2. Get the code

In your clone of `deobf-cpgtaint-pipeline`, on the `feat/pipeline` branch, with
`cs198-synthetic-test` copied in (see the push steps):

```bash
cd ~/path/to/deobf-cpgtaint-pipeline
git checkout feat/pipeline
ls Pipeline/setup_tools.sh Pipeline/tests/synthetic/manifest.csv   # both must exist
```

If `ls` can't find `Pipeline/setup_tools.sh`, the nested `Pipeline/Pipeline/`
folder hasn't been moved up yet; do that first.

---

## 3. Set up the tools (once)

```bash
cd Pipeline
chmod +x setup_tools.sh
./setup_tools.sh
```

`chmod +x` marks the script as executable. You only need it if git didn't keep
that permission.

What the script does, in order:

1. **Checks your machine**: OS, CPU and the versions of Java and Node. The first line
   should read `[ok] Darwin arm64, javac 21, node 22, astgen binary: astgen-macos-arm`.
2. **JSimplifier**: clones it at the pinned commit into `tools/JSIMPLIFIER`, points
   its lockfile at the main npm registry, and runs `npm install`. This is the
   slowest step, because it compiles `isolated-vm`.
3. **Nguyen's slicer**: clones the replication package at the pinned commit (source only).
4. **Joern v4.0.436**: downloads the release zip and unpacks only the JavaScript
   frontend.
5. **astgen**: downloads the macOS build of the JavaScript parser that Joern uses. If
   macOS refuses to run it, the script gives it a local signature (see Troubleshooting).
6. **Compiles** the slicer and our wrapper (`slicer_wrapper/PipelineMain.scala`) with
   the Scala compiler that comes inside Joern, so you don't need to install sbt.

It ends with `Done.` and three paths. It's safe to re-run: steps that already
finished are skipped. Everything goes into `Pipeline/tools/` and
`Pipeline/slicer_wrapper/build/`, which are gitignored, so nothing here gets committed.

---

## 4. Run the pipeline on the test packages

```bash
bash tests/synthetic/run_synthetic.sh
```

The script sets `DATASET_DIR` to `tests/synthetic/` (instead of `Dataset/`), so
the pipeline reads the test packages and `tests/synthetic/manifest.csv` instead of
the real sample. It then runs four stages:

| Stage | Script | What happens | Output in `runs/synthetic/` |
|---|---|---|---|
| 1 | `deobfuscate.py` | Copies each package and replaces every `.js` file with JSimplifier's output (Condition 2). Failures are recorded, not fatal. | `deobfuscated/`, `deobf_logs/` |
| 2 | `run_slicer.py` | Runs the slicer twice per package, on the original (C1) and the deobfuscated copy (C2), each in its own Java process with a 180 s timeout | `slices/original/`, `slices/jsimplifier/` |
| 3 | `collect_results.py` | Turns the per-package status files into the RQ1/RQ2 tables | `results_long.csv`, `results_paired.csv`, `summary.csv` |
| 4 | `detailed_metrics.py` | Per-slice and per-package size metrics | `slices_detail.csv`, `packages_detail.csv` |

You'll see one line per package per stage, e.g.
`[done      ] jsimplifier malware__obf-strarray__1.0.0  cpg_files=1 slices=4 (7.5s)`.
`obf-jsobf4` is expected to show `failed` in stage 1 and
`deobfuscation failed, not sliced` in stage 2. That crash is one of the findings.

Each stage resumes where it left off. To redo everything from scratch:

```bash
bash tests/synthetic/run_synthetic.sh --force
```

To try a single package into a separate folder (`--only` matches part of the
package id and can be repeated):

```bash
bash tests/synthetic/run_synthetic.sh --run onlytest --only obf-strarray --force
```

`bash tests/synthetic/run_synthetic.sh --help` lists all the options.

If your Mac has 8 GB of RAM and the slicer fails with `OutOfMemoryError`, use a
smaller Java heap: `bash tests/synthetic/run_synthetic.sh --heap 2G`.

---

## 5. Check your results

```bash
python3 tests/synthetic/compare_results.py
```

This compares your `runs/synthetic/packages_detail.csv` with the committed reference
run (`Results/synthetic-test-2026-12-03/`) on 9 outcome columns: deobfuscation status,
slicer phase, CPG counts, slice counts, and slice LOC/token totals. It doesn't compare
timings, because those depend on the machine. It should print
`All 20 package x condition rows match the reference run`.

If it prints `DIFF` lines, your Mac produced different outcomes. That's worth
knowing, because it means the tools behave differently across platforms, and the
paper should say which platform the reported results come from.

To open the CSVs:

```bash
open runs/synthetic/summary.csv          # opens in Numbers / Excel
open runs/synthetic/packages_detail.csv
```

What each CSV is for:

- **`summary.csv`**: RQ1. CPG success rate and non-empty slice rate per condition,
  the four paired outcome counts (both / only JSimplifier / only original / neither)
  and McNemar p-values, for all packages and per group.
- **`results_paired.csv`**: one row per package with both conditions side by side.
  This is where you find the discordant pairs, the packages that changed outcome.
- **`packages_detail.csv`**: RQ2 sizes. Input LOC/tokens, CPG files/methods/calls,
  timings, slice count, LOC and tokens per slice (total/mean/median/min/max), the
  slice-token ratio, and how much the slices overlap.
- **`slices_detail.csv`**: one row per slice, with its text, so you can quote examples.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Missing required commands: java javac` | JDK not on PATH | Redo step 1c, then open a new terminal |
| `Need JDK 21 or newer (found javac 17)` | An older JDK comes first on PATH | `which javac` should be under `.../openjdk@21/...`; fix the export line in `~/.zshrc` |
| `npm install` fails while building `isolated-vm` | No compiler, or a Node version it doesn't support | `xcode-select --install`; check `node -v` is 22, then `rm -rf tools/JSIMPLIFIER` and re-run setup |
| `Killed: 9` when astgen runs | macOS blocks unsigned binaries on Apple Silicon | `codesign --force --sign - tools/astgen-macos-arm` (setup tries this automatically) |
| `"astgen-macos-arm" cannot be opened` pop-up | macOS Gatekeeper | `xattr -d com.apple.quarantine tools/astgen-macos-arm` |
| `astgen not found at .../astgen-linux` | The old `common.py`, from before the macOS fix | Make sure the updated `common.py` from this folder was copied in |
| Every slicer run says `cpg_files=0` | astgen can't run | Run `tools/astgen-macos-arm --version` by itself and fix the error it shows |
| `permission denied: ./setup_tools.sh` | Not executable | `chmod +x setup_tools.sh` |
| Slicer `OutOfMemoryError` | Heap too big for your RAM, or too small | `--heap 2G` (8 GB Mac) or `--heap 4G` |
