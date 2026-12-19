[CmdletBinding()]
param(
    [string]$Device,
    [int]$Port = 8765,
    [switch]$NoBrowser,
    # Open op de laptop het startscherm met het tablet-adres en een QR-code.
    [switch]$StartPage,
    # Kerstrand op de tablet (via de QR-code op het startscherm).
    [switch]$Kerst,
    # Twee DJI-ontvangers tegelijk (voor 6-8 zenders).
    [int]$Receivers = 1,
    # Extra USB-microfoons naast de DJI, bv. "Rode@+6" (naam@extra dB).
    [string[]]$ExtraMic,
    # Optionele tafelmicrofoon in het midden, bv. "HyperX" of "Jabra". Niet gevonden = gewoon zonder.
    [string]$TafelMic,
    # Ook via wifi bereikbaar, zodat de tablet http://<laptop>:8765/tablet kan openen.
    [switch]$Tablet,
    # Whisper-model; large-v3-turbo draait snel genoeg op een NVIDIA-GPU.
    [string]$Engine,
    # Zonder DJI testen: opnamen uit -DemoFolder spelen als twee sprekers.
    [switch]$Demo,
    # Zonder DJI testen: de gewone pc-microfoon is spreker 1.
    [switch]$DemoMic,
    [string]$DemoFolder = "recordings\demo",
    # Met -Demo: zoveel sprekers nabootsen (2-8), bv. 4 zoals aan de kersttafel.
    [int]$DemoSpeakers = 0,
    # Welke pc-microfoon bij -DemoMic, bv. "HyperX". Leeg = Windows-standaardmicrofoon.
    [string]$MicDevice,
    # Namen per zender, met komma's, bv. "Chion,Pa,Ma,Opa". De app onthoudt ze.
    [string]$Names
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python-omgeving ontbreekt. Voer eerst scripts\run-all-benchmarks.ps1 -Quick uit."
}

Set-Location -LiteralPath $ProjectRoot
$MeterSource = Join-Path $ProjectRoot "native\wasapi-raw-meter\WasapiRawMeter.cs"
$MeterExe = Join-Path $ProjectRoot "native\wasapi-raw-meter\WasapiRawMeter.exe"
if (-not (Test-Path -LiteralPath $MeterExe) -or
    (Get-Item -LiteralPath $MeterSource).LastWriteTimeUtc -gt (Get-Item -LiteralPath $MeterExe).LastWriteTimeUtc) {
    & (Join-Path $PSScriptRoot "build-wasapi-meter.ps1")
}
$Arguments = @("-m", "src.live_app", "--port", "$Port")
if ($Device) { $Arguments += @("--device", $Device) }
if ($NoBrowser) { $Arguments += "--no-browser" }
if ($StartPage) { $Arguments += "--start-page" }
if ($Kerst) { $Arguments += "--kerst" }
if ($Receivers -gt 1) { $Arguments += @("--receivers", "$Receivers") }
foreach ($Mic in $ExtraMic) { if ($Mic) { $Arguments += @("--extra-mic", $Mic) } }
if ($TafelMic -and -not ($Demo -or $DemoMic)) { $Arguments += @("--table-mic", $TafelMic) }
if ($Tablet) { $Arguments += "--tablet" }
if ($Engine) { $Arguments += @("--engine", $Engine) }
if ($Demo) {
    $Folder = if ([IO.Path]::IsPathRooted($DemoFolder)) { $DemoFolder } else { Join-Path $ProjectRoot $DemoFolder }
    if (-not (Get-ChildItem -LiteralPath $Folder -Filter *.wav -ErrorAction SilentlyContinue)) {
        throw "Geen WAV-opnamen gevonden in $Folder. Zet daar Nederlandse WAV-bestanden of gebruik alleen -DemoMic."
    }
    $Arguments += @("--demo", $Folder)
    if ($DemoSpeakers -gt 0) { $Arguments += @("--demo-speakers", "$DemoSpeakers") }
}
if ($DemoMic) { $Arguments += "--demo-mic" }
if ($Names) { $Arguments += @("--names", $Names) }
if ($DemoMic -and $MicDevice) { $Arguments += @("--demo-mic-device", $MicDevice) }

Write-Host "DJI Mic 3-prototype starten..." -ForegroundColor Cyan
if ($Demo -or $DemoMic) {
    Write-Host "DEMO: geen DJI nodig. Wees de eerste 4 seconden stil (ruismeting)." -ForegroundColor Magenta
}
Write-Host "Audio-invoer: native RAW WASAPI (afzonderlijke transmitters)." -ForegroundColor Green
Write-Host "De app ondersteunt S (2 USB-kanalen) en Q (4 afzonderlijke USB-kanalen)." -ForegroundColor Yellow
Write-Host "Gebruik bij dubbele kanalen Q en klik daarna in de app op Microfoon opnieuw verbinden." -ForegroundColor Yellow
if ($Tablet) {
    Write-Host "Tablet: open het adres dat hieronder bij 'Tablet' staat. Sta bij de Windows-firewallvraag 'PrivÃ©netwerken' toe." -ForegroundColor Green
}
Write-Host "Stoppen kan later met Ctrl+C in dit venster."
& $Python @Arguments
exit $LASTEXITCODE
