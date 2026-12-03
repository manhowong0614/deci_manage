param(
    [Parameter(Mandatory=$true)][string]$Plan,
    [Parameter(Mandatory=$true)][string]$Clips,
    [ValidateRange(0, 10)][int]$VoiceIndex = 0,
    [ValidateRange(-5, 5)][int]$Rate = -1
)
$ErrorActionPreference = 'Stop'
$manifest = Get-Content -LiteralPath $Plan -Raw -Encoding UTF8 | ConvertFrom-Json
$patterns = @{
    'textbook-h04-1' = "^[A-Za-z][A-Za-z '-]{1,34}$"
    'textbook-h05-1' = "^[A-Za-z][A-Za-z ,.!?'-]{9,179}$"
    'textbook-seven-1' = "^[A-Za-z][A-Za-z ,.!?'-]{1,179}$"
    'textbook-depth-audio-1' = "^[A-Za-z][A-Za-z ,.!?'-]{1,179}$"
    'textbook-h03-depth-1' = "^[A-Za-z][A-Za-z ,.!?'-]{1,179}$"
    'textbook-h01-depth-1' = "^[A-Za-z][A-Za-z '-]{1,28}$"
    'textbook-visual-depth-1' = "^[A-Za-z][A-Za-z ,.!?'-]{1,179}$"
    'textbook-reviewed-writing-1' = "^[A-Za-z][A-Za-z '-]{1,46}$"
}
$speechPattern = $patterns[[string]$manifest.format]
if (-not $speechPattern) { throw 'Invalid textbook audio plan.' }
New-Item -ItemType Directory -Path $Clips -Force | Out-Null
$clipsPath = (Resolve-Path -LiteralPath $Clips).Path
$voice = New-Object -ComObject SAPI.SpVoice
$voices = @($voice.GetVoices('Language=409'))
if ($voices.Count -lt 1) { throw 'No local English (US) SAPI voice installed.' }
$voice.Voice = $voices[[Math]::Min($VoiceIndex, $voices.Count - 1)]
$voice.Rate = $Rate
$done = 0
foreach ($job in $manifest.jobs) {
    if ($job.id -notmatch '^[a-f0-9]{24}$' -or $job.text -notmatch $speechPattern) {
        throw 'Unexpected speech job.'
    }
    $target = Join-Path $clipsPath ($job.id + '.wav')
    if ((Test-Path -LiteralPath $target) -and (Get-Item -LiteralPath $target).Length -gt 1024) { continue }
    $partial = $target + '.partial'
    $stream = New-Object -ComObject SAPI.SpFileStream
    $stream.Open($partial, 3, $false)
    try {
        $voice.AudioOutputStream = $stream
        [void]$voice.Speak([string]$job.text, 0)
    } finally {
        $stream.Close()
        [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($stream)
    }
    Move-Item -LiteralPath $partial -Destination $target -Force
    $done++
    if ($done % 100 -eq 0) { Write-Output ("Rendered " + $done + " clips") }
}
Write-Output ("Rendered " + $done + " new clips")
