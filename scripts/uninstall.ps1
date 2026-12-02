<#
  Voicebook Deinstallation

  Macht rückgängig, was Installieren.bat AUSSERHALB des Voicebook-Ordners
  verändert hat, und zwar nur das, was Voicebook selbst installiert hat
  (steht in install-state.json):

    VB-CABLE                     Treiber + Geräte "CABLE Input/Output" entfernen
    Microsoft VC++ Runtime       nur nach Rückfrage (viele Spiele brauchen sie)

  Alles andere (Python, Pakete, Modelle, Caches, Aufnahmen, Stimmen) liegt im
  Ordner selbst. Den löschst du danach einfach.

  Parameter:
    -Yes   keine Rückfragen (VC++ Runtime wird dann auch entfernt)
#>
param([switch]$Yes)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$Root      = Split-Path -Parent $PSScriptRoot
$StateFile = Join-Path $Root "install-state.json"
$PyDir     = Join-Path $Root "runtime\python"

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }

function Invoke-Admin([string]$script) {
    # Führt einen Block in einem eigenen PowerShell mit Adminrechten aus (eine Windows-Abfrage)
    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
    $enc = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($script))
    $args = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", $enc)
    if ($isAdmin) { $p = Start-Process powershell -ArgumentList $args -NoNewWindow -Wait -PassThru }
    else { $p = Start-Process powershell -ArgumentList $args -Verb RunAs -Wait -PassThru }
    return $p.ExitCode
}

Write-Host "Voicebook Deinstallation ($Root)" -ForegroundColor Green

# --- 1. Laufendes Voicebook beenden -----------------------------------------
Step "Beende Voicebook, falls es läuft"
Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($PyDir, [StringComparison]::OrdinalIgnoreCase) } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; Write-Host "Beendet: PID $($_.ProcessId)" }

# --- 2. Was hat Voicebook installiert? ---------------------------------------
$state = @{}
if (Test-Path $StateFile) {
    (Get-Content $StateFile -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $state[$_.Name] = $_.Value }
}
if ($state.Count -eq 0) {
    Write-Host "Voicebook hat außerhalb des Ordners nichts installiert (VB-CABLE und VC++ Runtime waren schon da oder wurden übersprungen)."
}
$reboot = $false

# --- 3. VB-CABLE ------------------------------------------------------------
if ($state.ContainsKey("vbcable")) {
    Step "Entferne VB-CABLE (Windows fragt nach Adminrechten)"
    $rc = Invoke-Admin @'
$devs = @(Get-CimInstance Win32_PnPSignedDriver | Where-Object {
    $_.DeviceName -like "*VB-Audio Virtual Cable*" -or $_.FriendlyName -like "*VB-Audio Virtual Cable*" })
foreach ($d in $devs) { pnputil /remove-device "$($d.DeviceID)" | Out-Host }
foreach ($inf in ($devs.InfName | Where-Object { $_ -like "oem*.inf" } | Sort-Object -Unique)) {
    pnputil /delete-driver $inf /uninstall /force | Out-Host
}
if ($devs.Count -eq 0) { Write-Host "VB-CABLE war nicht (mehr) installiert." }
exit 0
'@
    if ($rc -eq 0) { $state.Remove("vbcable"); $reboot = $true; Write-Host "VB-CABLE entfernt." -ForegroundColor Green }
    else { Write-Host "VB-CABLE konnte nicht entfernt werden (abgebrochen?)." -ForegroundColor Yellow }
}

# --- 4. VC++ Runtime --------------------------------------------------------
if ($state.ContainsKey("vcredist")) {
    Step "Microsoft Visual C++ Runtime"
    Write-Host "Voicebook hat sie installiert. Viele Spiele und Programme nutzen sie aber auch;"
    Write-Host "wurde seitdem etwas installiert, das sie braucht, startet es danach evtl. nicht mehr."
    $answer = if ($Yes) { "j" } else { Read-Host "Trotzdem entfernen? [j/N]" }
    if ($answer -match "^[jJyY]") {
        $vcExe = Join-Path $env:TEMP "vc_redist.x64.exe"
        Invoke-WebRequest "https://aka.ms/vs/17/release/vc_redist.x64.exe" -OutFile $vcExe
        $p = Start-Process $vcExe -ArgumentList "/uninstall", "/quiet", "/norestart" -Verb RunAs -Wait -PassThru
        Remove-Item $vcExe -ErrorAction SilentlyContinue
        if ($p.ExitCode -in 0, 3010) { $state.Remove("vcredist"); $reboot = $true; Write-Host "VC++ Runtime entfernt." -ForegroundColor Green }
        else { Write-Host "VC++ Runtime: Exitcode $($p.ExitCode), evtl. über Windows-Einstellungen > Apps entfernen." -ForegroundColor Yellow }
    } else {
        Write-Host "VC++ Runtime bleibt installiert."
    }
}

# --- 5. Zustand speichern ---------------------------------------------------
if ($state.Count -eq 0) { Remove-Item $StateFile -ErrorAction SilentlyContinue }
else { $state | ConvertTo-Json | Set-Content -Encoding utf8 $StateFile }

Write-Host ""
Write-Host "Fertig. Jetzt kannst du den Ordner löschen:" -ForegroundColor Green
Write-Host "  $Root"
Write-Host "Darin liegen auch deine Aufnahmen, Stimmen und Sounds (data\). Vorher sichern, falls du sie behalten willst."
Write-Host "In Discord ggf. das Eingabegerät wieder auf dein Headset stellen."
if ($reboot) { Write-Host "Bitte den PC einmal neu starten, damit der Treiber vollständig entfernt ist." -ForegroundColor Yellow }
