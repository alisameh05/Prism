---
name: Prism
type: architecture-spine
purpose: build-substrate
altitude: initiative
paradigm: Layered modular monolith with offline model training
scope: Local dashboard, detection backend, training handoff, and demo operations
status: final
created: "2026-11-27"
updated: "2026-11-27"
binds: [FR-1, FR-2, FR-3, FR-4, FR-5, FR-6, FR-7]
sources:
  - PRD.md
  - API.md
  - EXPERIENCE.md
  - DESIGN.md
  - ../Prism_Project_Requirements.pdf
---

# Prism Architecture

## Design Paradigm

Use a **layered modular monolith** for the local backend. One FastAPI process owns application state, run execution, and persistence. Next.js serves the dashboard and forwards versioned API traffic over loopback. The offline training workstream shares framework-independent inference code and hands off verified artifacts. See the [PRD](PRD.md) for scope, [API.md](API.md) for contracts, [EXPERIENCE.md](EXPERIENCE.md) for screen behavior, and [DESIGN.md](DESIGN.md) for visual rules.

```mermaid
flowchart LR
    subgraph Laptop[Demo laptop]
        Browser[Browser] -->|One loopback origin| Web[Next.js dashboard]
        Web -->|Forward versioned API| HTTP[FastAPI adapter]
        HTTP --> App[Application services and run coordinator]
        App --> Core[Shared preprocessing and inference core]
        App --> Store[Persistence adapter]
        Store --> DB[(Local SQLite)]
        App -->|Read and verify| Bundle[Installed model bundle and demo evidence]
    end
    Train[Offline dataset preparation and training] -->|Import| Core
    Train -->|Export at setup| Bundle
```

The shared core has no dependencies on the HTTP adapter, dashboard, database, or training scripts. Model implementations share feature and class contracts and remain independent classifiers. API adapters translate input and output. Application services own orchestration and invoke persistence through the backend’s data access boundary.

## Invariants & Rules

### AD-1 — Single local browser origin [ADOPTED]

- **Binds:** Dashboard, API adapter, and demo setup. FR-4, FR-6, FR-7.
- **Prevents:** Competing browser-facing API boundaries and runtime dependencies on external services.
- **Rule:** Bind both servers to loopback. The browser opens Next.js and uses relative `/api/v1/` URLs. Next.js forwards only the application API to a fixed local FastAPI upstream. Each server validates its configured host, and the browser-facing adapter rejects mutation requests from other origins. Preserve upstream status codes and bodies and identify an unreachable upstream as a transport failure. FastAPI owns API validation and response semantics. Treat request content and endpoints as inert data. Render evidence as text and keep it out of URLs and operational logs. Cache static assets locally and serve private records and mutable API responses without caching.

### AD-2 — Shared inference core and an offline training boundary [ADOPTED]

- **Binds:** Dataset workstream, model implementations, and runtime inference. FR-1, FR-2, FR-4.
- **Prevents:** Training-serving drift, mode-specific classifiers, and runtime imports of training jobs.
- **Rule:** Maintain one shared Python/NumPy feature extractor and transformer for all three classifiers, with one independent, from-scratch prediction implementation per classifier. Training fits parameters and preprocessing on the training partition. Both workstreams call the same feature and prediction functions. Runtime loads the installed fitted state and class order without running dataset preparation or fitting. Manual, simulation, and bulk call one inference service using its shared identifiers and results. CSV reference labels enter evaluation after inference. A configured mock can implement the same interface with explicit mock provenance.

### AD-3 — Frozen data splits and comparable evidence [ADOPTED]

- **Binds:** Dataset preparation, model selection, simulation fixtures, and Benchmark. FR-1–FR-4, SM-1, SM-2.
- **Prevents:** Leakage across splits and comparisons drawn from different test cohorts.
- **Rule:** Use the pinned WAMM artifact and verified labels from the PRD. Clean and group duplicate and near-duplicate requests before the approximately 70/15/15 split. Keep groups intact and verify class coverage. Freeze validation and test membership before selection. Apply the PRD’s measured pilot and common-subset budget to training. Choose configurations using validation macro F1 and record its supporting measurements. Evaluate the frozen models on the same held-out test set. Export split IDs, class counts, seed, feature schema, model revisions, measurement conditions, and the reproducible math, optimizer, and regularization evidence required by the PRD. Derive the bundled legitimate and malicious simulation samples from reserved test data and record their split of origin.

### AD-4 — Versioned bundle and independent readiness [ADOPTED]

- **Binds:** Training exporter, runtime loader, and model discovery. FR-2, FR-4, FR-7.
- **Prevents:** Loading inconsistent model parameters, untraceable revisions, and false readiness.
- **Rule:** Hand off [bundle v1](API.md#model-bundle-v1) as an installed, immutable artifact. Validate schema versions, digests, shapes, class order, and revision metadata before marking a model ready. Load numeric archives with `allow_pickle=False`. A bad model component disables that model. A bad shared artifact disables its dependents. Keep model discovery and independent read views available. Deliberate mock configuration is required for mocks. Identify every prediction, run, and evidence view by its actual trained or mock provenance. A matching benchmark is required for demo readiness even when inference is available separately.

### AD-5 — Backend-owned records and atomic alert linkage

- **Binds:** All analysis modes, saved history, Threat Analysis, and Overview. FR-4–FR-6.
- **Prevents:** Orphaned alerts, duplicate records on retry, and disagreement about what was saved.
- **Rule:** FastAPI is the only writer of application records. Store the submitted request and its successful prediction as one logical record with an opaque ID. Capture the input mode, model ID and immutable revision, provider, class, classification, score, inference duration, analyzed timestamp, and run association where applicable. A saved malicious prediction and exactly one linked informational alert commit in the same SQLite transaction. A legitimate prediction has no alert. Enable foreign-key enforcement on every database connection. Enforce uniqueness for the operation or run-item identity and for each alert’s request reference. Commit the saved receipt or successful run-item outcome with the records. Keep transactions short and perform classification outside the write transaction. Publish saved links and counts after commit. Read details by stored ID, independent of model selection and filters. [SQLite foreign-key enforcement](https://sqlite.org/foreignkeys.html#fk_enable)

### AD-6 — Extend prediction v1 with a recoverable save receipt [ADOPTED]

- **Binds:** Manual Analysis, API v1, history, and interrupted submissions. FR-4, FR-5.
- **Prevents:** A successful inference being shown as a successful save, and duplicate history after a lost response.
- **Rule:** Extend `POST /api/v1/predictions` additively. Preserve existing required inputs, prediction fields, and inference error semantics. A successful inference carries explicit persistence status and supplies request and alert IDs only after the linked transaction commits. For dashboard submissions, the client generates and retains an operation key across reload. FastAPI reserves the key against the submitted input and model selection before dispatch. It checks replays before current model readiness. A committed replay returns the original result and IDs. A reused key with different input is rejected. Validate the client’s expected model revision and provider for newly admitted dashboard work and report a mismatch explicitly. Reconcile a lost response using the same key. Authorize a retry only after confirming that the original attempt is neither active nor committed. A deliberate new analysis uses a new key. Keep receipt, conflict, and lookup shapes in `API.md`.

### AD-7 — Runs have a server-owned lifecycle [ADOPTED]

- **Binds:** Simulation and bulk execution, history, and stream display. FR-4–FR-6.
- **Prevents:** Browser navigation controlling execution, duplicate jobs after reconnect, and hidden model switching during a run.
- **Rule:** FastAPI persists a run ID before processing and fixes its input source, model revision, provider, and bundle identity. Apply AD-6 replay protection to starts and let the client recover the run ID by its start key. Maintain at most one nonterminal simulation and apply control changes to its current state. Reject controls for terminal runs. Pause and stop prevent new scheduling and settle the in-flight item. Speed changes affect future scheduling. Traffic display pause only changes presentation. Use stable item identities and store validation summaries and item outcomes where storage is available. Track inference outcome, saved linkage, and reference eligibility separately. Keep controls and read queries responsive during bounded background work. Browser reload or reconnect reads the existing run. At FastAPI startup, reconcile nonterminal runs and submissions as interrupted before accepting new work. Serve committed results and identify incomplete progress. Starting another run requires operator action.

### AD-8 — Keep observed activity, label-based evaluation, and evidence distinct [ADOPTED]

- **Binds:** Overview, History, Threat Analysis, Bulk Analysis, and Model Benchmark. FR-3, FR-5, FR-6.
- **Prevents:** Live predictions being treated as ground truth and benchmarks being attributed to the wrong model revision.
- **Rule:** Read observed counts from confirmed local records and preserve the active time, model-source, and run scope. Evaluate bulk predictions on available successful inference results with valid mapped reference labels and report coverage separately. If recovered results are incomplete, state which outcomes are included. Read the validation recommendation, held-out test metrics, and experiment outputs from installed evidence with their own split and protocol metadata. Verify model revisions and bundle, feature, and label identities before presenting measures as current. Suppress the current recommendation when comparable matching validation evidence is unavailable. Resolve downloads through explicit entries in the installed evidence index, with paths confined to its root.

### AD-9 — Reproduce the demonstration without a network [ADOPTED]

- **Binds:** Setup, release demonstration, operations, and both workstreams. FR-7, SM-3.
- **Prevents:** Runtime dependence on training, registries, CDNs, or a development mock server.
- **Rule:** Prepare dependencies, builds, fonts, assets, sample data, and the trained bundle before the demonstration. The runtime opens configured local resources only. Disable optional runtime telemetry. Keep development fixtures and disposable data separate from the demo’s database and installed evidence. Prepare the schema before writes and retain the database across reruns and restarts. Report service, storage, sample, model, and evidence readiness separately. The release check requires all three trained models, passing parity fixtures, matching benchmark evidence, and completion of the offline demo journey on the demo build, including CSV upload at the agreed limit, receipt recovery, and evidence downloads.

## Consistency Conventions

| Concern | Contract |
| --- | --- |
| Identity and provenance | Model IDs and class order come from `API.md` and the bundle label map. Use opaque request, alert, operation, and run IDs. Derive classification from class ID. Keep the inference provider separate from the input mode. Preserve historical names and revisions with stored results. |
| Time and results | Record analyzed timestamps in UTC. Use a consistent display zone and explicit timestamp semantics. Sort ties by a stable ID. Inference duration is preprocessing plus prediction in milliseconds. Record confidence as the model’s estimate in `[0, 1]`. |
| Errors and diagnostics | Keep the API error envelope. Distinguish invalid input, artifact unavailability, failed inference, failed storage, and absent saved records. Report operation IDs, statuses, and counters as needed without logging supplied request text, CSV content, or absolute local file paths. |
| Read models | Backend queries own filter semantics, pagination, and aggregates. Overview and Threat Analysis data within a view use the same scope as their drill-downs. If live reads use a cursor, advance it in commit order independently of the displayed analysis timestamps. The dashboard reads save status explicitly. |

## Implementation Seed

| Boundary | Initial technology and responsibility |
| --- | --- |
| Dashboard | Next.js App Router on Node.js with TypeScript. Use the course-selected Tailwind CSS, shadcn/ui, and Recharts for the five views. A self-hosted Node.js build serves route links and the local API forwarding boundary. [Next.js installation](https://nextjs.org/docs/app/getting-started/installation) · [Self-hosting](https://nextjs.org/docs/app/getting-started/deploying) · [Rewrites](https://nextjs.org/docs/app/api-reference/config/next-config-js/rewrites) · [Chart integration](https://ui.shadcn.com/docs/components/base/chart) |
| Local backend and storage | Python, FastAPI, Pydantic, Uvicorn, and SQLite. Use one API worker to own job execution and SQLite-backed state. [FastAPI documentation](https://fastapi.tiangolo.com/) · [Uvicorn settings](https://uvicorn.dev/settings/) · [SQLite transactions](https://sqlite.org/lang_transaction.html) |
| Training and inference | Python/NumPy shared core. Offline Python modules own preparation, training, evaluation and export. Every phase M1–M7 includes a Jupyter notebook that calls those modules to demonstrate and verify its outputs. [NumPy loading](https://numpy.org/doc/stable/reference/generated/numpy.load.html) |

Pin tested dependency versions in implementation manifests and lockfiles. Record the runtime versions and hardware used for the benchmark and rehearsal. Treat generated UI source as part of the dashboard and prepare all runtime assets locally.

## Capability Map and Verification

| Requirement | Owning boundary | Check |
| --- | --- | --- |
| FR-1, FR-2 | Offline trainer and shared inference core. AD-2–AD-4. | Verify pinned input, class and split coverage, and all three model implementations. Run the [API parity fixtures](API.md#integration-acceptance) for shared features, confidence tolerance, class IDs, classification, and revisions. |
| FR-3, SM-1, SM-2 | Exporter, installed evidence, and Benchmark. AD-3, AD-4, AD-8. | Match evidence to bundle revisions and verify split labels, comparable metrics, and runnable experiment references. |
| FR-4 | Application service and run coordinator. AD-2, AD-5–AD-7. | Exercise all three modes. Check pause vs. display pause, labels excluded from inference, replay recovery, and database-backed interrupted states. |
| FR-5 | Persistence and read queries. AD-5–AD-8. | Force a save failure and a lost response. Check zero partial writes, a single saved record per replayed operation, and exact alert-to-request navigation. |
| FR-6 | Dashboard and API read views. AD-1, AD-5–AD-8. | Verify the five page outcomes and detail links against the [screen contracts](EXPERIENCE.md#screen-specifications). |
| FR-7, SM-3 | Local demo setup. AD-1, AD-4, AD-9. | With external networking disabled, rehearse [UJ-1](EXPERIENCE.md#uj-1-student-demonstrates-prism). Also check that a missing model or shared preprocessor produces the documented readiness states. |

## Deferred

| Decision | Owner and when to settle it |
| --- | --- |
| Additive API schemas | The application workstream publishes the save receipt and recovery lookup, run controls and status, history and alert queries, and evidence access in `API.md` before frontend and backend integrations are built independently. |
| CSV and sample contract | Agree on exact CSV names and label mapping, validation reporting, simulation pack format, and initial file, row, speed, and concurrency limits before enabling import and simulation. Use the [UX proposal](EXPERIENCE.md#ux-decisions-and-integration-handoff) and measure limits on the laptop. |
| Implementation and operations details | Choose schema migration tooling, query indexes and polling cadence with the first runtime implementation. Record local paths, startup and shutdown commands, and database backup and reset steps in the demo setup guide before rehearsal. |
| Measured targets and optional scope | Establish performance targets from the baseline. Additional experiments and optional external integration follow PRD priorities and need a separate decision if they change the local runtime boundary. |
