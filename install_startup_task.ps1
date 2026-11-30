$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonW = Join-Path $ProjectDir ".venv\Scripts\pythonw.exe"
$MainPy = Join-Path $ProjectDir "main.py"
$TaskName = "YTClipAutomation"

$Action = New-ScheduledTaskAction `
    -Execute $PythonW `
    -Argument "`"$MainPy`" --watch" `
    -WorkingDirectory $ProjectDir

$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Watches Clipie folder, adds AI hooks with FFmpeg, and uploads to YouTube." `
    -Force | Out-Null

Write-Host "Registered Windows Startup Task '$TaskName'. It will start automatically at login." -ForegroundColor Green
Write-Host "To start it right now: Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "To remove it later:   Unregister-ScheduledTask -TaskName '$TaskName' -Confirm:`$false"
