# Prism API and artifact contracts

The [final PRD](PRD.md), [final architecture](ARCHITECTURE.md), [TRD](TRD.md) and [experience specification](EXPERIENCE.md) define the scope. The checked-in TRD is marked `draft`. Published backend routes have [wire schemas](#json-schemas). Logical examples for future phases illustrate their data without defining wire names or enum values. The [decision register](#decision-register) tracks the remaining contracts.

## Transport and versioning

- The browser uses one Next.js origin and relative `/api/v1/` URLs. Next.js forwards the application API to a fixed local FastAPI upstream. Both servers bind to loopback and validate their host. The browser-facing adapter enforces the configured dashboard origin for mutations. Preserve upstream status and body, and surface an unreachable upstream as a transport failure.
- FastAPI validates input, owns run state and all SQLite writes, and calls the shared Python/NumPy inference service for Manual Analysis, Automatic Simulation and Bulk Analysis. Install fitted model artifacts and evidence locally before use.
- Treat request text, parsed methods/endpoints and CSV cells as inert data. Keep supplied request text and CSV content out of URLs, errors and operational logs. Omit absolute local paths from errors. Serve private records and mutable responses without caching.
- HTTP v1 uses `/api/v1/`. The prediction receipt is additive in v1. Preserve the existing required inputs, prediction fields, successful inference response and inference error mappings. Bundle schema, feature schema, label schema, bundle ID and immutable model revision carry separate version or identity information. The breaking-change and deprecation policy is open under D10.
- Record analyzed times in UTC. IDs are opaque. Preserve historical model names, revisions and provenance. Keep the inference provider (`trained` or `mock`) separate from the input mode (manual, simulation or bulk).

[AD-1, AD-2, AD-4–AD-9](ARCHITECTURE.md#invariants--rules) · [TR-PLAT-02–04](TRD.md#runtime-platform) · [TR-API-03–05](TRD.md#model-artifacts-and-api)

## Local prediction API v1

| HTTP method and path | Application inputs | Success | Pagination |
| --- | --- | --- | --- |
| `GET /api/v1/models` | No path or query parameters or request body. | `200`, model discovery JSON. | All three models in one response. |
| `GET /api/v1/readiness` | No path or query parameters or request body. | `200`, component and model readiness JSON. | Single readiness snapshot. |
| `GET /api/v1/overview` | Optional time bounds, provider, run ID, snapshot cutoff and selected benchmark model. | `200`, [Overview with per-section availability](#read-overview). | Up to five recent alerts. |
| `GET /api/v1/benchmark` | No application input. | `200`, [verified benchmark evidence](#read-benchmark-identity) and [indexed evidence files](#download-indexed-evidence-files). | One benchmark response. |
| `GET /api/v1/evidence/files/{file_id}` | Opaque file ID. | `200`, [indexed attachment bytes](#download-indexed-evidence-files). | One file. |
| `POST /api/v1/requests/query` | JSON body with optional search, filters, sort, page and cutoff. | `200`, [Request History page](#search-request-history). | Default 25, cap 100. |
| `GET /api/v1/traffic/live` | Optional simulation ID for bootstrap. Catch-up requires a run ID and commit cursor. | `200`, [Live Stream batch or waiting count](#read-live-stream). | Default 50, cap 100. |
| `GET /api/v1/alerts` | Optional time, category, safe endpoint selector, provider, run, cutoff and page. | `200`, [saved alert page](#list-saved-alerts). | Default 25, cap 100. |
| `GET /api/v1/requests/{request_id}` | Opaque request ID. | `200`, [Request Detail](#read-saved-request-and-alert-details). | One record. |
| `GET /api/v1/alerts/{alert_id}` | Opaque alert ID. | `200`, [Alert Detail](#read-saved-request-and-alert-details). | One record. |
| `GET /api/v1/threats/summary` | Saved alert filters and cutoff. | `200`, [Threat Analysis totals, bins, distributions and drill-down filters](#read-threat-summary). | One aggregate snapshot. |
| `POST /api/v1/predictions` | `application/json` body with `model_id` and `request_text`. No path or query parameters. | `200`, single prediction JSON. See D1 for the additive receipt. | One result. |
| `GET /api/v1/operations/{operation_key}` | Original tracked operation key. | `200` recovery envelope. | One operation. Bulk recovery includes the first 50 items. |
| `POST /api/v1/runs/simulation` | JSON start body with operation key, model identity and optional rate. | `201` new run, `200` replay. | One durable run. |
| `GET /api/v1/runs/simulation/current` | No application input. | `200` with the active or newest simulation, or JSON `null`. | At most one run. |
| `GET /api/v1/runs/simulation/{run_id}` | Opaque run ID. | `200` current durable snapshot. | One run. |
| `PATCH /api/v1/runs/simulation/{run_id}` | JSON body with `action` (`pause`, `resume`, `stop`, or `set_speed`). Include `requests_per_second` for `set_speed` only. | `200` committed control snapshot. | One control. |
| `POST /api/v1/runs/bulk` | JSON Start body with the stage ID, operation key and expected model identity. | `201` new run, `200` committed replay. | First 50 items. |
| `GET /api/v1/runs/bulk/{run_id}` | Opaque bulk run ID and optional `page`, `page_size` query parameters. | `200` current durable snapshot. | 50 items per page by default, maximum 100. |

### List models

Discovery always lists `logistic_regression`, `decision_tree` and `ann`. Unavailable entries have `null` for `model_version` and `source`. Ready entries identify an immutable model revision and its provider. A bad model component disables that model. Invalid shared preprocessing or labels disable their dependents. Ready models and independent history or evidence remain usable where available. Mocks require explicit development configuration. The offline demonstration requires all three models ready and trained.

```json
{
  "models": [
    { "model_id": "logistic_regression", "status": "ready", "model_version": "lr-demo-1", "source": "trained" },
    { "model_id": "decision_tree", "status": "unavailable", "model_version": null, "source": null },
    { "model_id": "ann", "status": "ready", "model_version": "ann-demo-1", "source": "trained" }
  ]
}
```

### Read component readiness (D6 B2)

`GET /api/v1/readiness` returns `200` with `Cache-Control: no-store`. Each component has `status` (`"ready"` or `"unavailable"`) and `reason` (`null` when ready, or `{ "code", "message" }` when unavailable). Model entries follow `ModelDiscovery` ordering (`logistic_regression`, `decision_tree`, `ann`), preserve `model_version` and `source` nullability, and add `reason`. In B4, `active_simulation` holds the nonterminal simulation snapshot or `null`. If storage readiness or the active-run read fails, `storage` reports `STORAGE_UNAVAILABLE` and `active_simulation` is `null`. Other component states are still reported. Safe reason codes and messages omit raw request text, local filesystem paths, and exception details.

| Scope | Reason code | Meaning |
| --- | --- | --- |
| Bundle / shared | `BUNDLE_MISSING` | Configured bundle directory or `manifest.json` was not found. |
| Bundle / shared | `BUNDLE_INVALID` | Bundle manifest is malformed or failed identity/split/provenance checks. |
| Bundle / shared | `UNSUPPORTED_SCHEMA_VERSION` | Bundle, feature, or label schema version is unsupported. |
| Bundle / shared | `COMPONENT_PATH_INVALID` | Component path is invalid or escapes the configured bundle root. |
| Bundle / shared | `COMPONENT_MISSING` | A required shared or model component file is missing. |
| Bundle / shared | `COMPONENT_DIGEST_MISMATCH` | A component file failed SHA-256 verification before decoding. |
| Bundle / shared | `SHARED_ARTIFACT_INVALID` | `preprocessor.json` or `labels.json` failed schema or value validation. |
| Model | `MODEL_ARTIFACT_MISSING` | No entry or file is installed for that model in the bundle. |
| Model | `MODEL_ARTIFACT_INVALID` | Model `.npz` archive failed array, shape, dtype, or value checks. |
| Model | `MODEL_NOT_SUPPORTED` | Runtime loader/inference for that model ID is not enabled in this build. |
| Storage | `STORAGE_UNAVAILABLE` | Application database is inaccessible or failed a non-mutating check. |
| Sample pack | `SAMPLE_PACK_UNAVAILABLE` | No verified simulation sample pack is installed or checked yet. |
| Evidence | `EVIDENCE_UNAVAILABLE` | No verified current-bundle benchmark evidence is installed or checked yet. |

```json
{
  "service": { "status": "ready", "reason": null },
  "storage": { "status": "ready", "reason": null },
  "sample_pack": {
    "status": "unavailable",
    "reason": { "code": "SAMPLE_PACK_UNAVAILABLE", "message": "Sample pack is missing, malformed, or not verified for the installed held-out split." }
  },
  "models": [
    { "model_id": "logistic_regression", "status": "ready", "model_version": "lr-demo-1", "source": "trained", "reason": null },
    { "model_id": "decision_tree", "status": "unavailable", "model_version": null, "source": null, "reason": { "code": "MODEL_ARTIFACT_MISSING", "message": "Decision Tree is not configured in the installed bundle." } },
    { "model_id": "ann", "status": "unavailable", "model_version": null, "source": null, "reason": { "code": "MODEL_ARTIFACT_MISSING", "message": "ANN is not configured in the installed bundle." } }
  ],
  "benchmark_evidence": {
    "status": "unavailable",
    "reason": { "code": "EVIDENCE_UNAVAILABLE", "message": "Benchmark evidence is not verified for the installed trained bundle." }
  },
  "active_simulation": null
}
```

### Analyze one request

Pass nonblank `request_text` as classifier input. Trained inference uses the installed label map for `class_id` and `class_label`. Class `normal` yields a `normal` classification. Every other verified class yields `malicious`. Trained confidence is the model’s estimated score for the predicted class. Explicit development mocks use deterministic binary fixture classes and synthetic confidence with `source: mock` and a `mock-` revision. Inference time is measured in milliseconds and includes preprocessing and prediction, excluding transport and storage. All three modes use these inference fields. Reference labels enter evaluation after inference.

Manual submissions require `model_id` and `request_text`; the B3.1 two-field form remains valid. The decoded text must contain a non-whitespace character and encode to at most 65,536 UTF-8 bytes. The parser records request metadata without changing the text passed to inference or storage. Unparseable request lines remain analyzable with method `UNKNOWN` and a null endpoint. A successful inference always returns a save receipt; IDs are populated only after the request and any linked alert commit together. Untracked submissions use a null `operation_key` and do not guarantee replay. Dashboard submissions may add all three fields `operation_key`, `expected_model_version`, and `expected_source`; partial tracking fields are invalid. Keys contain 8–128 ASCII letters, digits, underscores, or hyphens, the expected revision is nonblank, and the source is `trained` or `mock`.

The first tracked submission verifies that the selected runnable entry matches the expected immutable revision and provider, then durably reserves the key before dispatch. A different runnable identity returns `409 MODEL_REVISION_MISMATCH`; an unavailable model returns `503 MODEL_UNAVAILABLE`. Reusing a key with a different prediction kind, model ID, exact decoded request text, expected revision, or provider returns `409 OPERATION_KEY_CONFLICT`. An identical submission while the operation is active returns `409 OPERATION_IN_PROGRESS`. An identical committed replay returns the original prediction and receipt, including the original saved IDs, before consulting current model readiness. A fresh key permits a deliberate new analysis of the same text.

`GET /api/v1/operations/{operation_key}` validates the same key syntax and never dispatches inference. It returns `operation_key`, `kind`, `state`, `retry_eligible`, and `result`. SQLite's stored `uncommitted` state is exposed as `failed_uncommitted`; startup recovery exposes unfinished active or uncertain work as `interrupted`. Active, uncertain, failed-uncommitted, and interrupted operations have a null result. Uncertain work is never retry eligible. A failed-uncommitted or interrupted attempt is retry eligible only when its durable operation row has no saved request, alert, or receipt and no active dispatch. Committed operations include the original prediction and receipt and disallow retry. An explicit retry must keep the original key, exact input, model ID, expected revision, and provider. Admission atomically reclaims an eligible key and checks the original expected revision and provider against the currently runnable model before inference; a stale selection returns `409 MODEL_REVISION_MISMATCH`, and an unavailable model returns `503 MODEL_UNAVAILABLE`. An active or uncertain attempt still blocks dispatch. An absent key returns `404 RECORD_NOT_FOUND`; lookup storage errors return `500 STORAGE_FAILED`. Operation reservation failures are sanitized as `500 STORAGE_FAILED`. Operation lookup and prediction responses inherit the API's `Cache-Control: no-store` boundary.

Request body

```json
{
  "model_id": "logistic_regression",
  "request_text": "GET /demo HTTP/1.1\r\nHost: example.test\r\n\r\n"
}
```

Published `200` inference response

```json
{
  "model_id": "logistic_regression",
  "model_version": "lr-demo-1",
  "source": "trained",
  "class_id": "normal",
  "class_label": "Normal",
  "classification": "normal",
  "confidence": 0.92,
  "inference_time_ms": 1.4,
  "save_receipt": {
    "save_status": "saved",
    "request_id": "req_opaque_id",
    "alert_id": null,
    "operation_key": null
  }
}
```

### JSON schemas

Use the named `$defs` entry for each body. The runtime verifies class membership and the correspondence between class ID and display label against the ordered label map. Prediction request objects reject additional fields. The 64 KiB limit is measured on decoded UTF-8 `request_text` bytes.

| Body | Schema pointer |
| --- | --- |
| Model discovery response | `#/$defs/ModelDiscovery` |
| Readiness response | `#/$defs/ReadinessResponse` |
| Prediction request | `#/$defs/PredictionRequest` |
| Prediction response | `#/$defs/Prediction` |
| Operation recovery response | `#/$defs/OperationRecovery` |
| Simulation Start request | `#/$defs/SimulationStartRequest` |
| Simulation control request | `#/$defs/SimulationControlRequest` |
| Start, run-ID read and control response | `#/$defs/SimulationSnapshot` |
| Current simulation response | `#/$defs/CurrentSimulation` |
| Raw CSV validation request body | `#/$defs/BulkRawCsvUpload` |
| Multipart validation parts | `#/$defs/BulkMultipartUpload` |
| CSV validation response | `#/$defs/BulkValidation` |
| Bulk Start request | `#/$defs/BulkStartRequest` |
| Bulk Start and run-ID read response | `#/$defs/BulkRunSnapshot` |
| Bulk Start operation recovery response | `#/$defs/BulkOperationRecovery` |
| Bulk application error | `#/$defs/BulkApiError` |
| Saved alerts response | `#/$defs/SavedAlertsPage` |
| Saved request detail | `#/$defs/SavedRequestDetail` |
| Saved alert detail | `#/$defs/SavedAlertDetail` |
| Threat summary response | `#/$defs/ThreatSummary` |
| Overview response | `#/$defs/OverviewResponse` |
| Benchmark identity, recommendation, held-out and exported evidence response | `#/$defs/BenchmarkResponse` |
| Application error | `#/$defs/ApiError` |

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$defs": {
    "ModelId": { "enum": ["logistic_regression", "decision_tree", "ann"] },
    "Provider": { "enum": ["trained", "mock"] },
    "BulkRawCsvUpload": { "type": "string", "contentMediaType": "text/csv" },
    "BulkMultipartUpload": {
      "type": "object",
      "required": ["file"],
      "additionalProperties": false,
      "properties": { "file": { "$ref": "#/$defs/BulkRawCsvUpload" } }
    },
    "BulkValidation": {
      "allOf": [
        { "$ref": "#/$defs/BulkValidationSummary" },
        { "required": ["staging_id"], "properties": { "staging_id": { "type": "string", "minLength": 1 } } }
      ],
      "unevaluatedProperties": false
    },
    "BulkValidationSummary": {
      "type": "object",
      "required": ["file_name", "data_records", "usable_records", "rejected_records", "rejections", "label_coverage"],
      "properties": {
        "file_name": { "type": "string", "minLength": 1, "maxLength": 255 },
        "data_records": { "type": "integer", "minimum": 1, "maximum": 1000 },
        "usable_records": { "type": "integer", "minimum": 1, "maximum": 1000 },
        "rejected_records": { "type": "integer", "minimum": 0, "maximum": 999 },
        "rejections": {
          "type": "array",
          "maxItems": 999,
          "items": {
            "type": "object",
            "required": ["record_number", "reason"],
            "additionalProperties": false,
            "properties": {
              "record_number": { "type": "integer", "minimum": 2, "maximum": 1001 },
              "reason": { "enum": ["blank_request", "request_too_large"] }
            }
          }
        },
        "label_coverage": {
          "type": "object",
          "required": ["eligible_count", "unrecognized_count", "absent_count"],
          "additionalProperties": false,
          "properties": {
            "eligible_count": { "type": "integer", "minimum": 0, "maximum": 1000 },
            "unrecognized_count": { "type": "integer", "minimum": 0, "maximum": 1000 },
            "absent_count": { "type": "integer", "minimum": 0, "maximum": 1000 }
          }
        }
      }
    },
    "ModelEntry": {
      "type": "object",
      "required": ["model_id", "status", "model_version", "source"],
      "properties": {
        "model_id": { "$ref": "#/$defs/ModelId" },
        "status": { "enum": ["ready", "unavailable"] },
        "model_version": { "type": ["string", "null"] },
        "source": { "enum": ["trained", "mock", null] }
      },
      "if": { "properties": { "status": { "const": "ready" } } },
      "then": {
        "properties": {
          "model_version": { "type": "string" },
          "source": { "$ref": "#/$defs/Provider" }
        }
      },
      "else": {
        "properties": {
          "model_version": { "type": "null" },
          "source": { "type": "null" }
        }
      }
    },
    "ModelDiscovery": {
      "type": "object",
      "required": ["models"],
      "properties": {
        "models": {
          "type": "array",
          "minItems": 3,
          "maxItems": 3,
          "items": { "$ref": "#/$defs/ModelEntry" },
          "allOf": [
            { "contains": { "properties": { "model_id": { "const": "logistic_regression" } } } },
            { "contains": { "properties": { "model_id": { "const": "decision_tree" } } } },
            { "contains": { "properties": { "model_id": { "const": "ann" } } } }
          ]
        }
      }
    },
    "ReadinessReason": {
      "type": "object",
      "required": ["code", "message"],
      "properties": {
        "code": { "type": "string" },
        "message": { "type": "string" }
      }
    },
    "ComponentReadiness": {
      "type": "object",
      "required": ["status", "reason"],
      "properties": {
        "status": { "enum": ["ready", "unavailable"] },
        "reason": { "anyOf": [{ "$ref": "#/$defs/ReadinessReason" }, { "type": "null" }] }
      },
      "if": { "properties": { "status": { "const": "ready" } } },
      "then": { "properties": { "reason": { "type": "null" } } },
      "else": { "properties": { "reason": { "$ref": "#/$defs/ReadinessReason" } } }
    },
    "ModelReadinessEntry": {
      "allOf": [
        { "$ref": "#/$defs/ModelEntry" },
        { "$ref": "#/$defs/ComponentReadiness" }
      ]
    },
    "ReadinessResponse": {
      "type": "object",
      "required": ["service", "storage", "sample_pack", "models", "benchmark_evidence", "active_simulation"],
      "properties": {
        "service": { "$ref": "#/$defs/ComponentReadiness" },
        "storage": { "$ref": "#/$defs/ComponentReadiness" },
        "sample_pack": { "$ref": "#/$defs/ComponentReadiness" },
        "models": {
          "type": "array",
          "minItems": 3,
          "maxItems": 3,
          "items": { "$ref": "#/$defs/ModelReadinessEntry" },
          "allOf": [
            { "contains": { "properties": { "model_id": { "const": "logistic_regression" } } } },
            { "contains": { "properties": { "model_id": { "const": "decision_tree" } } } },
            { "contains": { "properties": { "model_id": { "const": "ann" } } } }
          ]
        },
        "benchmark_evidence": { "$ref": "#/$defs/ComponentReadiness" },
        "active_simulation": {
          "anyOf": [
            {
              "$ref": "#/$defs/SimulationSnapshot",
              "properties": {
                "state": { "enum": ["starting", "running", "pausing", "paused", "stopping"] }
              }
            },
            { "type": "null" }
          ]
        }
      }
    },
    "PredictionRequest": {
      "type": "object",
      "required": ["model_id", "request_text"],
      "additionalProperties": false,
      "dependentRequired": {
        "operation_key": ["expected_model_version", "expected_source"],
        "expected_model_version": ["operation_key", "expected_source"],
        "expected_source": ["operation_key", "expected_model_version"]
      },
      "properties": {
        "model_id": { "$ref": "#/$defs/ModelId" },
        "request_text": { "type": "string", "pattern": "\\S" },
        "operation_key": { "type": "string", "pattern": "^[A-Za-z0-9_-]{8,128}$" },
        "expected_model_version": { "type": "string", "minLength": 1, "pattern": "\\S" },
        "expected_source": { "$ref": "#/$defs/Provider" }
      }
    },
    "Prediction": {
      "$ref": "#/$defs/PredictionFields",
      "required": ["save_receipt"],
      "properties": {
        "save_receipt": { "$ref": "#/$defs/SaveReceipt" }
      }
    },
    "PredictionFields": {
      "type": "object",
      "required": [
        "model_id", "model_version", "source", "class_id", "class_label",
        "classification", "confidence", "inference_time_ms"
      ],
      "properties": {
        "model_id": { "$ref": "#/$defs/ModelId" },
        "model_version": { "type": "string" },
        "source": { "$ref": "#/$defs/Provider" },
        "class_id": { "type": "string" },
        "class_label": { "type": "string" },
        "classification": { "enum": ["normal", "malicious"] },
        "confidence": { "type": "number", "minimum": 0, "maximum": 1 },
        "inference_time_ms": { "type": "number", "minimum": 0 }
      },
      "if": { "properties": { "class_id": { "const": "normal" } } },
      "then": { "properties": { "classification": { "const": "normal" } } },
      "else": { "properties": { "classification": { "const": "malicious" } } }
    },
    "SaveReceipt": {
      "type": "object",
      "required": ["save_status", "request_id", "alert_id", "operation_key"],
      "properties": {
        "save_status": { "enum": ["saved", "failed", "unresolved"] },
        "request_id": { "type": ["string", "null"] },
        "alert_id": { "type": ["string", "null"] },
        "operation_key": { "type": ["string", "null"], "pattern": "^[A-Za-z0-9_-]{8,128}$" }
      },
      "if": { "properties": { "save_status": { "const": "saved" } } },
      "then": { "properties": { "request_id": { "type": "string" } } },
      "else": { "properties": { "request_id": { "type": "null" }, "alert_id": { "type": "null" } } }
    },
    "OperationRecovery": {
      "type": "object",
      "required": ["operation_key", "kind", "state", "retry_eligible", "result"],
      "properties": {
        "operation_key": { "type": "string", "pattern": "^[A-Za-z0-9_-]{8,128}$" },
        "kind": { "enum": ["prediction", "run", "simulation_start", "bulk_start"] },
        "state": { "enum": ["active", "uncertain", "failed_uncommitted", "interrupted", "committed"] },
        "retry_eligible": { "type": "boolean" },
        "result": { "type": ["object", "null"] }
      },
      "allOf": [
        { "if": { "properties": { "state": { "const": "committed" } } },
          "then": { "properties": { "retry_eligible": { "const": false }, "result": { "type": "object" } } } },
        { "if": { "properties": { "state": { "enum": ["active", "uncertain", "failed_uncommitted", "interrupted"] } } },
          "then": { "properties": { "result": { "type": "null" } } } },
        { "if": { "properties": { "state": { "const": "uncertain" } } },
          "then": { "properties": { "retry_eligible": { "const": false } } } },
        { "if": { "properties": { "kind": { "const": "simulation_start" } } },
          "then": {
            "properties": {
              "state": { "const": "committed" },
              "result": { "$ref": "#/$defs/SimulationSnapshot" }
            }
          } },
        { "if": { "properties": { "kind": { "const": "bulk_start" } } },
          "then": { "$ref": "#/$defs/BulkOperationRecovery" } }
      ]
    },
    "BulkOperationRecovery": {
      "type": "object",
      "required": ["operation_key", "kind", "state", "retry_eligible", "result"],
      "additionalProperties": false,
      "properties": {
        "operation_key": { "type": "string", "minLength": 8, "maxLength": 128, "not": { "pattern": "[^A-Za-z0-9_-]" } },
        "kind": { "const": "bulk_start" },
        "state": { "enum": ["active", "uncertain", "failed_uncommitted", "interrupted", "committed"] },
        "retry_eligible": { "const": false },
        "result": { "anyOf": [{ "$ref": "#/$defs/BulkRunSnapshot" }, { "type": "null" }] }
      },
      "if": { "properties": { "state": { "const": "committed" } } },
      "then": { "properties": { "result": { "type": "object" } } },
      "else": { "properties": { "result": { "type": "null" } } }
    },
    "SimulationRate": { "type": "number", "minimum": 0.5, "maximum": 10.0 },
    "SimulationStartRequest": {
      "type": "object",
      "required": ["operation_key", "model_id", "expected_model_version", "expected_source"],
      "additionalProperties": false,
      "properties": {
        "operation_key": { "type": "string", "minLength": 8, "maxLength": 128, "not": { "pattern": "[^A-Za-z0-9_-]" } },
        "model_id": { "type": "string", "pattern": "\\S" },
        "expected_model_version": { "type": "string", "pattern": "\\S" },
        "expected_source": { "$ref": "#/$defs/Provider" },
        "requests_per_second": { "$ref": "#/$defs/SimulationRate", "default": 2.0 }
      }
    },
    "SimulationControlRequest": {
      "type": "object",
      "required": ["action"],
      "additionalProperties": false,
      "properties": {
        "action": { "enum": ["pause", "resume", "stop", "set_speed"] },
        "requests_per_second": { "$ref": "#/$defs/SimulationRate" }
      },
      "if": { "properties": { "action": { "const": "set_speed" } } },
      "then": { "required": ["requests_per_second"] },
      "else": { "not": { "required": ["requests_per_second"] } }
    },
    "SimulationSnapshot": {
      "type": "object",
      "required": [
        "run_id", "mode", "model_id", "model_version", "source", "bundle_id", "input_source",
        "state", "effective_requests_per_second", "sample_count", "saved_count", "failed_count",
        "inference_failed_count", "storage_failed_count", "progress_incomplete", "failure_reason"
      ],
      "properties": {
        "run_id": { "type": "string" },
        "mode": { "const": "simulation" },
        "model_id": { "$ref": "#/$defs/ModelId" },
        "model_version": { "type": "string" },
        "source": { "$ref": "#/$defs/Provider" },
        "bundle_id": { "type": "string" },
        "input_source": {
          "type": "object",
          "required": ["sample_pack_id", "dataset_revision", "split", "split_id"],
          "properties": {
            "sample_pack_id": { "type": "string" },
            "dataset_revision": { "type": ["string", "null"] },
            "split": { "enum": ["test", null] },
            "split_id": { "type": ["string", "null"] }
          }
        },
        "state": { "enum": [
          "starting", "running", "pausing", "paused", "stopping", "stopped", "completed", "interrupted", "failed"
        ] },
        "effective_requests_per_second": { "type": ["number", "null"], "minimum": 0 },
        "sample_count": { "type": "integer", "minimum": 0 },
        "saved_count": { "type": "integer", "minimum": 0 },
        "failed_count": { "type": "integer", "minimum": 0 },
        "inference_failed_count": { "type": "integer", "minimum": 0 },
        "storage_failed_count": { "type": "integer", "minimum": 0 },
        "progress_incomplete": { "type": "boolean" },
        "failure_reason": { "anyOf": [{ "$ref": "#/$defs/ReadinessReason" }, { "type": "null" }] }
      }
    },
    "CurrentSimulation": {
      "anyOf": [{ "$ref": "#/$defs/SimulationSnapshot" }, { "type": "null" }]
    },
    "BulkStartRequest": {
      "type": "object",
      "required": ["operation_key", "staging_id", "model_id", "expected_model_version", "expected_source"],
      "additionalProperties": false,
      "properties": {
        "operation_key": { "type": "string", "minLength": 8, "maxLength": 128, "not": { "pattern": "[^A-Za-z0-9_-]" } },
        "staging_id": { "type": "string", "pattern": "\\S" },
        "model_id": { "type": "string", "pattern": "\\S" },
        "expected_model_version": { "type": "string", "pattern": "\\S" },
        "expected_source": { "$ref": "#/$defs/Provider" }
      }
    },
    "BulkTimestamp": {
      "type": "string", "format": "date-time",
      "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\\.[0-9]+)?Z(?![\\s\\S])"
    },
    "BulkRunSnapshot": {
      "type": "object",
      "required": [
        "run_id", "mode", "model_id", "model_version", "source", "bundle_id", "input_source", "state",
        "created_at", "updated_at", "finished_at", "validation", "counts", "observed", "evaluation", "progress_incomplete",
        "failure_reason", "items"
      ],
      "additionalProperties": false,
      "properties": {
        "run_id": { "type": "string" },
        "mode": { "const": "bulk" },
        "model_id": { "$ref": "#/$defs/ModelId" },
        "model_version": { "type": "string" },
        "source": { "$ref": "#/$defs/Provider" },
        "bundle_id": { "type": "string" },
        "input_source": {
          "type": "object", "required": ["staging_id", "file_name"], "additionalProperties": false,
          "properties": { "staging_id": { "type": "string" }, "file_name": { "type": "string" } }
        },
        "state": { "enum": ["starting", "running", "completed", "interrupted", "failed"] },
        "created_at": { "$ref": "#/$defs/BulkTimestamp" },
        "updated_at": { "$ref": "#/$defs/BulkTimestamp" },
        "finished_at": { "anyOf": [{ "$ref": "#/$defs/BulkTimestamp" }, { "type": "null" }] },
        "validation": { "$ref": "#/$defs/BulkValidationSummary", "unevaluatedProperties": false },
        "counts": {
          "type": "object",
          "required": [
            "data_records", "rejected_at_validation", "submitted_for_inference", "predicted", "failed_at_inference",
            "saved", "failed_at_save"
          ],
          "additionalProperties": false,
          "properties": {
            "data_records": { "type": "integer", "minimum": 1, "maximum": 1000 },
            "rejected_at_validation": { "type": "integer", "minimum": 0, "maximum": 999 },
            "submitted_for_inference": { "type": "integer", "minimum": 0, "maximum": 1000 },
            "predicted": { "type": "integer", "minimum": 0, "maximum": 1000 },
            "failed_at_inference": { "type": "integer", "minimum": 0, "maximum": 1000 },
            "saved": { "type": "integer", "minimum": 0, "maximum": 1000 },
            "failed_at_save": { "type": "integer", "minimum": 0, "maximum": 1000 }
          }
        },
        "observed": {
          "type": "object",
          "required": ["verdict_counts", "category_counts", "verdict_denominator", "complete"],
          "additionalProperties": false,
          "properties": {
            "verdict_counts": {
              "type": "object", "required": ["normal", "malicious"], "additionalProperties": false,
              "properties": {
                "normal": { "type": "integer", "minimum": 0, "maximum": 1000 },
                "malicious": { "type": "integer", "minimum": 0, "maximum": 1000 }
              }
            },
            "category_counts": {
              "type": "object", "additionalProperties": { "type": "integer", "minimum": 1, "maximum": 1000 }
            },
            "verdict_denominator": { "type": "integer", "minimum": 0, "maximum": 1000 },
            "complete": { "type": "boolean" }
          }
        },
        "evaluation": { "$ref": "#/$defs/BulkEvaluation" },
        "progress_incomplete": { "type": "boolean" },
        "failure_reason": {
          "type": ["object", "null"], "required": ["code"], "additionalProperties": false,
          "properties": { "code": { "enum": ["PREDICTION_FAILED", "STORAGE_FAILED", "INTERNAL_ERROR"] } }
        },
        "items": {
          "type": "object",
          "required": ["rows", "matching_count", "page", "page_size", "total_pages"],
          "additionalProperties": false,
          "properties": {
            "rows": { "type": "array", "maxItems": 100, "items": { "$ref": "#/$defs/BulkItem" } },
            "matching_count": { "type": "integer", "minimum": 1, "maximum": 1000 },
            "page": { "type": "integer", "minimum": 1 },
            "page_size": { "type": "integer", "minimum": 1, "maximum": 100 },
            "total_pages": { "type": "integer", "minimum": 1, "maximum": 1000 }
          }
        }
      }
    },
    "BulkEvaluation": {
      "type": "object",
      "required": [
        "eligible_for_evaluation", "coverage_denominator", "accuracy", "macro_f1", "included_class_ids",
        "reference_support", "complete", "unavailable_reason"
      ],
      "additionalProperties": false,
      "properties": {
        "eligible_for_evaluation": { "type": "integer", "minimum": 0, "maximum": 1000 },
        "coverage_denominator": { "type": "integer", "minimum": 0, "maximum": 1000 },
        "accuracy": { "type": ["number", "null"], "minimum": 0, "maximum": 1 },
        "macro_f1": { "type": ["number", "null"], "minimum": 0, "maximum": 1 },
        "included_class_ids": { "type": "array", "uniqueItems": true, "items": { "type": "string" } },
        "reference_support": {
          "type": "array",
          "items": {
            "type": "object", "required": ["class_id", "support"], "additionalProperties": false,
            "properties": {
              "class_id": { "type": "string" },
              "support": { "type": "integer", "minimum": 0, "maximum": 1000 }
            }
          }
        },
        "complete": { "type": "boolean" },
        "unavailable_reason": { "enum": [null, "no_eligible_predictions", "class_order_unavailable"] }
      },
      "if": { "properties": { "eligible_for_evaluation": { "const": 0 } } },
      "then": { "properties": {
        "accuracy": { "type": "null" }, "macro_f1": { "type": "null" },
        "included_class_ids": { "maxItems": 0 }, "reference_support": { "maxItems": 0 },
        "unavailable_reason": { "const": "no_eligible_predictions" }
      } },
      "else": { "properties": {
        "accuracy": { "type": "number" }, "macro_f1": { "type": "number" },
        "unavailable_reason": { "enum": [null, "class_order_unavailable"] }
      },
        "if": { "properties": { "unavailable_reason": { "const": "class_order_unavailable" } } },
        "then": { "properties": { "included_class_ids": { "maxItems": 0 }, "reference_support": { "maxItems": 0 } } },
        "else": { "properties": { "included_class_ids": { "minItems": 1 }, "reference_support": { "minItems": 1 } } }
      }
    },
    "BulkItem": {
      "type": "object",
      "required": [
        "run_item_id", "record_number", "validation_state", "validation_reason", "inference_state", "inference_reason",
        "save_state", "save_reason",
        "prediction", "request_id", "alert_id", "reference_label", "reference_class_id", "evaluation_eligible",
        "evaluation_exclusion_reason"
      ],
      "additionalProperties": false,
      "properties": {
        "run_item_id": { "type": "string" },
        "record_number": { "type": "integer", "minimum": 2, "maximum": 1001 },
        "validation_state": { "enum": ["valid", "rejected"] },
        "validation_reason": { "enum": [null, "blank_request", "request_too_large"] },
        "inference_state": { "enum": ["pending", "succeeded", "failed", "skipped"] },
        "inference_reason": { "enum": [null, "prediction_failed"] },
        "save_state": { "enum": ["pending", "saved", "failed", "not_applicable"] },
        "save_reason": { "enum": [null, "storage_failed"] },
        "prediction": { "anyOf": [{ "$ref": "#/$defs/BulkPrediction" }, { "type": "null" }] },
        "request_id": { "type": ["string", "null"] },
        "alert_id": { "type": ["string", "null"] },
        "reference_label": { "type": ["string", "null"] },
        "reference_class_id": { "type": ["string", "null"] },
        "evaluation_eligible": { "type": "boolean" },
        "evaluation_exclusion_reason": { "enum": [null, "absent_reference_label", "unrecognized_reference_label"] }
      },
      "allOf": [
        { "if": { "properties": { "validation_state": { "const": "rejected" } } },
          "then": { "properties": {
            "validation_reason": { "type": "string" }, "inference_state": { "const": "skipped" }
          } },
          "else": { "properties": { "validation_reason": { "type": "null" }, "inference_state": { "not": { "const": "skipped" } } } } },
        { "if": { "properties": { "inference_state": { "const": "succeeded" } } },
          "then": { "properties": { "prediction": { "$ref": "#/$defs/BulkPrediction" }, "save_state": { "enum": ["saved", "failed"] } } },
          "else": { "properties": { "prediction": { "type": "null" } } } },
        { "if": { "properties": { "inference_state": { "const": "pending" } } },
          "then": { "properties": { "save_state": { "const": "pending" } } } },
        { "if": { "properties": { "inference_state": { "enum": ["skipped", "failed"] } } },
          "then": { "properties": { "save_state": { "const": "not_applicable" } } } },
        { "if": { "properties": { "inference_state": { "const": "failed" } } },
          "then": { "properties": { "inference_reason": { "const": "prediction_failed" } } },
          "else": { "properties": { "inference_reason": { "type": "null" } } } },
        { "if": { "properties": { "save_state": { "const": "failed" } } },
          "then": { "properties": { "save_reason": { "const": "storage_failed" } } },
          "else": { "properties": { "save_reason": { "type": "null" } } } },
        { "if": { "properties": { "save_state": { "const": "saved" } } },
          "then": {
            "properties": { "request_id": { "type": "string", "minLength": 1 }, "inference_state": { "const": "succeeded" } },
            "if": { "properties": { "prediction": { "properties": { "classification": { "const": "malicious" } } } } },
            "then": { "properties": { "alert_id": { "type": "string", "minLength": 1 } } },
            "else": { "properties": { "alert_id": { "type": "null" } } }
          },
          "else": { "properties": { "request_id": { "type": "null" }, "alert_id": { "type": "null" } } } }
      ]
    },
    "BulkPrediction": {
      "$ref": "#/$defs/PredictionFields",
      "required": ["analyzed_at"],
      "unevaluatedProperties": false,
      "properties": {
        "analyzed_at": { "$ref": "#/$defs/BulkTimestamp" }
      }
    },
    "BulkApiError": {
      "$ref": "#/$defs/ApiError",
      "unevaluatedProperties": false,
      "properties": {
        "error": {
          "additionalProperties": false,
          "properties": {
            "code": { "enum": [
              "INVALID_HOST", "ORIGIN_FORBIDDEN", "UNSUPPORTED_MEDIA_TYPE", "PAYLOAD_TOO_LARGE", "INVALID_INPUT",
              "INVALID_JSON", "OPERATION_KEY_CONFLICT", "OPERATION_IN_PROGRESS", "STAGING_ALREADY_USED",
              "RECORD_NOT_FOUND", "UNKNOWN_MODEL", "MODEL_UNAVAILABLE", "MODEL_REVISION_MISMATCH", "STORAGE_FAILED",
              "INTERNAL_ERROR", "METHOD_NOT_ALLOWED", "HTTP_ERROR"
            ] },
            "message": { "minLength": 1 }
          }
        }
      }
    },
    "SavedReadId": { "type": "string", "pattern": "^[A-Za-z0-9_-]+(?![\\s\\S])" },
    "SavedReadTimestampInput": {
      "type": "string",
      "pattern": "^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])[Tt]([01][0-9]|2[0-3]):[0-5][0-9]:([0-5][0-9]|60)(\\.[0-9]{1,3})?([Zz]|[+-]([01][0-9]|2[0-3]):[0-5][0-9])(?![\\s\\S])"
    },
    "SavedCommitSequence": { "type": "integer", "minimum": 0, "maximum": 9223372036854775807 },
    "SavedReadPage": { "type": "integer", "minimum": 1, "maximum": 9223372036854775808, "default": 1 },
    "SavedReadPageSize": { "type": "integer", "minimum": 1, "maximum": 100, "default": 25 },
    "SavedReadProvider": { "enum": ["trained", "mock", "all"] },
    "SavedReadCategory": { "type": "string", "pattern": "\\S" },
    "RequestHistoryQuery": {
      "type": "object",
      "additionalProperties": false,
      "description": "The server also checks the UTF-8 byte size, JSON integer syntax, timestamp ordering, SQLite page offset and cutoff.",
      "properties": {
        "search": { "type": ["string", "null"], "maxLength": 1024, "description": "At most 1,024 decoded UTF-8 bytes before trimming." },
        "from_ts": { "anyOf": [{ "$ref": "#/$defs/SavedReadTimestampInput" }, { "type": "null" }] },
        "to_ts": { "anyOf": [{ "$ref": "#/$defs/SavedReadTimestampInput" }, { "type": "null" }] },
        "mode": { "enum": ["manual", "simulation", "bulk", null] },
        "model_id": { "anyOf": [{ "$ref": "#/$defs/ModelId" }, { "type": "null" }] },
        "verdict": { "enum": ["normal", "malicious", null] },
        "category": { "anyOf": [{ "$ref": "#/$defs/SavedReadCategory" }, { "type": "null" }] },
        "provider": { "anyOf": [{ "$ref": "#/$defs/SavedReadProvider" }, { "type": "null" }] },
        "run_id": { "anyOf": [{ "$ref": "#/$defs/SavedReadId" }, { "type": "null" }] },
        "sort_by": { "enum": ["timestamp", "confidence", "inference_time_ms"], "default": "timestamp" },
        "sort_order": { "enum": ["asc", "desc"], "default": "desc" },
        "page": { "$ref": "#/$defs/SavedReadPage" },
        "page_size": { "$ref": "#/$defs/SavedReadPageSize" },
        "as_of_commit_seq": { "anyOf": [{ "$ref": "#/$defs/SavedCommitSequence" }, { "type": "null" }] }
      }
    },
    "SavedScopeQuery": {
      "type": "object",
      "properties": {
        "from_ts": { "$ref": "#/$defs/SavedReadTimestampInput" },
        "to_ts": { "$ref": "#/$defs/SavedReadTimestampInput" },
        "provider": { "$ref": "#/$defs/SavedReadProvider" },
        "run_id": { "$ref": "#/$defs/SavedReadId" },
        "as_of_commit_seq": { "$ref": "#/$defs/SavedCommitSequence" }
      }
    },
    "AlertScopeQuery": {
      "$ref": "#/$defs/SavedScopeQuery",
      "properties": {
        "category": { "$ref": "#/$defs/SavedReadCategory" },
        "endpoint": { "$ref": "#/$defs/SavedReadId" },
        "include_unknown_endpoint": { "enum": ["true", "false"] }
      },
      "if": { "required": ["endpoint"], "properties": { "endpoint": { "const": "unknown" } } },
      "then": { "properties": { "include_unknown_endpoint": { "const": "true" } } }
    },
    "SavedAlertsQuery": {
      "$ref": "#/$defs/AlertScopeQuery",
      "properties": {
        "page": { "$ref": "#/$defs/SavedReadPage" },
        "page_size": { "$ref": "#/$defs/SavedReadPageSize" }
      },
      "unevaluatedProperties": false
    },
    "ThreatSummaryQuery": { "$ref": "#/$defs/AlertScopeQuery", "unevaluatedProperties": false },
    "OverviewQuery": {
      "$ref": "#/$defs/SavedScopeQuery",
      "properties": { "selected_model_id": { "$ref": "#/$defs/ModelId" } },
      "unevaluatedProperties": false
    },
    "SavedRequestDetailPath": {
      "type": "object",
      "required": ["request_id"],
      "additionalProperties": false,
      "properties": { "request_id": { "$ref": "#/$defs/SavedReadId" } }
    },
    "SavedAlertDetailPath": {
      "type": "object",
      "required": ["alert_id"],
      "additionalProperties": false,
      "properties": { "alert_id": { "$ref": "#/$defs/SavedReadId" } }
    },
    "LiveStreamQuery": {
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "run_id": { "$ref": "#/$defs/SavedReadId" },
        "after_commit_seq": { "$ref": "#/$defs/SavedCommitSequence" },
        "limit": { "type": "integer", "minimum": 1, "maximum": 100, "default": 50 },
        "count_only": { "enum": ["true", "false"], "default": "false" }
      },
      "dependentRequired": { "after_commit_seq": ["run_id"] },
      "if": { "required": ["count_only"], "properties": { "count_only": { "const": "true" } } },
      "then": { "required": ["after_commit_seq"] }
    },
    "SimulationReadState": {
      "enum": ["starting", "running", "pausing", "paused", "stopping", "stopped", "completed", "interrupted", "failed"]
    },
    "LiveStreamRow": {
      "$ref": "#/$defs/SavedRequestFields",
      "required": ["commit_seq"],
      "properties": {
        "commit_seq": { "$ref": "#/$defs/SavedCommitSequence", "minimum": 1 },
        "mode": { "const": "simulation" },
        "run_id": { "$ref": "#/$defs/SavedReadId" }
      },
      "unevaluatedProperties": false
    },
    "LiveStreamResponse": {
      "type": "object",
      "required": ["run_id", "state", "model_id", "model_version", "source", "bundle_id", "rows", "next_commit_seq", "waiting_count", "has_more"],
      "additionalProperties": false,
      "properties": {
        "run_id": { "anyOf": [{ "$ref": "#/$defs/SavedReadId" }, { "type": "null" }] },
        "state": { "anyOf": [{ "$ref": "#/$defs/SimulationReadState" }, { "type": "null" }] },
        "model_id": { "anyOf": [{ "$ref": "#/$defs/ModelId" }, { "type": "null" }] },
        "model_version": { "type": ["string", "null"] },
        "source": { "anyOf": [{ "$ref": "#/$defs/Provider" }, { "type": "null" }] },
        "bundle_id": { "type": ["string", "null"] },
        "rows": { "type": "array", "maxItems": 100, "items": { "$ref": "#/$defs/LiveStreamRow" } },
        "next_commit_seq": { "$ref": "#/$defs/SavedCommitSequence" },
        "waiting_count": { "type": "integer", "minimum": 0 },
        "has_more": { "type": "boolean" }
      },
      "if": { "properties": { "run_id": { "type": "null" } } },
      "then": { "properties": {
        "state": { "type": "null" }, "model_id": { "type": "null" }, "model_version": { "type": "null" },
        "source": { "type": "null" }, "bundle_id": { "type": "null" }, "rows": { "maxItems": 0 },
        "next_commit_seq": { "const": 0 }, "waiting_count": { "const": 0 }, "has_more": { "const": false }
      } },
      "else": { "properties": {
        "state": { "$ref": "#/$defs/SimulationReadState" }, "model_id": { "$ref": "#/$defs/ModelId" },
        "model_version": { "type": "string" }, "source": { "$ref": "#/$defs/Provider" }, "bundle_id": { "type": "string" }
      } }
    },
    "RequestHistoryPage": {
      "$ref": "#/$defs/SavedTablePageFields",
      "required": ["rows"],
      "properties": {
        "rows": { "type": "array", "maxItems": 100, "items": { "$ref": "#/$defs/SavedRequestSummary" } }
      },
      "unevaluatedProperties": false
    },
    "SavedAlertsPage": {
      "$ref": "#/$defs/SavedTablePageFields",
      "required": ["rows"],
      "properties": {
        "rows": { "type": "array", "maxItems": 100, "items": { "$ref": "#/$defs/SavedAlertRow" } }
      },
      "unevaluatedProperties": false
    },
    "SavedTablePageFields": {
      "type": "object",
      "required": ["matching_count", "page", "page_size", "total_pages", "scope", "as_of_commit_seq"],
      "properties": {
        "matching_count": { "type": "integer", "minimum": 0 },
        "page": { "$ref": "#/$defs/SavedReadPage" },
        "page_size": { "$ref": "#/$defs/SavedReadPageSize" },
        "total_pages": { "type": "integer", "minimum": 0 },
        "scope": { "$ref": "#/$defs/SavedRecordScope" },
        "as_of_commit_seq": { "$ref": "#/$defs/SavedCommitSequence" }
      }
    },
    "SavedRecordScope": {
      "type": "object",
      "required": ["from_ts", "to_ts", "provider", "run_id"],
      "additionalProperties": false,
      "properties": {
        "from_ts": { "$ref": "#/$defs/SavedAlertScopeBound" },
        "to_ts": { "$ref": "#/$defs/SavedAlertScopeBound" },
        "provider": { "enum": ["trained", "mock", "all"] },
        "run_id": { "type": ["string", "null"] }
      }
    },
    "SavedAlertRow": {
      "type": "object",
      "required": [
        "alert_id", "request_id", "category", "category_label", "analyzed_at", "endpoint",
        "confidence", "mode", "model_id", "model_version", "source", "run_id"
      ],
      "additionalProperties": false,
      "properties": {
        "alert_id": { "type": "string" },
        "request_id": { "type": "string" },
        "category": { "type": "string" },
        "category_label": { "type": ["string", "null"] },
        "analyzed_at": { "$ref": "#/$defs/SavedAlertUtcTimestamp" },
        "endpoint": { "type": ["string", "null"] },
        "confidence": { "type": "number", "minimum": 0, "maximum": 1 },
        "mode": { "enum": ["manual", "simulation", "bulk"] },
        "model_id": { "$ref": "#/$defs/ModelId" },
        "model_version": { "type": "string" },
        "source": { "$ref": "#/$defs/Provider" },
        "run_id": { "type": ["string", "null"] }
      }
    },
    "SavedRequestSummary": {
      "$ref": "#/$defs/SavedRequestFields",
      "unevaluatedProperties": false
    },
    "SavedRequestFields": {
      "type": "object",
      "required": [
        "request_id", "analyzed_at", "method", "endpoint", "mode", "model_id", "model_name", "model_version",
        "source", "verdict", "class_id", "class_label", "confidence", "inference_time_ms", "run_id"
      ],
      "properties": {
        "request_id": { "type": "string" },
        "analyzed_at": { "$ref": "#/$defs/SavedAlertUtcTimestamp" },
        "method": { "type": "string" },
        "endpoint": { "type": ["string", "null"] },
        "mode": { "enum": ["manual", "simulation", "bulk"] },
        "model_id": { "$ref": "#/$defs/ModelId" },
        "model_name": { "type": "string" },
        "model_version": { "type": "string" },
        "source": { "$ref": "#/$defs/Provider" },
        "verdict": { "enum": ["normal", "malicious"] },
        "class_id": { "type": "string" },
        "class_label": { "type": ["string", "null"] },
        "confidence": { "type": "number", "minimum": 0, "maximum": 1 },
        "inference_time_ms": { "type": "number", "minimum": 0 },
        "run_id": { "type": ["string", "null"] }
      }
    },
    "SavedRequestDetail": {
      "type": "object",
      "additionalProperties": false,
      "required": ["summary", "request_text", "request_text_availability", "reference_label", "alert_id"],
      "properties": {
        "summary": { "$ref": "#/$defs/SavedRequestSummary" },
        "request_text": { "type": ["string", "null"] },
        "request_text_availability": { "enum": ["available", "unavailable"] },
        "reference_label": { "type": ["string", "null"] },
        "alert_id": { "type": ["string", "null"] }
      },
      "if": { "properties": { "request_text_availability": { "const": "available" } } },
      "then": { "properties": { "request_text": { "type": "string" } } },
      "else": { "properties": { "request_text": { "type": "null" } } }
    },
    "SavedAlertDetail": {
      "type": "object",
      "additionalProperties": false,
      "required": ["summary", "request", "request_availability"],
      "properties": {
        "summary": { "$ref": "#/$defs/SavedAlertRow" },
        "request": { "anyOf": [{ "$ref": "#/$defs/SavedRequestSummary" }, { "type": "null" }] },
        "request_availability": { "enum": ["available", "unavailable"] }
      },
      "if": { "properties": { "request_availability": { "const": "available" } } },
      "then": { "properties": { "request": { "type": "object" } } },
      "else": { "properties": { "request": { "type": "null" } } }
    },
    "BenchmarkResponse": {
      "type": "object",
      "additionalProperties": false,
      "required": [
        "benchmark_schema_version", "bundle_id", "dataset_revision", "feature_schema_version", "feature_names",
        "label_schema_version", "classes", "evaluation_split", "split_id", "models", "evidence_is_current",
        "measurements", "recommendation", "current_recommendation_available", "held_out_comparison",
        "computational", "experiments", "dataset_preparation", "files"
      ],
      "properties": {
        "benchmark_schema_version": { "type": "integer", "const": 1 },
        "bundle_id": { "type": "string", "minLength": 1 },
        "dataset_revision": { "type": "string", "minLength": 1 },
        "feature_schema_version": { "type": "integer", "minimum": 1 },
        "feature_names": {
          "type": "array", "minItems": 1, "uniqueItems": true, "items": { "type": "string", "minLength": 1 }
        },
        "label_schema_version": { "type": "integer", "minimum": 1 },
        "classes": { "type": "array", "minItems": 2, "items": { "$ref": "#/$defs/BenchmarkClass" } },
        "evaluation_split": { "const": "test" },
        "split_id": { "type": "string", "minLength": 1 },
        "models": {
          "type": "object",
          "propertyNames": { "$ref": "#/$defs/ModelId" },
          "required": ["logistic_regression", "decision_tree", "ann"],
          "additionalProperties": { "$ref": "#/$defs/BenchmarkModelStatus" }
        },
        "evidence_is_current": { "type": "boolean" },
        "computational": {
          "type": "object",
          "required": ["logistic_regression", "decision_tree", "ann"],
          "propertyNames": { "$ref": "#/$defs/ModelId" },
          "additionalProperties": { "$ref": "#/$defs/BenchmarkComputationalRecord" }
        },
        "experiments": { "$ref": "#/$defs/BenchmarkExperiments" },
        "dataset_preparation": { "$ref": "#/$defs/BenchmarkDatasetPreparation" },
        "files": { "type": "array", "items": { "$ref": "#/$defs/BenchmarkEvidenceFile" } },
        "measurements": {
          "anyOf": [
            {
              "type": "object",
              "additionalProperties": false,
              "minProperties": 1,
              "properties": {
                "validation": {
                  "type": "object",
                  "propertyNames": { "$ref": "#/$defs/ModelId" },
                  "minProperties": 1,
                  "additionalProperties": { "$ref": "#/$defs/BenchmarkValidationMeasurement" }
                },
                "held_out": {
                  "type": "object",
                  "propertyNames": { "$ref": "#/$defs/ModelId" },
                  "required": ["logistic_regression", "decision_tree", "ann"],
                  "additionalProperties": { "$ref": "#/$defs/BenchmarkHeldOutModel" }
                }
              }
            },
            { "type": "null" }
          ]
        },
        "recommendation": {
          "type": "object",
          "additionalProperties": false,
          "required": ["recommended_model_ids", "reason"],
          "properties": {
            "recommended_model_ids": {
              "type": "array", "maxItems": 3, "uniqueItems": true, "items": { "$ref": "#/$defs/ModelId" }
            },
            "reason": {
              "anyOf": [
                {
                  "$ref": "#/$defs/ReadinessReason",
                  "properties": { "code": { "enum": ["BENCHMARK_IDENTITY_MISMATCH", "VALIDATION_UNAVAILABLE"] } }
                },
                { "type": "null" }
              ]
            }
          }
        },
        "current_recommendation_available": { "type": "boolean" },
        "held_out_comparison": {
          "$ref": "#/$defs/BenchmarkHeldOutStatus",
          "unevaluatedProperties": false
        }
      },
      "if": { "properties": { "current_recommendation_available": { "const": true } } },
      "then": {
        "properties": {
          "evidence_is_current": { "const": true },
          "measurements": {
            "type": "object",
            "required": ["validation"],
            "properties": { "validation": { "required": ["logistic_regression", "decision_tree", "ann"] } }
          },
          "recommendation": {
            "properties": { "recommended_model_ids": { "minItems": 1 }, "reason": { "type": "null" } }
          }
        }
      },
      "else": {
        "properties": {
          "recommendation": {
            "properties": { "recommended_model_ids": { "maxItems": 0 }, "reason": { "type": "object" } }
          }
        }
      }
    },
    "BenchmarkEvidenceFile": {
      "type": "object",
      "additionalProperties": false,
      "required": ["file_id", "title", "availability", "url"],
      "properties": {
        "file_id": { "type": "string", "pattern": "^[A-Za-z0-9_-]{1,128}$" },
        "title": { "type": "string", "minLength": 1 },
        "availability": { "enum": ["available", "unavailable"] },
        "url": { "type": ["string", "null"] }
      },
      "if": { "properties": { "availability": { "const": "available" } } },
      "then": { "properties": { "url": { "type": "string", "pattern": "^/api/v1/evidence/files/[A-Za-z0-9_-]{1,128}$" } } },
      "else": { "properties": { "url": { "type": "null" } } }
    },
    "BenchmarkExportedRecord": {
      "type": "object",
      "required": ["status", "reason", "record"],
      "properties": {
        "status": { "enum": ["current", "historical", "unavailable"] },
        "reason": { "anyOf": [{ "$ref": "#/$defs/ReadinessReason" }, { "type": "null" }] },
        "record": { "type": ["object", "null"] }
      },
      "allOf": [
        {
          "if": { "properties": { "status": { "const": "current" } } },
          "then": { "properties": { "reason": { "type": "null" }, "record": { "type": "object" } } }
        },
        {
          "if": { "properties": { "status": { "const": "historical" } } },
          "then": { "properties": {
            "reason": { "type": "object", "properties": { "code": { "const": "EVIDENCE_PROVENANCE_MISMATCH" } } },
            "record": { "type": "object" }
          } }
        },
        {
          "if": { "properties": { "status": { "const": "unavailable" } } },
          "then": { "properties": {
            "reason": { "type": "object", "properties": { "code": { "enum": ["EVIDENCE_RECORD_MISSING", "EVIDENCE_RECORD_INVALID"] } } },
            "record": { "type": "null" }
          } }
        }
      ],
      "additionalProperties": false
    },
    "BenchmarkExportedCohort": {
      "type": "object",
      "required": ["split", "split_id", "sample_count"],
      "properties": {
        "split": { "enum": ["train", "validation", "test", "external"] },
        "split_id": { "type": "string", "minLength": 1 },
        "sample_count": { "type": "integer", "minimum": 0 },
        "dataset_revision": { "type": ["string", "null"], "minLength": 1 }
      },
      "additionalProperties": false
    },
    "BenchmarkExportedObservation": {
      "type": "object",
      "required": ["value"],
      "properties": {
        "value": { "type": ["number", "null"], "minimum": 0 },
        "reason": { "$ref": "#/$defs/ReadinessReason" }
      },
      "if": { "properties": { "value": { "type": "null" } } },
      "then": { "required": ["reason"] },
      "else": { "not": { "required": ["reason"] } }
    },
    "BenchmarkComputationalMetric": {
      "$ref": "#/$defs/BenchmarkExportedRecord",
      "properties": {
        "record": { "if": { "type": "object" }, "then": {
          "$ref": "#/$defs/BenchmarkExportedObservation",
          "required": ["unit"],
          "properties": {
            "unit": { "type": "string", "minLength": 1 },
            "cohort": { "anyOf": [{ "$ref": "#/$defs/BenchmarkExportedCohort" }, { "type": "null" }] },
            "scope": { "type": ["string", "null"], "minLength": 1 },
            "aggregates": {
              "type": "object",
              "additionalProperties": { "$ref": "#/$defs/BenchmarkExportedObservation", "unevaluatedProperties": false }
            },
            "aggregates_reason": { "$ref": "#/$defs/ReadinessReason" }
          },
          "unevaluatedProperties": false
        } }
      }
    },
    "BenchmarkComputationalRecord": {
      "$ref": "#/$defs/BenchmarkExportedRecord",
      "properties": {
        "record": { "if": { "type": "object" }, "then": {
          "required": ["dataset_revision", "model_version", "measurement_conditions", "metrics"],
          "properties": {
            "dataset_revision": { "type": "string", "minLength": 1 },
            "model_version": { "type": "string", "minLength": 1 },
            "measurement_conditions": {
              "type": "object",
              "required": ["hardware", "software_versions", "timing_protocol"],
              "properties": {
                "hardware": { "type": "string", "minLength": 1 },
                "software_versions": { "type": "object", "minProperties": 1, "additionalProperties": { "type": "string", "minLength": 1 } },
                "timing_protocol": { "type": "string", "minLength": 1 }
              },
              "additionalProperties": false
            },
            "metrics": {
              "type": "object",
              "required": ["training_wall_time", "peak_training_ram", "inference_latency", "throughput", "serialized_model_size"],
              "propertyNames": { "enum": ["training_wall_time", "peak_training_ram", "inference_latency", "throughput", "serialized_model_size"] },
              "properties": {
                "inference_latency": {
                  "properties": { "record": { "if": { "type": "object" }, "then": {
                    "required": ["scope"], "properties": { "scope": { "type": "string", "minLength": 1 } }
                  } } }
                }
              },
              "patternProperties": {
                ".+": { "$ref": "#/$defs/BenchmarkComputationalMetric" },
                "^(training_wall_time|peak_training_ram|inference_latency|throughput)$": {
                  "properties": { "record": { "if": { "type": "object" }, "then": {
                    "required": ["cohort"], "properties": { "cohort": { "type": "object" } }
                  } } }
                }
              }
            }
          },
          "additionalProperties": false
        } }
      }
    },
    "BenchmarkExperimentResult": {
      "$ref": "#/$defs/BenchmarkExportedRecord",
      "properties": {
        "record": { "if": { "type": "object" }, "then": {
          "required": ["value"],
          "properties": {
            "value": {},
            "unit": { "type": ["string", "null"], "minLength": 1 },
            "cohort": { "anyOf": [{ "$ref": "#/$defs/BenchmarkExportedCohort" }, { "type": "null" }] },
            "reason": { "$ref": "#/$defs/ReadinessReason" }
          },
          "if": { "properties": { "value": { "type": "null" } } },
          "then": { "required": ["reason"] },
          "else": { "not": { "required": ["reason"] } },
          "additionalProperties": false
        } }
      }
    },
    "BenchmarkExperimentRecord": {
      "$ref": "#/$defs/BenchmarkExportedRecord",
      "properties": {
        "record": { "if": { "type": "object" }, "then": {
          "required": [
            "model_id", "model_version", "dataset_revision", "configuration", "seed", "changed_variable",
            "cohort", "protocol", "measurement_conditions", "results"
          ],
          "properties": {
            "model_id": { "$ref": "#/$defs/ModelId" },
            "model_version": { "type": "string", "minLength": 1 },
            "dataset_revision": { "type": "string", "minLength": 1 },
            "configuration": { "type": "object" },
            "seed": { "type": "integer", "minimum": 0 },
            "changed_variable": { "type": "string", "minLength": 1 },
            "cohort": { "$ref": "#/$defs/BenchmarkExportedCohort" },
            "protocol": { "type": "string", "minLength": 1 },
            "measurement_conditions": {
              "type": "object",
              "required": ["hardware", "software_versions"],
              "properties": {
                "hardware": { "type": "string", "minLength": 1 },
                "software_versions": { "type": "object", "minProperties": 1, "additionalProperties": { "type": "string", "minLength": 1 } }
              },
              "additionalProperties": false
            },
            "results": { "type": "object", "minProperties": 1, "additionalProperties": { "$ref": "#/$defs/BenchmarkExperimentResult" } },
            "results_reason": { "$ref": "#/$defs/ReadinessReason" },
            "evidence_file_ids": { "type": "array", "items": { "type": "string", "pattern": "^[A-Za-z0-9_-]{1,128}$" } },
            "evidence_file_ids_reason": { "$ref": "#/$defs/ReadinessReason" }
          },
          "additionalProperties": false
        } }
      }
    },
    "BenchmarkExperiments": {
      "type": "object",
      "required": ["status", "reason", "records"],
      "properties": {
        "status": { "enum": ["current", "historical", "unavailable"] },
        "reason": { "anyOf": [{ "$ref": "#/$defs/ReadinessReason" }, { "type": "null" }] },
        "records": {
          "type": "object",
          "propertyNames": { "pattern": "^[A-Za-z0-9_-]{1,128}$" },
          "additionalProperties": { "$ref": "#/$defs/BenchmarkExperimentRecord" }
        }
      },
      "if": { "properties": { "status": { "const": "current" } } },
      "then": { "properties": { "reason": { "type": "null" }, "records": { "minProperties": 1 } } },
      "else": { "properties": { "reason": { "type": "object" } } },
      "additionalProperties": false
    },
    "BenchmarkDatasetSplit": {
      "type": "object",
      "required": ["split_id", "size", "label_support"],
      "properties": {
        "split_id": { "type": "string", "minLength": 1 },
        "size": { "type": "integer", "minimum": 0 },
        "label_support": { "type": "object", "additionalProperties": { "type": "integer", "minimum": 0 } }
      },
      "additionalProperties": false
    },
    "BenchmarkDatasetPreparation": {
      "$ref": "#/$defs/BenchmarkExportedRecord",
      "properties": {
        "record": { "if": { "type": "object" }, "then": {
          "required": ["dataset_revision", "label_schema_version", "class_ids", "splits", "preprocessing"],
          "properties": {
            "dataset_revision": { "type": "string", "minLength": 1 },
            "label_schema_version": { "type": "integer", "minimum": 1 },
            "class_ids": { "type": "array", "minItems": 1, "uniqueItems": true, "items": { "type": "string", "minLength": 1 } },
            "splits": {
              "type": "object",
              "required": ["train", "validation", "test"],
              "propertyNames": { "enum": ["train", "validation", "test"] },
              "additionalProperties": { "$ref": "#/$defs/BenchmarkDatasetSplit" }
            },
            "preprocessing": {
              "type": "object",
              "required": ["feature_schema_version", "feature_names", "fit_split_id", "preprocessor_sha256"],
              "properties": {
                "feature_schema_version": { "type": "integer", "minimum": 1 },
                "feature_names": { "type": "array", "minItems": 1, "items": { "type": "string", "minLength": 1 } },
                "fit_split_id": { "type": "string", "minLength": 1 },
                "preprocessor_sha256": { "type": "string", "pattern": "^[0-9a-f]{64}$" }
              },
              "additionalProperties": false
            },
            "label_verification": { "type": ["object", "null"] },
            "cleaning": { "type": ["object", "null"] },
            "duplicate_grouping": { "type": ["object", "null"] },
            "training_subset": { "type": ["object", "null"] },
            "context_reasons": { "type": "object", "additionalProperties": { "$ref": "#/$defs/ReadinessReason" } }
          },
          "additionalProperties": false
        } }
      }
    },
    "BenchmarkHeldOutStatus": {
      "type": "object",
      "required": ["status", "reason"],
      "properties": {
        "status": { "enum": ["current", "historical", "unavailable"] },
        "reason": {
          "anyOf": [
            {
              "$ref": "#/$defs/ReadinessReason",
              "properties": {
                "code": { "enum": [
                  "HELD_OUT_UNAVAILABLE", "HELD_OUT_IDENTITY_MISMATCH", "HELD_OUT_CLASS_ORDER_MISMATCH",
                  "HELD_OUT_DETAIL_UNAVAILABLE", "HELD_OUT_INCOMPARABLE"
                ] }
              }
            },
            { "type": "null" }
          ]
        }
      },
      "if": { "properties": { "status": { "const": "current" } } },
      "then": { "properties": { "reason": { "type": "null" } } },
      "else": { "properties": { "reason": { "type": "object" } } }
    },
    "BenchmarkHeldOutModel": {
      "$ref": "#/$defs/BenchmarkHeldOutStatus",
      "unevaluatedProperties": false,
      "required": ["result"],
      "properties": {
        "result": { "anyOf": [{ "$ref": "#/$defs/BenchmarkHeldOutResult" }, { "type": "null" }] }
      }
    },
    "BenchmarkHeldOutSummary": {
      "type": "object",
      "required": [
        "dataset_revision", "split_id", "sample_count", "model_version", "protocol", "metrics", "metric_reasons"
      ],
      "properties": {
        "dataset_revision": { "type": ["string", "null"], "minLength": 1 },
        "split_id": { "type": ["string", "null"], "minLength": 1 },
        "sample_count": { "type": ["integer", "null"], "minimum": 0 },
        "model_version": { "type": ["string", "null"], "minLength": 1 },
        "protocol": {
          "anyOf": [{ "$ref": "#/$defs/BenchmarkHeldOutProtocol" }, { "type": "null" }]
        },
        "metrics": {
          "type": "object",
          "required": [
            "accuracy", "precision", "recall", "f1", "macro_f1", "weighted_f1",
            "attack_false_positive_rate", "attack_false_negative_rate"
          ],
          "maxProperties": 8,
          "additionalProperties": { "$ref": "#/$defs/BenchmarkRate" }
        },
        "metric_reasons": {
          "type": "object",
          "propertyNames": { "enum": [
            "accuracy", "precision", "recall", "f1", "macro_f1", "weighted_f1",
            "attack_false_positive_rate", "attack_false_negative_rate"
          ] },
          "additionalProperties": { "$ref": "#/$defs/BenchmarkHeldOutMetricReason" }
        }
      }
    },
    "BenchmarkHeldOutResult": {
      "$ref": "#/$defs/BenchmarkHeldOutSummary",
      "unevaluatedProperties": false,
      "required": ["per_class", "confusion_matrix", "detail_reasons"],
      "properties": {
        "per_class": {
          "type": ["array", "null"], "minItems": 2,
          "items": { "$ref": "#/$defs/BenchmarkHeldOutClassResult" }
        },
        "confusion_matrix": {
          "anyOf": [{ "$ref": "#/$defs/BenchmarkConfusionMatrix" }, { "type": "null" }]
        },
        "detail_reasons": {
          "type": "object",
          "propertyNames": { "enum": ["per_class", "confusion_matrix", "reference_support"] },
          "additionalProperties": {
            "$ref": "#/$defs/ReadinessReason",
            "properties": { "code": { "const": "HELD_OUT_DETAIL_UNAVAILABLE" } }
          }
        }
      }
    },
    "BenchmarkHeldOutProtocol": {
      "type": "object",
      "additionalProperties": false,
      "required": ["id", "class_ids", "averaging", "undefined_class"],
      "properties": {
        "id": { "type": ["string", "null"], "minLength": 1 },
        "class_ids": { "type": ["array", "null"], "minItems": 1, "items": { "type": "string", "minLength": 1 } },
        "averaging": {
          "type": ["object", "null"],
          "additionalProperties": false,
          "required": ["precision", "recall", "f1", "macro_f1", "weighted_f1"],
          "properties": {
            "precision": { "enum": ["micro", "macro", "weighted", null] },
            "recall": { "enum": ["micro", "macro", "weighted", null] },
            "f1": { "enum": ["micro", "macro", "weighted", null] },
            "macro_f1": { "enum": ["macro", null] },
            "weighted_f1": { "enum": ["weighted", null] }
          }
        },
        "undefined_class": { "enum": ["zero", "exclude", "undefined", null] }
      }
    },
    "BenchmarkRate": { "type": ["number", "null"], "minimum": 0, "maximum": 1 },
    "BenchmarkHeldOutMetricReason": {
      "$ref": "#/$defs/ReadinessReason",
      "properties": {
        "code": { "enum": [
          "UNDEFINED_METRIC", "METRIC_UNAVAILABLE", "INVALID_METRIC", "NO_NORMAL_SAMPLES", "NO_ATTACK_SAMPLES"
        ] }
      }
    },
    "BenchmarkHeldOutClassResult": {
      "type": "object",
      "additionalProperties": false,
      "required": ["class_id", "support", "metrics", "metric_reasons"],
      "properties": {
        "class_id": { "type": "string", "minLength": 1 },
        "support": { "type": "integer", "minimum": 0 },
        "metrics": {
          "type": "object",
          "required": ["precision", "recall", "f1"],
          "maxProperties": 3,
          "additionalProperties": { "$ref": "#/$defs/BenchmarkRate" }
        },
        "metric_reasons": {
          "type": "object",
          "propertyNames": { "enum": ["precision", "recall", "f1"] },
          "additionalProperties": { "$ref": "#/$defs/BenchmarkHeldOutMetricReason" }
        }
      }
    },
    "BenchmarkConfusionMatrix": {
      "type": "object",
      "additionalProperties": false,
      "required": ["class_ids", "counts", "row_shares", "row_share_reasons"],
      "properties": {
        "class_ids": {
          "type": "array", "minItems": 2, "uniqueItems": true, "items": { "type": "string", "minLength": 1 }
        },
        "counts": {
          "type": "array", "minItems": 2,
          "items": { "type": "array", "minItems": 2, "items": { "type": "integer", "minimum": 0 } }
        },
        "row_shares": {
          "type": "array", "minItems": 2,
          "items": { "type": "array", "minItems": 2, "items": { "$ref": "#/$defs/BenchmarkRate" } }
        },
        "row_share_reasons": {
          "type": "object",
          "additionalProperties": {
            "$ref": "#/$defs/ReadinessReason",
            "properties": { "code": { "const": "ZERO_REFERENCE_SUPPORT" } }
          }
        }
      }
    },
    "BenchmarkValidationMeasurement": {
      "type": "object",
      "additionalProperties": false,
      "required": [
        "dataset_revision", "split_id", "sample_count", "model_version", "protocol", "measurement_conditions",
        "macro_f1", "false_positive_rate", "attack_recall", "inference_latency_ms", "metric_reasons"
      ],
      "properties": {
        "dataset_revision": { "type": "string", "minLength": 1 },
        "split_id": { "type": ["string", "null"], "minLength": 1 },
        "sample_count": { "type": "integer", "minimum": 1 },
        "model_version": { "type": ["string", "null"], "minLength": 1 },
        "protocol": {
          "type": ["object", "null"],
          "additionalProperties": false,
          "required": ["class_ids", "averaging", "undefined_class"],
          "properties": {
            "class_ids": { "type": "array", "minItems": 1, "items": { "type": "string", "minLength": 1 } },
            "averaging": { "type": "string", "minLength": 1 },
            "undefined_class": { "type": "string", "minLength": 1 }
          }
        },
        "measurement_conditions": {
          "type": "object",
          "additionalProperties": false,
          "required": ["hardware", "software_versions", "timing_protocol", "timing_sample_count"],
          "properties": {
            "hardware": { "type": "string", "minLength": 1 },
            "software_versions": { "type": "object", "minProperties": 1, "additionalProperties": { "type": "string", "minLength": 1 } },
            "timing_protocol": { "type": "string", "minLength": 1 },
            "timing_sample_count": { "type": "integer", "minimum": 0 }
          }
        },
        "macro_f1": { "type": ["number", "null"], "minimum": 0, "maximum": 1 },
        "false_positive_rate": { "type": ["number", "null"], "minimum": 0, "maximum": 1 },
        "attack_recall": { "type": ["number", "null"], "minimum": 0, "maximum": 1 },
        "inference_latency_ms": { "type": ["number", "null"], "minimum": 0 },
        "metric_reasons": {
          "type": "object",
          "propertyNames": { "enum": ["macro_f1", "false_positive_rate", "attack_recall", "inference_latency_ms"] },
          "additionalProperties": {
            "$ref": "#/$defs/ReadinessReason",
            "properties": { "code": { "enum": ["NO_NORMAL_SAMPLES", "NO_ATTACK_SAMPLES", "NO_TIMING_SAMPLES", "UNDEFINED_METRIC"] } }
          }
        }
      }
    },
    "BenchmarkClass": {
      "type": "object",
      "additionalProperties": false,
      "required": ["index", "class_id", "display_label", "source_labels"],
      "properties": {
        "index": { "type": "integer", "minimum": 0 },
        "class_id": { "type": "string", "minLength": 1 },
        "display_label": { "type": "string", "minLength": 1 },
        "source_labels": { "type": "array", "minItems": 1, "items": { "type": "string", "minLength": 1 } }
      }
    },
    "BenchmarkModelStatus": {
      "type": "object",
      "additionalProperties": false,
      "required": ["model_version", "source", "installed_revision", "evidence_revision", "evidence_is_current"],
      "properties": {
        "model_version": { "type": ["string", "null"], "minLength": 1 },
        "source": { "enum": ["trained", null] },
        "installed_revision": { "type": ["string", "null"], "minLength": 1 },
        "evidence_revision": { "type": ["string", "null"], "minLength": 1 },
        "evidence_is_current": { "type": "boolean" }
      }
    },
    "OverviewResponse": {
      "type": "object",
      "required": ["scope", "as_of_commit_seq", "read_at", "activity", "recent_alerts", "readiness", "benchmark"],
      "additionalProperties": false,
      "properties": {
        "scope": { "anyOf": [{ "$ref": "#/$defs/SavedRecordScope" }, { "type": "null" }] },
        "as_of_commit_seq": { "type": ["integer", "null"], "minimum": 0 },
        "read_at": { "$ref": "#/$defs/SavedAlertUtcTimestamp", "maxLength": 24 },
        "activity": {
          "$ref": "#/$defs/OverviewSection",
          "properties": { "data": { "anyOf": [{ "$ref": "#/$defs/OverviewActivity" }, { "type": "null" }] } }
        },
        "recent_alerts": {
          "$ref": "#/$defs/OverviewSection",
          "properties": { "data": { "anyOf": [{ "$ref": "#/$defs/OverviewRecentAlerts" }, { "type": "null" }] } }
        },
        "readiness": {
          "$ref": "#/$defs/OverviewSection",
          "properties": { "data": { "anyOf": [{ "$ref": "#/$defs/ReadinessResponse" }, { "type": "null" }] } }
        },
        "benchmark": {
          "type": "object",
          "required": ["status", "reason", "data", "selected_model_id", "model", "evidence_readiness"],
          "additionalProperties": false,
          "properties": {
            "status": { "enum": ["available", "unavailable"] },
            "reason": { "anyOf": [{ "$ref": "#/$defs/ReadinessReason" }, { "type": "null" }] },
            "data": { "type": ["object", "null"] },
            "selected_model_id": { "anyOf": [{ "$ref": "#/$defs/ModelId" }, { "type": "null" }] },
            "model": { "anyOf": [{ "$ref": "#/$defs/ModelReadinessEntry" }, { "type": "null" }] },
            "evidence_readiness": { "anyOf": [{ "$ref": "#/$defs/ComponentReadiness" }, { "type": "null" }] }
          },
          "if": { "properties": { "status": { "const": "available" } } },
          "then": { "properties": {
            "reason": { "type": "null" },
            "selected_model_id": { "$ref": "#/$defs/ModelId" },
            "model": { "type": "object", "properties": { "status": { "const": "ready" }, "source": { "const": "trained" } } },
            "evidence_readiness": { "type": "object" },
            "data": {
              "$ref": "#/$defs/BenchmarkHeldOutSummary",
              "unevaluatedProperties": false,
              "properties": {
                "dataset_revision": { "type": "string" },
                "split_id": { "type": "string" },
                "sample_count": { "type": "integer", "minimum": 1 },
                "model_version": { "type": "string" },
                "protocol": {
                  "type": "object",
                  "properties": {
                    "id": { "type": "string" },
                    "class_ids": { "type": "array" },
                    "averaging": { "type": "object", "additionalProperties": { "type": "string" } },
                    "undefined_class": { "type": "string" }
                  }
                }
              }
            }
          } },
          "else": { "properties": {
            "data": { "type": "null" },
            "reason": { "type": "object", "properties": { "code": { "enum": [
              "MODEL_NOT_SELECTED", "MODEL_UNAVAILABLE", "EVIDENCE_UNAVAILABLE",
              "BENCHMARK_SCORES_UNAVAILABLE", "BENCHMARK_UNAVAILABLE"
            ] } } }
          } }
        }
      },
      "if": { "properties": { "scope": { "type": "null" } } },
      "then": { "properties": {
        "as_of_commit_seq": { "type": "null" },
        "activity": { "properties": { "status": { "const": "unavailable" } } },
        "recent_alerts": { "properties": { "status": { "const": "unavailable" } } }
      } },
      "else": { "properties": { "as_of_commit_seq": { "$ref": "#/$defs/SavedCommitSequence" } } }
    },
    "OverviewSection": {
      "type": "object",
      "required": ["status", "reason", "data"],
      "additionalProperties": false,
      "properties": {
        "status": { "enum": ["available", "unavailable"] },
        "reason": { "anyOf": [{ "$ref": "#/$defs/ReadinessReason" }, { "type": "null" }] },
        "data": { "type": ["object", "null"] }
      },
      "if": { "properties": { "status": { "const": "available" } } },
      "then": { "properties": { "reason": { "type": "null" }, "data": { "type": "object" } } },
      "else": { "properties": { "reason": { "$ref": "#/$defs/ReadinessReason" }, "data": { "type": "null" } } }
    },
    "OverviewScopeFilter": {
      "$ref": "#/$defs/SavedScopeQuery",
      "required": ["provider", "as_of_commit_seq"],
      "properties": {
        "from_ts": { "$ref": "#/$defs/SavedAlertUtcTimestamp", "maxLength": 24 },
        "to_ts": { "$ref": "#/$defs/SavedAlertUtcTimestamp", "maxLength": 24 }
      },
      "unevaluatedProperties": false
    },
    "OverviewRecentAlerts": {
      "type": "object",
      "required": ["alert_filter", "rows"],
      "additionalProperties": false,
      "properties": {
        "alert_filter": { "$ref": "#/$defs/OverviewScopeFilter" },
        "rows": { "type": "array", "maxItems": 5, "items": { "$ref": "#/$defs/SavedAlertRow" } }
      }
    },
    "OverviewActivity": {
      "type": "object",
      "required": [
        "has_saved_traffic", "history_filter", "total_predictions", "normal_predictions", "malicious_predictions",
        "malicious_share", "mean_inference_time_ms", "mean_inference_sample_count", "categories", "timeline"
      ],
      "additionalProperties": false,
      "properties": {
        "has_saved_traffic": { "type": "boolean" },
        "history_filter": { "$ref": "#/$defs/OverviewScopeFilter" },
        "total_predictions": { "type": "integer", "minimum": 0 },
        "normal_predictions": { "type": "integer", "minimum": 0 },
        "malicious_predictions": { "type": "integer", "minimum": 0 },
        "malicious_share": { "type": ["number", "null"], "minimum": 0, "maximum": 1 },
        "mean_inference_time_ms": { "type": ["number", "null"], "minimum": 0 },
        "mean_inference_sample_count": { "type": "integer", "minimum": 0 },
        "categories": {
          "type": "array",
          "items": { "$ref": "#/$defs/SavedCategoryBucket" }
        },
        "timeline": {
          "type": "object",
          "required": ["from_ts", "to_ts", "interval_minutes", "zone", "bins"],
          "additionalProperties": false,
          "properties": {
            "from_ts": { "$ref": "#/$defs/SavedAlertScopeBound" },
            "to_ts": { "$ref": "#/$defs/SavedAlertScopeBound" },
            "interval_minutes": { "type": ["integer", "null"], "minimum": 1 },
            "zone": { "const": "UTC" },
            "bins": {
              "type": "array",
              "maxItems": 120,
              "items": {
                "type": "object",
                "required": ["from_ts", "to_ts", "count", "history_filter"],
                "additionalProperties": false,
                "properties": {
                  "from_ts": { "$ref": "#/$defs/SavedAlertUtcTimestamp", "maxLength": 24 },
                  "to_ts": { "$ref": "#/$defs/SavedAlertScopeBound" },
                  "count": { "type": "integer", "minimum": 0 },
                  "history_filter": { "$ref": "#/$defs/OverviewScopeFilter" }
                }
              }
            }
          }
        }
      }
    },
    "SavedCategoryBucket": {
      "type": "object",
      "required": ["category", "category_label", "count", "alert_filter"],
      "additionalProperties": false,
      "properties": {
        "category": { "type": "string" },
        "category_label": { "type": ["string", "null"] },
        "count": { "type": "integer", "minimum": 1 },
        "alert_filter": { "$ref": "#/$defs/AlertDrillDown" }
      }
    },
    "ThreatSummary": {
      "type": "object",
      "required": [
        "scope", "as_of_commit_seq", "read_at", "has_saved_traffic", "alert_filter", "total_alerts",
        "distinct_categories", "unknown_endpoint_count", "unknown_endpoint_filter", "timeline", "categories", "known_endpoints"
      ],
      "additionalProperties": false,
      "properties": {
        "scope": {
          "type": "object",
          "required": ["from_ts", "to_ts", "provider", "run_id", "category", "endpoint", "include_unknown_endpoint"],
          "additionalProperties": false,
          "properties": {
            "from_ts": { "$ref": "#/$defs/SavedAlertScopeBound" },
            "to_ts": { "$ref": "#/$defs/SavedAlertScopeBound" },
            "provider": { "enum": ["trained", "mock", "all"] },
            "run_id": { "type": ["string", "null"] },
            "category": { "type": ["string", "null"] },
            "endpoint": { "type": ["string", "null"] },
            "include_unknown_endpoint": { "type": ["boolean", "null"] }
          }
        },
        "as_of_commit_seq": { "type": "integer", "minimum": 0 },
        "read_at": { "$ref": "#/$defs/SavedAlertUtcTimestamp", "maxLength": 24 },
        "has_saved_traffic": { "type": "boolean" },
        "alert_filter": { "$ref": "#/$defs/AlertDrillDown" },
        "total_alerts": { "type": "integer", "minimum": 0 },
        "distinct_categories": { "type": "integer", "minimum": 0 },
        "unknown_endpoint_count": { "type": "integer", "minimum": 0 },
        "unknown_endpoint_filter": { "anyOf": [{ "$ref": "#/$defs/AlertDrillDown" }, { "type": "null" }] },
        "timeline": {
          "type": "object",
          "required": ["from_ts", "to_ts", "interval_minutes", "zone", "bins"],
          "additionalProperties": false,
          "properties": {
            "from_ts": { "$ref": "#/$defs/SavedAlertScopeBound" },
            "to_ts": { "$ref": "#/$defs/SavedAlertScopeBound" },
            "interval_minutes": { "type": ["integer", "null"], "minimum": 1 },
            "zone": { "const": "UTC" },
            "bins": {
              "type": "array",
              "maxItems": 120,
              "items": {
                "type": "object",
                "required": ["from_ts", "to_ts", "count", "alert_filter"],
                "additionalProperties": false,
                "properties": {
                  "from_ts": { "$ref": "#/$defs/SavedAlertUtcTimestamp", "maxLength": 24 },
                  "to_ts": { "$ref": "#/$defs/SavedAlertScopeBound" },
                  "count": { "type": "integer", "minimum": 0 },
                  "alert_filter": { "$ref": "#/$defs/AlertDrillDown" }
                }
              }
            }
          }
        },
        "categories": {
          "type": "array",
          "items": { "$ref": "#/$defs/SavedCategoryBucket" }
        },
        "known_endpoints": {
          "type": "array",
          "items": {
            "type": "object",
            "required": ["endpoint", "endpoint_filter", "count", "alert_filter"],
            "additionalProperties": false,
            "properties": {
              "endpoint": { "type": "string" },
              "endpoint_filter": { "type": "string", "pattern": "^[A-Za-z0-9_-]+$" },
              "count": { "type": "integer", "minimum": 1 },
              "alert_filter": { "$ref": "#/$defs/AlertDrillDown" }
            }
          }
        }
      }
    },
    "AlertDrillDown": {
      "$ref": "#/$defs/AlertScopeQuery",
      "required": ["provider", "as_of_commit_seq"],
      "properties": {
        "from_ts": { "$ref": "#/$defs/SavedAlertUtcTimestamp", "maxLength": 24 },
        "to_ts": { "$ref": "#/$defs/SavedAlertUtcTimestamp", "maxLength": 24 }
      },
      "unevaluatedProperties": false
    },
    "SavedAlertScopeBound": {
      "description": "A normalized UTC query bound with exactly three fractional digits, or null.",
      "anyOf": [{ "$ref": "#/$defs/SavedAlertUtcTimestamp", "maxLength": 24 }, { "type": "null" }]
    },
    "SavedAlertUtcTimestamp": {
      "type": "string",
      "description": "Normalized UTC with three fractional digits, or six when a saved timestamp includes submillisecond precision. The server validates leap-second instants.",
      "pattern": "^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]:([0-5][0-9]|60)\\.[0-9]{3}((?!000Z)[0-9]{3})?Z(?![\\s\\S])"
    },
    "B6ApiError": {
      "type": "object",
      "required": ["error"],
      "additionalProperties": false,
      "properties": {
        "error": {
          "type": "object",
          "required": ["code", "message"],
          "additionalProperties": false,
          "properties": {
            "code": { "enum": [
              "INVALID_HOST", "ORIGIN_FORBIDDEN", "UNSUPPORTED_MEDIA_TYPE", "INVALID_JSON", "INVALID_INPUT",
              "RECORD_NOT_FOUND", "UNKNOWN_MODEL", "STORAGE_FAILED", "INTERNAL_ERROR", "METHOD_NOT_ALLOWED", "HTTP_ERROR"
            ] },
            "message": { "type": "string", "minLength": 1 }
          }
        }
      }
    },
    "ApiError": {
      "type": "object",
      "required": ["error"],
      "properties": {
        "error": {
          "type": "object",
          "required": ["code", "message"],
          "properties": {
            "code": { "type": "string" },
            "message": { "type": "string" }
          }
        }
      }
    }
  }
}
```

### Errors and readiness

| HTTP status | Code | Condition |
| --- | --- | --- |
| `400` | `INVALID_HOST` | The request Host does not match the configured API listener. |
| `400` | `INVALID_JSON` | The request body cannot be decoded as JSON. |
| `403` | `ORIGIN_FORBIDDEN` | A mutation supplies an Origin other than the configured dashboard origin. |
| `404` | `RECORD_NOT_FOUND` | The requested API resource or saved record is not found. |
| `404` | `EVIDENCE_FILE_UNAVAILABLE` | The requested indexed evidence file cannot be downloaded. |
| `405` | `METHOD_NOT_ALLOWED` | The route does not accept the supplied HTTP method. |
| `413` | `REQUEST_TOO_LARGE` | Decoded manual request text exceeds 65,536 UTF-8 bytes. |
| `413` | `PAYLOAD_TOO_LARGE` | A CSV upload exceeds the content, multipart body, or data record limit. |
| `415` | `UNSUPPORTED_MEDIA_TYPE` | The CSV validation route received an unsupported upload media type. |
| `422` | `INVALID_INPUT` | A required field is absent, has the wrong type, contains blank request text, or includes an unknown mutation field. Also used for invalid CSV or multipart uploads. |
| `422` | `UNKNOWN_MODEL` | A string model ID is outside the v1 set. |
| `503` | `MODEL_UNAVAILABLE` | The selected model or its required files failed to load, or labeled CSV validation has no applicable class map. |
| `409` | `MODEL_REVISION_MISMATCH` | A tracked submission expects a different runnable model revision or provider, or a staged reference-label map cannot be verified for the selected model. |
| `409` | `OPERATION_KEY_CONFLICT` | An operation key is already bound to another input or model selection. |
| `409` | `OPERATION_IN_PROGRESS` | The same operation is active or its outcome remains uncertain. |
| `409` | `RUN_ALREADY_ACTIVE` | A new simulation key is submitted while a nonterminal simulation owns admission. |
| `409` | `STAGING_ALREADY_USED` | A fresh bulk Start targets a stage already claimed by a committed Start. |
| `409` | `INVALID_RUN_TRANSITION` | The requested simulation control is incompatible with the persisted state. |
| `503` | `SAMPLE_PACK_UNAVAILABLE` | A new simulation cannot verify the installed sample pack against the bundle. |
| `500` | `PREDICTION_FAILED` | A ready model failed while processing otherwise valid input. |
| `500` | `STORAGE_FAILED` | A required operation lookup, reservation, or save could not be safely completed or verified. |
| `500` | `INTERNAL_ERROR` | An unexpected application failure occurred; response and operational log omit request data and exception details. |

Other Starlette HTTP exceptions retain their status and use the generic `HTTP_ERROR` code. For the B1.1 boundary, validate Host first, then a supplied mutation Origin, then JSON decoding and schema/input validation. A missing Origin is accepted. Host and Origin guard responses use the same envelope. Every response under `/api/v1/` carries `Cache-Control: no-store`.

Unavailable entries remain part of a successful `200` discovery response.

```json
{
  "error": {
    "code": "INVALID_INPUT",
    "message": "Request text must contain a non-whitespace character."
  }
}
```

## Required API operations and remaining wire details

The table lists published backend capabilities and the wire details still owned by later phases. A route may serve several capabilities.

| Operation | Required input concepts | Result or effect | Route and method |
| --- | --- | --- | --- |
| Submit and save a manual prediction | Published inputs. For dashboard work, retained operation key, expected revision and expected provider. | Prediction plus save receipt. | Extend `POST /api/v1/predictions`. Placement under D1. |
| Recover a prediction, simulation Start or bulk Start | Retained operation or Start key. | Attempt state, retry eligibility and the original committed prediction or current linked run snapshot when available. | `GET /api/v1/operations/{operation_key}`. |
| Read resource readiness or load a manual example | Local setup. Example selection if exposed. | Independent readiness and reasons. Bundled sanitized example loading performs no inference. | `GET /api/v1/readiness`. Manual example delivery remains open and may use a static asset. |
| Start simulation | Start key, selected model, expected identity and optional scheduling rate. | Durable run ID, fixed provenance, state and effective rate. | `POST /api/v1/runs/simulation`. |
| Read simulation state | Run ID or current/most-recent lookup for unscoped Live Stream. | State, effective rate, saved and failed counts and applicable failure context. | `GET /api/v1/runs/simulation/{run_id}` or `GET /api/v1/runs/simulation/current`. |
| Control simulation | Run ID and action. Required rate for `set_speed`. | Updated state and effective rate. | Published under [Simulation and run recovery](#simulation-and-run-recovery). |
| Validate and stage CSV | Raw `text/csv` or one `file` part in `multipart/form-data`. | Validation summary, record-numbered reasons, and an opaque stage ID. | [`POST /api/v1/bulk/validate`](#validate-and-stage-csv). |
| Start bulk analysis | Start key, selected model, expected identity and validated input source. | Durable run ID and initial state. | [`POST /api/v1/runs/bulk`](#start-and-read-a-staged-bulk-run). |
| Read bulk status and results | Run ID and optional page selection. | Validation, progress, observed counts and a page of item outcomes. | [`GET /api/v1/runs/bulk/{run_id}`](#start-and-read-a-staged-bulk-run). |
| Search Request History | Optional search, filters, sort, page and commit cutoff. | Saved request summaries and matching count. | [`POST /api/v1/requests/query`](#search-request-history). |
| Read Live Stream | Optional run ID for bootstrap, or explicit run ID and cursor for catch-up and waiting count. | Saved simulation results and run context. | [`GET /api/v1/traffic/live`](#read-live-stream). |
| [Read Request Detail](#read-saved-request-and-alert-details) | Opaque request ID. | Captured prediction, saved request evidence and linked alert ID. | `GET /api/v1/requests/{request_id}`. |
| [Read Alert Detail](#read-saved-request-and-alert-details) | Opaque alert ID. | Saved alert and exact related request ID and summary. | `GET /api/v1/alerts/{alert_id}`. |
| List saved alerts | Optional time, category, safe endpoint selector, provider, run, cutoff and page. | Matching count and paginated alert rows. | [`GET /api/v1/alerts`](#list-saved-alerts). |
| Read Overview activity | Time, provider, run and cutoff scope, plus optional benchmark model. | Scoped saved activity and recent alerts, component readiness and benchmark availability. | [`GET /api/v1/overview`](#read-overview). |
| Read Threat Analysis | Optional saved alert filters and snapshot cutoff. | Scoped totals, bins, distributions and alert drill-down filters. | [`GET /api/v1/threats/summary`](#read-threat-summary). |
| Read benchmark | Installed benchmark evidence. | Verified provenance, revision status, validation recommendation, and held-out comparison and model detail. | [`GET /api/v1/benchmark`](#read-benchmark-identity). |
| Read experiments or an evidence file | Installed evidence and any selected model or indexed entry. | Experiment metadata and indexed local files. | [Benchmark exports](#read-exported-computational-experiment-and-dataset-preparation-records) and [indexed files](#download-indexed-evidence-files). |

### Tracked submissions and save receipts

The tracked submission adds an opaque key, expected immutable model revision and expected provider to the selected model and input. The save receipt reports persistence status and carries a request ID only after commit. The linked alert ID applies only to a committed malicious prediction. Recovery distinguishes active, uncertain, confirmed uncommitted and committed attempts, indicates retry eligibility and returns the original committed response or accepted run ID where available. D1 and D10 govern encoding, status tokens and HTTP mappings.

| Situation | Required behavior |
| --- | --- |
| First dispatch | The browser retains the key across reloads. FastAPI reserves it against the submitted input and model selection before dispatch. Check expected revision and provider for new work and report a mismatch explicitly. |
| Replay with unchanged input and selection | Resolve the key before checking current model readiness. Return the original committed prediction and IDs or run ID even if the installed revision changed. An active attempt cannot dispatch again. |
| Key reused with different input or selection | Reject the conflict and preserve the original operation. |
| Inference fails | Return `500 PREDICTION_FAILED` without a prediction body. A tracked attempt becomes retryable only after its uncommitted state is durably confirmed. |
| Inference succeeds and the save is confirmed rolled back | Return the prediction with `save_status: failed` and null saved IDs after the empty outcome and retryable operation state are verified. Expose `failed_uncommitted` with a null result. |
| Save outcome cannot be verified | Return `200` with the prediction, `save_status: unresolved`, the operation key, and null saved IDs. Expose `uncertain` with a null result and `retry_eligible: false` when that blocked state is durably recorded. If storage or the state transition cannot be verified, keep the existing attempt blocked. |
| Save committed but confirmation was lost | Read the operation's atomically stored response. Return the original prediction and saved IDs when the read confirms commit. If the read is unavailable, return an unresolved receipt with null IDs; a later replay with the same key returns the original saved response without inference. |
| Identical POST while active or uncertain | Return `409 OPERATION_IN_PROGRESS` without dispatching inference again. |
| Response lost | Recover with the original key. Retry with the same key and input only after recovery establishes there is no saved result and no active attempt. Use a new key for a deliberate new submission. |
| Backend restart | B1 startup reconciliation changes unfinished active or uncertain work to interrupted before admitting new work, retaining committed results and making only verified empty attempts retry eligible. Recovery reads do not rerun inference. |

Unresolved `POST /api/v1/predictions` response

```json
{
  "model_id": "logistic_regression",
  "model_version": "lr-demo-1",
  "source": "trained",
  "class_id": "sql_injection",
  "class_label": "SQL Injection",
  "classification": "malicious",
  "confidence": 0.92,
  "inference_time_ms": 1.4,
  "save_receipt": {
    "save_status": "unresolved",
    "request_id": null,
    "alert_id": null,
    "operation_key": "operation_demo_123"
  }
}
```

`GET /api/v1/operations/operation_demo_123` while the outcome is uncertain

```json
{
  "operation_key": "operation_demo_123",
  "kind": "prediction",
  "state": "uncertain",
  "retry_eligible": false,
  "result": null
}
```

After a read confirms commit, the same recovery route returns `state: "committed"`, `retry_eligible: false`, and the complete original prediction in `result`. An identical prediction POST then returns that stored prediction, including its saved request and alert IDs.

An identical POST while the attempt is active or uncertain returns:

```json
{
  "error": {
    "code": "OPERATION_IN_PROGRESS",
    "message": "The prediction operation is active or its outcome is uncertain."
  }
}
```

FastAPI stores the request and prediction as one logical record. A malicious prediction creates exactly one linked informational alert. The request/prediction, applicable alert, and saved receipt or successful run-item outcome commit atomically. Legitimate predictions have no alert. Enforce SQLite foreign keys on every connection and uniqueness on tracked operation or run-item identity and on each alert’s request association. Run inference outside the write transaction. Publish links and saved counts after commit. [AD-5–AD-7](ARCHITECTURE.md#invariants--rules) · [TR-API-04–05](TRD.md#model-artifacts-and-api) · [TR-STORE-01–02](TRD.md#analysis-and-persistence)

### Simulation and run recovery

**Run status data.** A run has an opaque ID, mode, fixed input-source provenance, model ID, immutable revision, provider, bundle identity and lifecycle state. Simulation also reports effective requests per second, saved and failed counts, and applicable failure or readiness reasons. A failed sample distinguishes inference from storage failure. Use stable run-item IDs.

**Start.** Send `application/json` to `POST /api/v1/runs/simulation` with `operation_key` (8–128 ASCII letters, digits, `_` or `-`), nonblank `model_id` and `expected_model_version`, and `expected_source` (`trained` or `mock`). Optional `requests_per_second` defaults to `2.0` and accepts finite JSON numbers from `0.5` through `10.0`, including fractional values. Unknown fields, malformed keys, and booleans, strings or out-of-range numbers used as rates return `422 INVALID_INPUT`. A new verified run returns `201`. A replay of a committed key returns `200` with the current snapshot of the original run. A key is bound to the simulation-start kind, model ID, expected revision and provider, and normalized initial rate. An omitted rate and an explicit `2.0` have the same identity. The server binds the current validated pack to the run at admission.

The starting run and its start-operation link commit together before the worker is scheduled. The admitted ordered pack snapshot and model handle stay fixed for that run. A later pack or model change affects future starts. The worker handoff survives a disconnected caller. Simultaneous starts recheck key and active-run ownership within the admission transaction.

**Reads and reconnect.** `GET /api/v1/runs/simulation/{run_id}` returns the durable snapshot, including after terminal state. Unknown IDs and IDs from another mode return `404 RECORD_NOT_FOUND`. `GET /api/v1/runs/simulation/current` returns the nonterminal simulation if one exists. Otherwise it returns the newest terminal simulation by descending creation time and descending run ID, or JSON `null` when there is no simulation. Readiness exposes only the nonterminal snapshot. All three use the same [snapshot fields](#json-schemas). Pre-B4 rows can have null rate or split provenance and a zero sample count because those values were not recorded at admission.

**Recover a Start.** Keep the original Start body and key until ownership is confirmed. `GET /api/v1/operations/{operation_key}` returns `kind: "simulation_start"`, `state: "committed"`, `retry_eligible: false`, and the current snapshot of the linked run in `result`. An authoritative `404 RECORD_NOT_FOUND` permits resubmitting the same key and inputs. An unreadable lookup returns `500 STORAGE_FAILED`. A replay or recovery read leaves scheduling untouched even after a run completes, stops, fails, or is interrupted. Use current-run lookup to reconnect generally and the operation key to confirm ownership of a specific Start attempt. Keep the B3 prediction recovery envelope and semantics.

**Error precedence.** Apply Host, supplied mutation Origin, JSON decoding when parsed, and body schema in that order. For a valid Start body, read the known key first. A changed kind or bound input returns `409 OPERATION_KEY_CONFLICT`, a known unresolved attempt returns `409 OPERATION_IN_PROGRESS`, and a committed replay returns its original run. Then check an active simulation for a fresh key (`409 RUN_ALREADY_ACTIVE`). For a new admission check supported model ID (`422 UNKNOWN_MODEL`), runnable model (`503 MODEL_UNAVAILABLE`), expected revision and provider (`409 MODEL_REVISION_MISMATCH`), then sample-pack readiness (`503 SAMPLE_PACK_UNAVAILABLE`). Unverified storage access returns `500 STORAGE_FAILED` at the failed step. For a valid control body, the persisted run and its state determine `404 RECORD_NOT_FOUND`, `409 INVALID_RUN_TRANSITION`, or the committed response. API errors, snapshots and operational logs omit sample text, parsed request endpoints, local paths and private exception details. All versioned responses carry `Cache-Control: no-store`.

**Simulation controls.** Send `application/json` to `PATCH /api/v1/runs/simulation/{run_id}` with `{"action":"pause"}`, `{"action":"resume"}`, `{"action":"stop"}`, or a rate change such as `{"action":"set_speed","requests_per_second":1.25}`. Only `set_speed` accepts and requires `requests_per_second`, using the same finite JSON number range of `0.5` through `10.0` as Start, including fractions. Invalid bodies, actions, and extra fields return `422 INVALID_INPUT`. Malformed JSON returns `400 INVALID_JSON`. A committed control returns `200` with the same durable run snapshot as the status route. Unknown and wrong-mode IDs return `404 RECORD_NOT_FOUND`. A state-incompatible or terminal action returns `409 INVALID_RUN_TRANSITION`.

Pause is accepted only from `running`, stop from `running` or `paused`, and resume only from `paused`. The control transaction shares SQLite's write lock with the next-item claim. A winning claim becomes the single in-flight item. A winning pause or stop prevents another claim. With an item in flight, pause and stop report `pausing` and `stopping` until that item records its saved or failed outcome, then settle as `paused` or `stopped`. Without an in-flight item, they can return the settled state immediately. Resume continues the same run at the next unclaimed pack position and preserves committed counts. If a pause settles the final sample, the run remains `paused` until explicit resume completes it. Accepted pause and stop take precedence over exhaustion. Controls wake scheduler waits promptly. After an uncertain or lost control response, read `GET /api/v1/runs/simulation/{run_id}` before issuing another action. Controls have no replay key. The API's Host, supplied mutation-Origin, JSON, schema and safe-error boundary also applies to PATCH, and responses use `Cache-Control: no-store`.

`set_speed` is accepted in `running` and `paused` and persists `effective_requests_per_second` in the snapshot. While running, the scheduler wakes and starts the next pending interval from the accepted change. While paused, that interval starts on explicit resume. The interval is `1 / effective_requests_per_second` seconds. Any in-flight item settles normally. The effective rate is the scheduling setting. Measured throughput can be lower when inference or persistence takes longer than the interval, and the scheduler does not dispatch a catch-up burst.

- Recover confirmed progress by run ID or the original start key. When an item write loses its acknowledgement, the worker checks the durable outcome by run and sample identity. If settlement remains unconfirmed, scheduling stops and `progress_incomplete` identifies claimed work still awaiting a confirmed outcome. The snapshot retains confirmed counters. Unreadable status returns `500 STORAGE_FAILED`. A fatal worker error records `failed` with a safe reason when storage confirms the transition. While a suspended run remains nonterminal, it blocks new admission and controls return `500 STORAGE_FAILED`.
- Shutdown halts new scheduling and lets the in-flight sample settle when possible. Startup reconciles all remaining nonterminal runs to `interrupted` before serving. Committed start keys, saved results, and provenance remain available after interruption or failure. Reads and committed start replays leave scheduling idle. Explicit Start with a fresh key creates a new run after the previous run reaches a terminal state.
- The worker enters `running`, claims each sample durably, then uses shared inference on the ordered fixed pack with at most one item in flight. Reference classes are stored separately. A saved request, its linked alert when the model predicts a malicious class, the run-item outcome and the saved counter commit in one transaction.
- `sample_count` is the admitted pack size. `failed_count` sums the confirmed `inference_failed_count` and `storage_failed_count`. A confirmed failed item has no saved IDs. Exhaustion can end in `completed` with failures. A stopped or interrupted run can have unscheduled items without incomplete progress. Only a claimed, unsettled outcome makes progress incomplete after failure or interruption.
- Display pause only freezes Live Stream presentation. Simulation pause sends a server control and stops new dispatch. See the [B4 handoff](PHASE_B4_HANDOFF.md) for the I2 wiring and measured pacing gates.

Published Start request

```json
{
  "operation_key": "simulation_demo_1",
  "model_id": "logistic_regression",
  "expected_model_version": "lr-demo-1",
  "expected_source": "trained"
}
```

Published simulation snapshot example

```json
{
  "run_id": "run_example_1",
  "mode": "simulation",
  "model_id": "logistic_regression",
  "model_version": "lr-demo-1",
  "source": "trained",
  "bundle_id": "bundle-demo-1",
  "input_source": {
    "sample_pack_id": "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    "dataset_revision": "dataset-r1",
    "split": "test",
    "split_id": "example-held-out"
  },
  "state": "completed",
  "effective_requests_per_second": 2.0,
  "sample_count": 4,
  "saved_count": 4,
  "failed_count": 0,
  "inference_failed_count": 0,
  "storage_failed_count": 0,
  "progress_incomplete": false,
  "failure_reason": null
}
```

[TR-RUN-02, TR-RUN-05](TRD.md#analysis-and-persistence) · [Simulation behavior](EXPERIENCE.md#automatic-simulation)

### CSV validation and bulk results

#### Validate and stage CSV

`POST /api/v1/bulk/validate` accepts UTF-8 CSV bytes as the entire `text/csv` body or as exactly one `file` part in `multipart/form-data`. The multipart envelope requires a valid boundary and `Content-Disposition: form-data; name="file"` on the part. The part's `filename` and `Content-Type` are optional. The multipart request schema describes the parts. The outer `Content-Type` and binary envelope supply the framing. The inclusive CSV content limit is **5,242,880 bytes (5 MiB)** for either media type. The full multipart body, including boundaries, part headers and any epilogue, is capped at **5,308,416 bytes (5 MiB plus 64 KiB)**. The API counts bytes as they arrive, including when `Content-Length` is missing or inaccurate. The multipart filename supplies only a safe display basename. Raw uploads and missing or unsafe filenames use `upload.csv`.

Use RFC 4180 quoting, UTF-8 encoding and optional leading UTF-8 BOM. CRLF and LF are supported as record separators, and quoted fields preserve embedded line breaks, commas and doubled quotes after CSV decoding. The header is record 1. Trim header whitespace and compare case-insensitively. Exactly one request column is required (`Full_HTTP_Request`, `request`, `raw_request`, or `http_request`), and up to one reference column is allowed (`Label`, `reference_label`, or `class`). Other columns are ignored. The limit is **1,000 logical data records**, including rejected records. A quoted multiline field remains part of one logical record.

An empty logical record or whitespace-only request cell is rejected with `blank_request`. A nonblank request over **65,536 decoded UTF-8 bytes** is rejected with `request_too_large`. The API finishes validating the upload before committing the stage and preserves usable request and reference cells as decoded. The stage stores original record numbers, validation metadata, and the SHA-256 of the uploaded CSV bytes. It expires 30 minutes after creation. Publishing a new stage removes expired unclaimed stages. Validation creates no run, prediction, or alert.

Validation trims supplied reference values for matching and compares them case-insensitively with the class map's stored `class_id`, `display_label`, and `source_labels`. A two-class map also accepts `legitimate` and `normal` for the normal class. A value is eligible for evaluation when all its matches identify a single class. A nonblank value with no matches or matches to multiple classes is unrecognized. A blank value or missing label column is absent. Both leave request usability unchanged.

Validation uses the installed trained class map. When development mocks are explicitly active and no trained model is ready, validation uses the configured mock class map. Uploads without any nonblank reference on a usable record can be staged without a map. For each usable record the stage keeps the decoded reference separately from the mapped class ID and records evaluation eligibility. Ineligible rows carry `absent_reference_label` or `unrecognized_reference_label`. If a usable row supplies a nonblank reference, the stage stores a SHA-256 identity of the validated map so bulk admission can check compatibility with the selected model.

Save this synthetic input as `sample.csv` in UTF-8. The examples assume a ready binary map with `normal`. Record 3 is rejected. The three `label_coverage` counts sum to `usable_records` and exclude validation-rejected records.

<!-- B5 example: upload-csv -->
```csv
Full_HTTP_Request,Label
GET /demo HTTP/1.1,normal
,
GET /sample HTTP/1.1,not-in-map
GET /health HTTP/1.1,
```

Raw upload and its `200` response

```powershell
curl.exe -i -H "Content-Type: text/csv" --data-binary "@sample.csv" http://127.0.0.1:8000/api/v1/bulk/validate
```

<!-- B5 example: raw-validation -->
```json
{
  "staging_id": "6e47e4de-6a77-411c-818b-60d5849ae891",
  "file_name": "upload.csv",
  "data_records": 4,
  "usable_records": 3,
  "rejected_records": 1,
  "rejections": [{ "record_number": 3, "reason": "blank_request" }],
  "label_coverage": { "eligible_count": 1, "unrecognized_count": 1, "absent_count": 1 }
}
```

Multipart upload and its `200` response. The `-F` option sets the outer content type and boundary.

```powershell
curl.exe -i -F "file=@sample.csv;type=text/csv" http://127.0.0.1:8000/api/v1/bulk/validate
```

<!-- B5 example: multipart-validation -->
```json
{
  "staging_id": "4d3346c3-63fc-4638-857c-5077455bbe60",
  "file_name": "sample.csv",
  "data_records": 4,
  "usable_records": 3,
  "rejected_records": 1,
  "rejections": [{ "record_number": 3, "reason": "blank_request" }],
  "label_coverage": { "eligible_count": 1, "unrecognized_count": 1, "absent_count": 1 }
}
```

#### Start and read a staged bulk run

`POST /api/v1/runs/bulk` accepts a UTF-8 JSON object with exactly these five required fields. Send `Content-Type: application/json`. The route parses the body as JSON regardless of that header. The operation key accepts 8–128 ASCII letters, digits, underscores or hyphens. The source is `trained` or `mock`. Use the selected model's ID, revision and provider from [model discovery](#list-models).

<!-- B5 example: start-request -->
```json
{
  "operation_key": "bulk-key-001",
  "staging_id": "5648d14e-0d09-4e26-9627-e9a3ffa01994",
  "model_id": "ann",
  "expected_model_version": "mock-ann-v1",
  "expected_source": "mock"
}
```

A fresh Start requires an unexpired stage and a ready model with the expected version and source. A stage created with any nonblank reference on a usable row must match the admitted model's class map, even if every supplied value was unrecognized. A successful Start claims the stage and commits the run, row identities and key binding together before inference begins. The key binds to the bulk Start, the stage ID and its input identity, and the model ID, expected revision and provider. Concurrent identical Starts recover one committed run. Competing keys can claim a given stage only once. Bulk inference uses the admitted model and can run without a sample pack. Validation prunes expired unclaimed stages and protects stages owned by admitted runs. Terminal settlement removes the temporary staged payload and retains the stage ownership, validation summary and results. A deliberate rerun requires a newly validated stage and a fresh key.

Start and `GET /api/v1/runs/bulk/{run_id}` return the run's `run_id`, `mode`, `state`, `model_id`, `model_version`, `source`, `bundle_id`, `created_at`, `updated_at`, and nullable `finished_at`. `input_source` contains the original `staging_id` and safe `file_name`. `validation` contains the staging summary without the stage ID. The initial snapshot is `starting` and claimed work enters `running`. An exhausted run with at least one prediction becomes `completed`, including when every save failed. If every usable row fails inference, the run becomes `failed` with reason `PREDICTION_FAILED` and complete item outcomes. `progress_incomplete` flags a run that ended with pending rows or an item outcome the worker could not verify. `failure_reason` is nullable. Unknown run IDs and IDs from another mode return `404 RECORD_NOT_FOUND`.

`items` uses `rows`, `matching_count`, `page`, `page_size`, and `total_pages`. The run-ID read accepts one value per named parameter, consisting of ASCII digits and representing a positive integer. `page` defaults to `1`. `page_size` defaults to `50` and accepts at most `100`. `matching_count` equals `data_records`, and `total_pages` rounds `matching_count / page_size` up. A positive page beyond `total_pages` returns empty `rows` with the requested page and the same totals. First Start, committed replay and operation recovery return page `1` with size `50`. Pages include rejected and pending rows, with stable `run_item_id` values and ascending CSV record numbers as outcomes settle. Validation, counts, observed totals and evaluation cover the whole run on every page.

First Start returns `201` with the initial snapshot. To reproduce this mock example, stage a raw CSV with one `request` column and two data records containing `first` and `second`. Use the returned stage ID in the Start body.

<!-- B5 example: start-created -->
```json
{
  "run_id": "53d2cab3-3931-4a10-a2b2-000000000001", "mode": "bulk", "state": "starting",
  "model_id": "ann", "model_version": "mock-ann-v1", "source": "mock", "bundle_id": "mock-v1",
  "input_source": {
    "staging_id": "5648d14e-0d09-4e26-9627-e9a3ffa01994", "file_name": "upload.csv"
  },
  "created_at": "2026-12-02T15:00:00.000Z", "updated_at": "2026-12-02T15:00:00.000Z",
  "finished_at": null,
  "validation": {
    "file_name": "upload.csv", "data_records": 2, "usable_records": 2, "rejected_records": 0,
    "rejections": [],
    "label_coverage": {
      "eligible_count": 0, "unrecognized_count": 0, "absent_count": 2
    }
  },
  "counts": {
    "data_records": 2, "rejected_at_validation": 0, "submitted_for_inference": 0, "predicted": 0,
    "failed_at_inference": 0, "saved": 0, "failed_at_save": 0
  },
  "observed": {
    "verdict_counts": {
      "normal": 0, "malicious": 0
    },
    "category_counts": {}, "verdict_denominator": 0, "complete": false
  },
  "evaluation": {
    "eligible_for_evaluation": 0, "coverage_denominator": 0, "accuracy": null, "macro_f1": null,
    "included_class_ids": [], "reference_support": [], "complete": false,
    "unavailable_reason": "no_eligible_predictions"
  },
  "progress_incomplete": false, "failure_reason": null,
  "items": {
    "rows": [
      {
        "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000002", "record_number": 2,
        "validation_state": "valid", "validation_reason": null, "inference_state": "pending",
        "save_state": "pending", "request_id": null, "alert_id": null, "reference_label": null,
        "reference_class_id": null, "inference_reason": null, "save_reason": null,
        "prediction": null,
        "evaluation_eligible": false, "evaluation_exclusion_reason": "absent_reference_label"
      },
      {
        "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000003", "record_number": 3,
        "validation_state": "valid", "validation_reason": null, "inference_state": "pending",
        "save_state": "pending", "request_id": null, "alert_id": null, "reference_label": null,
        "reference_class_id": null, "inference_reason": null, "save_reason": null,
        "prediction": null,
        "evaluation_eligible": false, "evaluation_exclusion_reason": "absent_reference_label"
      }
    ],
    "matching_count": 2, "page": 1, "page_size": 50, "total_pages": 1
  }
}
```

#### Recover a bulk Start

Keep the original Start body and operation key until admission is confirmed. A committed `GET /api/v1/operations/{operation_key}` returns `kind: "bulk_start"`, `state: "committed"`, `retry_eligible: false`, and the current `BulkRunSnapshot` in `result`. Poll the run-ID route using `result.run_id`. Repeating the identical Start returns `200` and the same current snapshot. Both paths leave scheduling untouched and work after stage expiry or cleanup and after a change in model readiness. The Start remains committed when the linked run completes, fails, or is interrupted.

An authoritative lookup `404 RECORD_NOT_FOUND` permits resending the original Start if its stage still qualifies. A required snapshot returns `500 STORAGE_FAILED` if the operation lookup or required run, item or evidence records cannot be read. This applies to direct run-ID reads, key recovery and identical replay. A known unresolved bulk Start has a null result and `retry_eligible: false`. Repeating it returns `409 OPERATION_IN_PROGRESS`. A different stage, model selection, or operation kind with the same key returns `409 OPERATION_KEY_CONFLICT`.

Before accepting requests on startup, FastAPI marks nonterminal bulk runs `interrupted` and removes their staged payloads in the same transaction. The run retains its input and model identity, validation, row IDs, confirmed counts and evidence links. A pending row or unsettled claim sets `progress_incomplete`. Reads and identical replay return that snapshot without dispatching work. A fresh Start key for the original stage still returns `409 STAGING_ALREADY_USED`.

Replay after both unlabeled rows settle. An identical Start returns `200` with the same body shape as the run-ID read. With zero eligible labels, observed counts remain available.

<!-- B5 example: committed-replay -->
```json
{
  "run_id": "53d2cab3-3931-4a10-a2b2-000000000001", "mode": "bulk", "state": "completed",
  "model_id": "ann", "model_version": "mock-ann-v1", "source": "mock", "bundle_id": "mock-v1",
  "input_source": {
    "staging_id": "5648d14e-0d09-4e26-9627-e9a3ffa01994", "file_name": "upload.csv"
  },
  "created_at": "2026-12-02T15:00:00.000Z", "updated_at": "2026-12-02T15:00:04.000Z",
  "finished_at": "2026-12-02T15:00:04.000Z",
  "validation": {
    "file_name": "upload.csv", "data_records": 2, "usable_records": 2, "rejected_records": 0,
    "rejections": [],
    "label_coverage": {
      "eligible_count": 0, "unrecognized_count": 0, "absent_count": 2
    }
  },
  "counts": {
    "data_records": 2, "rejected_at_validation": 0, "submitted_for_inference": 2, "predicted": 2,
    "failed_at_inference": 0, "saved": 2, "failed_at_save": 0
  },
  "observed": {
    "verdict_counts": {
      "normal": 1, "malicious": 1
    },
    "category_counts": {
      "malicious": 1, "normal": 1
    },
    "verdict_denominator": 2, "complete": true
  },
  "evaluation": {
    "eligible_for_evaluation": 0, "coverage_denominator": 2, "accuracy": null, "macro_f1": null,
    "included_class_ids": [], "reference_support": [], "complete": true,
    "unavailable_reason": "no_eligible_predictions"
  },
  "progress_incomplete": false, "failure_reason": null,
  "items": {
    "rows": [
      {
        "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000002", "record_number": 2,
        "validation_state": "valid", "validation_reason": null, "inference_state": "succeeded",
        "save_state": "saved", "request_id": "53d2cab3-3931-4a10-a2b2-000000000004",
        "alert_id": "53d2cab3-3931-4a10-a2b2-000000000005", "reference_label": null,
        "reference_class_id": null, "inference_reason": null, "save_reason": null,
        "prediction": {
          "model_id": "ann", "model_version": "mock-ann-v1", "source": "mock",
          "analyzed_at": "2026-12-02T15:00:02.000Z", "class_id": "malicious", "class_label": "Malicious",
          "classification": "malicious", "confidence": 0.91, "inference_time_ms": 0.3
        },
        "evaluation_eligible": false, "evaluation_exclusion_reason": "absent_reference_label"
      },
      {
        "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000003", "record_number": 3,
        "validation_state": "valid", "validation_reason": null, "inference_state": "succeeded",
        "save_state": "saved", "request_id": "53d2cab3-3931-4a10-a2b2-000000000006", "alert_id": null,
        "reference_label": null, "reference_class_id": null, "inference_reason": null,
        "save_reason": null,
        "prediction": {
          "model_id": "ann", "model_version": "mock-ann-v1", "source": "mock",
          "analyzed_at": "2026-12-02T15:00:03.000Z", "class_id": "normal", "class_label": "Normal",
          "classification": "normal", "confidence": 0.88, "inference_time_ms": 0.3
        },
        "evaluation_eligible": false, "evaluation_exclusion_reason": "absent_reference_label"
      }
    ],
    "matching_count": 2, "page": 1, "page_size": 50, "total_pages": 1
  }
}
```

A known unresolved key returns `200` with its ledger state and a null result.

<!-- B5 example: unresolved-recovery -->
```json
{
  "operation_key": "bulk-key-001",
  "kind": "bulk_start",
  "state": "uncertain",
  "retry_eligible": false,
  "result": null
}
```

Committed recovery after restart returns `200` with the current interrupted run. This four-record example retains the first saved prediction and its evaluation while the pending rows remain visible. The operation stays `committed` after the run is interrupted.

<!-- B5 example: interrupted-recovery -->
```json
{
  "operation_key": "bulk-key-001", "kind": "bulk_start", "state": "committed", "retry_eligible": false,
  "result": {
    "run_id": "53d2cab3-3931-4a10-a2b2-000000000007", "mode": "bulk", "state": "interrupted",
    "model_id": "ann", "model_version": "mock-ann-v1", "source": "mock", "bundle_id": "mock-v1",
    "input_source": {
      "staging_id": "53d2cab3-3931-4a10-a2b2-000000000008", "file_name": "upload.csv"
    },
    "created_at": "2026-12-02T15:00:04.000Z", "updated_at": "2026-12-02T15:00:07.000Z",
    "finished_at": "2026-12-02T15:00:07.000Z",
    "validation": {
      "file_name": "upload.csv", "data_records": 4, "usable_records": 3, "rejected_records": 1,
      "rejections": [{"record_number": 4, "reason": "blank_request"}],
      "label_coverage": {
        "eligible_count": 3, "unrecognized_count": 0, "absent_count": 0
      }
    },
    "counts": {
      "data_records": 4, "rejected_at_validation": 1, "submitted_for_inference": 2, "predicted": 1,
      "failed_at_inference": 0, "saved": 1, "failed_at_save": 0
    },
    "observed": {
      "verdict_counts": {
        "normal": 0, "malicious": 1
      },
      "category_counts": {
        "malicious": 1
      },
      "verdict_denominator": 1, "complete": false
    },
    "evaluation": {
      "eligible_for_evaluation": 1, "coverage_denominator": 1, "accuracy": 1, "macro_f1": 1,
      "included_class_ids": ["malicious"],
      "reference_support": [{"class_id": "malicious", "support": 1}], "complete": false,
      "unavailable_reason": null
    },
    "progress_incomplete": true, "failure_reason": null,
    "items": {
      "rows": [
        {
          "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000009", "record_number": 2,
          "validation_state": "valid", "validation_reason": null, "inference_state": "succeeded",
          "save_state": "saved", "request_id": "53d2cab3-3931-4a10-a2b2-000000000010",
          "alert_id": "53d2cab3-3931-4a10-a2b2-000000000011", "reference_label": "malicious",
          "reference_class_id": "malicious", "inference_reason": null, "save_reason": null,
          "prediction": {
            "model_id": "ann", "model_version": "mock-ann-v1", "source": "mock",
            "analyzed_at": "2026-12-02T15:00:06.000Z", "class_id": "malicious",
            "class_label": "Malicious", "classification": "malicious", "confidence": 0.91,
            "inference_time_ms": 0.3
          },
          "evaluation_eligible": true, "evaluation_exclusion_reason": null
        },
        {
          "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000012", "record_number": 3,
          "validation_state": "valid", "validation_reason": null, "inference_state": "pending",
          "save_state": "pending", "request_id": null, "alert_id": null, "reference_label": "normal",
          "reference_class_id": "normal", "inference_reason": null, "save_reason": null,
          "prediction": null,
          "evaluation_eligible": true, "evaluation_exclusion_reason": null
        },
        {
          "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000013", "record_number": 4,
          "validation_state": "rejected", "validation_reason": "blank_request",
          "inference_state": "skipped", "save_state": "not_applicable", "request_id": null,
          "alert_id": null, "reference_label": "normal", "reference_class_id": null,
          "inference_reason": null, "save_reason": null,
          "prediction": null,
          "evaluation_eligible": false, "evaluation_exclusion_reason": null
        },
        {
          "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000014", "record_number": 5,
          "validation_state": "valid", "validation_reason": null, "inference_state": "pending",
          "save_state": "pending", "request_id": null, "alert_id": null, "reference_label": "normal",
          "reference_class_id": "normal", "inference_reason": null, "save_reason": null,
          "prediction": null,
          "evaluation_eligible": true, "evaluation_exclusion_reason": null
        }
      ],
      "matching_count": 4, "page": 1, "page_size": 50, "total_pages": 1
    }
  }
}
```

#### Bulk run results

A missing or unrecognized reference label leaves a usable request eligible for inference. Pass only request text to the inference core.

Each item reports independent validation, inference and save states with nullable reasons. A successful inference exposes a v1 `prediction` with its UTC `analyzed_at`. Only confirmed saves expose `request_id`, with an exact `alert_id` for each saved malicious verdict. Snapshots omit raw request text. Use the confirmed request ID to open saved evidence. `evaluation_eligible` and `evaluation_exclusion_reason` on each usable row describe its staged reference mapping independently of the inference and save outcomes. Rejected rows retain any supplied `reference_label` with a null mapped class, false eligibility and a null exclusion reason.

| Item outcome | `validation_state` | `inference_state` | `save_state` | Prediction and saved IDs |
| --- | --- | --- | --- | --- |
| Rejected at upload | `rejected` with `blank_request` or `request_too_large` | `skipped` | `not_applicable` | All null. |
| Awaiting a confirmed inference outcome | `valid` | `pending` | `pending` | All null, including if the row was claimed but unsettled. |
| Inference failed | `valid` | `failed` with `prediction_failed` | `not_applicable` | All null. |
| Prediction saved | `valid` | `succeeded` | `saved` | Prediction and request ID. Alert ID is present only for a malicious verdict. |
| Save rolled back and prediction retained | `valid` | `succeeded` | `failed` with `storage_failed` | Prediction is available. Both saved IDs are null. |

Each reason field is null unless its reason is listed above. `reference_label` carries the decoded supplied cell or null when no cell was supplied. `reference_class_id` is null unless the value maps to exactly one class.

`submitted_for_inference` counts durable claims and can exceed `predicted + failed_at_inference` while a claim awaits a confirmed outcome. `saved` counts committed request and alert evidence, while `failed_at_save` counts confirmed failed saves. `observed.verdict_counts` always includes `normal` and `malicious`. `observed.category_counts` includes each observed class ID, and `observed.verdict_denominator` equals `counts.predicted`. Both totals include confirmed predictions whose saves rolled back. `observed.complete` indicates whether every usable record has a confirmed inference outcome. While false, the totals describe the confirmed predictions available so far.

After a save error, the worker reads the durable item outcome before claiming another row. A confirmed commit keeps the existing request, alert and item, and a confirmed rollback follows the failed-save behavior above. An unverifiable outcome stops dispatch. If the failure transition can be committed, the run becomes `failed` with `failure_reason.code` set to `STORAGE_FAILED` and `progress_incomplete` set to `true`. Items without a confirmed outcome stay pending and carry null prediction and saved IDs. Later reads can independently confirm a committed outcome even when the worker could not do so. When progress is incomplete, observed totals and any labeled-subset evaluation describe only the confirmed predictions available in the snapshot.

`evaluation.eligible_for_evaluation` counts confirmed predictions with valid mapped references, including available predictions from confirmed failed saves. `evaluation.coverage_denominator` equals `counts.predicted` and `evaluation.complete` equals `observed.complete`. Accuracy is the share of eligible predictions whose class ID exactly matches the reference. Macro F1 is the unweighted mean of `2 TP / (2 TP + FP + FN)` across the union of reference and predicted class IDs on eligible rows. `included_class_ids` follows the admitted model's label-map order. The `reference_support` array follows the same order and includes zero support for classes represented only by predictions on eligible rows.

When eligibility is zero, `accuracy` and `macro_f1` are `null`, both arrays are empty, and `unavailable_reason` is `no_eligible_predictions`. Admitted runs retain the class order so reads can evaluate after the original model is removed. Older runs without a retained class order still expose coverage and scores. If more than one represented class is malicious, both arrays are empty and `unavailable_reason` is `class_order_unavailable`. Otherwise the known order puts `normal` first when present. A report with scores and ordered class support uses a `null` reason. These metrics describe the uploaded run. Benchmark evidence retains its own evaluation split and provenance.

| Logical record | Required data |
| --- | --- |
| Validation summary | Data record count, usable and rejected counts, rejection reasons by original record number, and reference-label coverage. |
| Bulk run status | Shared run identity, provenance and lifecycle, validation, processing progress, known submitted/predicted/validation-rejected/inference-failed/saved counts and completeness of recovered outcomes. |
| Bulk item | Stable item ID and original CSV record number, with validation rejection, inference failure or prediction as applicable. Independent save state and confirmed links where stored. Separate reference label, mapped class where valid, and evaluation eligibility or reason. |
| Observed bulk totals | Verdict and category counts over available successful predictions with that denominator. A successful inference may contribute even if storage failed. |
| Labeled-subset evaluation | Accuracy, macro F1, classes included in the macro average and per-class reference support over successful predictions with valid mapped references. Report eligible count out of successful predictions. Disclose which outcomes incomplete recovery includes. Undefined values display N/A. Evaluation is unavailable with zero eligible labels. |

For the following two snapshots, the run has five data records, including one validation rejection. In the first snapshot, `GET /api/v1/runs/bulk/{run_id}?page=2&page_size=3` returns the last two items while the final inference is still pending. Record 5 has an available prediction from a confirmed save rollback. The counts and evaluation still cover the whole run.

<!-- B5 example: running-page -->
```json
{
  "run_id": "53d2cab3-3931-4a10-a2b2-000000000015", "mode": "bulk", "state": "running",
  "model_id": "ann", "model_version": "mock-ann-v1", "source": "mock", "bundle_id": "mock-v1",
  "input_source": {
    "staging_id": "53d2cab3-3931-4a10-a2b2-000000000016", "file_name": "upload.csv"
  },
  "created_at": "2026-12-02T15:00:07.000Z", "updated_at": "2026-12-02T15:00:10.000Z",
  "finished_at": null,
  "validation": {
    "file_name": "upload.csv", "data_records": 5, "usable_records": 4, "rejected_records": 1,
    "rejections": [{"record_number": 3, "reason": "blank_request"}],
    "label_coverage": {
      "eligible_count": 3, "unrecognized_count": 1, "absent_count": 0
    }
  },
  "counts": {
    "data_records": 5, "rejected_at_validation": 1, "submitted_for_inference": 4, "predicted": 2,
    "failed_at_inference": 1, "saved": 1, "failed_at_save": 1
  },
  "observed": {
    "verdict_counts": {
      "normal": 2, "malicious": 0
    },
    "category_counts": {
      "normal": 2
    },
    "verdict_denominator": 2, "complete": false
  },
  "evaluation": {
    "eligible_for_evaluation": 2, "coverage_denominator": 2, "accuracy": 0.5,
    "macro_f1": 0.3333333333333333, "included_class_ids": ["normal", "malicious"],
    "reference_support": [{"class_id": "normal", "support": 1}, {"class_id": "malicious", "support": 1}],
    "complete": false, "unavailable_reason": null
  },
  "progress_incomplete": false, "failure_reason": null,
  "items": {
    "rows": [
      {
        "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000017", "record_number": 5,
        "validation_state": "valid", "validation_reason": null, "inference_state": "succeeded",
        "save_state": "failed", "request_id": null, "alert_id": null, "reference_label": "malicious",
        "reference_class_id": "malicious", "inference_reason": null, "save_reason": "storage_failed",
        "prediction": {
          "model_id": "ann", "model_version": "mock-ann-v1", "source": "mock",
          "analyzed_at": "2026-12-02T15:00:09.000Z", "class_id": "normal", "class_label": "Normal",
          "classification": "normal", "confidence": 0.8, "inference_time_ms": 0.3
        },
        "evaluation_eligible": true, "evaluation_exclusion_reason": null
      },
      {
        "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000018", "record_number": 6,
        "validation_state": "valid", "validation_reason": null, "inference_state": "pending",
        "save_state": "pending", "request_id": null, "alert_id": null, "reference_label": "unknown",
        "reference_class_id": null, "inference_reason": null, "save_reason": null,
        "prediction": null,
        "evaluation_eligible": false, "evaluation_exclusion_reason": "unrecognized_reference_label"
      }
    ],
    "matching_count": 5, "page": 2, "page_size": 3, "total_pages": 2
  }
}
```

After the same run completes, its default page includes all five items. Both eligible successful predictions were `normal`, one with a `normal` reference and one with a `malicious` reference. The third prediction has an unrecognized reference.

<!-- B5 example: mixed-completed -->
```json
{
  "run_id": "53d2cab3-3931-4a10-a2b2-000000000015", "mode": "bulk", "state": "completed",
  "model_id": "ann", "model_version": "mock-ann-v1", "source": "mock", "bundle_id": "mock-v1",
  "input_source": {
    "staging_id": "53d2cab3-3931-4a10-a2b2-000000000016", "file_name": "upload.csv"
  },
  "created_at": "2026-12-02T15:00:07.000Z", "updated_at": "2026-12-02T15:00:13.000Z",
  "finished_at": "2026-12-02T15:00:13.000Z",
  "validation": {
    "file_name": "upload.csv", "data_records": 5, "usable_records": 4, "rejected_records": 1,
    "rejections": [{"record_number": 3, "reason": "blank_request"}],
    "label_coverage": {
      "eligible_count": 3, "unrecognized_count": 1, "absent_count": 0
    }
  },
  "counts": {
    "data_records": 5, "rejected_at_validation": 1, "submitted_for_inference": 4, "predicted": 3,
    "failed_at_inference": 1, "saved": 2, "failed_at_save": 1
  },
  "observed": {
    "verdict_counts": {
      "normal": 2, "malicious": 1
    },
    "category_counts": {
      "normal": 2, "other": 1
    },
    "verdict_denominator": 3, "complete": true
  },
  "evaluation": {
    "eligible_for_evaluation": 2, "coverage_denominator": 3, "accuracy": 0.5,
    "macro_f1": 0.3333333333333333, "included_class_ids": ["normal", "malicious"],
    "reference_support": [{"class_id": "normal", "support": 1}, {"class_id": "malicious", "support": 1}],
    "complete": true, "unavailable_reason": null
  },
  "progress_incomplete": false, "failure_reason": null,
  "items": {
    "rows": [
      {
        "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000019", "record_number": 2,
        "validation_state": "valid", "validation_reason": null, "inference_state": "succeeded",
        "save_state": "saved", "request_id": "53d2cab3-3931-4a10-a2b2-000000000020", "alert_id": null,
        "reference_label": "normal", "reference_class_id": "normal", "inference_reason": null,
        "save_reason": null,
        "prediction": {
          "model_id": "ann", "model_version": "mock-ann-v1", "source": "mock",
          "analyzed_at": "2026-12-02T15:00:08.000Z", "class_id": "normal", "class_label": "Normal",
          "classification": "normal", "confidence": 0.8, "inference_time_ms": 0.3
        },
        "evaluation_eligible": true, "evaluation_exclusion_reason": null
      },
      {
        "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000021", "record_number": 3,
        "validation_state": "rejected", "validation_reason": "blank_request",
        "inference_state": "skipped", "save_state": "not_applicable", "request_id": null,
        "alert_id": null, "reference_label": "rejected-label", "reference_class_id": null,
        "inference_reason": null, "save_reason": null,
        "prediction": null,
        "evaluation_eligible": false, "evaluation_exclusion_reason": null
      },
      {
        "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000022", "record_number": 4,
        "validation_state": "valid", "validation_reason": null, "inference_state": "failed",
        "save_state": "not_applicable", "request_id": null, "alert_id": null,
        "reference_label": "normal", "reference_class_id": "normal",
        "inference_reason": "prediction_failed", "save_reason": null,
        "prediction": null,
        "evaluation_eligible": true, "evaluation_exclusion_reason": null
      },
      {
        "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000017", "record_number": 5,
        "validation_state": "valid", "validation_reason": null, "inference_state": "succeeded",
        "save_state": "failed", "request_id": null, "alert_id": null, "reference_label": "malicious",
        "reference_class_id": "malicious", "inference_reason": null, "save_reason": "storage_failed",
        "prediction": {
          "model_id": "ann", "model_version": "mock-ann-v1", "source": "mock",
          "analyzed_at": "2026-12-02T15:00:09.000Z", "class_id": "normal", "class_label": "Normal",
          "classification": "normal", "confidence": 0.8, "inference_time_ms": 0.3
        },
        "evaluation_eligible": true, "evaluation_exclusion_reason": null
      },
      {
        "run_item_id": "53d2cab3-3931-4a10-a2b2-000000000018", "record_number": 6,
        "validation_state": "valid", "validation_reason": null, "inference_state": "succeeded",
        "save_state": "saved", "request_id": "53d2cab3-3931-4a10-a2b2-000000000023",
        "alert_id": "53d2cab3-3931-4a10-a2b2-000000000024", "reference_label": "unknown",
        "reference_class_id": null, "inference_reason": null, "save_reason": null,
        "prediction": {
          "model_id": "ann", "model_version": "mock-ann-v1", "source": "mock",
          "analyzed_at": "2026-12-02T15:00:12.000Z", "class_id": "other", "class_label": "Other",
          "classification": "malicious", "confidence": 0.9, "inference_time_ms": 0.3
        },
        "evaluation_eligible": false, "evaluation_exclusion_reason": "unrecognized_reference_label"
      }
    ],
    "matching_count": 5, "page": 1, "page_size": 50, "total_pages": 1
  }
}
```

#### Bulk errors and precedence

Every response under `/api/v1/` carries `Cache-Control: no-store`. All routes check Host first and return `400 INVALID_HOST` for a disallowed Host. On mutations, a supplied disallowed Origin then returns `403 ORIGIN_FORBIDDEN`. Reads skip the mutation Origin check.

| Route | Checks after the transport guards |
| --- | --- |
| `POST /api/v1/bulk/validate` | Check the media type first or return `415 UNSUPPORTED_MEDIA_TYPE`. Read the supported upload and enforce the streaming CSV and multipart body caps. A cap breach returns `413 PAYLOAD_TOO_LARGE`. An unreadable or malformed multipart envelope returns `422 INVALID_INPUT`. The first error detected during streaming wins. Decode UTF-8 and check the header, then read logical data records in source order. A detected 1,001st data record returns `413 PAYLOAD_TOO_LARGE` before checking its cell count. Malformed CSV, inconsistent field counts and zero usable records return `422 INVALID_INPUT`. After file validation, a required unavailable label map returns `503 MODEL_UNAVAILABLE`. The final staging transaction can return `500 STORAGE_FAILED`. |
| `POST /api/v1/runs/bulk` | Decode UTF-8 JSON first or return `400 INVALID_JSON`. Duplicate, missing, extra or invalid fields return `422 INVALID_INPUT`. For a valid body, resolve the key before stage and readiness checks. A changed binding or another operation kind returns `409 OPERATION_KEY_CONFLICT`. An identical unresolved binding returns `409 OPERATION_IN_PROGRESS`. An identical committed binding returns `200`. For a fresh key, an owned stage returns `409 STAGING_ALREADY_USED` and an absent or expired unclaimed stage returns `404 RECORD_NOT_FOUND`. Check model ID (`422 UNKNOWN_MODEL`), readiness (`503 MODEL_UNAVAILABLE`), then expected revision, provider and class-map compatibility (`409 MODEL_REVISION_MISMATCH`). Admission rechecks the key and stage ownership in the write transaction. An unreadable required lookup or an unverified required storage step returns `500 STORAGE_FAILED` at the point of failure. |
| `GET /api/v1/operations/{operation_key}` | Reject an invalid key with `422 INVALID_INPUT` before reading storage. An authoritative miss returns `404 RECORD_NOT_FOUND`. An unreadable lookup or required committed snapshot returns `500 STORAGE_FAILED`. |
| `GET /api/v1/runs/bulk/{run_id}` | Reject invalid or repeated page parameters with `422 INVALID_INPUT` before reading storage. An unknown ID or a run from another mode returns `404 RECORD_NOT_FOUND`. Missing or unreadable required bulk provenance, item or saved evidence returns `500 STORAGE_FAILED`. Readable item failures appear in the snapshot. |

`BulkApiError` contains exactly `error.code` and `error.message`. Use the code for branching and the message for safe display. Errors and operational logs omit submitted request text, CSV cell values, filenames, paths and exception details. A safe display basename and supplied reference labels are data in successful responses.

Unsupported upload response, `415`

<!-- B5 example: unsupported-upload -->
```json
{
  "error": {"code": "UNSUPPORTED_MEDIA_TYPE", "message": "Upload text/csv or multipart/form-data."}
}
```

Unreadable snapshot response, `500`

<!-- B5 example: storage-error -->
```json
{
  "error": {"code": "STORAGE_FAILED", "message": "The request could not be saved or loaded."}
}
```

[TR-RUN-03–05](TRD.md#analysis-and-persistence) · [Bulk behavior](EXPERIENCE.md#bulk-analysis) · [B5 backend handoff](PHASE_B5_HANDOFF.md)

### Saved records, scope and pagination

| Logical record or read | Required data or behavior |
| --- | --- |
| Request summary | Opaque request ID, analyzed UTC time, parsed HTTP method and endpoint where known, mode, original model name/ID, revision and provider, class and verdict, confidence, inference duration and run link where applicable. |
| Request detail | Summary, full saved request text when retrievable, separate reference label when available, and linked alert ID when present. Keep metadata visible when text is unavailable. |
| Alert summary/detail | Opaque alert ID and exact request ID, category, analyzed time, endpoint where known, confidence, mode and original model identity and provider. Detail includes the related request summary where available. Keep the alert visible if its request is unavailable. |
| [Request History](#search-request-history) | Search saved request text or endpoint. Filter by date/time, mode, model, verdict, attack category and applicable run and provider. Return scoped result count and a page of rows. Newest first by default, with sorts by time, confidence or inference duration. |
| [Live Stream](#read-live-stream) | Bootstrap recent saved simulation predictions newest first. Use a commit-ordered cursor for catch-up and the number of rows waiting during display pause. |
| Saved alerts | Filter by time, predicted category and endpoint, including unknown, with applicable provider and run scope. Page newest-first results. |
| Detail lookup | Resolve by opaque ID independently of current filters and model selection. Distinguish absent records, unavailable evidence and failed reads. |

The backend owns scope, filtering, sorting and pagination. Keep the returned effective provider, cutoff, filters and ordering for later pages. To refresh or change filters, request page 1 with the cutoff omitted. A supplied cutoff can be any nonnegative sequence at or below the current database-wide request high-water mark, including zero or a gap. A future cutoff is invalid. A pinned read excludes later inserts. Each aggregate read generates its own `read_at` independently of the cutoff. `analyzed_at` is the saved event time and can precede the event time of an earlier commit.

#### B6 wire schemas and examples

Schema names refer to `#/$defs` in the [Draft 2020-12 JSON schemas](#json-schemas). Query schemas describe decoded parameter values. On the wire, send each listed query parameter at most once, encode integers as unsigned ASCII decimal digits, and omit optional parameters you are leaving unset. Path schemas describe the decoded ID parameter. The field tables and route rules below specify transport and runtime checks such as byte limits, combined offsets, timestamp ordering and stored ID lookups.

| Operation | Request schema | `200` response schema | Checked example cases |
| --- | --- | --- | --- |
| [Request History](#search-request-history) | `RequestHistoryQuery` body | `RequestHistoryPage` | `history-empty`, `history-first-page`, `history-pinned-page`, `history-refresh` |
| [Live Stream](#read-live-stream) | `LiveStreamQuery` query | `LiveStreamResponse` | `live-empty`, `live-bootstrap`, `live-paused`, `live-catch-up` |
| [Saved alerts](#list-saved-alerts) | `SavedAlertsQuery` query | `SavedAlertsPage` | `alerts-empty`, `alerts-unknown` |
| [Request Detail](#read-saved-request-and-alert-details) | `SavedRequestDetailPath` path | `SavedRequestDetail` | `request-detail-simulation`, `request-evidence-unavailable`, `request-missing` |
| [Alert Detail](#read-saved-request-and-alert-details) | `SavedAlertDetailPath` path | `SavedAlertDetail` | `alert-detail-simulation`, `alert-evidence-unavailable`, `alert-missing` |
| [Threat Analysis](#read-threat-summary) | `ThreatSummaryQuery` query | `ThreatSummary` | `threats-empty`, `threats-drill-down` |
| [Overview](#read-overview) | `OverviewQuery` query | `OverviewResponse` | `overview-partial` |

The [checked example file](examples/b6-api.json) gives the method, relative path, decoded request values, HTTP status and complete JSON response. The backend handoff explains the fixture IDs and links the [I2 interaction examples](PHASE_B6_HANDOFF.md#i2-integration-examples). Error cases use the `B6ApiError` schema.

#### B6 validation and safe errors

Every B6 route checks Host first. For Request History, the supplied Origin check follows Host. A missing Origin is accepted and a supplied Origin must match the configured dashboard origin exactly. The seven operations include six GET routes, which do not apply the mutation Origin guard. All versioned successes and failures return `Cache-Control: no-store`. JSON responses use `application/json`.

| When the check fails | Outcome |
| --- | --- |
| Host is missing, repeated or outside the configured loopback listener | `400 INVALID_HOST` |
| Request History has a repeated or disallowed Origin | `403 ORIGIN_FORBIDDEN` |
| Request History lacks exactly one `Content-Type` with media type `application/json` | `415 UNSUPPORTED_MEDIA_TYPE` |
| Request History supplies URL query fields | `422 INVALID_INPUT`, before body decoding |
| Request History has malformed UTF-8 or JSON, including non-JSON numeric constants | `400 INVALID_JSON` |
| Duplicate body fields, unknown or invalid parameters, invalid sort, bounds, page, cutoff or cursor | `422 INVALID_INPUT` |
| Overview supplies an unsupported `selected_model_id` | `422 UNKNOWN_MODEL`, after query shape and duplicate checks and before saved scope resolution |
| Required run, endpoint representative, request or alert lookup misses | `404 RECORD_NOT_FOUND` |
| Required storage read fails | `500 STORAGE_FAILED`. Overview reports a saved-section failure within its `200` response. |
| Unexpected unhandled failure | `500 INTERNAL_ERROR` |

A valid saved table request resolves the cutoff before run and endpoint representative lookups. Scope validation uses an inclusive `from_ts` and exclusive `to_ts`, with the start strictly before the end when both are present. Use an RFC 3339 timestamp with explicit offset and zero to three fractional digits. The server checks the date, offset conversion and recognized leap-second instants. Returned bounds use UTC with three digits. Saved analyzed times use three digits, or six when needed for captured submillisecond precision.

The safe error envelope contains only `error.code` and `error.message`. Errors and backend diagnostics omit supplied request text, search terms, endpoint text and private exception details. The supported backend launcher disables access logs to keep raw URLs out of diagnostics.

[TR-STORE-01–03](TRD.md#analysis-and-persistence) · [Traffic and history](EXPERIENCE.md#live-traffic--request-history) · [Threat Analysis](EXPERIENCE.md#threat-analysis)

#### Search Request History

Send a UTF-8 JSON object to `POST /api/v1/requests/query` with `Content-Type: application/json`. All fields are optional and filters combine with AND. JSON null is accepted for search, filters and cutoff, with the same meaning as omission. Sort and pagination fields require their declared values when supplied. Send `search` in the JSON body. Search checks a literal substring of the saved request text or parsed endpoint, folds ASCII case and compares other characters exactly. The decoded value may use up to 1,024 UTF-8 bytes before trimming whitespace. Blank values match as an omitted search.

Filter by `mode` (`manual`, `simulation`, `bulk`), `model_id` (`logistic_regression`, `decision_tree`, `ann`), `verdict` (`normal`, `malicious`), or `category` (the exact saved malicious class ID). `from_ts` is inclusive and `to_ts` is exclusive. Each supplied bound uses an explicit offset and zero to three fractional digits, and the server normalizes bounds to UTC. If both are present, the start must precede the end. `provider` accepts `trained`, `mock`, and `all`. With `run_id` and an omitted provider, use the saved run's provider. Without a run or provider, use `mock` for a mock-only population at the cutoff and `trained` otherwise. The provider default is determined before applying filters.

Sort by `timestamp` (default), `confidence`, or `inference_time_ms`. `sort_order` accepts `asc` or `desc` (default). Ties use descending request commit sequence in both directions. `page` defaults to 1. `page_size` defaults to 25 and accepts up to 100. `page`, `page_size` and a non-null `as_of_commit_seq` use JSON integer syntax such as `1`. The cutoff, count and rows are read from one SQLite snapshot.

Each row has `request_id`, `analyzed_at`, `method`, `endpoint`, `mode`, `model_id`, `model_name`, `model_version`, `source`, `verdict`, `class_id`, `class_label`, `confidence`, `inference_time_ms` and `run_id`. The timestamp is UTC. The method is `UNKNOWN` when unavailable. The endpoint, captured class label and run ID are nullable. Model name, revision, provider and class values come from the saved prediction. Older predictions saved before model name capture use the canonical name for the stored model ID. Request Detail provides full request text and any reference label.

An empty database returns the following for `{}`. A page past the end has empty `rows` and retains the matching count and page totals.

```json
{
  "rows": [],
  "matching_count": 0,
  "page": 1,
  "page_size": 25,
  "total_pages": 0,
  "scope": { "from_ts": null, "to_ts": null, "provider": "trained", "run_id": null },
  "as_of_commit_seq": 0
}
```

An unknown run returns `404 RECORD_NOT_FOUND`. A known run with no matches returns an empty page. The offset `(page - 1) * page_size` must fit a signed 64-bit SQLite integer. See [B6 validation and safe errors](#b6-validation-and-safe-errors).

#### Read Live Stream

`GET /api/v1/traffic/live` reads committed simulation predictions. Send `run_id`, `after_commit_seq`, `limit`, and `count_only` at most once each. A supplied `run_id` uses one or more ASCII letters, digits, `_`, or `-`. `limit` is an unsigned decimal integer from 1 through 100 and defaults to 50. `count_only` accepts `true` or `false` and defaults to `false`.

| Read | Parameters | Rows and cursor |
| --- | --- | --- |
| Bootstrap | Omit `after_commit_seq`. `run_id` is optional. | Return recent rows by descending `analyzed_at`, with descending `commit_seq` for ties. `next_commit_seq` is the highest committed sequence in the run, including rows outside the batch, or `0` when the run has no saved rows. `waiting_count` is `0` and `has_more` is `false`. |
| Catch up | Supply `run_id` and `after_commit_seq`. | Return up to `limit` rows strictly after the cursor in ascending commit order. `next_commit_seq` is the last delivered sequence, or the supplied cursor when the batch is empty. `waiting_count` counts all matching rows after the supplied cursor. `has_more` indicates that some rows remain after the batch. |
| Count while display is paused | Supply `run_id`, `after_commit_seq`, and `count_only=true`. | `rows` is empty and `next_commit_seq` stays at the supplied cursor. `waiting_count` counts all matching rows after the cursor and `has_more` is true when that count is positive. |

An unscoped bootstrap uses the [current-or-most-recent simulation selection](#simulation-and-run-recovery). Explicit simulation IDs remain readable through terminal states, including `interrupted`. The response includes `run_id`, `state`, `model_id`, `model_version`, `source`, `bundle_id`, `rows`, `next_commit_seq`, `waiting_count`, and `has_more`. When no simulation exists, the six run fields are null, the batch is empty, and the cursor is `0`. A selected simulation awaiting its first save has populated run fields with the same empty batch and cursor. Each row uses the [Request History summary](#search-request-history) with the addition of its positive, database-wide `commit_seq`. Other modes and runs can leave gaps in a simulation's commit sequence.

`after_commit_seq` is an unsigned decimal integer from `0` through `9223372036854775807`. Use `0` to read from the start of the selected run. A positive cursor must identify a still-saved row in that run. Keep a separate cursor for each run, and use the returned `next_commit_seq` for the next catch-up batch. Run selection, cursor validation, rows and counts use one SQLite read snapshot. Polling leaves simulation dispatch and run state untouched.

Unknown and non-simulation run IDs return `404 RECORD_NOT_FOUND`. Invalid or repeated parameters, missing required parameters, and cursors outside the selected run return `422 INVALID_INPUT`. Failed storage reads return `500 STORAGE_FAILED`. Versioned responses use `Cache-Control: no-store`.

#### List saved alerts

`GET /api/v1/alerts` returns alerts linked to committed malicious predictions. The [JSON schema](#json-schemas) is `#/$defs/SavedAlertsPage`. Each `rows` entry contains `alert_id`, `request_id`, `category`, `category_label`, `analyzed_at`, `endpoint`, `confidence`, `mode`, `model_id`, `model_version`, `source` and `run_id`. `category` is the captured predicted class ID. `category_label`, `endpoint` and `run_id` are nullable. Model identity and label come from the saved prediction and alert. `analyzed_at` is UTC. Rows sort by analyzed time descending, then linked request commit sequence descending.

Send each filter at most once. `from_ts` is inclusive and `to_ts` is exclusive. Either bound may be omitted. Supplied bounds use explicit-offset RFC 3339 with zero to three fractional digits and normalize to UTC. `provider` accepts `trained`, `mock` and `all`. If omitted, use the saved run provider when `run_id` is supplied. Otherwise use `mock` for a mock-only pinned request population and `trained` for all other populations. Apply `category` by its exact captured class ID and `run_id` by its saved ID.

Use a representative alert ID for a known `endpoint` selector. The backend resolves the ID independently of the active filters and cutoff, then matches the saved endpoint exactly, including case and the query component. `endpoint=unknown` selects null endpoints. Keep endpoint text in response rows and use only IDs or `unknown` in query strings.

| `endpoint` | Flag omitted | `include_unknown_endpoint=true` | `include_unknown_endpoint=false` |
| --- | --- | --- | --- |
| Omitted | All endpoints | All endpoints | Known endpoints |
| Representative alert ID | Exact endpoint | Exact endpoint and unknown | Exact endpoint |
| `unknown` | Unknown endpoints | Unknown endpoints | `422 INVALID_INPUT` |

The response includes `rows`, `matching_count`, `page`, `page_size`, `total_pages`, normalized `scope` (`from_ts`, `to_ts`, `provider`, `run_id`) and `as_of_commit_seq`. Pages start at 1. `page_size` defaults to 25 and accepts up to 100. An empty result has zero total pages. A valid page beyond the end returns empty rows with the same count and total pages. Offsets above SQLite's signed 64-bit integer maximum return `422 INVALID_INPUT`. A fresh read, with `as_of_commit_seq` omitted, uses the highest saved request sequence, or zero for an empty database. Reuse the returned cutoff and filters for subsequent pages. Scope, count and rows come from one SQLite snapshot.

An absent run or representative alert returns `404 RECORD_NOT_FOUND`. A representative without a known endpoint, invalid or repeated parameters and invalid cutoffs return `422 INVALID_INPUT`. An unreadable required record query returns `500 STORAGE_FAILED`. Versioned responses use `Cache-Control: no-store`. The supported API launcher disables Uvicorn access logs to keep raw query values out of diagnostics.

#### Read saved request and alert details

`GET /api/v1/requests/{request_id}` and `GET /api/v1/alerts/{alert_id}` read one committed record by its exact ID. IDs use one or more ASCII letters, digits, `_`, or `-`. Each read uses one SQLite snapshot and ignores query parameters, including any list scope or model selection. The reads use the captured prediction and alert metadata and work when inference is unavailable.

Request Detail follows `#/$defs/SavedRequestDetail`. Its `summary` has the [Request History row fields](#search-request-history). `request_text` preserves all original characters and line breaks. When the text is unavailable, `request_text_availability` is `unavailable` and `request_text` is null. The optional stored `reference_label` is separate from `summary.verdict` and the predicted class. `alert_id` contains the saved link when present. A normal prediction has a null `alert_id`.

Alert Detail follows `#/$defs/SavedAlertDetail`. Its `summary` has the [saved alert row fields](#list-saved-alerts). Follow `summary.request_id` for the exact Request Detail. `request` is the linked Request History summary. When that summary is unavailable, `request_availability` is `unavailable` and `request` is null. The alert retains its stored request ID and predicted category. The category label can be null if its saved source is unavailable. The alert is informational. Read the full request text from Request Detail.

An available request text or related request summary has availability `available`. A readable primary record with unavailable evidence returns `200` with the remaining metadata. An absent primary ID returns `404 RECORD_NOT_FOUND`. An invalid ID on a matched detail route returns `422 INVALID_INPUT`. An unreadable storage operation returns `500 STORAGE_FAILED`. Responses use `Cache-Control: no-store`.

### Overview, Threat Analysis and readiness

- **Readiness** (`GET /api/v1/readiness`) uses the [component readiness contract](#read-component-readiness-d6-b2) (`#/$defs/ReadinessResponse`). Model discovery has its own published route. The demo requires matching benchmark evidence even when inference is available independently.
- **Overview** uses the [Overview response](#read-overview) for saved prediction counts, traffic bins, categories, recent alerts, readiness and the selected model's benchmark availability.
- **Threat Analysis** uses the [threat summary](#read-threat-summary) and [saved alerts](#list-saved-alerts) from the same saved alert population. Bin selection applies the corresponding time scope. Include the interval and zone context so drill-downs reproduce the counts.

#### Read threat summary

`GET /api/v1/threats/summary` accepts the [saved alert filters](#list-saved-alerts) and rejects paging parameters. Its response follows `#/$defs/ThreatSummary`. `scope` contains the normalized time and alert filters and the effective `provider`. An omitted filter is represented as null. All aggregates, `has_saved_traffic` and `as_of_commit_seq` come from one SQLite snapshot. `read_at` marks the read in UTC. `has_saved_traffic` checks for any saved prediction at the cutoff in the effective provider and run population, regardless of time, category and endpoint filters.

`total_alerts` includes alerts with unknown endpoints. `distinct_categories` counts captured category IDs. The `categories` and `known_endpoints` arrays rank by descending count, with category ID or exact endpoint text in ascending order for ties. A category takes the first non-null captured label by linked request commit sequence, or null if none is available. Each `endpoint_filter` is the alert ID with the lowest linked request commit sequence in its scoped endpoint bucket. `unknown_endpoint_count` counts null endpoints, which also contribute to timelines and category counts.

Pass the top-level `alert_filter` directly as query parameters to `GET /api/v1/alerts` for the total. Each bin, category and known endpoint provides its narrowed `alert_filter`. The `unknown_endpoint_filter` uses `endpoint=unknown` when the count is positive and is null when the count is zero. All drill-downs retain the effective provider, run, cutoff and other applicable filters. Known endpoint drill-downs use their representative ID and `include_unknown_endpoint=false`, including when the base scope includes unknown endpoints.

Threat Analysis and Overview use UTC half-open bins aligned to the Unix epoch and clipped to the effective bounds. `timeline` returns `zone`, `from_ts`, `to_ts`, `interval_minutes` and `bins`. Choose the first interval that yields at most 120 aligned bins from 1, 5, 15, 60, 360, 1,440 and 10,080 minutes. Then use the smallest fitting whole-week multiple if needed. Bounded ranges include zero-count bins. Open lower bounds start at the oldest matching row rounded down to query precision. Open upper bounds end at the first query millisecond strictly after the newest matching row. At the end of year 9999, the last bin's upper bound stays open because the next millisecond is outside the timestamp range. An open range with no matching rows has no bins and a null interval. Each bin's query uses its exact clipped bounds.

Errors follow the saved alert list contract for invalid filters, unresolved records and unreadable storage. Responses carry `Cache-Control: no-store`.

#### Read Overview

`GET /api/v1/overview` accepts `from_ts`, `to_ts`, `provider`, `run_id` and `as_of_commit_seq` with the [saved alert list scope and cutoff rules](#list-saved-alerts). The optional `selected_model_id` accepts a stable model ID and applies to `benchmark`. The response follows `#/$defs/OverviewResponse`. `scope` contains normalized time bounds, the effective provider and the run ID. Omitted bounds and run IDs appear as null. `read_at` records the read in UTC. The observed activity and recent alerts share one SQLite snapshot and one `as_of_commit_seq`.

`activity.data` gives `total_predictions`, `normal_predictions`, `malicious_predictions`, and `malicious_share` as a fraction of the saved predictions in scope. `mean_inference_time_ms` averages recorded inference durations and `mean_inference_sample_count` gives the number of contributing predictions. An empty selection has zero counts and null share and mean. `has_saved_traffic` checks the effective provider and run population at the cutoff across all dates. `timeline` counts all matching saved predictions using the [shared UTC bin rule](#read-threat-summary). `categories` counts captured category IDs from saved malicious predictions. It ranks by descending count and then ascending category ID, using the first non-null captured label by commit sequence.

Send the activity `history_filter` or a bin's `history_filter` as the JSON body of [Request History](#search-request-history). Pass a category's `alert_filter` to [Threat Analysis](#read-threat-summary) or the [alert list](#list-saved-alerts). `recent_alerts.data` contains the first five alert-list rows in normal list order and an `alert_filter` for the full scoped Threat Analysis summary or alert list. Each row provides its `alert_id` and the linked `request_id` for the [exact saved records](#read-saved-request-and-alert-details). Every drill-down carries the effective provider, cutoff and applicable time bounds and run ID.

`activity`, `recent_alerts` and `readiness` each carry `status`, `reason` and `data`. An `available` section has data and a null reason. An `unavailable` section has null data and a safe reason. If the saved scope cannot be loaded, `scope` and `as_of_commit_seq` are null and both saved-record sections report `STORAGE_FAILED`. If the readiness read fails, its section reports `READINESS_UNAVAILABLE`. A successful `readiness.data` follows the [component readiness contract](#read-component-readiness-d6-b2), including `active_simulation` and each component's own status.

`benchmark` carries `status`, `reason`, `data`, `selected_model_id`, `model` and the bundle-wide `evidence_readiness`. For an available selection, `data` contains the scores, metric reasons, model revision, dataset revision, frozen test split ID, reference sample count and measurement protocol from the selected model's [held-out result](#read-held-out-measurements). Overview checks the selected model's evidence and held-out provenance against the installed trained bundle. Its summary can be available while bundle-wide evidence readiness is unavailable because another model's evidence is stale or missing.

An unavailable benchmark has null `data`. The reason distinguishes an omitted selection (`MODEL_NOT_SELECTED`), an unavailable model (`MODEL_UNAVAILABLE`), unverified or stale selected evidence (`EVIDENCE_UNAVAILABLE`), and matching evidence with unavailable held-out scores (`BENCHMARK_SCORES_UNAVAILABLE`). A failed benchmark section read reports `BENCHMARK_UNAVAILABLE`. Model Benchmark retains readable historical results with their original provenance.

Section failures return `200` with all readable sections. Repeated, unsupported or invalid parameters and invalid cutoffs return `422 INVALID_INPUT`. An unsupported selected model ID returns `422 UNKNOWN_MODEL`. A missing run returns `404 RECORD_NOT_FOUND`. Responses use `Cache-Control: no-store`.

[TR-UI-02–04](TRD.md#dashboard-and-accessibility) · [Overview](EXPERIENCE.md#overview)

### Benchmark and evidence access

#### Read benchmark identity

`GET /api/v1/benchmark` returns `200` with the verified version-1 identity fields, validation recommendation, held-out results, computational, experiment, and dataset preparation evidence, and the public file index. The response follows `#/$defs/BenchmarkResponse`. The backend verifies the manifest-referenced benchmark artifact and compares the evidence with the installed model registry at startup. Replacing the benchmark artifact or bundle takes effect after a backend restart. See [D7 readiness](#d7-benchmark-evidence-readiness-b26).

The `models` object always includes `logistic_regression`, `decision_tree`, and `ann`. Each entry includes the evidence `model_version` and `source`, plus `installed_revision`, `evidence_revision`, and `evidence_is_current`. A missing revision appears as `null`. When a supported model's evidence entry is absent, `model_version` and `source` are also `null`. An installed mock revision is visible but fails the trained revision check. A shared mismatch in bundle ID, dataset revision, feature or label schema version, ordered features or class definitions, or the frozen test split ID makes every model flag false. A revision mismatch affects only that model. The top-level `evidence_is_current` is true when all three model flags are true.

Readable historical evidence returns `200` with its own provenance and mismatch flags. Missing, unreadable, digest-invalid, malformed, or unsupported identity artifacts return `503` with the v1 `EVIDENCE_UNAVAILABLE` error. Readiness uses the same safe code whenever identity fails to verify or match. Responses use the shared loopback Host guard and `Cache-Control: no-store`.

#### Read validation measurements and the recommendation

`measurements.validation` keys readable results by model ID. Each row records the dataset revision, validation split ID and sample count, model version, class and averaging protocol, hardware, software versions, timing protocol, and number of requests timed. Missing or invalid metrics appear as `null` and an actual zero appears as a number. `metric_reasons` maps undefined metrics to recognized `{code, message}` reasons where the evidence supplies a recognized code. A row records its original dataset, split, and model version even if they differ from the installed revisions. Missing or invalid split, model version, or protocol metadata appears as `null`. Rows without readable dataset, sample-count, or measurement-condition provenance are omitted individually. `measurements` is `null` when neither validation nor held-out provenance is readable.

`current_recommendation_available` is true when all three benchmark identity entries are current and their validation rows identify the installed dataset, model revisions, and validation split, with matching sample counts, the installed ordered classes, the same macro averaging protocol, and finite macro F1 scores. The validation split ID must differ from the training and held-out split IDs. `recommendation.recommended_model_ids` contains all highest-scoring model IDs in the order `logistic_regression`, `decision_tree`, `ann`. Ranking compares the numeric literals at their stored precision before conversion for JSON consumers. It uses validation macro F1 independently of held-out score rankings, saved activity, and Bulk Analysis metrics.

When the current recommendation is unavailable, `recommended_model_ids` is empty and `recommendation.reason` contains a v1 `{code, message}` reason. `BENCHMARK_IDENTITY_MISMATCH` takes precedence for missing, mock, or mismatched installed model identities or a mismatch between the validation row and the current dataset or revision. `VALIDATION_UNAVAILABLE` covers missing or incomparable validation rows, splits, protocols, sample counts, or macro F1 scores.

#### Read held-out measurements

`measurements.held_out` includes all three model IDs when any held-out row is readable. Each entry carries a summary `status`, a `reason`, and a `result`. Each result carries the original dataset revision, test split ID, reference sample count, model revision, and measurement protocol where readable. Missing or invalid provenance fields appear as null, including individual fields within a readable protocol. If a result or protocol includes unrecognized fields, the reader keeps its recognized fields and marks the summary unavailable. A missing or wholly unreadable result appears as null. `held_out_comparison` reports the status of the combined result.

| Status | Per-model summary | Combined comparison |
| --- | --- | --- |
| `current` | A complete summary uses the verified class order and matches the installed trained evidence identity. | All three summaries are current and have complete aligned details, the same dataset and frozen test split, identical measurement protocols, and matching reference support by class. |
| `historical` | A complete summary uses the evidence's class order and its provenance differs from the installed trained evidence identity. | All three results are complete and comparable to one another, and one or more disagree with the installed identity. |
| `unavailable` | A summary is missing, has incomplete provenance or measurements, has no reference samples, or uses a different class order from the evidence. | At least one summary or detail is unavailable, or cohort or protocol differs across results. |

Current statuses carry a null reason. Other statuses carry a safe `{code, message}` reason. `HELD_OUT_UNAVAILABLE` covers incomplete or missing summary measurements or protocol. `HELD_OUT_IDENTITY_MISMATCH` covers historical results. `HELD_OUT_CLASS_ORDER_MISMATCH` covers protocol class order. The comparison also uses `HELD_OUT_DETAIL_UNAVAILABLE` when detail is incomplete or misaligned, and `HELD_OUT_INCOMPARABLE` when cohort or protocol differs. Readable measurements keep their original provenance. The internal `BenchmarkSnapshot.current_held_out_summary(model_id)` selects one matching summary independently of other models and of detail completeness.

All score fields and confusion row shares are fractions in `[0, 1]`. An actual zero is a JSON number. Undefined, omitted, or invalid scores appear as JSON `null` with a reason keyed by field in `metric_reasons`. Non-finite and other invalid values are rejected as measurements. Undefined scores use `UNDEFINED_METRIC` by default. Missing and invalid scores use `METRIC_UNAVAILABLE` and `INVALID_METRIC` and make that summary or detail incomplete.

Multiclass precision, recall, and F1 use the averaging named for each metric in `protocol.averaging`. Macro F1 weights included classes equally. Weighted F1 weights included classes by reference support. Micro averaging pools class counts before calculating the metric. `protocol.undefined_class` records whether undefined class scores contribute zero, are excluded, or leave the aggregate undefined. Attack false-positive rate divides legitimate reference requests predicted malicious by all legitimate reference requests. Attack false-negative rate divides malicious reference requests predicted legitimate by all malicious reference requests. When aligned class support establishes a zero denominator, the reader returns null for an exported rate with `NO_NORMAL_SAMPLES` or `NO_ATTACK_SAMPLES`, respectively.

`per_class` lists precision, recall, F1, and reference support in the verified class order. In `confusion_matrix`, actual classes are rows and predicted classes are columns. Both axes use `class_ids`, in the same verified order. `row_shares` expresses each cell as a share of its actual class's support. Positive-support shares must match their count divided by row support within an absolute tolerance of `1e-9`. A zero-support row has only null shares and one `ZERO_REFERENCE_SUPPORT` reason keyed by class ID in `row_share_reasons`. Each detail block is checked for class alignment and dimensions. The matrix row totals must agree with the per-class support and both must account for the reported reference sample count. Absent, misaligned, or malformed detail blocks appear as null, with a reason in `detail_reasons`. Readable blocks with incomplete metrics or conflicting support retain their values and carry a detail reason.

#### Read exported computational, experiment, and dataset preparation records

The optional `computational`, `experiments`, and `dataset_preparation` members of `benchmark.json` are read independently of validation and held-out results. The API returns these sections for every verified benchmark, including identity-only artifacts. A record uses `{status, reason, record}`. `current` has a null reason. `historical` preserves the record and its original provenance with `EVIDENCE_PROVENANCE_MISMATCH`. `unavailable` carries a null record and `EVIDENCE_RECORD_MISSING` or `EVIDENCE_RECORD_INVALID`. The backend checks and snapshots the export at startup. It serves the exported measurements during reads.

**Computational.** In the artifact, map supported model IDs to objects with `dataset_revision`, `model_version`, `measurement_conditions`, and `metrics`. Conditions contain `hardware`, `software_versions`, and `timing_protocol`. Supply whichever named metrics apply: `training_wall_time`, `peak_training_ram`, `inference_latency`, `throughput`, and `serialized_model_size`. Each metric has `value` and its exported `unit`. Include `cohort` for time, RAM, latency, and throughput measurements. For inference latency, include a nonblank `scope`, such as `preprocessing and prediction` or `prediction only`. An optional `aggregates` map gives named values in the same unit, scope, and cohort. The response includes all three model IDs and adds a status to each model and to each metric of a readable model record.

**Experiments.** In the artifact, map experiment IDs to records with `model_id`, `model_version`, `dataset_revision`, `configuration`, `seed`, `changed_variable`, `cohort`, `protocol`, `measurement_conditions` (`hardware` and `software_versions`), and `results`. Optional `evidence_file_ids` are opaque IDs from the export. The read retains them for linking to indexed evidence. Each result has a `value` and may supply a `unit` or its own `cohort`. Use named results for training and validation curves, optimizer or regularization comparisons, tree depth and complexity, and generalization measurements. Values support scalar measurements, arrays of points, and structured comparisons. The response places individually tagged experiments under `experiments.records` and tags each result. The collection status is `current` if any experiment is current and `historical` if all readable experiments are historical.

**Dataset preparation.** Export `dataset_revision`, `label_schema_version`, ordered `class_ids`, `splits`, and `preprocessing`. Each `train`, `validation`, and `test` split supplies a distinct `split_id`, `size`, and `label_support` whose class counts add up to `size`. Preprocessing includes `feature_schema_version`, ordered `feature_names`, `fit_split_id`, and `preprocessor_sha256` for the shared fitted component. Supply `label_verification`, `cleaning`, `duplicate_grouping`, and `training_subset` as objects where available. Use `training_subset` to retain the measured candidates, resource conditions, selection rationale, and chosen subset. These objects carry exporter context as supplied.

A cohort supplies `split`, `split_id`, and `sample_count`. Its optional `dataset_revision` identifies a different dataset when needed. `train`, `validation`, and `test` match their uniquely identified installed splits. `external` identifies a cohort outside the installed split map and retains its provenance as historical. Model evidence must match the installed benchmark identity, trained revision, and record dataset before it is current. A result with its own cohort is checked against that cohort. Dataset preparation also checks the installed label and feature order, split IDs, training fit split, and fitted preprocessor digest.

A computational model record is current when it has at least one current metric. A current experiment requires a matching experiment cohort and at least one current result. Each child reports its own state. A computational metric remains readable when its primary value or at least one aggregate is readable. Individual missing or invalid observations appear as null with a reason. Invalid optional dataset context appears as null with a reason in `context_reasons`. When names or file IDs are invalid, valid entries remain available and the record carries `aggregates_reason`, `results_reason`, or `evidence_file_ids_reason` as applicable.

Export a measured zero as `0`. Use `value: null` and a `reason` code for an undefined measurement or named result. The API expands recognized codes such as `NO_TIMING_SAMPLES` to a safe `{code, message}` and uses `UNDEFINED_METRIC` otherwise. Non-finite values are invalid. Status and reason wrappers in the response are added by the backend.

#### Download indexed evidence files

Export an optional `files` array in the manifest-referenced benchmark artifact. Each entry supplies `file_id`, `relative_path`, and a nonblank `title`. IDs are case-sensitive and contain 1–128 ASCII letters, digits, underscores, or hyphens. Use a bundle-style relative path with forward slashes under the bundle's `evidence` directory. List only the attachments intended for download, such as runnable notebooks or scripts, run instructions, and exported results.

`GET /api/v1/benchmark` includes `files` in source order. Each listed file has `file_id`, `title`, `availability`, and `url`. Available entries have a relative `/api/v1/evidence/files/{file_id}` URL. Unavailable entries have a null URL. Omitted or malformed file arrays yield an empty list. Entries with an invalid ID or title and all occurrences of duplicate IDs are omitted. A malformed or unreadable path affects only its entry. The public response excludes private paths. The same index contract applies to verified historical evidence.

`GET /api/v1/evidence/files/{file_id}` looks up a unique ID in the index verified at startup. Both routes check file availability against the filesystem when requested. The resolved `evidence` directory must be inside the bundle, and each file must be readable, regular, and strictly below that directory after resolving links. An unknown or ambiguous ID, invalid entry, unverified index, missing or unreadable file, directory, or resolved target outside the root returns `404 EVIDENCE_FILE_UNAVAILABLE` in the v1 error envelope.

A successful download returns `200` with the file's bytes, `Content-Disposition: attachment` with a sanitized basename, and `X-Content-Type-Options: nosniff`. The fixed media-type list covers notebooks and JSON as `application/json`, CSV as `text/csv`, TSV as `text/tab-separated-values`, Markdown, text, and Python, shell and PowerShell scripts as `text/plain`, PDFs as `application/pdf`, and PNGs as `image/png`. Other extensions use `application/octet-stream`. Both routes use the shared loopback Host guard and `Cache-Control: no-store`.

#### Measurement and file contracts

| Logical record | Required data and behavior |
| --- | --- |
| Evidence identity | Dataset revision, bundle ID, model revisions and trained/mock provenance, feature and label schema identities, split IDs and sample counts, protocol and measurement conditions. Check evidence against installed artifacts before presenting it as current. |
| Validation and recommendation | Comparable validation macro F1, false-positive rate, attack recall and inference latency per model. Rank by validation macro F1 and identify tied leaders. Withhold the current recommendation when comparable matching validation evidence is missing. |
| Held-out comparison and detail | Accuracy, precision, recall, F1, macro and weighted F1, false-positive and false-negative rates, per-class precision/recall/F1/support, and actual-by-predicted confusion counts and row shares in verified class order. State averaging and undefined-value conventions. |
| Computational and experiment evidence | Training wall time, inference latency, throughput, model size, applicable peak RAM, units, cohort, conditions, configuration, seed, splits, protocol and results. Include applicable loss and tree-complexity evidence, experiment variable and generalization observations, and dataset cleaning/grouping, label, split and preprocessing provenance. |
| Evidence index and file access | Installed entries for runnable notebooks or scripts, instructions and exported results. Resolve downloads only through explicit entries confined to the configured root. Missing or unindexed files are unavailable. Keep readable independent evidence with its provenance when current evidence is missing or mismatched. |

Recommendation fields for readable benchmark evidence with a revision mismatch

```json
{
  "current_recommendation_available": false,
  "recommendation": {
    "recommended_model_ids": [],
    "reason": {
      "code": "BENCHMARK_IDENTITY_MISMATCH",
      "message": "Benchmark evidence does not match all three installed trained model revisions."
    }
  }
}
```

[TR-EVAL-01–06](TRD.md#evaluation-and-evidence) · [Model Benchmark](EXPERIENCE.md#model-benchmark)

### Required failure outcomes with unpublished codes

Use the application error envelope for new application errors. [Errors and readiness](#errors-and-readiness) and [simulation and run recovery](#simulation-and-run-recovery) publish B1–B4 mappings. The remaining failure wire details are listed below.

| Required distinction | Decision |
| --- | --- |
| Dashboard adapter behavior for an unreachable upstream | I2, D10 |
| Missing or unindexed evidence files and unavailable measurement sections | D7, D10 |

## Model bundle v1

The student exports one installed local bundle with `manifest.json`, `preprocessor.json`, `labels.json`, one numeric `.npz` per model, and `benchmark.json`. The backend loads fitted state at startup without retraining.

| File | Required contents |
| --- | --- |
| `manifest.json` | `bundle_schema_version: 1`, immutable `bundle_id`, `feature_schema_version`, `label_schema_version`, dataset revision, split IDs, each model ID and immutable revision, and relative filename and SHA-256 digest for each component. A changed trained model receives a new revision. |
| `preprocessor.json` | Ordered features and all fitted transformation settings. Fit on training inputs and reuse the frozen state. |
| `labels.json` | Ordered class IDs, display labels and verified source labels. Model class indices follow this order. |
| `benchmark.json` | Trained model revisions, evaluation split for each result, protocol and required metrics. D7 covers the exact evidence schema. |

Let `F` be feature count, `C` class count, `N` tree node count and `H` ANN hidden-layer width.

### Frozen D9 bundle schemas and validation

- **`manifest.json`**: Requires `bundle_schema_version` (`1`), `feature_schema_version` (`1`), `label_schema_version` (`1`), non-empty strings `bundle_id` and `dataset_revision`, `split_ids` (`{ "train": string, "validation": string, "test": string }`, all non-empty), `shared` (`{ "preprocessor": ComponentRef, "labels": ComponentRef }`), and `models` (object keyed by recognized model IDs `logistic_regression`, `decision_tree`, `ann`, each entry `{ "model_version": string, "path": string, "sha256": string }`). Optional `benchmark` (`ComponentRef`) is allowed. Each `ComponentRef` has a relative `path` that resolves strictly within the bundle root (including after symlink resolution) and a lowercase 64-hex `sha256` verified against the exact file bytes before decoding.
- **`preprocessor.json`**: Requires `feature_schema_version` (`1`), `feature_names` (ordered list matching `core.features.FEATURE_NAMES` of length `F > 0`), `mean` (list of `F` finite numbers), and `std` (list of `F` finite numbers strictly greater than `0`).
- **`labels.json`**: Requires `label_schema_version` (`1`) and `classes` (ordered list of length `C >= 2`). Each entry has `index` (integer matching its `0..C-1` position), unique non-empty `class_id` (with index `0` equal to `"normal"`), unique non-empty `display_label`, and non-empty `source_labels` (unique non-empty strings, disjoint case-insensitively across classes).

| Model | Required arrays |
| --- | --- |
| `logistic_regression` | `weights` `[F, C]` (`float64`, finite) and `bias` `[C]` (`float64`, finite). |
| `decision_tree` | `feature_index` (`int64`, `[N]`), `threshold` (`float64`, `[N]`, finite), `left_child` (`int64`, `[N]`), `right_child` (`int64`, `[N]`), and `class_counts` (`int64`, `[N, C]`, `>= 0`), with `N >= 1`. Node `0` is the root, every node is reachable from `0` without cycles or shared children, leaves use `-1` for both child indices (`feature_index` `-1` or `0..F-1`) with positive leaf count totals, and internal nodes use `0..F-1` for `feature_index` and `0..N-1` for both child indices, routing `x[feature_index[i]] <= threshold[i]` left. |
| `ann` | `hidden_weights` `[F, H]` (`float64`, finite), `hidden_bias` `[H]` (`float64`, finite), `output_weights` `[H, C]` (`float64`, finite) and `output_bias` `[C]` (`float64`, finite), with `H >= 1`. ReLU hidden activation and softmax output. |

Load numeric arrays with `allow_pickle=False`. Verify supported schema versions, component digests, shapes, dtypes, finite values, class order and model revisions before advertising readiness. Shared artifact failure disables the dependent models. The offline demo uses the tested trained bundle and its matching benchmark. I1 verifies end-to-end training-to-API parity. [TR-API-01](TRD.md#model-artifacts-and-api) · [NumPy loading reference](https://numpy.org/doc/stable/reference/generated/numpy.load.html)

## Decision register

The application workstream owns wire contracts before independent frontend and backend integration. The exporter owner participates where runtime and training exchange artifacts. Both workstreams confirm measured limits and align proxy and backend settings before enabling affected modes. [TRD contract gates](TRD.md#open-implementation-contracts) · [Architecture deferred decisions](ARCHITECTURE.md#deferred)

| ID | Decision | Resolution or remaining gate |
| --- | --- | --- |
| D1 | Browser retention and reconciliation of pending submissions. | B3 publishes tracked prediction receipts, recovery states and retry rules. B4 publishes simulation Start replay and `simulation_start` in `GET /api/v1/operations/{operation_key}`. B5 backend closed with [bulk Start binding, replay and `bulk_start` recovery](#recover-a-bulk-start). I2 owns browser retention. |
| D2 | Installed-artifact and dashboard-origin qualification. | B2.5 publishes sample-pack validation and held-out provenance. B4 publishes admission, run-ID reads and controls, current-run selection, lifecycle, race rules and durable progress. See [Simulation and run recovery](#simulation-and-run-recovery). |
| D3 | Bulk interruption recovery and labeled-subset evaluation. | B5 backend closed. See [validation and class-map compatibility](#validate-and-stage-csv), [stage ownership and run status](#start-and-read-a-staged-bulk-run), [restart recovery](#recover-a-bulk-start), and [item outcomes, observations and labeled-subset evaluation](#bulk-run-results). |
| D4 | History, live and alert routes/methods and wire fields. Search matching and safe transport, filter combination, endpoint and unknown handling, time bounds and timestamp encoding, sort values and tie-break direction. | B6 backend complete with [schemas and checked examples](#b6-wire-schemas-and-examples) for all seven saved-record and aggregate operations. History search uses a JSON body. Alert endpoint filters use an opaque representative ID or `unknown`. [Time bounds and validation](#b6-validation-and-safe-errors) apply across the scoped reads. |
| D5 | Bulk, traffic and alert pagination, and the live catch-up mechanism. | B5 publishes [stable record order and one-based paging](#start-and-read-a-staged-bulk-run), default 50 and cap 100. B6 publishes pinned [Request History](#search-request-history) and [saved alert](#list-saved-alerts) pages, default 25 and cap 100, and [run-bound Live Stream catch-up](#read-live-stream), default 50 and cap 100. I2 verifies browser paging, refresh and display pause. |
| D6 | Overview and Threat Analysis aggregate routes and schemas, scope and freshness, bin bounds and zone, recent-alert limit, drill-down consistency and manual sample distribution. | B2 publishes component/model readiness and safe reasons. B4 publishes the nonterminal `active_simulation` snapshot and storage-failure behavior on `GET /api/v1/readiness`. B6 backend publishes [Threat Analysis](#read-threat-summary) and [Overview](#read-overview) with pinned drill-downs, independent section availability, UTC bins, fresh read timestamps and the five-alert limit. [Manual example delivery](#d6-manual-example-delivery) remains a separate open decision. |
| D7 | Evidence index and file IDs, access paths and methods, content types and download behavior, exact benchmark and experiment schemas, undefined metric encoding, readiness and mismatch responses. | B2.6 resolves current-bundle evidence readiness below. B7 publishes [benchmark identity and revision status](#read-benchmark-identity), [validation measurements and recommendation](#read-validation-measurements-and-the-recommendation), [held-out measurements](#read-held-out-measurements), [computational, experiment, and dataset preparation records](#read-exported-computational-experiment-and-dataset-preparation-records), and [indexed evidence downloads](#download-indexed-evidence-files). Display integration remains before B7 integration and exporter handoff. |
| D8 | Installed-artifact pacing and dashboard proxy limit alignment. | B3 fixes manual text at 65,536 decoded UTF-8 bytes, also used per B2.5 sample. B4 publishes one nonterminal simulation, one in-flight sample, and a finite JSON scheduling rate of `0.5` to `10.0` req/s inclusive with a `2.0` default. B5 backend closed with [the 5 MiB CSV, 5 MiB plus 64 KiB multipart body, 1,000 data records, 65,536 decoded UTF-8 bytes per request and 30-minute stage limits](#validate-and-stage-csv). See the [B4 laptop evidence](PHASE_B4_HANDOFF.md#demo-laptop-and-dashboard-origin-evidence) and [B5 integration and release gates](PHASE_B5_HANDOFF.md#integration-and-release-gates). |
| D9 | Freeze exact JSON keys, types and validation where manifest, preprocessing and labels currently specify logical contents. Confirm model array dtype/value checks, parity tolerance and measurement protocol with the exporter. | B2.1 resolves `manifest.json`, `preprocessor.json`, `labels.json`, and `logistic_regression.npz` array/dtype/finite checks. B2.2 resolves `decision_tree.npz` array/dtype/graph/leaf checks. B2.3 resolves `ann.npz` array/dtype/dimension/finite checks. Parity tolerance and exporter handoff verification remain for I1. |
| D10 | Later endpoint failure and media-type rules, dashboard transport errors, and breaking-change/deprecation policy. | B1–B3 publish guards, input validation, prediction and operation recovery errors. B4 publishes Start and control validation, admission/transition conflicts, sample-pack unavailability, lookup/storage errors and [simulation precedence](#simulation-and-run-recovery). B5 backend closed with [safe errors and precedence for upload, Start, recovery and reads](#bulk-errors-and-precedence). B6 publishes [media type, guard precedence, safe error mapping and partial reads](#b6-validation-and-safe-errors). Dashboard transport failure behavior and the breaking-change/deprecation policy remain open. |

#### D6 manual example delivery

Manual Analysis example distribution remains open. Decide how the dashboard receives example request text and provenance before wiring that control. The checked B6 examples demonstrate API requests and responses for integrators.

#### D2 sample-pack readiness (B2.5)

`PRISM_SAMPLES_DIR` contains `sample-pack.json`, a UTF-8 JSON object with exactly `schema_version` (`1`), `sample_pack_id`, `dataset_revision`, `split` (`"test"`), `split_id`, and `samples`. Each sample has exactly `sample_id`, `class_id`, and nonblank valid UTF-8 `request_text` within the shared 65,536 decoded UTF-8 byte ceiling. Sample IDs are unique; class IDs must exist in the installed label map; the pack must include at least one `normal` and one malicious class. `sample_pack_id` is `sha256:<hex>` over canonical UTF-8 JSON (sorted keys, compact separators, non-ASCII preserved) of the `dataset_revision`, `split`, `split_id`, and `samples` fields. This binds the pack identity to its content and declared split provenance. The pack is ready only when its dataset revision and split ID match the loaded bundle's dataset revision and `split_ids.test`, and the bundle's shared label map is available. Missing, malformed, mismatched, oversized, unencodable, or content-changed packs report `SAMPLE_PACK_UNAVAILABLE` with a generic safe message. Readiness checks the configured pack at process startup and rechecks it on each `GET /api/v1/readiness` read so a restored pack takes effect without restarting. B4 revalidates the same snapshot when a simulation starts. This resolves the sample-pack readiness part of D2.

#### D7 benchmark-evidence readiness (B2.6)

The optional `benchmark` member of bundle `manifest.json` is a component reference with exactly `path` and `sha256`. Resolve it inside the configured bundle root and verify its SHA-256 before decoding. The required identity fields in the UTF-8 JSON file are `benchmark_schema_version` (`1`), `bundle_id`, `dataset_revision`, `feature_schema_version`, `feature_names`, `label_schema_version`, `classes`, `evaluation_split` (`"test"`), `split_id`, and `models`. Each model identity has exactly `model_version` and `source`, where source is `"trained"`. For readiness, `feature_names` must match the validated ordered feature names. `classes` must match the validated ordered label definitions, including class ID, display label, and source labels. `split_id` must match the validated bundle `split_ids.test`. `models` must supply revisions for `logistic_regression`, `decision_tree`, and `ann` that each match the immutable revision of that ready trained model in the installed bundle. A mock, missing model, malformed or missing reference/file, failed digest, unsupported schema, or any identity mismatch leaves `benchmark_evidence` unavailable without changing inference or other readiness states. The readiness read reports `EVIDENCE_UNAVAILABLE` with a safe generic reason. For independent reads of verified identity, see [Read benchmark identity](#read-benchmark-identity).

The file may include `validation`, an object keyed by supported model IDs. Each readable entry requires `dataset_revision`, `sample_count`, and `measurement_conditions` as defined in `#/$defs/BenchmarkValidationMeasurement`. Use the same schema to export `model_version`, `split_id`, `protocol`, and the four metric fields. Supply all seven fields for complete results and use JSON `null` for undefined metrics. The artifact's optional `metric_reasons` maps metric names to code strings. The API converts recognized codes to `{code, message}` reasons. For comparable macro F1, export all installed class IDs in label index order, `averaging: "macro"`, and `undefined_class: "zero"` when an undefined class contributes zero or `"exclude"` when the eligible classes alone contribute to the mean. Export rates as fractions and latency in milliseconds.

The optional `held_out` object maps each supported model ID directly to a held-out result. Export these fields for a complete result.

| Field | Artifact value |
| --- | --- |
| `dataset_revision`, `split_id`, `sample_count`, `model_version` | Dataset and trained model revisions, frozen test split ID distinct from the training and validation IDs, and positive reference sample count. |
| `protocol` | The procedure identifier as `id`, ordered `class_ids`, `averaging` with all five definitions, and `undefined_class`. See [held-out measurements](#read-held-out-measurements). |
| `metrics` | All eight summary measurements from `#/$defs/BenchmarkHeldOutResult`, with explicit nulls for undefined values. |
| `per_class` | An ordered array of objects with `class_id`, `support`, and `metrics` containing precision, recall, and F1. |
| `confusion_matrix` | An object with `class_ids`, `counts`, and `row_shares`. Export full-precision fractions and explicit nulls for zero-support shares. |

The optional summary `metric_reasons` artifact object maps metric names to code strings. Use `NO_NORMAL_SAMPLES` for an undefined attack false-positive rate and `NO_ATTACK_SAMPLES` for an undefined attack false-negative rate. The reader emits the response reason fields and evaluates held-out availability independently of the validation recommendation.

See [exported computational, experiment, and dataset preparation records](#read-exported-computational-experiment-and-dataset-preparation-records) for the optional `computational`, `experiments`, and `dataset_preparation` fields.

## Integration acceptance

Use the [B4 backend handoff](PHASE_B4_HANDOFF.md) for the simulation regression, laptop pacing and dashboard-origin release evidence.
Use the [B5 backend handoff](PHASE_B5_HANDOFF.md) for bulk acceptance, dashboard upload and demo-laptop limit checks.
Use the [B6 backend handoff](PHASE_B6_HANDOFF.md) for the combined saved-record acceptance, reproducible verification and I2 interaction examples.

Export sanitized fixture input and training-side results for all three model revisions. Compare feature vectors at the preprocessing boundary and confidence at the API within a documented floating-point tolerance. Require exact class ID, classification and model revision matches. Measure inference timings separately.

Exercise the published API for all three models and each documented error through the dashboard origin. Verify a missing model affects only that model and missing shared preprocessing or labels affects its dependents. Test stale model selection, lost-response recovery, replay with exactly one commit, rollback without orphan alerts, and restart during a run with saved results and incomplete progress recoverable. Confirm a restart does not dispatch work again.

With external networking disabled, rehearse all three modes and five page outcomes with the installed trained bundle, samples and matching evidence. Include upload at the agreed CSV limit, receipt recovery, alert-to-exact-request navigation and indexed local evidence downloads. [TRD release verification](TRD.md#verification-and-release) · [PRD success metrics](PRD.md#success-metrics)
