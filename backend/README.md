# Start the local Prism API

The API runs as one Uvicorn worker and binds to loopback. It does not load model or sample files during startup, so it can start before training artifacts are installed.

At FastAPI lifespan startup, the configured SQLite database is initialized idempotently before the app serves requests. Existing rows are retained across restarts. The schema is versioned and includes durable request/prediction, alert, operation-key, run, run-item, and bulk-staging records. Managed connections verify foreign-key enforcement and WAL mode.

From the repository root, install the pinned runtime and test dependencies, then start the API:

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
| `PRISM_BUNDLE_DIR` | `artifacts/bundle_v1` | Installed model bundle directory. |
| `PRISM_SAMPLES_DIR` | `artifacts/samples` | Installed sample directory. |
| `PRISM_ALLOW_MOCKS` | `false` | Explicit development-only mock inference switch. |

Versioned `/api/v1/` responses are marked `Cache-Control: no-store`. Host and mutation-origin rejections use the v1 JSON error envelope. Request validation errors do not include submitted values; unexpected failures use a generic response and a generic operational log message.

Run the in-process boundary tests with:

```powershell
python -m unittest discover -s backend/tests -v
```
