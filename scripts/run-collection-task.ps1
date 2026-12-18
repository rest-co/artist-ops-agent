<#
    Windows 작업 스케줄러가 호출하는 래퍼.

    저전력 대기에서 막 깨어난 직후에는 Docker 엔진이 아직 응답하지 않는다.
    그래서 바로 실행하지 않고 엔진과 컨테이너가 준비될 때까지 기다린 뒤 호출한다.

    사용법:
        powershell -ExecutionPolicy Bypass -File run-collection-task.ps1 -Task news
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("news", "youtube", "mail")]
    [string]$Task,

    [int]$ReadyTimeoutSeconds = 300,

    # 앞선 수집이 이만큼 안에 안 끝나면 포기한다. 뉴스 수집은 요약 때문에
    # 십 분을 넘기기도 해서 넉넉히 잡는다.
    [int]$LockTimeoutSeconds = 1800,

    # 수집 자체가 이만큼 안에 안 끝나면 끊는다. 엔진이 반쯤 죽으면 docker exec가
    # 오류도 없이 영원히 기다려서, 2026-11-28에 47분을 침묵하다 메일이 빠졌다.
    [int]$RunTimeoutSeconds = 3600,

    # 프록시가 살아날 때까지 기다리는 시간. 저전력 대기에서 깨어난 직후에는
    # 프로세스가 떠 있어도 응답을 못 한다. 90초로는 모자랐다(2026-12-03).
    [int]$ProxyTimeoutSeconds = 300
)

# "Stop"으로 두면 안 된다. PowerShell 5.1은 native 명령(docker, wsl)이 stderr에
# 한 줄이라도 쓰면 `2>$null`로 버려도 그걸 오류로 감싸고, "Stop"에서는 스크립트가
# 로그 없이 그 자리에서 끝난다. Docker가 고장 나면 `docker ps`가 stderr를 쓰므로,
# 복구 코드에 닿기도 전에 죽었다(2026-08-29 ~ 09-22, 복구 로그 0줄).
# 실패는 각 단계가 반환값과 exit code로 직접 확인한다.
$ErrorActionPreference = "Continue"
$container = "artist-operations-agent-api-1"

$logDir = Join-Path $env:LOCALAPPDATA "artist-ops-agent"
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir -Force | Out-Null }
$logFile = Join-Path $logDir "task-$Task.log"

function Write-Log($message) {
    $line = "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $message
    Add-Content -Path $logFile -Value $line -Encoding UTF8
}

Write-Log "=== $Task 수집 시작 ==="

function Invoke-DockerQuietly([string]$arguments, [int]$timeoutMs) {
    # 엔진이 멈추면 docker가 오류도 없이 끝없이 기다린다(2026-09-22 확인).
    # 시간 안에 답이 없으면 고장으로 보고 복구로 넘긴다.
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = "docker"
    $info.Arguments = $arguments
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    try { $p = [System.Diagnostics.Process]::Start($info) } catch { return $false }
    if (-not $p.WaitForExit($timeoutMs)) {
        try { $p.Kill() } catch {}
        return $false
    }
    return ($p.ExitCode -eq 0)
}

function Test-DockerEngine { Invoke-DockerQuietly "ps -q" 15000 }

function Test-DockerContainer {
    # `docker ps`는 엔진이 반쯤 죽어도 답한다. 읽기만 하는 명령은 살아 있고
    # 컨테이너를 건드리는 명령만 멈추는 상태가 있다(2026-11-28). 그래서 실제로
    # 쓸 경로(docker exec)로 한 번 찔러본다.
    Invoke-DockerQuietly "exec $container true" 30000
}

function Get-DockerDesktopPath {
    # 설치 경로가 사용자마다 다르므로 docker CLI 위치에서 거꾸로 찾는다.
    $cli = (Get-Command docker -ErrorAction SilentlyContinue).Source
    if ($cli) {
        $root = Split-Path (Split-Path (Split-Path $cli))
        $exe = Join-Path $root "Docker Desktop.exe"
        if (Test-Path $exe) { return $exe }
    }
    $keys = @(
        "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*",
        "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*"
    )
    $entry = Get-ItemProperty $keys -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -eq "Docker Desktop" -and $_.InstallLocation } |
        Select-Object -First 1
    if ($entry) {
        $exe = Join-Path $entry.InstallLocation "Docker Desktop.exe"
        if (Test-Path $exe) { return $exe }
    }
    return $null
}

# 1. Docker 엔진 준비. 응답이 없으면 Docker Desktop을 직접 띄운다.
if (-not (Test-DockerEngine)) {
    $exe = Get-DockerDesktopPath
    if ($exe) {
        Write-Log "Docker 엔진 응답 없음 - Docker Desktop 시작: $exe"
        Start-Process $exe | Out-Null
    } else {
        Write-Log "경고: Docker Desktop 실행 파일을 찾지 못함. 엔진이 살아나기만 기다립니다"
    }
}

function Wait-DockerEngine([int]$seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-DockerEngine) { return $true }
        Start-Sleep -Seconds 10
    }
    return $false
}

function Reset-DockerStack {
    # 저전력 대기를 반복하면 엔진이 살아 있는 채로 응답만 못 하는 상태가 된다.
    # 다시 실행해도 안 풀리므로 VM까지 내렸다가 올린다.
    Write-Log "Docker와 WSL을 완전히 내렸다가 다시 올립니다"
    Get-Process "Docker Desktop", "com.docker.backend", "com.docker.build" -ErrorAction SilentlyContinue |
        ForEach-Object { try { Stop-Process -Id $_.Id -Force -ErrorAction Stop } catch {} }
    Start-Sleep -Seconds 5
    & wsl.exe --shutdown 2>&1 | Out-Null
    Start-Sleep -Seconds 8

    $exe = Get-DockerDesktopPath
    if (-not $exe) { return $false }
    Start-Process $exe | Out-Null
    return (Wait-DockerEngine $ReadyTimeoutSeconds)
}

$engineReady = Wait-DockerEngine $ReadyTimeoutSeconds
if (-not $engineReady) { $engineReady = Reset-DockerStack }

if (-not $engineReady) {
    Write-Log "실패: Docker 엔진을 복구하지 못했습니다"
    exit 1
}
Write-Log "Docker 엔진 준비됨"

# 1-b. 요약과 분석에 쓰는 OpenAI 호환 프록시 확인. 없으면 띄운다.
function Get-ProxyModel {
    # 래퍼는 .env 를 읽지 않으므로 모델명만 꺼내 쓴다.
    $envFile = Join-Path (Split-Path -Parent $PSScriptRoot) ".env"
    if (Test-Path $envFile) {
        $line = Get-Content $envFile -Encoding UTF8 | Where-Object { $_ -match '^\s*OPENAI_COMPATIBLE_MODEL\s*=' } | Select-Object -First 1
        if ($line) { return ($line -split '=', 2)[1].Trim().Trim('"').Trim("'") }
    }
    return $null
}

function Test-OAuthProxy {
    # /v1/models 는 프록시가 뜨는 중에도 200을 돌려준다. 2026-10-25에 이 확인을
    # 통과한 뒤 요약 단계에서 Connection refused 가 나 수집이 실패했다. 그래서
    # 실제로 쓰는 경로(/v1/chat/completions)로 한 번 물어본다.
    $model = Get-ProxyModel
    if (-not $model) {
        try {
            $r = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:10531/v1/models" -TimeoutSec 4
            return ($r.StatusCode -eq 200)
        } catch { return $false }
    }
    $body = @{ model = $model; messages = @(@{ role = "user"; content = "ping" }); max_tokens = 16 } | ConvertTo-Json -Depth 5 -Compress
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:10531/v1/chat/completions" `
            -Method Post -ContentType "application/json" -Body $body -TimeoutSec 20
        return ($r.StatusCode -eq 200)
    } catch { return $false }
}

function Start-OAuthProxy {
    try {
        # npx는 .cmd 라 cmd를 거쳐야 한다. -Wait는 쓰지 않는다. --detach가 콘솔을
        # 놓지 않으면 영원히 기다린다. 준비 여부는 endpoint로 확인한다.
        Start-Process -FilePath "cmd.exe" -ArgumentList @("/c", "npx openai-oauth --detach") -WindowStyle Hidden -ErrorAction Stop
    } catch {
        Write-Log "경고: 프록시 시작 명령 실패 - $($_.Exception.Message)"
    }
}

function Wait-OAuthProxy([int]$seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-OAuthProxy) { return $true }
        Start-Sleep -Seconds 5
    }
    return (Test-OAuthProxy)
}

function Stop-StaleProxy {
    # 10531 을 듣고 있는 프로세스만 끊는다. node 를 통째로 죽이면 관계 없는
    # 것까지 같이 간다. 소유자를 못 찾으면 아무것도 하지 않는다.
    $owners = @()
    try {
        $owners = @(Get-NetTCPConnection -LocalPort 10531 -State Listen -ErrorAction Stop |
                    Select-Object -ExpandProperty OwningProcess -Unique)
    } catch {
        Write-Log "경고: 10531 을 듣는 프로세스를 찾지 못했습니다 - $($_.Exception.Message)"
        return $false
    }
    if (-not $owners) {
        Write-Log "10531 을 듣는 프로세스가 없습니다. 프록시가 아예 떠 있지 않습니다"
        return $false
    }
    foreach ($owner in $owners) {
        Write-Log "응답 없는 프록시를 끊습니다 (PID $owner)"
        try { Stop-Process -Id $owner -Force -ErrorAction Stop } catch {
            Write-Log "경고: PID $owner 를 끊지 못했습니다 - $($_.Exception.Message)"
        }
    }
    Start-Sleep -Seconds 3
    return $true
}

$needsProxy = ($Task -ne "mail")   # 메일 발송은 모델을 쓰지 않는다

if ($needsProxy -and -not (Test-OAuthProxy)) {
    Write-Log "OAuth 프록시 응답 없음 - 시작합니다"
    Start-OAuthProxy
    if (-not (Wait-OAuthProxy $ProxyTimeoutSeconds)) {
        # 저전력 대기에서 깨어나면 프로세스는 떠 있는데 응답만 못 한다. 그 위에
        # 하나 더 띄워도 포트가 이미 잡혀 있어 소용이 없다. Docker 엔진과 같은
        # 모양으로, 끊고 다시 올린다(2026-12-03).
        Write-Log "프록시가 $ProxyTimeoutSeconds 초 안에 응답하지 않습니다 - 끊고 다시 올립니다"
        if (Stop-StaleProxy) {
            Start-OAuthProxy
            $null = Wait-OAuthProxy $ProxyTimeoutSeconds
        }
    }
}
if (-not $needsProxy) {
    Write-Log "메일 작업이므로 OAuth 프록시는 건너뜁니다"
} elseif (Test-OAuthProxy) {
    Write-Log "OAuth 프록시 준비됨"
} else {
    Write-Log "실패: 끊고 다시 올린 뒤에도 OAuth 프록시가 응답하지 않습니다. 'npx openai-oauth login'이 유효한지 확인하세요"
    exit 1
}

# 2. 컨테이너가 멈춰 있으면 올린다
function Start-ApiContainer {
    $state = (docker inspect $container --format "{{.State.Running}}" 2>$null)
    if ($state -ne "true") {
        Write-Log "컨테이너가 정지 상태여서 시작합니다"
        docker start $container > $null 2>&1
        Start-Sleep -Seconds 15
    }
}

Start-ApiContainer

# 2-b. 컨테이너에 명령이 실제로 닿는지 확인한다.
# 2026-11-28에 엔진 확인(docker ps)은 통과했는데 docker exec가 멈춰, 수집이
# 47분을 침묵하다 실패하고 그날 메일이 빠졌다. 엔진이 답하는 것과 컨테이너가
# 일하는 것은 다른 이야기다.
if (-not (Test-DockerContainer)) {
    Write-Log "컨테이너 명령이 응답하지 않습니다"
    if (-not (Reset-DockerStack)) {
        Write-Log "실패: Docker 엔진을 복구하지 못했습니다"
        exit 1
    }
    Start-ApiContainer
    if (-not (Test-DockerContainer)) {
        Write-Log "실패: 복구 뒤에도 컨테이너가 명령에 응답하지 않습니다"
        exit 1
    }
}
Write-Log "컨테이너 준비됨"

# 3. 다른 수집 작업이 끝나기를 기다린다.
# PC가 저전력 대기에서 깨어나면 밀린 작업 셋(뉴스·메일·YouTube)이 한꺼번에
# 시작해 SQLite 쓰기가 서로 막는다. 작업 스케줄러는 같은 작업의 중복 실행만
# 막을 뿐, 서로 다른 작업끼리는 막지 못한다.
function New-CollectionMutex {
    # Global\ 은 세션을 넘어 걸린다(예약 실행과 손으로 돌리는 실행이 다른
    # 세션일 수 있다). 권한이 없어 못 만들면 같은 세션 안에서라도 막는다.
    foreach ($name in @("Global\ArtistOpsCollection", "Local\ArtistOpsCollection")) {
        try { return New-Object System.Threading.Mutex($false, $name) } catch {}
    }
    return $null
}

$mutex = New-CollectionMutex
$held = $false
if ($mutex) {
    try {
        $held = $mutex.WaitOne([TimeSpan]::FromSeconds($LockTimeoutSeconds))
    } catch [System.Threading.AbandonedMutexException] {
        # 앞 작업이 잠금을 쥔 채 죽었다. 잠금은 이미 우리 것이다.
        Write-Log "앞선 작업이 잠금을 남기고 끝났습니다 - 이어서 실행합니다"
        $held = $true
    }
    if (-not $held) {
        Write-Log "실패: 다른 수집이 $LockTimeoutSeconds 초 안에 끝나지 않았습니다"
        exit 1
    }
} else {
    Write-Log "경고: 잠금을 만들지 못했습니다. 동시 실행을 막지 못한 채 진행합니다"
}

try {

# 4. 수집 실행
# 수집 로그를 파일로 받으려고 Start-Process로 표준 출력과 오류를 따로 받는다.
$outFile = [System.IO.Path]::GetTempFileName()
$errFile = [System.IO.Path]::GetTempFileName()
$dockerArgs = @(
    "exec",
    "-e", "PYTHONIOENCODING=utf-8",
    "-e", "PYTHONPATH=/app",
    "-w", "/app",
    $container,
    "python", "scripts/run_collection.py", $Task
)
$proc = Start-Process -FilePath "docker" -ArgumentList $dockerArgs -NoNewWindow -PassThru `
    -RedirectStandardOutput $outFile -RedirectStandardError $errFile
# -Wait 를 쓰면 엔진이 멈췄을 때 영원히 기다린다. 직접 기다리고 시간을 끊는다.
# Handle 을 한 번 읽어둬야 PowerShell 5.1에서 WaitForExit/ExitCode 가 동작한다.
try { $null = $proc.Handle } catch {}
if ($proc.WaitForExit($RunTimeoutSeconds * 1000)) {
    $code = $proc.ExitCode
} else {
    # 컨테이너 안의 python 은 계속 돌 수 있다. 세 시간 넘은 running 은 다음
    # 수집이 실패로 넘긴다(ADR-0027).
    try { $proc.Kill() } catch {}
    Write-Log "실패: 수집이 $RunTimeoutSeconds 초 안에 끝나지 않아 끊었습니다"
    $code = 1
}

foreach ($file in @($outFile, $errFile)) {
    foreach ($line in (Get-Content $file -Encoding UTF8 -ErrorAction SilentlyContinue)) {
        if ($line.Trim()) { Write-Log $line }
    }
    Remove-Item $file -Force -ErrorAction SilentlyContinue
}
Write-Log "=== $Task 수집 종료 (exit=$code) ==="
exit $code

}
finally {
    if ($held) { $mutex.ReleaseMutex() }
    if ($mutex) { $mutex.Dispose() }
}
