$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$LockFile = Join-Path $ProjectDir "automation.lock"

if (-not (Test-Path $LockFile)) {
    Write-Host "No running background watcher found (automation.lock missing)." -ForegroundColor Yellow
    exit 0
}

$PidText = (Get-Content $LockFile -ErrorAction SilentlyContinue | Select-Object -First 1).Trim()
if ($PidText -match '^\d+$') {
    $TargetPid = [int]$PidText
    $Proc = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue
    if ($Proc) {
        Stop-Process -Id $TargetPid -Force
        Write-Host "Stopped background watcher (PID: $TargetPid)." -ForegroundColor Green
    } else {
        Write-Host "Process $TargetPid is no longer running." -ForegroundColor Yellow
    }
}

Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
