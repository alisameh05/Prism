# Prism ML teaching notebooks

Every phase from M1 through M7 delivers tested Python modules and at least one runnable companion notebook. Use the commands in the [ML README](../README.md) to test and prepare data. The notebooks use the same Python modules on small inert fixtures. Some lessons also read aggregate evidence from existing runs.

## Start JupyterLab

From the repository root, install the optional extra into the shared project environment and start JupyterLab from `ML/`.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[notebooks]"
.\.venv\Scripts\python.exe -c "import IPython, ipykernel, matplotlib"
Set-Location .\ML
..\.venv\Scripts\python.exe -m jupyterlab
```

For an existing uv environment with no pip module, use `uv pip install -e ".[notebooks]"` from the root. Choose the Python 3 kernel from that same environment. Each notebook can be opened on its own and run top to bottom with **Restart Kernel and Run All Cells**.

## Beginner Walkthrough Notebooks (TA Review)

For a concise, beginner-friendly walkthrough of Prism's end-to-end ML pipeline without engineering boilerplate, start with `walkthrough/`:

1. [01 — Exploratory Data Analysis](walkthrough/01_eda.ipynb) inspects dataset scale, class imbalance, request character lengths, HTTP methods, and safe synthetic request examples.
2. [02 — Data Cleaning & Feature Preprocessing](walkthrough/02_cleaning_and_preprocessing.ipynb) walks through `rejection_reason`, `build_label_map`, `parse_http_request`, Schema v3 `extract_raw_features`, and train-only `Preprocessor` z-score scaling.
3. [03 — Duplicate Grouping & Train/Val/Test Splitting](walkthrough/03_data_splitting.ipynb) demonstrates why random splitting leaks near-duplicates, how `exact_signature` and `structural_signature` group them, and how `allocate` preserves the 70/15/15 stratified split.
4. [04 — Model Evaluation & 3-Model Comparison](walkthrough/04_model_evaluation.ipynb) builds intuition for Accuracy vs. Macro F1 with `classification_breakdown` and compares Logistic Regression, Decision Tree, and ANN on the held-out split (including a confusion-matrix heatmap).

Install the notebook dependencies (including `pandas` and `seaborn`) into `.venv` from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[notebooks]"
# Or, when using an existing uv environment without pip:
uv pip install --python .\.venv\Scripts\python.exe -e ".[notebooks]"
```

Unlike the phase notebooks under `m1/`–`m7/`, `ML/notebooks/walkthrough/*.ipynb` keep clean rendered outputs and charts committed (aggregate statistics and safe synthetic examples only, with no raw private WAMM request rows) so TAs and reviewers can read the walkthrough directly on GitHub. Each walkthrough notebook loads local Prism summaries when available and automatically falls back to built-in samples (or `ML/evidence/m8-v7/benchmark.json`, the committed m8-v7 benchmark, in Notebook 4) on a fresh checkout.

## M1 lessons

1. [Dataset verification and cleaning](m1/01_dataset_verification_and_cleaning.ipynb) compares archive hashes, inspects a read-only fixture schema, round-trips the label map, and reconciles cleaning totals.
2. [Exploratory data analysis](m1/02_exploratory_data_analysis.ipynb) compares the source and retained populations, then plots class shares, rejection reasons, lengths, and methods.
3. [Duplicate grouping and M2 handoff](m1/03_duplicate_grouping_and_m2_handoff.ipynb) traces signatures and components and tests complete, insufficient, and tampered fixture runs.

To view an existing grouped WAMM run, set `PRISM_M1_REPORT_DIR` before starting JupyterLab or edit `real_report_dir` in the first code cell. Use an absolute path or a path relative to `ML/`, such as `data/processed/m1-run-01`. The cells always run the fixture exercises. The selected run supplies aggregate tables and plots, and the third notebook streams file digests to verify its handoff. Use a completed grouped run with the new length histograms.

Keep the archive, database, and JSONL files local. Use the aggregate views for provenance, cleaning, and grouping feasibility. After M2 freezes membership, use training data for feature and preprocessing decisions, validation data for model selection, and the held-out test data for final evaluation. Clear all outputs and execution counts before committing notebook source.

## M3 binary ANN lesson

The [binary ANN notebook](m3/04_binary_ann.ipynb) traces a ReLU forward pass and checks a gradient-descent update against the trainer. Run it with the built-in fixture or provide the M1 handoff, M2 frozen split, and qualified M2 pilot directories to report aggregate results for frozen validation.

The [three-model milestone notebook](m3/05_three_model_milestone.ipynb) works fixture predictions and compares false alarms and missed malicious requests on frozen WAMM validation. It reads the checked-in aggregate report by default. Set `PRISM_M3_MILESTONE_REPORT` to an absolute report path to inspect a replay. [Replay the WAMM run](../../docs/PHASE_M3_QUALIFICATION.md)

## M5 controlled studies

The [M5 walkthrough](m5/01_controlled_studies.ipynb) runs the ANN optimizer, weight-only L2, ANN width, and Decision Tree complexity studies on the same tiny numeric fixture. It displays the CLI figures and keeps the exported measurements and replay commands under `ML/runs/m5-notebook-fixture-*/`.

With the notebooks extra installed, run a fresh kernel from `ML/` using the following PowerShell commands. The executed copy stays under `runs/`.

```powershell
Remove-Item Env:PRISM_M5_WAMM_RUN_DIR, Env:PRISM_M5_WAMM_INPUTS_DIR, Env:PRISM_M5_WAMM_INPUTS_ID -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force .\runs | Out-Null
..\.venv\Scripts\python.exe -m nbconvert --to notebook --execute --output-dir=runs notebooks/m5/01_controlled_studies.ipynb
```

To inspect an existing qualified WAMM study, set `PRISM_M5_WAMM_RUN_DIR` to the directory with `experiment.json`, `PRISM_M5_WAMM_INPUTS_DIR` to its verified input snapshot directory, and `PRISM_M5_WAMM_INPUTS_ID` to the snapshot SHA-256 from the CLI receipt. Use absolute paths or paths relative to `ML/`. The notebook checks that the report matches the selected training candidate and frozen validation snapshot, then displays its recorded identities, settings and replay command. [Prepare and replay a WAMM study](../README.md#compare-ann-optimizers)

## M6 selection and benchmarking

The [M6 walkthrough](m6/01_selection_and_benchmarking.ipynb) compares six candidates on a local three-class fixture. It shows the plan, validation comparison and frozen winners before displaying the held-out scores, an ordered confusion matrix and measured costs. The notebook calls the offline CLI entry point and checks the displayed scores and measurements against its verified exports.

With the notebooks extra installed, run from `ML/`. The executed copy and the retained CLI exports go under `runs/`.

```powershell
Remove-Item Env:PRISM_M6_WAMM_RUN_DIR -ErrorAction SilentlyContinue
..\.venv\Scripts\python.exe -m nbconvert --to notebook --execute --ExecutePreprocessor.timeout=900 --output-dir=runs --output=m6-fixture notebooks/m6/01_selection_and_benchmarking.ipynb
```

To inspect the [qualified WAMM handoff](../../docs/PHASE_M6_QUALIFICATION.md), set the following values and rerun the notebook. Use paths relative to `ML/` or absolute paths for the verified run and its original M1 handoff and M2 split. For a different run, use its original input paths and compute the SHA-256 of `verification.json` after verification completes.

```powershell
$env:PRISM_M6_WAMM_RUN_DIR = 'runs/m6-187-wamm-qualified/verified'
$qualification = Get-Content -Raw evidence/m6/qualification.json | ConvertFrom-Json
$env:PRISM_M6_WAMM_VERIFICATION_ID = $qualification.verified_handoff.verification_sha256
$env:PRISM_M6_WAMM_HANDOFF_DIR = 'data/processed/m1-88-a'
$env:PRISM_M6_WAMM_SPLIT_DIR = 'runs/m2-115-split-a'
..\.venv\Scripts\python.exe -m nbconvert --to notebook --execute --ExecutePreprocessor.timeout=900 --output-dir=runs --output=m6-wamm notebooks/m6/01_selection_and_benchmarking.ipynb
```

The WAMM execution replays verification and displays the recorded scores and timings. Start JupyterLab with the same environment variables to use WAMM mode interactively. Keep the source data and runs local. [Create or replay a verified handoff](../README.md#verify-the-m6-benchmark-and-export-the-m7-handoff)

## M7 bundle export and offline parity

The [M7 walkthrough](m7/01_bundle_export_and_parity.ipynb) exports three frozen winners from an inert fixture, checks both held-out sample formats and compares the stored training expectations with the reloaded models. From `ML/`, run with the notebooks extra installed.

```powershell
Remove-Item Env:PRISM_M7_WAMM_INSTALL_DIR -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force runs | Out-Null
..\.venv\Scripts\python.exe -m nbconvert --to notebook --execute --ExecutePreprocessor.timeout=300 --output-dir=runs --output=m7-fixture notebooks/m7/01_bundle_export_and_parity.ipynb
```

To inspect the qualified WAMM installation, set `PRISM_M7_WAMM_INSTALL_DIR` to its installation root, which contains `current` and `generations/`. Use an absolute path or a path relative to `ML/`. This mode reads the existing export and matches it to the recorded generation and digests without requiring the original dataset.

```powershell
$env:PRISM_M7_WAMM_INSTALL_DIR = 'runs/m7-200-wamm-install'
..\.venv\Scripts\python.exe -m nbconvert --to notebook --execute --ExecutePreprocessor.timeout=300 --output-dir=runs --output=m7-wamm notebooks/m7/01_bundle_export_and_parity.ipynb
```

Set the same environment variable before starting JupyterLab to use WAMM mode interactively. Keep the executed copies under `runs/`. [Replay the qualified WAMM installation](../../docs/PHASE_M7_QUALIFICATION.md#replay-the-clean-installation)

## Phase notebook status

| Phase | Companion |
| --- | --- |
| M1 | Three available lessons listed above |
| M2 | Pending — splits, pilot budget and shared preprocessing |
| M3 | [Binary milestone inputs](m3/01_binary_milestone_inputs.ipynb), [Binary Logistic Regression](m3/02_binary_logistic_regression.ipynb), [Binary Decision Tree](m3/03_binary_decision_tree.ipynb), [Binary ANN](m3/04_binary_ann.ipynb), and [WAMM qualification](m3/05_three_model_milestone.ipynb) |
| M4 | Available — [Multiclass Logistic Regression](m4/01_multiclass_logistic_regression.ipynb), [Multiclass Decision Tree](m4/02_multiclass_decision_tree.ipynb), and [Multiclass ANN with gradient descent and Adam](m4/03_multiclass_ann.ipynb) |
| M5 | [Four controlled studies](m5/01_controlled_studies.ipynb) |
| M6 | [Validation selection and held-out benchmarking](m6/01_selection_and_benchmarking.ipynb) |
| M7 | [Bundle export, held-out samples and offline parity](m7/01_bundle_export_and_parity.ipynb) |

Run fixture examples without private datasets. When displaying real measurements, identify the local run and its recorded configuration.
