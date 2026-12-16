param([string]$Wave)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Speech
$engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new([cultureinfo]"en-US")
try {
    $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
    $engine.SetInputToWaveFile($Wave)
    $segments = @(while ($true) {
        try { $result = $engine.Recognize([timespan]::FromMinutes(10)) }
        catch [InvalidOperationException] {
            if ($engine.AudioState -eq "Stopped") { break }
            throw
        }
        if (!$result) { break }
        if ($result.Text) {
            $start = $result.Audio.AudioPosition.TotalMilliseconds
            @{start_ms=$start; end_ms=$start + $result.Audio.Duration.TotalMilliseconds; text=$result.Text}
        }
    })
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    ConvertTo-Json -InputObject $segments -Compress
} finally {
    $engine.Dispose()
}
