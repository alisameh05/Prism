# B4 backend handoff

B4 publishes simulation admission, reconnect, control, and durable outcome behavior for B5, B6, and I2. The backend builds on [B2.5 sample-pack readiness](https://github.com/alisameh05/Prism/pull/47) and the [merged B3 prediction and recovery baseline](https://github.com/alisameh05/Prism/pull/59). The [API decision register](API.md#decision-register) publishes the B4 portions of D1, D2, D6, D8, and D10. [B4 specification](https://github.com/alisameh05/Prism/issues/60) · [Handoff ticket](https://github.com/alisameh05/Prism/issues/68)

## Downstream contracts

| Consumer | B4 handoff | Work owned by the consumer |
| --- | --- | --- |
| B5 | Start admission atomically links the replay key to the run before dispatch. Recovery reads return the committed run without enqueueing work. A confirmed item commit includes the prediction, exact alert when applicable, stable item outcome, and counters. A verified rollback has no saved IDs. Unconfirmed work stops scheduling and preserves confirmed progress. | Define CSV validation, staging, limits, bulk replay and results, and reference-label evaluation. |
| B6 | Stable run IDs and run/item/request/alert associations support scoping. `requests.commit_cursor` provides monotonic commit order across modes. Each saved malicious prediction has one alert linked to the exact request and run. Normal predictions have no alert. Stored reference labels remain separate from predictions. | Implement Live Stream catch-up, traffic and history queries, request/alert detail, and Overview and Threat Analysis aggregates. |
| I2 | Use readiness for the nonterminal run, `GET /api/v1/runs/simulation/current` for general reconnect, and the original operation key for a lost Start. Use the run ID to read after a lost control reply. Show the persisted effective rate and transitional states. Simulation pause prevents new claims. Live Stream display pause freezes the view while the run continues. | Wire the Next.js proxy, browser key retention, visual controls, display pause, and run links. Verify all B4 requests through the dashboard origin. |

Model-training phases own production bundle and held-out pack export. Install the pack as `PRISM_SAMPLES_DIR/sample-pack.json` using the [B2.5 digest and provenance contract](API.md#d2-sample-pack-readiness-b25). B7 and the training workstream own benchmark delivery, I1 owns final trained parity, and I3 owns the full offline rehearsal.

## Backend regression

From the repository root with the [backend environment](../backend/README.md#local-setup-and-startup) active:

```powershell
python -m unittest discover -s backend/tests -v
python -m unittest discover -s core/tests -v
```

The B4 handoff passed all 123 backend tests and 7 core tests. The backend run used normal Windows filesystem permissions for the existing junction-containment case. The B4 JSON Schema definitions and examples were validated against live Start, current-run, run-ID, control, readiness, recovery, and error responses. The status checks covered Host, mutation Origin, JSON, schema, and Start conflict precedence.

- [Simulation tests](../backend/tests/test_simulation_api.py) drive the public API through FastAPI TestClient with lifespan, temporary file-backed SQLite, and small synthetic bundle and pack fixtures. They cover readiness, lost Start, concurrent admission, current-run reconnect, lifecycle races, effective rate changes, failure handling, and restart. Controlled inference and adjustable scheduler time verify dispatch behavior independent of real-time throughput tolerances.
- The simulation tests also inspect SQLite for commit order, exact alert linkage, reference-label separation, rollback, and preservation of committed outcomes across restart. These guarantees support downstream reads.
- The backend suite includes [schema upgrade and startup reconciliation](../backend/tests/test_storage.py), [Manual Analysis and tracked recovery](../backend/tests/test_manual_predictions.py), [API guards](../backend/tests/test_api_boundary.py), and [artifact and readiness validation](../backend/tests/test_bundle_and_readiness.py). Keep backend results and the [error table](API.md#errors-and-readiness) with the tested revision.

## Demo laptop and dashboard-origin evidence

On 2026-12-02, the backend timing check ran on a Lenovo LOQ 15IRH8 with an Intel Core i7-13620H, Windows 11 build 26300, Python 3.13.7, and SQLite 3.50.4. A single Uvicorn worker served direct loopback requests. The check used a synthetic Logistic Regression artifact that exercises the trained inference path and a temporary SQLite database. Each pacing run saved 12 inert samples. Each control run issued Pause, Set speed, Resume, and Stop. The observed rate divides newly observed saves by the elapsed time from the first saved-count observation to completion. Read latencies cover run status polling plus current-run and readiness probes.

```powershell
python -m backend.tests.measure_simulation
```

| Effective setting (req/s) | Observed saves/s | Read count | Read median / max (ms) | Control median / max (ms) |
| ---: | ---: | ---: | ---: | ---: |
| 0.5 | 0.471 | 528 | 15.9 / 1180.5 | 42.1 / 63.8 |
| 2.0 | 1.699 | 129 | 23.3 / 315.9 | 70.4 / 170.2 |
| 10.0 | 4.111 | 48 | 42.3 / 200.4 | 52.5 / 101.0 |

All pacing runs completed and all 12 controls succeeded. At the 10.0 req/s setting, observed throughput was 4.111 saves/s. The slowest read took 1.18 seconds. The effective rate bounds dispatch scheduling. Actual throughput depends on inference, persistence, and system load.

Before enabling the integrated demo, attach the following evidence to the [release verification record](TRD.md#verification-and-release):

- [ ] Confirm the presenting machine and installed bundle, model revisions, and sample-pack ID. Repeat the 0.5, 2.0, and 10.0 req/s checks with the installed artifacts. Record observed throughput, read and control latency, counts, and test conditions.
- [ ] In I2, run Start, current/readiness, run status, controls, and start-key recovery through the browser-facing Next.js origin. Record the HTTP outcomes and verify lost-response recovery, browser reload, pause versus display pause, effective-rate display, and run links.
- [ ] In I3, reference the parity and benchmark evidence and complete the separate full offline rehearsal.

## Requirements traceability

| Requirements | Backend evidence |
| --- | --- |
| AC-15 backend portion, FR-4, TR-RUN-02, TR-RUN-05, AD-2, AD-3, AD-7 | Sample-pack validation against the installed held-out split, shared inference, replay and reconnect, run ownership, lifecycle and rate controls, and restart reconciliation. |
| AC-17 simulation persistence portion, FR-5, TR-STORE-01–02, AD-5 | Run provenance, monotonic request commit order, atomic item/request/alert linkage, rollback, and preservation of saved counts and IDs across interruption. |

[Acceptance checklist](IMPLEMENTATION_GUIDE.md#7-traceability--acceptance-checklist) · [Product requirements](PRD.md#features-and-requirements) · [Technical requirements](TRD.md#analysis-and-persistence) · [Architecture decisions](ARCHITECTURE.md#invariants--rules)
