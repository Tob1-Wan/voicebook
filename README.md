# Voicebook

Lokales Voice-Cloning-Tool für Windows: Voicebook schneidet Discord-Sprachchats mit, trennt die Aufnahme
automatisch nach Sprechern, klont die Stimmen mit Qwen3-TTS und spielt vertonte Sätze per Tastenkombi
zusammen mit deinem Headset-Mikro über ein virtuelles Audiogerät zurück in Discord. Alles läuft lokal auf
deinem PC, es werden keine Audiodaten an externe Dienste geschickt.

> [!WARNING]
> **Nur für Bildungs- und Forschungszwecke.** Voice-Cloning kann missbraucht werden. Bitte lies den
> [Haftungsausschluss](#haftungsausschluss) vollständig, bevor du Voicebook installierst oder benutzt.
> Klone niemals die Stimme einer Person ohne deren ausdrückliche Einwilligung.

## Features

1. **Discord mitschneiden** – nur der Discord-Prozess (Per-App-Loopback via ProcTap), kein Bot, kein Spiel-Sound.
2. **Stimmen automatisch trennen** – Sprache finden (Silero-VAD), Sprecher-Merkmale mit dem Encoder des
   Qwen-Klonmodells, Clustering mit automatischer Sprecherzahl. Clips (2,5–15 s) werden unbearbeitet aus dem
   Original geschnitten, mit Whisper transkribiert und nach Emotion sortiert. Bekannte Stimmen werden in neuen
   Aufnahmen wiedererkannt. In der WebUI bestätigen, benennen, zusammenführen, löschen.
3. **Sätze vertonen** – Qwen3-TTS Base klont aus einem passenden Clip (Stimme + Emotion), anhören, neu würfeln.
4. **Soundboard** – globale Tastenkombis (z. B. Strg+Shift+1), Clip + Headset-Mikro gemischt auf VB-CABLE,
   in Discord „CABLE Output“ als Mikro wählen. Optional selbst mithören, Stopp-Kombi.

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
- Mitschnitt läuft über Windows-Prozess-Loopback, Tastenkombis über RegisterHotKey: Voicebook greift nicht ins Spiel ein.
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

## Installation (pro PC einmal)

Voraussetzungen: Windows 10 (2004+) oder 11, aktueller NVIDIA-Treiber (mind. 570), Internet für die Erstinstallation.
Alles andere holt der Installer: Python, PyTorch, Modelle, Microsoft-VC++-Runtime und VB-CABLE
(die letzten beiden brauchen einmal Adminrechte, VB-CABLE zusätzlich ein Treiber-OK und evtl. einen Neustart).

1. `Voicebook-x.y.z.zip` (unter *Actions → build → Artifacts* oder *Releases*) entpacken, z. B. nach `D:\Voicebook`.
2. **`Installieren.bat`** doppelklicken. Lädt uv, ein eigenes Python 3.12, PyTorch passend zur GPU und das Qwen-Modell, alles in diesen Ordner (~10 GB).
3. **`Starten.bat`** doppelklicken. Die WebUI öffnet sich unter <http://127.0.0.1:7861>.

Getestet mit:

| GPU | PyTorch | TTS-Modell (automatisch) |
|---|---|---|
| RTX 5070 Ti (Blackwell, 16 GB) | CUDA 13.0 bzw. 12.8 | Qwen3-TTS 1.7B Base |
| RTX 3050 (Ampere) | CUDA 13.0 / 12.8 / 12.6 | Qwen3-TTS 0.6B Base |

Optionen: `Installieren.bat -SkipCable` (VB-CABLE nicht installieren), `Installieren.bat -SkipModels` (Modell erst beim ersten Vertonen laden), `Installieren.bat -Reinstall` (Laufzeit neu aufsetzen, z. B. nach Treiber-Update).
Das Modell lässt sich in `data\settings.json` über `"tts_model"` festlegen (`"auto"` = nach VRAM).

## Deinstallieren

`Deinstallieren.bat` macht alles rückgängig, was die Installation außerhalb des Ordners verändert hat,
aber nur, was Voicebook selbst installiert hat: VB-CABLE wird entfernt, die VC++-Runtime nach Rückfrage
(viele Spiele brauchen sie). Python, Pakete, Modelle und Caches liegen ohnehin im Ordner, nichts im
Benutzerprofil oder in der Registry. Danach den Ordner löschen, fertig.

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

## Verwendete Modelle und Bibliotheken

Voicebook bündelt keine Modelle, der Installer lädt sie von Hugging Face bzw. PyPI. Für jedes Modell und jede
Bibliothek gelten deren eigene Lizenz- und Nutzungsbedingungen, die du selbst prüfen und einhalten musst:

- [Qwen3-TTS](https://huggingface.co/Qwen) (Voice Cloning, Sprecher-Merkmale)
- [Whisper](https://huggingface.co/openai/whisper-large-v3-turbo) (Transkription)
- [emotion2vec+](https://huggingface.co/emotion2vec/emotion2vec_plus_large) über FunASR (Emotionserkennung, optional)
- [Silero VAD](https://github.com/snakers4/silero-vad) (Spracherkennung)
- [ProcTap](https://pypi.org/project/proc-tap/) (Per-App-Mitschnitt)
- [VB-CABLE](https://vb-audio.com/Cable/) (virtuelles Audiogerät, Donationware von VB-Audio)

## Haftungsausschluss

**Voicebook ist ausschließlich für Bildungs- und Forschungszwecke gedacht**, etwa um zu verstehen, wie
Sprechertrennung und Voice-Cloning funktionieren und wie leicht sich Stimmen heute nachahmen lassen.

- **Keine Gewährleistung, keine Haftung.** Die Software wird so bereitgestellt, wie sie ist („as is“), ohne
  jegliche ausdrückliche oder stillschweigende Gewährleistung, insbesondere für Funktionsfähigkeit,
  Fehlerfreiheit oder Eignung für einen bestimmten Zweck. Die Autoren haften nicht für Schäden, Verluste,
  Rechtsverletzungen oder sonstige Folgen, die aus der Nutzung oder Nichtnutzbarkeit der Software entstehen,
  soweit gesetzlich zulässig.
- **Eigene Verantwortung.** Wer Voicebook installiert oder benutzt, tut das auf eigenes Risiko und ist allein
  für die Nutzung und die erzeugten Inhalte verantwortlich.
- **Einwilligung einholen.** Nimm nur Personen auf und klone nur Stimmen von Personen, die vorher
  ausdrücklich zugestimmt haben, und zwar sowohl dem Mitschnitt als auch dem Klonen und der Wiedergabe ihrer
  geklonten Stimme. Die Einwilligung kann jederzeit widerrufen werden, lösche dann Clips und Stimmen.
- **Missbrauch ist untersagt.** Verboten ist insbesondere, geklonte Stimmen zu nutzen, um andere zu täuschen,
  sich als eine andere Person auszugeben, zu betrügen (z. B. Enkeltrick, Social Engineering, Umgehen von
  Stimm-Authentifizierung), zu belästigen, zu verleumden, Desinformation zu verbreiten oder Personen ohne
  deren Zustimmung Äußerungen in den Mund zu legen.
- **Gesetze und Nutzungsbedingungen beachten.** Halte die in deinem Land geltenden Gesetze ein, in Deutschland
  z. B. die Vertraulichkeit des nicht öffentlich gesprochenen Wortes (§ 201 StGB), das allgemeine
  Persönlichkeitsrecht und die DSGVO. Beachte außerdem die
  [Nutzungsbedingungen](https://discord.com/terms) und
  [Community-Richtlinien](https://discord.com/guidelines) von Discord sowie die Lizenzen der verwendeten
  Modelle.
- **Kennzeichnen.** Mache für alle Zuhörer erkennbar, wenn eine Stimme künstlich erzeugt ist.

Voicebook steht in keiner Verbindung zu Discord, Alibaba/Qwen, OpenAI oder VB-Audio. Alle Marken gehören
ihren jeweiligen Inhabern.

Dieser Hinweis ist keine Rechtsberatung. Wenn du dir unsicher bist, ob eine Nutzung erlaubt ist, lass es.
