# Phase B7 backend handoff

The M7 exporter can generate a complete installed Bundle v1 locally. The I2 adapter can exercise all three B7 reads with the same bundle and temporary SQLite storage. The [Benchmark Artifact v1 schema](schemas/benchmark-artifact-v1.schema.json) defines exporter fields and the manifest component reference. The [API v1 schema](schemas/api-v1.schema.json) defines the wire responses, error envelope, file ID and download headers. The [API reference](API.md#benchmark-and-evidence-access) describes revision matching, comparability, undefined scores and file availability.

## Reproduce the installed bundle

From the repository root, use the [local API environment](../backend/README.md#local-setup-and-startup) with test dependencies. These PowerShell commands create a fresh workspace and run the backend on its default loopback listener.

```powershell
$fixture = Join-Path ([System.IO.Path]::GetTempPath()) "prism-b7-$([guid]::NewGuid())"
$env:PRISM_BUNDLE_DIR = Join-Path $fixture 'bundle_v1'
$env:PRISM_DB_PATH = Join-Path $fixture 'prism.sqlite3'
$env:PRISM_SAMPLES_DIR = Join-Path $fixture 'samples'
$env:PRISM_ALLOW_MOCKS = 'false'
python -m backend.tests.b7_fixture "$env:PRISM_BUNDLE_DIR"
python -m backend
```

The generator writes the three loadable model archives, fitted preprocessor, label map, manifest, benchmark and two local attachments. The manifest digests apply to the exact installed bytes. The [published artifact example](examples/b7-benchmark-artifact-v1.json) shows the same benchmark fields with indentation for reading. The parameters are synthetic, and the fixture measures their predictions on separate fabricated validation and test cohorts. Timing and learning-curve values are synthetic constants. The requests are ordinary HTTP request lines with fabricated reference labels. This workspace has no simulation sample pack.

With that backend process running, use another terminal to issue the reads. Paths in `files[].url` are relative to the application origin.

```powershell
curl.exe -i http://127.0.0.1:8000/api/v1/benchmark
curl.exe -i "http://127.0.0.1:8000/api/v1/overview?selected_model_id=decision_tree"
curl.exe -i http://127.0.0.1:8000/api/v1/evidence/files/timings
```

Pass `--scenario <name>` to the generator with a fresh bundle directory for any scenario below. Restart the backend to take a new artifact and index snapshot. Availability of files in the loaded index is checked on each Benchmark or download read.

| Scenario | Checked behavior |
| --- | --- |
| `current` | Logistic Regression leads validation. Decision Tree leads the separate held-out comparison and its Overview selection shows the matching summary. Both the CSV attachment and the fallback media type are checked for exact bytes and headers. |
| `tied` | A separate Decision Tree revision ties Logistic Regression on the same validation cohort. Both highest scorers appear in stable model ID order. |
| `historical` | A stale Decision Tree revision with comparable held-out provenance yields a historical comparison and withholds the recommendation. Its Overview selection is unavailable. ANN's matching Overview selection remains available with bundle-wide evidence readiness unavailable. |
| `partial` | An absent Decision Tree confusion matrix makes the combined comparison unavailable while leaving its Overview summary and the validation recommendation available. The missing notes attachment is listed as unavailable and returns `404 EVIDENCE_FILE_UNAVAILABLE`. |
| `identity-only` | The B2.6 artifact verifies with ready evidence identity. Benchmark returns `200` and distinguishes missing measurements, records and attachments. Overview reports `BENCHMARK_SCORES_UNAVAILABLE`. |
| `unavailable` | A stale artifact digest returns `503 EVIDENCE_UNAVAILABLE` and its old attachment ID returns `404 EVIDENCE_FILE_UNAVAILABLE`. The Overview benchmark section is unavailable while saved activity, recent alerts and trained-model readiness remain readable. |

The [checked API examples](examples/b7-api-v1.json) contain full JSON responses, status codes and contract headers. Attachments use `body_base64` to preserve bytes including line endings. Overview's `read_at` is a representative UTC timestamp. Check all examples against actual FastAPI lifespan reads and temporary bundle/SQLite directories with:

```powershell
python -m unittest backend.tests.test_b7_handoff -v
python -m unittest discover -s backend/tests -v
python -m unittest discover -s core/tests -v
git diff --check
```

## Requirements and downstream gates

| Requirement | B7 backend contribution |
| --- | --- |
| [AD-4](ARCHITECTURE.md#ad-4--versioned-bundle-and-independent-readiness-adopted) | Verify evidence identity against installed model revisions and preserve independent component readiness. |
| [AD-8](ARCHITECTURE.md#ad-8--keep-observed-activity-label-based-evaluation-and-evidence-distinct-adopted) | Keep the frozen test measurements separate from observed Overview activity, reference-labeled bulk evaluation and validation recommendations. |
| [TR-PLAT-04](TRD.md#runtime-platform) | Serve local attachments by indexed ID only, confine resolved files to the evidence root and use safe uncached responses. |
| [TR-EVAL-06](TRD.md#evaluation-and-evidence) | Preserve provenance, publish current and historical status, and require comparable current validation evidence for a recommendation. |
| [TR-UI-06](TRD.md#dashboard-and-accessibility) | Supply recommendation, held-out scores, per-class metrics and confusion rows, computational results, experiment and dataset records, and relative attachment links. |
| AC-18 and AC-20 | Supply the backend data and downloads for Overview and Model Benchmark, including validation selection and held-out comparison. Dashboard acceptance is verified in I2 and I3. [PRD requirements](PRD.md#features-and-requirements) |

- **I1 parity** uses the real M7 bundle, sample pack and training-side fixtures. Verify shared feature vectors and confidence within the documented tolerance and match the class, verdict and trained revision exactly for all three models. [I1 parity gate](IMPLEMENTATION_GUIDE.md#phase-i1-bundle-handoff--training-to-api-inference-parity-verification)
- **I2 dashboard wiring** uses the relative application routes through the Next.js loopback proxy. Exercise each evidence state and file outcome, preserve independent Overview sections, and keep the Benchmark selection independent of Testing Lab. [I2 dashboard gate](IMPLEMENTATION_GUIDE.md#phase-i2-nextjs-loopback-proxy--frontend-service-adapter-replacement)
- **I3 offline rehearsal** uses the real installed bundle, sample pack and matching evidence with external networking disabled. Verify all three analysis modes and five page outcomes, including exact alert links, uploads and indexed downloads from the dashboard origin. [I3 rehearsal gate](IMPLEMENTATION_GUIDE.md#phase-i3-offline-uj-1-demo-rehearsal--release-packaging)
