"""Gabriele 18/12: "rimandamela con sfondo diverso, sceglilo dalle foto per storie" (copertina dei 7 segni).
Una slide da carosello rifatta su una foto delle storie della pagina, impaginata come una copertina da carosello
(NON come un post singolo col cartiglio): foto a tutta larghezza in alto, sfumatura nera in basso, avatar tondo +
nome della pagina, e il titolo grande in Anton maiuscolo, con le parole evidenziate nel colore dell'originale.
La approvò così: "così è perfetto, capisci come lo devi fare le prossime volte"."""
from __future__ import annotations

import logging
import random
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import config, pagine, storie

log = logging.getLogger(__name__)

ANTON = config.ROOT / "assets" / "titolo_anton.ttf"
NOME_FONT = config.ROOT / "assets" / "montserrat_bold.ttf"
CATEGORIE_ADATTE = ("elegante", "distante", "sicura")


def chiede_foto_storie(istruzione: str) -> bool:
    low = (istruzione or "").lower()
    return ("foto" in low or "sfond" in low) and ("stori" in low)


def scegli_foto(slug: str, istruzione: str = "") -> Path | None:
    low = (istruzione or "").lower()
    for cat in ("distante", "sicura", "elegante", "primo piano", "complice"):
        if cat in low:
            return storie.scegli_sfondo(slug, cat.replace(" ", "_"))
    tutte = storie.sfondi_disponibili(slug)
    adatte = [p for p in tutte if p.name.split("_")[0] in CATEGORIE_ADATTE] or tutte
    return random.choice(adatte) if adatte else None


def _colore(c, predef):
    if isinstance(c, (list, tuple)) and len(c) >= 3:
        return tuple(int(x) for x in c[:3])
    if isinstance(c, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}", c.strip()):
        h = c.strip().lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    return predef


def _parole(slide: dict) -> list[tuple[str, tuple]]:
    """Le parole del titolo con il loro colore: [[ ]] e {{ }} sono le parole evidenziate."""
    out = []
    blocchi = slide.get("blocchi") or [{"testo": slide.get("testo", "")}]
    for b in blocchi:
        base = _colore(b.get("colore"), (255, 255, 255))
        if sum(base) < 150:                      # testo scuro su foto+nero non si legge
            base = (255, 255, 255)
        evid = _colore(b.get("colore_evidenziato"), (79, 195, 232))
        on = False
        for tok in re.split(r"(\[\[|\]\]|\{\{|\}\})", b.get("testo") or ""):
            if tok in ("[[", "{{"):
                on = True
            elif tok in ("]]", "}}"):
                on = False
            else:
                for w in tok.replace("*", "").split():
                    out.append((w.upper(), evid if on else base))
    return out


def _righe(d, parole, f, larg):
    righe, cur = [], []
    for w, c in parole:
        prova = " ".join(x for x, _ in cur + [(w, c)])
        if cur and d.textlength(prova, font=f) > larg:
            righe.append(cur)
            cur = [(w, c)]
        else:
            cur.append((w, c))
    if cur:
        righe.append(cur)
    return righe


def disegna(slide: dict, foto: Path, size: tuple[int, int], avatar: Path | None, nome: str) -> Image.Image:
    W, H = size
    im = Image.open(foto).convert("RGB")
    im = im.resize((W, round(im.height * W / im.width)), Image.LANCZOS)
    if im.height >= H:
        top = min(int(im.height * 0.03), im.height - H)
        im = im.crop((0, top, W, top + H))
    else:
        im = im.resize((W, H), Image.LANCZOS)
    g = Image.new("L", (1, H))
    for y in range(H):
        g.putpixel((0, y), int(255 * min(1.0, max(0.0, (y - H * 0.40) / (H * 0.30)))))
    im = Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), im, g.resize((W, H)))
    d = ImageDraw.Draw(im)
    parole = _parole(slide)
    larg = W - 90
    size_f = int(W * 0.111)
    while True:
        f = ImageFont.truetype(str(ANTON), size_f)
        righe = _righe(d, parole, f, larg)
        if (len(righe) <= 4 and all(d.textlength(" ".join(w for w, _ in r), font=f) <= larg for r in righe)) \
                or size_f <= int(W * 0.06):
            break
        size_f -= 2
    lh = int(size_f * 1.08)
    y = H - int(H * 0.042) - lh * len(righe)
    # avatar tondo + nome della pagina sopra il titolo
    fn = ImageFont.truetype(str(NOME_FONT), int(W * 0.035))
    lato = int(W * 0.07)
    larg_nome = (lato + 16 if avatar else 0) + d.textlength(nome, font=fn)
    x0, ya = int((W - larg_nome) / 2), y - int(lato * 1.45)
    if avatar and avatar.exists():
        av = Image.open(avatar).convert("RGBA").resize((lato, lato), Image.LANCZOS)
        m = Image.new("L", (lato, lato), 0)
        ImageDraw.Draw(m).ellipse((0, 0, lato - 1, lato - 1), fill=255)
        im.paste(av, (x0, ya), m)
        x0 += lato + 16
    d.text((x0, ya + lato // 2), nome, font=fn, fill="white", anchor="lm")
    spazio = d.textlength(" ", font=f)
    for r in righe:
        tw = d.textlength(" ".join(w for w, _ in r), font=f)
        x = (W - tw) / 2
        for w, c in r:
            d.text((x, y), w, font=f, fill=c, stroke_width=max(3, size_f // 24), stroke_fill=(0, 0, 0))
            x += d.textlength(w, font=f) + spazio
        y += lh
    return im


def rifai(slide: dict, slide_path: Path, istruzione: str, brand: dict) -> tuple[Path, str] | None:
    """Rifà la slide su una foto delle storie. Restituisce (file nuovo, nome della foto usata)."""
    slug = pagine.corrente()
    foto = scegli_foto(slug, istruzione)
    if foto is None:
        return None
    try:
        size = Image.open(slide_path).size
    except Exception:
        size = (1080, 1440)
    try:
        avatar = pagine.logo_path(slug)          # il logo tondo della pagina, lo stesso del watermark
    except Exception:
        avatar = None
    img = disegna(slide, foto, size, avatar, brand.get("nome") or slug)
    out = slide_path.with_name(slide_path.stem + "_foto.jpg")
    img.save(out, "JPEG", quality=95)
    log.info("Slide rifatta su foto delle storie (%s)", foto.name)
    return out, foto.name
