$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$pidFile = Join-Path $projectRoot 'instance/deyan-web-process.json'
if (-not (Test-Path -LiteralPath $pidFile)) { Write-Output 'No recorded web process.'; exit 0 }
$record = Get-Content -LiteralPath $pidFile -Raw | ConvertFrom-Json
$process = Get-Process -Id $record.id -ErrorAction SilentlyContinue
if ($process) {
    if ($process.StartTime.ToUniversalTime().ToString('o') -ne $record.started -or $process.Path -ne $record.executable) {
        throw 'Process identity changed; refusing to stop a different process.'
    }
    $process.Kill()
    $process.WaitForExit(5000) | Out-Null
    Write-Output "Stopped web process $($process.Id)."
}
Remove-Item -LiteralPath $pidFile
