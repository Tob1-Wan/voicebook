@echo off
rem Voicebook - One-Click-Installation (einmal pro PC ausfuehren)
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1" %*
echo.
pause
