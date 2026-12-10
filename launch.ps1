<#
.SYNOPSIS
    Launch the whole Prism demo (FastAPI backend + Next.js dashboard) in one go.

.DESCRIPTION
    Reuses the locked demo configuration (release/demo-config.json) through the
    existing scripts/*.ps1 helpers, so ports, origins, the installed model and
    the demo database are identical to the documented demo.

    Each server opens in its own PowerShell window (close the window to stop it).
    The script waits until both are ready, then opens the dashboard.

.PARAMETER Dev
    Run the dashboard with `next dev` (hot reload) instead of a production build.

.PARAMETER Rebuild
    Force a fresh production build before starting (ignored with -Dev).

.PARAMETER NoBrowser
    Do not open the dashboard in the default browser.

.PARAMETER TimeoutSeconds
    How long to wait for each server to become ready. Default 120.

.EXAMPLE
    .\launch.ps1            # production dashboard (builds first if needed)
.EXAMPLE
    .\launch.ps1 -Dev       # hot-reload dashboard for UI work
#>
[CmdletBinding()]
param(
    [switch]$Dev,
    [switch]$Rebuild,
    [switch]$NoBrowser,
    [int]$TimeoutSeconds = 120
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$repoRoot = $PSScriptRoot
$scripts = Join-Path $repoRoot 'scripts'
$venvPython = Join-Path $repoRoot '.venv\Scripts\python.exe'
$pythonExe = if (Test-Path -LiteralPath $venvPython) { $venvPython } else { 'python' }
$shellExe = if (Get-Command pwsh -ErrorAction SilentlyContinue) { 'pwsh' } else { 'powershell' }

function Write-Step([string]$Message) { Write-Host "==> $Message" -ForegroundColor Cyan }

function Test-PortListening([int]$Port) {
    [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
}

# Free a port held by an earlier Prism run. Only processes whose command line
# points into this repository are stopped; anything else is left alone and reported.
function Stop-StalePrismListener {
    param([string]$Name, [int]$Port)
    $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
    if ($listeners.Count -eq 0) { return }
    foreach ($procId in ($listeners | ForEach-Object { $_.OwningProcess } | Select-Object -Unique)) {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
        $cmd = if ($proc) { [string]$proc.CommandLine } else { '' }
        if ($cmd -and $cmd.IndexOf($repoRoot, [StringComparison]::OrdinalIgnoreCase) -ge 0) {
            Write-Host "    $Name port $Port is held by an earlier Prism process (PID $procId); stopping it." -ForegroundColor Yellow
            & taskkill.exe /PID $procId /T /F | Out-Null
        }
        else {
            throw "$Name port $Port is in use by a non-Prism process (PID $procId, $($proc.Name)). Stop it and retry."
        }
    }
    if ($listeners.Count -gt 0) {
        $deadline = (Get-Date).AddSeconds(10)
        while ((Test-PortListening $Port) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 300 }
        if (Test-PortListening $Port) { throw "$Name port $Port is still busy after stopping the old process." }
    }
}

function Start-PrismWindow {
    param([string]$Title, [string]$Command)
    $inner = "`$Host.UI.RawUI.WindowTitle = '$Title'; Set-Location -LiteralPath '$repoRoot'; $Command"
    Start-Process -FilePath $shellExe -WorkingDirectory $repoRoot -ArgumentList @(
        '-NoLogo', '-NoExit', '-ExecutionPolicy', 'Bypass', '-Command', $inner
    ) | Out-Null
}

function Wait-Ready {
    param([string]$Name, [string]$Url, [int]$Seconds)
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $null = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
            Write-Host "    $Name ready: $Url" -ForegroundColor Green
            return
        }
        catch {
            # A non-2xx reply still proves the server is accepting connections.
            $response = $_.Exception.PSObject.Properties['Response']
            if ($response -and $response.Value) {
                Write-Host "    $Name up (HTTP $([int]$response.Value.StatusCode)): $Url" -ForegroundColor Yellow
                return
            }
            Start-Sleep -Milliseconds 750
        }
    }
    throw "$Name did not become ready at $Url within $Seconds s. Check its window for errors."
}

# The production build is only as new as the last `pnpm build`. Compare it with
# the dashboard sources so UI changes made since then are never served stale.
function Get-StaleBuildReason {
    param([string]$BuildIdPath)
    $builtAt = (Get-Item -LiteralPath $BuildIdPath).LastWriteTimeUtc
    $web = Join-Path $repoRoot 'web'
    $sources = @(
        foreach ($dir in 'app', 'components', 'lib', 'pages', 'public') {
            $path = Join-Path $web $dir
            if (Test-Path -LiteralPath $path) { Get-ChildItem -LiteralPath $path -Recurse -File }
        }
        foreach ($file in 'package.json', 'pnpm-lock.yaml', 'next.config.mjs', 'postcss.config.mjs', 'proxy.ts', 'tsconfig.json') {
            $path = Join-Path $web $file
            if (Test-Path -LiteralPath $path) { Get-Item -LiteralPath $path }
        }
    )
    $newest = $sources | Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
    if ($newest -and $newest.LastWriteTimeUtc -gt $builtAt) {
        $relative = $newest.FullName.Substring($web.Length + 1)
        return "web\$relative changed since the last build"
    }
    return $null
}

# --- Resolve ports/origins from the locked demo config (also validates it) ---
Write-Step 'Reading demo configuration'
$envJson = & $pythonExe (Join-Path $repoRoot 'release\demo.py') show-env --target all --format json --require-install
if ($LASTEXITCODE -ne 0) { throw 'Demo configuration check failed (see message above).' }
$cfg = ($envJson -join "`n") | ConvertFrom-Json
$apiPort = [int]$cfg.api.port
$webPort = [int]$cfg.web.port
$apiOrigin = $cfg.api.origin
$webOrigin = $cfg.web.origin

foreach ($p in @(@{ N = 'API'; P = $apiPort }, @{ N = 'Dashboard'; P = $webPort })) {
    Stop-StalePrismListener -Name $p.N -Port $p.P
}

# --- Build the production dashboard if needed ---
if (-not $Dev) {
    $buildId = Join-Path $repoRoot 'web\.next\BUILD_ID'
    $buildReason = if ($Rebuild) { 'rebuild requested' }
        elseif (-not (Test-Path -LiteralPath $buildId)) { 'no build yet' }
        else { Get-StaleBuildReason -BuildIdPath $buildId }
    if ($buildReason) {
        Write-Step "Building production dashboard ($buildReason; this can take a minute)"
        & $shellExe -NoLogo -ExecutionPolicy Bypass -File (Join-Path $scripts 'build-demo-web.ps1')
        if ($LASTEXITCODE -ne 0) { throw "Dashboard build failed (exit $LASTEXITCODE)." }
    }
}

# --- Start the backend ---
Write-Step "Starting API on $apiOrigin"
Start-PrismWindow -Title 'Prism API' -Command "& '$(Join-Path $scripts 'start-demo-api.ps1')'"

# --- Start the dashboard ---
if ($Dev) {
    Write-Step "Starting dashboard (dev, hot reload) on $webOrigin"
    $devCmd = @(
        "`$env:NEXT_TELEMETRY_DISABLED = '1'",
        "`$env:PRISM_ALLOWED_ORIGIN = '$webOrigin'",
        "`$env:PRISM_BACKEND_URL = '$apiOrigin'",
        "`$env:PORT = '$webPort'",
        "Set-Location -LiteralPath '$(Join-Path $repoRoot 'web')'",
        'pnpm dev'
    ) -join '; '
    Start-PrismWindow -Title 'Prism Dashboard (dev)' -Command $devCmd
}
else {
    Write-Step "Starting dashboard on $webOrigin"
    Start-PrismWindow -Title 'Prism Dashboard' -Command "& '$(Join-Path $scripts 'start-demo-web.ps1')'"
}

# --- Wait for both, then open the browser ---
Write-Step 'Waiting for servers'
Wait-Ready -Name 'API' -Url "$apiOrigin/api/v1/readiness" -Seconds $TimeoutSeconds
Wait-Ready -Name 'Dashboard' -Url $webOrigin -Seconds $TimeoutSeconds

if (-not $NoBrowser) { Start-Process $webOrigin }

Write-Host ''
Write-Host "Prism is running." -ForegroundColor Green
Write-Host "  Dashboard : $webOrigin"
Write-Host "  API       : $apiOrigin"
Write-Host 'Close the "Prism API" and "Prism Dashboard" windows to stop.'
