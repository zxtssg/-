$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$outDir = Join-Path $PSScriptRoot 'phase1a_audio'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$synth.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Female, [System.Speech.Synthesis.VoiceAge]::Adult, 0, [System.Globalization.CultureInfo]::GetCultureInfo('en-US'))
$synth.Rate = 0
$data = @()
$phrases = @{
  5 = @(
    'The studio clock stopped at eleven seventeen after two knocks from the west corridor.',
    'The night host heard a bell and asked the engineer to check the relay.',
    'A reporter found the backup tape beside the locked transmitter room.',
    'The station kept broadcasting while the control room lights went dark.'
  )
  10 = @(
    'The studio clock stopped at eleven seventeen. Two knocks came from the west corridor, and the night host checked the relay.',
    'The engineer called the control room after hearing a bell near the transmitter. The backup tape remained untouched.',
    'A reporter arrived before midnight and interviewed the technician about the interrupted broadcast and the missing logbook.',
    'The night shift heard static on the monitor. A second signal returned after the engineer changed the relay.'
  )
  20 = @(
    'At eleven seventeen, the studio clock stopped. I heard two knocks from the west corridor, then the night host said the relay was still transmitting. Do not switch to the backup tape until the engineer calls back. The red indicator stayed on throughout the announcement.',
    'The engineer entered the control room shortly before midnight. The transmitter was warm, the logbook was open, and a copper bell rested beside the microphone. Nobody admitted moving the backup tape. The reporter wrote down each answer and checked the wall clock twice.',
    'A caller said the broadcast ended with three short knocks and a clear bell. The station manager blamed interference, but the technician found a second cable attached to the relay. The cable led toward the west corridor and disappeared behind a locked door.',
    'The night host kept speaking while the studio lights flickered. The engineer asked everyone to leave the backup recording alone. A reporter heard the instruction through the corridor speaker and noted that the relay light remained green.'
  )
  30 = @(
    'At eleven seventeen, the studio clock stopped. I heard two knocks from the west corridor, then the night host said the relay was still transmitting. Do not switch to the backup tape until the engineer calls back. The red indicator stayed on throughout the announcement. When the signal returned, the technician wrote the time in the logbook and called the station manager.',
    'The engineer entered the control room shortly before midnight. The transmitter was warm, the logbook was open, and a copper bell rested beside the microphone. Nobody admitted moving the backup tape. The reporter wrote down each answer and checked the wall clock twice. Outside, the corridor was quiet, but a monitor still showed a live signal.',
    'A caller said the broadcast ended with three short knocks and a clear bell. The station manager blamed interference, but the technician found a second cable attached to the relay. The cable led toward the west corridor and disappeared behind a locked door. The reporter asked who had the key, and nobody answered.',
    'The night host kept speaking while the studio lights flickered. The engineer asked everyone to leave the backup recording alone. A reporter heard the instruction through the corridor speaker and noted that the relay light remained green. A few minutes later, the control panel showed a second transmission.'
  )
  60 = @(
    'At eleven seventeen, the studio clock stopped. I heard two knocks from the west corridor, then the night host said the relay was still transmitting. Do not switch to the backup tape until the engineer calls back. The red indicator stayed on throughout the announcement. When the signal returned, the technician wrote the time in the logbook and called the station manager. The reporter waited outside the control room and recorded the next announcement.',
    'The engineer entered the control room shortly before midnight. The transmitter was warm, the logbook was open, and a copper bell rested beside the microphone. Nobody admitted moving the backup tape. The reporter wrote down each answer and checked the wall clock twice. Outside, the corridor was quiet, but a monitor still showed a live signal. The night host repeated the warning and asked the technician to inspect the west door.',
    'A caller said the broadcast ended with three short knocks and a clear bell. The station manager blamed interference, but the technician found a second cable attached to the relay. The cable led toward the west corridor and disappeared behind a locked door. The reporter asked who had the key, and nobody answered. The engineer checked the switchboard and found a handwritten note beneath the panel.',
    'The night host kept speaking while the studio lights flickered. The engineer asked everyone to leave the backup recording alone. A reporter heard the instruction through the corridor speaker and noted that the relay light remained green. A few minutes later, the control panel showed a second transmission. The technician copied the event time into a notebook and returned to the studio.'
  )
}
foreach ($duration in @(5, 10, 20, 30, 60)) {
  for ($variant = 1; $variant -le 4; $variant++) {
    $base = $phrases[$duration][$variant - 1]
    $repeat = [Math]::Max(1, [Math]::Round($duration / 5.0))
    $path = Join-Path $outDir ('speech-{0:D2}s-v{1}.wav' -f $duration, $variant)
    $actual = 0.0
    for ($attempt = 0; $attempt -lt 4; $attempt++) {
      $text = (($base) * $repeat) -join ' '
      $synth.SetOutputToWaveFile($path)
      $synth.Speak($text)
      $synth.SetOutputToNull()
      $bytes = [System.IO.File]::ReadAllBytes($path)
      $sampleRate = [BitConverter]::ToInt32($bytes, 24)
      $byteRate = [BitConverter]::ToInt32($bytes, 28)
      # System.Speech writes PCM with an 18-byte fmt chunk, so the data chunk
      # starts at byte 38; the RIFF file length is more robust than hard-coded offsets.
      $actual = ($bytes.Length - 46) / [double]$byteRate
      if ([Math]::Abs($actual - $duration) -le [Math]::Max(1.5, $duration * 0.06)) { break }
      $repeat = [Math]::Max(1, [Math]::Round($repeat * $duration / $actual))
    }
    $data += [pscustomobject]@{ audio_id = ('speech-{0:D2}s-v{1}' -f $duration, $variant); requested_duration_seconds = $duration; actual_duration_seconds = [Math]::Round($actual, 3); sample_rate = $sampleRate; input_size_bytes = $bytes.Length; language = 'en'; voice = $synth.Voice.Name; reference_text = $text }
  }
}
$synth.Dispose()
$data | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 (Join-Path $outDir 'catalog.json')
$data | Select-Object audio_id, requested_duration_seconds, actual_duration_seconds, sample_rate, input_size_bytes, voice | Format-Table -AutoSize
