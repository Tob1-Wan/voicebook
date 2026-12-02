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
set "MODELSCOPE_CACHE=%~dp0data\models\modelscope"
set "TORCH_HOME=%~dp0data\models\torch"
set "XDG_CACHE_HOME=%~dp0runtime\cache"
set "PYTHONUTF8=1"
"%~dp0runtime\python\python.exe" -m voicebook
if errorlevel 1 pause
