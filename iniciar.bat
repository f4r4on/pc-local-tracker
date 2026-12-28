@echo off
setlocal
chcp 65001 >nul
title PC Local Tracker
cd /d "%~dp0"

rem Si el programa ya esta instalado, se usa ese para no repartir el historial en dos sitios.
if not exist "%ProgramFiles%\PC Local Tracker\PCLocalTracker.exe" goto preparar
start "" "%ProgramFiles%\PC Local Tracker\PCLocalTracker.exe"
exit /b 0

:preparar
if exist ".venv\Scripts\python.exe" goto dependencias

set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1 && set "PY=python"
if not defined PY goto sinpython

echo Preparando el panel por primera vez. Tarda un par de minutos...
%PY% -m venv .venv
if errorlevel 1 goto error

:dependencias
fc /b requirements.txt ".venv\instalado.txt" >nul 2>&1
if not errorlevel 1 goto sensores
echo Instalando componentes...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto error
copy /y requirements.txt ".venv\instalado.txt" >nul

:sensores
if not exist "lhm\LibreHardwareMonitorLib.dll" powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar_sensores.ps1"
if not exist "presentmon\PresentMon.exe" powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar_presentmon.ps1"

".venv\Scripts\python.exe" app\servidor.py
if errorlevel 1 goto error
exit /b 0

:sinpython
echo.
echo No se ha encontrado Python 3.10 o posterior.
echo Descargalo de https://www.python.org/downloads/ e instalalo marcando "Add python.exe to PATH".
echo Despues vuelve a abrir iniciar.bat.
pause
exit /b 1

:error
echo.
echo Algo ha fallado. El motivo aparece justo encima.
pause
exit /b 1
