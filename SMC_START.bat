@echo off
rem ==========================================================================
rem  SMC-Signale (Setup-Checkliste) - NUR MELDUNGEN, es werden KEINE Orders gesendet
rem  Einstellungen: smc.toml   Beschreibung: docs\smc_signale.md
rem ==========================================================================
setlocal
cd /d "%~dp0"
title Trading - SMC-Signale
if not exist "tmp" mkdir "tmp"
set "TEMP=%~dp0tmp"
set "TMP=%~dp0tmp"
if exist ".venv\Scripts\python.exe" goto venv_ok
echo  Bitte zuerst INSTALLIEREN.bat bzw. START.bat ausfuehren (Python-Umgebung fehlt).
if not "%1"=="auto" pause
exit /b 1
:venv_ok
echo.
echo  SMC-Signale - wartet auf alle Punkte der Checkliste und meldet dann in Telegram.
echo  Es werden KEINE Orders gesendet. Beenden: Strg+C oder STOP.bat
echo.
".venv\Scripts\python.exe" smc_signale.py
if not "%1"=="auto" pause
