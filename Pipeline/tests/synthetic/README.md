# Synthetic test packages

Ten small packages written by hand to check that the pipeline works end to end
before running it on the real dataset. **None of them is real malware**: the
"malicious" ones only contact `example.invalid`, a domain that can never resolve.
Never `npm install` them or run them with `node`; the pipeline only reads them
(JSimplifier evaluates small snippets inside an isolated VM with no `require`).

The layout copies `Dataset/` (`experiment_<dataset>/<name>/<version>`), so the
pipeline reads it by setting `DATASET_DIR` to this folder. `manifest.csv` has the
same columns as `Dataset/sampling_report.csv`.

## Packages

| Package | Group | What it does | What it tests |
|---|---|---|---|
| `@acme/tiny-utils/2.0.0` | benign | `add(a, b)` | Negative control: no sources or sinks; scoped names |
| `env-config/1.2.0` | benign | Reads `NODE_ENV`/`PORT` and a local `config/*.json` | Benign use of a source (`process.env`) |
| `fetch-json/0.3.1` | benign | `https.get(url)` → `JSON.parse` for a caller-supplied URL | Benign network code that still gets sliced |
| `minified-strutils/1.0.0` | benign | String helpers, shipped as `dist/strutils.min.js` (terser 5.51.4; source in `sources/`) | Minified benign code; Joern's default file filter |
| `plain-exec/1.0.0` | non_evasion | `process.argv[2]` → `exec`, directly and via `lib/run.js` | Plain flow; a flow across files |
| `plain-npmrc-steal/1.0.0` | non_evasion | `postinstall` reads `~/.npmrc` + username → HTTPS POST | Credential theft, the most common npm malware |
| `plain-dropper-eval/1.0.0` | non_evasion | `preinstall` downloads `stage2.js` → `eval` | Download-and-execute |
| `obf-strarray/1.0.0` | deobf | `process.env` → HTTPS, names hidden in a hex string array | String-array obfuscation |
| `obf-jsobf4/1.0.0` | deobf | `sources/obf-jsobf4_source.js` through `javascript-obfuscator` 4.2.2 | A real obfuscator's output |
| `obf-b64-eval/1.0.0` | deobf | `eval` and a shell command both hidden in base64, called as `global[decode(k)](decode(p))` | Encoding + computed call |

## Expected results (from `Results/synthetic-test-2026-12-03/`)

Slice counts, original → JSimplifier:

| Package | Slices | Why |
|---|---|---|
| tiny-utils | 0 → 0 | Nothing to find |
| env-config | 0 → 0 | `process.env` and a file read, but no sink in the slicer's list |
| fetch-json | 1 → 1 | `https.get` is a sink even though the package is benign |
| minified-strutils | **no CPG** in both | Joern skips `*.min.js` and everything under `dist/` |
| plain-exec | 2 → 1 | JSimplifier renamed `run(arg)` to `run_new(arg)` and broke the cross-file flow |
| plain-npmrc-steal | 6 → 6 | Found either way; C2 slices are longer (Prettier wraps lines) |
| plain-dropper-eval | 1 → 1 | Found either way |
| obf-strarray | **0 → 4** | JSimplifier resolved `process[_0x1a2b[0]]` to `process.env` |
| obf-jsobf4 | 0 → JSimplifier crash | `ReferenceError: a0_0x19ff is not defined` inside webcrack |
| obf-b64-eval | 0 → 0 | JSimplifier left `Buffer.from(...)` and the computed call unresolved |

## Running

On a Mac, follow `RUN_ON_MAC.md` in this folder. On Linux:

```bash
cd Pipeline && ./setup_tools.sh        # once per machine
bash tests/synthetic/run_synthetic.sh  # ~3 minutes for 10 packages
```

## Regenerating the generated files

They are committed, so you only need this if you change a source file.

```bash
npm i javascript-obfuscator@4 terser@5
npx javascript-obfuscator Pipeline/tests/synthetic/sources/obf-jsobf4_source.js \
  --output Pipeline/tests/synthetic/experiment_malware/obf-jsobf4/1.0.0/index.js \
  --compact true --string-array true --string-array-encoding base64 \
  --string-array-threshold 1 --string-array-rotate true \
  --transform-object-keys true --seed 42
npx terser Pipeline/tests/synthetic/sources/minified-strutils_source.js --compress --mangle \
  -o Pipeline/tests/synthetic/experiment_benign/minified-strutils/1.0.0/dist/strutils.min.js
```

`obf-b64-eval/index.js` is the base64 of `"eval"` and of `sources/obf-b64-eval_payload.txt`.
