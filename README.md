# Voicebook

Privates, lokales Voice-Cloning-Tool. **Nicht zur Veröffentlichung gedacht.**

1. **Discord mitschneiden** – nur der Discord-Prozess (Per-App-Loopback), kein Bot, kein Spiel-Sound. *(Schritt 2)*
2. **Stimmen automatisch trennen** – erkennt, wie viele Sprecher es sind, und schneidet Clips pro Stimme. In der WebUI bestätigen, benennen oder löschen. *(Schritt 2)*
3. **Sätze vertonen** – Voice Cloning mit Qwen3-TTS aus den bestätigten Clips, wahlweise mit Emotion. *(Schritt 3)*
4. **Soundboard** – Clips auf Tastenkombis (z. B. Strg+Shift+1, Alt+Numpad3) legen und zusammen mit dem Headset-Mikro über ein virtuelles Kabel in Discord abspielen. *(Schritt 4)*

## Grundregel Audio: keine Bearbeitung

Die Stimmen sollen nach dem Klonen genauso klingen wie im Discord, auch mit schlechtem Mikro.
Darum gibt es **kein Denoise, keine Normalisierung, keinen EQ/Kompressor und kein unnötiges Resampling**.
Details: [`voicebook/audio/policy.py`](voicebook/audio/policy.py).

## Emotionen

Das Klon-Modell (Qwen3-TTS Base) hat keinen Emotions-Regler, es übernimmt Klang *und* Sprechweise
aus dem Referenz-Clip. Deshalb bekommt jeder Clip einer Stimme eine Emotion (automatisch per
emotion2vec+ erkannt, in der UI änderbar). Wählst du beim Satz z. B. „Wütend“, nimmt Voicebook einen
wütenden Clip derselben Person als Vorlage. Gibt es keinen, fällt es auf „Neutral“ zurück und zeigt das an.

- **Grund-Emotionen** (automatisch erkannt): Neutral, Fröhlich, Wütend, Traurig, Überrascht, Ängstlich, Angeekelt
- **Feine Emotionen** (per Hand an Clips, mit Ersatz): Genervt, Schreiend, Frustriert → Wütend ·
  Sarkastisch, Gelangweilt, Flüsternd, Entspannt → Neutral · Müde, Enttäuscht → Traurig ·
  Aufgeregt, Lachend, Stolz, Liebevoll → Fröhlich · Verwirrt, Schockiert → Überrascht · Nervös → Ängstlich
- **Eigene Emotionen** im Tab „Emotionen“ anlegen (Name, Emoji, Ersatz-Emotion)

Beispiel: Satz auf „Genervt“, die Stimme hat aber keinen genervten Clip → Voicebook nimmt einen wütenden, sonst einen neutralen.

## Tastenkombis

Ins Feld klicken und die Kombi drücken. Erlaubt sind Strg/Alt/Shift/Win + eine Taste, oder F-Tasten
und Numpad-Tasten allein. Einzelne Buchstaben/Zahlen (würden beim Tippen und Zocken auslösen),
Windows-Kombis wie Alt+F4 und doppelt belegte Kombis werden abgelehnt.

## Installation (pro PC einmal)

Voraussetzungen: Windows 10 (2004+) oder 11, aktueller NVIDIA-Treiber (mind. 570), Internet für die Erstinstallation.

1. `Voicebook-x.y.z.zip` (unter *Actions → build → Artifacts* oder *Releases*) entpacken, z. B. nach `D:\Voicebook`.
2. **`Installieren.bat`** doppelklicken. Lädt uv, ein eigenes Python 3.12, PyTorch passend zur GPU und das Qwen-Modell, alles in diesen Ordner (~10 GB).
3. **`Starten.bat`** doppelklicken. Die WebUI öffnet sich unter <http://127.0.0.1:7861>.

| PC | GPU | PyTorch | TTS-Modell (automatisch) |
|---|---|---|---|
| Hauptsystem | RTX 5070 Ti (Blackwell, 16 GB) | CUDA 13.0 bzw. 12.8 | Qwen3-TTS 1.7B Base |
| Zweit-PC | RTX 3050 (Ampere) | CUDA 13.0 / 12.8 / 12.6 | Qwen3-TTS 0.6B Base |

Optionen: `Installieren.bat -SkipModels` (Modell erst beim ersten Vertonen laden), `Installieren.bat -Reinstall` (Laufzeit neu aufsetzen, z. B. nach Treiber-Update).
Das Modell lässt sich in `data\settings.json` über `"tts_model"` festlegen (`"auto"` = nach VRAM).

## Ordner

```
Installieren.bat / Starten.bat
runtime\   Python + Pakete (vom Installer, nicht mitkopieren, pro PC neu installieren)
data\      deine Daten: Mitschnitte, Stimmen, Sounds, Modelle, Einstellungen
voicebook\ Programmcode (Backend + WebUI)
```

**Update:** neue ZIP über den alten Ordner entpacken, `data\` und `runtime\` bleiben erhalten. Bei geänderten Paketen `Installieren.bat` erneut ausführen.
**Anderer PC:** `data\` (ohne `models\`, wenn Platz knapp ist) rüberkopieren.

## Entwicklung

```bash
uv run --no-project --python 3.12 --with-requirements requirements/base.txt --with-requirements requirements/dev.txt pytest
python scripts/build_zip.py   # -> dist/Voicebook-<version>.zip
```
