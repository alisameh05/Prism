# Prism ML teaching notebooks

Every phase from M1 through M7 delivers tested Python modules and at least one runnable companion notebook. Use the command in the [ML README](../README.md) to test and prepare data. The notebooks call the same functions on small inert fixtures and provide optional aggregate views of an existing M1 run.

## Start JupyterLab

From the repository root, install the optional extra into the shared project environment and start JupyterLab from `ML/`.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[notebooks]"
.\.venv\Scripts\python.exe -c "import IPython, ipykernel, matplotlib"
Set-Location .\ML
..\.venv\Scripts\python.exe -m jupyterlab
```

For an existing uv environment with no pip module, use `uv pip install -e ".[notebooks]"` from the root. Choose the Python 3 kernel from that same environment. Each notebook can be opened on its own and run top to bottom with **Restart Kernel and Run All Cells**.

## M1 lessons

1. [Dataset verification and cleaning](m1/01_dataset_verification_and_cleaning.ipynb) compares archive hashes, inspects a read-only fixture schema, round-trips the label map, and reconciles cleaning totals.
2. [Exploratory data analysis](m1/02_exploratory_data_analysis.ipynb) compares the source and retained populations, then plots class shares, rejection reasons, lengths, and methods.
3. [Duplicate grouping and M2 handoff](m1/03_duplicate_grouping_and_m2_handoff.ipynb) traces signatures and components and tests complete, insufficient, and tampered fixture runs.

To view an existing grouped WAMM run, set `PRISM_M1_REPORT_DIR` before starting JupyterLab or edit `real_report_dir` in the first code cell. Use an absolute path or a path relative to `ML/`, such as `data/processed/m1-run-01`. The cells always run the fixture exercises. The selected run supplies aggregate tables and plots, and the third notebook streams file digests to verify its handoff. Use a completed grouped run with the new length histograms.

Keep the archive, database, and JSONL files local. Use the aggregate views for provenance, cleaning, and grouping feasibility. After M2 freezes membership, use training data for feature and preprocessing decisions, validation data for model selection, and the held-out test data for final evaluation. Clear all outputs and execution counts before committing notebook source.

## M3 binary ANN lesson

The [binary ANN notebook](m3/04_binary_ann.ipynb) traces a ReLU forward pass and checks a gradient-descent update against the trainer. Run it with the built-in fixture or provide the M1 handoff, M2 frozen split, and qualified M2 pilot directories to report aggregate results for frozen validation.

The [three-model milestone notebook](m3/05_three_model_milestone.ipynb) works fixture predictions and compares false alarms and missed malicious requests on frozen WAMM validation. It reads the checked-in aggregate report by default. Set `PRISM_M3_MILESTONE_REPORT` to an absolute report path to inspect a replay. [Replay the WAMM run](../../docs/PHASE_M3_QUALIFICATION.md)

## Phase notebook status

| Phase | Companion |
| --- | --- |
| M1 | Three available lessons listed above |
| M2 | Pending — splits, pilot budget and shared preprocessing |
| M3 | [Binary milestone inputs](m3/01_binary_milestone_inputs.ipynb), [Binary Logistic Regression](m3/02_binary_logistic_regression.ipynb), [Binary Decision Tree](m3/03_binary_decision_tree.ipynb), [Binary ANN](m3/04_binary_ann.ipynb), and [WAMM qualification](m3/05_three_model_milestone.ipynb) |
| M4 | Available — [Multiclass Logistic Regression](m4/01_multiclass_logistic_regression.ipynb), [Multiclass Decision Tree](m4/02_multiclass_decision_tree.ipynb), and [Multiclass ANN with gradient descent and Adam](m4/03_multiclass_ann.ipynb) |
| M5 | Pending — optimizer, regularization and tree-depth experiments |
| M6 | Pending — validation selection and held-out benchmarking |
| M7 | Pending — bundle export, sample pack and parity fixtures |

Run fixture examples without private datasets. When displaying real measurements, identify the local run and its recorded configuration.
