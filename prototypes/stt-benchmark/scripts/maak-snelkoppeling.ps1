# Zet een snelkoppeling "Oma ondertitels" op het bureaublad.
# Eén keer uitvoeren; daarna is dubbelklikken op de snelkoppeling genoeg.
[CmdletBinding()]
param(
    [switch]$Demo,
    [switch]$Kerst,
    # Optionele tafelmicrofoon in het midden, bv. "HyperX".
    [string]$TafelMic
)

$ErrorActionPreference = "Stop"
$Script = Join-Path $PSScriptRoot "oma-ondertitels.ps1"
$Desktop = [Environment]::GetFolderPath("Desktop")
$Name = if ($Demo) { "Oma ondertitels (demo)" } elseif ($Kerst) { "Oma ondertitels (kerst)" } else { "Oma ondertitels" }
$Link = Join-Path $Desktop "$Name.lnk"

$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($Link)
$Shortcut.TargetPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$Extra = ""
if ($Demo) { $Extra += " -Demo" }
if ($Kerst) { $Extra += " -Kerst" }
if ($TafelMic) { $Extra += " -TafelMic `"$TafelMic`"" }
$Shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$Script`"$Extra"
$Shortcut.WorkingDirectory = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Shortcut.IconLocation = Join-Path $env:SystemRoot "System32\imageres.dll,190"
$Shortcut.Description = "Live ondertitels voor oma op de tablet"
$Shortcut.Save()
Write-Host "Snelkoppeling gemaakt: $Link" -ForegroundColor Green
