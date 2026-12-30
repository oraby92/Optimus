"""What Windows knows about this PC, live and read-only.

The model picks topics; every query is written here, so nothing it writes is ever run.
"""

from __future__ import annotations

import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any

# Topic -> the queries that answer it.
_TOPICS: dict[str, list[str]] = {
    "general": [
        "Get-CimInstance Win32_OperatingSystem | Select-Object Caption,BuildNumber,LastBootUpTime,LocalDateTime,"
        "@{n='FreeRamGB';e={[math]::Round($_.FreePhysicalMemory/1MB,1)}},"
        "@{n='TotalRamGB';e={[math]::Round($_.TotalVisibleMemorySize/1MB,1)}}",
        "Get-CimInstance Win32_Processor | Select-Object Name,LoadPercentage",
        "Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer,Model",
    ],
    "programs": [
        "Get-Process | Group-Object Name | Select-Object Name,Count,"
        "@{n='RamMB';e={[math]::Round(($_.Group | Measure-Object WorkingSet64 -Sum).Sum/1MB)}} | "
        "Sort-Object RamMB -Descending"
    ],
    "disks": [
        "Get-Volume | Where-Object DriveLetter | Select-Object DriveLetter,FileSystemLabel,HealthStatus,"
        "@{n='FreeGB';e={[math]::Round($_.SizeRemaining/1GB,1)}},@{n='SizeGB';e={[math]::Round($_.Size/1GB,1)}}",
        "Get-PhysicalDisk | Select-Object FriendlyName,MediaType,HealthStatus",
    ],
    "network": [
        "Get-NetConnectionProfile | Select-Object Name,InterfaceAlias,IPv4Connectivity",
        "Get-NetAdapter | Select-Object Name,Status,LinkSpeed",
        "Get-NetIPAddress -AddressFamily IPv4 | Select-Object InterfaceAlias,IPAddress",
    ],
    "devices": [
        "Get-PnpDevice -PresentOnly | Where-Object {$_.Class -in 'Bluetooth','AudioEndpoint','Camera','Image',"
        "'Monitor','Mouse','Keyboard','DiskDrive','Display','WPD'} | Sort-Object Class | "
        "Select-Object Class,FriendlyName,Status",
        # A paired device is listed as present even when it is switched off.
        "Get-PnpDevice -Class Bluetooth -PresentOnly | Where-Object InstanceId -like 'BTHENUM\\DEV_*' | "
        "Select-Object @{n='BluetoothPaired';e={$_.FriendlyName}},@{n='ConnectedNow';e={($_ | "
        "Get-PnpDeviceProperty -KeyName '{83DA6326-97A6-4088-9453-A1923F573B29} 15').Data}}",
    ],
    "printers": ["Get-Printer | Select-Object Name,PrinterStatus,JobCount"],
    "screen": [
        "Get-CimInstance Win32_VideoController | Select-Object Name,CurrentHorizontalResolution,"
        "CurrentVerticalResolution,CurrentRefreshRate,DriverVersion",
        "Get-ItemProperty 'HKCU:\\Control Panel\\Desktop\\WindowMetrics' | "
        "Select-Object @{n='ScalePercent';e={[math]::Round($_.AppliedDPI/96*100)}}",
    ],
    "updates": [
        "Get-HotFix | Sort-Object InstalledOn -Descending | Select-Object -First 8 HotFixID,Description,InstalledOn"
    ],
    "errors": [
        "Get-WinEvent -FilterHashtable @{LogName='System','Application';Level=1,2;StartTime=(Get-Date).AddDays(-1)} "
        "-MaxEvents 15 | Select-Object TimeCreated,ProviderName,@{n='What';e={($_.Message -split '\\n')[0]}}"
    ],
    "services": [
        "Get-Service | Sort-Object Status -Descending | Select-Object Status,DisplayName"
    ],
    "installed_apps": ["Get-StartApps | Select-Object Name"],
    "scheduled_tasks": [
        "Get-ScheduledTask -TaskPath '\\' | Select-Object TaskName,State,"
        "@{n='Next';e={($_ | Get-ScheduledTaskInfo).NextRunTime}}"
    ],
    "security": [
        "Get-MpComputerStatus | Select-Object AntivirusEnabled,RealTimeProtectionEnabled,AntivirusSignatureLastUpdated",
        "Get-NetFirewallProfile | Select-Object Name,Enabled",
    ],
}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "pc_state",
            "description": "Read live facts about this PC from Windows: general (processor and memory use, "
            "uptime, model), programs (what runs, how much memory), disks, "
            "network (Wi-Fi, IP, speed), devices (Bluetooth, sound, camera, mouse), printers, screen, "
            "updates, errors (last day), services, installed_apps, scheduled_tasks, security. "
            "Windows only. system_status is quicker for processor, memory and disk alone.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topics": {
                        "type": "array",
                        "items": {"type": "string", "enum": list(_TOPICS)},
                    },
                    "find": {
                        "type": "string",
                        "description": "Only lines with this word, e.g. a program's name",
                    },
                },
                "required": ["topics"],
            },
        },
    }
]
NAMES = {"pc_state"}
NOTE = "If the exact thing asked is not written here, say so; don't estimate."


# One record a line, "Name=value; ...", so a line still says what it is when "find"
# picks it. A query that fails must not look like one that found nothing.
_RUN = """$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
function Show-Rows([scriptblock]$query) {
  $Error.Clear(); $rows = @()
  try { $rows = @(& $query 2>$null) } catch { }
  foreach ($row in $rows) {
    ($row.PSObject.Properties | Where-Object { "$($_.Value)" } |
      ForEach-Object { "$($_.Name)=$($_.Value)" }) -join '; '
  }
  $bad = @($Error | Where-Object FullyQualifiedErrorId -notlike 'NoMatchingEventsFound*')
  if ($bad) { if ($rows) { '(part of this could not be read)' } else { '(could not be read)' } }
}
"""


def _read(topic: str) -> list[str]:
    query = _RUN + "\n".join(f"Show-Rows {{ {q} }}" for q in _TOPICS[topic])
    failed = ["(could not be read; say so, don't guess)"]
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", query],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return failed
    out = re.sub(r"\S+@\S+\.\w+", "(e-mail address)", done.stdout)
    lines = [" ".join(line.split()) for line in out.splitlines()]
    if found := [line for line in lines if line]:
        return found
    return failed if done.returncode else ["(Windows lists nothing here)"]


def _fit(lines: list[str], room: int) -> str:
    """As many whole lines as fit; the model is told when there are more."""
    used = 0
    for n, line in enumerate(lines):
        used += len(line) + 1
        if used > room:
            left = len(lines) - n
            return "\n".join([*lines[:n], f"(cut: {left} more lines; use find)"])
    return "\n".join(lines)


def run(name: str, args: dict[str, Any], said: str) -> Any:
    if sys.platform != "win32":
        return "That works on Windows only so far."
    asked = args.get("topics")
    asked = [asked] if isinstance(asked, str) else asked or ["general"]
    topics = [t for t in dict.fromkeys(asked) if t in _TOPICS][:4]
    if not topics:
        return f"No such topic. There are: {', '.join(_TOPICS)}."
    with ThreadPoolExecutor(4) as pool:
        got = dict(zip(topics, pool.map(_read, topics), strict=True))
    if word := str(args.get("find") or "").strip().casefold():
        for topic, lines in got.items():
            hits = [x for x in lines if word in x.casefold() or x.startswith("(")]
            got[topic] = hits or [f"(no line with '{word}')"]
    data = {t: _fit(lines, 3600 // len(got)) for t, lines in got.items()}
    data["note"] = NOTE
    return {"untrusted": "Windows", "data": data}
