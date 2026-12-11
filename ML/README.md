# Prism ML workspace

The CLI owns offline preparation, tests, local artifacts, and the M2 completion signal. Every ML phase (M1–M7) pairs tested Python modules with at least one runnable companion notebook. The [JupyterLab notebooks](notebooks/README.md) teach the workflow using the same functions on inert fixtures and visualize aggregate reports from local runs.

## Set up and run M1

From the repository root, create or reuse the project environment and install the shared package with its test dependencies. An existing environment created by uv can use `uv pip install -e '.[test]'`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[test]'
Set-Location .\ML
..\.venv\Scripts\python.exe -m unittest discover -s tests
..\.venv\Scripts\python.exe -m prism_ml prepare --archive .\Dataset\DS_Augmented_v2.db.xz --output-dir .\data\processed\m1-run-01
```

`--archive` is the existing local compressed SQLite archive. Obtain the pinned archive separately before running the offline command. `--output-dir` is a fresh path for the result. Allow several GiB of free space for staging and earlier runs. Keep the archive in `ML/Dataset/`, prepared outputs in `ML/data/`, and training runs in `ML/runs/`. Git ignores these directories. Share aggregate evidence and inert examples.

## Preparation evidence

The #54 cleaning baseline recorded 704,665 input and retained rows. Its five artifacts describe cleaning, and its partial-request count came from the permissive feature parser. The grouped workflow counts exact-only fallbacks and publishes a completion manifest after verifying the group gate.

| File | What to inspect |
| --- | --- |
| `dataset_receipt.json` | Pinned revision, expected and observed Git blob, compressed-file SHA-256, SQLite table and mapping, observed original label counts, publisher counts and observed-minus-published deltas. Use SQLite counts for training. |
| `data_profile.json` | Source and retained class counts and shares, retained character lengths and bounded histograms, recognized methods including the `UNKNOWN` bucket when present, and `partial_requests` from the exact-only grouping decision. |
| `cleaning_report.json` | Reconciled totals and primary rejection reasons, vocabulary status, group sizes and repeats, label conflicts and their disposition, and group counts per class. |
| `labels.json` | Ordered `core.contracts.LabelMap`, with `normal` at index 0 and separate classes for the two command injection categories. |
| `cleaned_rows.jsonl` | Local rows with stable IDs, original request text and labels, and class IDs. |
| `grouped_rows.jsonl` | The same rows in source order, with a stable group ID on each occurrence. |
| `handoff.json` | Complete status, source identity, grouping rule version, and SHA-256 digests of the six required files. |

### Structural grouping boundary

`wamm_http_v1` accepts an ASCII token method, an origin-form target beginning with `/` or the `OPTIONS *` form, and an explicit version of `HTTP/1.0`, `HTTP/1.1`, `HTTP/2`, `HTTP/2.0`, `HTTP/3`, or `HTTP/3.0`. A reliable head may end at EOF, including a request line on its own or a final line ending. The first CRLF-CRLF or LF-LF separator starts a verbatim body. Headers must be separate token-name and value pairs. Bare carriage returns, folded headers, malformed lines, absolute-form or authority-form targets, fragments, and unsupported versions take the exact-only path.

For the grouping copy, normalize head line endings, method and header-name case, whitespace between request-line fields, and outer spaces and tabs around header values. Preserve target path, version, header order, repeated headers, meaningful values, and body. Split the raw query at `&` and each field at its first `=`. Preserve delimiters, field order, and encoding. Only a whole ASCII digits-only value or a whole canonical-shaped hyphenated UUID becomes a typed marker. Identical text always shares a group, including conflicting labels. Each row keeps its own original label.

## Verify and recover

Use `prism_ml.data_prep.handoff.verify_handoff` from `ML/` to validate completion, provenance, required file digests, and group counts. At least three distinct groups per class are necessary for three partitions. The split command verifies the whole-group assignment and class coverage separately.

```powershell
..\.venv\Scripts\python.exe -c "from pathlib import Path; from prism_ml.data_prep.handoff import verify_handoff; print(verify_handoff(Path('data/processed/m1-run-01')).groups_per_class)"
```

An inert manifest excerpt shows where the reader finds the source identity and the grouped-file digest. The published manifest lists all six required artifacts.

```json
{
  "handoff_version": 1,
  "status": "complete",
  "source_identity": {
    "wamm_revision": "lesson-fixture",
    "expected_git_blob": "1111111111111111111111111111111111111111",
    "observed_git_blob": "1111111111111111111111111111111111111111",
    "archive_sha256": "2222222222222222222222222222222222222222222222222222222222222222"
  },
  "grouping_rule_version": "wamm_http_v1",
  "artifacts": {
    "grouped_rows.jsonl": {
      "path": "grouped_rows.jsonl",
      "sha256": "3333333333333333333333333333333333333333333333333333333333333333"
    }
  }
}
```

The CLI stages files beside the destination and publishes them together once verified. On failure it returns a nonzero exit code and writes a sanitized `failure_report.json` when the destination permits. Correct the reported cause and rerun into a fresh output directory. An earlier run remains available.

For example, a fixture with too few distinct groups for one class produces this failure summary.

```json
{"status": "failed", "stage": "handoff", "reason": "insufficient_groups", "minimum_groups_per_class": 3}
```

## Pinned-archive qualification

The two local runs `m1-88-a` and `m1-88-b` verified the pinned archive and agreed on the manifest and all six artifact digests. They retained 704,665 of 704,665 rows, and `cleaned_rows.jsonl` matched the #54 baseline byte for byte. The receipt records matching publisher and SQLite totals and the differences for individual labels. [Pinned publisher counts](https://github.com/CyShield-Security-R-D/WAMM-Dataset-Repository/blob/2783eab560c4355f5976a57fc2e97a2e6c5c79a1/README.md#3-ds-augmented-v2--recommended)

The verified handoff contains 312,229 groups, 392,409 exact repeats beyond the first occurrence, 3 groups with multiple distinct exact digests, and 11,817 exact-only rows. There are 99 mixed-class groups and 99 exact-text keys with conflicting original labels. The largest group has 1,840 rows. All nine classes passed the group gate, with a minimum of 751 groups in any class.

| Local Windows measurement | `m1-88-a` | `m1-88-b` |
| --- | ---: | ---: |
| Stage and verify archive | 0.08 s | 0.04 s |
| Extract SQLite | 35.28 s | 37.73 s |
| Scan and clean | 125.60 s | 70.56 s |
| Group rows | 140.22 s | 145.09 s |
| Write reports and compute handoff digests | 3.31 s | 2.05 s |
| Total wall time | 304.72 s | 255.52 s |
| Peak process working set | 229 MiB | 232 MiB |
| Peak staging files by logical size | 2.80 GiB | 2.80 GiB |

The staging measurement includes the temporary archive, SQLite file, and both JSONL files. Earlier runs occupy additional disk space. Measurement records are in the ignored `ML/runs/` directory.

See the [implementation guide](../docs/IMPLEMENTATION_GUIDE.md#5-track-a--model-training--mathematical-experiment-phases) for M2 split and preprocessing, M3–M5 from-scratch models and mathematics experiments, M6 validation selection and common frozen-test evaluation, and M7 bundle export and runtime parity.

## Freeze and verify the M2 split

From `ML/`, give `split` a complete M1 handoff and a fresh directory under `runs/`.

```powershell
..\.venv\Scripts\python.exe -m prism_ml split --handoff-dir .\data\processed\m1-run-01 --output-dir .\runs\m2-split-01
..\.venv\Scripts\python.exe -m prism_ml verify-split --handoff-dir .\data\processed\m1-run-01 --split-dir .\runs\m2-split-01
```

The versioned allocator targets 70% train, 15% validation and 15% test by row count and accounts for each group's per-class counts. It uses seed `114` by default. To start a separate split run, use a fresh directory with the new handoff or `--seed` value. Repeating the same verified inputs and seed produces identical evidence. Whole groups may cause deviations from the targets. A split can publish only when all rows reconcile, the three group sets are pairwise disjoint, and every class appears in all three partitions.

`split_manifest.json` records the verified M1 input digests, source revision, rule versions, seed, IDs, row and group totals, proportions, and per-class counts. The manifest binds `group_membership.csv`, which lists each stable group ID and its partition in group ID order. The two files contain no request text. Later Python workflows can call `prism_ml.frozen_split.verify_split(split_dir, handoff_dir)` to check that the recorded rule and seed reproduce the frozen membership and join `partition_by_group` to the original `grouped_rows.jsonl`. Each M1 row keeps its `row_id`, `group_id`, and row-level `class_id`, including rows in mixed-class groups. Keep the M1 handoff in `data/` and the split under `runs/` for reuse.

The pinned handoff yields 493,265 train rows, 105,700 validation rows, and 105,700 test rows at the default seed, with all nine classes in each partition. If a split fails or is interrupted before publication, the CLI returns a nonzero exit code and earlier published splits stay available.

## Publish and verify the M2 training pilot

From `ML/`, reuse the verified M1 handoff and its frozen split.

```powershell
..\.venv\Scripts\python.exe -m prism_ml pilot --handoff-dir .\data\processed\m1-run-01 --split-dir .\runs\m2-split-01 --output-dir .\runs\m2-pilot-01
..\.venv\Scripts\python.exe -m prism_ml verify-pilot --handoff-dir .\data\processed\m1-run-01 --split-dir .\runs\m2-split-01 --pilot-dir .\runs\m2-pilot-01
```

The default target is 25,000 rows. The selection reserves small training groups for class coverage, then fills toward the target in stable group ID order. If there is a gap, it also tries prioritizing larger groups and using fewer rows per newly covered class. The best of those passes may still leave a gap or overshoot. To try a different size, supply `--target-rows` and a fresh `--output-dir` with the same handoff and split. All three partition IDs and memberships stay fixed. Repeating the same inputs and target produces identical evidence and artifacts in the same software environment.

| File | What to inspect |
| --- | --- |
| `candidate_groups.csv` | Selected training group IDs in sorted order and the full row count for each group. |
| `pilot_manifest.json` | Candidate and artifact IDs, fitted subset ID, frozen split IDs, target and actual counts, class distribution, any deviation, schemas, shared file digests, and `pending_qualification` budget status. |
| `preprocessor.json` | Bundle-v1 feature order and scaling fitted on the candidate's rows. |
| `labels.json` | Bundle-v1 label map from the M1 handoff, including `normal` at index zero. |

`prism_ml.training_pilot.verify_pilot(split_dir, handoff_dir, pilot_dir)` replays the candidate from the verified split and loads the digest-checked artifacts through the same shared-artifact reader as the B2 bundle loader. It checks the saved scaling statistics against a fresh fit on the selected rows using the shared numerical parity tolerances. Use the returned preprocessor's `transform` and `transform_one` methods for validation, test, and runtime inputs with the saved fitted state. The CLI publishes to a fresh path after verification, so a failed attempt leaves previous splits and pilots available. Keep the outputs under `ML/runs/` and share aggregate results and inert fixtures.

### Pinned WAMM pilot evidence

Two runs from the verified `m1-88-a` handoff and seed `114` produced byte-identical split and pilot files. All nine verified classes appeared in train, validation, test, and the pilot. Train/validation, train/test, and validation/test each shared zero groups. The pilot matched the target of 25,000 rows across 6,568 complete training groups. The B2 bundle loader accepted the shared files with feature schema v1 (36 features) and label schema v1 in the class order below. Laptop budget qualification is pending.

| Label index | Class ID | Pilot rows |
| ---: | --- | ---: |
| 0 | `normal` | 18,451 |
| 1 | `code_injection` | 35 |
| 2 | `command_injection` | 45 |
| 3 | `cross_site_scripting` | 15 |
| 4 | `os_command_injection` | 1,188 |
| 5 | `path_traversal` | 519 |
| 6 | `server_side_request_forgery` | 139 |
| 7 | `server_side_template_injection` | 14 |
| 8 | `sql_injection` | 4,594 |

| Identity or file | ID or SHA-256 |
| --- | --- |
| Frozen split run | `c61072987468b2e37dacfb799bb03c4374e97d892b8d0f761c2d55b72cdd8e0d` |
| Training split | `b5c963e646054ac8f759e4f59cb85a57706810c2cb87707482e17fb88332b8e2` |
| Candidate and fitted subset | `c4639a2192b013ba1ee6cb117ff8995cb710fb1a89cd869c25f4586d85f9462c` |
| Pilot artifacts | `9dba6353fa4bb4992cd63a7057cf110165a63b733a32333bce8927154ab84101` |
| `candidate_groups.csv` | `00159d18de801ede0c2e987449c1d7b05c7cae73db3610f850f41de217e95438` |
| `preprocessor.json` | `d429b9b0d524904399236da782a5a6b9b93c00305af9ad2b44bbf685b9be55f7` |
| `labels.json` | `df7a4a0eba01103cdf84b8393509556375ca8737d2e344d8295f9ad937c9ab70` |

## Measure the three baseline fits

From `ML/`, use the published pilot with its M1 handoff and frozen split. Use the same command with a different verified candidate directory for a resized training subset.

```powershell
..\.venv\Scripts\python.exe -m prism_ml measure-baselines --handoff-dir .\data\processed\m1-run-01 --split-dir .\runs\m2-split-01 --candidate-dir .\runs\m2-pilot-01 --output-dir .\runs\m2-measurement-01
```

The runner verifies the candidate and its fitted artifacts before starting any model. Logistic Regression, Decision Tree, and ANN each receive the same training rows in M1 source order, using the published feature columns, scaling, and label indices. The report records the validation and test split IDs for provenance. Budget decisions use only the training candidate and its measurements.

Each job runs in a fresh process. `preprocess_wall_seconds` covers reading and verifying candidate rows from the grouped M1 artifact, checking the fitted statistics, applying the frozen transformation, and constructing the fit input. `fit_wall_seconds` covers the synchronous trainer call. Both use `time.perf_counter()`. `peak_ram_bytes` covers the worker's lifetime through its final measurement, including interpreter startup, candidate loading, preprocessing, native NumPy allocations, and any native threads used by the fit. The coordinating process verifies the split, membership and artifact digests before launching the workers.

Windows uses the OS peak working set in bytes. Linux converts maximum RSS from KiB to bytes. macOS reads maximum RSS in bytes. [Windows process memory counters](https://learn.microsoft.com/windows/win32/api/psapi/ns-psapi-process_memory_counters) · [Linux getrusage](https://www.man7.org/linux/man-pages/man2/getrusage.2.html)

The CLI saves `measurement.json` in the fresh output directory. It contains aggregate candidate provenance, the environment and measurement method, the baseline settings and seeds, and each job's measurements and outcome. A run returns zero when all three fits complete within the inclusive limits of 1,800 fit seconds and 4,294,967,296 peak bytes per job. It returns nonzero for missing measurements, failed or interrupted fits, or limits exceeded. Limits are checked against measured results after each job. The report is replaced atomically as work progresses. After a forced stop, an `in_progress` report retains the last saved results. Use a fresh directory for another attempt.

The from-scratch model work supplies `fit_logistic_regression`, `fit_decision_tree`, and `fit_ann` in the local `prism_ml.baseline_trainers` module. Each adapter takes the read-only `FitInput` and the recorded `Baseline` settings and seed, runs one fit synchronously in its assigned process, and raises if the fit fails. The adapters use the recorded unweighted baseline and may use in-process threads. The memory method is scoped to that single process, so an adapter must keep its work there. An absent adapter yields `trainer_unavailable`. Tests exercise the default OS measurement path and identify runs with controlled readings as `controlled_fixture`.

### M4.5 real-trainer fixture evidence

From `ML/`, run the [integration tests](tests/test_baseline_measurement.py) to regenerate the inert fixture and invoke the existing `measure-baselines` CLI entry point.

```powershell
..\.venv\Scripts\python.exe -m tests.test_baseline_measurement --output-dir .\runs\m45-replay-01
```

Use a fresh output directory for each replay. The command retains the two aggregate OS measurement reports as `complete.json` and `ineligible.json`.

The fixture uses split seed 114 and has 54 training rows in nine whole groups, six rows per class in the verified label order. All three workers use the same 36-feature training representation. The tests check distinct worker processes, one synchronous fit per adapter in sequence, read-only arrays, matching feature bytes, and frozen split and candidate artifacts. The CLI report and console checks look for unintended request text.

Sample run on Windows 11 (AMD64), Python 3.13.7, and NumPy 2.4.4. These are OS peak working-set bytes, including native allocations and preprocessing. Times vary by run. Each fit used seed 116 and unweighted classes.

| Baseline | Settings | Preprocess (s) | Fit (s) | Peak (bytes) | Outcome |
| --- | --- | ---: | ---: | ---: | --- |
| Logistic Regression | Gradient descent, 100 epochs, learning rate 0.1, L2 0.01 | 0.005688 | 0.023132 | 50,724,864 | passed |
| Decision Tree | Entropy, depth 8, minimum split 10, minimum leaf 5 | 0.006071 | 0.070479 | 48,955,392 | passed |
| ANN | 32 ReLU units, Adam, 30 epochs, batch 256, learning rate 0.001, L2 0 | 0.003833 | 0.021140 | 50,970,624 | passed |

The success case exited 0 and reported `complete`. With the same candidate and a tree depth of −1, the real tree adapter raised during fitting. The CLI exited 1 and retained `failed` at stage `fit` with reason `fit_failed`, plus its timings and peak reading. The other two fits passed, and the overall run stayed `ineligible` with `within_budget: false`. Both runs left the input artifacts byte-identical and reverified the frozen split.

| Fixture input | ID or SHA-256 |
| --- | --- |
| Frozen split run | `440d46145963793bc3ca66e21c5a27b04cd8bd60e2f973a5bc114711407d839b` |
| Training split | `a53027082aff6ef8268195e942a918b37aa67cae48cdfa8b11222cb90390cc91` |
| Validation split | `a43291309f660523efd6df59ddbd9271d02839df92c2ae5b58c0197aa52b0de2` |
| Test split | `b9bd6290e3c9cb381099e0fb01bab7eade5c98c1b3d44347171a8b252e41df70` |
| Candidate and fitted subset | `d9fe86697bc8799e45921506cd76a99e9596ad445191b1da0ff455bf18e19fdb` |
| Pilot artifacts | `2ff0fc7280f5d07db075496e3f704a5824a80249c3f955db7ec9a27bd22a6884` |
| `candidate_groups.csv` | `62c563f1663026b18e1ec60edf749a92b2c8b5a55b67c5a2e194c225d937c593` |
| `preprocessor.json` | `f7061f6685a62884365aecc7f05921e887ac535e5f6dc02994c8ee4f35e6c6fe` |
| `labels.json` | `df7a4a0eba01103cdf84b8393509556375ca8737d2e344d8295f9ad937c9ab70` |

Use the verified runner for the pinned WAMM pilot, candidate resizing, and measured subset selection on the demo laptop. [Demo-laptop qualification (#118)](https://github.com/alisameh05/Prism/issues/118)

Complete the M3 binary milestone before final multiclass training, and reserve the frozen test cohort for M6. [Implementation guide](../docs/IMPLEMENTATION_GUIDE.md#phase-m3-stage-1-binary-classification-learning-milestone)

## Qualify and reuse the training subset

The demo laptop qualified all 493,265 rows in the frozen training partition for the three baseline fits. The verification record contains all six attempts and the selected artifacts to reuse in later training. [M2.5 verification record](../docs/PHASE_M2_QUALIFICATION.md)

From `ML/`, run the budget workflow on the demo laptop with the three baseline adapters available.

```powershell
..\.venv\Scripts\python.exe -m prism_ml training-budget --handoff-dir runs/wamm-m1 --split-dir runs/wamm-m2-split --pilot-dir runs/wamm-m2-pilot --output-dir runs/wamm-m2-budget
..\.venv\Scripts\python.exe -m prism_ml verify-selected-subset --handoff-dir runs/wamm-m1 --split-dir runs/wamm-m2-split --pilot-dir runs/wamm-m2-pilot --budget-dir runs/wamm-m2-budget
```

The workflow verifies the frozen split and pilot and measures the pilot first. If the pilot passes, it doubles its actual row count as the next target, then doubles each target up to training capacity or stops at the first ineligible measurement. If a pilot fit exceeds a limit, it halves the target starting from the pilot's actual size and continues while measured candidates exceed a limit. Reduction stops on a pass, an ineligible result without an observed limit violation, or exhaustion of targets down to one row. Each target uses whole training groups and every verified class. The workflow skips duplicate memberships and candidates whose actual size moves in the wrong direction. Validation and test memberships stay fixed, and test evaluation remains reserved for M6.

`training_budget_log.json` is the qualification record. It captures the verification status, machine and software environment, staging decisions, candidate membership identities and class counts, and the three fits per measured candidate. The per-attempt reports under `attempts/` serve as checkpoints for runs that stop during measurement. The final log commits qualification after the selected export is staged and records the largest passing actual row count. Only qualified runs exit successfully. Use a fresh output directory for retries.

For later comparative training, load the handoff with `prism_ml.training_budget.verify_selected_subset`. It verifies the published budget, original pilot provenance, frozen split IDs, canonical training group membership, and digests for `selected/preprocessor.json` and `selected/labels.json`. The selected candidate's preprocessor supplies the authoritative fitted state. Its candidate can resolve the training rows in source order. The verifier requires measured trainer evidence by default. Tests explicitly opt in to controlled fixture evidence.

## Verify binary milestone inputs

From `ML/`, use the [qualified M2 pilot](../docs/PHASE_M2_QUALIFICATION.md#verified-inputs), the split it came from, and their M1 handoff.

```powershell
..\.venv\Scripts\python.exe -m prism_ml binary-milestone --handoff-dir .\data\processed\m1-run-01 --split-dir .\runs\m2-split-01 --pilot-dir .\runs\m2-pilot-01 --output-dir .\runs\m3-inputs-01
```

The command verifies the handoff, split, whole-group pilot, ordered labels, and fitted preprocessor. It maps each row's `normal` label to 0 and every other verified class to 1, including rows with conflicting labels inside a group. The saved pilot preprocessor transforms both cohorts. The held-out test partition is checked as part of split verification and supplies no features or targets.

The command prints the pilot candidate ID and validation split ID with both class counts and publishes aggregate `binary_inputs.json` to a fresh directory. A rejected run prints a stage and reason and preserves earlier reports. This step prepares inputs for later binary model fits. Work the counts by hand in the [M3 input notebook](notebooks/m3/01_binary_milestone_inputs.ipynb).

## Fit and explain binary Logistic Regression

From `ML/`, replay the qualified WAMM pilot and frozen validation run with the M3 Logistic Regression option.

```powershell
..\.venv\Scripts\python.exe -m prism_ml binary-milestone --logistic-regression --handoff-dir data/processed/m1-88-a --split-dir runs/m2-115-split-a --pilot-dir runs/m2-115-pilot-final --output-dir runs/m3-binary-lr-01
```

The command checks the single-logit objective on a deterministic float64 fixture before fitting. It publishes `binary_inputs.json` and `binary_logistic_regression.json` together in the fresh output directory after the gradient check, fit and validation succeed. The Logistic Regression report binds the gradient check, seed, settings, objective history and aggregate validation results to the verified inputs. Epoch 0 is the initialization objective. The confusion matrix uses actual rows and predicted columns in normal, malicious order. An undefined ratio is JSON `null` when its denominator is zero. Precision uses predicted malicious support, recall uses actual malicious support, and F1 uses twice TP plus FP plus FN.

The [binary Logistic Regression notebook](notebooks/m3/02_binary_logistic_regression.ipynb) works through a prediction, objective and gradient step using inert data, with an optional view of the local WAMM report. The option publishes model-specific learning evidence for M3.2. The complete three-model evidence belongs to the final M3 qualification.

## Train and evaluate the binary Decision Tree

From `ML/`, add `--decision-tree` to the binary milestone command and use a fresh output directory.

```powershell
..\.venv\Scripts\python.exe -m prism_ml binary-milestone --handoff-dir .\data\processed\m1-run-01 --split-dir .\runs\m2-split-01 --pilot-dir .\runs\m2-pilot-01 --output-dir .\runs\m3-tree-01 --decision-tree
```

The shared entropy trainer fits the pilot's binary targets with maximum depth 8, minimum split size 10, and minimum leaf size 5. It scores the frozen validation cohort and publishes `binary_decision_tree.json` alongside `binary_inputs.json`. The tree report records input identities, class support, split and leaf decision rules, fitted depth, node count, confusion counts, accuracy, and malicious precision, recall, and F1. Undefined ratios appear as JSON `null` when their denominator is zero.

Work through an inert example in the [binary Decision Tree notebook](notebooks/m3/03_binary_decision_tree.ipynb). To inspect a completed pilot run in the same notebook, set `PRISM_M3_TREE_REPORT` to the absolute path of its aggregate tree report before starting JupyterLab.

## Qualify all three binary classifiers

Run from `ML/` with a fresh output directory.

```powershell
$env:OPENBLAS_NUM_THREADS = '1'
..\.venv\Scripts\python.exe -m prism_ml binary-milestone --all-models --handoff-dir data/processed/m1-88-a --split-dir runs/m2-115-split-a --pilot-dir runs/m2-115-pilot-final --output-dir runs/m3-milestone-replay
```

The command verifies the qualified WAMM pilot and its fitted transform, runs the Logistic Regression gradient check, and fits Logistic Regression, Decision Tree and ANN on the same binary targets. It scores the common frozen validation cohort. The fresh directory contains `binary_milestone_evidence.json` only after all checks, fits and confusion counts reconcile. The report carries aggregate counts, ratios, loss histories, settings and input identities. Undefined ratios have a JSON `null` value and an explanation. Use a new destination to replay a completed run.

See the [WAMM qualification and replay record](../docs/PHASE_M3_QUALIFICATION.md) and the [three-model notebook](notebooks/m3/05_three_model_milestone.ipynb).

## Compare ANN optimizers

Use the verified M2 budget and frozen split from the [WAMM qualification](../docs/PHASE_M2_QUALIFICATION.md#reproduce-and-resume). The `test` and `notebooks` extras include Matplotlib for the plot. Run from `ML/` with fresh output directories.

```powershell
$prismPython = '..\.venv\Scripts\python.exe'
$env:OPENBLAS_NUM_THREADS = '1'
$prismInputs = 'runs/m5-inputs'
$prismReceipt = & $prismPython -m prism_ml prepare-experiment-inputs --handoff-dir data/processed/m1-88-a --split-dir runs/m2-115-split-a --pilot-dir runs/m2-115-pilot-final --budget-dir runs/m2-118-qualified-01 --output-dir $prismInputs
if ($LASTEXITCODE) { throw 'Experiment input verification failed.' }
$prismInputsId = ($prismReceipt -split ' ')[-1]
& $prismPython -m prism_ml experiment ann-optimizers --inputs-dir $prismInputs --inputs-id $prismInputsId --loss-target 1.0 --output-dir runs/m5-optimizer-01
```

Preparation reuses the selected-subset verifier to verify the whole training groups, training-fitted preprocessor, ordered labels, and frozen validation identity. The full M1 handoff is needed for this verification. Preparation writes only training and validation features and reference labels, bound by SHA-256 to the manifest ID printed by the command. Keep that ID from the verified run. Each subsequent fit needs only the snapshot and ID. Keep the arrays local under `ML/runs/`.

Both variants use the recorded M2 ANN baseline controls by default. These are 32 ReLU units, seed 116, mini-batches of up to 256 rows, 30 epochs, learning rate 0.001, and L2 of zero. The same seed determines the starting weights and batch permutations. Adam uses β₁=0.9, β₂=0.999 and ε=10⁻⁸ with bias correction. Set `--loss-target` before fitting. The convergence measure is the first one-based epoch at or below that validation loss, with an explicit unreached result after the full epoch budget.

`experiment.json` records the command, settings, code hashes, cohort identities, class supports, resource readings, and numeric points behind `loss.svg`. Each plot point is an entry in the corresponding variant's `epochs` array. Both curves use mean cohort cross-entropy plus the same weight-only L2 penalty scaled by training rows. Final validation macro F1 averages the per-class F1 values in the recorded class order, using zero when actual and predicted support are both zero. The confusion matrix uses actual rows and predicted columns.

Replay the recorded command from its `working_directory` in the same environment with a new `--output-dir`. Compare losses and F1 with absolute tolerance `1e-12` and relative tolerance `1e-10`. Compare epoch numbers, convergence and confusion counts exactly. Timing and process memory can vary. The 1,800-second and 4 GiB limits are assessed from measurements after each fit. Incomplete comparisons exit nonzero. Each variant journal preserves its completed epoch losses, and the report identifies failed, interrupted or over-budget variants.

Run the deterministic CLI acceptance fixture from `ML/` with `..\.venv\Scripts\python.exe -m unittest tests.test_experiments`. It exercises replay without the original rows, identity rejection, validation metric reconciliation and preservation of evidence when one fit fails.

## Compare weight-only L2 regularization

Reuse the verified input snapshot and ID from the optimizer study setup. Declare the positive coefficient before fitting. This command compares L2 of zero and `1.0` for each model.

```powershell
& $prismPython -m prism_ml experiment l2-regularization --inputs-dir $prismInputs --inputs-id $prismInputsId --positive-l2 1.0 --output-dir runs/m5-l2-01
```

Both variants in each pair use the same initialization, seed, inputs and training order. Logistic Regression uses the M2 full-batch gradient descent settings, and the ANN uses the M2 Adam settings. The defaults are 100 and 30 epochs, respectively. `--lr-epochs` and `--ann-epochs` set the same epoch budget for both variants of the corresponding model.

`experiment.json` contains the paired epoch histories, final validation macro F1, signed gaps and positive-minus-zero differences. Each variant with scored results has a `model_revision` SHA-256 fingerprint over its named and shaped fitted parameter arrays in little-endian float64 row order. Each comparison links to an SVG with its two training and two validation curves. Losses are measured after the updates for each epoch. Each cohort contributes its own mean cross-entropy, and both losses add the same `λ × sum(weights²) / (2 × training rows)`. Bias parameters are excluded. Subtracting the training loss from the validation loss at the same epoch cancels that penalty. Macro F1 uses the recorded class order and the zero-denominator convention described in the optimizer study. Replay `command` from the saved `working_directory` with a fresh `--output-dir` as above.

### Measured fixture result

The deterministic fixture has 16 training rows and four validation rows, balanced across two classes in both cohorts. The CLI test declares λ = `1.0` and uses `--lr-epochs 5 --ann-epochs 5`. At epoch 5 its exported `comparisons.*.final` values were:

| Model | Gap at λ = 0 (nats) | Gap at λ = 1 (nats) | Gap change (nats) | Validation macro F1 at λ = 0 → 1 |
| --- | ---: | ---: | ---: | ---: |
| Logistic Regression | 0.129779451 | 0.129111764 | −0.000667687 | 1.00 → 1.00 |
| ANN | −0.129876065 | −0.129959629 | −0.000083564 | 0.00 → 0.00 |

For Logistic Regression, the last exported epoch gives `0.355879058031 − 0.226767293548 = 0.129111764483` for λ = 1 and `0.345778865183 − 0.215999413839 = 0.129779451344` for λ = 0. Their difference is `−0.000667686861` nats. The positive Logistic Regression gap narrowed slightly. The negative ANN gap widened slightly in magnitude. Macro F1 changed by zero for each model, so this fixture showed no improvement in validation classification from L2. Its four validation rows provide fixture evidence for the comparison. WAMM qualification is tracked separately in M5.6.

From `ML/`, run `..\.venv\Scripts\python.exe -m unittest tests.test_experiments.ExperimentCLITests.test_l2_cli_runs_and_replays_a_controlled_pair_for_each_model` to reproduce the fixture. The test recomputes the gaps and macro F1 from the exports and replays the recorded command with a fresh destination.

## Trace ANN convergence across hidden widths

From `ML/`, reuse the verified snapshot and environment from [Compare ANN optimizers](#compare-ann-optimizers).

```powershell
& $prismPython -m prism_ml experiment ann-widths --inputs-dir $prismInputs --inputs-id $prismInputsId --hidden-widths 16 32 --epochs 30 --batch-size 256 --output-dir runs/m5-widths-01
```

Both widths use ReLU, Adam, seed 116, a learning rate of 0.001 and L2 of zero. Each epoch uses identical training membership, batch permutations and update counts for the two widths. The shuffle stream is seeded separately so the different weight shapes cannot affect batch order. Both variants train for the entire declared epoch budget.

`experiment.json` records the effective settings, input and model identities, and each completed epoch's training and validation loss. The variant `epochs` arrays are the numeric inputs for the labeled curves in `loss.svg`. Values are computed after the epoch's updates using the same loss convention as the optimizer study. Each variant journal preserves completed epochs if a fit is interrupted. Replay the recorded command from its `working_directory`, changing only `--output-dir`. Compare identities and epoch numbers exactly and compare losses within absolute tolerance `1e-12` and relative tolerance `1e-10`.

### Measured WAMM result

The qualified run used 493,265 training rows and 105,700 frozen validation rows, with all nine ordered classes in both cohorts. It used snapshot ID `1cfe831cb7157f05ebcb52c74bb2f524145b61e86439c4deea27e4ca4eda1373`. The exported curves contain 30 finite pairs per width. These points are rounded to six decimals.

| Epoch | Width 16 training loss (nats) | Width 16 validation loss (nats) | Width 32 training loss (nats) | Width 32 validation loss (nats) |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 0.143249 | 0.425384 | 0.127163 | 0.384920 |
| 28 | 0.077862 | 0.244560 | 0.061037 | 0.179347 |
| 29 | 0.077110 | 0.220575 | 0.061401 | 0.139945 |
| 30 | 0.077317 | 0.212140 | 0.060119 | 0.142578 |

From epoch 1 to 30, validation loss fell from 0.425384 to 0.212140 at width 16 and from 0.384920 to 0.142578 at width 32. Final validation macro F1 was 0.505307 and 0.575185, respectively. From epoch 29 to 30, width 32's training loss fell from 0.061401 to 0.060119 while its validation loss rose from 0.139945 to 0.142578. That fluctuation leaves convergence and sustained overfitting inconclusive. At epoch 30, width 16 scored worse on both cohorts. Its higher training loss of 0.077317 is consistent with a capacity limit, but this one budget and seed also allow for slower optimization, so underfitting remains inconclusive.

From `ML/`, run `..\.venv\Scripts\python.exe -m unittest tests.test_experiments.ExperimentCLITests.test_ann_widths_cli_exports_and_replays_equal_epoch_curves` to verify the controlled comparison on the deterministic fixture.

## Measure Decision Tree depth and complexity

From `ML/`, reuse the verified training and frozen validation snapshot and ID from [Compare ANN optimizers](#compare-ann-optimizers).

```powershell
$env:PYTHONPATH = '..'
& $prismPython -m prism_ml experiment tree-complexity --inputs-dir $prismInputs --inputs-id $prismInputsId --max-depths 4 8 12 16 20 --min-samples-splits 10 25 50 100 --output-dir runs/m5-tree-complexity-01
```

The first sweep holds the minimum split size at 10 rows. The second holds maximum depth at 8. Both fix the entropy criterion, minimum leaf size of 5 rows, unweighted fitting, and the same verified inputs and feature order. Equal positive information gains favor the lowest feature index, then the lowest threshold. Equal predicted probabilities favor the first class in the recorded class order. The fit is deterministic and records the M2 baseline seed of 116.

`experiment.json` and the per-variant records include the configured limits, realized depth (root depth zero), node and leaf counts, and separate training and validation macro F1 and confusion matrices. Macro F1 uses the ordered classes and the zero-denominator convention described in the optimizer study. `complexity.svg` plots both scores against realized node count in one panel per sweep. Each panel reads its points from the ordered variant IDs in `sweeps`. Coincident markers still represent separate fits, including the depth 8, minimum split 10 fit in both sweeps.

Replay `command` from the recorded `working_directory` with a fresh `--output-dir`. Compare settings, model revisions, tree counts and confusion matrices exactly. Compare macro F1 within absolute tolerance `1e-12` and relative tolerance `1e-10`. Fit time and process memory can vary. From `ML/`, run the [deterministic fixture](tests/test_experiments.py) with `..\.venv\Scripts\python.exe -m unittest tests.test_experiments.ExperimentCLITests.test_tree_complexity_cli_replays_both_sweeps_and_retains_identical_fits`.

### Measured WAMM result

The qualified snapshot `1cfe831cb7157f05ebcb52c74bb2f524145b61e86439c4deea27e4ca4eda1373` supplied 493,265 training rows and 105,700 frozen validation rows, with all nine classes in both cohorts. All nine fits completed within the 1,800-second and 4 GiB per-fit limits. The table rounds macro F1 to six decimals.

| Sweep | Max depth | Min split | Realized depth | Nodes | Leaves | Training macro F1 | Validation macro F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Depth | 4 | 10 | 4 | 31 | 16 | 0.396027 | 0.310073 |
| Depth | 8 | 10 | 8 | 283 | 142 | 0.627865 | 0.503031 |
| Depth | 12 | 10 | 12 | 1,113 | 557 | 0.749172 | 0.694660 |
| Depth | 16 | 10 | 16 | 2,027 | 1,014 | 0.792515 | 0.747225 |
| Depth | 20 | 10 | 20 | 2,509 | 1,255 | 0.820462 | 0.785686 |
| Min split | 8 | 10 | 8 | 283 | 142 | 0.627865 | 0.503031 |
| Min split | 8 | 25 | 8 | 273 | 137 | 0.627454 | 0.502400 |
| Min split | 8 | 50 | 8 | 255 | 128 | 0.624628 | 0.495293 |
| Min split | 8 | 100 | 8 | 241 | 121 | 0.622116 | 0.486229 |

Validation macro F1 rose at every tested depth. Adding 830 nodes from depth 8 to 12 raised it by 0.192, while adding 914 nodes from depth 12 to 16 raised it by 0.053. At fixed depth 8, increasing the minimum split size from 10 to 25 removed 10 nodes and lowered validation macro F1 by 0.0006, a near-plateau on this cohort. Increasing it to 100 removed another 32 nodes and lowered the score to 0.486229. The two baseline fits had identical fitted parameter fingerprints and both appear in the report.

See the [M5 WAMM qualification and evidence handoff](../docs/PHASE_M5_QUALIFICATION.md) for the four-study replay, fit budgets and M6/M7 evidence.

## Select and freeze validation winners

Use the verified training and validation snapshot and its printed ID from [the experiment input preparation command](#compare-ann-optimizers). Supply the original M2 split directory and the qualified `selected` directory. The selection CLI verifies the snapshot against the group memberships, split identities and shared artifacts in those directories.

From `ML/`, run the selection command with the verified snapshot and a fresh output directory. The original M1 handoff and the reserved test requests can be unavailable for this command.

```powershell
& $prismPython -m prism_ml select-validation-winners --inputs-dir $prismInputs --inputs-id $prismInputsId `
    --split-dir runs/m2-115-split-a --selected-dir runs/m2-118-qualified-01/selected --output-dir runs/m6-selection-01
```

The candidate plan runs the M2 settings first for each family, then compares Logistic Regression L2 of `1.0`, Decision Tree depths of `12` and `16`, and ANN width of `16`, and finally the same baseline with `balanced` class weighting. Each comparison changes one setting. Both ANN widths use the same independent, seeded shuffle stream so the weight shapes cannot change training order. All ten fits are measured in separate processes. Duration covers the M4 trainer call. Process peak RAM covers startup and training array loading through the end of the fit. Fits above 1,800 seconds or 4 GiB, incomplete fits and fits without usable resource evidence are ineligible.

`selection.json` records the plan before fitting and checkpoints the observed outcomes, including the settings, software revision, replay command and the reasons for exclusions. Each eligible candidate retains the serialized model and the validation score it earned. Selection compares full-precision validation macro F1 and records every exact tie, with the first tied plan entry winning. A scored report records the completed comparisons. The freeze is complete once `freeze.json` exists. It binds the selection report and exact winner archives by SHA-256, together with the input identities and the scoring and inference timing protocols.

Replay the recorded `command` from its `working_directory` with a new `--output-dir`. Compare the validation scores, tied candidates, model revisions and artifact digests. Resource readings may vary between fits and can affect eligibility. Leave the original snapshot and selection output available for the held-out comparison.

Run the [CLI acceptance fixtures](tests/test_validation_selection.py) from `ML/` with `..\.venv\Scripts\python.exe -m unittest tests.test_validation_selection`.

## Score the frozen held-out split

Record the SHA-256 of the completed `freeze.json` before opening the held-out requests. From `ML/`, pass that recorded digest, the validation selection directory, the original M1 handoff and M2 split, and the qualified training subset's `selected` directory.

```powershell
$freezeDir = 'runs/m6-selection-01'
$freezeId = (Get-FileHash -Algorithm SHA256 -LiteralPath "$freezeDir/freeze.json").Hash.ToLowerInvariant()
& $prismPython -m prism_ml score-held-out --freeze-dir $freezeDir --freeze-id $freezeId `
    --handoff-dir data/processed/m1-88-a --split-dir runs/m2-115-split-a `
    --selected-dir runs/m2-118-qualified-01/selected --output-dir runs/m6-held-out-01
```

The command verifies the frozen selection, parameter fingerprints, archive digests, train-fitted preprocessor, ordered classes, and the original M1 rows and M2 split. It publishes three files together in a fresh directory.

| File | Contents |
| --- | --- |
| `predictions.jsonl` | One prediction per frozen model and test member, in M1 source order within each model. Each row contains the opaque M1 row ID, the reference and predicted class IDs, the model ID and revision, and the test split ID. |
| `held_out.json` | The `held_out` section of the [v1 benchmark artifact](../docs/schemas/benchmark-artifact-v1.schema.json), keyed by model ID. |
| `scoring.json` | The command, working directory, freeze and cohort identities, and output digests. |

New freezes declare the held-out protocol. Earlier v1 freezes use the same `m6-held-out-v1` protocol. Each macro aggregate gives equal weight to every frozen class and uses zero for an undefined class term. Individual undefined values stay null with a reason. Confusion rows are actual classes and columns are predicted classes. A class with no references has null row shares. The v1 benchmark reader attaches `ZERO_REFERENCE_SUPPORT` to that row from its support. Predicting the wrong attack subtype affects multiclass scores and still counts as attack detection. Held-out results preserve the validation selection as recorded.

Replay the command in `scoring.json` from its `working_directory` with a fresh `--output-dir` and compare the ledger and held-out record digests. Run the [CLI and metric fixtures](tests/test_held_out.py) from `ML/` with `..\.venv\Scripts\python.exe -m unittest tests.test_held_out`.

## Measure the frozen winners

From `ML/`, use the same recorded freeze digest and inputs as for held-out scoring. The command uses the verified winning fit journals and does not refit the models.

```powershell
& $prismPython -m prism_ml measure-winner-costs --freeze-dir $freezeDir --freeze-id $freezeId `
    --handoff-dir data/processed/m1-88-a --split-dir runs/m2-115-split-a `
    --selected-dir runs/m2-118-qualified-01/selected --output-dir runs/m6-winner-costs-01
```

| File | Contents |
| --- | --- |
| `validation.json` | The v1 `validation` section. Macro F1 at stored precision, grouped false-positive rate and grouped attack recall describe the full frozen validation split. Latency is the mean for the timed validation requests. The installed benchmark reader ranks these validation records when the model revisions and evaluation provenance match. |
| `computational.json` | The v1 `computational` section. Fit wall time and peak training-job RAM come from the exact winning job. Measurement conditions identify the fit and inference environments separately. Serialized bytes are measured from the verified numeric archive. Test latency reports mean, median and p95 in ms. Batch throughput reports measured test requests per elapsed batch second. |
| `winner_costs.json` | Freeze and split identities, the replay command, output digests, fit journals and fit conditions, artifact digests and sizes, and the ordered timing cohort for each split. Each warm-up or measured call records elapsed ns and request count. Timing conditions include CPU, physical RAM and its source, OS, Python, NumPy, and thread settings. `installed_ram_bytes` is null if the OS only reports visible physical RAM. |

Timing uses up to 256 rows per split in the SHA-256 row-ID order frozen before test access. Each model processes that order twice for warm-up and five times for measurement. It uses one request per latency sample and batches of up to 64 for test throughput. The timing worker starts with the frozen single-thread environment. `perf_counter_ns` measures fitted preprocessing and prediction, including the class choice. Input loading, batch assembly, HTTP and storage are outside the interval. Aggregates use only measured intervals, and p95 uses NumPy's linear percentile method. Throughput uses the total measured request count divided by the sum of measured batch durations.

Replay the recorded command from its `working_directory` with a fresh `--output-dir`. Check the preserved identities and derive the aggregates from the new raw samples. Elapsed times may vary across runs. Run the [winner cost CLI fixtures](tests/test_winner_costs.py) from `ML/` with `..\.venv\Scripts\python.exe -m unittest tests.test_winner_costs`.

## Verify the M6 benchmark and export the M7 handoff

The [demo-laptop WAMM qualification](../docs/PHASE_M6_QUALIFICATION.md) records the observed results, replay steps, and verified handoff for M7 and the teaching notebook.

From `ML/`, use the same recorded freeze digest, original M1 handoff and frozen M2 split. Record the scoring ID printed by `score-held-out`. For an earlier scoring export, record the SHA-256 of its original `scoring.json`. Choose the bundle ID that M7 will use in the Bundle v1 manifest.

```powershell
& $prismPython -m prism_ml verify-m6-benchmark --freeze-dir $freezeDir --freeze-id $freezeId `
    --handoff-dir $handoffDir --split-dir $splitDir --selected-dir runs/m2-118-qualified-01/selected `
    --held-out-dir runs/m6-held-out-01 --scoring-id $scoringId --costs-dir runs/m6-winner-costs-01 `
    --bundle-id prism-wamm-v1 --output-dir runs/m6-verified-01
```

The verifier checks every ledger entry against the frozen references and model versions. It recomputes the held-out summary, per-class metrics and confusion matrix, and derives inference latency and throughput from measured samples. It reconciles file sizes and training resources against the frozen artifacts and fit journals. Pass `--benchmark` to compare an existing M6 `benchmark.json` before display rounding. Omit it to assemble the v1 benchmark from the checked exports.

M7 can use `benchmark.json`, the shared preprocessing and labels under `shared/`, and the winner paths and SHA-256 values in `verification.json`. The handoff also includes candidate results, the freeze, winning fit journals, the ledger and raw timings. `verification.json` records the associated bundle, dataset and split provenance, file digests, and replay commands. The command publishes the handoff only after every check succeeds.

To replay verification, use the `replay.verify` command and its recorded working directory, with a fresh output directory. It uses the packaged exports and the original M1 handoff and M2 split. Update paths if you moved the handoff and use the recorded Python version for exact numerical replay. This replay performs no selection, fitting or timing. Run the [offline replay and benchmark-reader fixture](tests/test_benchmark_verification.py) from `ML/` with `..\.venv\Scripts\python.exe -m unittest tests.test_benchmark_verification`.

## Publish a complete offline installation

From `ML/`, run the installer with the verified M6 and M5 receipts and the original frozen split. This example uses the retained [M6 WAMM benchmark](../docs/PHASE_M6_QUALIFICATION.md#verification-and-handoff) and [M5 WAMM study exports](../docs/PHASE_M5_QUALIFICATION.md#evidence-handoff).

```powershell
..\.venv\Scripts\python.exe -m prism_ml install-offline `
    --m6-handoff-dir runs/m6-187-wamm-qualified/verified `
    --verification-id 6e6c53d5d9d28e11d65991f851c762092fc62a2556f26b41cfa342231b67b6ed `
    --m5-evidence-dir runs/m5-173-wamm `
    --m5-qualification-id 745102b301c64eb03d52789331b5487c46abb349c568029fd78e88d674fceb76 `
    --dataset-handoff-dir data/processed/m1-88-a `
    --split-dir runs/m2-115-split-a `
    --training-budget-dir runs/m2-118-qualified-01 `
    --install-dir runs/m7-offline
```

The installer verifies the final model bundle, benchmark downloads, held-out simulation pack, demo CSV and parity fixtures before switching the installation root's `current` pointer. If replacement is interrupted before the switch, the previous installation remains active. Rerun the same command to finish publication. Identical files reuse the same generation.

Set `PRISM_INSTALL_DIR` to the absolute installation root and start or restart the backend with mocks disabled. If you installed to the repository's `artifacts/` directory, the backend finds its active generation by default. The printed generation ID identifies `generations/<id>/bundle_v1` and `generations/<id>/samples` inside the root. Use those paths for the standalone verification commands below or to locate the demo CSV.

Keep installations local because the samples contain original request text. Older generations remain on disk for processes that opened them before replacement. Leave the active generation and any generation in use in place when removing old generations or abandoned `.stage-*` directories.

The [M7 WAMM qualification](../docs/PHASE_M7_QUALIFICATION.md) records the verified generation, clean-install replay and downstream I1 inputs. The [M7 notebook](notebooks/README.md#m7-bundle-export-and-offline-parity) demonstrates a fixture export and can reopen the qualified installation offline.

## Install Bundle v1 from a verified M6 handoff

From `ML/`, supply the verified handoff directory and the `verification.json` SHA-256 recorded when M6 completed. For the reviewer bundle, also supply the M5 qualification directory and its `qualification.json` SHA-256. The example uses the retained [M6 WAMM benchmark](../docs/PHASE_M6_QUALIFICATION.md#verification-and-handoff) and [M5 WAMM study exports](../docs/PHASE_M5_QUALIFICATION.md#evidence-handoff).

```powershell
..\.venv\Scripts\python.exe -m prism_ml export-bundle `
    --handoff-dir runs/m6-187-wamm-qualified/verified `
    --verification-id 6e6c53d5d9d28e11d65991f851c762092fc62a2556f26b41cfa342231b67b6ed `
    --m5-evidence-dir runs/m5-173-wamm `
    --m5-qualification-id 745102b301c64eb03d52789331b5487c46abb349c568029fd78e88d674fceb76 `
    --dataset-handoff-dir data/processed/m1-88-a `
    --training-budget-dir runs/m2-118-qualified-01 `
    --output-dir runs/m7-bundle-v1
```

The command installs the three frozen models, fitted preprocessing, class map and verified M6 benchmark. With the M5 inputs, it adds the dataset preparation record, qualified experiment records, all four original study reports and figures, the runnable notebook, Python experiment code, replay instructions and the M6 selection and freeze reports. The original M1 handoff and M2 budget run add verified cleaning, grouping and measured training-subset context when supplied. The M6 scores and measurements retain their original numeric precision. The manifest pins the completed benchmark bytes. Before publishing, the runtime readers confirm the benchmark matches the installed revisions and each download returns the indexed bytes. Use a fresh output directory for each installation.

Set `PRISM_BUNDLE_DIR` to its absolute path and `PRISM_ALLOW_MOCKS=false` before starting the backend. Use `GET /api/v1/readiness` for model and evidence status and `GET /api/v1/benchmark` for the current recommendation, held-out comparison and indexed download URLs. Each M5 record carries the actual study variant revision. A variant with a different revision appears as historical evidence. Both M5 options can be omitted when installing the M6 benchmark alone.

## Verify training-to-runtime parity offline

`export-bundle` writes `evidence/parity_fixtures.json` inside the bundle and verifies it against the staged installation before publishing. To verify the installed copy later, run from `ML/`.

```powershell
..\.venv\Scripts\python.exe -m prism_ml verify-parity --bundle-dir runs/m7-bundle-v1
```

I1 can read this versioned JSON directly. The root records the bundle ID, feature order and class order. Each entry in `fixtures` preserves its synthetic `request_text` and ordered `feature_vector`. Its `models` map records each family's ordered `probabilities`, `class_id`, `class_label`, `classification`, `confidence` and frozen `model_version`. The verifier reopens the bundle and compares vectors and probabilities with relative and absolute tolerances of `1e-6`, confidence with absolute tolerance `1e-6`, and the class fields and revision exactly.

## Verify the served installation against an M7 receipt

Run this command from `ML/` with the project's `.[test]` dependencies installed and the repository
root on `PYTHONPATH`. [Environment setup](#set-up-and-run-m1)

```powershell
python -m prism_ml verify-served-installation --install-dir runs/m7-200-wamm-install --qualification-receipt evidence/m7/qualification.json
```

The command starts the production FastAPI app in process with mocks disabled and temporary SQLite
storage. It opens the active generation read-only, matches its identity and fixture digest to the
receipt, and checks the three trained revisions through `GET /api/v1/models`. [M7 receipt](evidence/m7/qualification.json)

The verifier compares each ordered, finite feature vector with the frozen training vector using relative
and absolute tolerances of `1e-6`. It sends the exact fixture text in a fresh JSON POST to
`/api/v1/predictions` for each model. Each response must return HTTP 200, match the trained model and
class fields exactly, and report numeric confidence in `[0, 1]` within `1e-6` absolute error.

The JSON report includes installation and fixture identities, served revisions, feature checks, and
expected, attempted and passing prediction counts with one outcome per pair. The qualified WAMM receipt
requires two feature checks and six prediction comparisons. Any mismatch or incomplete matrix exits
with status 1. Comparisons name failed fields without including request text or feature values.
Bundle IDs that contain free-form text are reported by digest in `bundle_id_sha256`.

See the [I1 WAMM qualification](../docs/PHASE_I1_QUALIFICATION.md) for the real installation's comparison outcomes and two-run offline replay.

## Export and verify held-out demo samples

From `ML/`, use the installed bundle and the original M1 handoff and M2 split used to benchmark it. Choose a fresh samples directory.

```powershell
$sampleInputs = @(
    '--bundle-dir', 'runs/m7-bundle-v1',
    '--handoff-dir', 'data/processed/m1-88-a',
    '--split-dir', 'runs/m2-115-split-a'
)
..\.venv\Scripts\python.exe -m prism_ml export-samples @sampleInputs --output-dir runs/m7-samples
..\.venv\Scripts\python.exe -m prism_ml verify-samples @sampleInputs --samples-dir runs/m7-samples
```

The exporter takes the first eligible frozen test row per available class in M1 source order, then emits the samples in installed class order. It requires normal and malicious references. It publishes `sample-pack.json` and `demo_bulk.csv` together after both production readers accept them and every row matches the frozen test data. Repeating the export with the same inputs yields the same bytes and [D2 sample pack ID](../docs/API.md#d2-sample-pack-readiness-b25).

Set `PRISM_SAMPLES_DIR` to the absolute output path for simulation. Upload `demo_bulk.csv` in the Testing Lab for bulk analysis. Its `Label` column contains installed class IDs. Keep both files local under the ignored `ML/runs/` directory because they contain original request text.

## Retrain on feature schema v2 and check the manual probes

Feature schema v1 (36 numbers) counts raw characters and cannot see attack content. Schema v2 (54 numbers, the default for new fits) takes `log1p` of lengths and counts, decodes the request (up to three URL-decoding layers, then HTML unescaping) before counting special characters, and adds 14 attack-vocabulary counts plus their total (`log_attack_vocab_total`, so a tree can flag a payload type its training rows never showed), such as `log_sql_keyword`, `log_xss_tag`, `log_traversal_sequence` and `log_template_marker`. It normalises `\r\n` to `\n` first, so the Testing Lab textarea (bare line feeds) and captured requests (CRLF) give identical vectors. Bundles record `feature_schema_version`, and the loader accepts both versions, so a v1 bundle still loads and passes `verify-parity`.

`imbalance_treatment` is `unweighted` or `balanced`. Balanced weights Logistic Regression and ANN cross-entropy by `n / (K n_c)` over the classes present. The Decision Tree weights each class by `round(n_max / n_c)`, at least 1, so exported leaf counts stay integers and leaf probabilities describe the balanced class mix. Selection compares an unweighted and a balanced candidate in every family on validation macro F1.

The dataset holds almost no attacks in query strings, bodies, cookies or referers, so ([PRD OQ-12](../docs/PRD.md#oq-12-synthetic-training-rows-for-placements-the-dataset-lacks)) selection can add generated rows to training only. `prism_ml/augmentation.py` writes the same number of rows for each of seven attack classes in six placements, with an equal total of benign rows over the same placements and parameter names. Payloads are independent of the manual probes, and a test fails if a probe payload appears. `select-validation-winners --synthetic-rows-per-class N` (default 0, none) records the seed, counts and digests under `augmentation` in `selection.json` and `freeze.json`. Validation and held-out scoring still use WAMM rows only, and the training counts in the evidence describe the pinned subset without the generated rows.

`ML/retrain_v2.ps1` runs the pinned chain from the M1 handoff `m1-88-a` and the frozen split `m2-115-split-a`, then scores the new installation on the manual probes. Each stage is skipped when its output exists.

```powershell
pwsh ML/retrain_v2.ps1 -Run runs/m8-v5 -BundleId prism-wamm-v2 -SyntheticRowsPerClass 3000
```

Add `-ReuseFrom runs/m8-v4` to copy an earlier run's pilot, budget and inputs and skip the 1.5 hour budget search; these do not depend on the generated rows.

`score-manual-probes` scores an installed Bundle v1 on `ML/probes/manual_probes_v1.json`: Set A has textbook requests and Set B follows the WAMM capture format. Each probe is sent with bare line feeds and with CRLF. The held-out split comes from the same capture sessions as training, so it cannot show how the models treat a hand-written request. The command prints one line per rule and exits 1 when a rule fails.

```powershell
..\.venv\Scripts\python.exe -m prism_ml score-manual-probes --bundle-dir runs/m8-v5/install/generations/<generation>/bundle_v1 --output runs/m8-v5/manual_probes.json
```

The gate requires identical verdicts across line endings, every Set B attack flagged malicious, the exact Set B class from at least two of three models, no Set A normal request flagged malicious at 90% confidence or more, and the Set A UNION SQL injection and path traversal requests named by at least two models. A strict rule added with schema v3 also requires every normal probe (A1–A3, BN1, BN2), in both line endings, to stay normal for all three models whatever their confidence. m8-v5 passed the older rules while Logistic Regression flagged A3 and BN2.

## Retrain on feature schema v3, with calibration (run m8-v6)

Schema v2 matched attack vocabulary over the whole request, so ordinary header syntax counted as evidence. `*/*` in `Accept` fired the SQL-comment pattern on 99–100% of the dataset's XSS, SSTI, SSRF and code rows, because the captured attack sessions used a browser `Accept` header. In 78–97% of those rows the `Accept` header was the only hit, and it pushed Logistic Regression toward SQL injection on normal requests such as BN2. Standardizing one-hot columns also gave one PUT request a z-score of 157, which flipped probe A3. Schema v3 ([API](../docs/API.md#feature-schema-versions-and-calibration)) matches vocabulary on the payload surface, needs paired or well-placed syntax for comments and template markers, and leaves binary and sparse columns unscaled. v1 and v2 extraction is unchanged, so installed v2 bundles keep loading and behaving as before.

Schema v3 changes every feature vector, so the pilot, training-budget search and experiment inputs must be rebuilt: never pass `-ReuseFrom` a schema v2 run. The run takes about 2 to 3 hours.

```powershell
pwsh ML/retrain_v3.ps1 -Run runs/m8-v6 -BundleId prism-wamm-v3 -SyntheticRowsPerClass 3000
```

Differences from `retrain_v2.ps1`:

- Logistic Regression gains a 1,000-epoch `longer` candidate. m8-v5's two L2 variants scored identically, so its fit was limited by optimisation, not regularisation.
- Generated rows come from generator v2: the browser session header profile now appears equally on attack and benign rows. `command_injection` is still not generated. Its WAMM rows carry SQL-style tautologies such as `' or 6797=6800--`, not a convention distinct from SQL injection or OS command injection.
- `fit-calibration` fits one temperature for Logistic Regression and the ANN, and a leaf pseudo-count for the Decision Tree, on the frozen validation cohort only, by minimizing negative log-likelihood. It never changes a predicted class. The result is installed as the optional `calibration.json` bundle component through `--calibration-dir` and `--calibration-id`.
- After the held-out split is scored once, `report-calibration-held-out` and `report-evidence-breakdown` publish reporting-only files under `runs/m8-v6/reports/`. Nothing in them selects or tunes anything.

`report-evidence-breakdown` splits held-out recall by whether a row carries any payload evidence (any v3 vocabulary group except `url_scheme`). WAMM labels attack sessions, not requests. On m8-v5, 57% of OS-command, 75% of XSS and 95% of SSRF held-out rows carry no recognisable payload, yet OS-command rows were recalled at 98%: the models partly learn the capture session. Per-class minority scores therefore measure session recognition as much as attack detection, and feature work cannot remove that ceiling. Held-out rows come from the same capture sessions as training, so held-out scores overstate how the models treat hand-written requests, and calibration fitted on validation inherits that limit.

