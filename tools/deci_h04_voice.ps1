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
$python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = 'python' }
$format = New-Object -ComObject SAPI.SpAudioFormat
$format.Type = 22  # 22,050 Hz, 16-bit mono PCM
$manifest.jobs | ForEach-Object {
    $job = $_
    if ($job.id -cnotmatch '^[a-f0-9]{24}$' -or $job.text -notmatch $speechPattern) {
        throw 'Unexpected speech job.'
    }
    $stream = New-Object -ComObject SAPI.SpMemoryStream
    try {
        $stream.Format = $format
        $voice.AudioOutputStream = $stream
        [void]$voice.Speak([string]$job.text, 0)
        $job.id + ' ' + [Convert]::ToBase64String($stream.GetData())
    } finally {
        [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($stream)
    }
} | & $python -B (Join-Path $PSScriptRoot 'upload_voice_clips.py') $clipsPath $manifest.jobs.Count
if ($LASTEXITCODE -ne 0) { throw 'OSS voice upload failed.' }
