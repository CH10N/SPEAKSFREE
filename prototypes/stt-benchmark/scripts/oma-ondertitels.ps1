# Oma ondertitels: één klik om alles te starten.
# Start de app met het snelle GPU-model, maakt het leesscherm bereikbaar voor de
# tablet en opent op de laptop een startscherm met het tablet-adres en een
# QR-code. De namen van de vorige keer worden onthouden.
# Met kerstrand: oma-ondertitels.ps1 -Kerst
# Testen zonder DJI: oma-ondertitels.ps1 -Demo  (of -DemoMic voor de pc-microfoon)
[CmdletBinding()]
param(
    [switch]$Demo,
    [switch]$DemoMic,
    [string]$MicDevice,
    [string]$Names,
    # Rustige kerstrand op de tablet.
    [switch]$Kerst,
    [int]$Receivers = 1,
    [string[]]$ExtraMic
)

$ErrorActionPreference = "Stop"
$Host.UI.RawUI.WindowTitle = "Oma ondertitels (dit venster open laten)"
Write-Host ""
Write-Host "  Oma ondertitels wordt gestart..." -ForegroundColor Cyan
Write-Host "  Laat dit venster open. Sluiten = ondertitels stoppen." -ForegroundColor Yellow
Write-Host ""

$Arguments = @{
    Tablet    = $true
    StartPage = $true
    Engine    = "whisper-large-v3-turbo-q5"
}
if ($Demo) { $Arguments.Demo = $true }
if ($DemoMic) { $Arguments.DemoMic = $true }
if ($MicDevice) { $Arguments.MicDevice = $MicDevice }
if ($Names) { $Arguments.Names = $Names }
if ($Kerst) { $Arguments.Kerst = $true }
if ($Receivers -gt 1) { $Arguments.Receivers = $Receivers }
if ($ExtraMic) { $Arguments.ExtraMic = $ExtraMic }

try {
    & (Join-Path $PSScriptRoot "run-dji-live.ps1") @Arguments
}
catch {
    Write-Host ""
    Write-Host "Er ging iets mis: $($_.Exception.Message)" -ForegroundColor Red
    Read-Host "Druk op Enter om dit venster te sluiten"
}
