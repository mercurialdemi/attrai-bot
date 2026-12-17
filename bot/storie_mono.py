"""Formato storie "monocolore" (Gabriele 17/12, sul modello delle storie di @convincimii): sfondo a tinta unita,
titolo grande e stretto in maiuscolo in due colori, sotto 1-2 frasi in serif con le parole chiave colorate,
tutto allineato a sinistra. Il nostro avatar (scontornato, assets/avatar_storie/<pagina>/NN.png) solo
sull'ultima slide e, a volte, sulla prima.

Testo delle slide: il primo blocco è il TITOLO (massimo 7-8 parole, la parte da far risaltare tra **...**),
gli altri blocchi sono il corpo (parole chiave tra **...**)."""
from __future__ import annotations

import random
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import config

W, H = 1080, 1920
M = 92                       # margine laterale
TOP = 330                    # sotto il nome della pagina e la barra delle storie
BOTTOM_TESTO = H - 400       # sopra il campo "invia messaggio"

# due palette per pagina: scura (fondo pieno) e chiara (crema, come l'esempio di Gabriele)
PALETTE = {
    "attraiseduci": [
        {"bg": (14, 11, 9), "titolo": (244, 234, 210), "accento": (222, 0, 20), "testo": (232, 224, 210)},
        {"bg": (243, 241, 238), "titolo": (34, 30, 28), "accento": (190, 10, 25), "testo": (40, 36, 34)},
    ],
    "resetrelazionale": [
        {"bg": (24, 16, 11), "titolo": (246, 236, 222), "accento": (236, 132, 52), "testo": (232, 220, 204)},
        {"bg": (92, 14, 22), "titolo": (250, 244, 236), "accento": (255, 196, 160), "testo": (240, 228, 220)},
        {"bg": (243, 241, 238), "titolo": (34, 30, 28), "accento": (150, 24, 36), "testo": (40, 36, 34)},
    ],
    "amoreinfedele": [
        {"bg": (74, 14, 28), "titolo": (250, 240, 242), "accento": (242, 184, 198), "testo": (240, 226, 230)},
        {"bg": (243, 241, 238), "titolo": (34, 30, 28), "accento": (160, 38, 92), "testo": (40, 36, 34)},
    ],
    "ilpensatore": [
        {"bg": (18, 38, 74), "titolo": (244, 240, 230), "accento": (143, 184, 255), "testo": (226, 230, 240)},
        {"bg": (243, 241, 238), "titolo": (24, 30, 44), "accento": (30, 70, 150), "testo": (36, 40, 50)},
    ],
    "poteresociale": [
        {"bg": (14, 14, 14), "titolo": (244, 240, 232), "accento": (212, 168, 83), "testo": (230, 226, 218)},
        {"bg": (243, 241, 238), "titolo": (24, 24, 24), "accento": (150, 110, 30), "testo": (36, 36, 36)},
    ],
    "ascesamentale": [
        {"bg": (22, 22, 22), "titolo": (244, 240, 232), "accento": (212, 168, 83), "testo": (230, 226, 218)},
        {"bg": (243, 241, 238), "titolo": (24, 24, 24), "accento": (150, 110, 30), "testo": (36, 36, 36)},
    ],
}

ISTRUZIONI = (
    "FORMATO MONOCOLORE (Gabriele 17/12): ogni slide ha al massimo 2 blocchi. Il PRIMO è un TITOLO secco di "
    "massimo 7 parole (verrà scritto grande, in maiuscolo), con la parte da far risaltare tra **...** (di solito "
    "la seconda metà: 'Non sei tu **a essere insicuro.**'). Il SECONDO blocco, facoltativo, è 1-2 frasi brevi "
    "(massimo 25 parole) con le parole chiave tra **...**. Una slide può avere solo il titolo. Niente simboli "
    "iniziali (^ ° § !) in questo formato.")


def _font_titolo(size: int):
    return ImageFont.truetype(str(config.ROOT / "assets" / "titolo_anton.ttf"), size)


def _font_testo(size: int, bold: bool = False):
    f = ImageFont.truetype(str(config.ROOT / "assets" / "fonts" / "PlayfairDisplay.ttf"), size)
    try:
        f.set_variation_by_axes([700 if bold else 420])
    except Exception:
        pass
    return f


def _parole(testo: str) -> list[tuple[str, bool]]:
    out, ev = [], False
    for tok in re.split(r"(\*\*)", testo or ""):
        if tok == "**":
            ev = not ev
            continue
        for w in tok.split():
            if out and re.match(r"^[,.;:!?…»)]+$", w):     # punteggiatura subito dopo una parola evidenziata
                out[-1] = (out[-1][0] + w, out[-1][1])
            else:
                out.append((w, ev))
    return out


def _a_capo(parole, f, fb, larg, d) -> list[list[tuple[str, bool]]]:
    righe, cur, lw = [], [], 0.0
    sp = d.textlength(" ", font=f)
    for w, ev in parole:
        ww = d.textlength(w, font=fb if ev else f)
        if cur and lw + sp + ww > larg:
            righe.append(cur)
            cur, lw = [], 0.0
        lw += (sp if cur else 0) + ww
        cur.append((w, ev))
    if cur:
        righe.append(cur)
    return righe


def _titolo_e_corpo(blocchi: list[str]) -> tuple[list[tuple[str, bool]], list[str]]:
    bl = [re.sub(r"^[\^°§!]\s*", "", b).strip() for b in blocchi if (b or "").strip()]
    if not bl:
        return [], []
    primo = bl[0]
    if len(primo.replace("**", "").split()) > 12:          # niente titolo: solo corpo
        return [], bl
    primo = primo.replace("«", "“").replace("»", "”")      # il font dei titoli non ha le virgolette basse
    par = [(w.upper(), ev) for w, ev in _parole(primo)]
    if par and not any(ev for _, ev in par):               # nessuna parte segnata: la seconda metà risalta
        k = max(1, len(par) // 2)
        par = [(w, i >= k) for i, (w, _) in enumerate(par)]
    return par, bl[1:]


def scegli_palette(slug: str, indice: int | None = None) -> dict:
    p = PALETTE.get(slug) or PALETTE["attraiseduci"]
    return p[indice % len(p)] if indice is not None else random.choice(p)


def avatar_file(slug: str) -> Path | None:
    d = config.ROOT / "assets" / "avatar_storie" / slug
    fs = sorted(d.glob("*.png")) if d.exists() else []
    return random.choice(fs) if fs else None


LAYOUT = ["sinistra", "centro", "fascia"]


def disegna(blocchi: list[str], slug: str, pal: dict, avatar: Path | None = None,
            sticker: bool = False, layout: str = "sinistra", immagine: Path | None = None) -> Image.Image:
    """layout: sinistra (come @convincimii), centro (righe centrate, avatar in basso al centro),
    fascia (titolo dentro una fascia piena del colore d'accento). immagine: copertina del libro al posto
    dell'avatar (in basso al centro, con ombra)."""
    img = Image.new("RGB", (W, H), pal["bg"])
    d = ImageDraw.Draw(img)
    larg = W - 2 * M
    titolo, corpo = _titolo_e_corpo(blocchi)
    top = int(H * 0.36) if sticker else TOP              # lo sticker sondaggio sta nella parte alta
    fs = 64
    size = 170 if titolo and not corpo else 160
    while True:
        ft = _font_titolo(size)
        # come nell'esempio: la parte che risalta parte su una riga nuova
        gruppi, rt = [], []
        for w, ev in titolo:
            if gruppi and gruppi[-1][0][1] == ev:
                gruppi[-1].append((w, ev))
            else:
                gruppi.append([(w, ev)])
        if len(gruppi) <= 3:
            for g in gruppi:
                rt += _a_capo(g, ft, ft, larg, d)
        else:
            rt = _a_capo(titolo, ft, ft, larg, d)
        lh = int(size * 0.98)
        ftx, ftb = _font_testo(fs), _font_testo(fs, True)
        rc = [_a_capo(_parole(c), ftx, ftb, larg, d) for c in corpo]
        alt_corpo = sum(len(b) * int(fs * 1.34) for b in rc) + len(rc) * int(fs * 0.85)
        alt = len(rt) * lh + (int(fs * 0.9) if rt and rc else 0) + alt_corpo
        spazio_av = H - (top + alt) - 40
        limite = BOTTOM_TESTO if not avatar else H - int(H * 0.26)
        if (top + alt <= limite and (not avatar or spazio_av >= H * 0.28)) or size <= 96:
            break
        size -= 8
        if size < 120 and fs > 48:
            fs -= 4
    y = top
    if immagine and spazio_av >= H * 0.20:
        from PIL import ImageFilter
        cv = Image.open(immagine).convert("RGB")
        h = int(min(H * 0.36, spazio_av - 40))
        w = int(cv.width * h / cv.height)
        cv = cv.resize((w, h), Image.LANCZOS)
        x0, y0 = (W - w) // 2, H - h - 150
        ombra = Image.new("L", (W, H), 0)
        ImageDraw.Draw(ombra).rectangle((x0 + 14, y0 + 22, x0 + w + 14, y0 + h + 22), fill=150)
        ombra = ombra.filter(ImageFilter.GaussianBlur(22))
        img.paste((0, 0, 0), (0, 0), ombra)
        img.paste(cv, (x0, y0))
    elif avatar and spazio_av >= H * 0.20:
        av = Image.open(avatar).convert("RGBA")
        av = av.crop(av.getbbox())
        h = int(min(H * 0.42, spazio_av))
        w = int(av.width * h / av.height)
        if w > W * 0.9:
            w = int(W * 0.9)
            h = int(av.height * w / av.width)
        av = av.resize((w, h), Image.LANCZOS)
        x = (W - w) // 2 if layout == "centro" else W - w + int(w * 0.06)
        img.paste(av, (x, H - h), av)
    elif not sticker:
        y = max(top, (BOTTOM_TESTO + TOP - alt) // 2 - 40)  # senza avatar: blocco centrato
    def x_riga(riga, fn):
        if layout != "centro":
            return M
        lw = sum(d.textlength(w, font=fn(ev)) for w, ev in riga) + d.textlength(" ", font=fn(False)) * (len(riga) - 1)
        return int((W - lw) / 2)

    if layout == "fascia" and rt:
        pad = int(size * 0.24)
        bb = d.textbbox((M, y), "ÀQ", font=ft)          # dove cadono davvero le lettere rispetto a y
        top_b = bb[1] - pad
        bot_b = y + (len(rt) - 1) * lh + (bb[3] - y) + pad
        d.rectangle((0, top_b, W, bot_b), fill=pal["accento"])
    for riga in rt:
        x = x_riga(riga, lambda ev: ft)
        for w, ev in riga:
            if layout == "fascia":
                col = pal["bg"] if not ev else (255, 255, 255)
            else:
                col = pal["accento"] if ev else pal["titolo"]
            d.text((x, y), w, font=ft, fill=col)
            x += d.textlength(w + " ", font=ft)
        y += lh
    if rt and rc:
        y += int(fs * 0.9) + (int(size * 0.35) if layout == "fascia" else 0)
    for b in rc:
        for riga in b:
            x = x_riga(riga, lambda ev: ftb if ev else ftx)
            for w, ev in riga:
                f = ftb if ev else ftx
                d.text((x, y), w, font=f, fill=pal["accento"] if ev else pal["testo"])
                x += d.textlength(w + " ", font=f)
            y += int(fs * 1.34)
        y += int(fs * 0.85)
    return img
