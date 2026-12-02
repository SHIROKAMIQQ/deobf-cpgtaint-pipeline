# Pipeline: JSimplifier → Nguyen et al. CPG taint slicer

Runs the two experimental conditions of the methodology (§4.3) on the
packages sampled by `Dataset/sampling.py`:

| Condition | Slicer input |
|---|---|
| 1. `original` | `Dataset/experiment_<dataset>/<pkg>/<ver>/` as-is |
| 2. `jsimplifier` | the same package after JSimplifier, rebuilt with identical file paths |

Both conditions use the same slicer code (Nguyen et al., commit `d54bf07`),
Joern v4.0.436, sources/sinks and 180 s timeout.

```
Dataset/sampling_report.csv ──► deobfuscate.py ──► runs/<run>/deobfuscated/<key>/   (Condition 2 input)
                                                    runs/<run>/deobf_logs/<key>.json
Dataset/experiment_*/        ─┐
runs/<run>/deobfuscated/     ─┴► run_slicer.py ──► runs/<run>/slices/<condition>/<key>/
                                                       status.json, slice_NNNN.txt, slicer.log
                                 collect_results.py ► runs/<run>/results_long.csv
                                                      runs/<run>/results_paired.csv
                                                      runs/<run>/summary.csv
```

## How JSimplifier output becomes slicer input

The two tools don't take the same input:

* **JSimplifier works on one file at a time.** It writes
  `<outputDir>/deobfuscated_<input path>/deobfuscated.js` and
  **overwrites its input file** during preprocessing.
* **Nguyen's slicer works on a whole package directory.** It passes that
  directory to Joern's `jssrc2cpg`, which builds one CPG across all files.

`deobfuscate.py` connects them. For each package it:

1. Copies every non-JS file (e.g. `package.json`) into
   `runs/<run>/deobfuscated/<key>/` unchanged.
2. Copies each `.js/.mjs/.cjs` file to a scratch folder, runs JSimplifier on
   that copy, and writes the result back under the **same relative path**.
   Cross-file `require('./x')` still resolves, and Joern's default
   file-ignore rules affect both conditions equally.
3. Records the status of every file in `deobf_logs/<key>.json`.

The slicer is then pointed at that folder in place of the original.

### Why there is a wrapper around the slicer

The slicer's `Main.scala` reads from a hardcoded `src/main/resources/input/`
and keeps a `checkpoint.txt` that skips package names it has already seen.
It also names slice files `<pkg>_<currentTimeMillis>.txt`, so two slices
written in the same millisecond **overwrite each other**. This happened on
the slicer's own bundled sample.

`slicer_wrapper/PipelineMain.scala` constructs the slicer's
`JoernDataFlowAnalysis` and calls `runDataFlowAnalysis()` unchanged. It only:

* takes input/output directories as arguments;
* writes one `slice_NNNN.txt` per entry of `slicedPaths`;
* writes `status.json` after each phase (`cpg_generating` → `cpg_done` →
  `slicing` → `done`). This separates CPG-generation failures and timeouts
  from slicing failures (CPG Generation Success Rate, §4.4.1). It also
  records how many source files made it into the CPG, because `jssrc2cpg`
  silently drops files it cannot parse.

Each (package, condition) pair runs in its own JVM, so a timed-out package
can't keep running in the background.

## Setup

Requires Node ≥ 20, JDK 21, git, curl and unzip. sbt is not needed.

```bash
cd Pipeline
./setup_tools.sh          # ~2.5 GB download, compiles the slicer (~2 min)
```

This clones JSimplifier and the slicer at pinned commits, downloads Joern
v4.0.436 and astgen v3.35.0 into `Pipeline/tools/`, and compiles the slicer
plus wrapper with the Scala compiler bundled in Joern.

Two JSimplifier install fixes are applied automatically. Its
`package-lock.json` points to `registry.npmmirror.com`; this is redirected to
`registry.npmjs.org`, and npm's integrity hashes guarantee the same tarballs.
The unused `gemini-js` dependency exists only on that mirror and is removed.

## Running

```bash
# 1. Condition 2 input (run inside the sandbox, see Safety)
python3 deobfuscate.py --run pilot1

# 2. Slicer, both conditions
python3 run_slicer.py --run pilot1 --heap 6G --jobs 1

# 3. Metrics
python3 collect_results.py --run pilot1
```

Useful flags:

* `--only <substring> ...` / `--limit N`: run on a subset.
* `deobfuscate.py --model gpt-4o-mini`: turns on JSimplifier's LLM renaming
  (needs `OPENAI_API_KEY`). Default is `none`; see the decisions below.
* `deobfuscate.py --skip-dynamic`: static-only JSimplifier.
* `deobfuscate.py --file-timeout 300`: seconds allowed per JS file.
* `run_slicer.py --timeout 180`: per-package slicer timeout (Nguyen et al. use 180 s).
* `collect_results.py --tokenizer hf:deepseek-ai/deepseek-coder-6.7b-instruct`:
  counts tokens with the tokenizer of Nguyen's LLM (needs `transformers`).
* All stages resume: finished packages are skipped unless you pass `--force`.

## Output columns

`results_paired.csv` has one row per package:

* `cpg_success_*`: got past CPG generation with no error or timeout, and
  the CPG contains at least one file.
* `slice_success_*`: slicing finished with at least one non-empty slice.
* `failure_stage_*`: `not_run`, `cpg_error`, `cpg_timeout`, `cpg_empty`,
  `slicing_error`, `slicing_timeout` or `no_slices`.
* `slice_loc_*`, `slice_tokens_*`: summed over the package's slices.
* `outcome`: `both`, `only_jsimplifier`, `only_original` or `neither` (§4.5).

`summary.csv` gives rates for all packages, per sampling group and per
dataset, plus the 4-way outcome counts, an exact McNemar p-value on the
discordant pairs (H1a/H1b), and median slice size over the `both` subset.

Failed or skipped packages stay in every denominator. Condition 2 counts as
`not_run` when JSimplifier failed on every file of a package (§4.3.2).

## Decisions baked into the defaults (check these as a group)

| Setting | Default | Alternative |
|---|---|---|
| JSimplifier LLM renaming | off (`--model none`) | `--model gpt-4o-mini` |
| JSimplifier fails on some files of a package | keep the original file in the mirror, mark package `partial` | `--on-file-failure drop` |
| JSimplifier fails on every file | Condition 2 recorded as a failure, not sliced | `run_slicer.py --deobf-failure slice-anyway` |
| Bundles unpacked by webcrack | only `deobfuscated.js` is kept; module files are counted, not added | `--include-unpacked-modules` |
| JSimplifier `/* Called:… */` comments in slices | stripped before counting LOC/tokens | `--keep-jsimplifier-annotations` |

LLM renaming is off by default because it isn't deterministic, costs API
calls, and renamed identifiers can accidentally match the slicer's regex
sinks (e.g. a function renamed to `write` or `save`). If you turn it on, fix
the model and run repeated trials, as the panel suggested.

## Safety

JSimplifier's dynamic stage evaluates sample code inside Node's `vm` module.
Its authors call this a theoretical escape risk and recommend extra
isolation. Run `deobfuscate.py` on malware only inside a disposable container
or VM with **no network** and resource limits. For example, with Docker
(not tested here):

```bash
docker run --rm --network none --memory 8g --cpus 2 \
  -v "$PWD/..":/work -w /work/Pipeline <image with node 22 + python3> \
  python3 deobfuscate.py --run pilot1
```

The slicer is static (it never executes package code).

## Known behaviour observed in testing

Seen on synthetic packages (`DATASET_DIR=... --manifest ...`), not on the
real dataset yet:

* JSimplifier resolved a simple hex-escaped string array (`process[_0x[0]]`
  → `process.env`). The slicer went from **0 slices to 4** on that package.
* On `javascript-obfuscator` 4.x output with base64 + rotated string arrays,
  JSimplifier **crashed** (webcrack `ReferenceError`, unhandled). Without
  rotation it finished but left `process[a0_0x11b2(478)]` unresolved and
  turned `JSON.stringify(...)` into `JSON(...)`.
* On a clean two-file package, JSimplifier's `avoidReDeclare` pass renamed
  the call `run(arg)` to `run_new(arg)` but not the function it calls, so
  the slicer lost that cross-file flow (2 slices → 1). Deobfuscation can make
  slicing worse, which the `only_original` outcome category captures.
* JSimplifier always transpiles with Babel `preset-env` and Prettier. Output
  is ES5/CommonJS and multi-line, so slice LOC is not directly comparable
  with minified one-line originals.

## Not covered yet

* Sensitive Feature Recall (§4.4.4) and the Webcrack reference set (§4.2.2).
* LLM classification (§4.3.3). The slices in `slices/<condition>/<key>/` are
  the input for Nguyen's `prompting/` code.
