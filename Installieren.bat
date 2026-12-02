@echo off
rem Voicebook - One-Click-Installation (einmal pro PC ausfuehren)
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1" %*
set RC=%ERRORLEVEL%
echo.
pause
exit /b %RC%
