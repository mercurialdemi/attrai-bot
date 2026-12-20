"""Formato "copertina" delle storie (Gabriele 20/12: "più formati grafici"; stile della copertina dei 7 segni che
approvò il 18/12): sfondo vuoto della pagina (niente persone) in alto, sfumatura nera, titolo grande in Anton
maiuscolo con la parte evidenziata nel colore della pagina, sotto il testo. L'avatar solo sull'ultima slide."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from . import storie_mono as sm

W, H = sm.W, sm.H


def _base(sfondo: Path | None, pal: dict) -> Image.Image:
    if sfondo is None:
        return Image.new("RGB", (W, H), pal["bg"])
    im = Image.open(sfondo).convert("RGB")
    s = max(W / im.width, H / im.height)
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    x, y = (im.width - W) // 2, (im.height - H) // 2
    im = im.crop((x, y, x + W, y + H))
    g = Image.new("L", (1, H))
    for yy in range(H):
        t = (yy - H * 0.30) / (H * 0.22)
        g.putpixel((0, yy), int(255 * min(1.0, max(0.0, t))))
    nero = Image.new("RGB", (W, H), (0, 0, 0))
    im = Image.composite(nero, im, g.resize((W, H)))
    return Image.blend(im, nero, 0.15)


def disegna(blocchi: list[str], slug: str, pal: dict, sfondo: Path | None, avatar: Path | None = None) -> Image.Image:
    im = _base(sfondo, pal)
    if avatar and avatar.exists():               # l'avatar in piedi nella parte della foto, centrato
        av = Image.open(avatar).convert("RGBA")
        h_av = int(H * 0.40)
        av = av.resize((round(av.width * h_av / av.height), h_av), Image.LANCZOS)
        if av.width > W * 0.8:
            av = av.resize((int(W * 0.8), round(av.height * W * 0.8 / av.width)), Image.LANCZOS)
        im.paste(av, ((W - av.width) // 2, int(H * 0.52) - av.height), av)
    d = ImageDraw.Draw(im)
    titolo, corpo = sm._titolo_e_corpo(blocchi)
    larg = W - 2 * 80
    top, fondo = int(H * 0.50), sm.BOTTOM_TESTO
    size_t, size_c = 104, 50
    while True:
        ft = sm._font_titolo(size_t)
        fc, fcb = sm._font_testo(size_c), sm._font_testo(size_c, True)
        k = next((j for j, (_, ev) in enumerate(titolo) if ev), len(titolo))    # la parte evidenziata a capo
        rt = (sm._a_capo(titolo[:k], ft, ft, larg, d) if titolo[:k] else []) + \
             (sm._a_capo(titolo[k:], ft, ft, larg, d) if titolo[k:] else [])
        rc = []
        for b in corpo:
            rc.append(sm._a_capo(sm._parole(b), fc, fcb, larg, d))
        alto = len(rt) * int(size_t * 1.05) + (30 if rt and rc else 0) \
            + sum(len(r) * int(size_c * 1.32) + int(size_c * 0.6) for r in rc)
        if top + alto <= fondo or (size_c <= 40 and size_t <= 72):
            break
        if size_c > 40:
            size_c -= 2
        else:
            size_t -= 4
    y = top + max(0, (fondo - top - alto) // 2)
    for riga in rt:
        x = 80
        for w, ev in riga:
            d.text((x, y), w, font=ft, fill=pal["accento"] if ev else (255, 255, 255))
            x += d.textlength(w + " ", font=ft)
        y += int(size_t * 1.05)
    if rt and rc:
        y += 30
    for blocco in rc:
        for riga in blocco:
            x = 80
            for w, ev in riga:
                f = fcb if ev else fc
                d.text((x, y), w, font=f, fill=pal["accento"] if ev else (236, 232, 224))
                x += d.textlength(w + " ", font=f)
            y += int(size_c * 1.32)
        y += int(size_c * 0.6)
    return im
