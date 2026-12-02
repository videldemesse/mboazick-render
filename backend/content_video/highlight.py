"""Choix automatique du passage le plus animé d'une chanson (pour les extraits des vidéos Talent).

Sans IA : on décode la chanson en mono 8 kHz, on mesure l'énergie (RMS) par tranche de 0,25 s et les attaques
(hausse d'énergie d'une tranche à l'autre), puis on prend la fenêtre de `duration` secondes qui maximise
énergie + attaques. On évite l'intro (15 premières secondes) et l'outro, et on recule le début jusqu'au creux
le plus proche (≤ 1,5 s) pour ne pas couper au milieu d'un mot.
"""
from __future__ import annotations

import subprocess
from typing import Optional

import numpy as np

RATE = 8000
HOP = 0.25


def _decode(ffmpeg: str, path: str) -> Optional[np.ndarray]:
    try:
        raw = subprocess.run([ffmpeg, "-v", "error", "-i", path, "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
                             capture_output=True, timeout=180).stdout
    except Exception:  # noqa: BLE001
        return None
    if len(raw) < RATE * 2 * 10:
        return None
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def best_start(ffmpeg: str, path: str, duration: float, skip_intro: float = 15.0) -> Optional[float]:
    """Début (secondes) du passage le plus animé, ou None si la chanson est illisible ou trop courte."""
    pcm = _decode(ffmpeg, path)
    if pcm is None:
        return None
    hop = int(RATE * HOP)
    n = len(pcm) // hop
    if n < 8:
        return None
    frames = pcm[: n * hop].reshape(n, hop)
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-9)
    total = n * HOP
    win = max(1, int(round(duration / HOP)))
    if total < duration + 4:
        return 0.0
    lo = int(min(skip_intro, total * 0.12) / HOP)
    hi = int(max(lo, (total - duration - min(10.0, total * 0.08)) / HOP))
    if hi <= lo:
        lo, hi = 0, max(0, n - win)
    norm = rms / (np.percentile(rms, 95) + 1e-9)
    onset = np.clip(np.diff(norm, prepend=norm[0]), 0, None)
    score = np.convolve(norm, np.ones(win), "valid") / win + 0.8 * np.convolve(onset, np.ones(win), "valid") / win * 4
    # pénalise les fenêtres qui contiennent un silence (pause, fin de morceau)
    quiet = (norm < 0.12).astype(np.float32)
    score -= 0.6 * np.convolve(quiet, np.ones(win), "valid") / win
    hi = min(hi, len(score) - 1)
    if hi < lo:
        return 0.0
    i = int(lo + np.argmax(score[lo: hi + 1]))
    back = max(0, i - int(1.5 / HOP))
    j = back + int(np.argmin(norm[back: i + 1]))     # creux juste avant : coupe propre
    while j < i and norm[j] < 0.12:                   # mais jamais un silence au début de l'extrait
        j += 1
    return round(j * HOP, 2)
