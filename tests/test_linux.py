"""Linux: Audio über PipeWire/PulseAudio und globale Tastenkombis.

Die Tests mit echtem Audiodienst bzw. X-Server laufen nur, wenn einer da ist (in der CI: beide).
"""

import os
import subprocess
import sys
import time

import numpy as np
import pytest
import soundfile as sf

if not sys.platform.startswith("linux"):
    pytest.skip("nur unter Linux", allow_module_level=True)

from voicebook import hotkeys, settings
from voicebook.audio import capture
from voicebook.linux import pulse
from voicebook.playback import hotkeys_linux as hk
from voicebook.playback.router import AudioRouter

SR = 48000

SINK_INPUTS = """Sink Input #49
\tDriver: PipeWire
\tVolume: front-left: 65536 / 100% / 0.00 dB,   front-right: 65536 / 100% / 0.00 dB
\t        balance 0.00
\tProperties:
\t\tapplication.name = "WEBRTC VoiceEngine"
\t\tapplication.process.id = "17"
\t\tapplication.process.binary = "Discord"

Sink Input #50
\tDriver: PipeWire
\tProperties:
\t\tapplication.name = "cs2.exe"
\t\tapplication.process.id = "4711"
\t\tapplication.process.binary = "wine64-preloader"
"""


def test_parse_and_match_streams():
    a, b = pulse.parse_list(SINK_INPUTS)
    assert a["index"] == 49 and a["props"]["application.process.binary"] == "Discord"
    assert pulse.match_streams([a, b], set(), capture.DISCORD_NAMES) == [a]  # Flatpak: nur der Name passt
    assert pulse.match_streams([a, b], {4711}, set()) == [b]
    assert pulse.match_streams([a, b], set(), {"CS2.exe"}) == [b]  # Proton
    assert pulse.stream_label(b["props"]) == "cs2.exe" and pulse.stream_label(a["props"]) == "Discord"
    sink = pulse.parse_list("Sink #1\n\tName: hw\n\tDescription: Kopfhörer: USB\n\tProperties:\n\t\ta = \"b\"\n")[0]
    assert sink["description"] == "Kopfhörer: USB"


def test_every_key_has_a_linux_code():
    assert set(hk.KEYS) == set(hotkeys._VK)
    assert len(set(hk.KEYS.values())) == len(hk.KEYS)
    assert hk.parse("Ctrl+Shift+1") == (frozenset({"Ctrl", "Shift"}), 2)


def test_keyboard_detection():
    listing = ("N: Name=\"AT Keyboard\"\nH: Handlers=sysrq kbd event3 leds \n\n"
               "N: Name=\"Maus\"\nH: Handlers=mouse0 event5 \n")
    assert hk.keyboard_devices(listing) == ["/dev/input/event3"]


def test_key_state_matches_exact_combo():
    s = hk.KeyState()
    s.combos = {hk.parse("Ctrl+Shift+1"): "a", hk.parse("F13"): "b"}
    assert s.event(1, 29, 1) is None and s.event(1, 42, 1) is None
    assert s.event(1, 2, 1) == "a"
    assert s.event(1, 2, 2) is None  # Wiederholung beim Halten
    assert s.event(1, 183, 1) is None  # F13 mit gedrücktem Strg+Shift ist eine andere Kombi
    s.event(1, 29, 0)
    s.event(1, 42, 0)
    assert s.event(2, 183, 1) == "b"


def test_evdev_listener_reads_keyboard(tmp_path, monkeypatch):
    fifo = str(tmp_path / "event0")
    os.mkfifo(fifo)
    keep = os.open(fifo, os.O_RDWR)  # Ersatz für /dev/input/eventN
    monkeypatch.setattr(hk, "_readable_keyboards", lambda: [fifo])
    fired = []
    lst = hk.HotkeyListener(fired.append)
    assert lst.backend == "evdev" and lst.note is None
    try:
        lst.set_combos(["Ctrl+Alt+K"])
        assert lst.registered == {"Ctrl+Alt+K": True}
        time.sleep(0.2)
        for code, value in ((29, 1), (56, 1), (37, 1), (37, 2), (37, 0), (56, 0), (37, 1), (37, 0), (29, 0)):
            os.write(keep, hk.EVENT.pack(0, 0, hk.EV_KEY, code, value))
        time.sleep(0.3)
        assert fired == ["Ctrl+Alt+K"]
    finally:
        lst.stop()
        os.close(keep)


# --- echter Audiodienst -------------------------------------------------------------
def _pulse_running() -> bool:
    try:
        pulse.pactl("info")
        return True
    except pulse.PulseError:
        return False


needs_pulse = pytest.mark.skipif(not _pulse_running(), reason="kein PipeWire/PulseAudio")


def _tone(path, freq, secs):
    t = np.arange(int(SR * secs)) / SR
    sf.write(str(path), np.repeat((0.3 * np.sin(2 * np.pi * freq * t))[:, None], 2, axis=1), SR, subtype="PCM_16")
    return path


def _strength(x, freq):
    """Amplitude eines Tons im Signal."""
    n = np.arange(len(x))
    return 2 * abs(np.mean(x * np.exp(-2j * np.pi * freq * n / SR)))


@pytest.fixture
def speakers():
    mod = pulse.pactl("load-module", "module-null-sink", "sink_name=vb_test_hw",
                      "sink_properties=device.description=Test-Kopfhörer").strip()
    yield "vb_test_hw"
    pulse.pactl("unload-module", mod)


def _play(wav, sink, name):
    return subprocess.Popen(["paplay", f"--device={sink}", f"--client-name={name}", str(wav)])


@needs_pulse
def test_records_only_the_target_app(tmp_path, speakers, monkeypatch):
    game, other = _tone(tmp_path / "a.wav", 440, 8), _tone(tmp_path / "b.wav", 1000, 8)
    monkeypatch.setattr(capture, "find_root_pid", lambda exe: None)  # nur über den Namen (wie Flatpak/Proton)
    procs = [_play(game, speakers, "spiel.exe"), _play(other, speakers, "Musik")]
    try:
        time.sleep(1)
        assert "spiel.exe" in [a["exe"] for a in capture.list_audio_apps()]
        rec = capture.Recorder()
        rec.start(mode="ingame", game="spiel.exe")
        time.sleep(5)
        path = rec.stop()
    finally:
        for p in procs:
            p.kill()
            p.wait()
    x, sr = sf.read(str(path), dtype="float32")
    assert sr == SR and x.shape[1] == 2 and 4 < len(x) / SR < 6
    mid = x[2 * SR:4 * SR, 0]  # PulseAudio liefert je nach Puffer erst nach bis zu 1 s
    assert _strength(mid, 440) > 0.25 and _strength(mid, 1000) < 0.002
    # lückenlos: ein reiner Sinus bleibt nach Abzug des Tons praktisch still
    n = np.arange(len(mid))
    c = 2 * np.mean(mid * np.exp(-2j * np.pi * 440 * n / SR))
    assert np.max(np.abs(mid - np.real(c * np.exp(2j * np.pi * 440 * n / SR)))) < 0.01


@needs_pulse
def test_router_sends_mic_and_clip_to_virtual_mic(tmp_path, speakers):
    pulse.ensure_cable()
    # "Headset": Aufnahmegerät, auf dem dauerhaft ein 300-Hz-Ton liegt
    mods = [pulse.pactl("load-module", "module-null-sink", "sink_name=vb_test_mic").strip(),
            pulse.pactl("load-module", "module-remap-source", "master=vb_test_mic.monitor",
                        "source_name=vb_test_headset", "source_properties=device.description=Test-Headset").strip()]
    voice = _play(_tone(tmp_path / "mic.wav", 300, 12), "vb_test_mic", "Mund")
    settings.save({"mic_device": "Test-Headset", "output_device": "CABLE Input (VB-Audio Virtual Cable)",
                   "monitor_device": "Test-Kopfhörer"})
    r = AudioRouter()
    got = []
    listener = pulse.InputStream(lambda d, *_: got.append(d.copy()), 1, device=pulse.CABLE_MIC)
    try:
        dev = pulse.list_devices()
        assert "Test-Headset" in dev["inputs"] and "Test-Kopfhörer" in dev["outputs"]
        assert not any(pulse.MIC_LABEL in d for d in dev["inputs"])
        st = r.start()
        assert st["running"] and st["devices"]["output"] == pulse.CABLE_LABEL
        assert st["devices"]["mic"] == "Test-Headset" and st["devices"]["monitor"] == "Test-Kopfhörer"
        listener.start()
        time.sleep(3)  # die Puffer von PulseAudio pendeln sich erst ein
        got.clear()
        time.sleep(1)
        only_mic = np.concatenate(got)[:, 0]
        assert r.toggle("x", _tone(tmp_path / "clip.wav", 1000, 5))
        time.sleep(1)
        got.clear()
        time.sleep(1)
        both = np.concatenate(got)[:, 0]
    finally:
        listener.close()
        r.stop()
        voice.kill()
        voice.wait()
        for m in reversed(mods):
            pulse.pactl("unload-module", m)
    assert not r.running
    assert _strength(only_mic, 300) > 0.2 and _strength(only_mic, 1000) < 0.01
    assert _strength(both, 300) > 0.2 and _strength(both, 1000) > 0.2


@needs_pulse
def test_cable_is_created_once_and_removable():
    pulse.ensure_cable()
    pulse.ensure_cable()
    assert pulse.pactl("list", "short", "sinks").count(pulse.CABLE_SINK) == 1
    assert pulse.remove_cable() == 2
    assert pulse.CABLE_SINK not in pulse.pactl("list", "short", "sinks")


# --- echter X-Server ------------------------------------------------------------------
@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="kein X-Server")
def test_x11_hotkeys(monkeypatch):
    from Xlib import X, display
    from Xlib.ext import xtest

    monkeypatch.setattr(hk, "_readable_keyboards", lambda: [])
    d = display.Display()

    def key(*codes):
        for typ, seq in ((X.KeyPress, codes), (X.KeyRelease, reversed(codes))):
            for c in seq:
                xtest.fake_input(d, typ, c + 8)
        d.sync()
        time.sleep(0.2)

    fired = []
    lst = hk.HotkeyListener(fired.append)
    assert lst.backend == "x11"
    try:
        lst.set_combos(["Ctrl+Shift+1", "F9"])
        assert lst.registered == {"Ctrl+Shift+1": True, "F9": True}
        key(29, 42, 2)
        key(67)
        key(29, 2)  # ohne Shift: nichts
        assert fired == ["Ctrl+Shift+1", "F9"]
        key(69)  # Num-Taste an: Kombis gehen weiter
        key(67)
        key(69)
        assert fired[2:] == ["F9"]
        xtest.fake_input(d, X.KeyPress, 67 + 8)  # gehalten: löst trotz Tastenwiederholung nur einmal aus
        d.sync()
        time.sleep(1.2)
        xtest.fake_input(d, X.KeyRelease, 67 + 8)
        d.sync()
        time.sleep(0.2)
        assert fired[3:] == ["F9"]

        other = hk.HotkeyListener(fired.append)  # zweites Programm: Kombi ist schon belegt
        other.set_combos(["F9"])
        assert other.registered == {"F9": False}
        other.stop()

        lst.set_combos(["F10"])
        key(67)
        key(68)
        assert fired[4:] == ["F10"]
    finally:
        lst.stop()
        d.close()
