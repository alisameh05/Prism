# B5 backend handoff

FastAPI validates and stages a local CSV, admits an explicit Bulk Start, and exposes durable, paginated outcomes and labeled-subset evaluation. The [B5 API contract](API.md#csv-validation-and-bulk-results) publishes the wire bodies and errors. The [decision register](API.md#decision-register) closes the B5 backend portions of D1, D3, D5, D8 and D10. The persistence and recovery guarantees build on the [B4 backend handoff](PHASE_B4_HANDOFF.md#downstream-contracts). [Phase B5 guide](IMPLEMENTATION_GUIDE.md#phase-b5-csv-validation-bulk-analysis-coordinator--labeled-subset-evaluation) · [Phase B5 spec](https://github.com/alisameh05/Prism/issues/77) · [Handoff ticket](https://github.com/alisameh05/Prism/issues/85)

## Reproduce the backend acceptance

From the repository root with the [backend test environment](../backend/README.md#local-setup-and-startup) active, run:

```powershell
python -m unittest backend.tests.test_bulk_validation_api backend.tests.test_bulk_runs_api -v
python -m unittest discover -s backend/tests -v
python -m unittest discover -s core/tests -v
git diff --check
```

On 2026-12-02, the handoff passed 47 B5 API tests, the full 170-test backend suite, all 7 core tests and `git diff --check`. Pyright reported zero errors in the changed Python tests. These checks exercised the B5 runtime from `e9b1e2ac86d2a2e2a8fad3ea0b8a889d07f7f43d` using Python 3.13.13 and SQLite 3.50.4 on Windows. The full backend run used normal Windows permissions for the existing junction-containment test.

The tests drive the public FastAPI routes through TestClient with lifespan, a temporary file-backed SQLite database and inert synthetic CSV inputs. They use a small synthetic trained bundle or explicitly enabled development mocks. Controlled inference and storage failures make concurrency and recovery reproducible. SQLite inspection checks transaction boundaries, persistence and exact alert linkage while the B6 read routes are pending. The published Draft 2020-12 schemas and JSON examples are checked against real route responses. Example comparisons substitute generated IDs, timestamps and inference durations while checking the fields, nulls and values.

| Acceptance sequence | Evidence |
| --- | --- |
| Upload valid raw and multipart CSV, then exercise the import boundaries. | `200` stages raw and multipart inputs, preserving logical record order and multiline text. Exact and one-over byte, multipart envelope, record-count and decoded UTF-8 row limits are exercised, including missing or inaccurate `Content-Length`. Malformed formats, empty input, missing headers and unusable files yield the published safe errors. Validation creates no run or saved analysis. [Validation tests](../backend/tests/test_bulk_validation_api.py) |
| Admit, disconnect and recover. | `201` commits the first Start. Simulated lost replies recover the original run via the key. An identical Start returns `200`, even after stage cleanup and a readiness change. Same-key races create one run, and different keys cannot both claim the same stage. Stale stages, mismatched identities and cross-kind keys return the documented errors. [Run tests](../backend/tests/test_bulk_runs_api.py) |
| Read mixed, fully labeled and unlabeled outcomes. | The mixed five-record run has one validation rejection, four submitted, three predicted, one inference failure, two saved and one confirmed failed save. The available unsaved prediction contributes to the observed denominator of 3 and to evaluation coverage 2/3, accuracy 0.5 and macro F1 1/3. Changing a reference label changes scoring while the prediction stays equivalent. Unlabeled runs retain observed counts and return null scores. Every item page preserves the whole-run metrics. [Run tests](../backend/tests/test_bulk_runs_api.py) |
| Check exact evidence and restart recovery. | Each saved malicious prediction has precisely one alert linked to that request and run. The rollback case publishes no saved IDs or orphaned alert. Unverified storage stops dispatch and unreadable required snapshots return `500 STORAGE_FAILED`. At restart, the run becomes `interrupted`, confirmed results survive and unsettled items remain pending without redispatch. Status, key recovery and replay all expose the available-only results. A newly staged explicit Start can run. [Run tests](../backend/tests/test_bulk_runs_api.py) |
| Check transport and concurrent work. | Host precedes mutation Origin and input handling. Versioned successes and failures carry `Cache-Control: no-store`. Diagnostics from malformed input and storage faults omit submitted values and exception details. While one bulk row is held in inference, run status, readiness and simulation Pause complete, and a second admitted bulk run stays queued. [API boundary tests](../backend/tests/test_api_boundary.py) · [Run tests](../backend/tests/test_bulk_runs_api.py) |

## Integration and release gates

With the backend environment active and the web dependencies installed, run `pnpm test` from `web`. The [dashboard-origin CSV test](../web/tests/bulk-validation.test.mjs) starts Next.js and the FastAPI application on disposable loopback ports with a temporary database. It checks raw and multipart uploads at the exact limits and the first byte over. Set `PRISM_TEST_PYTHON` to the backend interpreter if `python` on `PATH` uses a different environment.

- I2 wires the dashboard upload and Start, keeps the original key for recovery, and uses saved IDs for evidence links. Verify raw and multipart upload through the dashboard origin, including the supported limit and first over-limit request, and align proxy and backend limits so a valid multipart envelope reaches FastAPI and oversized input gets usable feedback. Verify reload and lost-response recovery, pagination, incomplete results and rendering of null evaluation as N/A. [Phase I2](IMPLEMENTATION_GUIDE.md#phase-i2-nextjs-loopback-proxy--frontend-service-adapter-replacement)
- Before release, on the actual demo laptop with the installed bundle and model revisions, record upload and validation latency and resource use near the CSV, multipart, record and decoded-request limits. Record bulk duration and status/control responsiveness under load. Carry the dashboard-origin and limit results into the release verification record. [TRD verification and release](TRD.md#verification-and-release)
- B6 owns read APIs for saved records and alerts. B7 owns benchmark evidence and downloads. Track A owns model training and export, and I1 owns trained parity. I3 owns the full offline rehearsal. [Implementation guide](IMPLEMENTATION_GUIDE.md)

## Requirements traceability

| Requirements | B5 backend evidence |
| --- | --- |
| [AC-16](IMPLEMENTATION_GUIDE.md#7-traceability--acceptance-checklist), [FR-4](PRD.md#features-and-requirements), [TR-RUN-03–04](TRD.md#analysis-and-persistence) | Raw and multipart CSV validation, record-level rejections, shared inference over usable rows, stable pages, observed counts and labeled-subset evaluation. AC-16 also requires the I2 dashboard checks above. |
| [TR-RUN-05](TRD.md#analysis-and-persistence) | Durable Start identity, safe lost-reply recovery, read-only replay, interruption reconciliation and confirmed partial results. |
| [TR-STORE-01–02](TRD.md#analysis-and-persistence) | Durable provenance and stored reference labels, atomic item/request/alert linkage, verified rollback without saved IDs, and restart retention. |
