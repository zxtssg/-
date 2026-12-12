$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$output = Join-Path $project 'experiments/phase2b_audio'
New-Item -ItemType Directory -Force -Path $output | Out-Null
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voice.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Female, [System.Speech.Synthesis.VoiceAge]::Adult, 0, [System.Globalization.CultureInfo]::GetCultureInfo('en-US'))
$places = @('western hall','archive room','old studio','control booth','transmitter shed','north stairwell','record library','night desk','service corridor','signal room')
$objects = @('copper bell','paper ledger','backup tape','clock dial','relay switch','red envelope','glass key','blue notebook','silver badge','weather log')
$actions = @('checked the time','called the engineer','opened the cabinet','copied the message','heard a second signal','noticed a quiet alarm','marked the evidence','secured the door','reviewed the recording','reported the interruption')
$durations = @(6, 12, 24, 48)
$catalog = @()
try {
  for ($i = 0; $i -lt 40; $i++) {
    $place = $places[$i % 10]
    $object = $objects[[Math]::Floor($i / 10)]
    $action = $actions[(3 * $i + [Math]::Floor($i / 10)) % 10]
    $source = ('p2b-original-utterance-{0:D2}' -f ($i + 1))
    $audioId = ('speech-p2b-{0:D2}' -f ($i + 1))
    $target = $durations[[Math]::Floor($i / 10)]
    $sentence = "At the $place, the witness found a $object and $action. The note was numbered $($i + 101), and the observation belongs to this separate recording."
    $text = (($sentence) * ([Math]::Max(1, [Math]::Round($target / 8.0)))) -join ' '
    $path = Join-Path $output "$audioId.wav"
    $voice.SetOutputToWaveFile($path)
    $voice.Speak($text)
    $voice.SetOutputToNull()
    $bytes = [System.IO.File]::ReadAllBytes($path)
    $byteRate = [BitConverter]::ToInt32($bytes, 28)
    $catalog += [pscustomobject]@{audio_id=$audioId;source_id=$source;target_duration_seconds=$target;actual_duration_seconds=[Math]::Round(($bytes.Length-46)/[double]$byteRate,3);input_size_bytes=$bytes.Length;voice=$voice.Voice.Name;source_kind='original_self_created_tts_utterance';reference_text=$text}
  }
} finally { $voice.Dispose() }
$catalog | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 (Join-Path $output 'catalog.json')
$catalog | Select-Object audio_id,source_id,actual_duration_seconds,input_size_bytes | Format-Table -AutoSize
