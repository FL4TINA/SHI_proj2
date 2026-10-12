# Windows용 이미지 배포 스크립트. -Push를 지정해야 레지스트리에 업로드한다.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$ImagePrefix,
    [switch]$IncludeGpu,
    [switch]$IncludeCpu,
    [switch]$Push
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ($ImagePrefix -notmatch '^[a-z0-9][a-z0-9./_-]+$') { throw 'Use a lowercase registry/repository prefix without a tag.' }
$projectRoot = Split-Path -Parent $PSScriptRoot
$script:DockerExe = (Get-Command docker -ErrorAction Stop).Source
# Docker를 실행해 종료 코드를 검사한다. 실행 중 바꾼 PowerShell 오류 설정은 복원한다.
function Invoke-Docker([string[]]$Arguments) {
    $savedPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & $script:DockerExe @Arguments
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $savedPreference }
    if ($code -ne 0) { throw "Docker failed ($code): $($Arguments -join ' ')" }
}
# 이 스크립트가 잠시 바꿀 이미지 환경 변수의 이전 값을 기억한다.
$saved = @{}
foreach ($name in @('VIZ_IMAGE','MLFLOW_IMAGE','GPU_IMAGE','CPU_IMAGE')) { $saved[$name] = [Environment]::GetEnvironmentVariable($name,'Process') }
Push-Location $projectRoot
try {
    # 웹·GPU·CPU 이미지에 같은 저장소 접두어와 구분되는 버전 태그를 붙인다.
    $env:VIZ_IMAGE = $ImagePrefix + ':0.9.9-viz'
    $env:GPU_IMAGE = $ImagePrefix + ':0.9.9-gpu'
    $env:CPU_IMAGE = $ImagePrefix + ':0.9.9-cpu'
    $env:MLFLOW_IMAGE = $ImagePrefix + ':0.9.9-mlflow'
    $services = @('viz','mlflow')
    if ($IncludeGpu) { $services += 'ml-pipeline' }
    if ($IncludeCpu) { $services += 'ml-pipeline-cpu' }
    # 선택한 이미지를 먼저 빌드하고 -Push를 준 경우만 올린다.
    & (Join-Path $PSScriptRoot 'Build-Runtime.ps1') -Ensure -WebOnly:(!$IncludeGpu -and !$IncludeCpu) -Cpu:(!$IncludeGpu -and $IncludeCpu)
    if ($IncludeGpu -and $IncludeCpu) { & (Join-Path $PSScriptRoot 'Build-Runtime.ps1') -Ensure -Cpu }
    Invoke-Docker -Arguments (@('compose','build') + $services)
    if ($Push) { Invoke-Docker -Arguments (@('compose','push') + $services) }
    New-Item -ItemType Directory -Path 'dist' -Force | Out-Null
    $lines = @(('VIZ_IMAGE=' + $env:VIZ_IMAGE), ('MLFLOW_IMAGE=' + $env:MLFLOW_IMAGE))
    if ($IncludeGpu) { $lines += 'GPU_IMAGE=' + $env:GPU_IMAGE }
    if ($IncludeCpu) { $lines += 'CPU_IMAGE=' + $env:CPU_IMAGE }
    # 다른 사용자가 쓸 이미지 이름을 UTF-8 파일로 저장한다.
    [IO.File]::WriteAllLines((Join-Path $projectRoot 'dist\images.env'), [string[]]$lines, (New-Object Text.UTF8Encoding($false)))
    Write-Host 'Image references: dist\images.env'
    if (-not $Push) { Write-Host 'Built locally. Use -Push after docker login to publish.' }
} finally {
    # 끝나면 이전 환경 변수를 복원해 이후 PowerShell 작업에 영향을 주지 않게 한다.
    foreach ($name in $saved.Keys) {
        if ($null -eq $saved[$name]) {
            Remove-Item -LiteralPath ('Env:' + $name) -ErrorAction SilentlyContinue
        } else {
            [Environment]::SetEnvironmentVariable($name,$saved[$name],'Process')
        }
    }
    Pop-Location
}
