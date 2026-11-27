# Prism Prediction and Model Artifact Contract

This contract lets the application workstream build against fixtures while the student trains the models. It covers model discovery, single-request inference and the handoff of trained artifacts. Manual, simulation and bulk analysis share the same inference engine. See the [Prism PRD](PRD.md) for the release criteria.

## Local prediction API v1

Serve JSON through the local application backend bound to loopback. Request text is classifier input. The backend handles it locally as data.

### List models

`GET /api/v1/models` returns `200` with a `models` array. It lists `logistic_regression`, `decision_tree` and `ann` even when an entry is unavailable. Each entry has `model_id`, `status`, `model_version` and `source`.

| Field | Type | Meaning |
| --- | --- | --- |
| `model_id` | string | Stable model identifier. |
| `status` | `ready` or `unavailable` | Whether the selected inference provider can return a prediction. |
| `model_version` | string or `null` | Immutable revision of the loaded model, or `null` when unavailable. |
| `source` | `trained`, `mock` or `null` | Provider for a ready model. Unavailable entries use `null`. |

### Analyze one request

`POST /api/v1/predictions` accepts a JSON object containing `model_id` from the three identifiers above and `request_text`, a nonblank string containing the request to classify. A successful response uses `200`.

| Field | Type | Meaning |
| --- | --- | --- |
| `model_id` | string | Requested model. |
| `model_version` | string | Loaded model revision. |
| `source` | `trained` or `mock` | Inference provider. |
| `class_id` | string | Stable identifier from the shared label mapping, such as `normal`. |
| `class_label` | string | Display label from the same mapping. |
| `classification` | `normal` or `malicious` | `normal` when the predicted class is `normal`, otherwise `malicious`. |
| `confidence` | number in `[0, 1]` | Model's estimated score for the predicted class. Calibration requires separate evidence. |
| `inference_time_ms` | nonnegative number | Elapsed preprocessing and inference time, excluding HTTP transport and history storage. |

Manual, simulation and CSV callers use the same model IDs, label mapping and prediction result. Reference labels from a CSV are used for evaluation after inference. They are separate from model input.

### Errors and readiness

Errors use `{ "error": { "code": "…", "message": "…" } }`. Messages omit request content and local file paths.

| HTTP status | Code | Condition |
| --- | --- | --- |
| `400` | `INVALID_JSON` | The request body cannot be decoded as JSON. |
| `422` | `INVALID_INPUT` | A required field is absent, has the wrong type or contains blank request text. |
| `422` | `UNKNOWN_MODEL` | The model identifier is outside the v1 set. |
| `503` | `MODEL_UNAVAILABLE` | The selected trained model or its required files failed to load. |
| `500` | `PREDICTION_FAILED` | A ready model failed while processing an otherwise valid input. |

The backend remains available when one or more models fail artifact validation. It lists affected models as unavailable and serves ready models. Mock providers require explicit development configuration and identify themselves as `mock`. The offline demonstration requires all three entries to be `ready` with `source: trained`.

## Model bundle v1

The student exports one local bundle with a `manifest.json`, shared `preprocessor.json` and `labels.json`, a numeric `.npz` file per model, and a `benchmark.json`. The application loads the installed bundle at startup. `manifest.json` includes `bundle_schema_version: 1`, an immutable `bundle_id`, `feature_schema_version`, `label_schema_version`, dataset revision, split identifiers, each model's ID and immutable revision, and the SHA-256 digest and relative filename of every component. A changed trained model receives a new model revision.

`preprocessor.json` records the ordered feature vector and all fitted transformation settings. `labels.json` is an ordered list of class IDs, display labels and verified source labels. Array class indices follow this order. `benchmark.json` identifies the trained model revisions, the evaluation split for each result, and the protocol and metrics required by the PRD.

Let `F` be the feature count, `C` the class count, `N` the tree node count and `H` the ANN hidden-layer width. The v1 model archives contain these arrays.

| Model | Required arrays |
| --- | --- |
| `logistic_regression` | `weights` `[F, C]` and `bias` `[C]`. |
| `decision_tree` | `feature_index`, `threshold`, `left_child` and `right_child` `[N]`, plus `class_counts` `[N, C]`. Node `0` is the root. A leaf uses `-1` for both child indices. Other nodes route values less than or equal to `threshold` to the left child. |
| `ann` | `hidden_weights` `[F, H]`, `hidden_bias` `[H]`, `output_weights` `[H, C]` and `output_bias` `[C]`. The hidden activation is ReLU and the output is softmax. |

Load the arrays with `allow_pickle=False`. Verify supported schema versions, component digests, class order, array shapes and model revisions before advertising readiness. An incompatible shared preprocessor or label map makes each dependent model unavailable. The bundled benchmark must match the models used in the final demonstration. [NumPy loading reference](https://numpy.org/doc/stable/reference/generated/numpy.load.html)

## Integration acceptance

The student exports fixture input strings and expected results from the training-side inference path. Fixtures use approved demo text and carry the model revision. For each of the three models, compare feature vectors at the preprocessing boundary and confidence scores at the API within a documented floating-point tolerance. Require exact matches for class IDs, derived classifications and model revisions. Measure inference timings independently.

Run the fixture checks with the network disabled. Verify that a missing model file exposes that model as unavailable while the other ready models still predict. Verify that missing shared preprocessing makes all dependent models unavailable. The final demo uses the tested, trained bundle and its matching benchmark results.
