param(
    [string]$PythonPath,
    [int]$Port = 9004,
    [switch]$OpenBrowser,
    [switch]$DailyWorker,
    [switch]$PrepareDaily
)
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if (-not $PythonPath) {
    foreach ($candidate in @('.venv/Scripts/python.exe', '.tools/python/python.exe')) {
        $fullCandidate = Join-Path $projectRoot $candidate
        if (Test-Path -LiteralPath $fullCandidate) { $PythonPath = $fullCandidate; break }
    }
}
if (-not $PythonPath) { $PythonPath = (Get-Command python -ErrorAction Stop).Source }
$PythonPath = (Resolve-Path -LiteralPath $PythonPath).Path
$listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $Port)
try { $listener.Start() } finally { $listener.Stop() }
$pidFile = Join-Path $projectRoot 'instance/deci-web-process.json'
if (Test-Path -LiteralPath $pidFile) {
    $record = Get-Content -LiteralPath $pidFile -Raw | ConvertFrom-Json
    $running = Get-Process -Id $record.id -ErrorAction SilentlyContinue
    if ($running -and $running.StartTime.ToUniversalTime().ToString('o') -eq $record.started) {
        throw 'Web process is already running. Use deploy/stop.ps1 before restarting.'
    }
}
$logFolder = Join-Path $projectRoot 'instance/logs'
New-Item -ItemType Directory -Path $logFolder -Force | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$stdout = Join-Path $logFolder "web-$stamp.stdout.log"
$stderr = Join-Path $logFolder "web-$stamp.stderr.log"
$arguments = @('run_web.py', '--port', [string]$Port)
if ($DailyWorker) { $arguments += '--settle-daily' }
if ($PrepareDaily) { $arguments += '--prepare-daily' }
$process = Start-Process -FilePath $PythonPath -ArgumentList $arguments -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
@{ id = $process.Id; started = $process.StartTime.ToUniversalTime().ToString('o'); executable = $PythonPath; port = $Port } | ConvertTo-Json | Set-Content -LiteralPath $pidFile -Encoding UTF8
$url = "http://127.0.0.1:$Port"
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    if ($process.HasExited) { throw "Startup failed. See $stderr" }
    try {
        $response = Invoke-WebRequest -Uri "$url/health/live" -UseBasicParsing -TimeoutSec 1
        if ($response.StatusCode -eq 200) {
            Write-Output "Deci running: $url (PID $($process.Id))"
            Write-Output "Logs: $logFolder"
            if ($OpenBrowser) { Start-Process "$url" }
            exit 0
        }
    } catch { Start-Sleep -Milliseconds 300 }
}
throw "Startup health check timed out. See $stderr"
