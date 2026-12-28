@echo off
rem Abre el panel con permisos de administrador (Windows pedira confirmacion).
powershell -NoProfile -Command "Start-Process -FilePath '%~dp0iniciar.bat' -Verb RunAs"
