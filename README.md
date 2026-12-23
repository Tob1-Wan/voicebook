# Voicebook

Privates, lokales Voice-Cloning-Tool für **Windows und Linux**. **Nicht zur Veröffentlichung gedacht.**

1. **Discord mitschneiden** – nur der Discord-Prozess (Windows: Per-App-Loopback via ProcTap, Linux: PipeWire/PulseAudio), kein Bot, kein Spiel-Sound.
2. **Stimmen automatisch trennen** – Sprache finden (Silero-VAD), Sprecher-Merkmale mit dem Encoder des
   Qwen-Klonmodells, Clustering mit automatischer Sprecherzahl. Clips (2,5–15 s) werden unbearbeitet aus dem
   Original geschnitten, mit Whisper transkribiert und nach Emotion sortiert. Bekannte Stimmen werden in neuen
   Aufnahmen wiedererkannt. In der WebUI bestätigen, benennen, zusammenführen, löschen.
3. **Sätze vertonen** – Qwen3-TTS Base klont aus einem passenden Clip (Stimme + Emotion), anhören, neu würfeln.
4. **Soundboard** – globale Tastenkombis (z. B. Strg+Shift+1), Clip + Headset-Mikro gemischt auf VB-CABLE,
   in Discord „CABLE Output“ als Mikro wählen (Linux: „Voicebook-Mikrofon“, wird automatisch angelegt). Optional selbst mithören, Stopp-Kombi.

## Ingame-Modus (Schalter oben rechts: Discord | 🎮 Ingame)

Statt Discord wird der Ton eines **Spiels** mitgeschnitten, das Soundboard spielt in den **Ingame-Voicechat**.

1. Unter **Aufnahme** das Spiel wählen (Liste zeigt Programme, die gerade Ton ausgeben, oder exe-Namen eintippen, z. B. `cs2.exe`).
   Aufgenommen wird nur dieser Prozess: Spielgeräusche + Voicechat, kein Discord, kein eigenes Mikro.
2. **Auswerten** entfernt zuerst die Spielgeräusche per KI (Demucs, lokal auf der GPU, etwa 1/10 der Aufnahmelänge),
   dann werden die übrigen Stimmen wie gewohnt getrennt und geclippt. „▶ Stimmen“ an der Aufnahme spielt die Stimmen-Spur ab.
3. **Klang angleichen:** Sätze von Ingame-Stimmen werden nach dem Vertonen an den Referenz-Clip angeglichen
   (Klangfarbe, Bandbreite, Lautstärke, Grundrauschen), klingen also nach demselben Billig-Headset. Unter **Ausgabe**
   einstellbar: automatisch / immer / zusätzlich „Billig-Headset“ / aus.
4. Im Spiel als **Mikrofon „CABLE Output“** wählen. Optional unter **Ausgabe** ein eigenes „Ingame-Kabel“
   (z. B. zweites VB-CABLE), damit ein gleichzeitig laufendes Discord die Clips nicht hört.

**Grenzen (ehrlich):**
- Spiele ohne Mikrofon-Auswahl nehmen das Windows-Standard-Aufnahmegerät: „CABLE Output“ dort als Standard
  (und Standard-Kommunikationsgerät) setzen. Voicebook leitet dein Headset-Mikro weiter, du bist also weiter hörbar.
- **Push-to-Talk:** Clips gehen nur raus, solange die Sprechtaste gedrückt ist (oder Sprachaktivierung/offenes Mikro im Spiel).
- Die Rauschunterdrückung mancher Spiele kann Clips abschneiden oder dumpf machen.
- Spielt der Voicechat in einem eigenen Prozess (z. B. Overlay/Launcher statt Spiel), diesen Prozess wählen und
  „Spielgeräusche entfernen“ ggf. ausschalten.
- Die Trennung ist gut, aber nicht perfekt: NPC-Stimmen/Ansagen bleiben drin (werden eigene Sprecher, löschen),
  bei lauten Effekten mitten im Satz bleiben leise Reste. Solche Clips lieber löschen.
- Mitschnitt läuft über Windows-Prozess-Loopback bzw. PipeWire/PulseAudio, Tastenkombis über RegisterHotKey bzw. X11/evdev: Voicebook greift nicht ins Spiel ein.
  Ob ein Spiel oder sein Anti-Cheat virtuelle Mikrofone erlaubt, liegt beim Spiel.

## Grundregel Audio: keine Bearbeitung

Die Stimmen sollen nach dem Klonen genauso klingen wie im Discord, auch mit schlechtem Mikro.
Darum gibt es **kein Denoise, keine Normalisierung, keinen EQ/Kompressor und kein unnötiges Resampling**
(Ausnahmen nur im Ingame-Modus: Spielgeräusche entfernen und Klang an die Vorlage angleichen).
Details: [`voicebook/audio/policy.py`](voicebook/audio/policy.py).

## GPU nur bei Bedarf (zockt sich gut nebenbei)

Das Hauptprogramm (WebUI, Mitschnitt, Soundboard, Tastenkombis) nutzt die GPU gar nicht. Alle KI-Modelle laufen
in einem eigenen Prozess, der erst startet, wenn du **Auswerten** oder **Vertonen** klickst. 60 s nach der letzten
Aufgabe (einstellbar) wird er beendet, dann ist der Grafikspeicher komplett frei. Oben rechts zeigt „KI aus / KI
rechnet / KI geladen“ den Zustand, ein Klick darauf gibt die GPU sofort frei. Nach dem Mitschnitt wird
standardmäßig nicht automatisch ausgewertet.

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

## Erster Start

1. Discord starten, Sprachkanal betreten. In Voicebook unter **Aufnahme** „Discord-Mitschnitt starten“.
2. Nach dem Stoppen wird automatisch ausgewertet. Unter **Stimmen** sortieren, benennen, bestätigen.
   Zu viele/zu wenige Stimmen? Unter **Ausgabe** die Trennschärfe ändern und „Neu auswerten“.
3. Unter **Sätze** Text, Stimme und Emotion wählen, „Vertonen“, anhören, Tastenkombi setzen. Laufende und wartende Vertonungen zeigt das Popup unten rechts mit geschätztem Fortschritt; die Schätzung lernt aus Textlänge und den bisherigen Vertonungszeiten (`data/render_times.json`).
4. VB-CABLE installieren, in Discord Eingabegerät „CABLE Output“ wählen. Unter **Ausgabe** dein Headset-Mikro
   wählen. Tastenkombi drücken: Discord hört Mikro + Clip.

## Installation unter Windows (pro PC einmal)

Voraussetzungen: Windows 10 (2004+) oder 11, aktueller NVIDIA-Treiber (mind. 570), Internet für die Erstinstallation.
Alles andere holt der Installer: Python, PyTorch, Modelle, Microsoft-VC++-Runtime und VB-CABLE
(die letzten beiden brauchen einmal Adminrechte, VB-CABLE zusätzlich ein Treiber-OK und evtl. einen Neustart).

1. `Voicebook-x.y.z.zip` (unter *Actions → build → Artifacts* oder *Releases*) entpacken, z. B. nach `D:\Voicebook`.
2. **`Installieren.bat`** doppelklicken. Lädt uv, ein eigenes Python 3.12, PyTorch passend zur GPU und das Qwen-Modell, alles in diesen Ordner (~10 GB).
3. **`Starten.bat`** doppelklicken. Die WebUI öffnet sich unter <http://127.0.0.1:7861>.

Optionen: `Installieren.bat -SkipCable` (VB-CABLE nicht installieren), `Installieren.bat -SkipModels` (Modell erst beim ersten Vertonen laden), `Installieren.bat -Reinstall` (Laufzeit neu aufsetzen, z. B. nach Treiber-Update).

## Installation unter Linux (pro PC einmal)

Voraussetzungen: x86_64-Distribution mit PipeWire oder PulseAudio (Ubuntu, Fedora, Arch, openSUSE, …), NVIDIA-Treiber
ab 570. Es ist dieselbe ZIP wie für Windows.

```bash
unzip Voicebook-x.y.z.zip && cd Voicebook
./Installieren.sh     # ohne sudo
./Starten.sh
```

In Discord bzw. im Spiel als Mikrofon **„Voicebook-Mikrofon“** wählen. Voicebook legt es beim Start selbst an
(kein Treiber, kein VB-CABLE), es bleibt bis zum Abmelden bestehen. Discord darf als deb, Flatpak oder Snap
installiert sein, Vesktop & Co. gehen auch. Im Ingame-Modus werden native Spiele und Proton/Wine-Spiele erkannt.

Fehlen die Programme `pactl`, `parec` und `pacat`, bietet der Installer das Paket `pulseaudio-utils` (Arch: `libpulse`) an.
Optionen: `--skip-models`, `--reinstall`, `--hotkeys`.

**Tastenkombis:** Unter X11 gehen sie sofort überall. **Wayland** erlaubt keine globalen Kombis; ohne weitere
Einrichtung lösen sie dort nur aus, solange ein X11-Programm (z. B. ein Proton-Spiel) im Vordergrund ist. Für überall
fragt der Installer, ob er dich in die Gruppe `input` aufnehmen soll (später: `./Installieren.sh --hotkeys`, danach neu
anmelden). Das heißt aber: Alle deine Programme können dann Tastatureingaben mitlesen.

## Hardware

| PC | GPU | PyTorch | TTS-Modell (automatisch) |
|---|---|---|---|
| Hauptsystem | RTX 5070 Ti (Blackwell, 16 GB) | CUDA 13.0 bzw. 12.8 | Qwen3-TTS 1.7B Base |
| Zweit-PC | RTX 3050 (Ampere) | CUDA 13.0 / 12.8 / 12.6 | Qwen3-TTS 0.6B Base |

Das Modell lässt sich in `data/settings.json` über `"tts_model"` festlegen (`"auto"` = nach VRAM).

## Deinstallieren

`Deinstallieren.bat` macht alles rückgängig, was die Installation außerhalb des Ordners verändert hat,
aber nur, was Voicebook selbst installiert hat: VB-CABLE wird entfernt, die VC++-Runtime nach Rückfrage
(viele Spiele brauchen sie). Python, Pakete, Modelle und Caches liegen ohnehin im Ordner, nichts im
Benutzerprofil oder in der Registry. Danach den Ordner löschen, fertig.

Linux: `./Deinstallieren.sh` entfernt das virtuelle Mikrofon und macht die Gruppe `input` rückgängig, falls der
Installer sie eingerichtet hat. Ein nachinstalliertes Audio-Paket entfernt es nur nach Rückfrage.

## Ordner

```
Installieren.bat / Starten.bat   Windows
Installieren.sh / Starten.sh     Linux
runtime\   Python + Pakete (vom Installer, nicht mitkopieren, pro PC neu installieren)
data\      deine Daten: Mitschnitte, Stimmen, Sounds, Modelle, Einstellungen
voicebook\ Programmcode (Backend + WebUI)
```

**Update:** neue ZIP über den alten Ordner entpacken, `data\` und `runtime\` bleiben erhalten. Bei geänderten Paketen `Installieren.bat` bzw. `./Installieren.sh` erneut ausführen.
**Anderer PC:** `data\` (ohne `models\`, wenn Platz knapp ist) rüberkopieren, auch zwischen Windows und Linux.

## Entwicklung

```bash
uv run --no-project --python 3.12 --with-requirements requirements/base.txt --with-requirements requirements/dev.txt pytest
python scripts/build_zip.py   # -> dist/Voicebook-<version>.zip
```
