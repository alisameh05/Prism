# Prism ML Workspace

Offline dataset verification, preparation, model training, and evaluation for Prism.

## Setup

From the repository root (`d:\Uni\Projects\Prism`), create or reuse `.venv` and install the shared `core` package in editable mode:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

Local archives (`ML/Dataset/`), prepared outputs (`ML/data/`), and training runs (`ML/runs/`) are Git-ignored and stay on your local machine.

## M1 Preparation Command

Run from `ML/`:

```powershell
..\.venv\Scripts\python.exe -m prism_ml prepare --archive .\Dataset\DS_Augmented_v2.db.xz --output-dir .\data\processed\m1-clean-01
```

### Generated Artifacts

- `dataset_receipt.json`: WAMM revision, expected and observed Git blob digests, archive SHA-256, resolved SQLite table and column mapping, and pre-cleaning label counts.
- `data_profile.json`: Input, retained, and rejected totals, per-class counts and shares before and after cleaning, request length summary, recognized HTTP methods, and partial-request count.
- `cleaning_report.json`: Reconciled totals, primary rejection reason counts (`null_request`, `non_text_request`, `blank_request`, `missing_label`, `unverified_label`), and vocabulary verification status.
- `labels.json`: Ordered `core.contracts.LabelMap` (`label_schema_version: 1`) with `normal` at index `0` and the remaining eight verified classes sorted by `class_id`.
- `cleaned_rows.jsonl`: Local UTF-8 JSON Lines file with deterministic `row_id`, original `request_text`, `source_label`, and `class_id`.

## Recovery

The command stages temporary extracted databases and intermediate files beside `--output-dir` and requires a fresh output path so previous runs are never overwritten. If preparation fails, temporary request data is discarded and a sanitized `failure_report.json` (`status`, `stage`, `reason`, `message`, `source_identity`) is written when the target path permits. Fix the underlying cause and re-run with a new `--output-dir`.

## Tests

Run the offline fixture test suite from `ML/`:

```powershell
..\.venv\Scripts\python.exe -m unittest discover -s tests
```
