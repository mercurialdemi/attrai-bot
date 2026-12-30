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


def _sfondo_vero() -> Image.Image | None:
    """Gabriele 27/12 ("fa schifo così"): il muro vero della foto del suo post, senza la scritta."""
    fs = sorted((config.ROOT / "assets" / "muro").glob("muro_*.png"))
    if not fs:
        return None
    import random
    im = Image.open(random.choice(fs)).convert("RGB")
    return im.resize((W, round(im.height * W / im.width)), Image.LANCZOS).crop((0, 0, W, H)) if im.size != (W, H) else im


def crea(testo: str) -> tuple[Image.Image, tuple[int, int, int, int]]:
    """Immagine finita (senza logo) e riquadro occupato dal testo, per non metterci sopra il logo."""
    import random
    testo = re.sub(r"\[\[|\]\]|\*", "", testo).strip()
    titolo, corpo = "", testo
    m = re.match(r"^([^.!?\n]{3,60}:)\s+(.+)$", testo, re.S)          # "Correggimi se sbaglio: ..."
    if m:
        titolo, corpo = m.group(1), m.group(2)
        corpo = corpo[:1].upper() + corpo[1:]
    rnd = random.Random(abs(hash(testo)))
    im = _sfondo_vero() or _sfondo(rnd.randrange(10_000))
    d = ImageDraw.Draw(Image.new("L", (W, H)))
    size = 92
    while True:
        f = ImageFont.truetype(str(FONT), size)
        ft = ImageFont.truetype(str(FONT), int(size * 0.92))
        rt = _a_capo(d, titolo, ft, W - 2 * MARGINE - 40) if titolo else []
        rc = _a_capo(d, corpo, f, W - 2 * MARGINE - 40)
        alt = len(rt) * ft.size * 1.22 + (50 if rt else 0) + len(rc) * f.size * 1.17
        if alt < H * 0.64 or size <= 54:
            break
        size -= 4
    lay = Image.new("L", (W, H), 0)
    y0 = y = int(H * 0.53 - alt / 2)
    righe = [(r, ft, 1.22) for r in rt] + ([None] if rt else []) + [(r, f, 1.17) for r in rc]
    for item in righe:
        if item is None:
            y += 50
            continue
        r, fo, passo = item
        # come lettere vere sul muro: ogni riga un filo storta e con la base che ondeggia appena
        bb = fo.getbbox(r)
        riga = Image.new("L", (bb[2] + 40, int(fo.size * 1.5)), 0)
        ImageDraw.Draw(riga).text((20, int(fo.size * 0.15)), r, font=fo, fill=255, stroke_width=3, stroke_fill=255)
        riga = riga.rotate(rnd.uniform(-1.8, 1.2), resample=Image.BICUBIC, expand=True)
        sx = rnd.uniform(0.96, 1.03)
        riga = riga.resize((int(riga.width * sx), riga.height), Image.BICUBIC)
        lay.paste(riga, (MARGINE - 20 + rnd.randint(-6, 6), y - int(fo.size * 0.15)), riga)
        y += int(fo.size * passo)
    # superficie un po' curva e in prospettiva: a sinistra più vicina
    a = np.asarray(lay).astype(np.float32)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    k = 1 + 0.06 * (1 - xx / W)                                         # più grande a sinistra
    map_x = xx
    map_y = (yy - H * 0.53) / k + H * 0.53 + 10 * np.sin(xx / W * np.pi)
    a = cv2.remap(a, map_x, map_y, cv2.INTER_LINEAR)
    a = cv2.GaussianBlur(a, (0, 0), 0.9) / 255
    g = np.asarray(im.convert("L")).astype(np.float32) / 255
    a = np.clip(a * (0.95 - 0.2 * (g - g.mean())), 0, 1)
    base = np.asarray(im).astype(np.float32)
    inchiostro = np.array([10, 10, 11], np.float32) + 30 * (g[..., None] - 0.4)
    out = base * (1 - a[..., None]) + inchiostro * a[..., None]
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)), (MARGINE - 20, y0 - 40, W - MARGINE + 10, y + 30)


def crea_ai(testo: str) -> Image.Image | None:
    """Gabriele 27/12 ("osserva come quelli che ti ho mandato sono fatti meglio"): lettere 3D in rilievo sul muro,
    rifatte dal modello immagini partendo da uno dei suoi esempi (muro grigio con lettere nere o muro scuro con
    lettere bianche), con la frase nuova al posto della vecchia. Il controllo rilegge il testo; se non torna, None."""
    import io
    import random
    from . import images, writer
    if not config.OPENAI_API_KEY:
        return None
    rif = sorted((config.ROOT / "assets" / "muro").glob("rif_*.jpg"))
    if not rif:
        return None
    pulito = re.sub(r"\[\[|\]\]|\*", "", testo).strip()
    rf = random.choice(rif)
    orig = Image.open(rf).convert("RGB")
    prompt = (
        "This is a photo of three-dimensional letters mounted on a wall, lit by a spotlight. Produce ONE single "
        "finished photo in the same format, no frame, no interface.\n"
        "1. Remove ALL the existing letters and write the Italian text below instead, EXACTLY as written (never add, "
        "translate, omit or change a word, keep accents and punctuation):\n"
        f'"""\n{pulito}\n"""\n'
        "2. Same style as the original: the same thick raised 3D letters with real depth, the same bold rounded sans "
        "serif font, the same color, the same soft shadows on the wall, the same light from the spotlight and the "
        "same slight perspective, left aligned like the original. Break the lines naturally; if the text has two "
        "sentences or a short intro, leave a little more space between the two blocks like the original.\n"
        "3. SAFE AREA: every letter at least 8% of the width away from the left and right edges. POSITION: the text "
        "block is centered vertically on the wall: its middle line at about 50% of the image height, never lower "
        "(the bottom 22% of the image must stay free of text, the logo goes there), and never under the lamp.\n"
        "4. Keep the wall, its texture and the lamp IDENTICAL. No other text, logo, signature or watermark.")
    for tentativo in range(2):
        try:
            out = images._openai_edit(orig, prompt)
        except Exception:
            return None
        if out is None:
            continue
        out = out.resize((W, round(out.height * W / out.width)), Image.LANCZOS)
        if out.height >= H:
            out = out.crop((0, 0, W, H))
        else:
            out = out.resize((W, H), Image.LANCZOS)
        buf = io.BytesIO()
        out.save(buf, "JPEG", quality=92)
        try:
            ok, problemi = writer.check_slide(buf.getvalue(), pulito, "")
        except Exception:
            ok, problemi = True, ""
        if ok:
            return out
        prompt += f"\nThe previous attempt had these problems, fix them: {problemi}"
    return None
