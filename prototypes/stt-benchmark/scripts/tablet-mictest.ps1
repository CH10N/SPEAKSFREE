# Start de microfoontestpagina voor de tablet (DJI-ontvanger in de tablet, niet in de pc).
$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
Set-Location -LiteralPath $ProjectRoot
& $Python -m src.tablet_mic_test @args
