# Cloudtest: laat Deepgram dezelfde Nederlandse testclips doen als de lokale modellen.
#
# Let op: de clips gaan hierbij naar Deepgram (EU-endpoint standaard).
# De API-sleutel wordt alleen in dit PowerShell-venster bewaard, nergens op schijf.
#
#   .\scripts\test-cloud.ps1
#   .\scripts\test-cloud.ps1 -Engine deepgram-nova3        # VS-endpoint
[CmdletBinding()]
param(
    [string]$Manifest = "references/private/dji_mini_baseline/manifest.json",
    [string]$Engine = "deepgram-nova3-eu",
    [string]$LocalEngine = "whisper-large-v3-turbo-q5"
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
Set-Location -LiteralPath $ProjectRoot

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python-omgeving ontbreekt. Draai eerst .\scripts\run-all-benchmarks.ps1 of setup."
}

& $Python -m pip install --quiet "websockets==15.0.1"

if (-not $env:DEEPGRAM_API_KEY) {
    $secure = Read-Host "Plak je Deepgram API-sleutel (wordt niet opgeslagen)" -AsSecureString
    $env:DEEPGRAM_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
        [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
}

Write-Host "1/3 Nauwkeurigheid (hele clips naar Deepgram)..." -ForegroundColor Cyan
& $Python -m src.benchmark --manifest $Manifest --engines $Engine --repetitions 1 --no-warmup
if ($LASTEXITCODE -ne 0) { throw "Offline-test mislukt" }

Write-Host "2/3 Vertraging (clips in echte tijd streamen, duurt zo lang als de clips)..." -ForegroundColor Cyan
& $Python -m src.benchmark --manifest $Manifest --engines $Engine --repetitions 1 --no-warmup --mode near-live
if ($LASTEXITCODE -ne 0) { throw "Streamingtest mislukt" }

Write-Host "3/3 Vergelijking met $LocalEngine op dezelfde clips:" -ForegroundColor Cyan
$session = Split-Path (Split-Path $Manifest -Parent) -Leaf
$table = & $Python -m src.cloud_compare --engines $Engine $LocalEngine --session $session
$table | Write-Host
$out = Join-Path $ProjectRoot "results\CLOUD_TEST.md"
@("# Cloudtest $(Get-Date -Format 'yyyy-MM-dd HH:mm')", "", $table) | Set-Content -LiteralPath $out -Encoding UTF8
Write-Host "Opgeslagen in results\CLOUD_TEST.md" -ForegroundColor Green
