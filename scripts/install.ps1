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
    -SkipCable    VB-CABLE nicht automatisch installieren
    -Reinstall    runtime\ löschen und neu aufsetzen
#>
param(
    [switch]$SkipModels,
    [switch]$SkipCable,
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
$env:MODELSCOPE_CACHE       = Join-Path $Data "models\modelscope"
$env:TORCH_HOME             = Join-Path $Data "models\torch"
$env:XDG_CACHE_HOME         = Join-Path $Runtime "cache"
$StateFile                  = Join-Path $Root "install-state.json"

# Merkt sich, was außerhalb des Ordners installiert wurde (für Deinstallieren.bat).
# Liegt nicht in runtime\, damit es ein -Reinstall übersteht.
function Save-State($key) {
    $state = @{}
    if (Test-Path $StateFile) {
        (Get-Content $StateFile -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $state[$_.Name] = $_.Value }
    }
    $state[$key] = (Get-Date).ToString("s")
    $state | ConvertTo-Json | Set-Content -Encoding utf8 $StateFile
}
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

# --- 2b. Microsoft Visual C++ Runtime (braucht PyTorch unter Windows) ------
$vc = Get-ItemProperty "HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64" -ErrorAction SilentlyContinue
if (-not $vc -or $vc.Installed -ne 1) {
    Step "Installiere Microsoft Visual C++ Runtime (Windows fragt nach Adminrechten)"
    $vcExe = Join-Path $Runtime "vc_redist.x64.exe"
    Invoke-WebRequest "https://aka.ms/vs/17/release/vc_redist.x64.exe" -OutFile $vcExe
    $p = Start-Process $vcExe -ArgumentList "/install", "/quiet", "/norestart" -Verb RunAs -Wait -PassThru
    Remove-Item $vcExe -ErrorAction SilentlyContinue
    if ($p.ExitCode -in 0, 3010) { Save-State "vcredist" }
    elseif ($p.ExitCode -ne 1638) { Write-Host "VC++ Runtime: Exitcode $($p.ExitCode)" -ForegroundColor Yellow }
}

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
    Step "Lade KI-Modelle (einmalig, einige GB): Qwen3-TTS, Whisper, emotion2vec, Demucs"
    $env:VOICEBOOK_ROOT = $Root
    Push-Location $Root
    & $Py -m voicebook.prefetch
    $rc = $LASTEXITCODE
    Pop-Location
    if ($rc -ne 0) { Write-Host "Modell-Download unvollständig, fehlende Modelle werden beim ersten Gebrauch geladen." -ForegroundColor Yellow }
}

# --- 7. Virtuelles Kabel (VB-CABLE) ----------------------------------------
# Ein Audiotreiber lässt sich nicht portabel mitliefern und darf laut VB-Audio
# auch nicht einfach weitergegeben werden. Deshalb: offizielles Paket laden und
# den Original-Installer starten (Windows fragt nach Adminrechten + Treiber-OK).
function Test-Cable {
    & $Py -c "from voicebook.playback.router import list_devices as l; import sys; sys.exit(0 if l()['cable'] else 1)" 2>$null
    return ($LASTEXITCODE -eq 0)
}
if (-not $SkipCable -and -not (Test-Cable)) {
    Step "Installiere VB-CABLE (virtuelles Mikrofon für Discord)"
    Write-Host "Windows fragt gleich nach Adminrechten und ob der Treiber von VB-Audio installiert werden soll: beides bestätigen."
    $cableDir = Join-Path $Runtime "vbcable"
    $zip = Join-Path $Runtime "vbcable.zip"
    $got = $false
    foreach ($v in 45, 44, 43) {
        try {
            Invoke-WebRequest "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack$v.zip" -OutFile $zip
            $got = $true; break
        } catch { }
    }
    if ($got) {
        Expand-Archive $zip -DestinationPath $cableDir -Force
        Remove-Item $zip
        $setup = Get-ChildItem $cableDir -Recurse -Filter "VBCABLE_Setup_x64.exe" | Select-Object -First 1
        if ($setup) {
            $p = Start-Process $setup.FullName -ArgumentList "-i", "-h" -Verb RunAs -Wait -PassThru
            Save-State "vbcable"
            Start-Sleep -Seconds 3
            if (Test-Cable) {
                Write-Host "VB-CABLE installiert." -ForegroundColor Green
            } else {
                Write-Host "VB-CABLE ist installiert, wird aber erst nach einem Neustart sichtbar. Bitte PC neu starten." -ForegroundColor Yellow
            }
        }
        Remove-Item -Recurse -Force $cableDir -ErrorAction SilentlyContinue
    } else {
        Write-Host "VB-CABLE konnte nicht geladen werden. Manuell: https://vb-audio.com/Cable/" -ForegroundColor Yellow
    }
}

# Cache aufräumen, spart mehrere GB
Remove-Item -Recurse -Force $env:UV_CACHE_DIR -ErrorAction SilentlyContinue

Write-Host "`nFertig! Voicebook mit Starten.bat öffnen." -ForegroundColor Green
