"""Immagine animata 2.5D (Gabriele 07/12): una sola illustrazione diventa una clip di qualche secondo con un lento
movimento di camera ed effetto profondità, senza generatori video (zero crediti Dzine).

Come funziona, tutto con OpenCV sul server del bot:
1. si separa il soggetto principale dallo sfondo (GrabCut partendo dal centro dell'immagine);
2. lo sfondo dietro al soggetto si ricostruisce (inpainting) così che, muovendo i livelli, non restino buchi;
3. i due livelli si muovono a velocità diverse (lo sfondo poco, il soggetto di più): è la parallasse che dà profondità.
Se il soggetto non si riesce a separare bene, la clip resta un lento movimento di camera sull'immagine intera.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np


def _ffmpeg() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def _riempi(img: np.ndarray, W: int, H: int, margine: float) -> np.ndarray:
    """Immagine ridimensionata a coprire W×H più un margine (serve spazio per muoverla senza bordi)."""
    h, w = img.shape[:2]
    k = max(W * (1 + margine) / w, H * (1 + margine) / h)
    img = cv2.resize(img, (int(w * k + 0.5), int(h * k + 0.5)), interpolation=cv2.INTER_LANCZOS4)
    h, w = img.shape[:2]
    Wm, Hm = int(W * (1 + margine)), int(H * (1 + margine))
    x, y = (w - Wm) // 2, (h - Hm) // 2
    return img[y:y + Hm, x:x + Wm]


def _soggetto(img: np.ndarray) -> np.ndarray | None:
    """Maschera 0..1 del soggetto principale, o None se la separazione non è affidabile."""
    h, w = img.shape[:2]
    k = 480 / max(h, w)
    small = cv2.resize(img, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)
    sh, sw = small.shape[:2]
    mask = np.zeros((sh, sw), np.uint8)
    rect = (int(sw * 0.14), int(sh * 0.10), int(sw * 0.72), int(sh * 0.86))
    bg, fg = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    try:
        cv2.grabCut(small, mask, rect, bg, fg, 4, cv2.GC_INIT_WITH_RECT)
    except cv2.error:
        return None
    m = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 1, 0).astype(np.uint8)
    # tiene solo il pezzo più grande (il soggetto), niente briciole sparse
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m)
    if n <= 1:
        return None
    big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    m = (lab == big).astype(np.uint8)
    quota = m.mean()
    if not 0.06 <= quota <= 0.62:       # soggetto troppo piccolo o quasi tutta l'immagine: meglio non separare
        return None
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    m = cv2.resize(m.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
    m = cv2.GaussianBlur(m, (0, 0), max(1.5, w / 500))      # bordo morbido ma stretto (niente aloni)
    return np.clip(m, 0, 1)


def _sfondo_pulito(img: np.ndarray, m: np.ndarray) -> np.ndarray:
    """Lo sfondo senza il soggetto, ricostruito dove c'era lui (a bassa risoluzione: tanto resta dietro e sfocato)."""
    h, w = img.shape[:2]
    k = 360 / max(h, w)
    small = cv2.resize(img, (int(w * k), int(h * k)), interpolation=cv2.INTER_AREA)
    buco = (cv2.resize(m, (small.shape[1], small.shape[0])) > 0.15).astype(np.uint8) * 255
    buco = cv2.dilate(buco, np.ones((9, 9), np.uint8))
    pieno = cv2.inpaint(small, buco, 7, cv2.INPAINT_TELEA)
    pieno = cv2.resize(pieno, (w, h), interpolation=cv2.INTER_CUBIC)
    pieno = cv2.GaussianBlur(pieno, (0, 0), 2)
    out = img.copy()
    sel = cv2.resize(buco, (w, h)) > 0
    out[sel] = pieno[sel]
    return out


def _muovi(layer: np.ndarray, W: int, H: int, scala: float, dx: float, dy: float) -> np.ndarray:
    h, w = layer.shape[:2]
    M = np.float32([[scala, 0, (W - w * scala) / 2 + dx], [0, scala, (H - h * scala) / 2 + dy]])
    return cv2.warpAffine(layer, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def anima_immagine(src: str, dest: str, W: int = 1080, H: int = 1920, durata: float = 12.0, fps: int = 30,
                   verso: int = 1) -> dict:
    img = cv2.imread(src, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"immagine illeggibile: {src}")
    base = _riempi(img, W, H, 0.10)
    m = _soggetto(base)
    profondo = m is not None
    if profondo:
        bg = _sfondo_pulito(base, m)
        fg = np.dstack([base, (m * 255).astype(np.uint8)])
    n = int(durata * fps)
    cmd = [_ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(fps),
           "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-threads", "2", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", dest]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for i in range(n):
            t = i / max(1, n - 1)
            e = t * t * (3 - 2 * t)                     # parte e arriva dolce
            if profondo:
                # sfondo: quasi fermo; soggetto: si avvicina e scivola un po' di lato -> profondità
                b = _muovi(bg, W, H, 1 / 1.10 * (1.0 + 0.035 * e), -verso * 10 * e, 0)
                f = _muovi(fg, W, H, 1 / 1.10 * (1.0 + 0.085 * e), verso * 22 * e, -8 * e)
                a = f[:, :, 3:4].astype(np.float32) / 255.0
                fr = (b.astype(np.float32) * (1 - a) + f[:, :, :3].astype(np.float32) * a).astype(np.uint8)
            else:
                fr = _muovi(base, W, H, 1 / 1.10 * (1.0 + 0.07 * e), verso * 18 * e, -10 * e)
            p.stdin.write(fr.tobytes())
    finally:
        p.stdin.close()
        p.wait()
    return {"profondita": profondo, "durata": durata}


if __name__ == "__main__":
    print(anima_immagine(sys.argv[1], sys.argv[2]))
