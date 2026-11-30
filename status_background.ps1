$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$LockFile = Join-Path $ProjectDir "automation.lock"
$LogFile = Join-Path $ProjectDir "logs\automation.log"

$Running = $false
if (Test-Path $LockFile) {
    $PidText = (Get-Content $LockFile -ErrorAction SilentlyContinue | Select-Object -First 1).Trim()
    if ($PidText -match '^\d+$') {
        $Proc = Get-Process -Id ([int]$PidText) -ErrorAction SilentlyContinue
        if ($Proc) {
            $Running = $true
            Write-Host "Status: RUNNING (PID: $PidText)" -ForegroundColor Green
        }
    }
}

if (-not $Running) {
    Write-Host "Status: STOPPED" -ForegroundColor Yellow
}

if (Test-Path $LogFile) {
    Write-Host "`n--- Recent Log ($LogFile) ---" -ForegroundColor Cyan
    Get-Content $LogFile -Tail 20
} else {
    Write-Host "No log file yet."
}
