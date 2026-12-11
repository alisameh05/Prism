# Retrain all three models on feature schema v2 with balanced class weighting among the candidates and generated
# attack/benign rows in training only,
# publish a new offline installation and apply the manual-probe gate.
# Reuses the pinned M1 handoff and frozen M2 split; reuses the M5 study evidence (feature schema v1) as historical evidence.
# Run from anywhere: pwsh ML/retrain_v2.ps1 -Run runs/m8-v5 -BundleId prism-wamm-v2 (Run is relative to ML/).
# Every stage is skipped when its output already exists, so an interrupted run resumes.
param(
    [string]$Run = 'runs/m8-v5',
    [string]$BundleId = 'prism-wamm-v2',
    # Generated attack rows per attack class (plus the same total of benign rows), added to training only. 0 disables.
    [int]$SyntheticRowsPerClass = 3000,
    # Optional earlier run whose pilot, budget and inputs are copied in, skipping the 1.5 hour budget search.
    [string]$ReuseFrom = ''
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$prismPython = (Resolve-Path '../.venv/Scripts/python.exe').Path
$env:PYTHONPATH = (Resolve-Path ..).Path
$env:OPENBLAS_NUM_THREADS = '1'

if ($ReuseFrom -and -not (Test-Path -LiteralPath $Run)) {
    New-Item -ItemType Directory -Path $Run | Out-Null
    foreach ($part in 'pilot', 'budget', 'inputs') { Copy-Item -LiteralPath "$ReuseFrom/$part" -Destination "$Run/$part" -Recurse }
}
$handoff = 'data/processed/m1-88-a'
$split = 'runs/m2-115-split-a'
$pilot = "$run/pilot"
$budget = "$run/budget"
$inputs = "$run/inputs"
$selection = "$run/selection"
$heldOut = "$run/held-out"
$costs = "$run/costs"
$verified = "$run/verified"
$install = "$run/install"
$m5 = 'runs/m5-173-wamm'
$m5Id = (Get-FileHash -Algorithm SHA256 -LiteralPath "$m5/qualification.json").Hash.ToLowerInvariant()

function Step([string]$Name) { Write-Host "==> [$(Get-Date -Format HH:mm:ss)] $Name" }
function Check([string]$What) { if ($LASTEXITCODE) { throw "$What failed (exit $LASTEXITCODE)." } }

if (-not (Test-Path -LiteralPath "$pilot/pilot_manifest.json")) {
    Step 'pilot'
    & $prismPython -m prism_ml pilot --handoff-dir $handoff --split-dir $split --output-dir $pilot; Check 'Pilot'
}
if (-not (Test-Path -LiteralPath "$budget/selected/selected_subset.json")) {
    if (Test-Path -LiteralPath $budget) { Remove-Item -LiteralPath $budget -Recurse -Force }  # discard an unfinished budget search
    Step 'training-budget'
    & $prismPython -m prism_ml training-budget --handoff-dir $handoff --split-dir $split --pilot-dir $pilot --output-dir $budget; Check 'Training budget'
}
if (-not (Test-Path -LiteralPath "$inputs/inputs.json")) {
    Step 'prepare-experiment-inputs'
    & $prismPython -m prism_ml prepare-experiment-inputs --handoff-dir $handoff --split-dir $split --pilot-dir $pilot --budget-dir $budget --output-dir $inputs; Check 'Experiment inputs'
}
$inputsId = (Get-FileHash -Algorithm SHA256 -LiteralPath "$inputs/inputs.json").Hash.ToLowerInvariant()

if (-not (Test-Path -LiteralPath "$selection/freeze.json")) {
    Step 'select-validation-winners'
    & $prismPython -m prism_ml select-validation-winners --inputs-dir $inputs --inputs-id $inputsId `
        --split-dir $split --selected-dir "$budget/selected" --output-dir $selection `
        --synthetic-rows-per-class $SyntheticRowsPerClass; Check 'Validation selection'
}
$freezeId = (Get-FileHash -Algorithm SHA256 -LiteralPath "$selection/freeze.json").Hash.ToLowerInvariant()
$frozen = @('--freeze-dir', $selection, '--freeze-id', $freezeId, '--handoff-dir', $handoff, '--split-dir', $split, '--selected-dir', "$budget/selected")

if (-not (Test-Path -LiteralPath "$heldOut/scoring.json")) {
    Step 'score-held-out'
    & $prismPython -m prism_ml score-held-out @frozen --output-dir $heldOut; Check 'Held-out scoring'
}
$scoringId = (Get-FileHash -Algorithm SHA256 -LiteralPath "$heldOut/scoring.json").Hash.ToLowerInvariant()

if (-not (Test-Path -LiteralPath "$costs/winner_costs.json")) {
    Step 'measure-winner-costs'
    & $prismPython -m prism_ml measure-winner-costs @frozen --output-dir $costs; Check 'Winner costs'
}
if (-not (Test-Path -LiteralPath "$verified/verification.json")) {
    Step 'verify-m6-benchmark'
    & $prismPython -m prism_ml verify-m6-benchmark @frozen --held-out-dir $heldOut --scoring-id $scoringId `
        --costs-dir $costs --bundle-id $BundleId --output-dir $verified; Check 'M6 verification'
}
$verificationId = (Get-FileHash -Algorithm SHA256 -LiteralPath "$verified/verification.json").Hash.ToLowerInvariant()

Step 'install-offline'
& $prismPython -m prism_ml install-offline --m6-handoff-dir $verified --verification-id $verificationId `
    --m5-evidence-dir $m5 --m5-qualification-id $m5Id --dataset-handoff-dir $handoff --split-dir $split `
    --training-budget-dir $budget --install-dir $install; Check 'Offline install'
Step 'score-manual-probes'
& $prismPython -m prism_ml score-manual-probes --bundle-dir (Join-Path (Get-ChildItem -LiteralPath "$install/generations" -Directory | Select-Object -First 1).FullName 'bundle_v1') --output "$run/manual_probes.json"
if ($LASTEXITCODE) { Write-Warning 'The manual-probe gate failed. See manual_probes.json.' }
Step 'done'
