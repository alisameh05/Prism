# Prism ML teaching notebooks

Use the command in the [ML README](../README.md) to test and prepare data. The notebooks call the same functions on small inert fixtures and provide optional aggregate views of an existing M1 run.

## Start JupyterLab

From the repository root, install the optional extra into the shared project environment and start JupyterLab from `ML/`.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[notebooks]"
.\.venv\Scripts\python.exe -c "import IPython, ipykernel, matplotlib"
Set-Location .\ML
..\.venv\Scripts\python.exe -m jupyterlab
```

For an existing uv environment with no pip module, use `uv pip install -e ".[notebooks]"` from the root. Choose the Python 3 kernel from that same environment. Each notebook can be opened on its own and run top to bottom with **Restart Kernel and Run All Cells**.

## Lessons

1. [Dataset verification and cleaning](m1/01_dataset_verification_and_cleaning.ipynb) compares archive hashes, inspects a read-only fixture schema, round-trips the label map, and reconciles cleaning totals.
2. [Exploratory data analysis](m1/02_exploratory_data_analysis.ipynb) compares the source and retained populations, then plots class shares, rejection reasons, lengths, and methods.
3. [Duplicate grouping and M2 handoff](m1/03_duplicate_grouping_and_m2_handoff.ipynb) traces signatures and components and tests complete, insufficient, and tampered fixture runs.

To view an existing grouped WAMM run, set `PRISM_M1_REPORT_DIR` before starting JupyterLab or edit `real_report_dir` in the first code cell. Use an absolute path or a path relative to `ML/`, such as `data/processed/m1-run-01`. The cells always run the fixture exercises. The selected run supplies aggregate tables and plots, and the third notebook streams file digests to verify its handoff. Use a completed grouped run with the new length histograms.

Keep the archive, database, and JSONL files local. Use the aggregate views for provenance, cleaning, and grouping feasibility. After M2 freezes membership, use training data for feature and preprocessing decisions, validation data for model selection, and the held-out test data for final evaluation. Clear all outputs and execution counts before committing notebook source.
