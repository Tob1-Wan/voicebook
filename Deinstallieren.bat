@echo off
rem Voicebook - entfernt alles, was die Installation ausserhalb dieses Ordners veraendert hat.
rem Danach kannst du den Ordner einfach loeschen.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\uninstall.ps1" %*
set RC=%ERRORLEVEL%
echo.
pause
exit /b %RC%
