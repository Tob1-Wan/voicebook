@echo off
rem Voicebook starten (oeffnet die WebUI im Browser)
cd /d "%~dp0"
if not exist "%~dp0runtime\python\python.exe" (
  echo Voicebook ist auf diesem PC noch nicht installiert.
  echo Bitte zuerst Installieren.bat doppelklicken.
  pause
  exit /b 1
)
set "VOICEBOOK_ROOT=%~dp0."
set "HF_HOME=%~dp0data\models"
set "PYTHONUTF8=1"
"%~dp0runtime\python\python.exe" -m voicebook
if errorlevel 1 pause
