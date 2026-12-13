"""Copertine dei manuali nello stile di AttraiSeduci (Gabriele 13/12: "Perché lei ti ha lasciato" venduto anche su
AttraiSeduci con una copertina sua). L'illustrazione la fa OpenAI con il nostro scheletro (cappello nero a fascia
rossa) come riferimento; titolo e marchio li scrive il codice, così le lettere sono sempre perfette."""
from __future__ import annotations

import logging
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config, pagine

log = logging.getLogger(__name__)

A = config.ROOT / "assets"
RIF = A / "scheletro_cappello_nero.jpg"
ROSSO = (210, 31, 38)
BIANCO = (245, 240, 232)

STILE = ("Dark cinematic oil-painting style, realistic and dramatic like a classic noir movie poster: deep blacks, "
         "rich dark reds, warm golden lamp light, visible brush texture. ")
PERSONAGGIO = ("The protagonist is EXACTLY the character of the reference image: an elegant skeleton in a dark pinstripe "
               "suit, white shirt, red tie and red rose, BLACK hat with a RED band, with his calm, self-assured attitude. ")
VINCOLI = ("The top 35% of the image must be an almost empty dark sky or wall, with no figures, so that a title can "
           "be written there. No text, no letters, no logo anywhere in the image. The hat is BLACK with a red band.")

# scene per manuale: più varianti, una per immagine
SCENE = {
    "perche-lei-ti-ha-lasciato": [
        "Scene: night, light rain. The skeleton sits alone on a wooden park bench under a single old street lamp, "
        "holding a smartphone whose screen glows on his skull. Far away, in the background, a woman in a red dress "
        "walks away under an umbrella and does not turn around. Wet ground reflecting the lamp light.",
        "Scene: a rainy railway platform at night. The skeleton stands still, cigar smoke rising, watching a train "
        "leave; at one lit window of the train the silhouette of a woman looks away. A red rose lies on the wet "
        "ground at his feet. Old station lamps, reflections on the platform.",
    ],
}
SCENA_GENERICA = ("Scene: the skeleton at night in an elegant dark city setting, alone, thoughtful, under a warm "
                  "street lamp, in a moment that tells the theme of the book: {tema}.")


def dir_copertine() -> Path:
    d = pagine._base_data() / "copertine"
    d.mkdir(parents=True, exist_ok=True)
    return d


def copertina_salvata(mid: str, slug: str) -> Path | None:
    """Copertina scelta da Gabriele per questo manuale su questa pagina (caricata da Telegram), se c'è."""
    p = dir_copertine() / f"{mid}@{slug}.png"
    return p if p.exists() else None


def _font(nome: str, size: int):
    return ImageFont.truetype(str(A / nome), size)


def _adatta(d, testo, nome, larg, size):
    while size > 20:
        f = _font(nome, size)
        if d.textlength(testo, font=f) <= larg:
            return f
        size -= 4
    return _font(nome, size)


def _impagina(img: Image.Image, titolo: str, sottotitolo: str) -> Image.Image:
    img = img.convert("RGB")
    W, H = img.size
    # velo scuro in alto per leggere il titolo
    velo = Image.new("L", (1, H))
    for y in range(H):
        t = max(0.0, 1 - y / (H * 0.45))
        velo.putpixel((0, y), int(200 * t ** 1.3))
    img = Image.composite(Image.new("RGB", (W, H), (8, 6, 6)), img, velo.resize((W, H)))
    d = ImageDraw.Draw(img)
    m = int(W * 0.07)
    parole = titolo.upper().split()
    k = 2 if len(parole) > 3 else 1
    r1, r2 = " ".join(parole[:k]), " ".join(parole[k:])
    y = int(H * 0.05)
    f1 = _adatta(d, r1, "titolo_anton.ttf", W - 2 * m, int(W * 0.11))
    d.text((W / 2, y), r1, font=f1, fill=BIANCO, anchor="ma")
    y = d.textbbox((W / 2, y), r1, font=f1, anchor="ma")[3] + int(W * 0.025)
    righe2 = [r2]
    f2 = _adatta(d, r2, "titolo_anton.ttf", W - 2 * m, int(W * 0.17))
    if f2.size < W * 0.12 and len(r2.split()) > 1:      # titolo lungo: su due righe, più grande
        w = r2.split()
        righe2 = [" ".join(w[:len(w) // 2]), " ".join(w[len(w) // 2:])]
        f2 = min((_adatta(d, r, "titolo_anton.ttf", W - 2 * m, int(W * 0.17)) for r in righe2), key=lambda f: f.size)
    for r in righe2:
        ombra = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(ombra).text((W / 2, y + 6), r, font=f2, fill=(0, 0, 0, 170), anchor="ma")
        img.paste(ombra.filter(ImageFilter.GaussianBlur(8)), (0, 0), ombra.filter(ImageFilter.GaussianBlur(8)))
        d = ImageDraw.Draw(img)
        d.text((W / 2, y), r, font=f2, fill=ROSSO, anchor="ma")
        y = d.textbbox((W / 2, y), r, font=f2, anchor="ma")[3] + int(W * 0.02)
    # tratteggio rosso come sulla copertina di AttraiSeduci
    y += int(W * 0.01)
    x, tratto, vuoto = m * 1.6, W * 0.035, W * 0.018
    while x + tratto <= W - m * 1.6:
        d.rounded_rectangle((x, y, x + tratto, y + max(4, W // 180)), radius=3, fill=ROSSO)
        x += tratto + vuoto
    y += int(W * 0.035)
    if sottotitolo:
        fs = _adatta(d, sottotitolo, "arimo_bold.ttf", W - 2 * m, int(W * 0.045))
        d.text((W / 2, y), sottotitolo, font=fs, fill=BIANCO, anchor="ma")
    # marchio in basso: logo tondo + Attrai (bianco) Seduci (rosso)
    fm = _font("arimo_bold.ttf", int(W * 0.042))
    L = int(W * 0.07)
    logo = Image.open(A / "logo.png").convert("RGB").resize((L, L), Image.LANCZOS)
    mk = Image.new("L", (L * 4, L * 4), 0)
    ImageDraw.Draw(mk).ellipse((0, 0, L * 4 - 1, L * 4 - 1), fill=255)
    mk = mk.resize((L, L), Image.LANCZOS)
    wa, ws = d.textlength("Attrai", font=fm), d.textlength("Seduci", font=fm)
    tot = L + int(W * 0.02) + wa + ws
    x0, yc = (W - tot) / 2, H - int(H * 0.055)
    fondo = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(fondo).rounded_rectangle((x0 - 24, yc - L / 2 - 12, x0 + tot + 24, yc + L / 2 + 12), radius=L,
                                            fill=(0, 0, 0, 150))
    img.paste(fondo, (0, 0), fondo)
    img.paste(logo, (int(x0), int(yc - L / 2)), mk)
    d = ImageDraw.Draw(img)
    x = x0 + L + int(W * 0.02)
    d.text((x, yc), "Attrai", font=fm, fill=BIANCO, anchor="lm")
    d.text((x + wa, yc), "Seduci", font=fm, fill=ROSSO, anchor="lm")
    return img


def titolo_di(m: dict) -> tuple[str, str]:
    nome = str(m.get("nome") or "")
    sm = re.match(r"^(.*?)\s*\((.+)\)\s*$", nome)
    return (sm.group(1), f"({sm.group(2)})") if sm else (nome, "")


def genera(mid: str, m: dict, slug: str, quante: int = 2) -> list[Path]:
    """Una o più proposte di copertina in stile AttraiSeduci per il manuale `mid`."""
    from .images import _openai_edit
    ref = Image.open(RIF).convert("RGB")
    r = min(1024 / ref.width, 1536 / ref.height)
    ref = ref.resize((int(ref.width * r), int(ref.height * r)), Image.LANCZOS)
    base = Image.new("RGB", (1024, 1536), (14, 10, 8))
    base.paste(ref, ((1024 - ref.width) // 2, (1536 - ref.height) // 2))
    scene = SCENE.get(mid) or [SCENA_GENERICA.format(tema=str(m.get("dolori") or m.get("nome") or "")[:300])]
    titolo, sotto = titolo_di(m)
    out = []
    for i in range(quante):
        prompt = ("Create a NEW vertical book-cover illustration. " + STILE + PERSONAGGIO + scene[i % len(scene)]
                  + " " + VINCOLI)
        img = _openai_edit(base, prompt)
        if img is None:
            continue
        p = dir_copertine() / f"proposta_{mid}@{slug}_{i + 1}.png"
        _impagina(img, titolo, sotto).save(p, "PNG")
        out.append(p)
    return out
