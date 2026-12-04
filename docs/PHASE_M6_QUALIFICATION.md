# M6.6 WAMM benchmark qualification

[Prism #187](https://github.com/alisameh05/Prism/issues/187) · [WAMM evidence index](../ML/evidence/m6/qualification.json) · [M6 teaching notebook](../ML/notebooks/m6/01_selection_and_benchmarking.ipynb)

The three-model WAMM benchmark qualified on the demo laptop on December 4, 2026. Independent verification passed for both the shared test membership (AC-12) and the classification and computational results (AC-13).

## Dataset and selection boundary

The WAMM archive, split allocation at seed `114`, and measured M2 training subset are identified in the [M2 qualification](PHASE_M2_QUALIFICATION.md). M6 uses the entire qualified training partition and the same fitted preprocessor, 36-feature order and nine-class label order across all six candidate fits. The evidence index records the archive, split, budget, selected subset, array and preprocessing digests.

| Partition | Rows | Whole groups | Classes |
| --- | ---: | ---: | ---: |
| Selected training | 493,265 | 143,034 | 9 |
| Frozen validation | 105,700 | 84,598 | 9 |
| Frozen test | 105,700 | 84,597 | 9 |

Input preparation reconciles the original split against the pinned M1 handoff and exports only training and validation arrays. Selection runs as a separate command with those arrays and the M2 membership metadata. It receives no M1 handoff path. The command publishes `freeze.json` with each selected parameter revision, archive digest and evaluation protocol. Held-out scoring receives that file and its digest before it loads the test cohort.

## Candidate selection

All six fits were eligible under the M2 limits of 1,800 seconds and 4 GiB per worker. The plan used seed `116`. Each comparison changed one setting relative to its family baseline. The two Logistic Regression candidates tied at stored precision, so the first in the declared plan won. Each other family had a single leader. The freeze SHA-256 is `a912f000d26f883afc9eb0dac6076d615757d94d4550c03d8d4eb8344dc1014f`.

| Model | Compared setting | Validation macro F1 | Fit (s) | Peak RAM (bytes) | Selected |
| --- | --- | ---: | ---: | ---: | --- |
| Logistic Regression | L2 λ = 0.01 | 0.296343 | 53.02 | 347,873,280 | Yes |
| Logistic Regression | L2 λ = 1 | 0.296343 | 24.38 | 347,533,312 | |
| Decision Tree | Depth 8 | 0.503031 | 11.89 | 347,602,944 | |
| Decision Tree | Depth 12 | 0.694660 | 15.15 | 347,783,168 | Yes |
| ANN | 32 hidden units | 0.575185 | 34.55 | 462,491,648 | Yes |
| ANN | 16 hidden units | 0.505307 | 104.51 | 399,462,400 | |

The demo laptop was a Lenovo LOQ 15IRH8 (82XV) with a Core i7-13620H, 16 logical CPUs and 16 GiB installed RAM. The run used Prism `7dcc507d2b4a688607086407d68a6a72f1625222`, Windows 11 build 26300, Python 3.13.7 and NumPy 2.4.4. Each M4 fit ran in a fresh process with one OpenBLAS thread. `perf_counter` measured the trainer call. Windows `PeakWorkingSetSize` measured the worker peak through fit return, including input loading. The exact winning fit records and archive sizes carry through to the final comparison.

## Validation recommendation

Decision Tree is the recommendation at full-precision validation macro F1 `0.6946599872975575`. All winners used the same 105,700 validation references, class order and averaging protocol. Latency is the mean on the shared timed validation cohort. The benchmark API accepted the export with the matching trained models and returned the same recommendation.

| Model | Macro F1 | Attack FPR | Attack recall | Mean latency (ms/request) |
| --- | ---: | ---: | ---: | ---: |
| Logistic Regression | 0.296343 | 0.410229 | 0.960882 | 0.4044 |
| Decision Tree | 0.694660 | 0.026842 | 0.991728 | 0.3417 |
| ANN | 0.575185 | 0.040134 | 0.985729 | 0.4829 |

## Held-out results

The ledger records 317,100 predictions across the three frozen winners, one prediction per model for each of the 105,700 members of test split `4aaaae1aa97d20fb3d38e2fff00326725b8a3fd790bd29887d421c6dffb00e99`. Each entry binds an opaque member ID, reference class and predicted class to the model revision and test split. Ledger SHA-256 is `b6a861ef04aaa7138a7aa355bdf66da88aeeb7592912cbc2a02d72d25739ae35`.

| Model | Accuracy | Macro precision | Macro recall | Macro F1 | Weighted F1 | Attack FPR | Attack FNR | Attack recall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Logistic Regression | 0.660265 | 0.369410 | 0.308392 | 0.294340 | 0.681757 | 0.406082 | 0.039908 | 0.960092 |
| Decision Tree | 0.965222 | 0.789243 | 0.659112 | 0.681774 | 0.963095 | 0.026193 | 0.008619 | 0.991381 |
| ANN | 0.950085 | 0.668800 | 0.547308 | 0.566114 | 0.947479 | 0.039121 | 0.016639 | 0.983361 |

The [Benchmark v1 export](../ML/evidence/m6/benchmark.json) retains full-precision classification results, per-class support and scores, and confusion counts and shares with actual classes on rows and predicted classes on columns. Macro averages give each of the nine classes equal weight. Weighted F1 weights by reference support. Attack FPR uses normal references as its denominator. Attack FNR and recall use malicious references. The stored receipt also records grouped attack recall recomputed from the ledger.

## Computational measurements

Each model timed the same 256 raw requests per split, in the order of SHA-256 of each M1 row ID. Validation and test single-request timings use batch size one. Test throughput uses batches of up to 64 requests. Each model completed two warm-up passes and five measured passes per timing cohort and mode, yielding 1,280 measured request timings for each latency distribution. The inference worker pinned OpenBLAS, OMP, MKL and BLIS to one thread. `perf_counter_ns` timed fitted preprocessing and prediction. Input loading, batch assembly, HTTP and storage were outside the measured intervals. The aggregation excludes warm-ups, uses linear interpolation for p95, and divides total measured batch requests by elapsed batch seconds for throughput.

| Model | Fit (s) | Peak RAM (bytes) | Model (bytes) | Test mean (ms) | Test median (ms) | Test p95 (ms) | Test batch requests/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Logistic Regression | 53.02 | 347,873,280 | 3,172 | 0.4228 | 0.1768 | 1.9451 | 2,748.01 |
| Decision Tree | 15.15 | 347,783,168 | 117,044 | 0.4455 | 0.1859 | 2.1057 | 1,829.24 |
| ANN | 34.55 | 462,491,648 | 12,898 | 0.5019 | 0.1933 | 2.3695 | 2,472.01 |

## Verification and handoff

The verified handoff for bundle `prism-wamm-v1` is `ML/runs/m6-187-wamm-qualified/verified/`. `verification.json` reports `verified` and has SHA-256 `6e6c53d5d9d28e11d65991f851c762092fc62a2556f26b41cfa342231b67b6ed`. The verifier reconciled each model's ledger entries against the frozen references, recomputed the classification results and inference timing aggregates, and matched the archive sizes and training costs to the exact frozen winners. The evidence index pins all 17 files published with the receipt.

| Local evidence under `verified/` | Contents |
| --- | --- |
| `selection/freeze.json`, `selection/selection.json` | Frozen winner identities, all six candidate outcomes, exact ties and evaluation protocols |
| `selection/candidates/`, `shared/` | Winning fit journals and model archives, fitted preprocessor and label map |
| `held-out/predictions.jsonl`, `held-out/scoring.json`, `held-out/held_out.json` | Common test ledger, its provenance and the full classified results |
| `costs/winner_costs.json`, `costs/validation.json`, `costs/computational.json` | Ordered cohort IDs, raw nanoseconds and request counts, exact fit bindings and aggregate results |
| `benchmark.json`, `verification.json` | Benchmark v1, bundle and split identities, digests, verifier status and replay commands |

M7 can use the model paths, versions and SHA-256 values under `models` in the receipt, the files in `shared/`, and `benchmark.json`. The run root also retains the verified input snapshot, all six fit journals and archives, and the original pre-verification exports. Both notebook modes ran from clean kernels. The WAMM execution replayed verification against the pinned receipt. The executed copies are `m6-wamm.ipynb` and `m6-fixture.ipynb` in the run root. Keep the full run and WAMM source data local. [Notebook instructions](../ML/notebooks/README.md#m6-selection-and-benchmarking)

## Replay the benchmark

Use the verified [M1 handoff and M2 split, pilot and budget run](PHASE_M2_QUALIFICATION.md#reproduce-and-resume). Run from `ML/` at the recorded Prism revision on the demo laptop. Set `$prismData` to the absolute path of the `ML` directory that holds those inputs and `$prismPython` to the matching project interpreter when using a separate checkout. Choose a fresh `$run` path.

Reproducing the recorded M6 input ID requires the retained `m2-118-qualified-01` directory, including the original budget log, attempts and selected files. The input ID incorporates the canonical budget-log digest. Remeasuring M2 creates a new evidence identity even when training membership matches.

```powershell
$ErrorActionPreference = 'Stop'
$prismData = (Get-Location).Path
$prismPython = '../.venv/Scripts/python.exe'
$env:PYTHONPATH = (Resolve-Path ..).Path
$env:OPENBLAS_NUM_THREADS = '1'
$run = Join-Path $prismData 'runs/m6-qualification-replay'
$handoff = Join-Path $prismData 'data/processed/m1-88-a'
$split = Join-Path $prismData 'runs/m2-115-split-a'
$pilot = Join-Path $prismData 'runs/m2-115-pilot-final'
$budget = Join-Path $prismData 'runs/m2-118-qualified-01'
$inputs = Join-Path $run 'inputs'
$selection = Join-Path $run 'selection'
$heldOut = Join-Path $run 'held-out'
$costs = Join-Path $run 'costs'
$verified = Join-Path $run 'verified'

$receipt = & $prismPython -m prism_ml prepare-experiment-inputs `
    --handoff-dir $handoff --split-dir $split --pilot-dir $pilot --budget-dir $budget --output-dir $inputs
if ($LASTEXITCODE) { throw 'Experiment input verification failed.' }
$inputsId = ($receipt -split ' ')[-1]
$qualifiedInputsId = 'aa60c4223f7bdce708257c7d6fec70b3ee98b7a6c90f558c578b41ff44c70a53'
if ($inputsId -cne $qualifiedInputsId) { throw 'The WAMM snapshot identity changed.' }

& $prismPython -m prism_ml select-validation-winners --inputs-dir $inputs --inputs-id $inputsId `
    --split-dir $split --selected-dir "$budget/selected" --output-dir $selection
if ($LASTEXITCODE) { throw 'Validation selection failed.' }
$freezeId = (Get-FileHash -Algorithm SHA256 -LiteralPath "$selection/freeze.json").Hash.ToLowerInvariant()

$frozen = @('--freeze-dir', $selection, '--freeze-id', $freezeId, '--handoff-dir', $handoff, `
    '--split-dir', $split, '--selected-dir', "$budget/selected")
& $prismPython -m prism_ml score-held-out @frozen --output-dir $heldOut
if ($LASTEXITCODE) { throw 'Held-out scoring failed.' }
$scoringId = (Get-FileHash -Algorithm SHA256 -LiteralPath "$heldOut/scoring.json").Hash.ToLowerInvariant()

& $prismPython -m prism_ml measure-winner-costs @frozen --output-dir $costs
if ($LASTEXITCODE) { throw 'Winner cost measurement failed.' }

& $prismPython -m prism_ml verify-m6-benchmark @frozen --held-out-dir $heldOut --scoring-id $scoringId `
    --costs-dir $costs --bundle-id prism-wamm-v1 --output-dir $verified
if ($LASTEXITCODE) { throw 'Independent verification failed.' }
Get-FileHash -Algorithm SHA256 -LiteralPath "$verified/verification.json"
```

A full rerun fits and times the models again. Compare candidate settings, full-precision validation scores, winner identities, ledger and held-out metrics with the recorded run. Fresh fit and inference timings and associated receipt digests can vary. To check the original evidence without fitting or timing, run the `replay.verify` command in the retained `verification.json` from its recorded `working_directory`, with a fresh `--output-dir`. Replace the paths with their restored locations if you moved the evidence. The replay checks the retained `benchmark.json` before rounding.
