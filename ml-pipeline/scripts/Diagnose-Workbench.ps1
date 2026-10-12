# Read-only diagnosis of running services, including old application images.
[CmdletBinding()]
param([string]$Job, [switch]$VerifyWeights)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$diagnosticRoot = Split-Path -Parent $PSScriptRoot
$diagnosticDocker = (Get-Command docker -ErrorAction Stop).Source
$diagnosticSource = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'diagnose_runtime.py'))
$savedEncoding = $OutputEncoding
$OutputEncoding = New-Object System.Text.UTF8Encoding($false)

function Invoke-DiagnosticDocker([string[]]$Arguments, [string]$InputText) {
    # Capture exit status without treating native stderr as a PowerShell exception.
    $savedPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        if ($InputText) { $result = $InputText | & $diagnosticDocker @Arguments 2>&1 | Out-String }
        else { $result = & $diagnosticDocker @Arguments 2>&1 | Out-String }
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $savedPreference }
    return @{Code=$code; Text=$result.Trim()}
}
function Get-DiagnosticVersion([string]$RelativePath) {
    # Read only the public version string, never .env or Docker Config.Env.
    $text = [IO.File]::ReadAllText((Join-Path $diagnosticRoot $RelativePath))
    return [regex]::Match($text, '__version__\s*=\s*"([\d.]+)"').Groups[1].Value
}
function Get-DiagnosticCoreHash {
    # Same file order and raw bytes as semcache_core.code_hash().
    $stream = New-Object IO.MemoryStream
    $hasher = [Security.Cryptography.SHA256]::Create()
    try {
        foreach ($name in @('__init__.py','features.py','preprocessing.py','embedding.py','encoder.py','model_assets.py','contract.py','model.py')) {
            $bytes = [Text.Encoding]::UTF8.GetBytes($name)
            $stream.Write($bytes,0,$bytes.Length)
            $bytes = [IO.File]::ReadAllBytes((Join-Path $diagnosticRoot ('src/semcache_core/' + $name)))
            $stream.Write($bytes,0,$bytes.Length)
        }
        return ([BitConverter]::ToString($hasher.ComputeHash($stream.ToArray()))).Replace('-','').ToLowerInvariant()
    } finally { $stream.Dispose(); $hasher.Dispose() }
}
Push-Location $diagnosticRoot
try {
    if ($Job -and $Job -notmatch '^[a-f0-9]{32}$') { throw 'Job must be a 32-character experiment ID.' }
    $result = Invoke-DiagnosticDocker -Arguments @('compose','ps','-a','--format','json')
    if ($result.Code -ne 0) { throw 'Cannot read Compose services. Check Docker Desktop and the project folder.' }
    $records = @()
    if ($result.Text) {
        if ($result.Text.StartsWith('[')) { $records = @($result.Text | ConvertFrom-Json) }
        else { foreach ($line in ($result.Text -split "`r?`n")) { if ($line.Trim()) { $records += ($line | ConvertFrom-Json) } } }
    }
    $report = [ordered]@{created=(Get-Date -Format o); expected_app=(Get-DiagnosticVersion 'src/ml_pipeline/__init__.py'); expected_core=(Get-DiagnosticVersion 'src/semcache_core/__init__.py'); services=@(); probes=@()}
    $expectedHash = Get-DiagnosticCoreHash
    foreach ($item in $records) {
        # Do not dump container commands or environment variables.
        $report.services += @{service=$item.Service; name=$item.Name; state=$item.State; image=$item.Image}
        Write-Host ("SERVICE {0}: {1}" -f $item.Service,$item.State)
    }
    foreach ($service in @('editor','worker','worker-cpu')) {
        $container = @($records | Where-Object { $_.Service -eq $service -and $_.State -eq 'running' })
        if ($container.Count -eq 0) { continue }
        $device = if ($service -eq 'worker') { 'cuda' } elseif ($service -eq 'worker-cpu') { 'cpu' } else { 'web' }
        $arguments = @('compose','exec','-T','-w','/app',$service,'python','-','--project','/app','--expected-app',$report.expected_app,'--expected-core',$report.expected_core,'--expected-hash',$expectedHash,'--device',$device)
        if ($Job) { $arguments += @('--job',$Job) }
        if ($VerifyWeights) { $arguments += '--verify-weights'; Write-Host 'Reading model files for SHA-256; large models take time.' }
        Write-Host ("CHECK {0}: versions, model modules, device..." -f $service)
        $result = Invoke-DiagnosticDocker -Arguments $arguments -InputText $diagnosticSource
        try {
            # Old images can print library warnings before JSON. Read only our report.
            $json = [regex]::Match($result.Text, '(?ms)^\{\s*"python"\s*:.*\}\s*$').Value
            if (-not $json) { throw 'No diagnostic JSON returned' }
            $probe = $json | ConvertFrom-Json
        }
        catch { $report.probes += @{service=$service; error='Runtime did not return JSON. Container may have stopped.'}; continue }
        $report.probes += @{service=$service; result=$probe}
        foreach ($check in $probe.checks) { Write-Host ("  {0} {1}" -f $check.status,$check.code) }
        foreach ($model in $probe.models) {
            if (-not $model.ready) { Write-Host ("  MODEL: {0}" -f $model.error) }
        }
    }
    if ($report.probes.Count -eq 0) { Write-Host 'NO RUNNING EDITOR/WORKER. Read SERVICE states above; start Workbench first.' }
    $folder = Join-Path $diagnosticRoot 'data/diagnostics'
    New-Item -ItemType Directory -Path $folder -Force | Out-Null
    $target = Join-Path $folder ('workbench-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.json')
    $report | ConvertTo-Json -Depth 12 | Set-Content -Encoding UTF8 -LiteralPath $target
    Write-Host ("REPORT SAVED: {0}" -f $target)
    Write-Host 'Compare this report with the working PC. No downloads, builds or training performed.'
} finally { Pop-Location; $OutputEncoding = $savedEncoding }
