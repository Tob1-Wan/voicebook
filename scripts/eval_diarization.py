"""Bewertet die Sprechertrennung an echten Aufnahmen mit bekannter Wahrheit.

- pyannote-Beispiel (echtes Gespräch, 2 Sprecher, mit RTTM-Annotation)
- Qwen-Beispiel (1 Sprecher): darf NICHT aufgeteilt werden

Vergleicht Merkmal-Modelle (Qwen-Encoder, WeSpeaker) und Clustering-Varianten.
    python scripts/eval_diarization.py
"""

from __future__ import annotations

import io
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import voicebook.paths  # noqa: E402,F401

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from voicebook import ml  # noqa: E402
from voicebook.analysis import diarize  # noqa: E402

PYANNOTE = "https://raw.githubusercontent.com/pyannote/pyannote-audio/{b}/tutorials/assets/sample.{ext}"
QWEN = "https://qianwen-res.oss-cn-beijing.aliyuncs.com/Qwen3-TTS-Repo/clone.wav"


def fetch(url: str) -> bytes:
    return urllib.request.urlopen(url, timeout=60).read()


def pyannote_sample():
    for b in ("develop", "main", "master"):
        try:
            wav = fetch(PYANNOTE.format(b=b, ext="wav"))
            rttm = fetch(PYANNOTE.format(b=b, ext="rttm")).decode()
            break
        except Exception:  # noqa: BLE001
            continue
    else:
        raise RuntimeError("pyannote-Beispiel nicht erreichbar")
    turns = []
    for line in rttm.splitlines():
        p = line.split()
        if p and p[0] == "SPEAKER":
            turns.append((float(p[3]), float(p[3]) + float(p[4]), p[7]))
    audio, sr = sf.read(io.BytesIO(wav), dtype="float32", always_2d=True)
    return audio.mean(axis=1), sr, turns


def truth_for(windows, turns):
    out = []
    for w in windows:
        ov = {}
        for a, b, spk in turns:
            o = min(b, w.end) - max(a, w.start)
            if o > 0:
                ov[spk] = ov.get(spk, 0) + o
        if not ov:
            out.append(None)
            continue
        spk, o = max(ov.items(), key=lambda x: x[1])
        out.append(spk if o >= 0.6 * (w.end - w.start) and len(ov) == 1 else None)  # Überlappung ignorieren
    return out


def embed(mono, sr, windows):
    a16, a24 = ml.resample(mono, sr, 16000), ml.resample(mono, sr, 24000)
    res = {"qwen": [], "wespeaker": []}
    for w in windows:
        res["qwen"].append(ml.speaker_embedding_qwen(a24[int(w.start * 24000):int(w.end * 24000)]))
        res["wespeaker"].append(ml.speaker_embedding_wespeaker(a16[int(w.start * 16000):int(w.end * 16000)]))
    return {k: np.stack(v) for k, v in res.items()}


METHODS = [(f"ahc t={t}", dict(method="ahc", threshold=t)) for t in (0.3, 0.45, 0.6, 0.75)] + \
          [(f"ahc+center t={t}", dict(method="ahc", threshold=t, center=True)) for t in (0.45, 0.6, 0.75, 0.9)] + \
          [("auto", dict(method="auto", threshold=0)), ("auto+center", dict(method="auto", threshold=0, center=True))]


def evaluate(title, mono, sr, turns, expected_k):
    from sklearn.metrics import adjusted_rand_score

    segments = ml.speech_segments(ml.resample(mono, sr, 16000))
    windows = diarize.make_windows(segments)
    truth = truth_for(windows, turns) if turns else ["A"] * len(windows)
    keep = [i for i, t in enumerate(truth) if t is not None]
    print(f"\n### {title}: {len(windows)} Fenster, {len(keep)} eindeutig, erwartet {expected_k} Sprecher", flush=True)
    embs = embed(mono, sr, windows)
    for name, E in embs.items():
        e = diarize.normalize(E[keep])
        t = [truth[i] for i in keep]
        spk = sorted(set(t))
        cents = {s: diarize.normalize(e[[j for j, x in enumerate(t) if x == s]].mean(0)) for s in spk}
        intra = np.mean([float(e[j] @ cents[t[j]]) for j in range(len(t))])
        inter = np.mean([float(cents[a] @ cents[b]) for a in spk for b in spk if a < b]) if len(spk) > 1 else float("nan")
        print(f"[{name}] Ähnlichkeit zum eigenen Mittel {intra:.3f}, zwischen Sprechern {inter:.3f}", flush=True)
        for mname, kw in METHODS:
            lab = diarize.cluster(E[keep], **kw)
            k = len(set(lab))
            ari = adjusted_rand_score(t, lab) if len(spk) > 1 else float(k == 1)
            ok = "OK " if k == expected_k else "   "
            print(f"  {ok}{name:10s} {mname:22s} -> {k} Sprecher, ARI {ari:.2f}", flush=True)


if __name__ == "__main__":
    mono, sr, turns = pyannote_sample()
    evaluate("pyannote-Gespräch", mono, sr, turns, len({s for *_, s in turns}))
    q, qsr = sf.read(io.BytesIO(fetch(QWEN)), dtype="float32", always_2d=True)
    evaluate("Qwen-Beispiel (1 Sprecher)", q.mean(axis=1), qsr, None, 1)
