# I2.12 Integrated five-page dashboard verification

[Prism #226](https://github.com/alisameh05/Prism/issues/226) · [Phase I2 spec](https://github.com/alisameh05/Prism/issues/214) · [I1 WAMM qualification](PHASE_I1_QUALIFICATION.md) · [Trained dashboard integration test](../web/tests/i2-trained-dashboard.test.mjs)

On December 7–8, 2026, integrated verification exercised the Next.js dashboard (`127.0.0.1:3000`) connected to the production FastAPI backend (`127.0.0.1:8000`) and isolated disposable SQLite storage against the I1-qualified WAMM installation (`ML/runs/m7-200-wamm-install`, generation `0bdaf7ea9248d34dab1f984f4901aa56a1332d7616ea7e281683a101798de393`, bundle `prism-wamm-v1`, `PRISM_ALLOW_MOCKS=false`).

## Verified trained revisions and inputs

| Artifact / Input | Verified identity |
| --- | --- |
| I1 generation & bundle | `0bdaf7ea9248d34dab1f984f4901aa56a1332d7616ea7e281683a101798de393` · `prism-wamm-v1` |
| Dataset revision & held-out split | `2783eab560c4355f5976a57fc2e97a2e6c5c79a1` · `4aaaae1aa97d20fb3d38e2fff00326725b8a3fd790bd29887d421c6dffb00e99` (`n = 105,700`) |
| Logistic Regression (`logistic_regression`) | `source: "trained"` · `sha256:9a1ccf5277b52511106e76bf66ae0485e04f08cffc60219b06266f0498197532` |
| Decision Tree (`decision_tree`) | `source: "trained"` · `sha256:9728e8bf5964f2c7ef30596e6264107940803bad07961f9ae9968688ae63801c` |
| Artificial Neural Network (`ann`) | `source: "trained"` · `sha256:e634603bc62b8de163b5fd49106b8b629df599a48cc6406a1a76fb5b6e32c3a8` |
| I1 parity fixtures (`parity_fixtures.json`) | `get-status` and `post-note` (`sha256:93899cb2020fdce7db13eb543700c79cec6eb350ee4c4ae6a4ece671ee03e91c`) |
| Held-out simulation sample pack (`sample-pack.json`) | 9 held-out samples |
| Bulk CSV input (`demo_bulk.csv`) | 92,728 bytes · 9 labeled data records (multiline quoted HTTP requests) |

## Trained-installation verification results

### 1. Live production browser verification (`next start` + `python -m backend`)

| Area | Procedure | Observed outcome |
| --- | --- | --- |
| Overview & readiness (`/`) | Loaded initial empty store, then reloaded after Manual, Simulation, and Bulk traffic | All 3 trained models ready with exact I1 revisions; sample pack, SQLite storage, and matching benchmark evidence ready. Populated KPIs (`55` analyzed, `2` legitimate, `53` malicious, `96.4%`, `5.3 ms` over `n = 55`), 5 recent alerts max, and Decision Tree / LR held-out snapshot (`m6-held-out-v1`, `n = 105,700`). |
| Manual Analysis (`/testing`) | Empty submit, **Load sample** + **Replace request text?** dialog (`Escape` cancel + confirm replace), then submitted across Logistic Regression, Decision Tree, and ANN | Empty submit focused `#manual-request` with inline error. All 3 models returned `Trained model` verdicts and saved receipts; **View saved request** opened `/traffic/requests/<id>` (with **Wrap lines** `aria-pressed` toggle) and **View alert** opened `/threats/alerts/<id>`. |
| Automatic Simulation & Live Stream (`/testing?mode=simulation`, `/traffic`) | Switched tab via `ArrowRight`; started runs at `2` req/s and `0.5` req/s; paused/resumed Live Stream display; adjusted rate to `4` req/s, paused, resumed, stopped; hard-killed FastAPI mid-run at `2 / 9` saved (`7819ba7a-5c1f-49cb-8b4f-ea8f1d0b5f2b`) and restarted against the same SQLite DB | Live Stream displayed `Trained` rows, froze display on **Pause display** (`2 new predictions waiting`), caught up on **Resume display** with focus retained on the toggle button. Post-restart reload discovered `Interrupted` (`2 / 9` saved, `0` failed, zero browser `POST` dispatches) with both committed records and alert link inspectable. |
| Bulk Analysis (`/testing?mode=bulk`) | Uploaded `demo_bulk.csv`, inspected validation summary, ran batch (`d91a4576-a580-4470-ba97-54917641de82`), followed row and batch links | Validation reported `9` data rows, `9` usable, `0` rejected, `9` eligible labels. Run completed (`9 / 9` saved), showing separate observed counts (`0` legitimate, `9` malicious) and labeled evaluation (`9 / 9`, accuracy `33.3%`, macro F1 `0.174`). Row links opened `/traffic/requests/<id>?fromRun=...` and `/threats/alerts/<id>`. |
| Request History & Threat Analysis (`/traffic`, `/threats`) | Searched `reqres.in`, filtered verdict, cleared filters; expanded chart data tables; drilled from Overview category -> Threat Analysis -> Alert Detail -> exact Request Detail -> Back round-trip | Search query updated results (`55 -> 6`) without entering `window.location.href`. Category/endpoint/timeline counts matched `Security alerts` (`53` total, `12` unknown endpoint, `16` SQL Injection). Alert Detail -> **View exact stored request** -> **Back to alert** -> **Back to Threat Analysis** preserved scope. |
| Model Benchmark (`/benchmark`) | Inspected recommendation, held-out comparison, computational table, switched **Focused classifier** to ANN, clicked **Download** on `m5-python` | Verified `prism-wamm-v1`, current matching evidence, validation recommendation `Decision Tree` (`0.695`), independent **Model details** selector (header stayed on Logistic Regression), and UI confirmation `Downloaded experiments.py (31,394 bytes)`. |
| Upstream failure & no fixture fallback | Stopped FastAPI (`8000`) mid-session and loaded all 5 pages via full navigation | All `/api/v1/*` proxy calls returned `502`, every page displayed explicit `Local service unavailable` / `Retry` states, and zero fixture values (`acme.test`, `mock-*-01`, fabricated scores) appeared. |
| Accessibility & narrow layout (`1440x900`, `375x812`) | Tested `Skip to main content` (`Tab` -> `Enter`), mobile navigation dialog + `Escape` focus return, chart `<details>` data tables, and `375x812` horizontal scroll across all 5 pages and both detail routes | Skip link moved focus to `#main-content`; mobile nav dialog closed on `Escape` and restored focus to trigger. After CSS fixes in `web/app/globals.css`, all pages and detail routes measured `maxPageScrollX = 0` at `375x812` with internal table scrolling. |

### 2. Replayable trained-installation integration suite (`web/tests/i2-trained-dashboard.test.mjs`)

Running `node --test --test-concurrency=1 --test-force-exit tests/i2-trained-dashboard.test.mjs` against `ML/runs/m7-200-wamm-install` verifies:
- `403 ORIGIN_FORBIDDEN` and valid same-origin mutations through Next.js.
- All 3 trained models and component readiness (`service`, `storage`, `sample_pack`, `benchmark_evidence`).
- `6 / 6` I1 parity predictions (`get-status`, `post-note` × 3 models) through `/api/v1/predictions` matching expected class, verdict, and confidence within `1e-6`, `GET /api/v1/operations/{operation_key}` recovery, idempotent `POST` replay, and `409 MODEL_REVISION_MISMATCH`.
- Simulation start, `GET /api/v1/operations/{operation_key}` (`kind: "simulation_start"`) and idempotent replay, Live Stream `count_only=true` waiting count, mid-run backend stop/restart to `interrupted`, and gap-free cursor catch-up.
- Exact `5 MiB` (`5,242,880` bytes) vs `5 MiB + 1` byte (`413`), exact `1,000` data records (`200`) vs `1,001` records (`413 PAYLOAD_TOO_LARGE`), `65,536` vs `65,537` UTF-8 byte per-request rejection (`request_too_large`), multipart `demo_bulk.csv` upload, quoted multiline + blank row rejection (`record_number: 3`) + unrecognized label coverage, labeled evaluation, unlabeled CSV `null` (`N/A`) evaluation, and `operation_key` Bulk Start recovery.
- Overview held-out summary for selected model, pinned Request History `as_of_commit_seq` across inserts, Threat Summary count parity, and Alert Detail -> Request Detail resolution excluded by opposing History filters.
- Byte-for-byte SHA-256 parity and `Cache-Control: no-store` for all 15 indexed evidence files downloaded through `/api/v1/evidence/files/{file_id}`, HTTP `200` on all 7 dashboard routes, and `502 BACKEND_UNREACHABLE` when FastAPI stops.

## Separate fixture & unit scenario results

These suites exercise synthetic bundles, controlled storage/inference fault injections, B7 scenarios, and development mocks independently of `ML/runs/m7-200-wamm-install`:

- **Core inference suite (`core/tests`)**: 7 passed, 0 failed.
- **Backend API & persistence suite (`backend/tests`)**: 277 tests run, 276 passed, 1 skipped (Windows junction permission check), covering B1–B7 contracts and boundary guards.
- **Dashboard unit & fixture-origin suite (`web/tests`)**: 39 existing fixture/B7/mock tests + 2 link regression tests (`testing-lab-links.test.mjs`), all passing (`tsc --noEmit` and `next build` clean).

## Fixes landed during I2.12 and notes for I3

1. **Dashboard detail links in Testing Lab**: Fixed `View saved request` and `View alert` in `web/components/prism/manual-analysis.tsx` and `web/components/prism/bulk-results.tsx` (they previously linked to raw `/api/v1/requests/...` and `/api/v1/alerts/...` JSON endpoints instead of `/traffic/requests/...` and `/threats/alerts/...`). Covered by `web/tests/testing-lab-links.test.mjs`.
2. **Narrow-layout overflow**: Fixed `375x812` horizontal page overflow on `/traffic` (`686px`), `/threats` (`520px`), and `/benchmark` (`41px`) in `web/app/globals.css` by scoping `.sr-only` table header spans inside `position: relative` scroll wrappers, adding `overflow-x: clip` on `.prism-workspace`, and adding `min-width: 0; overflow-wrap: anywhere` on long hash/provenance containers. Re-verified at `maxPageScrollX = 0` on all 5 pages and detail routes.
3. **Observed notes and remaining I3 handoff items**:
   - **Browser download sandbox note**: In the agent browser sandbox, `experiments.py` fetched cleanly through `/api/v1/evidence/files/m5-python` and updated the UI (`Downloaded experiments.py (31,394 bytes)`), while the sandbox blocked writing `text/plain` to its own download folder; all 15 attachments were byte-for-byte SHA-256 verified through Next.js by `i2-trained-dashboard.test.mjs`. I3 should verify a real user browser save-to-disk during the demo-laptop rehearsal.
   - **Sample pack pacing**: The qualified sample pack contains 9 samples (~4.5s total at `2` req/s); use `0.5` req/s (~18s) during interactive demo walkthroughs of Pause/Set speed/Live Stream Pause display.
   - **Display zoom & OS preference modes**: `prefers-reduced-motion` and `forced-colors` rules are verified in `globals.css`; interactive `200%` desktop zoom and OS high-contrast toggles were not separately exercised in the browser and remain for the I3 demo-laptop checklist alongside disabling external networking and documenting `README.md` run/reset steps.
   - **Test-runner precondition**: `web/tests/i2-trained-dashboard.test.mjs` skips automatically when `ML/runs/m7-200-wamm-install` is absent (for clean checkouts without gitignored `ML/runs/`), and runs full trained-installation assertions when `ML/runs/m7-200-wamm-install` or `PRISM_INSTALL_DIR` is present.

## Replay offline

From `web/` in the repository (with `.venv` active or `PRISM_TEST_PYTHON` set):

```powershell
$env:PRISM_TEST_PYTHON = (Resolve-Path '..\.venv\Scripts\python.exe').Path
$env:NEXT_TELEMETRY_DISABLED = '1'
pnpm exec tsc --noEmit
pnpm build
pnpm test
```

From the repository root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s core/tests -v
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
git diff --check
```
