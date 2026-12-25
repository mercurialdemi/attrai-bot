"""Gabriele 25/12 (post "A 30 anni"): dopo la pulizia restava l'OMBRA del testo inglese, sbiadita, e il controllo
non la vedeva. Qui il codice confronta i bordi dell'originale con quelli della slide nuova: dove la scritta vecchia
c'era e ora è rimasta "a metà" (bordi attenuati ma presenti) segnala la fascia, così il controllore guarda lì."""
from __future__ import annotations

import io

import cv2
import numpy as np
from PIL import Image


def _bordi(g: np.ndarray) -> np.ndarray:
    g = cv2.GaussianBlur(g, (3, 3), 0).astype(np.float32)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    return np.sqrt(gx * gx + gy * gy)


def fasce_sospette(orig_jpeg: bytes, nuova_jpeg: bytes, W: int = 540) -> list[tuple[int, int]]:
    """Fasce (in % dell'altezza, dall'alto) dove sembra rimasto testo vecchio sbiadito. [] se niente o se le due
    immagini non sono confrontabili (proporzioni diverse)."""
    try:
        o = np.asarray(Image.open(io.BytesIO(orig_jpeg)).convert("L"))
        n = np.asarray(Image.open(io.BytesIO(nuova_jpeg)).convert("L"))
    except Exception:
        return []
    h, hn = int(o.shape[0] * W / o.shape[1]), int(n.shape[0] * W / n.shape[1])
    if abs(h - hn) > 4 or h < 100:
        return []
    o = cv2.resize(o, (W, h), interpolation=cv2.INTER_AREA)
    n = cv2.resize(n, (W, h), interpolation=cv2.INTER_AREA)
    Eo, En = _bordi(o), _bordi(n)
    forti = Eo > 120
    r = En / (Eo + 1)
    meta = forti & (r > 0.12) & (r < 0.55)       # il bordo c'è ancora, ma attenuato: tipico dell'ombra
    band, passo = 24, 12
    segnate = []
    for y in range(0, h - band, passo):
        s = int(forti[y:y + band].sum())
        if s >= 120 and meta[y:y + band].sum() / s > 0.45:
            segnate.append(y)
    # almeno due fasce attaccate: una sola è spesso rumore
    fasce, inizio, prec = [], None, None
    for y in segnate + [None]:
        if y is not None and prec is not None and y - prec <= passo:
            prec = y
            continue
        if inizio is not None and prec - inizio >= passo:
            fasce.append((inizio * 100 // h, min(100, (prec + band) * 100 // h)))
        inizio = prec = y
    return fasce
