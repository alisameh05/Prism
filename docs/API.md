# Prism API and artifact contracts

The [final PRD](PRD.md), [final architecture](ARCHITECTURE.md), [TRD](TRD.md) and [experience specification](EXPERIENCE.md) define the scope. The checked-in TRD is marked `draft`. The two published routes below have exact wire schemas. The required extensions have logical schemas and a [decision register](#decision-register). Names and values in logical JSON examples illustrate the data without defining wire names or enum values.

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
| `POST /api/v1/predictions` | `application/json` body with `model_id` and `request_text`. No path or query parameters. | `200`, single prediction JSON. See D1 for the additive receipt. | One result. |
| `POST /api/v1/runs/simulation` | JSON start body with operation key, model identity and optional rate. | `201` new run, `200` replay. | One durable run. |
| `GET /api/v1/runs/simulation/{run_id}` | Opaque run ID. | `200` current durable snapshot. | One run. |
| `PATCH /api/v1/runs/simulation/{run_id}` | JSON body with `action` (`pause`, `resume`, `stop`, or `set_speed`). Include `requests_per_second` for `set_speed` only. | `200` committed control snapshot. | One control. |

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

`GET /api/v1/readiness` returns `200` with `Cache-Control: no-store` and independent status objects for `service`, `storage`, `sample_pack`, `models`, `benchmark_evidence`, and `active_simulation`. Every component status has `status` (`"ready"` or `"unavailable"`) and `reason` (`null` when ready, or `{ "code", "message" }` when unavailable). Each entry in `models` matches `ModelDiscovery` ordering (`logistic_regression`, `decision_tree`, `ann`), preserves `model_version` and `source` nullability, and adds `reason`. `active_simulation` is `null` until B4 supplies active simulation context. Safe reason codes and messages never expose raw request text, local filesystem paths, or exception details.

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
    "reason": { "code": "SAMPLE_PACK_UNAVAILABLE", "message": "Sample pack readiness is not verified." }
  },
  "models": [
    { "model_id": "logistic_regression", "status": "ready", "model_version": "lr-demo-1", "source": "trained", "reason": null },
    { "model_id": "decision_tree", "status": "unavailable", "model_version": null, "source": null, "reason": { "code": "MODEL_NOT_SUPPORTED", "message": "Decision Tree inference is not enabled in this build." } },
    { "model_id": "ann", "status": "unavailable", "model_version": null, "source": null, "reason": { "code": "MODEL_NOT_SUPPORTED", "message": "ANN inference is not enabled in this build." } }
  ],
  "benchmark_evidence": {
    "status": "unavailable",
    "reason": { "code": "EVIDENCE_UNAVAILABLE", "message": "Benchmark evidence readiness is not verified." }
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
| Readiness response (B2 D6) | `#/$defs/ReadinessResponse` |
| Prediction request | `#/$defs/PredictionRequest` |
| Prediction response | `#/$defs/Prediction` |
| Operation recovery response | `#/$defs/OperationRecovery` |
| Application error | `#/$defs/ApiError` |

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$defs": {
    "ModelId": { "enum": ["logistic_regression", "decision_tree", "ann"] },
    "Provider": { "enum": ["trained", "mock"] },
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
        "active_simulation": { "type": ["object", "null"] }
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
      "type": "object",
      "required": [
        "model_id", "model_version", "source", "class_id", "class_label",
        "classification", "confidence", "inference_time_ms", "save_receipt"
      ],
      "properties": {
        "model_id": { "$ref": "#/$defs/ModelId" },
        "model_version": { "type": "string" },
        "source": { "$ref": "#/$defs/Provider" },
        "class_id": { "type": "string" },
        "class_label": { "type": "string" },
        "classification": { "enum": ["normal", "malicious"] },
        "confidence": { "type": "number", "minimum": 0, "maximum": 1 },
        "inference_time_ms": { "type": "number", "minimum": 0 },
        "save_receipt": { "$ref": "#/$defs/SaveReceipt" }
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
        "kind": { "enum": ["prediction", "run"] },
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
          "then": { "properties": { "retry_eligible": { "const": false } } } }
      ]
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
| `413` | `REQUEST_TOO_LARGE` | Decoded request text exceeds 65,536 UTF-8 bytes. |
| `404` | `RECORD_NOT_FOUND` | The requested API resource or saved record is not found. |
| `405` | `METHOD_NOT_ALLOWED` | The route does not accept the supplied HTTP method. |
| `422` | `INVALID_INPUT` | A required field is absent, has the wrong type, contains blank request text, or includes an unknown mutation field. |
| `422` | `UNKNOWN_MODEL` | A string model ID is outside the v1 set. |
| `503` | `MODEL_UNAVAILABLE` | The selected model or its required files failed to load. |
| `409` | `MODEL_REVISION_MISMATCH` | A new or retryable tracked submission expects a different model revision or provider than the runnable model. |
| `409` | `OPERATION_KEY_CONFLICT` | An operation key is already bound to another input or model selection. |
| `409` | `OPERATION_IN_PROGRESS` | The same operation is active or its outcome remains uncertain. |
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

## Required API operations with open wire details

The table names capabilities. A route may serve several of them. The prediction and operation recovery routes below are assigned; remaining route and method details are open unless stated otherwise.

| Operation | Required input concepts | Result or effect | Route and method |
| --- | --- | --- | --- |
| Submit and save a manual prediction | Published inputs. For dashboard work, retained operation key, expected revision and expected provider. | Prediction plus save receipt. | Extend `POST /api/v1/predictions`. Placement under D1. |
| Recover a prediction or run start | Retained operation or start key. | Attempt state, retry eligibility and the original committed prediction or run ID when available. | Prediction: `GET /api/v1/operations/{operation_key}`. Run-start recovery remains open under D1. |
| Read resource readiness or load a manual example | Local setup. Example selection if exposed. | Independent readiness and reasons. Bundled sanitized example loading performs no inference. | Open D2, D6. The example may ship as a static asset. |
| Start simulation | Start key, selected model, expected identity and requested scheduling speed. | Durable run ID, fixed provenance, state and effective speed. | Open D2. |
| Read simulation state | Run ID or current/most-recent lookup for unscoped Live Stream. | State, effective speed, saved and failed counts and applicable failure context. | Open D2. |
| Control simulation | Run ID and action. Required rate for `set_speed`. | Updated state and effective rate. | Published under [Simulation and run recovery](#simulation-and-run-recovery). |
| Validate or stage CSV | CSV content within agreed limits. | Validation summary, record-numbered reasons, and usable input or staging reference. | Open D3, including whether staging has a route. |
| Start bulk analysis | Start key, selected model, expected identity and validated input source. | Durable run ID and initial state. | Open D3. |
| Read bulk status and results | Run ID and any pagination input. | Validation, progress, per-record outcomes, aggregates and labeled-subset evaluation. | Open D3, D5. |
| Search history or read Live Stream | Mode-specific search, scope, sort, page and run context. | Committed rows, history result count and live catch-up or pending count. | Open D4, D5. |
| Read a saved request or alert | Opaque request or alert ID. | Detail and exact record linkage. | Open D4. |
| Read Overview activity | Time range and applicable provider/run scope. | Scoped confirmed traffic and recent alerts. Benchmark uses independent evidence. | Open D6. |
| Read Threat Analysis | Time, predicted category, endpoint including unknown, applicable provider/run scope and alert page. | Scoped totals, bins, distributions and paginated alerts. | Open D4–D6. |
| Read benchmark, experiments or a file | Installed evidence and any selected model or indexed entry. | Benchmark and experiment metadata, readiness and indexed local files. | Open D7. |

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

**B4.2 start and status routes.** `POST /api/v1/runs/simulation` requires `operation_key` (8–128 ASCII letters, digits, `_` or `-`), `model_id`, `expected_model_version`, and `expected_source` (`trained` or `mock`). Optional `requests_per_second` defaults to `2.0` and accepts finite JSON numbers from `0.5` through `10.0`, including fractional values. Unknown fields, booleans, strings, malformed keys, and out-of-range rates return `422 INVALID_INPUT`; an unsupported model ID returns `422 UNKNOWN_MODEL`. A new verified run returns `201`; a replay of a committed key returns `200` with the current snapshot of the original run. A key is bound to the simulation-start kind, model identity, provider and normalized initial rate. A key reused for a different operation or input returns `409 OPERATION_KEY_CONFLICT`. A different key cannot start while a simulation is nonterminal (`409 RUN_ALREADY_ACTIVE`).

For new work, the service checks the runnable model identity and revalidates the held-out sample pack before admission. Unavailable models return `503 MODEL_UNAVAILABLE`; changed revisions or providers return `409 MODEL_REVISION_MISMATCH`; an unusable pack returns `503 SAMPLE_PACK_UNAVAILABLE`. The admitted ordered pack snapshot and model handle stay fixed for that run. The starting run and its start-operation link are committed together before the lifespan-owned worker is scheduled.

`GET /api/v1/runs/simulation/{run_id}` returns a durable snapshot, including after terminal state. Unknown IDs and IDs belonging to another run mode return `404 RECORD_NOT_FOUND`. It includes `run_id`, `mode`, `model_id`, `model_version`, `source`, `bundle_id`, `input_source` (`sample_pack_id`, `dataset_revision`, `split`, `split_id`), `state`, `effective_requests_per_second`, `sample_count`, `saved_count`, `failed_count`, `inference_failed_count`, `storage_failed_count`, `progress_incomplete`, and nullable safe `failure_reason` (`code`, `message`). `sample_count` is the admitted pack size; outcome counters reflect durable item outcomes. The simulation worker enters `running`, claims each item before inference, processes the fixed pack sequentially, and finishes `completed` when all samples settle. Request/prediction rows, a malicious prediction’s exact alert, its run-item links and the saved counter commit atomically. Normal predictions have no alert. `GET /api/v1/operations/{operation_key}` reports simulation starts as `kind: "simulation_start"` and includes the current linked run snapshot.

**Simulation controls.** `PATCH /api/v1/runs/simulation/{run_id}` accepts `{"action":"pause"}`, `{"action":"resume"}`, `{"action":"stop"}`, or a rate change such as `{"action":"set_speed","requests_per_second":1.25}`. Only `set_speed` accepts and requires `requests_per_second`, using the same finite JSON number range of `0.5` through `10.0` as Start, including fractions. Invalid bodies, actions, and extra fields return `422 INVALID_INPUT`. Malformed JSON returns `400 INVALID_JSON`. A committed control returns `200` with the same durable run snapshot as the status route. Unknown and wrong-mode IDs return `404 RECORD_NOT_FOUND`. A state-incompatible or terminal action returns `409 INVALID_RUN_TRANSITION`.

Pause is accepted only from `running`, stop from `running` or `paused`, and resume only from `paused`. The control transaction shares SQLite's write lock with the next-item claim. A winning claim becomes the single in-flight item. A winning pause or stop prevents another claim. With an item in flight, pause and stop report `pausing` and `stopping` until that item records its saved or failed outcome, then settle as `paused` or `stopped`. Without an in-flight item, they can return the settled state immediately. Resume continues the same run at the next unclaimed pack position and preserves committed counts. If a pause settles the final sample, the run remains `paused` until explicit resume completes it. Accepted pause and stop take precedence over exhaustion. Controls wake scheduler waits promptly. After an uncertain or lost control response, read `GET /api/v1/runs/simulation/{run_id}` before issuing another action. Controls have no replay key. The API's Host, supplied mutation-Origin, JSON, schema and safe-error boundary also applies to PATCH, and responses use `Cache-Control: no-store`.

`set_speed` is accepted in `running` and `paused` and persists `effective_requests_per_second` in the snapshot. While running, the scheduler wakes and starts the next pending interval from the accepted change. While paused, that interval starts on explicit resume. The interval is `1 / effective_requests_per_second` seconds. Any in-flight item settles normally. The effective rate is the scheduling setting. Measured throughput can be lower when inference or persistence takes longer than the interval, and the scheduler does not dispatch a catch-up burst.

- Recover confirmed progress by run ID or the original start key. When an item write loses its acknowledgement, the worker checks the durable outcome by run and sample identity. If settlement remains unconfirmed, scheduling stops and `progress_incomplete` identifies claimed work still awaiting a confirmed outcome. The snapshot retains confirmed counters. Unreadable status returns `500 STORAGE_FAILED`. A fatal worker error records `failed` with a safe reason when storage confirms the transition. While a suspended run remains nonterminal, it blocks new admission and controls return `500 STORAGE_FAILED`.
- Shutdown halts new scheduling and lets the in-flight sample settle when possible. Startup reconciles all remaining nonterminal runs to `interrupted` before serving. Committed start keys, saved results, and provenance remain available after interruption or failure. Reads and committed start replays leave scheduling idle. Explicit Start with a fresh key creates a new run after the previous run reaches a terminal state.
- Simulate bundled legitimate and malicious requests from the frozen held-out test set. Record source and split provenance. An unusable sample pack blocks start with a reason. Admit at most one nonterminal simulation.
- Pause and stop halt new scheduling and settle the in-flight item. Resume continues the same paused run. Speed changes affect future scheduling. Exhaustion completes the run. Terminal runs reject controls. The scheduling rate is distinct from measured throughput. Display pause only freezes presentation.
- The UI shows ready, starting, running, pausing/paused, stopping/stopped, completed, interrupted and failed. D2 covers state tokens, transition and control-response shapes, and concurrency of controls. D8 covers measured limits.

Logical simulation status example

```json
{
  "run_id": "run_example_1",
  "mode": "simulation",
  "model_id": "logistic_regression",
  "model_version": "lr-demo-1",
  "source": "trained",
  "bundle_id": "bundle-demo-1",
  "input_source": {
    "sample_pack_id": "sha256:example",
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

Validate locally. Reject unreadable or malformed files, files beyond configured limits, missing request column and zero usable records, including header-only files. Count the header as CSV record 1 and a quoted multiline field as part of one record. Reject blank request rows with their original record number and reason. A missing or unrecognized reference label leaves a usable request eligible for inference. Pass only request text to the inference core. The experience specification proposes `Full_HTTP_Request` and optional `Label`. The import format, staging protocol and limits remain open under D3 and D8.

| Logical record | Required data |
| --- | --- |
| Validation summary | Data record count, usable and rejected counts, rejection reasons by original record number, and reference-label coverage. |
| Bulk run status | Shared run identity, provenance and lifecycle, validation, processing progress, known submitted/predicted/validation-rejected/inference-failed/saved counts and completeness of recovered outcomes. |
| Bulk item | Stable item ID and original CSV record number, with validation rejection, inference failure or prediction as applicable. Independent save state and confirmed links where stored. Separate reference label, mapped class where valid, and evaluation eligibility or reason. |
| Observed bulk totals | Verdict and category counts over available successful predictions with that denominator. A successful inference may contribute even if storage failed. |
| Labeled-subset evaluation | Accuracy, macro F1, classes included in the macro average and per-class reference support over successful predictions with valid mapped references. Report eligible count out of successful predictions. Disclose which outcomes incomplete recovery includes. Undefined values display N/A. Evaluation is unavailable with zero eligible labels. |

Logical example of coverage and counters

```json
{
  "dataRecords": 5,
  "rejectedAtValidation": 1,
  "submittedForInference": 4,
  "predicted": 3,
  "failedAtInference": 1,
  "saved": 2,
  "verdictDenominator": 3,
  "eligibleForEvaluation": 2,
  "evaluationCoverageDenominator": 3
}
```

[TR-RUN-03–05](TRD.md#analysis-and-persistence) · [Bulk behavior](EXPERIENCE.md#bulk-analysis)

### Saved records, scope and pagination

| Logical record or read | Required data or behavior |
| --- | --- |
| Request summary | Opaque request ID, analyzed UTC time, parsed HTTP method and endpoint where known, mode, original model name/ID, revision and provider, class and verdict, confidence, inference duration and run link where applicable. |
| Request detail | Summary, full saved request text when retrievable, separate reference label when available, and linked alert ID when present. Keep metadata visible when text is unavailable. |
| Alert summary/detail | Opaque alert ID and exact request ID, category, analyzed time, endpoint where known, confidence, mode and original model identity and provider. Detail includes the related request summary where available. Keep the alert visible if its request is unavailable. |
| Request History | Search saved request text or endpoint. Filter by date/time, mode, model, verdict, attack category and applicable run and provider. Return scoped result count and a page of rows. Newest first by default, with sorts by time, confidence or inference duration. |
| Live Stream | Read recent saved simulation predictions for an identified run, newest first. Support catch-up and the number of rows waiting during display pause. If incremental, use a commit-ordered cursor separate from analysis-time display ordering so late commits remain visible. |
| Saved alerts | Filter by time, predicted category and endpoint, including unknown, with applicable provider and run scope. Page newest-first results. |
| Detail lookup | Resolve by opaque ID independently of current filters and model selection. Distinguish absent records, unavailable evidence and failed reads. |

The backend owns scope, filtering, sorting and pagination. Break ties by a stable ID. Continue a list within its active scope and restart at the first page when filters change. History search must support request text while keeping supplied request content out of URLs. D4 and D5 cover safe search transport, pagination, consistency during inserts and invalid or stale page behavior.

Logical example of an empty history page

```json
{ "rows": [], "matchingCount": 0 }
```

[TR-STORE-01–03](TRD.md#analysis-and-persistence) · [Traffic and history](EXPERIENCE.md#live-traffic--request-history) · [Threat Analysis](EXPERIENCE.md#threat-analysis)

### Overview, Threat Analysis and readiness

- **Readiness** (`GET /api/v1/readiness`) reports `service`, `storage`, `sample_pack`, `models`, `benchmark_evidence` and `active_simulation` independently using the [B2 readiness contract](#read-component-readiness-d6-b2) (`#/$defs/ReadinessResponse`). Model discovery has its own published route. The demo requires matching benchmark evidence even when inference is available independently.
- **Overview** derives total, normal and malicious prediction counts, malicious share, mean inference time and its contributing count, traffic time bins, attack-category counts and recent alerts from confirmed records. The share denominator is all saved successfully classified predictions in scope. A zero denominator displays N/A. Use the same scope for drill-downs. The independently loaded benchmark snapshot shows matching held-out accuracy and macro F1 for the selected revision and identifies the split.
- **Threat Analysis** uses the same saved alert population for total alerts, distinct detected categories, time bins, ranked categories, ranked known endpoints, unknown endpoint count and paginated alerts. Bin selection applies the corresponding time scope. Include interval and zone context so drill-downs reproduce the counts. Preserve applicable time, provider and run scope across reads and their drill-downs.

Logical example of Overview counters for a scope with one saved normal prediction

```json
{
  "totalPredictions": 1,
  "normalPredictions": 1,
  "maliciousPredictions": 0,
  "maliciousShare": 0,
  "meanInferenceTimeMs": 1.4,
  "meanInferenceSampleCount": 1,
  "recentAlerts": []
}
```

[TR-UI-02–04](TRD.md#dashboard-and-accessibility) · [Overview](EXPERIENCE.md#overview)

### Benchmark and evidence access

| Logical record | Required data and behavior |
| --- | --- |
| Evidence identity | Dataset revision, bundle ID, model revisions and trained/mock provenance, feature and label schema identities, split IDs and sample counts, protocol and measurement conditions. Check evidence against installed artifacts before presenting it as current. |
| Validation and recommendation | Comparable validation macro F1, false-positive rate, attack recall and inference latency per model. Rank by validation macro F1 and identify tied leaders. Withhold the current recommendation when comparable matching validation evidence is missing. |
| Held-out comparison and detail | Accuracy, precision, recall, F1, macro and weighted F1, false-positive and false-negative rates, per-class precision/recall/F1/support, and actual-by-predicted confusion counts and row shares in verified class order. State averaging and undefined-value conventions. |
| Computational and experiment evidence | Training wall time, inference latency, throughput, model size, applicable peak RAM, units, cohort, conditions, configuration, seed, splits, protocol and results. Include applicable loss and tree-complexity evidence, experiment variable and generalization observations, and dataset cleaning/grouping, label, split and preprocessing provenance. |
| Evidence index and file access | Installed entries for runnable notebooks or scripts, instructions and exported results. Resolve downloads only through explicit entries confined to the configured root. Missing or unindexed files are unavailable. Keep readable independent evidence with its provenance when current evidence is missing or mismatched. |

False-positive rate uses legitimate reference requests predicted malicious over legitimate reference requests. False-negative rate uses malicious reference requests predicted legitimate over malicious reference requests. Macro F1 weights included classes equally. Weighted F1 uses reference support. Label undefined values N/A in the UI, including confusion row shares with zero support. Preserve evidence for the actual measurement protocol.

Logical example of readable benchmark evidence with a revision mismatch

```json
{
  "modelId": "logistic_regression",
  "installedRevision": "lr-demo-2",
  "evidenceRevision": "lr-demo-1",
  "evidenceSplit": "example-held-out",
  "evidenceIsCurrent": false,
  "currentRecommendationAvailable": false
}
```

[TR-EVAL-01–06](TRD.md#evaluation-and-evidence) · [Model Benchmark](EXPERIENCE.md#model-benchmark)

### Required failure outcomes with unpublished codes

Use the application error envelope for new application errors. Recovery, validation and per-item outcomes can also be data in successful reads. Their exact HTTP statuses, stable codes and state encodings are open.

| Required distinction | Decision |
| --- | --- |
| Unreachable upstream, invalid host or unexpected mutation origin versus an application error | D10 |
| Stale expected revision/provider, conflicting key, active or uncertain attempt, and confirmed uncommitted retry | D1, D10 |
| Successful inference with failed or unresolved save versus inference failure | D1, D10 |
| Unusable sample pack, another nonterminal simulation, invalid speed, and control against an incompatible or terminal state | D2, D8, D10 |
| Unreadable/malformed CSV, limit violation, missing request column, zero usable rows and per-item failures | D3, D8, D10 |
| Invalid scope, sort or page, missing request/alert/run, storage or query error and unavailable request evidence | D4–D6, D10 |
| Missing, unindexed, unavailable or mismatched benchmark evidence | D7, D10 |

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

| ID | Decision still needed | Gate |
| --- | --- | --- |
| D1 | Operation key transport, syntax, retention and input identity comparison. Expected model revision/provider field names and placement. Save receipt and recovery paths, methods, schemas, state tokens, conflict mapping and absent-key retry behavior. | B3 resolves tracked prediction fields, `GET /api/v1/operations/{operation_key}`, receipt/recovery schemas, states (`active`, `uncertain`, `failed_uncommitted`, `interrupted`, `committed`), replay, retry and conflict behavior. Run-start recovery remains for B4/B5. |
| D2 | Simulation start/read/control paths and methods, current/most-recent lookup, state/action encoding and concurrency of controls. Sample readiness, pack schema, speed precision and default. | B2.5 resolves sample-pack readiness and held-out provenance. B4.2 resolves verified start and durable status. B4.4 resolves run-ID PATCH lifecycle transitions, in-flight settlement, serialization and conflict behavior. B4.5 resolves effective rate changes while running or paused. Current/most-recent lookup and measured laptop limits remain open for later integration. |
| D3 | CSV validation/staging workflow, CSV upload media type, and start/status/result paths and methods. Choose staged-input ownership/lifetime, exact validation, progress and result schemas, partial count semantics and access to row results. | Before bulk integration. |
| D4 | History, live and alert routes/methods and wire fields. Search matching and safe transport, filter combination, endpoint and unknown handling, time bounds and timestamp encoding, sort values and tie-break direction. | Before traffic and alert integration. |
| D5 | Pagination style, parameter and response names, default and maximum sizes, totals, empty/invalid/stale pages and stability under writes. Choose live catch-up mechanism and which run-item lists are independently paged. | Before list and stream integration. |
| D6 | Readiness and aggregate routes/methods, schemas, dependency reasons, scope and freshness semantics, bin bounds/zone, recent-alert limit, drill-down consistency and manual sample distribution. | B2.1 resolves `GET /api/v1/readiness`, its component/model readiness shape, and safe reason codes. Overview and Threat Analysis aggregate routes remain open for B6. |
| D7 | Evidence index and file IDs, access paths and methods, content types and download behavior, exact benchmark and experiment schemas, undefined metric encoding, readiness and mismatch responses. | B2.6 resolves current-bundle evidence readiness below. Benchmark response, evidence index, downloads, and display mismatch behavior remain before B7 integration and exporter handoff. |
| D8 | Confirm CSV headers, encoding, dialect, duplicate/extra-column handling and reference label mapping. Measure request, file and row limits, simulation speed bounds, concurrency and timeouts on the demo laptop. Align proxy and backend limits. | B3 fixes the manual request-text ceiling at 65,536 decoded UTF-8 bytes. CSV/import limits, simulation scheduling limits, laptop measurements and proxy alignment remain before enabling B4/B5. |
| D9 | Freeze exact JSON keys, types and validation where manifest, preprocessing and labels currently specify logical contents. Confirm model array dtype/value checks, parity tolerance and measurement protocol with the exporter. | B2.1 resolves `manifest.json`, `preprocessor.json`, `labels.json`, and `logistic_regression.npz` array/dtype/finite checks. B2.2 resolves `decision_tree.npz` array/dtype/graph/leaf checks. B2.3 resolves `ann.npz` array/dtype/dimension/finite checks. Parity tolerance and exporter handoff verification remain for I1. |
| D10 | Map new failures to HTTP status and stable code. Confirm media-type handling, unknown-field handling, precedence when multiple validations fail, and breaking-change/deprecation policy. | B1.1 resolves Host, mutation-Origin, malformed-JSON, schema/input and generic HTTP mappings. B3 resolves prediction/operation conflicts as `409`, model identity mismatch as `409`, unavailable model as `503`, inference failure as `500 PREDICTION_FAILED`, and unverified storage/operation access as `500 STORAGE_FAILED`; see [Errors and readiness](#errors-and-readiness). Input precedence is Host → supplied mutation Origin → JSON → schema/input. Endpoint-specific media-type cases and broader breaking-change/deprecation policy remain open for affected additions. |

#### D2 sample-pack readiness (B2.5)

`PRISM_SAMPLES_DIR` contains `sample-pack.json`, a UTF-8 JSON object with exactly `schema_version` (`1`), `sample_pack_id`, `dataset_revision`, `split` (`"test"`), `split_id`, and `samples`. Each sample has exactly `sample_id`, `class_id`, and nonblank valid UTF-8 `request_text` within the shared 65,536 decoded UTF-8 byte ceiling. Sample IDs are unique; class IDs must exist in the installed label map; the pack must include at least one `normal` and one malicious class. `sample_pack_id` is `sha256:<hex>` over canonical UTF-8 JSON (sorted keys, compact separators, non-ASCII preserved) of the `dataset_revision`, `split`, `split_id`, and `samples` fields. This binds the pack identity to its content and declared split provenance. The pack is ready only when its dataset revision and split ID match the loaded bundle's dataset revision and `split_ids.test`, and the bundle's shared label map is available. Missing, malformed, mismatched, oversized, unencodable, or content-changed packs report `SAMPLE_PACK_UNAVAILABLE` with a generic safe message. Readiness checks the configured pack at process startup and rechecks it on each `GET /api/v1/readiness` read so a restored pack takes effect without restarting. B4 revalidates the same snapshot when a simulation starts. This resolves the sample-pack readiness part of D2.

#### D7 benchmark-evidence readiness (B2.6)

The optional `benchmark` member of bundle `manifest.json` is a component reference with exactly `path` and `sha256`. Resolve it inside the configured bundle root and verify its SHA-256 before decoding. Its file is a UTF-8 JSON object with exactly these fields: `benchmark_schema_version` (`1`), `bundle_id`, `dataset_revision`, `feature_schema_version`, `feature_names`, `label_schema_version`, `classes`, `evaluation_split` (`"test"`), `split_id`, and `models`. `feature_names` must equal the validated ordered feature names. `classes` must equal the validated ordered label definitions, including class ID, display label, and source labels. `split_id` must equal the validated bundle `split_ids.test`. `models` must contain exactly `logistic_regression`, `decision_tree`, and `ann`; each value has exactly `model_version` and `source`, where source is `"trained"` and the immutable version matches that ready trained model in the installed bundle. All three models must be ready and trained for the evidence to be current. A mock, missing model, malformed or missing reference/file, failed digest, unsupported schema, or any identity mismatch leaves `benchmark_evidence` unavailable without changing inference or other readiness states. The readiness read reports `EVIDENCE_UNAVAILABLE` with a safe generic reason. B7 owns benchmark responses, independent readable results, the evidence index and downloads.

## Integration acceptance

Export sanitized fixture input and training-side results for all three model revisions. Compare feature vectors at the preprocessing boundary and confidence at the API within a documented floating-point tolerance. Require exact class ID, classification and model revision matches. Measure inference timings separately.

Exercise the published API for all three models and each documented error through the dashboard origin. Verify a missing model affects only that model and missing shared preprocessing or labels affects its dependents. Test stale model selection, lost-response recovery, replay with exactly one commit, rollback without orphan alerts, and restart during a run with saved results and incomplete progress recoverable. Confirm a restart does not dispatch work again.

With external networking disabled, rehearse all three modes and five page outcomes with the installed trained bundle, samples and matching evidence. Include upload at the agreed CSV limit, receipt recovery, alert-to-exact-request navigation and indexed local evidence downloads. [TRD release verification](TRD.md#verification-and-release) · [PRD success metrics](PRD.md#success-metrics)
