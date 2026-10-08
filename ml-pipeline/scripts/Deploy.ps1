# Windows용 실행 준비 스크립트. -WithTraining이면 학습 이미지도 준비하며 실제 학습은 시작하지 않는다.
[CmdletBinding()]
param([switch]$WithTraining, [switch]$Cpu)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$projectRoot = Split-Path -Parent $PSScriptRoot
$docker = Get-Command docker -ErrorAction Stop
$script:DockerExe = $docker.Source

# Docker 명령을 실행하고 종료 코드가 실패면 멈춘다. PowerShell 오류 설정은 호출 전 값으로 복원한다.
function Invoke-Docker([string[]]$Arguments) {
    $savedPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & $script:DockerExe @Arguments
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $savedPreference }
    if ($code -ne 0) { throw "Docker failed ($code): $($Arguments -join ' ')" }
}

# Docker의 출력 문자열이 필요할 때 쓰는 함수. 실제 공개 포트나 Docker 종류를 확인한다.
function Invoke-DockerText([string[]]$Arguments) {
    $savedPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $result = & $script:DockerExe @Arguments 2>&1 | Out-String
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $savedPreference }
    if ($code -ne 0) { throw "Docker failed ($code): $result" }
    return $result.Trim()
}

# 프로젝트 폴더에서 실행하고 마지막에 원래 PowerShell 위치로 돌아간다.
Push-Location $projectRoot
try {
    New-Item -ItemType Directory -Path 'data','conf/local' -Force | Out-Null
    $osType = Invoke-DockerText -Arguments @('info','--format','{{.OSType}}')
    if ($osType -ne 'linux') { throw 'Switch Docker Desktop to Linux containers.' }
    Invoke-Docker -Arguments @('compose','--profile','training','--profile','cpu','config','--quiet')
    $services = @('viz')
    $job = if ($Cpu) { 'ml-pipeline-cpu' } else { 'ml-pipeline' }
    # 선택한 학습 이미지에서 작은 PyTorch 연산으로 장치 사용 가능 여부를 확인한다.
    if ($WithTraining) { $services += @('mlflow',$job) }
    & (Join-Path $PSScriptRoot 'Build-Runtime.ps1') -Ensure -Cpu:$Cpu -WebOnly:(!$WithTraining)
    Invoke-Docker -Arguments (@('compose','build') + $services)
    # 선택한 학습 이미지에서 작은 PyTorch 연산으로 장치 사용 가능 여부를 확인한다.
    if ($WithTraining) {
        $probe = if ($Cpu) {
            "import torch; assert torch.version.cuda is None; print('CPU torch ready:', torch.__version__)"
        } else {
            "import torch; assert torch.cuda.is_available(), 'GPU unavailable'; x=torch.ones(2,device='cuda'); print(torch.cuda.get_device_name(0),(x+x).cpu().tolist())"
        }
        Invoke-Docker -Arguments @('compose','run','--rm','--no-deps',$job,'python','-c',$probe)
    }
    # Viz를 백그라운드로 켠 뒤 공개된 포트를 찾아 접속 주소를 만든다.
    Invoke-Docker -Arguments @('compose','up','-d','viz')
    $published = Invoke-DockerText -Arguments @('compose','port','viz','4141')
    $match = [regex]::Match($published, ':(\d+)\s*$')
    if (-not $match.Success) { throw 'Cannot determine the published Viz port.' }
    $url = 'http://localhost:' + $match.Groups[1].Value
    $ready = $false
    Write-Host "Waiting for Kedro Viz: $url"
    # Viz API 응답을 확인하여 컨테이너 생성과 실제 웹 준비를 구분한다.
    for ($attempt=0; $attempt -lt 90; $attempt++) {
        try {
            $response = Invoke-WebRequest -Uri ($url + '/api/main') -UseBasicParsing -TimeoutSec 5
            if ($response.StatusCode -eq 200) { $ready = $true; break }
        } catch { }
        Start-Sleep -Seconds 2
    }
    if (-not $ready) {
        Invoke-Docker -Arguments @('compose','logs','--tail','60','viz')
        throw 'Viz did not become ready. See the container logs above.'
    }
    Write-Host "READY: $url"
    # 선택한 학습 이미지에서 작은 PyTorch 연산으로 장치 사용 가능 여부를 확인한다.
    if ($WithTraining) { Write-Host "Training image checked: $job. No training job was started." }
} finally { Pop-Location }
