"""Realistischer Test: 5 echte Sprecher (LibriSpeech) wechseln sich in kurzen
Beiträgen ab wie in einem Discord-Call. Läuft die komplette Auswertung und
prüft, ob am Ende 5 Stimmen mit Clips herauskommen und wie sauber sie sind.

    python scripts/eval_conversation.py
"""

from __future__ import annotations

import io
import random
import sys
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import voicebook.paths  # noqa: E402,F401

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from voicebook import ml, paths, settings  # noqa: E402
from voicebook.analysis.pipeline import analyze_recording  # noqa: E402
from voicebook.voices.store import Store  # noqa: E402

LIBRI = ["https://www.openslr.org/resources/12/dev-clean.tar.gz",
         "https://us.openslr.org/resources/12/dev-clean.tar.gz"]


def load_speakers(n=5, files_per_speaker=6):
    """Liest LibriSpeech dev-clean als Stream und hört auf, sobald n Sprecher beisammen sind."""
    import tarfile

    for url in LIBRI:
        try:
            resp = urllib.request.urlopen(url, timeout=60)
            break
        except Exception as e:  # noqa: BLE001
            print("nicht erreichbar:", url, e, flush=True)
    else:
        raise RuntimeError("LibriSpeech nicht erreichbar")
    by: dict[str, list[np.ndarray]] = defaultdict(list)
    with tarfile.open(fileobj=resp, mode="r|gz") as tar:
        for m in tar:
            if not m.name.endswith(".flac"):
                continue
            spk = m.name.split("/")[-3]
            if spk not in by and len(by) >= n:
                if all(len(v) >= files_per_speaker for v in by.values()):
                    break
                continue
            if len(by[spk]) >= files_per_speaker:
                continue
            a, sr = sf.read(io.BytesIO(tar.extractfile(m).read()), dtype="float32")
            by[spk].append(ml.resample(a, sr, 48000))
    out = {s: np.concatenate(v) for s, v in by.items()}
    for s, a in out.items():
        print(f"Sprecher {s}: {len(a) / 48000:.0f}s", flush=True)
    return out


def conversation(spk, seconds=240, seed=0):
    rng = random.Random(seed)
    pos = {s: 0 for s in spk}
    parts, truth, t, last = [], [], 0.0, None
    while t < seconds:
        s = rng.choice([x for x in spk if x != last])
        dur = rng.uniform(1.5, 6.0)  # kurze Beiträge wie im Call
        n = int(dur * 48000)
        a = spk[s][pos[s]:pos[s] + n]
        if len(a) < n:
            pos[s], a = 0, spk[s][:n]
        pos[s] += n
        parts.append(a)
        truth.append((t, t + len(a) / 48000, s))
        t += len(a) / 48000
        gap = rng.uniform(0.15, 0.7)
        parts.append(np.zeros(int(gap * 48000), dtype=np.float32))
        t += gap
        last = s
    mono = np.concatenate(parts)
    return np.stack([mono, mono], axis=1), truth


def who(truth, a, b):
    ov = Counter()
    for s0, e0, s in truth:
        o = min(b, e0) - max(a, s0)
        if o > 0:
            ov[s] += o
    return ov.most_common(1)[0][0] if ov else None


def run(label, audio, truth, **kw):
    paths.ensure_dirs()
    store = Store(paths.DATA_DIR / f"eval_{label}.json")
    rec = paths.RECORDINGS_DIR / f"eval_{label}.wav"
    sf.write(str(rec), audio, 48000, subtype="FLOAT")
    res = analyze_recording(rec, store, **kw)
    print(f"\n## {label}: {res['message']}", flush=True)
    print("   Diagnose:", res.get("diagnostics"), flush=True)
    for v in store.list_voices():
        c = Counter(who(truth, x["start"], x["end"]) for x in v["clips"])
        top, n = c.most_common(1)[0]
        print(f"   {v['name']}: {len(v['clips'])} Clips, {n / len(v['clips']):.0%} von Sprecher {top}  {dict(c)}", flush=True)
    return res


if __name__ == "__main__":
    settings.save({"asr_model": "openai/whisper-tiny", "language": "English", "max_clips_per_voice": 6})
    spk = load_speakers(5)
    audio, truth = conversation(spk)
    print(f"Gespräch: {len(truth)} Beiträge, {len(audio) / 48000:.0f}s, Sprecher {sorted(spk)}", flush=True)
    for t in (0.4, 0.6, 0.75):
        settings.save({"speaker_threshold": t})
        run(f"auto_t{t}", audio, truth)
    settings.save({"speaker_threshold": 0.6})
    run("fest_5", audio, truth, n_speakers=5)
