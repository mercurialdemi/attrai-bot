"""Gabriele 27/12: i post singoli di AttraiSeduci nello stile "muro": la frase scritta in nero su un muro di
cemento grigio con un faretto in alto a destra (come il post "Correggimi se sbaglio" da 38 mila visualizzazioni),
con il logo dello scheletro e la scritta AttraiSeduci. Tutto col codice, costo zero."""
from __future__ import annotations

import re

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config

W, H = 1080, 1440          # 3:4, come le altre frasi (Instagram non taglia ai lati)
FONT = config.ROOT / "assets" / "fonts" / "famiglie" / "fjalla-one_bold.ttf"
MARGINE = 95               # > 7% della larghezza: si legge anche dall'anteprima del profilo


def _sfondo(seed: int) -> Image.Image:
    rng = np.random.default_rng(seed)
    base = np.full((H, W), 128, np.float32)
    for s, a in ((2, 5), (8, 3), (60, 5), (300, 9)):                 # cemento: rumore a più scale
        n = rng.normal(0, 1, (H // s + 2, W // s + 2)).astype(np.float32)
        base += cv2.resize(n, (W, H), interpolation=cv2.INTER_CUBIC) * a
    pori = (rng.random((H, W)) > 0.9975).astype(np.float32)
    base -= cv2.GaussianBlur(pori, (0, 0), 1.0) * 60
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    lx = W * 0.80
    luce = (np.exp(-(((xx - lx) / 210) ** 2 + ((yy - 330) / 300) ** 2)) * 0.9
            + np.exp(-(((xx - lx) / 520) ** 2 + ((yy - 250) / 700) ** 2)) * 0.35)
    vign = 1 - 0.55 * (((xx - W / 2) / (W * 0.75)) ** 2 + ((yy - H * 0.45) / (H * 0.8)) ** 2)
    img = np.clip(base * (0.66 + 0.22 * vign) + luce * 85, 0, 255)
    im = Image.fromarray(np.stack([img * 0.97, img * 0.98, img], -1).astype(np.uint8))
    x0, x1 = int(lx - 75), int(lx + 75)
    ombra = Image.new("L", (W, H), 0)
    ImageDraw.Draw(ombra).rectangle((x0 - 10, 0, x1 + 40, 150), fill=110)
    ombra = ombra.filter(ImageFilter.GaussianBlur(40)).point(lambda v: int(v * 0.5))
    im = Image.composite(Image.new("RGB", (W, H), (40, 40, 42)), im, ombra)
    d = ImageDraw.Draw(im)
    d.rectangle((x0, 0, x1, 120), fill=(18, 18, 20))
    d.ellipse((x0, 100, x1, 140), fill=(18, 18, 20))
    d.ellipse((x0 + 25, 112, x1 - 25, 132), fill=(240, 235, 225))
    for i in range(14):
        d.line((x0 + 18 + i, 0, x0 + 18 + i, 118), fill=(30 + i * 3, 30 + i * 3, 34 + i * 3))
    return im


def _a_capo(d, testo: str, f, maxw: int) -> list[str]:
    righe = []
    for par in testo.split("\n"):
        r = ""
        for w in par.split():
            p = (r + " " + w).strip()
            if d.textlength(p, font=f) <= maxw or not r:
                r = p
            else:
                righe.append(r)
                r = w
        if r:
            righe.append(r)
    return righe


def crea(testo: str) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """Immagine finita (senza logo) e riquadro occupato dal testo, per non metterci sopra il logo."""
    testo = re.sub(r"\[\[|\]\]|\*", "", testo).strip()
    titolo, corpo = "", testo
    m = re.match(r"^([^.!?\n]{3,60}:)\s+(.+)$", testo, re.S)          # "Dimmi se sbaglio: ..."
    if m:
        titolo, corpo = m.group(1), m.group(2)
    im = _sfondo(abs(hash(testo)) % 10_000)
    lay = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(lay)
    size = 104
    while True:
        f = ImageFont.truetype(str(FONT), size)
        ft = ImageFont.truetype(str(FONT), int(size * 1.08))
        rt = _a_capo(d, titolo, ft, W - 2 * MARGINE) if titolo else []
        rc = _a_capo(d, corpo, f, W - 2 * MARGINE)
        alt = len(rt) * ft.size * 1.18 + (40 if rt else 0) + len(rc) * f.size * 1.16
        if alt < H * 0.62 or size <= 56:
            break
        size -= 4
    y0 = y = int(H * 0.56 - alt / 2)
    for r in rt:
        d.text((MARGINE, y), r, font=ft, fill=255, stroke_width=2, stroke_fill=255)
        y += int(ft.size * 1.18)
    if rt:
        y += 40
    for r in rc:
        d.text((MARGINE, y), r, font=f, fill=255, stroke_width=2, stroke_fill=255)
        y += int(f.size * 1.16)
    src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])                # leggera prospettiva, come sul muro
    dst = np.float32([[0, 10], [W, -18], [W, H + 14], [0, H - 6]])
    a = cv2.warpPerspective(np.asarray(lay), cv2.getPerspectiveTransform(src, dst), (W, H))
    a = cv2.GaussianBlur(a, (0, 0), 0.7).astype(np.float32) / 255
    g = np.asarray(im.convert("L")).astype(np.float32) / 255
    a = np.clip(a * (0.97 - 0.15 * (g - g.mean())), 0, 1)               # l'inchiostro prende la grana del muro
    base = np.asarray(im).astype(np.float32)
    out = base * (1 - a[..., None]) + np.array([8, 8, 10], np.float32) * a[..., None]
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)), (MARGINE - 10, y0 - 30, W - MARGINE + 10, y + 20)
