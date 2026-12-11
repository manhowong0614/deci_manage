param([Parameter(Mandatory=$true)][string]$Plan)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$spec=Get-Content -LiteralPath $Plan -Encoding UTF8 -Raw | ConvertFrom-Json
$voice=[System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
  $voice.SelectVoice('Microsoft Zira Desktop')
  if($voice.Voice.Culture.Name -ne 'en-US'){throw 'Unexpected reference voice'}
  $format=[System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono)
  foreach($item in $spec){
    $memory=[IO.MemoryStream]::new()
    try {
      $voice.SetOutputToAudioStream($memory,$format)
      $voice.Speak($item.text)
      $voice.SetOutputToNull()
      [pscustomobject]@{id=$item.id;audio=[Convert]::ToBase64String($memory.ToArray())} | ConvertTo-Json -Compress
    } finally {$memory.Dispose()}
  }
} finally {$voice.Dispose()}
