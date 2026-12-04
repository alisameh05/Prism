# I1.3 WAMM feature and HTTP prediction parity

[Prism #210](https://github.com/alisameh05/Prism/issues/210) · [Qualification report](../ML/evidence/i1/qualification.json) · [M7 qualification receipt](../ML/evidence/m7/qualification.json)

On December 4, 2026, two offline runs verified the retained M7 installation. Both used bundle `prism-wamm-v1` from generation `0bdaf7ea9248d34dab1f984f4901aa56a1332d7616ea7e281683a101798de393`. The verifier matched the installed fixture SHA-256 `93899cb2020fdce7db13eb543700c79cec6eb350ee4c4ae6a4ece671ee03e91c` and all three served model revisions to the M7 receipt.

| Comparison | Expected per run | Attempted per run | Passed per run |
| --- | ---: | ---: | ---: |
| Feature vectors | 2 | 2 | 2 |
| Fresh HTTP predictions | 6 | 6 | 6 |

Each run started the production FastAPI app in process with mocks disabled and a fresh disposable SQLite database. It opened the installed artifacts read-only and used the frozen training expectations without retraining. For each fixture, the ordered feature vector matched within the documented tolerance. Each fresh `POST /api/v1/predictions` response returned HTTP 200 and matched the trained model identity, class fields and confidence. Both runs exited successfully, produced identical reports and cleaned up their temporary storage. The report retains the outcome of each feature check, all six fixture/model outcomes and the three served revisions.

## Replay offline

Use verifier revision `fefd29b0403200f434834be52d2d5fd4c87c6dcb` with the project and its `.[test]` dependencies already installed. The runs used Python 3.13.7, NumPy 2.4.4, FastAPI 0.136.1, Starlette 1.10.0, HTTPX 0.28.1 and one OpenBLAS thread. Use the checked-in receipt at `ML/evidence/m7/qualification.json` and the retained installation at `ML/runs/m7-200-wamm-install`, including its `current` pointer and the generation it selects. If you need to recover the installation, follow the M7 replay instructions and confirm it produces the same generation. [M7 installation replay](PHASE_M7_QUALIFICATION.md#replay-the-clean-installation)

Run from `ML/` in PowerShell 7. For a separate checkout, point `$prismPython` and `$prismInstall` to the prepared interpreter and retained installation. Each invocation creates and removes its own temporary database.

```powershell
$ErrorActionPreference = 'Stop'
$prismPython = (Resolve-Path '../.venv/Scripts/python.exe').Path
$prismInstall = (Resolve-Path 'runs/m7-200-wamm-install').Path
$env:PYTHONPATH = (Resolve-Path ..).Path
$env:OPENBLAS_NUM_THREADS = '1'

$verifyArgs = @('-m', 'prism_ml', 'verify-served-installation',
    '--install-dir', $prismInstall, '--qualification-receipt', 'evidence/m7/qualification.json')
$reports = foreach ($run in 1..2) {
    $output = & $prismPython @verifyArgs
    if ($LASTEXITCODE -ne 0) { throw "Verification run $run failed." }
    $output -join "`n"
}
if ($reports[0] -cne $reports[1]) { throw 'Verification reports differ.' }

$reportBytes = [Text.Encoding]::UTF8.GetBytes($reports[0] + "`n")
$reportHash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($reportBytes))
if ($reportHash -ine '038466466306b71908c947112322e09e20d6f1cde10b2eacbde1a79b3cb23eb8') {
    throw 'The replay differs from the published qualification report.'
}
$reports[0]
```

## I2 handoff

Use this report for the I1 contribution to AC-19. I2 still verifies that the dashboard serves genuine predictions through the Next.js origin. [I2 integration work](IMPLEMENTATION_GUIDE.md#phase-i2-nextjs-loopback-proxy--frontend-service-adapter-replacement) · [AC-19](IMPLEMENTATION_GUIDE.md#7-traceability--acceptance-checklist)

The verifier's development regression suite uses a synthetic installation to exercise comparison failures and incomplete coverage. [Fixture-only regression tests](../ML/tests/test_benchmark_verification.py)
