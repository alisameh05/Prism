# B6 backend handoff

FastAPI publishes seven operations for Request History, Live Stream, saved alerts, Request Detail, Alert Detail, Threat Analysis and Overview. The [B6 API reference](API.md#b6-wire-schemas-and-examples) maps each operation to its request and response schemas. The [checked example file](examples/b6-api.json) includes complete HTTP request values and JSON responses. [Issue #112](https://github.com/alisameh05/Prism/issues/112)

## Reproduce the backend acceptance

Run these commands from the repository root with the [backend test environment](../backend/README.md#local-setup-and-startup) active.

```powershell
python -m unittest backend.tests.test_b6_handoff -v
python -m unittest discover -s backend/tests -v
python -m unittest discover -s core/tests -v
git diff --check
```

The handoff passed all four B6 acceptance tests, the full 223-test backend suite, all seven core tests and `git diff --check`. It ran on Windows with Python 3.13.13 and SQLite 3.50.4. With Pyright installed separately, `pyright --pythonpath .venv/Scripts/python.exe backend/tests/test_b6_handoff.py` reported zero errors.

The [acceptance sequence](../backend/tests/test_b6_handoff.py) uses FastAPI TestClient with lifespan, temporary file-backed SQLite, a synthetic validated Logistic Regression bundle, an ANN development mock and an inert sample pack. The save routes run the shared inference service. A gate holds an in-flight simulation prediction so the count-only poll can be checked before and after it commits. Controlled storage fixtures make unavailable evidence and independent Overview panel failures reproducible.

The test validates published request and response shapes and compares the examples with the actual FastAPI exchanges. For reproducibility, the examples use readable aliases for generated IDs, fixed analysis timestamps, a sample `read_at` and illustrative 1 ms durations. The test compares confidence to 12 decimal places and checks the actual Overview mean against the saved durations.

| Acceptance sequence | Observed outcome |
| --- | --- |
| Read an empty store, then save both verdicts through Manual Analysis, Automatic Simulation and Bulk Analysis. | The initial pages and stream are empty. The fixture saves seven predictions, including four malicious predictions linked to four alerts. History returns the saved model revisions and provenance. Mixed providers default to `trained`, while a scoped Bulk run defaults to its saved `mock` provider. |
| Bootstrap the stream, pause display, and resume from the same run cursor. | Bootstrap returns the first simulation save with watermark 3. While display remains paused, the waiting count moves from 0 to 2 and the watermark stays at 3. Two size-one pages deliver commits 4 and 5 even though their analyzed timestamps precede commit 3. A cursor from a Manual Analysis save is invalid for the simulation. |
| Read a pinned snapshot, insert rows, and refresh. | History retains descending commit order on timestamp ties. Held snapshots retain seven predictions and four alerts, and the fresh reads see nine predictions and six alerts. Each Threat Analysis bin, category and endpoint filter reproduces its alert count. The unknown selector returns only the two alerts with null endpoints. The fresh Overview returns the first five of six alerts. |
| Restart against the same SQLite file without model artifacts or mocks. | New inference returns `503 MODEL_UNAVAILABLE`. Pinned history, alerts, and the completed simulation remain readable. Conflicting History filters exclude the related requests, and following alert IDs still returns the exact saved request IDs, text and captured prediction metadata. Missing primary records return `404`. A readable request with unavailable text or an alert with an unavailable linked request preserves its primary metadata. |
| Verify the HTTP boundary and partial reads. | Host precedes the supplied Origin check on History. History checks media type before URL parameters and checks URL parameters before JSON decoding. GET reads accept a different supplied Origin. Successes and failures carry `Cache-Control: no-store`. Error bodies and diagnostics omit submitted canary values and private exception details. Overview preserves activity and readiness when its recent alert read fails. |

The existing [Live Stream tests](../backend/tests/test_live_stream_api.py) cover commits interleaved across modes and runs. The [saved detail tests](../backend/tests/test_saved_detail_api.py) cover Alert Detail with an unavailable related request. The [Overview tests](../backend/tests/test_overview_api.py) cover zero activity, filtered-empty scopes, and independent readiness and benchmark states.

## I2 integration examples

### Refresh and pinned paging

1. Post the `history-first-page` body to `/api/v1/requests/query` with `Content-Type: application/json`. The example uses `provider: "all"` and `page_size: 2`. The response returns page 1 and cutoff 7.
2. For Next, keep the same filters and sort and submit `history-pinned-page` with `page: 2` and `as_of_commit_seq: 7`. Use the effective provider from the result when the initial request omitted it. The page still belongs to the seven-row snapshot after new rows commit.
3. For Refresh, post `history-refresh`, omitting the cutoff and page to request a fresh page 1. It returns cutoff 9 and the new count. Apply the same pattern for Alerts using query parameters.

### Pause, count and resume

1. Bootstrap using `live-bootstrap`. Keep the returned `run_id` and `next_commit_seq` for the visible stream.
2. While display is paused, poll `/api/v1/traffic/live` with the saved run ID, `after_commit_seq=3` and `count_only=true` as in `live-paused`. Keep the visible rows and cursor fixed while updating the waiting count. The backend simulation continues to dispatch.
3. On resume, remove `count_only` and reuse the cursor as in `live-catch-up`. With `limit=1`, the first batch delivers commit 4 and reports `has_more: true`. Request the next batch with `after_commit_seq=4` to deliver commit 5. Advance the cursor after applying each batch, and keep one cursor per run. Verify that resuming preserves keyboard focus.

### Threat chart and endpoint drill-down

Open `threats-drill-down` and select its first time bin. Passing that bin's `alert_filter` directly as query parameters to `GET /api/v1/alerts` returns a pinned matching count of 2. A known endpoint row provides a representative alert ID and `include_unknown_endpoint=false`. For Endpoint unknown, use the returned `unknown_endpoint_filter` as in `alerts-unknown`. Preserve the returned time bounds, provider and cutoff for paging. The dashboard displays endpoint text as plain text and places the opaque selector in the query.

### Alert Detail to its exact Request Detail

Open `alert-detail-simulation` using the saved alert ID. Follow its `summary.request_id` to `GET /api/v1/requests/request-simulation-late` as in `request-detail-simulation`. The fixture's `mode=simulation` and `verdict=normal` History selection excludes that malicious prediction. The detail link depends only on the saved ID. Render any available request evidence as plain text and keep the metadata visible when evidence is unavailable.

## Integration and release gates

- **I2** verifies the Next.js loopback proxy and dashboard origin behavior, upstream transport failures, snapshot refresh and paging, pause/count/resume with focus preserved, and keyboard and screen-reader access to tables, filters, status changes, drill-downs and detail links. Manual Analysis example delivery is a [separate open decision](API.md#d6-manual-example-delivery). [Phase I2](IMPLEMENTATION_GUIDE.md#phase-i2-nextjs-loopback-proxy--frontend-service-adapter-replacement)
- **B7** supplies verified held-out benchmark scores, the evidence index and local evidence downloads. B6 Overview already exposes selected model and matching-evidence readiness independently of observed traffic. [Phase B7](IMPLEMENTATION_GUIDE.md#phase-b7-benchmark-evidence-api--confined-local-file-downloads)
- **I3** rehearses all three analysis modes and all five pages offline on the demo laptop after I1 verifies trained parity and the I2 and B7 gates pass. [Phase I3](IMPLEMENTATION_GUIDE.md#phase-i3-offline-uj-1-demo-rehearsal--release-packaging) · [TRD release verification](TRD.md#verification-and-release)

## Requirements traceability

| Requirement | Backend evidence and remaining gate |
| --- | --- |
| [AC-17](IMPLEMENTATION_GUIDE.md#7-traceability--acceptance-checklist) | All three modes produce persisted predictions and exact malicious alert links. History search and saved-record details are independently readable. I2 checks the UI navigation. |
| [AC-18](IMPLEMENTATION_GUIDE.md#7-traceability--acceptance-checklist) | B6 publishes the read contracts for Overview, Live Traffic & Request History and Threat Analysis. B7 and I2 cover the remaining backend and dashboard work for all five pages. I3 rehearses them together. |
| [TR-STORE-03](TRD.md#analysis-and-persistence) | Mixed sources, tied event times, late commits, pinned reads under inserts, and exact opaque-ID detail lookups despite opposing filters. |
| [TR-UI-02](TRD.md#dashboard-and-accessibility) | Overview provides scoped observed counts and denominators, matching drill-downs, a five-alert cap, and independent saved data, readiness and benchmark availability. |
| [TR-UI-03](TRD.md#dashboard-and-accessibility) | History returns filtered, stable pages and saved request metadata. Live Stream reports waiting rows and pages in commit order independently of display ordering. |
| [TR-UI-04](TRD.md#dashboard-and-accessibility) | Threat totals, bins, categories and endpoint counts reproduce through Alerts. Alert Detail links to the exact Request Detail even when History excludes it. |
