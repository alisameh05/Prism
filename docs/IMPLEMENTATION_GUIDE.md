---
title: "Prism Remaining Implementation Guide"
status: active
created: "2026-11-29"
updated: "2026-12-02"
sources:
  - PRD.md
  - TRD.md
  - ARCHITECTURE.md
  - API.md
  - EXPERIENCE.md
  - DESIGN.md
  - ../Prism_Project_Requirements.pdf
---

# Prism Remaining Implementation Guide

[Current Baseline](#1-current-baseline--completed-work) · [Repository Layout](#2-target-repository-layout) · [Shared Foundation & D1–D10 Defaults](#3-phase-0--shared-foundation--d1d10-contract-defaults) · [Backend Phases (Track B)](#4-track-b--backend-implementation-phases) · [Model Training Phases (Track A)](#5-track-a--model-training--mathematical-experiment-phases) · [Integration & Frontend Wiring (Track I)](#6-track-i--parallel-synchronization-frontend-wiring--offline-rehearsal) · [Traceability Matrix](#7-traceability--acceptance-checklist)

This guide defines the remaining execution phases to take Prism from its completed Next.js frontend foundation (`web/`) to the December 12, 2026 offline academic demonstration. It is structured around **two independent parallel tracks**—**Track B (FastAPI Backend & SQLite Persistence)** and **Track A (Offline Dataset Preparation, From-Scratch NumPy Models & Mathematical Experiments)**—that share a single framework-independent Python/NumPy inference core (`core/`) and converge in **Track I (Integration, Frontend API Wiring & Offline Rehearsal)**.

All phases follow the scope and constraints in [PRD.md](PRD.md), [TRD.md](TRD.md), [ARCHITECTURE.md](ARCHITECTURE.md), [API.md](API.md), [EXPERIENCE.md](EXPERIENCE.md), [DESIGN.md](DESIGN.md), and the [course requirements PDF](../Prism_Project_Requirements.pdf).

---

## 1. Current Baseline & Completed Work

### What is already built (`web/`)

The Next.js App Router dashboard (`web/`) is implemented with all five primary pages, two detail routes, shared layout shell, accessibility floor, and Prism design tokens:

| Surface / Module | Existing files in `web/` | Current status |
| --- | --- | --- |
| Shared shell, model selector & status | `components/prism/app-shell.tsx`, `components/prism/shared-ui.tsx`, `components/prism/status-indicator.tsx`, `components/prism/chart-config.ts` | UI complete; reads mock model state |
| Page 1 — Overview (`/`) | `app/page.tsx`, `components/prism/overview-dashboard.tsx`, `lib/prism/overview-service.ts` | UI complete; backed by fixture adapter `getOverviewSnapshot()` |
| Page 2 — Live Traffic & Request History (`/traffic`) | `app/traffic/page.tsx`, `components/prism/traffic-dashboard.tsx`, `lib/prism/traffic-service.ts` | UI complete; backed by `trafficFixtures` |
| Request Detail (`/traffic/requests/[requestId]`) | `app/traffic/requests/[requestId]/page.tsx` | UI complete; resolves against `trafficFixtures` |
| Page 3 — Threat Analysis (`/threats`) | `app/threats/page.tsx`, `components/prism/threat-analysis.tsx`, `lib/prism/threat-service.ts` | UI complete; backed by `threatAlertFixtures` |
| Alert Detail (`/threats/alerts/[alertId]`) | `app/threats/alerts/[alertId]/page.tsx` | UI complete; resolves against `threatAlertFixtures` |
| Page 4 — Testing Lab (`/testing`) | `app/testing/page.tsx`, `components/prism/testing-lab.tsx`, `lib/testing-lab-mock.ts` | UI complete (Manual, Simulation, Bulk CSV); uses deterministic `mockTestingService` |
| Page 5 — Model Benchmark (`/benchmark`) | `app/benchmark/page.tsx`, `components/prism/benchmark-dashboard.tsx`, `lib/prism/benchmark-service.ts` | UI complete; returns `unavailable` development-mock state until `D7` evidence is installed |
| Next.js configuration | `next.config.mjs` | Security headers configured; `/api/v1/:path*` loopback proxy rewrite still to be added in Track I |

### Execution Topology

```mermaid
flowchart TD
    P0["Phase 0: Shared Core & D1-D10 Contract Lock\n(core/ + API.md updates)"]

    subgraph TrackB["Track B: Backend Workstream (backend/)"]
        B1["Phase B1: FastAPI Skeleton, Loopback Security & SQLite Schema"]
        B2["Phase B2: Bundle v1 Loader, Readiness & Mock/Trained Registry"]
        B3["Phase B3: Manual Prediction, Save Receipts & Operation Key Recovery"]
        B4["Phase B4: Automatic Simulation Coordinator & Server-Owned Lifecycle"]
        B5["Phase B5: CSV Validation, Bulk Analysis Coordinator & Subset Evaluation"]
        B6["Phase B6: History, Live Stream Cursor, Alerts, Overview & Threat Read APIs"]
        B7["Phase B7: Benchmark Evidence API & Confined Local File Downloads"]
        B1 --> B2 --> B3 --> B4 --> B5 --> B6 --> B7
    end

    subgraph TrackA["Track A: Model Training Workstream (ML/)"]
        M1["Phase M1: WAMM DS-Augmented-v2 Verification, Cleaning & Duplicate Grouping"]
        M2["Phase M2: Frozen 70/15/15 Splits, 25k Pilot & Shared Feature Pipeline Fitting"]
        M3["Phase M3: Binary Classification Learning Milestone (Normal vs. Malicious)"]
        M4["Phase M4: Multiclass From-Scratch Models (LR, Decision Tree, ANN)"]
        M5["Phase M5: Mathematical Experiments (GD vs. Adam, L2, Tree Depth, Loss Curves)"]
        M6["Phase M6: Validation Model Selection, Held-Out Test Benchmark & Timing Protocol"]
        M7["Phase M7: Bundle v1 Exporter, Sample Pack & Parity Fixture Generation"]
        M1 --> M2 --> M3 --> M4 --> M5 --> M6 --> M7
    end

    subgraph TrackI["Track I: Integration, Frontend Wiring & Offline Rehearsal"]
        I1["Phase I1: Bundle Handoff & Training-to-API Inference Parity Verification"]
        I2["Phase I2: Next.js Loopback Proxy & Frontend Service Adapter Replacement"]
        I3["Phase I3: Offline UJ-1 Demo Rehearsal & Release Documentation"]
        I1 --> I2 --> I3
    end

    P0 --> B1
    P0 --> M1
    M2 -. "Shared preprocessor.json & labels.json schema" .-> B2
    B7 --> I1
    M7 --> I1
```

---

## 2. Target Repository Layout

Following [AD-2](ARCHITECTURE.md#ad-2--shared-inference-core-and-an-offline-training-boundary-adopted) and [AD-4](ARCHITECTURE.md#ad-4--versioned-bundle-and-independent-readiness-adopted), use four top-level Python/artifact directories alongside the existing `web/` and `docs/` directories:

```text
Prism/
├── core/                         # Shared framework-independent Python/NumPy package (AD-2)
│   ├── __init__.py
│   ├── contracts.py              # Bundle v1 constants, schema versions, class map types
│   ├── request_parser.py         # Safe HTTP request line/header/body & endpoint parser
│   ├── features.py               # Deterministic NumPy feature extractor & fitted scaler/transformer
│   ├── models/
│   │   ├── __init__.py
│   │   ├── logistic_regression.py # Softmax / Sigmoid forward prediction from weights & bias
│   │   ├── decision_tree.py       # Array-based tree traversal from node arrays & leaf counts
│   │   └── ann.py                 # 1-hidden-layer ReLU + Softmax forward pass
│   ├── bundle_loader.py          # SHA-256 verification, allow_pickle=False loader, shape checks
│   └── metrics.py                # Shared evaluation formulas (Macro/Weighted F1, FPR, FNR, confusion matrix)
│
├── backend/                      # FastAPI application & SQLite persistence (Workstream B)
│   ├── __init__.py
│   ├── main.py                   # FastAPI app factory, startup reconciliation, host/origin middleware
│   ├── config.py                 # Loopback host/port, SQLite path, bundle path, mock mode flag, limits
│   ├── db/
│   │   ├── connection.py         # SQLite connection manager with PRAGMA foreign_keys = ON
│   │   ├── schema.sql            # DDL for requests, alerts, operation_keys, runs, run_items
│   │   └── repositories.py       # Transactional writes, commit-ordered cursor reads, aggregates
│   ├── services/
│   │   ├── registry.py           # Model, sample pack, storage, and evidence readiness service
│   │   ├── inference.py          # Unified inference wrapper (trained bundle or explicit dev mock)
│   │   ├── simulation.py         # Single active simulation background loop & state machine
│   │   ├── bulk.py               # CSV parser, row validator, batch runner & reference-label evaluator
│   │   └── evidence.py           # Benchmark revision matcher & confined evidence file resolver
│   ├── api/
│   │   ├── errors.py             # ApiError envelope handler & D10 status mappings
│   │   ├── routes_models.py      # GET /api/v1/models, GET /api/v1/readiness
│   │   ├── routes_predictions.py # POST /api/v1/predictions, GET /api/v1/operations/{operation_key}
│   │   ├── routes_simulation.py  # POST/GET/PATCH /api/v1/runs/simulation...
│   │   ├── routes_bulk.py        # POST /api/v1/bulk/validate, POST/GET /api/v1/runs/bulk...
│   │   ├── routes_records.py     # History search, Live Stream, Requests, Alerts, Overview, Threats
│   │   └── routes_benchmark.py   # GET /api/v1/benchmark, GET /api/v1/evidence/files/{file_id}
│   └── tests/                    # Contract, transactional rollback, replay, restart & parity tests
│
├── ML/                           # Offline workspace for Track A
│   ├── README.md                 # Setup, commands, evidence, and recovery
│   ├── notebooks/                # Required phase companions, indexed in notebooks/README.md
│   ├── Dataset/                  # Existing local WAMM downloads, ignored in Git
│   ├── data/                     # Prepared rows and split membership, ignored in Git
│   ├── runs/                     # Local run configuration, measurements, and results, ignored in Git
│   ├── prism_ml/                 # Importable Python package
│   │   ├── __main__.py           # Command-line entry point
│   │   ├── data_prep/            # M1 prepare workflow, WAMM adapter, and duplicate grouping
│   │   ├── splits.py             # M2 frozen grouped splits, pilot budget, and train-only feature fitting
│   │   ├── trainers/             # M3 binary milestone and M4 from-scratch trainers
│   │   │   ├── binary_milestone.py
│   │   │   ├── train_lr.py
│   │   │   ├── train_tree.py
│   │   │   └── train_ann.py
│   │   ├── experiments/          # M5 reproducible mathematics experiments
│   │   ├── evaluation.py         # M6 validation selection and held-out benchmark
│   │   └── export.py             # M7 bundle, samples, and parity evidence
│   └── tests/                    # Inert fixtures, numerical checks, and workflow tests
│
├── artifacts/                    # Installed local runtime artifacts (committed or generated at setup)
│   ├── bundle_v1/
│   │   ├── manifest.json
│   │   ├── preprocessor.json
│   │   ├── labels.json
│   │   ├── logistic_regression.npz
│   │   ├── decision_tree.npz
│   │   ├── ann.npz
│   │   ├── benchmark.json
│   │   └── evidence/             # Indexed experiment outputs, plots, notebooks/scripts, parity_fixtures.json
│   └── samples/
│       ├── sample-pack.json      # Held-out test samples with split provenance (B2.5 D2 schema)
│       └── demo_bulk.csv         # Demo CSV for Testing Lab rehearsal
│
├── web/                          # Existing Next.js dashboard
└── docs/                         # Specifications and this implementation guide
```

### How the ML modules fit together

Run the repeatable workflow through `python -m prism_ml` from `ML/`. The CLI verifies the source, runs preparation, publishes artifacts, and signals M2 readiness. The required M1–M7 [JupyterLab companions](../ML/notebooks/README.md) call the same Python functions with inert fixtures and read aggregate reports from local runs. Keep archives, extracted databases, prepared rows, and training runs in Git-ignored storage.

M1 verifies, cleans, and groups the source. M2 verifies the handoff, assigns whole groups to approximately 70/15/15 train, validation, and test partitions, proves class coverage in each, freezes validation and test membership, and fits preprocessing on training data. M3–M5 use reproducible examples and training modules to implement and study Logistic Regression, Decision Tree, and ANN with Python and NumPy. M6 selects configurations on validation data and evaluates the selected models on the common frozen test set. M7 verifies runtime parity and exports [bundle v1](API.md#model-bundle-v1) for the backend. Training and runtime reuse root `core/` for preprocessing, label validation, and forward prediction.

---

## 3. Phase 0 — Shared Foundation & D1–D10 Contract Defaults

**Owner:** Both workstreams together before independent Track A and Track B coding.

**Binds:** [AD-2](ARCHITECTURE.md#ad-2--shared-inference-core-and-an-offline-training-boundary-adopted), [AD-4](ARCHITECTURE.md#ad-4--versioned-bundle-and-independent-readiness-adopted), [TR-DATA-04](TRD.md#dataset-and-feature-pipeline), [TR-API-01–06](TRD.md#model-artifacts-and-api), [API Decision Register D1–D10](API.md#decision-register).

### 3.1 Shared `core/` Package Implementation

Build `core/` first with **zero dependencies on FastAPI, SQLite, Next.js, or training scripts** (only Python standard library and `numpy`):

1. **HTTP Request Parser (`core/request_parser.py`)**:
   - Safely parse raw `request_text` into `(method, endpoint, http_version, headers, body)` without throwing on malformed input.
   - If the request line cannot be parsed, return `method = "UNKNOWN"` and `endpoint = None` while keeping full raw `request_text` intact for feature extraction and evidence rendering ([EXPERIENCE.md](EXPERIENCE.md#request-detail)).
2. **Feature Extractor & Preprocessor (`core/features.py`)**:
   - Extract an ordered deterministic float64 feature vector `x` of length `F` from `request_text`:
     - Structural & length features: total request length, URL/endpoint length, body length, header count, parameter count (`?`/`&`/`=` tokens in URL and form body).
     - Method one-hot / category indicators (`GET`, `POST`, `PUT`, `DELETE`, `OTHER/UNKNOWN`).
     - Character distribution & entropy features: special character counts/ratios (`'`, `"`, `<`, `>`, `;`, `|`, `&`, `$`, `..`, `/`, `\`, `%`, `(`, `)`, `{`, `}`), digit ratio, uppercase ratio, URL-encoding `%XX` frequency, Shannon character entropy:
       $$H(x) = -\sum_{c} p(c) \log_2 p(c)$$
     - Optional lexical token / character n-gram or keyword frequency slots fitted on the training partition only.
   - Use `Preprocessor.fit(train_texts)` from `ML/`. Both `ML/` and `backend/` use `Preprocessor.transform(request_texts)` and `Preprocessor.from_dict(preprocessor_dict)` to apply the fitted representation.
   - Apply training-fitted z-score standardization ($\mu_{\text{train}}, \sigma_{\text{train}}$ with zero-variance guard $\sigma = 1$) so Logistic Regression and ANN receive well-conditioned inputs while Decision Tree thresholds operate on the same frozen feature vector ([RULE-2](PRD.md#rules), [TR-DATA-04](TRD.md#dataset-and-feature-pipeline)).
3. **Inference Forward Passes (`core/models/`)**:
   - `logistic_regression.py`: Load `weights` `[F, C]` and `bias` `[C]`; compute logits $z = xW + b$, numerically stable softmax $p_c = \frac{e^{z_c - \max z}}{\sum_j e^{z_j - \max z}}$, predicted index $\arg\max_c p_c$, and confidence $\max_c p_c$.
   - `decision_tree.py`: Load `feature_index`, `threshold`, `left_child`, `right_child` `[N]`, and `class_counts` `[N, C]`; traverse from root node `0` (`x[feature_index[i]] <= threshold[i]` goes to `left_child[i]`, else `right_child[i]`) until leaf (`left_child[i] == -1`); derive class probabilities from `class_counts[leaf] / sum(class_counts[leaf])`.
   - `ann.py`: Load `hidden_weights` `[F, H]`, `hidden_bias` `[H]`, `output_weights` `[H, C]`, `output_bias` `[C]`; compute $h = \max(0, x W_1 + b_1)$, logits $z = h W_2 + b_2$, and numerically stable softmax probabilities.

### 3.2 Concrete Default Resolutions for Open API Decisions (`D1`–`D10`)

To unblock immediate implementation, use the following concrete wire contracts and sync them into [API.md](API.md):

| Decision | Concrete Default Specification |
| --- | --- |
| **D1 — Tracked submissions, save receipts & recovery** | Extend `POST /api/v1/predictions` request body with optional `operation_key` (string, `8..128` URL-safe chars), `expected_model_version` (string), and `expected_source` (`"trained"` \| `"mock"`). Extend `200` response with `save_receipt`: `{ "save_status": "saved" \| "failed" \| "unresolved", "request_id": "req_..." \| null, "alert_id": "alt_..." \| null, "operation_key": "..." \| null }`. Add `GET /api/v1/operations/{operation_key}` returning `{ "operation_key", "kind": "prediction" \| "simulation_start" \| "bulk_start", "state": "active" \| "committed" \| "failed_uncommitted" \| "interrupted", "retry_eligible": boolean, "result": ... }`. Input identity comparison hashes normalized `(model_id, request_text)`. |
| **D2 — Simulation routes, state machine & sample pack** | Routes: `POST /api/v1/runs/simulation` (body: `{ "operation_key", "model_id", "expected_model_version", "expected_source", "requests_per_second" }`), `GET /api/v1/runs/simulation/current` (returns active or most recent simulation run), `GET /api/v1/runs/simulation/{run_id}`, and `PATCH /api/v1/runs/simulation/{run_id}` (body: `{ "action": "pause" \| "resume" \| "stop" \| "set_speed", "requests_per_second"?: number }`). State tokens: `"starting"`, `"running"`, `"pausing"`, `"paused"`, `"stopping"`, `"stopped"`, `"completed"`, `"interrupted"`, `"failed"`. Speed bounds: `0.5` to `10.0` req/s (default `2.0`). |
| **D3 — CSV validation, staging & bulk execution** | Routes: `POST /api/v1/bulk/validate` (`multipart/form-data` with `file` or `text/csv` body) validates and stages valid rows in SQLite/temp store under a `staging_id` (TTL 30 minutes, cleaned on new stage or completion) and returns `{ "staging_id", "file_name", "data_records", "usable_records", "rejected_records", "rejections": [{ "record_number", "reason" }], "label_coverage": { "eligible_count", "unrecognized_count", "absent_count" } }`. `POST /api/v1/runs/bulk` starts the batch with `{ "operation_key", "staging_id", "model_id", "expected_model_version", "expected_source" }`. `GET /api/v1/runs/bulk/{run_id}` returns run status, counters, observed aggregates, labeled-subset evaluation, and paginated item outcomes (`?page=1&page_size=50`). |
| **D4 — History, Live Stream, Request & Alert detail routes** | Routes: `POST /api/v1/requests/query` (POST body keeps free-text `search` out of URLs per [AD-1](ARCHITECTURE.md#ad-1--single-local-browser-origin-adopted) / [TR-PLAT-04](TRD.md#runtime-platform); supports filters `from_ts`, `to_ts`, `mode`, `model_id`, `verdict`, `category`, `provider`, `run_id`, `sort_by`: `"timestamp"` \| `"confidence"` \| `"inference_time_ms"`, `sort_order`: `"asc"` \| `"desc"`, `page`, `page_size`), `GET /api/v1/traffic/live` (`?run_id=...&after_commit_seq=...&limit=50`), `GET /api/v1/requests/{request_id}`, `GET /api/v1/alerts` (query filters: `from_ts`, `to_ts`, `category`, `endpoint`, `include_unknown_endpoint`, `provider`, `run_id`, `page`, `page_size`), `GET /api/v1/alerts/{alert_id}`. |
| **D5 — Pagination & live catch-up cursor** | Offset pagination for tables (`page` 1-based, default `page_size = 25`, max `100`), returning `{ "rows": [...], "matching_count": int, "page": int, "page_size": int, "total_pages": int }`. Tie-break sort by `commit_seq DESC` (or `id ASC`). Live Stream uses monotonic integer `commit_seq` on saved requests so display-pause catch-up (`after_commit_seq`) never misses late commits regardless of analyzed timestamp. |
| **D6 — Readiness, Overview & Threat Analysis aggregates** | `GET /api/v1/readiness` returns independent health for `service`, `storage`, `sample_pack`, `models`, `benchmark_evidence`, and `active_simulation`. `GET /api/v1/overview` (`?from_ts=...&to_ts=...&provider=...&selected_model_id=...`) returns readiness, scoped prediction counts, malicious share, mean inference duration + sample count, time bins, category distribution, recent 5 alerts, and the selected model's benchmark snapshot. `GET /api/v1/threats/summary` returns scoped alert totals, distinct categories, unknown-endpoint count, time bins, category ranks, and endpoint ranks matching `GET /api/v1/alerts`. |
| **D7 — Benchmark evidence & confined file downloads** | The backend verifies the installed [Benchmark Artifact v1](schemas/benchmark-artifact-v1.schema.json). The [API v1 schema](schemas/api-v1.schema.json) defines the normalized Benchmark response and public file index, the selected-model Overview section, and download headers and errors. Use the [B7 backend handoff](PHASE_B7_HANDOFF.md) to exercise the three reads with a reproducible bundle. |
| **D8 — CSV dialect, headers & laptop limits** | Standard RFC 4180 UTF-8 CSV (BOM stripped). Required request column: `Full_HTTP_Request` (also accept aliases `request`, `raw_request`, `http_request` for compatibility with current `TestingLab` fixtures). Optional label column: `Label` (aliases `label`, `reference_label`, `class`), mapped case-insensitively via `labels.json` (`source_labels`, `class_id`, `display_label`, plus binary aliases `legitimate`/`normal` in binary mode). Limits: max request text `64 KiB`, max CSV upload `5 MiB` and `1,000` data rows, simulation speed `0.5..10.0` req/s, 1 Uvicorn worker with sequential/bounded async inference batching. |
| **D9 — Bundle v1 JSON & NumPy array rules** | Exact JSON schemas for `manifest.json`, `preprocessor.json`, `labels.json`, and `benchmark.json` (defined in Section 5.7 below). All `.npz` arrays use `float64` for weights/biases/thresholds and `int64` for tree node indices/class counts, checked for finite values (`np.all(np.isfinite(...))`) and loaded with `np.load(path, allow_pickle=False)`. I1 uses `rtol=1e-6, atol=1e-6` on feature vectors and an absolute tolerance of `1e-6` on confidence. It compares model identity, source and class fields exactly. [I1 parity verification](#phase-i1-bundle-handoff--training-to-api-inference-parity-verification) |
| **D10 — Error status codes & validation precedence** | Keep `ApiError` envelope `{ "error": { "code": "...", "message": "..." } }`. Precedence: transport/origin (`403 ORIGIN_FORBIDDEN`, `400 INVALID_JSON`) → schema/input (`422 INVALID_INPUT`, `422 UNKNOWN_MODEL`, `413 PAYLOAD_TOO_LARGE`) → operation key/revision (`409 OPERATION_KEY_CONFLICT`, `409 MODEL_REVISION_MISMATCH`, `409 RUN_ALREADY_ACTIVE`, `409 INVALID_RUN_TRANSITION`) → readiness (`503 MODEL_UNAVAILABLE`, `503 SAMPLE_PACK_UNAVAILABLE`, `503 EVIDENCE_UNAVAILABLE`) → runtime (`404 RECORD_NOT_FOUND`, `500 PREDICTION_FAILED`, `500 STORAGE_FAILED`). Reject unknown fields on mutation requests (`extra="forbid"` in Pydantic). |

---

## 4. Track B — Backend Implementation Phases

Track B can start immediately after Phase 0 using deterministic development mock artifacts or a synthetic test bundle while Track A prepares WAMM data and trains the models.

### Phase B1: FastAPI Skeleton, Loopback Security & SQLite Persistence Foundation

- **Goal:** Stand up the single-worker FastAPI service (`backend/`) bound to loopback (`127.0.0.1:8000`) with host/origin guards, error envelope handling, and the SQLite schema.
- **Requirements covered:** [AD-1](ARCHITECTURE.md#ad-1--single-local-browser-origin-adopted), [AD-5](ARCHITECTURE.md#ad-5--backend-owned-records-and-atomic-alert-linkage), [TR-PLAT-01–04](TRD.md#runtime-platform), [TR-STORE-01–02](TRD.md#analysis-and-persistence).
- **Implementation tasks:**
  1. Create `backend/config.py` reading environment variables (`PRISM_HOST=127.0.0.1`, `PRISM_PORT=8000`, `PRISM_ALLOWED_ORIGIN=http://127.0.0.1:3000`, `PRISM_DB_PATH`, `PRISM_BUNDLE_DIR`, `PRISM_SAMPLES_DIR`, `PRISM_ALLOW_MOCKS=false`).
  2. Add middleware in `backend/main.py` enforcing:
     - Loopback `Host` header check.
     - Browser `Origin` validation on `POST`, `PATCH`, `PUT`, `DELETE` (`403 ORIGIN_FORBIDDEN` on mismatch).
     - `Cache-Control: no-store` on all `/api/v1/` responses.
     - Safe logging sanitizer that strips `request_text`, CSV payloads, and absolute filesystem paths from exception logs and error responses.
  3. Create `backend/db/schema.sql` and `backend/db/connection.py`:
     - Execute `PRAGMA foreign_keys = ON;` and `PRAGMA journal_mode = WAL;` on every SQLite connection.
     - Tables:
       - `runs` (`run_id TEXT PRIMARY KEY`, `mode TEXT`, `state TEXT`, `model_id TEXT`, `model_version TEXT`, `source TEXT`, `bundle_id TEXT`, `input_source_json TEXT`, `effective_rps REAL`, `saved_count INTEGER`, `failed_count INTEGER`, `created_at TEXT`, `updated_at TEXT`, `failure_reason TEXT`).
       - `requests` (`commit_seq INTEGER PRIMARY KEY AUTOINCREMENT`, `request_id TEXT UNIQUE NOT NULL`, `analyzed_at TEXT NOT NULL`, `mode TEXT NOT NULL`, `model_id TEXT NOT NULL`, `model_version TEXT NOT NULL`, `source TEXT NOT NULL`, `class_id TEXT NOT NULL`, `class_label TEXT NOT NULL`, `classification TEXT NOT NULL`, `confidence REAL NOT NULL`, `inference_time_ms REAL NOT NULL`, `method TEXT`, `endpoint TEXT`, `request_text TEXT NOT NULL`, `reference_label TEXT`, `run_id TEXT REFERENCES runs(run_id)`).
       - `alerts` (`alert_id TEXT PRIMARY KEY`, `request_id TEXT UNIQUE NOT NULL REFERENCES requests(request_id) ON DELETE CASCADE`, `analyzed_at TEXT NOT NULL`, `category TEXT NOT NULL`, `endpoint TEXT`, `confidence REAL NOT NULL`, `mode TEXT NOT NULL`, `model_id TEXT NOT NULL`, `model_version TEXT NOT NULL`, `source TEXT NOT NULL`, `run_id TEXT REFERENCES runs(run_id)`).
       - `operation_keys` (`operation_key TEXT PRIMARY KEY`, `kind TEXT NOT NULL`, `input_hash TEXT NOT NULL`, `model_id TEXT NOT NULL`, `expected_model_version TEXT`, `expected_source TEXT`, `state TEXT NOT NULL`, `request_id TEXT REFERENCES requests(request_id)`, `alert_id TEXT REFERENCES alerts(alert_id)`, `run_id TEXT REFERENCES runs(run_id)`, `response_json TEXT`, `created_at TEXT NOT NULL`, `updated_at TEXT NOT NULL`).
       - `bulk_staging` and `run_items` (`item_id TEXT PRIMARY KEY`, `run_id TEXT NOT NULL REFERENCES runs(run_id)`, `record_number INTEGER NOT NULL`, `validation_status TEXT`, `validation_reason TEXT`, `inference_status TEXT`, `save_status TEXT`, `request_id TEXT REFERENCES requests(request_id)`, `alert_id TEXT REFERENCES alerts(alert_id)`, `reference_label TEXT`, `mapped_reference_class_id TEXT`, `eval_eligible INTEGER`, `prediction_json TEXT`, `UNIQUE(run_id, record_number)`).
  4. Implement startup reconciliation in `backend/main.py`: before accepting requests, transition any `operation_keys` or `runs` left in nonterminal states (`active`, `starting`, `running`, `pausing`, `stopping`) from a prior crash/restart to `interrupted` ([AD-7](ARCHITECTURE.md#ad-7--runs-have-a-server-owned-lifecycle-adopted), [TR-RUN-05](TRD.md#analysis-and-persistence)).
- **Verification gate:** Unit tests verify `PRAGMA foreign_keys` is active, uniqueness constraints prevent duplicate alerts per `request_id`, startup reconciliation marks nonterminal rows `interrupted`, and non-loopback origins are rejected on mutations.

### Phase B2: Bundle v1 Loader, Readiness Registry & Inference Service

- **Goal:** Load and validate `artifacts/bundle_v1/` at startup without retraining, expose `GET /api/v1/models` and `GET /api/v1/readiness`, and wrap `core/` inference.
- **Requirements covered:** [AD-2](ARCHITECTURE.md#ad-2--shared-inference-core-and-an-offline-training-boundary-adopted), [AD-4](ARCHITECTURE.md#ad-4--versioned-bundle-and-independent-readiness-adopted), [TR-API-01–02](TRD.md#model-artifacts-and-api), [RULE-5](PRD.md#rules), [RULE-6](PRD.md#rules).
- **Implementation tasks:**
  1. In `core/bundle_loader.py` and `backend/services/registry.py`, validate `manifest.json`, `preprocessor.json`, `labels.json`, and each model's `.npz` file:
     - Verify `bundle_schema_version == 1`, SHA-256 digests of every file, class ordering, and required NumPy array names, shapes (`[F, C]`, `[N]`, `[F, H]`, etc.), dtypes, and finite values using `allow_pickle=False`.
     - If `preprocessor.json` or `labels.json` is missing or corrupt, mark all three models `unavailable` with a specific reason.
     - If a single model's `.npz` fails validation or is missing, disable only that model (`status: "unavailable", model_version: null, source: null`) while keeping valid models `ready` ([TR-API-02](TRD.md#model-artifacts-and-api)).
     - Support explicit mock mode only when `PRISM_ALLOW_MOCKS=true` in development, labeling `source: "mock"` and `model_version: "mock-..."`.
  2. Implement `GET /api/v1/models` conforming to `#/$defs/ModelDiscovery` in [API.md](API.md#json-schemas) and `GET /api/v1/readiness` reporting `service`, `storage`, `sample_pack`, `models`, and `benchmark_evidence`.
  3. Implement `backend/services/inference.py` calling `core.features` and `core.models` and measuring `inference_time_ms` using `time.perf_counter()` across preprocessing + prediction only (excluding HTTP and SQLite I/O per [TR-EVAL-04](TRD.md#evaluation-and-evidence)).
- **Verification gate:** Contract tests verify `GET /api/v1/models` with all three ready, with one corrupted `.npz` (only that model unavailable), and with corrupted `preprocessor.json` (all models unavailable while `/api/v1/readiness` and history routes stay up).

### Phase B3: Manual Prediction Endpoint, Atomic Alert Write & Operation Key Recovery

- **Goal:** Implement `POST /api/v1/predictions` and `GET /api/v1/operations/{operation_key}` with idempotent replay protection and atomic request + alert persistence.
- **Requirements covered:** [AD-5](ARCHITECTURE.md#ad-5--backend-owned-records-and-atomic-alert-linkage), [AD-6](ARCHITECTURE.md#ad-6--extend-prediction-v1-with-a-recoverable-save-receipt-adopted), [TR-API-03–05](TRD.md#model-artifacts-and-api), [TR-RUN-01](TRD.md#analysis-and-persistence), [TR-STORE-01–02](TRD.md#analysis-and-persistence).
- **Implementation tasks:**
  1. When `POST /api/v1/predictions` receives an `operation_key`:
     - Look up `operation_key` in `operation_keys` **before** checking current model readiness ([AD-6](ARCHITECTURE.md#ad-6--extend-prediction-v1-with-a-recoverable-save-receipt-adopted)).
     - If `input_hash` differs from `(model_id, request_text)`, return `409 OPERATION_KEY_CONFLICT`.
     - If `state == "committed"`, return the stored committed prediction response and IDs immediately (even if the active model bundle has changed since).
     - If `state == "active"`, return `409 OPERATION_IN_PROGRESS`.
     - For new work or eligible retries (`state in ("failed_uncommitted", "interrupted")`), verify `expected_model_version` and `expected_source` against the currently loaded model (`409 MODEL_REVISION_MISMATCH` on mismatch), then reserve the key as `active`.
  2. Run inference via `backend/services/inference.py` **outside** the SQLite write transaction.
  3. Open a short SQLite `IMMEDIATE` transaction:
     - Insert into `requests`.
     - If `classification == "malicious"`, insert into `alerts` with `category = class_label`. If `classification == "normal"`, insert zero alerts.
     - Update `operation_keys` to `state = "committed"` with `request_id`, `alert_id`, and serialized response.
     - Commit atomically.
  4. If inference succeeds but the SQLite commit raises an error, roll back, update `operation_keys` (if reachable) to `failed_uncommitted`, and return `200` with the prediction fields plus `save_receipt: { "save_status": "failed", "request_id": null, "alert_id": null }` so the user sees `"Prediction complete. Result could not be saved."` without bogus record links ([EXPERIENCE.md](EXPERIENCE.md#manual-analysis), [TR-API-04](TRD.md#model-artifacts-and-api)).
- **Verification gate:** Force a simulated database failure mid-commit and verify zero partial rows or orphan alerts exist; replay a committed `operation_key` after rotating the bundle revision and confirm the original saved result and IDs return without re-running inference.

### Phase B4: Automatic Simulation Coordinator & Server-Owned Lifecycle

- **Goal:** Implement background simulation streaming from `artifacts/samples/sample-pack.json` with `Start`, `Pause`, `Resume`, `Stop`, and speed adjustment (`0.5..10.0` req/s).
- **Requirements covered:** [AD-7](ARCHITECTURE.md#ad-7--runs-have-a-server-owned-lifecycle-adopted), [TR-RUN-02](TRD.md#analysis-and-persistence), [TR-RUN-05](TRD.md#analysis-and-persistence).
- **Implementation tasks:**
  1. Validate `sample-pack.json` using the shared B2.5 validator at startup, on fresh `GET /api/v1/readiness`, and before simulation start (`schema_version: 1`, canonical `sample_pack_id` digest, matching `dataset_revision` and `split: "test"` / `split_id`, unique `sample_id`s, installed label-map `class_id`s with both `normal` and malicious coverage, and nonblank valid UTF-8 `request_text` within the shared 65,536-byte ceiling). If missing or invalid, report/return `503 SAMPLE_PACK_UNAVAILABLE`.
  2. Implement `POST /api/v1/runs/simulation`:
     - Apply `operation_key` replay protection so a lost start response can be recovered via `GET /api/v1/operations/{operation_key}` or `GET /api/v1/runs/simulation/current`.
     - Reject start with `409 RUN_ALREADY_ACTIVE` if a nonterminal simulation already exists.
     - Persist the `runs` row with locked `model_id`, `model_version`, `source`, `bundle_id`, and `input_source_json` before scheduling the first sample.
  3. Implement the async background loop in `backend/services/simulation.py`:
     - Schedule one sample every `1.0 / effective_rps` seconds.
     - On each item: run inference outside transaction, then commit `requests` + conditional `alerts` + `run_items` + incremented `saved_count` in one SQLite transaction. Distinguish inference failures from storage failures in `failed_count`.
     - Handle `PATCH /api/v1/runs/simulation/{run_id}` transitions:
       - `pause`: enter `pausing`, wait for any in-flight item to finish and commit, then transition to `paused`.
       - `resume`: transition `paused` → `running` from the next unscheduled sample index.
       - `stop`: enter `stopping`, settle in-flight item, transition to `stopped`.
       - `set_speed`: update `effective_rps` for future scheduling intervals.
       - Reject controls on terminal states (`stopped`, `completed`, `interrupted`, `failed`) with `409 INVALID_RUN_TRANSITION`.
- **Verification gate:** Test start, speed change, pause (settling in-flight item), resume, stop, sample exhaustion (`completed`), browser reload reconnection (`GET /api/v1/runs/simulation/current`), and backend restart reconciliation (`interrupted`).

### Phase B5: CSV Validation, Bulk Analysis Coordinator & Labeled-Subset Evaluation

- **Goal:** Implement local CSV validation/staging, batch execution, and post-inference evaluation on rows with valid mapped reference labels.
- **Requirements covered:** [AD-7](ARCHITECTURE.md#ad-7--runs-have-a-server-owned-lifecycle-adopted), [AD-8](ARCHITECTURE.md#ad-8--keep-observed-activity-label-based-evaluation-and-evidence-distinct-adopted), [TR-RUN-03–05](TRD.md#analysis-and-persistence).
- **Implementation tasks:**
  1. Implement `POST /api/v1/bulk/validate`:
     - Enforce file size limit (`5 MiB`) and data row limit (`1,000` rows). Count CSV header as record `1` and multiline quoted fields as a single record ([TR-RUN-03](TRD.md#analysis-and-persistence)).
     - Require `Full_HTTP_Request` (or accepted alias). Reject header-only files or files with zero usable rows (`422 INVALID_INPUT`).
     - Record per-row rejection reasons by original CSV record number for blank request cells.
     - Map optional `Label` column values against the installed `labels.json` (`class_id`, `display_label`, `source_labels`). Keep rows with missing or unrecognized reference labels eligible for inference, marking `eval_eligible = 0` with reason.
     - Persist staged rows and return `staging_id` + validation summary.
  2. Implement `POST /api/v1/runs/bulk` and `GET /api/v1/runs/bulk/{run_id}`:
     - Process usable rows sequentially in bounded async chunks so read and control endpoints stay responsive.
     - Pass **only** `request_text` to `inference.py` (never pass reference labels to inference per [AD-2](ARCHITECTURE.md#ad-2--shared-inference-core-and-an-offline-training-boundary-adopted), [TR-RUN-03](TRD.md#analysis-and-persistence)).
     - Commit each row's `requests` record, conditional `alerts` record, and `run_items` outcome atomically.
     - Compute and return:
       - **Counters:** `data_records`, `rejected_at_validation`, `submitted_for_inference`, `predicted`, `failed_at_inference`, `saved`.
       - **Observed totals:** verdict and category counts over `predicted` rows (`verdict_denominator = predicted`).
       - **Labeled-subset evaluation:** accuracy, macro F1 (naming included classes), and per-class reference support over rows where `inference_status == "succeeded"` and `eval_eligible == 1`, using `core/metrics.py`. Return `"N/A"` (`null`) when `eligible_for_evaluation == 0`.
- **Verification gate:** Exercise malformed CSV, header-only CSV, quoted multiline HTTP request CSV, mixed valid/blank rows, partially labeled CSV, and completely unlabeled CSV.

### Phase B6: History Search, Live Stream Cursor, Alerts, Overview & Threat Analysis Queries

- **Goal:** Provide all backend-owned read models, filters, pagination, and drill-down scopes for Overview, Live Traffic & Request History, Threat Analysis, Request Detail, and Alert Detail.
- **Requirements covered:** [AD-5](ARCHITECTURE.md#ad-5--backend-owned-records-and-atomic-alert-linkage), [AD-8](ARCHITECTURE.md#ad-8--keep-observed-activity-label-based-evaluation-and-evidence-distinct-adopted), [TR-STORE-03](TRD.md#analysis-and-persistence), [TR-UI-02–04](TRD.md#dashboard-and-accessibility).
- **Implementation tasks:**
  1. Create SQLite indexes on `requests(analyzed_at DESC, commit_seq DESC)`, `requests(mode, model_id, classification, class_label)`, `requests(run_id, commit_seq DESC)`, and `alerts(analyzed_at DESC, category, endpoint)`.
  2. Implement `POST /api/v1/requests/query` (Request History search by `request_text` or `endpoint` via parameterized `LIKE` / `INSTR`, plus date range, mode, model, verdict, category, provider, run scope, sorting, and pagination).
  3. Implement `GET /api/v1/traffic/live` using `commit_seq` cursor so Live Stream display pause can report `waiting_count` and catch up in exact commit order when resumed.
  4. Implement `GET /api/v1/requests/{request_id}` and `GET /api/v1/alerts/{alert_id}` resolving by opaque ID independently of active table filters or current model selection ([TR-STORE-03](TRD.md#analysis-and-persistence)).
  5. Implement `GET /api/v1/overview` and `GET /api/v1/threats/summary` + `GET /api/v1/alerts` using shared time-range, provider (`trained` default when mixed), and run filter helpers so every summary count, time bin, category bar, and endpoint row matches its drill-down table count.
- **Verification gate:** Verify timestamp tie-breaking, late commit visibility on Live Stream cursor, `Endpoint unknown` filtering in Threat Analysis, and Alert-to-Request lookup when Traffic filters exclude the request.
- **Backend handoff:** [B6 acceptance and I2 interaction examples](PHASE_B6_HANDOFF.md).

### Phase B7: Benchmark Evidence API & Confined Local File Downloads

- **Goal:** Serve `GET /api/v1/benchmark` with strict revision matching against installed models and `GET /api/v1/evidence/files/{file_id}` with path-confined file downloads.
- **Requirements covered:** [AD-4](ARCHITECTURE.md#ad-4--versioned-bundle-and-independent-readiness-adopted), [AD-8](ARCHITECTURE.md#ad-8--keep-observed-activity-label-based-evaluation-and-evidence-distinct-adopted), [TR-PLAT-04](TRD.md#runtime-platform), [TR-EVAL-06](TRD.md#evaluation-and-evidence), [TR-UI-06](TRD.md#dashboard-and-accessibility).
- **Backend contract:** Verify installed benchmark identity, preserve readable historical evidence, require comparable current validation results for a recommendation, and serve local attachments by indexed ID. Overview exposes the selected model's current held-out summary independently of the combined comparison. [Benchmark routes](API.md#benchmark-and-evidence-access) · [Overview](API.md#read-overview)
- **Verification gate:** Use the [B7 handoff](PHASE_B7_HANDOFF.md) to reproduce the synthetic Bundle v1 and check current, tied, historical, partial, identity-only and unavailable scenarios, including attachment bytes and safe file errors.

---

## 5. Track A — Model Training & Mathematical Experiment Phases

Track A runs in `ML/` and imports `core/` for shared preprocessing, label validation, and forward prediction.

### Phase M1: WAMM Dataset Verification, Cleaning & Duplicate Grouping

- **Python and notebook acceptance.** Verify the preparation modules with the three M1 lessons on dataset verification, cleaning, exploration and grouping.

- **Goal:** Verify the pinned WAMM `DS_Augmented_v2.db.xz` archive, audit labels, clean invalid rows, and group exact and near-duplicate HTTP requests before splitting.
- **Requirements covered:** [FR-1](PRD.md#features-and-requirements), [OQ-9](PRD.md#oq-9-dataset-and-training-budget), [AD-3](ARCHITECTURE.md#ad-3--frozen-data-splits-and-comparable-evidence-adopted), [TR-DATA-01](TRD.md#dataset-and-feature-pipeline), `AC-01`.

[#54](https://github.com/alisameh05/Prism/issues/54) established the cleaning baseline with 704,665 input and retained rows. [#55](https://github.com/alisameh05/Prism/issues/55) defines the grouped M2 handoff and [#88](https://github.com/alisameh05/Prism/issues/88) adds publisher-count provenance and the teaching workflow. Use the [ML README](../ML/README.md) for run commands, files, and recovery.

1. **Verify the archive.** Pin WAMM revision `2783eab560c4355f5976a57fc2e97a2e6c5c79a1` and Git blob `c139f63166eaa8337301285f9adf3cbb398660e7`. Compare the Git blob hash of the compressed bytes before extraction. Independently compute their SHA-256 for provenance. Stream the verified archive into temporary local storage and open the database read-only.
2. **Resolve the schema and labels.** The pinned archive contains `combined_data(col1 TEXT, col2 TEXT)` with `col1` holding the logical `Full_HTTP_Request` and `col2` holding the logical `Label`. All 704,665 rows are data. The adapter can also discover a single table with both logical names declared directly, as used by some fixtures. Use the verified database as the source for measured counts and record the publisher's nine counts and the observed-minus-published deltas in the receipt. Preserve exact strings such as `000 - Normal`, `88 - OS Command Injection`, and `248 - Command Injection`. Put `normal` at index zero, sort the remaining stable class IDs, and validate the map using `core.contracts.LabelMap.from_dict`. [Pinned WAMM documentation](https://github.com/CyShield-Security-R-D/WAMM-Dataset-Repository/blob/2783eab560c4355f5976a57fc2e97a2e6c5c79a1/README.md#3-ds-augmented-v2--recommended)
3. **Clean and profile.** Stream records with their source row IDs. Count one primary rejection reason per excluded record and keep usable partial requests for exact matching. Reconcile input, retained, and rejected totals and report source and retained class counts, request lengths, recognized methods, and exact-only grouping fallbacks. Write aggregate evidence to `dataset_receipt.json`, `data_profile.json`, and `cleaning_report.json`. Write `labels.json` and local `cleaned_rows.jsonl` with stable row IDs, original request text, original labels, and class IDs. An unresolved label or a verified class with zero retained rows fails preparation.
4. **Group retained rows.** Hash the original text for exact matches. Use a separate, versioned structural signature for reliable HTTP structure, preserving original bodies, paths, query names and order, and header values. Link every row connected by either signature. Report repeated rows, near-duplicate groups, group sizes, mixed classes, identical-text label conflicts, and distinct groups per class. Retain and document conflicting labels in their shared group. Write `grouped_rows.jsonl` locally with a stable `group_id` on each row.

#### Run M1 locally

Install the root project in the local Python environment with `python -m pip install -e .` from the repository root. From `ML/`, run the compressed SQLite fixtures before preparing the verified archive into a fresh output directory.

```powershell
..\.venv\Scripts\python.exe -m unittest discover -s tests
..\.venv\Scripts\python.exe -m prism_ml prepare --archive .\Dataset\DS_Augmented_v2.db.xz --output-dir .\data\processed\m1-run-01
```

#### M1 verification and handoff to M2

Run the workflow on a compressed SQLite fixture first. Check successful output, source and class accounting, stable IDs, exact and structural matches, and safe failure behavior. Then inspect the real run's aggregate evidence. Require a matching archive digest, reconciled totals, coverage of every verified class, the documented handling of conflicts, and at least three distinct groups per class. Write `handoff.json` with `status: complete`, source identity, grouping rule version, and relative output names and digests only after these checks pass. Publish the staged result together. On failure, record a safe stage and reason and rerun into a fresh output directory after correcting the cause.

M2 starts from a complete handoff, verifies the grouped rows and label map against it, and uses whole `group_id`s. Three groups per class is an M1 feasibility check. M2 verifies that a group-disjoint assignment actually contains every class in each partition. Discuss evidence outside the ML workspace using aggregate reports and inert fixtures.

### Phase M2: Disjoint 70/15/15 Splits, 25k Pilot Budget & Shared Feature Fitting

- **Python and notebook acceptance.** Use the split, preprocessing and measurement modules to demonstrate disjoint groups, class coverage, training-only feature fitting and interpretation of a pilot budget report.

- **Goal:** Create frozen group-disjoint train/validation/test partitions, measure the 25,000-row pilot budget on the demo laptop, select the common training subset size, and fit `core/features.py` on training data only.
- **Requirements covered:** [OQ-9](PRD.md#oq-9-dataset-and-training-budget), [RULE-2](PRD.md#rules), [AD-2](ARCHITECTURE.md#ad-2--shared-inference-core-and-an-offline-training-boundary-adopted), [AD-3](ARCHITECTURE.md#ad-3--frozen-data-splits-and-comparable-evidence-adopted), [TR-DATA-02–04](TRD.md#dataset-and-feature-pipeline), `AC-01`, `AC-02`.
- **Implementation tasks:**
  1. In `ML/prism_ml/splits.py`, verify the completed M1 handoff and use a fixed recorded random seed (e.g., `seed = 42`) to perform stratified group splitting of `group_id`s into approximately **70% train / 15% validation / 15% test**:
     - Assert zero overlap of `group_id`s across `train`, `val`, and `test`.
     - Assert every verified class appears in all three splits.
     - Freeze `val_split_id` and `test_split_id` membership before any model tuning.
  2. Draw the ~25,000-row pilot subset from the `train` partition only, keeping whole `group_id`s and every verified class.
  3. Fit `core.features.Preprocessor` on the training subset and export `preprocessor.json` and `labels.json` (can be handed off early to Track B for Phase B2 testing).
  4. Time one baseline fit of Logistic Regression, Decision Tree, and ANN on the 25k pilot on the demo laptop, recording wall time and peak RAM (`tracemalloc` / process RSS). Grow or reduce the common training subset in stages to select the largest common subset where **each model fits within 30 minutes** and **peak RAM stays within 4 GiB** ([OQ-9](PRD.md#oq-9-dataset-and-training-budget), [TR-DATA-03](TRD.md#dataset-and-feature-pipeline)).
- **Verification gate:** Automated split test verifies `set(train_groups).isdisjoint(val_groups)`, `set(train_groups).isdisjoint(test_groups)`, `set(val_groups).isdisjoint(test_groups)`, 100% class coverage across splits, and produces `training_budget_log.json`.

### Phase M3: Stage 1 Binary Classification Learning Milestone

- **Python and notebook acceptance.** Use the binary training modules to trace a prediction and update, check gradients and inspect milestone results.

- **Goal:** Complete and record the mandatory Stage 1 binary classification milestone (`Normal` = `0` vs. `Malicious` = `1`) across the from-scratch formulations before final multiclass training.
- **Requirements covered:** [RULE-7](PRD.md#rules), [TR-ML-02](TRD.md#model-implementation), [TR-ML-03](TRD.md#model-implementation), PDF Section 5 (p. 7).
- **Implementation tasks:**
  1. Implement binary Logistic Regression in [train_binary_lr.py](../ML/prism_ml/trainers/train_binary_lr.py) using:
     - Linear logit $z = Xw + b$, sigmoid activation $\sigma(z) = \frac{1}{1 + e^{-z}}$, binary cross-entropy loss with L2 regularization:
       $$\mathcal{L}(w, b) = -\frac{1}{M}\sum_{i=1}^{M}\left[y_i \ln \hat{y}_i + (1 - y_i)\ln(1 - \hat{y}_i)\right] + \frac{\lambda}{2M}\|w\|_2^2$$
     - Analytical gradients $\frac{\partial \mathcal{L}}{\partial w} = \frac{1}{M}X^\top(\hat{y} - y) + \frac{\lambda}{M}w$ and $\frac{\partial \mathcal{L}}{\partial b} = \frac{1}{M}\sum_{i=1}^{M}(\hat{y}_i - y_i)$.
  2. Run binary Decision Tree and binary ANN verification on the pilot split and export `binary_milestone_evidence.json` documenting the progression from binary to multiclass classification.
- **Verification gate:** Finite-difference gradient check passes on binary Logistic Regression ($\|\nabla_{\text{analytical}} - \nabla_{\text{numerical}}\|_\infty < 10^{-5}$) and binary validation metrics are logged.

### Phase M4: Stage 2 Multiclass From-Scratch Models (Python & NumPy Only)

- **Python and notebook acceptance.** Provide a companion for each of Logistic Regression, Decision Tree and ANN. Call its trainer, explain its mathematics and verify parity after export and reload.

- **Goal:** Implement the three independent multiclass classifiers from scratch using Python and NumPy without scikit-learn, TensorFlow, or PyTorch learning code.
- **Requirements covered:** [FR-2](PRD.md#features-and-requirements), [RULE-1](PRD.md#rules), [TR-ML-01–05](TRD.md#model-implementation), `AC-03`–`AC-11`.
- **Implementation tasks:**
  1. **Model 1 — Multiclass Logistic Regression (`ML/prism_ml/trainers/train_lr.py`)** ([TR-ML-03](TRD.md#model-implementation), `AC-03`, `AC-06`, `AC-07`, `AC-09`):
     - Weights $W \in \mathbb{R}^{F \times C}$, bias $b \in \mathbb{R}^{C}$, logits $Z = XW + b$, softmax probabilities $P = \text{softmax}(Z)$.
     - Multiclass cross-entropy loss with L2 penalty (excluding bias $b$):
       $$\mathcal{L}(W, b) = -\frac{1}{M}\sum_{i=1}^{M}\sum_{c=1}^{C} Y_{ic} \ln P_{ic} + \frac{\lambda}{2M}\|W\|_F^2$$
     - Optional class-weighted loss support $w_c$ for imbalance experiments.
     - Analytical gradients: $\nabla_W \mathcal{L} = \frac{1}{M}X^\top (P - Y) + \frac{\lambda}{M}W$, $\nabla_b \mathcal{L} = \frac{1}{M}\mathbf{1}^\top (P - Y)$.
     - Batch / mini-batch Gradient Descent optimizer recording per-epoch training and validation loss.
  2. **Model 2 — Decision Tree (`ML/prism_ml/trainers/train_tree.py`)** ([TR-ML-04](TRD.md#model-implementation), `AC-04`, `AC-06`, `AC-10`):
     - Shannon entropy at node $S$:
       $$H(S) = -\sum_{c=1}^{C} p_c \log_2 p_c \quad \text{where } p_c = \frac{\text{count}_c(S)}{|S|}$$
     - Information gain for split on feature $j$ at threshold $\tau$:
       $$\text{IG}(S, j, \tau) = H(S) - \left(\frac{|S_L|}{|S|}H(S_L) + \frac{|S_R|}{|S|}H(S_R)\right)$$
     - Recursive greedy partitioning over candidate quantile/midpoint thresholds with stopping rules: `max_depth`, `min_samples_split`, pure node ($H(S) = 0$), or $\text{IG} \le 0$.
     - Flatten the fitted tree into the exact bundle v1 arrays (`feature_index`, `threshold`, `left_child`, `right_child`, `class_counts` `[N, C]` with root at `0` and leaves at `-1`).
  3. **Model 3 — Artificial Neural Network (`ML/prism_ml/trainers/train_ann.py`)** ([TR-ML-05](TRD.md#model-implementation), `AC-05`, `AC-06`, `AC-07`, `AC-08`, `AC-09`, `AC-11`):
     - 1-hidden-layer fully connected architecture ($F \to H \to C$) matching bundle v1 (`hidden_weights` $W_1 \in \mathbb{R}^{F \times H}$, `hidden_bias` $b_1 \in \mathbb{R}^{H}$, `output_weights` $W_2 \in \mathbb{R}^{H \times C}$, `output_bias` $b_2 \in \mathbb{R}^{C}$), He initialization $W_1 \sim \mathcal{N}(0, \sqrt{2/F})$, Xavier initialization $W_2 \sim \mathcal{N}(0, \sqrt{1/H})$.
     - Forward pass: $Z_1 = XW_1 + b_1$, $A_1 = \text{ReLU}(Z_1) = \max(0, Z_1)$, $Z_2 = A_1 W_2 + b_2$, $P = \text{softmax}(Z_2)$.
     - Manual backpropagation via chain rule:
       $$\delta_2 = \frac{1}{M}(P - Y), \quad \nabla_{W_2}\mathcal{L} = A_1^\top \delta_2 + \frac{\lambda}{M}W_2, \quad \nabla_{b_2}\mathcal{L} = \sum_i \delta_{2,i}$$
       $$\delta_1 = (\delta_2 W_2^\top) \odot \mathbb{I}(Z_1 > 0), \quad \nabla_{W_1}\mathcal{L} = X^\top \delta_1 + \frac{\lambda}{M}W_1, \quad \nabla_{b_1}\mathcal{L} = \sum_i \delta_{1,i}$$
     - From-scratch implementations of both **Gradient Descent** and **Adam optimizer** ($m_t = \beta_1 m_{t-1} + (1-\beta_1)g_t$, $v_t = \beta_2 v_{t-1} + (1-\beta_2)g_t^2$, bias-corrected $\hat{m}_t, \hat{v}_t$, parameter update $\theta_t = \theta_{t-1} - \alpha \frac{\hat{m}_t}{\sqrt{\hat{v}_t} + \epsilon}$).
- **Verification gate:** Unit tests verify numerical vs. analytical gradients for both LR and ANN ($\epsilon = 10^{-6}$), verify Decision Tree split gain on a hand-computed toy fixture, and verify exported forward passes match `core/models/` bit-for-bit.

### Phase M5: Reproducible Mathematical Experiments

- **Python and notebook acceptance.** Run the Python experiment modules from notebooks to compare optimizers, regularization and tree depth. Plot the results and interpret each controlled comparison.

- **Goal:** Execute and export the required mathematical experiments for the Mathematical Foundations course and Model Benchmark page.
- **Requirements covered:** [FR-3](PRD.md#features-and-requirements), [SM-2](PRD.md#success-metrics), [OQ-10](PRD.md#oq-10-model-baselines-and-selection), [TR-EVAL-05](TRD.md#evaluation-and-evidence), `AC-07`–`AC-11`, `AC-20`, optional `AC-23`–`AC-24`.
- **Implementation tasks (`ML/prism_ml/experiments/`):**
  1. **Experiment 1 — Gradient Descent vs. Adam on ANN (Mandatory):** Train ANN with identical seed, architecture, and L2 setting under vanilla Gradient Descent vs. Adam; export epoch-by-epoch training and validation loss curves, convergence speed, and validation macro F1.
  2. **Experiment 2 — With vs. Without Regularization (Mandatory):** Compare $\lambda = 0$ vs. $\lambda > 0$ (L2 regularization) on Logistic Regression and ANN; record training vs. validation loss gap and generalization on validation macro F1.
  3. **Experiment 3 — ANN Convergence & Training vs. Validation Loss (Mandatory):** Export full epoch loss curves and overfitting/underfitting observations across hidden widths / epochs.
  4. **Experiment 4 — Decision Tree Depth & Complexity (Mandatory):** Sweep `max_depth` (e.g., `4, 8, 12, 16, 20`) and `min_samples_split`; record node count $N$, leaf count, training vs. validation macro F1, and tree complexity trade-offs (shown instead of epoch loss curves per [TR-ML-04](TRD.md#model-implementation)).
  5. **Experiment 5 — Additional & Recommended Comparisons (`AC-23`, `AC-24`):**
     - Learning rate sensitivity sweep ($\alpha \in \{10^{-1}, 10^{-2}, 10^{-3}, 10^{-4}\}$).
     - Class weighting vs. unweighted cross-entropy on minority attack classes.
     - Unseen attack variation / generalization evaluation (`AC-23`) kept separate from the frozen held-out test set.
- **Verification gate:** Each experiment runs from a recorded command and writes its configuration, results, and applicable plots under `ML/runs/`. M7 exports the selected evidence into `artifacts/bundle_v1/evidence/`.

### Phase M6: Validation Model Selection, Held-Out Test Benchmark & Computational Metrics

- **Python and notebook acceptance.** Use the evaluation modules to select on validation data, then inspect the frozen model’s held-out benchmark and computational metrics.

- **Goal:** Select each model's winning configuration by validation macro F1, freeze models, and run the single unbiased comparison on the reserved held-out test split.
- **Requirements covered:** [FR-3](PRD.md#features-and-requirements), [SM-1](PRD.md#success-metrics), [AD-3](ARCHITECTURE.md#ad-3--frozen-data-splits-and-comparable-evidence-adopted), [TR-EVAL-01–04](TRD.md#evaluation-and-evidence), `AC-12`, `AC-13`.
- **Implementation tasks:**
  1. In `ML/prism_ml/evaluation.py`, compare candidate configurations on the **validation split** only. Select each model's winning hyperparameters by **validation macro F1** ([SM-1](PRD.md#success-metrics), [TR-EVAL-01](TRD.md#evaluation-and-evidence)).
  2. Record validation recommendation metrics for all three winning models: validation macro F1, validation false-positive rate (FPR), validation attack recall, and validation inference latency (ms/request).
  3. Evaluate the three frozen winning models on the **same held-out test split** using `core/metrics.py`:
     - Overall Accuracy, Precision, Recall, F1, Macro F1 (equal weight across included classes), Weighted F1 (weighted by reference support).
     - Binary-grouped Attack FPR ($\frac{\text{Legitimate predicted Malicious}}{\text{All Legitimate reference requests}}$) and Attack FNR ($\frac{\text{Malicious predicted Legitimate}}{\text{All Malicious reference requests}}$) ([TR-EVAL-03](TRD.md#evaluation-and-evidence)).
     - Per-class Precision, Recall, F1, and Support in verified label order (marking zero-support undefined metrics `null` / `"N/A"`).
     - Actual-by-predicted Confusion Matrix counts $[C \times C]$ and row shares.
  4. Measure and record computational performance under a common protocol on the demo laptop ([TR-EVAL-04](TRD.md#evaluation-and-evidence)):
     - Training wall time (seconds) and peak training RAM (bytes).
     - Single-request inference latency (mean/median/p95 ms over a fixed test cohort, preprocessing + prediction) and batch throughput (requests/second).
     - Serialized `.npz` model artifact size (bytes) and hardware/software specs (CPU, RAM, OS, Python, NumPy versions).
- **Verification gate:** Independent verification test recomputes all metrics from exported test predictions and ground-truth labels and confirms exact equality with `benchmark.json`.

### Phase M7: Bundle v1 Exporter, Sample Pack & Parity Fixture Generation

- **Python and notebook acceptance.** Use the exporter and reader to demonstrate bundle creation, sample-pack generation and parity fixture verification.

- **Goal:** Package the winning trained models, preprocessing, labels, benchmark evidence, held-out simulation samples, and parity test fixtures into `artifacts/`.
- **Requirements covered:** [OQ-11](PRD.md#oq-11-prediction-and-artifact-contract), [AD-3](ARCHITECTURE.md#ad-3--frozen-data-splits-and-comparable-evidence-adopted), [AD-4](ARCHITECTURE.md#ad-4--versioned-bundle-and-independent-readiness-adopted), [TR-API-01](TRD.md#model-artifacts-and-api), [TR-API-06](TRD.md#model-artifacts-and-api), [Model bundle v1](API.md#model-bundle-v1).
- **Implementation tasks (`ML/prism_ml/export.py`):**
  1. Write `artifacts/bundle_v1/`:
     - `logistic_regression.npz` (`weights`, `bias`)
     - `decision_tree.npz` (`feature_index`, `threshold`, `left_child`, `right_child`, `class_counts`)
     - `ann.npz` (`hidden_weights`, `hidden_bias`, `output_weights`, `output_bias`)
     - `preprocessor.json` and `labels.json`
     - `benchmark.json` (with validation recommendation, held-out test metrics, per-class metrics, confusion matrices, computational metrics, experiment records, and the confined `files` index pointing to `evidence/*`)
     - `manifest.json` (`bundle_schema_version: 1`, `bundle_id`, `feature_schema_version`, `label_schema_version`, `dataset_revision`, `split_ids`, per-model `model_version`, and SHA-256 digests of every component file).
  2. Export `artifacts/samples/sample-pack.json` following the [B2.5 D2 sample-pack schema](API.md#d2-sample-pack-readiness-b25) (`schema_version: 1`, canonical `sample_pack_id`, `dataset_revision`, `split: "test"`, `split_id` matching `manifest.split_ids.test`, and `samples` with unique `sample_id`s, installed label-map `class_id`s covering `normal` and malicious classes, and nonblank UTF-8 `request_text` up to 65,536 decoded UTF-8 bytes) drawn exclusively from the **frozen held-out test split** ([AD-3](ARCHITECTURE.md#ad-3--frozen-data-splits-and-comparable-evidence-adopted), [TR-RUN-02](TRD.md#analysis-and-persistence)).
  3. Export `artifacts/samples/demo_bulk.csv` (with `Full_HTTP_Request,Label` rows from held-out test data) and `artifacts/bundle_v1/evidence/parity_fixtures.json` (sanitized sample requests with training-side feature vectors, class probabilities, `class_id`, `classification`, `confidence`, and `model_version` for all three models).
- **Verification gate:** `core.bundle_loader.load_bundle(Path("artifacts/bundle_v1"))` validates the numeric artifacts with `allow_pickle=False`, and all three models report `status: "ready", source: "trained"` in the backend.

---

## 6. Track I — Parallel Synchronization, Frontend Wiring & Offline Rehearsal

### Parallel Synchronization Checkpoints Between Track A and Track B

| Checkpoint | Trigger | What is exchanged |
| --- | --- | --- |
| **Sync 1 — Core & Schema Lock** | End of Phase 0 | `core/` package (`features.py`, `models/`, `contracts.py`) and `D1`–`D10` wire schemas in [API.md](API.md) are frozen. Track B builds against synthetic `.npz` fixtures generated by `core/`. |
| **Sync 2 — Preprocessor & Labels Handoff** | End of Phase M2 & Phase B2 | Track A hands over verified `labels.json` (actual WAMM class IDs and display names) and pilot `preprocessor.json` so Track B validates real feature dimensions `F` and class count `C`. |
| **Sync 3 — Final Bundle v1 & Parity Gate** | End of Phase M7 & Phase B7 | Track A installs `artifacts/bundle_v1/` and `artifacts/samples/`. Both workstreams run Phase I1 parity tests before wiring `web/`. |

### Phase I1: Bundle Handoff & Training-to-API Inference Parity Verification

- **Goal:** Prove that the FastAPI backend produces the exact same features and predictions as the offline training scripts on the installed bundle.
- **Requirements covered:** [OQ-11](PRD.md#oq-11-prediction-and-artifact-contract), [TR-API-06](TRD.md#model-artifacts-and-api), [API Integration Acceptance](API.md#integration-acceptance).
- **Implementation tasks:**
  1. Run `verify-served-installation` against the M7-qualified generation and receipt. [I1 WAMM qualification and replay](PHASE_I1_QUALIFICATION.md)
  2. For every fixture request and every model (`logistic_regression`, `decision_tree`, `ann`):
     - Assert extracted feature vector matches within `rtol=1e-6, atol=1e-6`.
     - POST the request to `POST /api/v1/predictions` and assert:
       - HTTP 200 with an exact match on `model_id`, `model_version`, `source == "trained"`, `class_id`, `class_label`, and `classification`.
       - A finite `confidence` in `[0, 1]` within an absolute error of `1e-6` from the training-side confidence.

### Phase I2: Next.js Loopback Proxy & Frontend Service Adapter Replacement

- **Goal:** Connect the completed Next.js frontend (`web/`) to FastAPI over `/api/v1/` and replace the five mock fixture services with real API calls while preserving all UI states and accessibility behavior.
- **Requirements covered:** [AD-1](ARCHITECTURE.md#ad-1--single-local-browser-origin-adopted), [AD-6–AD-8](ARCHITECTURE.md#invariants--rules), [TR-PLAT-02](TRD.md#runtime-platform), [TR-UI-01–07](TRD.md#dashboard-and-accessibility).
- **I1 handoff:** Use the qualified WAMM generation and served revisions when checking genuine predictions through the dashboard origin. [I1 WAMM qualification](PHASE_I1_QUALIFICATION.md)
- **Implementation tasks in `web/`:**
  1. **Next.js API Proxy**:
     - Run `pnpm dev` from `web/` and open `http://127.0.0.1:3000`. The built dashboard uses the same loopback listener via `pnpm start`.
     - The dashboard forwards `/api/v1/` requests to the loopback API at `http://127.0.0.1:8000` by default. Set `PRISM_BACKEND_URL` in the dashboard environment if the API uses a different loopback address or port. If the dashboard port or hostname changes, set `PRISM_ALLOWED_ORIGIN` to the exact dashboard origin in both processes and pass the corresponding port or hostname to Next.js.
     - After changing model artifacts, restart the API to reload the model registry, then select **Check model availability** in the dashboard.
  2. **Shared Shell & Model Discovery (`web/components/prism/app-shell.tsx`)**:
     - Fetch `GET /api/v1/models` and `GET /api/v1/readiness` on mount and on `"Check model availability"`.
     - Default to the first `ready` `trained` model ([EXPERIENCE.md](EXPERIENCE.md#testing-lab)), lock model revision per active operation, and show active simulation status in the workspace header.
  3. **Overview (`web/lib/prism/overview-service.ts`)**:
     - Replace `getOverviewSnapshot()` fixture data with `GET /api/v1/overview`, mapping independent panel readiness (`service`, `storage`, `sampleTraffic`, `activityState`, `alertsState`, `benchmark`).
  4. **Live Traffic & Request History (`web/lib/prism/traffic-service.ts`, `web/components/prism/traffic-dashboard.tsx`, `web/app/traffic/requests/[requestId]/page.tsx`)**:
     - Connect Live Stream to `GET /api/v1/traffic/live` with `after_commit_seq` polling and display-pause catch-up counter.
     - Connect Request History to `POST /api/v1/requests/query` and Request Detail to `GET /api/v1/requests/{requestId}`.
  5. **Threat Analysis (`web/lib/prism/threat-service.ts`, `web/components/prism/threat-analysis.tsx`, `web/app/threats/alerts/[alertId]/page.tsx`)**:
     - Connect summary charts/counts to `GET /api/v1/threats/summary`, alert table to `GET /api/v1/alerts`, and Alert Detail to `GET /api/v1/alerts/{alertId}` with exact link to `/traffic/requests/{requestId}`.
  6. **Testing Lab (`web/components/prism/testing-lab.tsx`, `web/lib/testing-lab-mock.ts`)**:
     - **Manual Analysis:** Generate and persist an `operation_key` in `sessionStorage` across reloads; submit to `POST /api/v1/predictions`; surface `save_receipt` (`View saved request` and `View alert` links after commit, or `"Prediction complete. Result could not be saved."` on save failure); reconcile uncertain responses via `GET /api/v1/operations/{operation_key}`.
     - **Automatic Simulation:** Connect Start, Pause, Resume, Stop, and speed selector (`0.5..10.0` req/s) to `/api/v1/runs/simulation`, restoring active or interrupted runs on page reload.
     - **Bulk Analysis:** Connect CSV picker to `POST /api/v1/bulk/validate` and `POST /api/v1/runs/bulk`, rendering server-validated record rejections, progress, observed totals, row links to saved requests, and the separate reference-labeled subset evaluation panel.
  7. **Model Benchmark (`web/lib/prism/benchmark-service.ts`, `web/components/prism/benchmark-dashboard.tsx`)**:
     - Replace `getBenchmarkSnapshot()` with `GET /api/v1/benchmark` and wire evidence download links to `/api/v1/evidence/files/{file_id}`.
     - Remove development mock banners when `source === "trained"` and all evidence matches installed revisions.

### Phase I3: Offline `UJ-1` Demo Rehearsal & Release Packaging

- **Goal:** Verify the complete system with external networking disabled on the demo laptop and finalize run/reset instructions in `README.md`.
- **Requirements covered:** [FR-7](PRD.md#features-and-requirements), [SM-3](PRD.md#success-metrics), [AD-9](ARCHITECTURE.md#ad-9--reproduce-the-demonstration-without-a-network-adopted), [TR-REL-01–03](TRD.md#verification-and-release), [UJ-1](EXPERIENCE.md#uj-1-student-demonstrates-prism), `AC-18`–`AC-22`.
- **Implementation tasks:**
  1. Write `README.md` with:
     - One-time offline setup commands (Python virtual environment, locked dependencies, database initialization, artifact verification, Next.js production build `pnpm build`).
     - Startup and shutdown commands for FastAPI (`127.0.0.1:8000`) and Next.js (`127.0.0.1:3000`) with `NEXT_TELEMETRY_DISABLED=1`.
     - Demo SQLite backup, reset, and artifact restoration procedures.
  2. Disable external networking (Wi-Fi/Ethernet off, loopback up) and execute the full **UJ-1 rehearsal checklist**:
     - Launch Overview (`/`) and verify all 3 models are `ready` with `source: "trained"`, sample pack is ready, and benchmark evidence matches.
     - Analyze a sample request in Testing Lab → Manual Analysis and open the saved request detail.
     - Start Automatic Simulation, pause/resume display in Live Traffic (`/traffic`), adjust simulation speed, pause/resume/stop the simulation run, and search/filter Request History.
     - Open a malicious alert in Threat Analysis (`/threats`), inspect Alert Detail, and click `View request` to open the exact linked HTTP request even when Traffic filters differ.
     - Upload both a labeled CSV and an unlabeled CSV in Testing Lab → Bulk Analysis; verify row predictions, saved request links, and labeled-subset evaluation vs. unlabeled handling.
     - Open Model Benchmark (`/benchmark`), verify validation macro F1 recommendation, held-out test metrics, confusion matrices, computational metrics, and download an indexed experiment artifact through `/api/v1/evidence/files/{file_id}`.

---

## 7. Traceability & Acceptance Checklist

Use this checklist to sign off every course acceptance criterion (`AC-01`–`AC-25`), functional requirement (`FR-1`–`FR-7`), and technical requirement (`TR-*`):

| Course AC | Requirement & Technical IDs | Owning Phase(s) | Verification Gate |
| --- | --- | --- | --- |
| **AC-01** (Mandatory) | WAMM dataset loaded & prepared (`FR-1`, `TR-DATA-01–03`) | Phase M1, M2 | `dataset_receipt.json`, `cleaning_report.json`, `handoff.json`, and disjoint 70/15/15 split check |
| **AC-02** (Mandatory) | Reusable HTTP feature extraction pipeline (`FR-1`, `TR-DATA-04`, `AD-2`) | Phase 0, M2 | `core/features.py` + `preprocessor.json` shared by `ML/` and `backend/` |
| **AC-03** (Mandatory) | Logistic Regression from scratch (`FR-2`, `TR-ML-01`, `TR-ML-03`) | Phase 0, M3, M4 | `core/models/logistic_regression.py` + `ML/prism_ml/trainers/train_lr.py` |
| **AC-04** (Mandatory) | Decision Tree from scratch (`FR-2`, `TR-ML-01`, `TR-ML-04`) | Phase 0, M4 | `core/models/decision_tree.py` + `ML/prism_ml/trainers/train_tree.py` |
| **AC-05** (Mandatory) | Artificial Neural Network from scratch (`FR-2`, `TR-ML-01`, `TR-ML-05`) | Phase 0, M4 | `core/models/ann.py` + `ML/prism_ml/trainers/train_ann.py` |
| **AC-06** (Mandatory) | All three models support multiclass classification (`FR-2`, `TR-ML-02`) | Phase M4, M7 | All 3 `.npz` models output scores across all verified classes in `labels.json` |
| **AC-07** (Mandatory) | Gradient descent mathematically implemented (`FR-2`, `TR-ML-03`, `TR-ML-05`) | Phase M3, M4, M5 | Manual gradient descent in LR and ANN + gradient check tests |
| **AC-08** (Mandatory) | Adam optimizer mathematically implemented (`FR-2`, `TR-ML-05`, `TR-EVAL-05`) | Phase M4, M5 | From-scratch Adam in `train_ann.py` + GD vs. Adam experiment output |
| **AC-09** (Mandatory) | Regularization implemented & evaluated (`FR-2`, `TR-ML-03`, `TR-ML-05`, `TR-EVAL-05`) | Phase M4, M5 | L2 penalty in LR and ANN + With vs. Without Regularization experiment |
| **AC-10** (Mandatory) | Entropy & information gain implemented (`FR-2`, `TR-ML-04`, `TR-EVAL-05`) | Phase M4, M5 | Entropy & IG split selection in `train_tree.py` + depth/complexity experiment |
| **AC-11** (Mandatory) | Forward & backpropagation manually implemented (`FR-2`, `TR-ML-05`) | Phase M4, M5 | Matrix forward pass + chain-rule backprop in `train_ann.py` + convergence curves |
| **AC-12** (Mandatory) | All three models evaluated on same test dataset (`FR-3`, `SM-1`, `TR-EVAL-01–02`) | Phase M6 | Frozen `test_split_id` shared across all 3 models in `benchmark.json` |
| **AC-13** (Mandatory) | Classification & computational metrics generated (`FR-3`, `TR-EVAL-02–04`) | Phase M6, M7 | Accuracy, P/R/F1, Macro/Weighted F1, FPR/FNR, confusion matrix, latency, throughput, RAM, size |
| **AC-14** (Mandatory) | Manual HTTP request analysis works (`FR-4`, `TR-API-03–05`, `TR-RUN-01`) | Phase B3, I2 | Manual analysis in Testing Lab returns prediction + committed save receipt |
| **AC-15** (Mandatory) | Automatic traffic simulation works (`FR-4`, `TR-RUN-02`, `TR-RUN-05`) | Phase B4, I2 | Start, pause, resume, stop, speed adjustment, and Live Stream display pause |
| **AC-16** (Mandatory) | Bulk CSV analysis works (`FR-4`, `TR-RUN-03–05`) | Phase B5, I2 | CSV validation, batch predictions, observed aggregates, and reference-label evaluation |
| **AC-17** (Mandatory) | Request history & security alerts work (`FR-5`, `TR-STORE-01–03`) | Phase B3, B6, I2 | Atomic request + malicious alert save, search/filter history, alert-to-request navigation |
| **AC-18** (Mandatory) | All five dashboard pages are functional (`FR-6`, `TR-UI-01–06`) | Phase B6, B7, I2 | Overview, Live Traffic & History, Threat Analysis, Testing Lab, Model Benchmark wired to API |
| **AC-19** (Mandatory) | Dashboard displays genuine model predictions (`FR-7`, `RULE-5`, `TR-API-06`, `TR-REL-02`) | Phase M7, I1, I2 | All three models report `source: "trained"`, pass [I1 WAMM parity](PHASE_I1_QUALIFICATION.md), and serve predictions through the dashboard origin |
| **AC-20** (Mandatory) | Mathematical experiments are documented (`FR-3`, `SM-2`, `TR-EVAL-05`, `TR-UI-06`) | Phase M5, B7, I2 | Runnable companion notebooks, Python experiment code and results indexed and downloadable from Model Benchmark |
| **AC-21** (Mandatory) | Application runs locally (`FR-7`, `SM-3`, `AD-1`, `AD-9`, `TR-PLAT-01–03`, `TR-REL-02`) | Phase B1, I2, I3 | Full `UJ-1` rehearsal passes on demo laptop with external network disabled |
| **AC-22** (Mandatory) | External design system consistently applied (`FR-6`, `TR-UI-07`) | Completed in `web/` + Phase I2 | [DESIGN.md](DESIGN.md) tokens and [EXPERIENCE.md](EXPERIENCE.md) states preserved after API wiring |
| **AC-23** (Recommended) | Previously unseen attack variations evaluated (`TR-EVAL-05`) | Phase M5 | Generalization experiment evaluated separately from frozen test split and indexed in Benchmark |
| **AC-24** (Optional) | Additional optimization experiments conducted (`TR-EVAL-05`) | Phase M5 | Learning-rate sweep, tree-depth sweep, class weighting, or feature comparison indexed |
| **AC-25** (Optional) | External application integration | Deferred | Out of core local scope until AC-01–AC-22 are complete ahead of schedule |
