# Retrain all three models on feature schema v3 (header-aware vocabulary, bounded scaling), with class weighting and a
# longer Logistic Regression among the candidates and generated rows (generator v2) in training only. Fit calibration on
# validation only, score the held-out split once after the freeze, publish an offline installation that includes the
# calibration, and apply the strict manual-probe gate.
# Reuses the pinned M1 handoff and frozen M2 split; reuses the M5 study evidence (feature schema v1) as historical evidence.
# Starts from the pilot: schema v3 changes every feature vector, so a v2 pilot, budget or inputs run cannot be reused.
# Run from anywhere: pwsh ML/retrain_v3.ps1 -Run runs/m8-v6 -BundleId prism-wamm-v3 (Run is relative to ML/).
# Every stage is skipped when its output already exists, so an interrupted run resumes.
param(
    [string]$Run = 'runs/m8-v6',
    [string]$BundleId = 'prism-wamm-v3',
    # Generated attack rows per attack class (plus the same total of benign rows), added to training only. 0 disables.
    [int]$SyntheticRowsPerClass = 3000,
    # Optional run on the SAME feature schema whose pilot, budget and inputs are copied in, to resume without the budget search.
    # Never pass a schema v2 run such as runs/m8-v5.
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
$calibration = "$run/calibration"
$reports = "$run/reports"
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

if (-not (Test-Path -LiteralPath "$calibration/calibration.json")) {
    Step 'fit-calibration (validation only)'
    & $prismPython -m prism_ml fit-calibration --inputs-dir $inputs --inputs-id $inputsId `
        --freeze-dir $selection --freeze-id $freezeId --output-dir $calibration; Check 'Calibration'
}
$calibrationId = (Get-FileHash -Algorithm SHA256 -LiteralPath "$calibration/calibration.json").Hash.ToLowerInvariant()
$frozen = @('--freeze-dir', $selection, '--freeze-id', $freezeId, '--handoff-dir', $handoff, '--split-dir', $split, '--selected-dir', "$budget/selected")

if (-not (Test-Path -LiteralPath "$heldOut/scoring.json")) {
    Step 'score-held-out'
    & $prismPython -m prism_ml score-held-out @frozen --output-dir $heldOut; Check 'Held-out scoring'
}
$scoringId = (Get-FileHash -Algorithm SHA256 -LiteralPath "$heldOut/scoring.json").Hash.ToLowerInvariant()

# Reporting only, after the freeze and the held-out scoring. Nothing below selects or tunes anything.
if (-not (Test-Path -LiteralPath "$reports/calibration/calibration_held_out.json")) {
    Step 'report-calibration-held-out'
    & $prismPython -m prism_ml report-calibration-held-out --freeze-dir $selection --freeze-id $freezeId --handoff-dir $handoff `
        --split-dir $split --selected-dir "$budget/selected" --calibration-dir $calibration --calibration-id $calibrationId `
        --output-dir "$reports/calibration"; Check 'Held-out calibration report'
}
if (-not (Test-Path -LiteralPath "$reports/evidence/evidence_breakdown.json")) {
    Step 'report-evidence-breakdown'
    & $prismPython -m prism_ml report-evidence-breakdown --freeze-dir $selection --freeze-id $freezeId --handoff-dir $handoff `
        --split-dir $split --held-out-dir $heldOut --output-dir "$reports/evidence"; Check 'Evidence breakdown'
}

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
    --training-budget-dir $budget --calibration-dir $calibration --calibration-id $calibrationId `
    --install-dir $install; Check 'Offline install'
Step 'score-manual-probes'
& $prismPython -m prism_ml score-manual-probes --bundle-dir (Join-Path (Get-ChildItem -LiteralPath "$install/generations" -Directory | Select-Object -First 1).FullName 'bundle_v1') --output "$run/manual_probes.json"
if ($LASTEXITCODE) { Write-Warning 'The strict manual-probe gate failed. See manual_probes.json. Do not switch the demo install to this run.' }
Step 'score-dev-probes (configuration choice only, not a gate)'
& $prismPython -m prism_ml score-dev-probes --bundle-dir (Join-Path (Get-ChildItem -LiteralPath "$install/generations" -Directory | Select-Object -First 1).FullName 'bundle_v1') --output "$run/dev_probes.json"
Step 'done'
