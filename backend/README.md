# Start the local Prism API

The API runs as one Uvicorn worker and binds to loopback. It loads the installed bundle registry during startup after SQLite initialization and recovery, and still starts when no bundle or sample artifacts are installed yet.

At FastAPI lifespan startup, the configured SQLite database is initialized idempotently before the app serves requests. Existing rows are retained across restarts. The schema is versioned and includes durable request/prediction, alert, operation-key, run, run-item, and bulk-staging records. Managed connections verify foreign-key enforcement and WAL mode.

After SQLite initialization and reconciliation, startup validates the configured `PRISM_BUNDLE_DIR` read-only (`manifest.json`, `preprocessor.json`, `labels.json`, and supported `.npz` model archives with `allow_pickle=False`) and populates the process model registry.

## Local setup and startup

From the repository root, install the pinned runtime (including `core` and `numpy`) and test dependencies, then start the API:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[test]"
python -m backend
```

The default listener is `http://127.0.0.1:8000`. Set these variables before startup to override local paths or the dashboard origin:

| Variable | Default | Purpose |
| --- | --- | --- |
| `PRISM_HOST` | `127.0.0.1` | Loopback listener address. Non-loopback values are rejected. |
| `PRISM_PORT` | `8000` | Listener port. |
| `PRISM_ALLOWED_ORIGIN` | `http://127.0.0.1:3000` | Browser origin allowed to send mutations. |
| `PRISM_DB_PATH` | `data/prism.sqlite3` | Local SQLite database path. |
| `PRISM_INSTALL_DIR` | `artifacts/` | Root published by [the offline installer](../ML/README.md#publish-a-complete-offline-installation). Startup reads the active generation once for both paths. |
| `PRISM_BUNDLE_DIR` | `artifacts/bundle_v1` | Standalone bundle directory for fixtures and legacy installs. |
| `PRISM_SAMPLES_DIR` | `artifacts/samples` | Standalone samples directory for fixtures and legacy installs. |
| `PRISM_ALLOW_MOCKS` | `false` | Set to `true` to enable development mocks for unavailable trained models. |

## Installing a bundle v1 fixture

Use `PRISM_INSTALL_DIR` on its own for a complete offline installation. The standalone paths apply when either path is explicitly configured or when the default `artifacts/` root has no active generation.

Place a bundle directory at `artifacts/bundle_v1` (or point `PRISM_BUNDLE_DIR` to your fixture directory) containing:

- `manifest.json` (`bundle_schema_version: 1`, `feature_schema_version: 1`, `label_schema_version: 1`, `bundle_id`, `dataset_revision`, `split_ids`, `shared` references, and model entries under `models`)
- `preprocessor.json` (`feature_schema_version: 1`, ordered `feature_names` matching `core.features.FEATURE_NAMES`, `mean`, and positive finite `std`)
- `labels.json` (`label_schema_version: 1`, ordered `classes` starting with index `0` as `normal`)
- `logistic_regression.npz` (`weights` `[F, C]` and `bias` `[C]`, both `float64` with finite values)
- `decision_tree.npz` (`feature_index`, `left_child`, `right_child` `[N]` as `int64`; `threshold` `[N]` as finite `float64`; `class_counts` `[N, C]` as non-negative `int64` with positive leaf totals; rooted acyclic tree from node `0` with paired `-1` leaf sentinels)
- `ann.npz` (`hidden_weights` `[F, H]`, `hidden_bias` `[H]`, `output_weights` `[H, C]`, `output_bias` `[C]`, all `float64` with positive `H` and finite values)

Every component path in `manifest.json` must be relative within the bundle directory and match its recorded SHA-256 hex digest.

## Checking discovery and readiness

Versioned `/api/v1/` responses are marked `Cache-Control: no-store`. Host and mutation-origin rejections use the v1 JSON error envelope. Request validation errors do not include submitted values; unexpected failures and readiness reasons omit raw request text, absolute paths, and exception details.

With the API running on `http://127.0.0.1:8000`, inspect model discovery and component readiness:

```powershell
curl.exe -i http://127.0.0.1:8000/api/v1/models
curl.exe -i http://127.0.0.1:8000/api/v1/readiness
```

- `GET /api/v1/models` returns `200` with `logistic_regression`, `decision_tree`, and `ann` in order. Valid models report `"status": "ready"`, their `model_version`, and `"source": "trained"`; unavailable models report `"model_version": null` and `"source": null`.
- `GET /api/v1/readiness` returns `200` with independent `service`, `storage`, `sample_pack`, `models`, and `benchmark_evidence` statuses. `active_simulation` is the nonterminal simulation snapshot or `null`.
- `GET /api/v1/runs/simulation/current` returns the active simulation, the newest terminal simulation, or JSON `null` when none exists. See the [simulation contract](../docs/API.md#simulation-and-run-recovery) for Start, controls, and recovery.
- The sample pack is read from `PRISM_SAMPLES_DIR/sample-pack.json`. Its version 1 JSON shape, 65,536-byte UTF-8 per-sample ceiling, and held-out provenance checks are defined in [API.md](../docs/API.md#d2-sample-pack-readiness-b25). Pack readiness is checked at startup and rechecked on every `GET /api/v1/readiness` call (and on simulation start) so restoring or replacing the file takes effect without restarting.

## Enable development mocks

In a dedicated PowerShell terminal, set the switch and use a separate development database.

```powershell
$env:PRISM_DB_PATH = Join-Path ([System.IO.Path]::GetTempPath()) "prism-dev-$([guid]::NewGuid()).sqlite3"
$env:PRISM_ALLOW_MOCKS = 'true'
python -m backend
```

In another terminal, run the discovery and readiness commands above. Each unavailable trained model now shows `"status": "ready"`, `"source": "mock"`, and a stable `mock-` revision such as `mock-ann-v1`. This also works without an installed bundle. Valid trained models keep `"source": "trained"` and their installed revisions.

The shared inference service uses the same deterministic binary fixture for each mock model. It returns `normal` or `malicious` with a fixed confidence for that outcome and records the selected mock revision and source. The scores are synthetic. Use `ModelRegistry.trained_model_versions()` for trained demo and benchmark revision checks. It lists only ready trained revisions.

To disable mocks, stop the API, run `Remove-Item Env:PRISM_ALLOW_MOCKS` in the startup terminal, and restart it. Close the dedicated terminal when you finish using the development settings.

## Restart to reload

The registry captures one read-only snapshot at startup. After publishing a new offline installation or changing files under `PRISM_BUNDLE_DIR`, stop the `python -m backend` process (`Ctrl+C`) and start it again to load the updated bundle and samples.

## Verification

Run the shared core and backend test suites from the repository root:

```powershell
python -m unittest discover -s core/tests -v
python -m unittest discover -s backend/tests -v
```

The [B4 backend handoff](../docs/PHASE_B4_HANDOFF.md) records the simulation behavior and the laptop and dashboard-origin verification steps.
The [B5 backend handoff](../docs/PHASE_B5_HANDOFF.md) records the Bulk Analysis acceptance checks and integration gates.
The [B6 backend handoff](../docs/PHASE_B6_HANDOFF.md) records the saved-record API acceptance checks and I2 interaction examples.
The [B7 backend handoff](../docs/PHASE_B7_HANDOFF.md) provides the reproducible synthetic bundle and checked Benchmark, Overview and indexed attachment responses.
