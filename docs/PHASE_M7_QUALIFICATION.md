# M7.6 WAMM installation qualification

[Prism #200](https://github.com/alisameh05/Prism/issues/200) · [Qualification receipt](../ML/evidence/m7/qualification.json) · [Teaching notebook](../ML/notebooks/m7/01_bundle_export_and_parity.ipynb)

On December 4, 2026, the offline CLI published Bundle v1 and its held-out samples to an empty installation root using verified WAMM handoffs. The three frozen winners loaded as trained with mocks disabled. The retained installation root is `ML/runs/m7-200-wamm-install`. Its `current` pointer selects generation `0bdaf7ea9248d34dab1f984f4901aa56a1332d7616ea7e281683a101798de393` for bundle `prism-wamm-v1`.

## Verified inputs

The receipt records the WAMM archive revision and digest, all three split IDs, the identities of the fitted winners and the original M5 study digests. Paths below are relative to the `ML/` directory that holds the retained inputs.

| Input | Local directory | Evidence used |
| --- | --- | --- |
| M1 prepared WAMM dataset | `data/processed/m1-88-a` | Verified grouping, dataset receipt and label map |
| M2 frozen split | `runs/m2-115-split-a` | Frozen train, validation and test membership |
| M2 qualified training budget | `runs/m2-118-qualified-01` | Measured training subset and fitted preprocessing provenance |
| M5 experiments | `runs/m5-173-wamm` | Qualified study receipt, original measurement reports and figures for all four studies |
| M6 verified bundle handoff | `runs/m6-187-wamm-qualified/verified` | Verified benchmark, selection and freeze reports, fitted preprocessing, label map and exact winner archives |

The frozen test split is `4aaaae1aa97d20fb3d38e2fff00326725b8a3fd790bd29887d421c6dffb00e99`. The [M2 qualification](PHASE_M2_QUALIFICATION.md#reproduce-and-resume) identifies the preparation inputs. The [M5 evidence handoff](PHASE_M5_QUALIFICATION.md#evidence-handoff) and [M6 benchmark handoff](PHASE_M6_QUALIFICATION.md#verification-and-handoff) describe how to recover and verify the retained artifacts.

## Installed results

| Model | Status | Source | Frozen model revision | Offline parity |
| --- | --- | --- | --- | --- |
| Logistic Regression | Ready | Trained | `sha256:9a1ccf5277b52511106e76bf66ae0485e04f08cffc60219b06266f0498197532` | 2 of 2 fixtures |
| Decision Tree | Ready | Trained | `sha256:9728e8bf5964f2c7ef30596e6264107940803bad07961f9ae9968688ae63801c` | 2 of 2 fixtures |
| ANN | Ready | Trained | `sha256:e634603bc62b8de163b5fd49106b8b629df599a48cc6406a1a76fb5b6e32c3a8` | 2 of 2 fixtures |

The standalone sample verifier checked the simulation pack against frozen test membership and matched the CSV to its exact request text, reference labels and row order. The pack contains one normal and eight malicious references, one per installed class. The backend bulk validator accepted all nine CSV records. The pack ID is `sha256:c92ed843efce08cb443a3b5edf913b7fc3b36b3152b64a7b1e38f6de8f1a0c80`.

The benchmark reader reported ready evidence, the Decision Tree validation recommendation, a current held-out comparison and current computational records for all three models. Every field from the original M6 benchmark was preserved. The experiment index exposed five records from the four M5 studies. All 15 indexed attachments returned the expected bytes through the local API. The [receipt](../ML/evidence/m7/qualification.json) records the installed component digests.

## Replay the clean installation

Run from `ML/` with the project interpreter and the retained inputs. The recorded installer revision is `31325120a48cb56b4454019945f955b82af4a65b`. The run used Python 3.13.7, NumPy 2.4.4 and one OpenBLAS thread. For a separate checkout, set `$prismData` to the absolute path of the original `ML/` directory and `$prismPython` to the matching interpreter. Use a fresh output path.

```powershell
$ErrorActionPreference = 'Stop'
$prismData = (Get-Location).Path
$prismPython = (Resolve-Path '../.venv/Scripts/python.exe').Path
$env:PYTHONPATH = (Resolve-Path ..).Path
$env:OPENBLAS_NUM_THREADS = '1'

$receipt = Get-Content -Raw evidence/m7/qualification.json | ConvertFrom-Json
$replayArgs = @($receipt.replay.argv)
foreach ($flag in '--m6-handoff-dir', '--m5-evidence-dir', '--dataset-handoff-dir', '--split-dir', '--training-budget-dir') {
    $index = [Array]::IndexOf($replayArgs, $flag) + 1
    $replayArgs[$index] = Join-Path $prismData $replayArgs[$index]
}
$install = Join-Path $prismData 'runs/m7-200-wamm-replay'
if (Test-Path -LiteralPath $install) { throw 'Choose a fresh installation root.' }
$replayArgs[[Array]::IndexOf($replayArgs, '--install-dir') + 1] = $install
& $prismPython @replayArgs
if ($LASTEXITCODE) { throw 'Offline installation failed.' }

$generationId = (Get-Content -Raw -LiteralPath "$install/current").Trim()
if ($generationId -cne $receipt.generation_id) { throw 'The installation differs from the qualified generation.' }
$generation = Join-Path $install "generations/$generationId"
$bundle = Join-Path $generation 'bundle_v1'
$samples = Join-Path $generation 'samples'
& $prismPython -m prism_ml verify-samples --bundle-dir $bundle --samples-dir $samples `
    --handoff-dir (Join-Path $prismData $receipt.inputs.m1_handoff.directory) `
    --split-dir (Join-Path $prismData $receipt.inputs.m2_split.directory)
if ($LASTEXITCODE) { throw 'Held-out sample verification failed.' }
& $prismPython -m prism_ml verify-parity --bundle-dir $bundle
if ($LASTEXITCODE) { throw 'Offline parity verification failed.' }
```

A second clean installation using the receipt's arguments reproduced the same generation ID. The generation ID incorporates the bytes of indexed teaching materials. Use the original inputs and checkout file contents when reproducing that ID. Keep the source dataset, installed sample files and executed notebooks under local run paths.

## Notebook and I1 handoff

The notebook ran from fresh kernels in both modes. Its default mode created an inert bundle, reconciled its two held-out sample formats against the synthetic test split, and verified offline parity. WAMM mode reopened the qualified generation, checked it against the receipt, and repeated the runtime reads and offline parity using only the installed files. [Run either notebook mode](../ML/notebooks/README.md#m7-bundle-export-and-offline-parity)

For [I1 training-to-API parity](IMPLEMENTATION_GUIDE.md#phase-i1-bundle-handoff--training-to-api-inference-parity-verification), set `PRISM_INSTALL_DIR` to the qualified installation root and `PRISM_ALLOW_MOCKS=false`. Under its active generation, use `bundle_v1/evidence/parity_fixtures.json` as the training-side expectations. Match its SHA-256 to `inspection.sha256.parity_fixtures` in the receipt. The fixture supplies the exact sanitized request text, ordered feature vector and class probabilities, expected class fields and confidence, and the expected model revisions. I1 uses those inputs to check each fixture and model through `POST /api/v1/predictions`. The qualification above covers installation and offline model parity.
