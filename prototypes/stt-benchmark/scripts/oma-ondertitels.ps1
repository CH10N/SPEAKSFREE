# Oma ondertitels: één klik om alles te starten.
# Start de app met het snelle GPU-model, maakt het leesscherm bereikbaar voor de
# tablet en opent op de laptop een startscherm met het tablet-adres en een
# QR-code. De namen en geleerde stemmen van de vorige keer worden onthouden.
#
# Voor een hele avond zonder omkijken:
# - Zit de DJI-ontvanger er nog niet in, dan wacht dit venster tot hij erin zit.
# - Valt de app onverwacht weg, dan start hij binnen een paar seconden opnieuw;
#   de tablet laadt vanzelf opnieuw. (Microfoon- en modelhaperingen herstelt
#   de app al zelf, zonder herstart.)
# - De laptop gaat niet slapen en het scherm blijft aan zolang dit venster open is.
#
# Met kerstrand: oma-ondertitels.ps1 -Kerst
# Testen zonder DJI: oma-ondertitels.ps1 -Demo  (of -DemoMic voor de pc-microfoon)
[CmdletBinding()]
param(
    [switch]$Demo,
    [switch]$DemoMic,
    # Met -Demo: zoveel sprekers (4 = kersttafel).
    [int]$DemoSpeakers = 0,
    [string]$MicDevice,
    [string]$Names,
    # Rustige kerstrand op de tablet.
    [switch]$Kerst,
    [int]$Receivers = 1,
    [string[]]$ExtraMic,
    # Optionele tafelmicrofoon in het midden, bv. "HyperX". Niet gevonden = gewoon zonder.
    [string]$TafelMic,
    # Geen browser openen (tests).
    [switch]$NoBrowser,
    # Alleen voor tests: stop na zoveel herstarts (0 = nooit stoppen).
    [int]$MaxRestarts = 0
)

$ErrorActionPreference = "Stop"
$Host.UI.RawUI.WindowTitle = "Oma ondertitels (dit venster open laten)"
Write-Host ""
Write-Host "  Oma ondertitels wordt gestart..." -ForegroundColor Cyan
Write-Host "  Laat dit venster open. Sluiten = ondertitels stoppen." -ForegroundColor Yellow
Write-Host ""

# --- Laptop wakker houden zolang dit venster open is ---------------------------
try {
    Add-Type -Namespace OmaOndertitels -Name Power -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("kernel32.dll")]
public static extern uint SetThreadExecutionState(uint esFlags);
'@
    # ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
    [void][OmaOndertitels.Power]::SetThreadExecutionState([uint32]"0x80000003")
    Write-Host "  [ok] Laptop blijft wakker, scherm blijft aan." -ForegroundColor Green
}
catch {
    Write-Host "  [!] Kon slaapstand niet tegenhouden; zet hem zelf uit." -ForegroundColor Yellow
}

# --- Korte controle vooraf -----------------------------------------------------
try {
    $Battery = Get-CimInstance -ClassName Win32_Battery -ErrorAction Stop | Select-Object -First 1
    if ($Battery -and $Battery.BatteryStatus -eq 1) {
        Write-Host "  [!] De laptop draait op de accu. Steek de oplader erin: de videokaart is dan sneller." -ForegroundColor Yellow
    }
    elseif ($Battery) {
        Write-Host "  [ok] Oplader zit erin." -ForegroundColor Green
    }
}
catch { }
$Smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($Smi) {
    $Gpu = (& $Smi.Source --query-gpu=name --format=csv,noheader 2>$null | Select-Object -First 1)
    if ($Gpu) { Write-Host "  [ok] Videokaart: $Gpu" -ForegroundColor Green }
}
Write-Host ""

$Arguments = @{
    Tablet    = $true
    StartPage = $true
    Engine    = "whisper-large-v3-turbo-q5"
}
if ($Demo) { $Arguments.Demo = $true }
if ($Demo -and $DemoSpeakers -gt 0) { $Arguments.DemoSpeakers = $DemoSpeakers }
if ($DemoMic) { $Arguments.DemoMic = $true }
if ($MicDevice) { $Arguments.MicDevice = $MicDevice }
if ($Names) { $Arguments.Names = $Names }
if ($Kerst) { $Arguments.Kerst = $true }
if ($NoBrowser) { $Arguments.NoBrowser = $true }
if ($Receivers -gt 1) { $Arguments.Receivers = $Receivers }
if ($ExtraMic) { $Arguments.ExtraMic = $ExtraMic }
if ($TafelMic) {
    $Arguments.TafelMic = $TafelMic
    Write-Host "  Tafelmicrofoon: $TafelMic (vult aan wat de zenders missen)" -ForegroundColor Green
}

$Runner = Join-Path $PSScriptRoot "run-dji-live.ps1"
$Restarts = 0
$WaitShown = $false
while ($true) {
    $Started = Get-Date
    $ExitCode = 1
    try {
        & $Runner @Arguments
        $ExitCode = $LASTEXITCODE
    }
    catch {
        Write-Host ""
        Write-Host "Er ging iets mis: $($_.Exception.Message)" -ForegroundColor Red
    }
    if ($ExitCode -eq 0) {
        # Netjes gestopt (Ctrl+C): niet opnieuw starten.
        break
    }
    $Restarts += 1
    if ($MaxRestarts -gt 0 -and $Restarts -ge $MaxRestarts) {
        Write-Host "Gestopt na $Restarts herstarts (testmodus)." -ForegroundColor Yellow
        exit 1
    }
    $Ran = ((Get-Date) - $Started).TotalSeconds
    if ($Ran -lt 20) {
        # Vrijwel meteen gestopt: meestal zit de DJI-ontvanger er (nog) niet in.
        if (-not $WaitShown) {
            Write-Host ""
            Write-Host "  Wachten op de DJI-ontvanger... steek hem in de laptop." -ForegroundColor Yellow
            Write-Host "  (Dit venster probeert het elke 5 seconden opnieuw.)" -ForegroundColor Yellow
            $WaitShown = $true
        }
        Start-Sleep -Seconds 5
    }
    else {
        Write-Host ""
        Write-Host "  De ondertitels vielen weg ($(Get-Date -Format HH:mm)). Ze starten zelf opnieuw..." -ForegroundColor Yellow
        Start-Sleep -Seconds 3
        $WaitShown = $false
        # Het startscherm en de tablet staan al open en laden zelf opnieuw.
        $Arguments.NoBrowser = $true
    }
}
