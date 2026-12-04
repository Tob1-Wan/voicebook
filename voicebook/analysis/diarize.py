"""Sprechertrennung ohne Token/Account: VAD -> Fenster -> Sprecher-Merkmale ->
Clustering mit automatischer Sprecherzahl -> Sprecherwechsel -> Clips.

Die Funktionen hier sind reine Logik (numpy), damit sie ohne GPU testbar sind.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

WIN_S = 2.0  # Fensterlänge für Sprecher-Merkmale
HOP_S = 1.0
MIN_WIN_S = 0.8  # kürzere Sprachstücke werden ignoriert
CLIP_MIN_S = 2.5  # kürzere Clips taugen kaum als Klon-Vorlage
CLIP_MAX_S = 15.0
JOIN_GAP_S = 0.8  # kurze Atempausen desselben Sprechers gehören zum selben Clip


@dataclass
class Window:
    seg: int
    start: float
    end: float


@dataclass
class Turn:
    label: int
    start: float
    end: float
    windows: list[int]


def make_windows(segments: list[tuple[float, float]], win: float = WIN_S, hop: float = HOP_S) -> list[Window]:
    out: list[Window] = []
    for i, (a, b) in enumerate(segments):
        dur = b - a
        if dur < MIN_WIN_S:
            continue
        if dur <= win:
            out.append(Window(i, a, b))
            continue
        t = a
        while t + win < b:
            out.append(Window(i, t, t + win))
            t += hop
        out.append(Window(i, max(a, b - win), b))  # Rest bis zum Segmentende
    return out


def normalize(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    n = np.linalg.norm(x, axis=-1, keepdims=True)
    return x / np.maximum(n, 1e-9)


def _relabel_by_size(labels: np.ndarray) -> np.ndarray:
    order = np.argsort(-np.bincount(labels))
    remap = np.empty_like(order)
    remap[order] = np.arange(len(order))
    return remap[labels]


def _ahc(e: np.ndarray, n_clusters: int | None = None, threshold: float | None = None) -> np.ndarray:
    from sklearn.cluster import AgglomerativeClustering  # noqa: PLC0415

    return AgglomerativeClustering(n_clusters=n_clusters, metric="cosine", linkage="average",
                                   distance_threshold=threshold).fit_predict(e)


def cluster(embs: np.ndarray, threshold: float, n_speakers: int | None = None, method: str = "ahc",
            center: bool = False, min_silhouette: float = 0.1, max_speakers: int = 10,
            min_cluster_frac: float = 0.05) -> np.ndarray:
    """Sprecher gruppieren.

    method="ahc":  agglomerativ mit festem Kosinus-Abstand (threshold)
    method="auto": Anzahl über den Silhouetten-Wert wählen (1 Sprecher, wenn keine
                   Aufteilung deutlich besser trennt als min_silhouette)
    n_speakers:    feste Anzahl (wenn du weißt, wie viele es sind)
    center:        Mittelwert aller Merkmale abziehen (entfernt gemeinsamen Kanal-/Codec-Anteil)
    """
    n = len(embs)
    if n <= 1:
        return np.zeros(n, dtype=int)
    e = normalize(embs)
    if center:
        e = normalize(e - e.mean(axis=0, keepdims=True))
    if n_speakers:
        return _relabel_by_size(_ahc(e, n_clusters=min(n_speakers, n)))
    if method == "auto":
        from sklearn.metrics import silhouette_score  # noqa: PLC0415

        best_k, best_s, best = 1, min_silhouette, np.zeros(n, dtype=int)
        min_size = max(3, int(min_cluster_frac * n))  # winzige Gruppen sind Ausreißer, keine Sprecher
        for k in range(2, min(max_speakers, n - 1) + 1):
            lab = _ahc(e, n_clusters=k)
            if np.bincount(lab).min() < min_size:
                continue
            s = silhouette_score(e, lab, metric="cosine")
            if s > best_s:
                best_k, best_s, best = k, s, lab
        return _relabel_by_size(best)
    return _relabel_by_size(_ahc(e, threshold=threshold))


def build_turns(windows: list[Window], labels: np.ndarray) -> list[Turn]:
    """Zusammenhängende Fenster gleichen Sprechers innerhalb eines Sprachsegments
    werden zu einem Redebeitrag. Bei Wechsel liegt die Grenze mitten in der Überlappung."""
    turns: list[Turn] = []
    for i, (w, lab) in enumerate(zip(windows, labels)):
        prev = turns[-1] if turns else None
        same_seg = prev is not None and windows[prev.windows[-1]].seg == w.seg
        if prev and prev.label == lab and (same_seg or w.start - prev.end <= JOIN_GAP_S):
            prev.end = w.end
            prev.windows.append(i)
            continue
        start = w.start
        if prev and windows[prev.windows[-1]].seg == w.seg and prev.end > w.start:
            mid = (w.start + prev.end) / 2
            prev.end, start = mid, mid
        turns.append(Turn(int(lab), start, w.end, [i]))
    return turns


def split_turn(start: float, end: float, max_len: float = CLIP_MAX_S, min_len: float = CLIP_MIN_S) -> list[tuple[float, float]]:
    dur = end - start
    if dur < min_len:
        return []
    n = int(np.ceil(dur / max_len))
    step = dur / n
    return [(start + k * step, start + (k + 1) * step) for k in range(n)]


def centroids(embs: np.ndarray, labels: np.ndarray) -> dict[int, np.ndarray]:
    e = normalize(embs)
    return {int(lab): normalize(e[labels == lab].mean(axis=0)) for lab in np.unique(labels)}


def match_existing(new: dict[int, np.ndarray], existing: dict[str, np.ndarray], threshold: float) -> dict[int, str]:
    """Ordnet neue Sprecher bekannten Stimmen zu (gleiche Person in neuer Aufnahme).
    Gierig nach höchster Ähnlichkeit, jede Stimme höchstens einmal."""
    pairs = []
    for lab, c in new.items():
        for vid, ec in existing.items():
            sim = float(np.dot(c, normalize(ec)))
            if 1 - sim <= threshold:
                pairs.append((sim, lab, vid))
    out: dict[int, str] = {}
    used: set[str] = set()
    for _sim, lab, vid in sorted(pairs, reverse=True):
        if lab not in out and vid not in used:
            out[lab] = vid
            used.add(vid)
    return out
