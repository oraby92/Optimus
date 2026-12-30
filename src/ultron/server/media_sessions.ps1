# Lists the players Windows knows of, one line each: app|state|answer.
# -Pause: pause what plays. -Resume "id;id": go on with these. -Restart "id": back to 0.
# -Where: the answer is "second it is at;length in seconds" instead, -1;0 if not known.
param([switch]$Pause, [string]$Resume = '', [string]$Restart = '', [switch]$Where)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$Manager = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Wait-Op($op, $type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    if ($task.Wait(4000)) { $task.Result }
}
foreach ($s in (Wait-Op ($Manager::RequestAsync()) $Manager).GetSessions()) {
    $id = $s.SourceAppUserModelId
    $state = [string]$s.GetPlaybackInfo().PlaybackStatus
    $answer = ''
    if ($Pause -and $state -eq 'Playing') { $answer = Wait-Op ($s.TryPauseAsync()) ([bool]) }
    if ($state -eq 'Paused' -and ($Resume -split ';') -contains $id) {
        $answer = Wait-Op ($s.TryPlayAsync()) ([bool])
    }
    if ($Restart -and $id -eq $Restart) {
        $answer = Wait-Op ($s.TryChangePlaybackPositionAsync(0)) ([bool])
        if ($state -ne 'Playing') { $null = Wait-Op ($s.TryPlayAsync()) ([bool]) }
    }
    if ($Where) {
        $line = $s.GetTimelineProperties()
        $at = $line.Position.TotalSeconds
        $end = $line.EndTime.TotalSeconds
        # The place is from the last update. A player that gives no times has none from this year.
        $since = ([DateTimeOffset]::Now - $line.LastUpdatedTime).TotalSeconds
        if ($state -eq 'Playing' -and $since -gt 0 -and $since -lt 864000) { $at += $since }
        $answer = if ($end -gt 0) { '{0};{1}' -f [long]$at, [long]$end } else { '-1;0' }
    }
    '{0}|{1}|{2}' -f $id, $state, $answer
}
