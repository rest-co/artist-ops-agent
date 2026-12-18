<#
    run-collection-task.ps1 의 시간 끊기가 실제로 동작하는지 본다.

    Docker 없이 돌아간다. 확인하는 것은 두 가지다.
      1. 래퍼가 문법 오류 없이 읽히는가
      2. Start-Process -PassThru + WaitForExit(ms) 가 PowerShell 5.1에서
         끝난 프로세스의 exit code 를 주고, 안 끝난 프로세스는 끊는가

    두 번째가 핵심이다. -Wait 없이 받은 Process 객체는 Handle 을 먼저 읽지
    않으면 WaitForExit/ExitCode 가 동작하지 않는다.

    사용법:
        powershell -ExecutionPolicy Bypass -File scripts\check-wrapper-timeout.ps1
#>
$ErrorActionPreference = "Stop"

$wrapper = Join-Path $PSScriptRoot "run-collection-task.ps1"
$errors = $null
[System.Management.Automation.Language.Parser]::ParseFile($wrapper, [ref]$null, [ref]$errors) | Out-Null
if ($errors.Count -gt 0) { throw "래퍼 문법 오류: $($errors[0].Message)" }

function Start-Probe([string]$arguments) {
    $p = Start-Process -FilePath "cmd.exe" -ArgumentList $arguments -NoNewWindow -PassThru
    try { $null = $p.Handle } catch {}
    return $p
}

# 1. 금방 끝나는 프로세스: exit code 가 그대로 와야 한다.
$fast = Start-Probe "/c exit 7"
if (-not $fast.WaitForExit(10000)) { throw "금방 끝나는 프로세스를 기다리지 못했다" }
if ($fast.ExitCode -ne 7) { throw "exit code 를 못 읽었다: $($fast.ExitCode)" }

# 2. 오래 걸리는 프로세스: 시간 안에 못 끝났다고 답하고, 끊으면 죽어야 한다.
# pause 는 쓸 수 없다. 표준 입력이 없는 채로 돌면 바로 끝난다.
$slow = Start-Probe "/c ping -n 30 127.0.0.1 > nul"
if ($slow.WaitForExit(2000)) { throw "안 끝나는 프로세스가 끝났다고 나왔다" }
$slow.Kill()
if (-not $slow.WaitForExit(10000)) { throw "끊었는데 죽지 않았다" }

Write-Host "통과: 래퍼 문법 OK, 시간 끊기 OK"
