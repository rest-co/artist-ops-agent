$ErrorActionPreference = "Stop"

Set-Location (Split-Path -Parent $PSScriptRoot)

Write-Host "[1/4] OpenAI OAuth 프록시 상태 확인..."
$oauthRunning = $false
try {
    npx openai-oauth status *> $null
    $oauthRunning = ($LASTEXITCODE -eq 0)
} catch {
    $oauthRunning = $false
}

if (-not $oauthRunning) {
    Write-Host "[2/4] OAuth 프록시 시작..."
    npx openai-oauth --detach
} else {
    Write-Host "[2/4] OAuth 프록시가 이미 실행 중입니다."
}

Write-Host "[3/4] OAuth 프록시 API 확인..."
$ready = $false
for ($i = 0; $i -lt 15; $i++) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:10531/v1/models" -TimeoutSec 3
        if ($response.StatusCode -eq 200) {
            $ready = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 2
    }
}
if (-not $ready) {
    throw "OAuth 프록시가 http://127.0.0.1:10531/v1/models 에서 응답하지 않습니다. 먼저 npx openai-oauth login 을 완료했는지 확인하세요."
}

Write-Host "[4/4] Docker API 빌드 및 시작..."
docker compose up -d --build

Start-Sleep -Seconds 3
$health = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8000/health" -TimeoutSec 10
if ($health.StatusCode -ne 200) {
    throw "Docker API가 /health에 정상 응답하지 않습니다. docker compose logs --tail=100 api 로 로그를 확인하세요."
}

Write-Host "완료: Docker API와 OpenAI OAuth 프록시가 실행 중입니다."
Write-Host "웹: http://127.0.0.1:8000"
Write-Host "뉴스: http://127.0.0.1:8000/news"
Write-Host "상태: http://127.0.0.1:8000/health"
