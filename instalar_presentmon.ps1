# Descarga PresentMon 2.6.1 (Intel) desde su GitHub oficial y comprueba su huella SHA-256.
# No instala nada en Windows: solo crea la carpeta "presentmon" junto a este archivo.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$destino = Join-Path $PSScriptRoot 'presentmon'
$exe = Join-Path $destino 'PresentMon.exe'
if (Test-Path $exe) { exit 0 }
$url  = 'https://github.com/GameTechDev/PresentMon/releases/download/v2.6.1/PresentMon-2.6.1-x64.exe'
$hash = '809C339627136CB618B1C702A330045614D90BED42A9A4C74F0D817D8142845A'
$tmp  = Join-Path $env:TEMP ('pm_' + [guid]::NewGuid().ToString('N') + '.exe')
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $url -OutFile $tmp -UseBasicParsing
    if ((Get-FileHash $tmp -Algorithm SHA256).Hash -ne $hash) { throw 'La huella del archivo descargado no coincide. No se instala.' }
    New-Item -ItemType Directory -Force $destino | Out-Null
    Move-Item $tmp $exe
    Write-Host 'PresentMon listo.'
} catch {
    Write-Host "No se pudo preparar PresentMon: $_"
    exit 1
} finally {
    if (Test-Path $tmp) { Remove-Item $tmp -Force }
}
