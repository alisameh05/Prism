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
