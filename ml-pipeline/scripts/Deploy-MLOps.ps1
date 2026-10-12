# Windows에서 Python 3.13 이미지·MLflow·Viz·편집기를 한 번에 준비한다.
# -ImportExisting: 저장 모델을 등록한다. -Preview: candidate를 시험용 API로 연다.
[CmdletBinding()]
param(
    [switch]$Cpu, [switch]$Gpu, [switch]$ImportExisting, [switch]$Preview,
    [switch]$Workbench, [switch]$OpenBrowser,
    # 시작 실패 후 로그를 확인할 때 재빌드 없이 서비스만 다시 시작한다.
    [switch]$SkipBuild,
    # Docker Desktop 응답이 없을 때 계속 기다리는 대신 정해진 시간 뒤 안내한다.
    [ValidateRange(1,120)][int]$DockerTimeoutSeconds = 30
)
# 기본 실행은 CPU다. CUDA는 사용자가 -Gpu를 명시할 때만 선택한다.
if ($Cpu -and $Gpu) { throw 'Choose either -Cpu or -Gpu.' }
if (-not $Gpu) { $Cpu = $true }
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Write-Host '[2/6] Checking Docker Desktop...'
$script:DockerExe = (Get-Command docker -ErrorAction Stop).Source
$projectRoot = Split-Path -Parent $PSScriptRoot
$script:LastDockerFailureOutput = ''

function Get-DockerOsType {
    # Docker 정보 조회는 출력이 숨겨지는 읽기 작업이다. 멈춘 Docker를 무한정 기다리지 않는다.
    # stdout/stderr를 동시에 읽어 출력 버퍼가 차서 서로 기다리는 일도 막는다.
    $process = New-Object System.Diagnostics.Process
    $process.StartInfo.FileName = $script:DockerExe
    $process.StartInfo.Arguments = 'info --format {{.OSType}}'
    $process.StartInfo.UseShellExecute = $false
    $process.StartInfo.CreateNoWindow = $true
    $process.StartInfo.RedirectStandardOutput = $true
    $process.StartInfo.RedirectStandardError = $true
    try {
        if (-not $process.Start()) { throw 'Cannot start the Docker CLI.' }
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit($DockerTimeoutSeconds * 1000)) {
            # 지금 띄운 읽기용 CLI만 종료한다. Docker Desktop/컨테이너는 종료하지 않는다.
            $process.Kill()
            throw "Docker Desktop did not respond within $DockerTimeoutSeconds seconds. Open Docker Desktop, wait until the engine is running, then retry Start-Workbench.cmd."
        }
        $output = $stdout.GetAwaiter().GetResult()
        $errorText = $stderr.GetAwaiter().GetResult()
        if ($process.ExitCode -ne 0) { throw "Docker Desktop is not ready: $($errorText.Trim()) $($output.Trim())" }
        return $output.Trim()
    } finally { $process.Dispose() }
}

function Invoke-Docker([string[]]$DockerArgs, [switch]$CaptureFailureOutput) {
    # 배열은 -DockerArgs 이름으로 전달하여 인자가 빠지지 않게 한다.
    $savedPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        if ($CaptureFailureOutput) {
            # 앱 생성 전의 포트/마운트 오류는 컨테이너 로그에 없다. Docker 원문도 보관한다.
            $lines = New-Object 'System.Collections.Generic.List[string]'
            & $script:DockerExe @DockerArgs 2>&1 | ForEach-Object {
                $lines.Add($_.ToString())
                Write-Host $_
            }
            $code = $LASTEXITCODE
            $script:LastDockerFailureOutput = $lines -join [Environment]::NewLine
        } else {
            & $script:DockerExe @DockerArgs
            $code = $LASTEXITCODE
        }
    } finally { $ErrorActionPreference = $savedPreference }
    if ($code -ne 0) { throw "Docker failed ($code): $($DockerArgs -join ' ')" }
}

function Get-DockerText([string[]]$DockerArgs) {
    # JSON이나 공개 포트처럼 결과 문자열이 필요한 읽기 명령에 쓴다.
    $savedPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $text = & $script:DockerExe @DockerArgs 2>&1 | Out-String
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $savedPreference }
    if ($code -ne 0) { throw "Docker failed ($code): $text" }
    return $text.Trim()
}

function Test-PortAvailable([int]$Port, [string]$BindAddress) {
    # 실제 Windows 호스트에서 잠깐 소켓을 열어 다른 프로그램/예약 포트와 겹치는지 확인한다.
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Parse($BindAddress), $Port)
    try { $listener.Start(); return $true }
    catch [Net.Sockets.SocketException] { return $false }
    finally { $listener.Stop() }
}

function Save-ServicePort([string]$Variable, [int]$Port) {
    # 다음 실행도 같은 주소를 쓰도록 .env의 해당 포트만 갱신한다. 다른 설정은 유지한다.
    $target = Join-Path $projectRoot '.env'
    $content = if (Test-Path -LiteralPath $target) { [IO.File]::ReadAllText($target) } else { '' }
    $pattern = '(?m)^\s*' + [regex]::Escape($Variable) + '=.*$'
    $line = $Variable + '=' + $Port
    if ([regex]::IsMatch($content, $pattern)) {
        $content = [regex]::Replace($content, $pattern, $line)
    } else {
        if ($content.Length -gt 0 -and -not $content.EndsWith("`n")) { $content += [Environment]::NewLine }
        $content += $line + [Environment]::NewLine
    }
    [IO.File]::WriteAllText($target, $content, (New-Object Text.UTF8Encoding($false)))
    # Compose가 .env보다 프로세스 환경변수를 먼저 읽으므로 현재 실행에도 같은 값을 적용한다.
    [Environment]::SetEnvironmentVariable($Variable, [string]$Port, 'Process')
}

function Resolve-ServicePorts([string[]]$Services) {
    # 현재 서비스가 이미 사용하는 포트는 유지하고, 타 프로그램과 겹친 포트만 바꾼다.
    # 전체 설정은 메모리에서만 읽는다. 비밀 환경값이 포함될 수 있으므로 화면/파일에 출력하지 않는다.
    $configuration = (Get-DockerText -DockerArgs @('compose','--profile','*','config','--format','json')) | ConvertFrom-Json
    $reserved = New-Object 'System.Collections.Generic.HashSet[int]'
    foreach ($entry in $configuration.services.PSObject.Properties) {
        $portsProperty = $entry.Value.PSObject.Properties['ports']
        if ($null -ne $portsProperty) {
            foreach ($binding in $portsProperty.Value) { $reserved.Add([int]$binding.published) | Out-Null }
        }
    }
    $variables = @{viz='VIZ_PORT'; mlflow='MLFLOW_PORT'; editor='EDITOR_PORT'; api='API_PORT'; 'api-cpu'='API_PORT'}
    foreach ($service in $Services) {
        $definition = $configuration.services.PSObject.Properties[$service].Value
        $binding = @($definition.ports)[0]
        $port = [int]$binding.published
        $hostProperty = $binding.PSObject.Properties['host_ip']
        $bindAddress = if ($null -ne $hostProperty) { [string]$hostProperty.Value } else { '0.0.0.0' }
        $running = Get-DockerText -DockerArgs @('compose','ps','--status','running','-q',$service)
        if (-not [string]::IsNullOrWhiteSpace($running)) {
            $published = Get-DockerText -DockerArgs @('compose','port',$service,[string]$binding.target)
            if ($published -match (':' + $port + '\s*$')) { continue }
        }
        if (Test-PortAvailable -Port $port -BindAddress $bindAddress) { continue }
        $selected = $null
        # 8081 등 다른 서비스가 앞으로 쓸 포트도 피한다. 사용 중인 프로세스는 종료하지 않는다.
        for ($candidate = $port + 1; $candidate -le [Math]::Min($port + 100, 65535); $candidate++) {
            if (-not $reserved.Contains($candidate) -and (Test-PortAvailable -Port $candidate -BindAddress $bindAddress)) {
                $selected = $candidate; break
            }
        }
        if ($null -eq $selected) { throw "No available host port near $port for $service. Set $($variables[$service]) in .env." }
        Save-ServicePort -Variable $variables[$service] -Port $selected
        $reserved.Add($selected) | Out-Null
        Write-Host ("PORT CHANGED: {0} {1} -> {2}; saved in .env" -f $service,$port,$selected)
    }
}

function Show-ComposeDiagnostics([string[]]$Services) {
    # 실패한 컨테이너의 상태·준비 검사·앱 로그를 보여 준다. 환경변수/비밀번호는 조회하지 않는다.
    $report = New-Object 'System.Collections.Generic.List[string]'
    $report.Add('Docker startup output:' + [Environment]::NewLine + $script:LastDockerFailureOutput)
    $commands = @(
        ,(@('compose','ps','-a') + $Services)
        ,(@('compose','logs','--no-color','--tail','80') + $Services)
    )
    foreach ($command in $commands) {
        try {
            $output = Get-DockerText -DockerArgs $command
            Write-Host $output
            $report.Add(($command -join ' ') + [Environment]::NewLine + $output)
        } catch {
            # 진단 명령도 실패하더라도 최초 Compose 오류를 유지한다.
            Write-Warning $_.Exception.Message
            $report.Add($_.Exception.Message)
        }
    }
    try {
        $ids = Get-DockerText -DockerArgs (@('compose','ps','-a','-q') + $Services)
        foreach ($id in ($ids -split '\r?\n')) {
            if ([string]::IsNullOrWhiteSpace($id)) { continue }
            $state = Get-DockerText -DockerArgs @('inspect','--format','{{json .State}}',$id)
            Write-Host $state
            $report.Add('Container state: ' + $state)
        }
    } catch { Write-Warning $_.Exception.Message }
    $directory = Join-Path $projectRoot '.viz'
    New-Item -ItemType Directory -Path $directory -Force | Out-Null
    $target = Join-Path $directory ('deploy-failure-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + '.log')
    [IO.File]::WriteAllLines($target, $report.ToArray(), (New-Object Text.UTF8Encoding($false)))
    Write-Host ('Diagnostic log: ' + $target)
}

function Start-ComposeServices([string[]]$Services, [int]$WaitTimeout) {
    # 서비스 시작이 실패하면 원인 로그부터 보여 주고 원래 실패를 전달한다.
    try {
        Invoke-Docker -DockerArgs (@('compose','up','-d','--wait','--wait-timeout',[string]$WaitTimeout) + $Services) -CaptureFailureOutput
    } catch {
        $failure = $_
        Write-Host 'Compose startup failed. Service status, logs and health checks follow:'
        Show-ComposeDiagnostics -Services $Services
        throw $failure
    }
}

function Show-ServiceUrl([string]$Service, [string]$Port, [string]$Path = '') {
    # .env에서 포트를 바꿨을 때도 실제 공개 주소를 보여 준다.
    $published = Get-DockerText -DockerArgs @('compose','port',$Service,$Port)
    $match = [regex]::Match($published, ':(\d+)\s*$')
    if (-not $match.Success) { throw "Cannot find published port for $Service" }
    Write-Host ($Service + ': http://localhost:' + $match.Groups[1].Value + $Path)
}

Push-Location $projectRoot
$savedModelUri = [Environment]::GetEnvironmentVariable('MLFLOW_MODEL_URI','Process')
try {
    New-Item -ItemType Directory -Path 'data','conf/local' -Force | Out-Null
    $osType = Get-DockerOsType
    if ($osType -ne 'linux') { throw 'Switch Docker Desktop to Linux containers.' }
    $job = if ($Cpu) { 'ml-pipeline-cpu' } else { 'ml-pipeline' }
    Write-Host '[3/6] Checking Compose configuration and ports...'
    Invoke-Docker -DockerArgs @('compose','config','--quiet')
    Resolve-ServicePorts -Services @('mlflow','viz','editor')
    # SkipBuild도 설치 차단을 적용한다. 설치 환경 준비는 전용 BAT로만 수행한다.
    & (Join-Path $PSScriptRoot 'Build-Runtime.ps1') -CheckOnly -Cpu:$Cpu
    if (-not $SkipBuild) {
        Write-Host '[4/6] Reusing dependencies; building application code...'
        # 환경이 있으면 그대로 쓰고 코드만 빌드한다. 환경 변경은 전용 BAT로 적용한다.
        Invoke-Docker -DockerArgs @('compose','build','mlflow','viz','editor',$job)
    } else { Write-Host '[4/6] Build skipped; using existing application images.' }
    Write-Host '[5/6] Checking Python and training device...'
    # 이미지가 생성됐다는 메시지와 Python/GPU가 실제 동작한다는 사실을 구별한다.
    $probe = if ($Cpu) {
        "import sys,torch,mlflow; assert sys.version_info[:2]==(3,13); assert torch.version.cuda is None; print('Python',sys.version.split()[0],'MLflow',mlflow.__version__,'CPU',torch.__version__)"
    } else {
        "import sys,torch,mlflow; assert sys.version_info[:2]==(3,13); assert torch.cuda.is_available(), 'GPU unavailable'; x=torch.ones(2,device='cuda'); print('Python',sys.version.split()[0],'MLflow',mlflow.__version__,torch.cuda.get_device_name(0),(x+x).cpu().tolist())"
    }
    Invoke-Docker -DockerArgs @('compose','run','--rm','--no-deps',$job,'python','-c',$probe)
    Write-Host '[6/6] Starting MLflow, Viz and editor...'
    Start-ComposeServices -Services @('mlflow','viz','editor') -WaitTimeout 180
    if ($Workbench) {
        # 웹은 예약만 쓰고 실제 학습은 GPU/CPU 실행기가 담당한다.
        $worker = if ($Cpu) { 'worker-cpu' } else { 'worker' }
        # 장치를 전환할 때 이전 실행기를 내려 자동 선택이 옛 GPU 실행기로 가지 않게 한다.
        $oldWorker = if ($Cpu) { 'worker' } else { 'worker-cpu' }
        Invoke-Docker -DockerArgs @('compose','stop',$oldWorker)
        Write-Host 'Starting training worker...'
        Start-ComposeServices -Services @($worker) -WaitTimeout 180
        Show-ServiceUrl -Service 'editor' -Port '4141' -Path '/editor/workbench'
        if ($OpenBrowser) {
            $published = Get-DockerText -DockerArgs @('compose','port','editor','4141')
            $match = [regex]::Match($published, ':(\d+)\s*$')
            if (-not $match.Success) { throw 'Cannot determine workbench port.' }
            Start-Process ('http://localhost:' + $match.Groups[1].Value + '/editor/workbench')
        }
    }
    if ($ImportExisting) {
        # 재학습 없이 현재 결과·구성품을 함께 등록한다. 배포 별명은 바꾸지 않는다.
        Invoke-Docker -DockerArgs @('compose','run','--rm',$job,'python','-m','ml_pipeline.ops','import-current')
    }
    if ($Preview) {
        # 사용자가 시험 실행을 골랐을 때만 candidate를 사용한다. 정식 배포 champion과 구별한다.
        [Environment]::SetEnvironmentVariable('MLFLOW_MODEL_URI','models:/shi-semantic-cache@candidate','Process')
        $api = if ($Cpu) { 'api-cpu' } else { 'api' }
        Resolve-ServicePorts -Services @($api)
        Start-ComposeServices -Services @($api) -WaitTimeout 300
        Show-ServiceUrl -Service $api -Port '8000' -Path '/docs'
        Write-Host 'PREVIEW: candidate suggestions require human review; champion was not changed.'
    }
    Show-ServiceUrl -Service 'mlflow' -Port '5000'
    Show-ServiceUrl -Service 'editor' -Port '4141' -Path '/editor/eda'
    Show-ServiceUrl -Service 'viz' -Port '4141'
    Write-Host 'READY: future Kedro runs automatically record parameters, metrics, artifacts and model versions.'
} finally {
    [Environment]::SetEnvironmentVariable('MLFLOW_MODEL_URI',$savedModelUri,'Process')
    Pop-Location
}
