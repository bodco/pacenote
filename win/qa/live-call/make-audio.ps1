# Speaks script.txt into two WAV files with Windows' own voice (System.Speech), one per channel:
#   me.wav    Mike, the Pacenote user: feed it as the microphone (PN_AUDIO_FILE_MIC)
#   them.wav  Emily, the other side: feed it as the call's sound (PN_AUDIO_FILE_SYSTEM), or play it to the speakers
# Both files have the same length; each channel is quiet (a -60 dBFS room, not digital zeros) while the other speaks.
# timeline.json gives every turn's start and end and the time of every "@cue". The output is deterministic for one
# voice, so the files are not kept in git: run this once (Windows PowerShell 5.1, for System.Speech):
#   powershell -NoProfile -ExecutionPolicy Bypass -File win\qa\live-call\make-audio.ps1 [-Out <folder>]
param([string]$Out = (Join-Path $PSScriptRoot 'audio'), [double]$Gap = 0.7)
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSEdition -eq 'Core') { throw 'Run this with Windows PowerShell (powershell.exe): System.Speech is .NET Framework only.' }
Add-Type -AssemblyName System.Speech
Add-Type -TypeDefinition @'
using System; using System.IO;
public static class PnMix {
    // Two 16 kHz 16-bit mono tracks of n samples with a quiet room (about -60 dBFS), the same noise every run.
    public static short[] Room(int n, int seed) {
        var a = new short[n]; uint x = (uint)seed * 2654435761u + 1u;
        for (int i = 0; i < n; i++) { x ^= x << 13; x ^= x >> 17; x ^= x << 5; a[i] = (short)((int)(x % 65u) - 32); }
        return a;
    }
    public static void Put(short[] track, byte[] pcm, int at) {
        int n = Math.Min(pcm.Length / 2, track.Length - at);
        for (int i = 0; i < n; i++) track[at + i] = BitConverter.ToInt16(pcm, 2 * i);
    }
    public static void Wav(string path, short[] a) {
        using (var w = new BinaryWriter(File.Create(path))) {
            int bytes = a.Length * 2;
            w.Write(new[] { (byte)'R', (byte)'I', (byte)'F', (byte)'F' }); w.Write(36 + bytes);
            w.Write(new[] { (byte)'W', (byte)'A', (byte)'V', (byte)'E', (byte)'f', (byte)'m', (byte)'t', (byte)' ' });
            w.Write(16); w.Write((short)1); w.Write((short)1); w.Write(16000); w.Write(32000); w.Write((short)2); w.Write((short)16);
            w.Write(new[] { (byte)'d', (byte)'a', (byte)'t', (byte)'a' }); w.Write(bytes);
            foreach (var s in a) w.Write(s);
        }
    }
}
'@

$sr = 16000
$turns = @(); $cues = @()
foreach ($raw in Get-Content -Encoding UTF8 (Join-Path $PSScriptRoot 'script.txt')) {
    $l = $raw.Trim()
    if (-not $l -or $l.StartsWith('#')) { continue }
    if ($l -match '^@cue\s+(\S+)') { $cues += @{ name = $Matches[1]; after = $turns.Count - 1 }; continue }
    if ($l -match '^(me|them):\s*(.+)$') { $turns += @{ who = $Matches[1]; text = $Matches[2] }; continue }
    throw "script.txt: cannot read the line: $l"
}

$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo($sr, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$voice = ($synth.GetInstalledVoices() | Where-Object Enabled | Select-Object -First 1).VoiceInfo.Name
$synth.SelectVoice($voice)
function Speak([string]$who, [string]$text) {
    $ms = New-Object System.IO.MemoryStream
    $synth.SetOutputToAudioStream($ms, $fmt)
    # one voice on this computer: Mike speaks lower and a bit slower, so the two sides sound apart
    $p = if ($who -eq 'me') { 'pitch="-25%" rate="-5%"' } else { 'pitch="+5%"' }
    $esc = [System.Security.SecurityElement]::Escape($text)
    $synth.SpeakSsml("<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'><prosody $p>$esc</prosody></speak>")
    $synth.SetOutputToNull()
    return ,$ms.ToArray()
}

$pcm = @(); $t = [int]($sr * 1.5)   # 1.5 s of room before the first word
$timeline = @()
foreach ($x in $turns) {
    $b = Speak $x.who $x.text
    $n = [int]($b.Length / 2)
    $timeline += [ordered]@{ who = $x.who; start = [math]::Round($t / $sr, 2); end = [math]::Round(($t + $n) / $sr, 2); text = $x.text }
    $pcm += ,@($t, $x.who, $b)
    $t += $n + [int]($sr * $Gap)
}
$total = $t + [int]($sr * 2)
$me = [PnMix]::Room($total, 1); $them = [PnMix]::Room($total, 2)
# never through $(...) or an if expression: PowerShell would hand Put a copy of the track
foreach ($p in $pcm) { if ($p[1] -eq 'me') { [PnMix]::Put($me, $p[2], $p[0]) } else { [PnMix]::Put($them, $p[2], $p[0]) } }
New-Item -ItemType Directory -Force $Out | Out-Null
[PnMix]::Wav((Join-Path $Out 'me.wav'), $me)
[PnMix]::Wav((Join-Path $Out 'them.wav'), $them)
$cueOut = foreach ($c in $cues) { [ordered]@{ name = $c.name; at = $timeline[$c.after].end } }
$doc = [ordered]@{ voice = $voice; seconds = [math]::Round($total / $sr, 2); turns = $timeline; cues = @($cueOut) }
$doc | ConvertTo-Json -Depth 5 | Set-Content -Encoding UTF8 (Join-Path $Out 'timeline.json')
"{0} turns, {1:N0} s, voice {2}: {3}" -f $timeline.Count, ($total / $sr), $voice, $Out
