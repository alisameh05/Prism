Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Invoke-PrismDemoTarget {
    param(
        [Parameter(Mandatory = $true)]
        [ValidateSet('api', 'web-build', 'web-start')]
        [string]$Target
    )

    $repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
    $venvPython = Join-Path $repoRoot '.venv\Scripts\python.exe'
    $pythonExe = if (Test-Path -LiteralPath $venvPython) { $venvPython } else { 'python' }
    $demoCli = Join-Path $repoRoot 'release\demo.py'

    $showTarget = if ($Target -eq 'api') { 'api' } else { 'web' }
    $showArgs = @($demoCli, 'show-env', '--target', $showTarget, '--format', 'json')
    if ($Target -eq 'api') {
        $showArgs += '--require-install'
    }

    $jsonText = & $pythonExe @showArgs
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }

    $payload = ($jsonText -join "`n") | ConvertFrom-Json
    $spec = $payload.$showTarget

    foreach ($name in $spec.unset) {
        Remove-Item -LiteralPath "Env:$name" -ErrorAction SilentlyContinue
    }
    foreach ($prop in $spec.env.PSObject.Properties) {
        Set-Item -LiteralPath "Env:$($prop.Name)" -Value ([string]$prop.Value)
    }

    Push-Location -LiteralPath $spec.cwd
    try {
        if ($Target -eq 'api') {
            & $pythonExe -m backend
            exit $LASTEXITCODE
        }
        if ($Target -eq 'web-build') {
            & pnpm build
            exit $LASTEXITCODE
        }
        $buildId = Join-Path $spec.cwd '.next\BUILD_ID'
        if (-not (Test-Path -LiteralPath $buildId)) {
            Write-Error "Production dashboard build missing at $buildId. Run scripts/build-demo-web.ps1 first."
            exit 2
        }
        & pnpm start
        exit $LASTEXITCODE
    }
    finally {
        Pop-Location
    }
}
