# Descarga LibreHardwareMonitor 0.9.6 desde su GitHub oficial y comprueba su huella SHA-256.
# No instala nada en Windows: solo crea la carpeta "lhm" junto a este archivo.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$destino = Join-Path $PSScriptRoot 'lhm'
if (Test-Path (Join-Path $destino 'LibreHardwareMonitorLib.dll')) { exit 0 }
$url  = 'https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases/download/v0.9.6/LibreHardwareMonitor.zip'
$hash = '086D9F1B5A99E643EDC2CFAAAC16051685B551E4C5AC0B32A57C58C0E529C001'
$zip  = Join-Path $env:TEMP ('lhm_' + [guid]::NewGuid().ToString('N') + '.zip')
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $hash) { throw 'La huella del archivo descargado no coincide. No se instala.' }
    Expand-Archive -Path $zip -DestinationPath $destino -Force
    Write-Host 'LibreHardwareMonitor listo.'
} catch {
    Write-Host "No se pudo preparar LibreHardwareMonitor: $_"
    exit 1
} finally {
    if (Test-Path $zip) { Remove-Item $zip -Force }
}
