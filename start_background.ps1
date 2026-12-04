$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonW = Join-Path $ProjectDir ".venv\Scripts\pythonw.exe"
$MainPy = Join-Path $ProjectDir "main.py"
$LockFile = Join-Path $ProjectDir "automation.lock"
$LogFile = Join-Path $ProjectDir "logs\automation.log"

if (Test-Path $LockFile) {
    $ExistingPid = (Get-Content $LockFile -ErrorAction SilentlyContinue | Select-Object -First 1).Trim()
    if ($ExistingPid -match '^\d+$') {
        $Proc = Get-Process -Id ([int]$ExistingPid) -ErrorAction SilentlyContinue
        if ($Proc) {
            Write-Host "YouTube automation is already running in the background (PID: $ExistingPid)." -ForegroundColor Yellow
            exit 0
        }
    }
}

$Process = Start-Process -FilePath $PythonW `
    -ArgumentList "`"$MainPy`"" `
    -WorkingDirectory $ProjectDir `
    -WindowStyle Hidden `
    -PassThru

Write-Host "Started YouTube automation in background (PID: $($Process.Id)). It will stop automatically once all clips are done." -ForegroundColor Green
Write-Host "Logs: $LogFile"
