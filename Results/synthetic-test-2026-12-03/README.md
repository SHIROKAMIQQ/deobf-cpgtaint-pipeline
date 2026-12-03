# Synthetic test run — 3 Dec 2026 (10 packages)

Pipeline run on the 10 packages in `Pipeline/tests/synthetic/` (4 benign, 3 malicious
without evasion, 3 malicious with obfuscation). These are hand-written test packages,
not the real dataset: the run shows the pipeline works and which failures to expect.
It is **not** a result to generalise from.

## Setup

- Machine: Linux x86_64 cloud workspace (not the droplet); Node 22, Java 21
- JSimplifier `eaa72ae`, `--model none`, file timeout 300 s
- Nguyen et al. slicer `d54bf07`, Joern v4.0.436, astgen v3.35.0, timeout 180 s, heap 3 GB
- LOC = non-blank lines; tokens = the pipeline's lexical tokenizer; JSimplifier's
  `/* Called:... */` annotations removed before counting
- Paths in the logs are relative to the repo root

## Results

| Package | Group | Cond. | Input LOC / tokens | CPG files / methods / calls | Slices | LOC per slice | Total LOC / tokens | Slice-token ratio |
|---|---|---|---|---|---|---|---|---|
| tiny-utils | benign | orig | 1 / 16 | 1 / 5 / 4 | 0 | – | 0 / 0 | 0 |
| | | jsimp | 5 / 22 | 1 / 5 / 4 | 0 | – | 0 / 0 | 0 |
| env-config | benign | orig | 12 / 102 | 1 / 8 / 28 | 0 | – | 0 / 0 | 0 |
| | | jsimp | 14 / 114 | 1 / 8 / 31 | 0 | – | 0 / 0 | 0 |
| fetch-json | benign | orig | 14 / 105 | 1 / 9 / 18 | 1 | 11 | 11 / 82 | 0.78 |
| | | jsimp | 21 / 109 | 1 / 9 / 19 | 1 | 16 | 16 / 84 | 0.77 |
| minified-strutils | benign | orig | 1 / 143 | **0** / 0 / 0 | 0 | – | 0 / 0 | 0 |
| | | jsimp | 24 / 157 | **0** / 0 / 0 | 0 | – | 0 / 0 | 0 |
| plain-exec | non_evasion | orig | 9 / 81 | 2 / 7 / 20 | 2 | 4, 5 | 9 / 76 | 0.94 |
| | | jsimp | 17 / 99 | 2 / 7 / 22 | 1 | 2 | 2 / 15 | 0.15 |
| plain-npmrc-steal | non_evasion | orig | 9 / 114 | 1 / 4 / 37 | 6 | 1, 2, 3, 3, 2, 2 | 13 / 241 | 2.11 |
| | | jsimp | 17 / 116 | 1 / 4 / 37 | 6 | 5, 9, 7, 7, 6, 6 | 40 / 261 | 2.25 |
| plain-dropper-eval | non_evasion | orig | 8 / 63 | 1 / 8 / 11 | 1 | 7 | 7 / 54 | 0.86 |
| | | jsimp | 14 / 67 | 1 / 8 / 12 | 1 | 12 | 12 / 56 | 0.84 |
| obf-strarray | deobf | orig | 3 / 85 | 1 / 5 / 35 | 0 | – | 0 / 0 | 0 |
| | | jsimp | 9 / 53 | 1 / 4 / 16 | **4** | 4, 5, 2, 1 | 12 / 68 | 1.28 |
| obf-jsobf4 | deobf | orig | 1 / 672 | 1 / 28 / 227 | 0 | – | 0 / 0 | 0 |
| | | jsimp | JSimplifier crashed → not sliced | | | | | |
| obf-b64-eval | deobf | orig | 3 / 64 | 1 / 8 / 14 | 0 | – | 0 / 0 | 0 |
| | | jsimp | 10 / 63 | 1 / 8 / 14 | 0 | – | 0 / 0 | 0 |

**Summary (n = 10):** CPG success 0.90 → 0.80; non-empty slice success 0.40 → 0.50;
both / only JSimplifier / only original / neither = 4 / 1 / 0 / 5; McNemar p = 1.0
for both tests (one discordant pair each).

| Subset | n | CPG orig → jsimp | Non-empty slice orig → jsimp | both / onlyJ / onlyO / neither |
|---|---|---|---|---|
| benign | 4 | 0.75 → 0.75 | 0.25 → 0.25 | 1 / 0 / 0 / 3 |
| non_evasion | 3 | 1.00 → 1.00 | 1.00 → 1.00 | 3 / 0 / 0 / 0 |
| deobf | 3 | 1.00 → 0.67 | 0.00 → 0.33 | 0 / 1 / 0 / 2 |

Slice-token ratio = total slice tokens ÷ the condition's own input tokens. It can go
above 1 because slices overlap (e.g. `plain-npmrc-steal`: 13 slice lines, 4 distinct).
`packages_detail.csv` also has `unique_slice_lines` and `slice_line_redundancy`.

## Observations

1. **Deobfuscation helped once:** `obf-strarray` 0 → 4 slices, because JSimplifier
   resolved `process[_0x1a2b[0]]` to `process.env`.
2. **Deobfuscation hurt once:** `plain-exec` 2 → 1. JSimplifier renamed the call
   `run(arg)` to `run_new(arg)` without renaming its target in `lib/run.js`.
3. **JSimplifier crashed** on `javascript-obfuscator` 4.x output (`obf-jsobf4`), and
   left base64 + computed-call obfuscation unresolved (`obf-b64-eval`).
4. **Joern ignores `*.min.js` files and the `dist/` folder by default**
   (`minified-strutils`: 0 CPG files in both conditions). Checked with the same file
   at four paths: only `strutils.js` at the package root was parsed. Many real npm
   packages ship only `dist/` or minified code, so this lowers CPG success in both
   conditions and needs a decision before the real run.
5. **Benign code gets slices too** (`fetch-json`: 1 slice for a plain `https.get`), so a
   non-empty slice does not mean malicious.
6. **C2 slices are longer** for the same flow (`plain-npmrc-steal`: 13 → 40 LOC) because
   JSimplifier reformats with Babel + Prettier. Compare tokens rather than LOC.

## Files

| File | Contents |
|---|---|
| `summary.csv` | Success rates, outcome counts, McNemar p-values, per subset |
| `results_paired.csv` | One row per package, both conditions side by side |
| `results_long.csv` | One row per package × condition |
| `packages_detail.csv` | Per package × condition: input size, CPG stats, timings, slice LOC/token stats, ratios |
| `slices_detail.csv` | One row per slice with its LOC, tokens and text |
| `slices/<condition>/<package>/` | Slice files and the slicer's `status.json` |
| `deobfuscated/` | JSimplifier's output for each package |
| `deobf_logs/` | Per-file JSimplifier status and error output |
| `*_config.json` | Settings each stage ran with |
