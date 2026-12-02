<#
  Voicebook One-Click-Installer (Windows 10 2004+ / Windows 11)

  Legt alles im Voicebook-Ordner an, nichts wird systemweit installiert:
    runtime\uv\       uv (Paketmanager)
    runtime\python\   eigenes Python 3.12 inkl. aller Pakete
    data\models\      Qwen-Modelle (Hugging-Face-Cache)

  PyTorch wird passend zur GPU gewählt:
    RTX 50xx (Blackwell, z. B. 5070 Ti) braucht CUDA 12.8+  -> cu130 / cu128
    RTX 30xx (Ampere, z. B. 3050) läuft mit allen Builds     -> cu130 / cu128 / cu126
    keine NVIDIA-GPU                                          -> CPU (langsam)

  Parameter:
    -SkipModels   Modelle nicht vorab herunterladen (passiert sonst beim ersten Vertonen)
    -Reinstall    runtime\ löschen und neu aufsetzen
#>
param(
    [switch]$SkipModels,
    [switch]$Reinstall
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # macht Invoke-WebRequest deutlich schneller

$Root    = Split-Path -Parent $PSScriptRoot
$Runtime = Join-Path $Root "runtime"
$UvDir   = Join-Path $Runtime "uv"
$Uv      = Join-Path $UvDir "uv.exe"
$PyDir   = Join-Path $Runtime "python"
$Py      = Join-Path $PyDir "python.exe"
$Data    = Join-Path $Root "data"

$env:UV_CACHE_DIR           = Join-Path $Runtime "cache"
$env:UV_PYTHON_INSTALL_DIR  = Join-Path $Runtime "pythons"
$env:UV_LINK_MODE           = "copy"
$env:UV_HTTP_TIMEOUT        = "300"
$env:HF_HOME                = Join-Path $Data "models"
$env:PYTHONUTF8             = "1"

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Fail($msg) { Write-Host "`nFEHLER: $msg" -ForegroundColor Red; exit 1 }

Write-Host "Voicebook Installation in $Root" -ForegroundColor Green

if ($Reinstall -and (Test-Path $Runtime)) {
    Step "Entferne alte Laufzeit"
    Remove-Item -Recurse -Force $Runtime
}
New-Item -ItemType Directory -Force -Path $Runtime, $Data | Out-Null

# --- 1. uv ------------------------------------------------------------------
if (-not (Test-Path $Uv)) {
    Step "Lade uv herunter"
    $zip = Join-Path $Runtime "uv.zip"
    Invoke-WebRequest "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" -OutFile $zip
    Expand-Archive $zip -DestinationPath $UvDir -Force
    Remove-Item $zip
}

# --- 2. Eigenes Python 3.12 -------------------------------------------------
if (-not (Test-Path $Py)) {
    Step "Installiere portables Python 3.12"
    # --no-bin/--no-registry: keine Spuren außerhalb des Ordners
    & $Uv python install 3.12 --no-bin --no-registry
    if ($LASTEXITCODE -ne 0) { Fail "Python-Installation fehlgeschlagen." }
    # Das gerade installierte Python direkt im Ordner suchen (nicht "uv python find",
    # das könnte ein anderes Python auf dem System liefern)
    $found = Get-ChildItem $env:UV_PYTHON_INSTALL_DIR -Directory -Filter "cpython-3.12*" |
        Where-Object { -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) } |   # uv legt Verknüpfungen an
        Where-Object { Test-Path (Join-Path $_.FullName "python.exe") } | Select-Object -First 1
    if (-not $found) { Fail "Installiertes Python nicht gefunden." }
    # In festen Ordner verschieben, damit Starten.bat es immer findet
    Move-Item $found.FullName $PyDir
    Remove-Item -Recurse -Force $env:UV_PYTHON_INSTALL_DIR -ErrorAction SilentlyContinue
}
& $Py -c "import sys; print('Python', sys.version.split()[0], 'in', sys.prefix)"
if ($LASTEXITCODE -ne 0) { Fail "Portables Python startet nicht. Bitte mit -Reinstall erneut versuchen." }
# Das ist unser privates Python, Pakete dürfen direkt hinein
Get-ChildItem $PyDir -Recurse -Filter "EXTERNALLY-MANAGED" -ErrorAction SilentlyContinue | Remove-Item -Force

function UvPip { & $Uv pip install --python $Py --break-system-packages @args | Out-Host; return $LASTEXITCODE }

# --- 3. GPU erkennen und passendes PyTorch ---------------------------------
Step "Erkenne Grafikkarte"
$gpuName = $null; $driver = 0.0
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($smi) {
    $line = (& nvidia-smi --query-gpu=name,driver_version --format=csv,noheader | Select-Object -First 1)
    if ($line) {
        $parts = $line.Split(",") | ForEach-Object { $_.Trim() }
        $gpuName = $parts[0]
        $driver = [double]($parts[1] -replace '^(\d+\.\d+).*', '$1')
    }
}

if ($gpuName) {
    Write-Host "Gefunden: $gpuName (Treiber $driver)"
    $isBlackwell = $gpuName -match "RTX\s*50\d\d|Blackwell"
    $candidates = @()
    if ($driver -ge 580) { $candidates += "cu130" }
    if ($driver -ge 570) { $candidates += "cu128" }
    if (-not $isBlackwell -and $driver -ge 560) { $candidates += "cu126" }
    if ($candidates.Count -eq 0) {
        Fail "Der NVIDIA-Treiber ($driver) ist zu alt. Bitte aktuellen Game-Ready- oder Studio-Treiber installieren (mind. 570) und Installieren.bat erneut starten."
    }
} else {
    Write-Host "Keine NVIDIA-GPU gefunden, installiere CPU-Version (sehr langsam)." -ForegroundColor Yellow
    $candidates = @("cpu")
}

$torchOk = $false
foreach ($c in $candidates) {
    Step "Installiere PyTorch ($c)"
    $rc = UvPip torch torchaudio --index-url "https://download.pytorch.org/whl/$c"
    if ($rc -eq 0) { $torchOk = $true; break }
    Write-Host "PyTorch $c nicht verfügbar, versuche nächste Variante ..." -ForegroundColor Yellow
}
if (-not $torchOk) { Fail "PyTorch konnte nicht installiert werden." }

# torch/torchaudio festnageln, damit die restlichen Pakete sie nicht durch CPU-Builds ersetzen
$constraints = Join-Path $Runtime "torch-constraints.txt"
& $Py -c "import torch, torchaudio; print(f'torch=={torch.__version__}'); print(f'torchaudio=={torchaudio.__version__}')" |
    Set-Content -Encoding ascii $constraints

# --- 4. Restliche Pakete -----------------------------------------------------
Step "Installiere Voicebook-Pakete"
$rc = UvPip -r (Join-Path $Root "requirements\base.txt") -r (Join-Path $Root "requirements\ml.txt") -c $constraints
if ($rc -ne 0) { Fail "Paketinstallation fehlgeschlagen." }

Step "Installiere Emotionserkennung (optional)"
$rc = UvPip -r (Join-Path $Root "requirements\emotion.txt") -c $constraints
if ($rc -ne 0) { Write-Host "Emotionserkennung nicht installiert, Emotionen lassen sich dann nur manuell setzen." -ForegroundColor Yellow }

# --- 5. Test -----------------------------------------------------------------
Step "Prüfe GPU in PyTorch"
& $Py -c @"
import torch
print('PyTorch', torch.__version__, '| CUDA', torch.version.cuda)
if torch.cuda.is_available():
    p = torch.cuda.get_device_properties(0)
    print('GPU OK:', p.name, f'{p.total_memory/1024**3:.1f} GB', f'sm_{p.major}{p.minor}')
    torch.ones(1, device='cuda').add_(1)  # echter Kernel-Test (schlägt bei falschem Build fehl)
else:
    print('Keine CUDA-GPU nutzbar, Voicebook läuft auf der CPU.')
"@
if ($LASTEXITCODE -ne 0) { Fail "PyTorch-GPU-Test fehlgeschlagen. Treiber aktualisieren und mit -Reinstall erneut versuchen." }

# --- 6. Modelle vorab laden -------------------------------------------------
if (-not $SkipModels) {
    Step "Lade KI-Modelle (einmalig, einige GB): Qwen3-TTS, Whisper, emotion2vec"
    $env:VOICEBOOK_ROOT = $Root
    Push-Location $Root
    & $Py -m voicebook.prefetch
    $rc = $LASTEXITCODE
    Pop-Location
    if ($rc -ne 0) { Write-Host "Modell-Download unvollständig, fehlende Modelle werden beim ersten Gebrauch geladen." -ForegroundColor Yellow }
}

# --- 7. Virtuelles Kabel prüfen ---------------------------------------------
& $Py -c "from voicebook.playback.router import list_devices as l; import sys; sys.exit(0 if l()['cable'] else 1)" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "`nHinweis: Kein virtuelles Kabel gefunden. Für die Ausgabe in Discord bitte VB-CABLE installieren:" -ForegroundColor Yellow
    Write-Host "  https://vb-audio.com/Cable/  (ZIP entpacken, VBCABLE_Setup_x64.exe als Admin ausführen, neu starten)" -ForegroundColor Yellow
}

# Cache aufräumen, spart mehrere GB
Remove-Item -Recurse -Force $env:UV_CACHE_DIR -ErrorAction SilentlyContinue

Write-Host "`nFertig! Voicebook mit Starten.bat öffnen." -ForegroundColor Green
