# M5.6 WAMM study qualification

[Prism #173](https://github.com/alisameh05/Prism/issues/173) · [Machine-readable handoff](../ML/evidence/m5/qualification.json) · [M5 companion notebook](../ML/notebooks/m5/01_controlled_studies.ipynb)

All four WAMM studies qualified on the demo laptop. All 17 variants completed in the original run and in a verified replay within the 30-minute and 4-GiB limits per fit. The frozen test cohort is reserved for M6.

## Verified inputs

The published [M3 milestone evidence](PHASE_M3_QUALIFICATION.md) and the two retained local WAMM runs have SHA-256 `7313ad84da6da96c115b5311bf9e0ddf5da84f32451288adedfa688096fba5ae`. The report records all three binary model fits and a passing Logistic Regression gradient check. Its WAMM source identity, original class order, label map and frozen validation split matched the M5 snapshot. M3 fitted its own pilot preprocessor. M5 used the preprocessor fitted on the [M2 qualified selection](PHASE_M2_QUALIFICATION.md).

| Cohort | Rows | Whole groups | Classes |
| --- | ---: | ---: | ---: |
| Selected training | 493,265 | 143,034 | 9 |
| Frozen validation | 105,700 | 84,598 | 9 |

`prepare-experiment-inputs` reran the selected-subset verification against the original M1 handoff, M2 split, pilot and budget evidence. Snapshot `aa60c4223f7bdce708257c7d6fec70b3ee98b7a6c90f558c578b41ff44c70a53` binds the selected candidate, group membership, fitted preprocessor, 36-feature order, class order and both arrays by digest. The two array digests match the earlier WAMM study snapshot. The manifest records the selected artifact ID and canonical budget-log digest. The validation split ID is `eb895178840cb2ee57f8b28860c2f9950cbd5b291fc725bc2dfab483361627ea`. The verified membership preserves the held-out split for M6. The experiment snapshot supplied features and targets only for training and validation.

## Measurement and replay

All measurements used Prism revision `2db6003c3db8a6a444777623ec61a0511dfc8a01` on the Lenovo LOQ 15IRH8 with an Intel Core i7-13620H, 16 logical CPUs, Windows 11 build `26300.10075`, Python 3.13.7, NumPy 2.4.4 and Matplotlib 3.11.2. The runs used one OpenBLAS thread and fit one variant per fresh worker, sequentially. Fit wall time uses `perf_counter` and includes epoch loss evaluation and checkpoints for Logistic Regression and ANN. The tree fit time measures training. Peak memory is Windows `PeakWorkingSetSize` for the worker, including input loading and scoring. The per-fit limits are 1,800 seconds and 4 GiB.

| Study | Fits across original and qualified replay | Longest fit (s) | Highest worker peak (bytes) |
| --- | ---: | ---: | ---: |
| ANN optimizers | 4 | 29.32 | 493,514,752 |
| Weight-only L2 | 8 | 29.84 | 493,600,768 |
| ANN hidden width | 4 | 30.62 | 493,703,168 |
| Decision Tree complexity | 18 | 17.56 | 445,005,824 |

From `ML/`, use the prepared [M1 and M2 local inputs](PHASE_M2_QUALIFICATION.md#reproduce-and-resume) and a fresh output directory. In a separate checkout, point `$prismData` and `$prismPython` at the machine-local ML directory that holds those inputs and its project interpreter.

```powershell
$prismData = (Get-Location).Path
$prismPython = '../.venv/Scripts/python.exe'
$env:PYTHONPATH = '..'
$env:OPENBLAS_NUM_THREADS = '1'
$prismRun = Join-Path $prismData 'runs/m5-qualification-reproduction'
$prismInputs = Join-Path $prismRun 'inputs'

$receipt = & $prismPython -m prism_ml prepare-experiment-inputs `
    --handoff-dir "$prismData/data/processed/m1-88-a" `
    --split-dir "$prismData/runs/m2-115-split-a" `
    --pilot-dir "$prismData/runs/m2-115-pilot-final" `
    --budget-dir "$prismData/runs/m2-118-qualified-01" --output-dir $prismInputs
if ($LASTEXITCODE) { throw 'Experiment input verification failed.' }
$inputId = ($receipt -split ' ')[-1]
$common = @('--inputs-dir', $prismInputs, '--inputs-id', $inputId)

& $prismPython -m prism_ml experiment ann-optimizers @common --loss-target 1.0 `
    --output-dir "$prismRun/original/ann-optimizers"
& $prismPython -m prism_ml experiment l2-regularization @common --positive-l2 1.0 --lr-epochs 100 --ann-epochs 30 `
    --output-dir "$prismRun/original/l2-regularization"
& $prismPython -m prism_ml experiment ann-widths @common --hidden-widths 16 32 --epochs 30 --batch-size 256 `
    --output-dir "$prismRun/original/ann-widths"
& $prismPython -m prism_ml experiment tree-complexity @common --max-depths 4 8 12 16 20 --min-samples-splits 10 25 50 100 `
    --output-dir "$prismRun/original/tree-complexity"
```

For each `experiment.json` produced by these commands, replay its recorded `command` from its recorded `working_directory`, changing the `--output-dir` value to a fresh directory. Compare configuration, input and model identities, epoch numbers, convergence markers, tree counts and confusion matrices exactly. For finite measurement values used in the comparisons, allow `1e-12 + 1e-10 × abs(original)` absolute difference. Fit times and peak working sets vary and must satisfy the resource limits in each run.

The initial L2 replay completed all four fits within both limits, then the CLI returned `publication_failed` while publishing its final report. Its incomplete report and checkpoints remain under `replay/l2-regularization`. The fresh retry at `replay-retry/l2-regularization` published a complete report and passed replay verification. The handoff records the resource outcomes of the incomplete attempt as well as the successful runs.

## Observed results

### ANN optimizers

At the shared learning rate of 0.001, Adam reached the validation-loss target of 1.0 at epoch 1 and gradient descent reached it at epoch 3. At epoch 30, Adam had validation loss 0.169896 and validation macro F1 0.563146. Gradient descent had validation loss 0.429607 and validation macro F1 0.371482. Both fits started from the same weights and used the same batch order.

### Weight-only L2

Increasing λ from 0 to 1 narrowed the Logistic Regression validation-minus-training loss gap by 0.00000602 nats at epoch 100. Its validation macro F1 was 0.296343 for both fits. For ANN at epoch 30, the gap widened by 0.00225849 nats while validation macro F1 rose from 0.563146 to 0.571927. Each gap uses the same weight penalty on both losses, so the penalty cancels. These observations apply to the tested penalty and cohort.

### ANN hidden width

At widths 16 and 32, validation loss fell from 0.425384 and 0.384920 at epoch 1 to 0.212140 and 0.142578 at epoch 30, respectively. Both showed small late increases from their best validation loss. Width 16 reached 0.209200 at epoch 23 and width 32 reached 0.139945 at epoch 29. With the same 30-epoch budget, width 32 finished at validation macro F1 0.575185 versus 0.505307 for width 16.

### Decision Tree depth and complexity

At minimum split size 10, raising the depth limit from 4 to 20 grew the tree from 31 to 2,509 nodes and increased validation macro F1 from 0.310073 to 0.785686. From depth 8 to 12, 830 more nodes gained 0.191629 validation macro F1. From depth 12 to 16, 914 more nodes gained 0.052565. At fixed depth 8, raising minimum split size from 10 to 25 removed 10 nodes with a 0.000631 decline in validation macro F1. Raising it to 100 reduced the tree to 241 nodes and the validation score to 0.486229. At depth 20, training macro F1 was 0.820462 and validation macro F1 was 0.785686.

## Figure trace

The validation series use the 105,700 frozen validation rows. The training series use the 493,265 selected training rows. Read each data path in the `experiment.json` beside its SVG. For example, the Adam validation curve ends at the epoch 30 loss in its `epochs` array.

| Study and figure | Numeric inputs in the report | Example (rounded) |
| --- | --- | --- |
| ANN optimizers, `loss.svg` | `variants.adam.epochs[29].validation_loss` | Epoch 30, 0.169896 nats |
| Logistic Regression L2, `logistic_regression-loss.svg` | `variants.logistic_regression-positive.epochs[99].validation_loss` | Epoch 100, 1.167570 nats |
| ANN L2, `ann-loss.svg` | `variants.ann-positive.epochs[29].validation_loss` | Epoch 30, 0.173569 nats |
| ANN hidden width, `loss.svg` | `variants.width-32.epochs[29].validation_loss` | Epoch 30, 0.142578 nats |
| Decision Tree complexity, `complexity.svg` | `variants.depth-20.structure.node_count` and `variants.depth-20.validation.macro_f1` | 2,509 nodes, 0.785686 macro F1 |

Replay verification matched settings, dataset and model identities, epoch numbers, convergence markers, tree counts and confusion counts exactly. Losses and macro F1 matched within the documented tolerance. The audit independently recomputed macro F1 from the confusion matrices, reconciled the L2 gaps and optimizer target epochs, and traced 778 plotted values per run across the five SVGs to the numeric reports.

## Evidence handoff

The original and replay run directories are local under `ML/runs/m5-173-wamm`. Run report, figure and benchmark file paths in the [handoff JSON](../ML/evidence/m5/qualification.json) are relative to that directory. Each report retains the exact command and working directory, protocol, effective settings and numerical results. Its `variants` reference individual checkpoint files, and its plot fields resolve to the SVG files in the same study directory. The handoff records the SHA-256 of every study report and figure in both runs. The group membership, label map and fitted preprocessor referenced in `inputs` come from `ML/runs/m2-118-qualified-01/selected`. Raw WAMM requests and feature arrays stay on the demo laptop.

M6 can use the fixed validation cohort and per-variant fingerprints to support configuration selection. The audit validated five representative `experiments` and nine `files` entries against the [Benchmark v1 contract](schemas/benchmark-artifact-v1.schema.json) and resolved every referenced local file. The example `model_version` is the compared fit's parameter fingerprint. A release can present it as current evidence only when its installed model revision and cohort match. Release assembly and installation belong to M7.
