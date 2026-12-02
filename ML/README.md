# Prism ML workspace

The CLI owns offline preparation, tests, local artifacts, and the M2 completion signal. [Optional JupyterLab notebooks](notebooks/README.md) teach the workflow using the same functions on inert fixtures and visualize aggregate reports from local runs.

## Set up and run M1

From the repository root, create or reuse the project environment and install the shared package. An existing environment created by uv can use `uv pip install -e .`.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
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

The from-scratch model work supplies `fit_logistic_regression`, `fit_decision_tree`, and `fit_ann` in the local `prism_ml.baseline_trainers` module. Each adapter takes the read-only `FitInput` and the recorded `Baseline` settings and seed, runs one fit synchronously in its assigned process, and raises if the fit fails. The adapters use the recorded unweighted baseline and may use in-process threads. The memory method is scoped to that single process, so an adapter must keep its work there. An absent adapter yields `trainer_unavailable`. Automated CLI tests run all three jobs with controlled fits and resource readings. Their reports identify the `controlled_fixture` mode. Demo-laptop qualification requires real trainer measurements.

## Qualify and reuse the training subset

The [M2.5 verification record](../docs/PHASE_M2_QUALIFICATION.md) records the pinned WAMM replay and the current budget status.

From `ML/`, run the budget workflow on the demo laptop with the three baseline adapters available.

```powershell
..\.venv\Scripts\python.exe -m prism_ml training-budget --handoff-dir runs/wamm-m1 --split-dir runs/wamm-m2-split --pilot-dir runs/wamm-m2-pilot --output-dir runs/wamm-m2-budget
..\.venv\Scripts\python.exe -m prism_ml verify-selected-subset --handoff-dir runs/wamm-m1 --split-dir runs/wamm-m2-split --pilot-dir runs/wamm-m2-pilot --budget-dir runs/wamm-m2-budget
```

The workflow verifies the frozen split and pilot and measures the pilot first. If the pilot passes, it doubles its actual row count as the next target, then doubles each target up to training capacity or stops at the first ineligible measurement. If a pilot fit exceeds a limit, it halves the target starting from the pilot's actual size and continues while measured candidates exceed a limit. Reduction stops on a pass, an ineligible result without an observed limit violation, or exhaustion of targets down to one row. Each target uses whole training groups and every verified class. The workflow skips duplicate memberships and candidates whose actual size moves in the wrong direction. Validation and test memberships stay fixed, and test evaluation remains reserved for M6.

`training_budget_log.json` is the qualification record. It captures the verification status, machine and software environment, staging decisions, candidate membership identities and class counts, and the three fits per measured candidate. The per-attempt reports under `attempts/` serve as checkpoints for runs that stop during measurement. The final log commits qualification after the selected export is staged and records the largest passing actual row count. Only qualified runs exit successfully. Use a fresh output directory for retries.

For later comparative training, load the handoff with `prism_ml.training_budget.verify_selected_subset`. It verifies the published budget, original pilot provenance, frozen split IDs, canonical training group membership, and digests for `selected/preprocessor.json` and `selected/labels.json`. The selected candidate's preprocessor supplies the authoritative fitted state. Its candidate can resolve the training rows in source order. The verifier requires measured trainer evidence by default. Tests explicitly opt in to controlled fixture evidence.
