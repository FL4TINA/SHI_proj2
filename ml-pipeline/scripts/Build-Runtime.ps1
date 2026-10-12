# 설치 환경을 준비하는 전용 도구. Start는 -CheckOnly로 검사만 하고 절대 설치하지 않는다.
# -Ensure는 이전 준비 명령 호환용이다. 환경 설치는 Build BAT를 직접 실행할 때 수행한다.
# 기본은 GPU+웹, -Cpu는 CPU+웹, -WebOnly는 웹만 준비한다.
[CmdletBinding()]
param([switch]$Cpu, [switch]$WebOnly, [switch]$Ensure, [switch]$CheckOnly, [switch]$Fresh,
      [switch]$ReuseOnly, [string]$TrainingSourceImage = "", [string]$WebSourceImage = "")
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$runtimeDocker = (Get-Command docker -ErrorAction Stop).Source
$runtimeRoot = Split-Path -Parent $PSScriptRoot
if ($CheckOnly -and $Fresh) { throw 'CheckOnly cannot install or rebuild environments.' }
if ($ReuseOnly -and ($CheckOnly -or $Fresh)) { throw 'ReuseOnly cannot be combined with CheckOnly or Fresh.' }

function Invoke-RuntimeDocker([string[]]$Arguments, [switch]$Capture, [switch]$AllowFailure) {
    # Docker 종료 코드를 직접 검사한다. 이미지가 없는 경우만 실패를 허용한다.
    $savedPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        if ($Capture) { $result = & $runtimeDocker @Arguments 2>&1 | Out-String }
        else { & $runtimeDocker @Arguments }
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $savedPreference }
    if ($code -ne 0) {
        if ($AllowFailure) { return $null }
        throw "Runtime Docker failed ($code): $($Arguments -join ' ')"
    }
    if ($Capture) { return $result.Trim() }
}

function Get-RuntimeHash([string]$RelativePath) {
    # Windows CRLF와 Linux LF를 같은 파일로 취급한다.
    $content = [IO.File]::ReadAllText((Join-Path $runtimeRoot $RelativePath)).Replace("`r`n", "`n")
    $hasher = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes($content)))).Replace('-', '').ToLowerInvariant() }
    finally { $hasher.Dispose() }
}

Push-Location $runtimeRoot
try {
    # .env를 직접 실행하지 않고 Compose가 해석한 이미지·빌드 인자만 메모리에서 읽는다.
    $config = (Invoke-RuntimeDocker -Arguments @('compose','--profile','*','config','--format','json') -Capture) | ConvertFrom-Json
    $definitions = @(@{Service='viz'; Kind='web'; Key='WEB_RUNTIME_IMAGE'; Lock='requirements/requirements-web.lock.txt'})
    if (-not $WebOnly) {
        $job = if ($Cpu) { 'ml-pipeline-cpu' } else { 'ml-pipeline' }
        $definitions += @{Service=$job; Kind='training'; Key='TRAINING_RUNTIME_IMAGE'; Lock='requirements/requirements-training.lock.txt'}
    }
    foreach ($definition in $definitions) {
        $service = $config.services.PSObject.Properties[$definition.Service].Value
        $runtimeProperties = $service.build.args
        $image = [string]$runtimeProperties.PSObject.Properties[$definition.Key].Value
        $labels = [ordered]@{'io.shi.runtime.kind'=$definition.Kind; 'io.shi.runtime.lock'=(Get-RuntimeHash $definition.Lock); 'io.shi.runtime.recipe'=(Get-RuntimeHash 'docker/Dockerfile.runtime')}
        $buildArgs = @('--build-arg',('RUNTIME_LOCK=' + $labels['io.shi.runtime.lock']), '--build-arg',('RUNTIME_RECIPE=' + $labels['io.shi.runtime.recipe']))
        if ($definition.Kind -eq 'training') {
            foreach ($pair in @(@('TORCH_VERSION','torch'), @('TORCH_INDEX_URL','index'), @('CUDA_REQUIRED','cuda'))) {
                $value = [string]$runtimeProperties.PSObject.Properties[$pair[0]].Value
                $labels['io.shi.runtime.' + $pair[1]] = $value
                $buildArgs += @('--build-arg', ($pair[0] + '=' + $value))
            }
        }
        $inspection = Invoke-RuntimeDocker -Arguments @('image','inspect','--format','{{json .Config.Labels}}',$image) -Capture -AllowFailure
        # Start 경로에서는 검사만 한다. 없는 환경의 자동 설치·가져오기도 실행하지 않는다.
        if ($CheckOnly -and $null -eq $inspection) {
            $button = if ($Cpu) { 'Build-CPU.bat' } else { 'Build-CUDA.bat' }; if ($definition.Kind -eq 'web') { $button += ' -WebOnly' }
            throw "Environment missing: $image. Run $button explicitly, then Start-Workbench. No packages were downloaded."
        }
        if ($null -ne $inspection -and -not $Fresh) {
            $actual = $inspection | ConvertFrom-Json
            $matches = $true
            foreach ($key in $labels.Keys) {
                $property = if ($null -ne $actual) { $actual.PSObject.Properties[$key] } else { $null }
                if ($null -eq $property -or [string]$property.Value -ne [string]$labels[$key]) { $matches = $false }
            }
            if ($matches) {
                Write-Host "ENV REUSED: $image (no dependency installation)"
                continue
            }
            if ($Ensure -or $CheckOnly) {
                $button = if ($Cpu) { 'Build-CPU.bat' } else { 'Build-CUDA.bat' }; if ($definition.Kind -eq 'web') { $button += ' -WebOnly' }
                throw "Environment changed: $image. Run $button, then Start-Workbench. No packages were downloaded."
            }
        }
        # 최초 분리 시 이미 쓰던 앱을 검사해 환경으로 재사용한다. 데이터·컨테이너는 건드리지 않는다.
        $existing = [string]$service.image
        if ($definition.Kind -eq 'training' -and $TrainingSourceImage) { $existing = $TrainingSourceImage }
        if ($definition.Kind -eq 'web' -and $WebSourceImage) { $existing = $WebSourceImage }
        $old = if (($null -eq $inspection -or $ReuseOnly) -and -not $Fresh) { Invoke-RuntimeDocker -Arguments @('image','inspect',$existing) -Capture -AllowFailure } else { $null }
        $canReuse = $false
        if ($null -ne $old) {
            $torchVersion = if ($definition.Kind -eq 'training') { [string]$runtimeProperties.TORCH_VERSION } else { '' }
            $wheel = if ($definition.Kind -eq 'training') { ([string]$runtimeProperties.TORCH_INDEX_URL -split '/')[-1] } else { '' }
            # 같은 Python·정확한 설치 목록·setuptools·Torch wheel인 경우만 가져온다.
            $probe = "import sys,hashlib,pathlib,importlib.metadata as m; assert sys.version_info[:2]==(3,13); p=pathlib.Path('/app')/sys.argv[1]; assert hashlib.sha256(p.read_bytes().replace(b'\r\n',b'\n')).hexdigest()==sys.argv[2]; pins=[line.strip().split('==',1) for line in p.read_text().splitlines() if line.strip() and not line.lstrip().startswith('#')]; assert all(m.version(n).split('+')[0]==v for n,v in pins); assert m.version('setuptools')=='81.0.0'; v=sys.argv[3] if len(sys.argv)>3 else ''; w=sys.argv[4] if len(sys.argv)>4 else ''; t=__import__('torch') if v else None; assert not v or (t.__version__.split('+')[0]==v and t.__version__.split('+')[-1]==w)"
            $check = Invoke-RuntimeDocker -Arguments @('run','--rm','--pull=never','--network','none','--entrypoint','python',$existing,'-c',$probe,$definition.Lock,$labels['io.shi.runtime.lock'],$torchVersion,$wheel) -Capture -AllowFailure
            $canReuse = $null -ne $check
        }
        if ($canReuse) {
            Write-Host "ENV IMPORT: $existing -> $image (existing packages, no download)"
            Invoke-RuntimeDocker -Arguments (@('build','--pull=false','--network','none','-f','docker/Dockerfile.runtime-import','-t',$image,'--build-arg',('EXISTING_IMAGE=' + $existing),'--build-arg',('RUNTIME_KIND=' + $definition.Kind)) + $buildArgs + @('.'))
        } else {
            if ($ReuseOnly) {
                throw "Cannot reuse $existing for ${image}: source image is missing or Python/package/Torch versions do not match. No packages were installed or downloaded."
            }
            # 기존 CUDA 설정은 그대로면 설치된 Torch를 기반으로 다른 패키지만 갱신한다.
            $target = $definition.Kind
            if ($null -ne $inspection -and -not $Fresh -and $definition.Kind -eq 'training') {
                $actual = $inspection | ConvertFrom-Json
                $matches = $null -ne $actual
                foreach ($key in @('io.shi.runtime.kind','io.shi.runtime.recipe','io.shi.runtime.torch','io.shi.runtime.index','io.shi.runtime.cuda')) {
                    $property = if ($null -ne $actual) { $actual.PSObject.Properties[$key] } else { $null }
                    if ($null -eq $property -or [string]$property.Value -ne [string]$labels[$key]) { $matches = $false }
                }
                if ($matches) {
                    $target = 'training-update'
                    $buildArgs += @('--build-arg', ('TRAINING_ENV_BASE=' + $image))
                    Write-Host 'CUDA REUSED: updating other training packages only'
                }
            }
            Write-Host "ENV BUILD: $image (first installation or explicit environment update)"
            Invoke-RuntimeDocker -Arguments (@('build','-f','docker/Dockerfile.runtime','--target',$target,'-t',$image) + $buildArgs + @('.'))
        }
    }
} finally { Pop-Location }
