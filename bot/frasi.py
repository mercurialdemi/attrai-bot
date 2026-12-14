"""Gabriele 14/12: "mando un link, il bot capisce che è un post singolo e ci mette sotto il nostro scheletro".
Post di una sola immagine con una frase ad effetto -> la frase (tradotta) su una scena con il personaggio della
pagina (AttraiSeduci lo scheletro, le altre pagine il loro), nel formato 4:5 del feed."""
from __future__ import annotations

import logging
import random
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config, pagine, storie, writer

log = logging.getLogger(__name__)
W, H = 1080, 1350

SCENE = [
    "seduto da solo al bancone di un bar elegante di notte, un bicchiere di whisky davanti, luci calde soffuse",
    "in piedi davanti a una grande finestra di notte, la città illuminata sotto di lui, le mani in tasca",
    "alla guida di un'auto d'epoca di notte, la strada bagnata dalla pioggia e le luci della città sul cruscotto",
    "seduto a un tavolo da scacchi in una biblioteca antica, una mossa appena fatta, una lampada verde accesa",
    "che cammina sotto la pioggia in una strada di città deserta, ombrello nero, lampioni e riflessi sull'asfalto",
    "appoggiato al parapetto di un ponte di notte, il fumo del sigaro che sale, il fiume e le luci sotto",
    "seduto su una poltrona di pelle rossa in uno studio scuro, un libro aperto sulle ginocchia, il camino acceso",
    "su una terrazza di notte sopra i tetti di una città, un calice in mano, lo sguardo lontano",
    "in un casinò elegante, in piedi accanto a un tavolo da gioco, calmo mentre gli altri si agitano",
    "su un binario di stazione di notte, la valigia accanto, il treno che arriva tra il vapore",
    "seduto a un pianoforte in un locale jazz quasi vuoto, una sola luce dall'alto",
    "davanti allo specchio di un camerino d'epoca, si sistema il nodo della cravatta, lampadine intorno allo specchio",
]


def _scena(personaggio: Image.Image, scena: str) -> Image.Image | None:
    from .images import _openai_edit
    from .cta_illustrata import _descrizione_personaggio
    desc, scheletro = _descrizione_personaggio()
    chi = ("uno scheletro elegante in completo scuro gessato, camicia bianca, cravatta e rosa rossa, cappello NERO "
           "con fascia ROSSA, con il suo atteggiamento sicuro e un po' beffardo" if scheletro else desc)
    prompt = ("Crea un'illustrazione verticale 4:5 nello stile di un dipinto a olio cinematografico e scuro, realistico, "
              "neri profondi, rossi intensi e luce calda dorata. Il protagonista è il personaggio dell'immagine di "
              f"riferimento: {chi}. Scena: il personaggio {scena}. Il personaggio sta nella metà BASSA dell'immagine, "
              "intero o a mezzo busto, mai tagliato in modo strano. La metà ALTA dell'immagine deve essere uno spazio "
              "scuro e calmo (cielo notturno, muro, penombra), senza figure né oggetti importanti, perché lì andrà una "
              "frase. Nessuna scritta, nessuna lettera, nessun logo nell'immagine.")
    ref = personaggio.convert("RGB")
    r = min(1088 / ref.width, 1360 / ref.height)
    ref = ref.resize((int(ref.width * r), int(ref.height * r)), Image.LANCZOS)
    base = Image.new("RGB", (1088, 1360), (14, 10, 8))
    base.paste(ref, ((1088 - ref.width) // 2, (1360 - ref.height) // 2))
    return _openai_edit(base, prompt)


def _righe(d, testo: str, f, larg: int) -> list[list[tuple[str, bool]]]:
    """Parole con il flag rosso ([[...]]), divise in righe che stanno nella larghezza."""
    parole, rosso = [], False
    for tok in re.split(r"(\[\[|\]\])", testo):
        if tok == "[[":
            rosso = True
        elif tok == "]]":
            rosso = False
        else:
            parole += [(w, rosso) for w in tok.split()]
    righe, cur = [], []
    for w in parole:
        prova = " ".join(x for x, _ in cur + [w])
        if cur and d.textlength(prova, font=f) > larg:
            righe.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        righe.append(cur)
    return righe


def impagina(scena: Image.Image, testo: str, accento: tuple) -> Image.Image:
    img = scena.convert("RGB").resize((W, H), Image.LANCZOS)
    # sfumatura scura dall'alto per leggere la frase
    velo = Image.new("L", (1, H))
    for y in range(H):
        velo.putpixel((0, y), int(215 * max(0.0, 1 - y / (H * 0.62)) ** 1.2))
    img = Image.composite(Image.new("RGB", (W, H), (6, 5, 5)), img, velo.resize((W, H)))
    d = ImageDraw.Draw(img)
    font_path = str(config.ROOT / "assets" / "montserrat_bold.ttf")
    m = int(W * 0.08)
    testo = testo.strip()
    if "[[" not in testo and len(testo.split()) > 3:   # parole in rosso: se non ci sono, le ultime due
        testo = re.sub(r"(\S+\s+\S+)\s*$", r"[[\1]]", testo)
    paragrafi = [p for p in re.split(r"\n\s*\n|\n", testo) if p.strip()]
    size = int(W * 0.075)
    while True:
        f = ImageFont.truetype(font_path, size)
        blocchi = [_righe(d, p, f, W - 2 * m) for p in paragrafi]
        alto = sum(len(b) for b in blocchi) * int(size * 1.22) + (len(blocchi) - 1) * int(size * 0.5)
        if alto <= H * 0.42 or size <= int(W * 0.045):
            break
        size -= 2
    y = int(H * 0.07) + max(0, int((H * 0.42 - alto) / 2))
    bianco = (245, 240, 232)
    for b in blocchi:
        for riga in b:
            lw = d.textlength(" ".join(x for x, _ in riga), font=f)
            x = (W - lw) / 2
            for k, (parola, ros) in enumerate(riga):
                t = parola + (" " if k < len(riga) - 1 else "")
                d.text((x + 2, y + 3), t, font=f, fill=(0, 0, 0))
                d.text((x, y), t, font=f, fill=accento if ros else bianco)
                x += d.textlength(t, font=f)
            y += int(size * 1.22)
        y += int(size * 0.5)
    return img


def crea(testo: str, jdir: Path) -> Path | None:
    """La slide-frase finita (con il marchio della pagina), oppure None se la pagina non ha un personaggio."""
    from .cta_illustrata import personaggio_pagina
    from . import images
    pers = personaggio_pagina()
    if pers is None or not testo.strip():
        return None
    scena = None
    for _ in range(2):
        scena = _scena(pers, random.choice(SCENE))
        if scena is not None:
            break
    if scena is None:
        return None
    pal = storie.PALETTE_PAGINA.get(pagine.corrente()) or {"accento": "#E5605A"}
    acc = pal["accento"].lstrip("#")
    accento = tuple(int(acc[i:i + 2], 16) for i in (0, 2, 4))
    img = impagina(scena, testo, accento)
    try:
        img = images.add_brand_mark(img, writer.load_brand())
    except Exception:
        log.exception("Marchio non messo sulla frase")
    out = jdir / "frase.jpg"
    img.save(out, "JPEG", quality=95, subsampling=0)
    return out
