# The players Windows knows of: app id|status|length in seconds
# -Pause <app id>: pauses that one first. -Names: the Start menu's app id|name instead.
param([string] $Pause = '', [switch] $Names)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
if ($Names) {
    Get-StartApps | ForEach-Object { '{0}|{1}' -f $_.AppID, $_.Name }
    exit
}
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$manager = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Op($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); if ($t.Wait(4000)) { $t.Result } }
foreach ($s in (Wait-Op ($manager::RequestAsync()) $manager).GetSessions()) {
    $id = $s.SourceAppUserModelId
    if ($Pause -and $id -eq $Pause) { $null = Wait-Op ($s.TryPauseAsync()) ([bool]) }
    '{0}|{1}|{2}' -f $id, $s.GetPlaybackInfo().PlaybackStatus, [int]$s.GetTimelineProperties().EndTime.TotalSeconds
}
