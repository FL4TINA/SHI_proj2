# 루트 .env에서 비밀 값 6개만 읽어 Secret semcache-secrets를 만든다 (이미 있으면 바꾼다).
# 비밀 값을 파일로 남기지 않고, Git에도 올리지 않는다.
# 실행 (Windows PowerShell, 저장소 루트): powershell -ExecutionPolicy Bypass -File k8s\make-secret.ps1
$ErrorActionPreference = 'Stop'
$keys = 'OPENAI_API_KEY', 'POSTGRES_PASSWORD', 'MODEL_ADMIN_TOKEN', 'SITE_USER', 'SITE_PASSWORD', 'PUBLIC_TOKEN_SECRET'
$envFile = Join-Path $PSScriptRoot '..\.env'
if (-not (Test-Path $envFile)) { throw ".env가 없습니다: $envFile (.env.example을 복사해 만드세요)" }

$values = @{}
foreach ($line in Get-Content $envFile -Encoding UTF8) {
    if ($line -match '^\s*([A-Z_]+)\s*=(.*)$' -and $keys -contains $Matches[1]) {
        $values[$Matches[1]] = $Matches[2].Trim()
    }
}
$arguments = foreach ($key in $keys) { "--from-literal=$key=$($values[$key])" }  # 없는 값은 빈 값

kubectl -n semcache create secret generic semcache-secrets @arguments --dry-run=client -o yaml | kubectl apply -f -
foreach ($key in $keys) {
    $state = if ($values[$key]) { '값 있음' } else { '비어 있음' }
    Write-Host "  $key : $state"
}
