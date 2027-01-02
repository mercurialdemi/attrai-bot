"""Formato storie "monocolore" (Gabriele 17/12, sul modello delle storie di @convincimii): sfondo a tinta unita,
titolo grande e stretto in maiuscolo in due colori, sotto 1-2 frasi in serif (Lora) con le parole chiave colorate,
tutto allineato a sinistra. Il nostro avatar (scontornato, assets/avatar_storie/<pagina>/NN.png) solo
sull'ultima slide e, a volte, sulla prima.

Testo delle slide: il primo blocco è il TITOLO (massimo 7-8 parole, la parte da far risaltare tra **...**),
gli altri blocchi sono il corpo (parole chiave tra **...**)."""
from __future__ import annotations

import logging
import random
import re
from pathlib import Path

import numpy as np

from PIL import Image, ImageDraw, ImageFont

from . import config

log = logging.getLogger(__name__)

W, H = 1080, 1920
M = 92                       # margine laterale
TOP = 330                    # sotto il nome della pagina e la barra delle storie
BOTTOM_TESTO = H - 320       # sopra il campo "invia messaggio"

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
    "amoreinfedele": [         # Gabriele 22/12: "su Amore possiamo mettere le scritte rosse"
        {"bg": (20, 12, 14), "titolo": (248, 236, 238), "accento": (226, 48, 78), "testo": (238, 226, 228)},
        {"bg": (243, 241, 238), "titolo": (34, 30, 28), "accento": (184, 22, 48), "testo": (40, 36, 34)},
    ],
    "ilpensatore": [
        {"bg": (18, 38, 74), "titolo": (244, 240, 230), "accento": (143, 184, 255), "testo": (226, 230, 240)},
        {"bg": (243, 241, 238), "titolo": (24, 30, 44), "accento": (30, 70, 150), "testo": (36, 40, 50)},
    ],
    "poteresociale": [
        {"bg": (14, 14, 14), "titolo": (244, 240, 232), "accento": (212, 168, 83), "testo": (230, 226, 218)},
        {"bg": (243, 241, 238), "titolo": (24, 24, 24), "accento": (150, 110, 30), "testo": (36, 36, 36)},
    ],
    "ascesamentale": [         # 22/12: verde smeraldo, per non somigliare a Potere Sociale (nero e oro)
        {"bg": (12, 22, 20), "titolo": (236, 244, 240), "accento": (64, 186, 140), "testo": (222, 232, 228)},
        {"bg": (243, 241, 238), "titolo": (20, 30, 26), "accento": (20, 120, 88), "testo": (32, 40, 36)},
    ],
}

ISTRUZIONI = (
    "FORMATO MONOCOLORE (Gabriele 17/12): il PRIMO blocco di ogni slide è un TITOLO secco di massimo 7 parole "
    "(verrà scritto grande, in maiuscolo), con la parte da far risaltare tra **...** (di solito la seconda metà: "
    "'Non sei tu **a essere insicuro.**'). Sotto, 2 o 3 blocchi brevi che lo sviluppano (Gabriele: 'troppo brevi'): "
    "una scena concreta, il meccanismo, la conseguenza; in tutto 30-50 parole per slide, una frase o due per blocco, "
    "con le parole chiave tra **...** (poche). La prima slide di un lancio, sopra cui va il sondaggio, sta sulle "
    "20-25 parole. Niente simboli iniziali (^ ° § !) in questo formato.")


ISTRUZIONI_DOMANDE = (
    "BOX DOMANDE (Gabriele 17/12: 'l'enfasi va data alla domanda, non alla premessa'): il TITOLO grande è "
    "l'INVITO a scrivere la domanda, detto in modo diretto e preciso (es. 'Scrivimi la frase di lei **che non hai "
    "mai capito.**', 'Qual è il messaggio **che non sai come leggere?**'). Sotto, UNA sola frase breve (massimo "
    "15-20 parole) con la promessa, scritta piana: 'Ti dico **cosa voleva dire davvero.**' Mai la premessa come "
    "titolo. NIENTE frasi di esempio tra virgolette o tra parentesi (Gabriele 17/12: 'qua sono inutili'). Lo "
    "sticker domanda di Instagram va subito sotto il testo.")


# Gabriele 22/12: "a livello grafico le storie non possono somigliarsi tra pagine". Ogni pagina ha i suoi
# caratteri, la sua impaginazione e la sua fascia del libro (i colori sono in PALETTE).
#   titolo/testo: (file, peso per i font variabili, nome del font in Canva); scala: dimensione del titolo
#   rispetto ad Anton; passo: interlinea del titolo; maiuscolo: titolo in maiuscolo; layout: impaginazioni
#   ammesse; fascia: come si mostra il nome del libro nell'ultima slide; barra: riga d'accento a fianco del titolo
_F = config.ROOT / "assets"
STILI = {
    "attraiseduci": {"titolo": (_F / "titolo_anton.ttf", None, "Anton"), "testo": (_F / "fonts/Lora.ttf", (470, 700), "Lora"),
                     "scala": 1.0, "passo": 0.98, "maiuscolo": True, "layout": ["sinistra", "centro", "fascia"],
                     "fascia": "piena"},
    "resetrelazionale": {"titolo": (_F / "fonts/Cinzel.ttf", 800, "Cinzel"), "testo": (_F / "fonts/Lora.ttf", (470, 700), "Lora"),
                         "scala": 0.66, "passo": 1.12, "maiuscolo": True, "layout": ["centro"], "fascia": "linee"},
    "poteresociale": {"titolo": (_F / "fonts/BebasNeue-Regular.ttf", None, "Bebas Neue"),
                      "testo": ((_F / "montserrat_regular.ttf", _F / "montserrat_bold.ttf"), None, "Montserrat"),
                      "scala": 1.08, "passo": 0.95, "maiuscolo": True, "layout": ["sinistra"], "fascia": "cornice",
                      "barra": True, "corpo": 0.86},
    "ilpensatore": {"titolo": (_F / "fonts/PlayfairDisplay.ttf", 800, "Playfair Display"),
                    "testo": (_F / "fonts/CormorantGaramond.ttf", (560, 700), "Cormorant Garamond"),
                    "scala": 0.70, "passo": 1.12, "maiuscolo": False, "layout": ["centro"], "fascia": "pillola",
                    "corpo": 1.12},
    "amoreinfedele": {"titolo": (_F / "serif_dm.ttf", None, "DM Serif Display"),
                      "testo": ((_F / "poppins_regular.ttf", _F / "poppins_semibold.ttf"), None, "Poppins"),
                      "scala": 0.74, "passo": 1.08, "maiuscolo": False, "layout": ["sinistra", "centro"],
                      "fascia": "tonda", "corpo": 0.86},
    "ascesamentale": {"titolo": (_F / "titolo_oswald_bold.ttf", None, "Oswald"),
                      "testo": ((_F / "montserrat_regular.ttf", _F / "montserrat_bold.ttf"), None, "Montserrat"),
                      "scala": 0.82, "passo": 1.12, "maiuscolo": True, "layout": ["sinistra", "fascia"],
                      "fascia": "barra", "corpo": 0.86},
}
_STILE = {"slug": "attraiseduci"}            # pagina della slide che si sta disegnando


def stile(slug: str | None = None) -> dict:
    return STILI.get(slug or _STILE["slug"]) or STILI["attraiseduci"]


def _font_titolo(size: int):
    f, peso, _ = stile()["titolo"]
    ft = ImageFont.truetype(str(f), size)
    if peso:
        try:
            ft.set_variation_by_axes([peso])
        except Exception:
            pass
    return ft


def _font_testo(size: int, bold: bool = False):
    # Gabriele 22/12: il Playfair era troppo fine; Lora resta elegante ma si legge meglio
    f, pesi, _ = stile()["testo"]
    if isinstance(f, tuple):                 # due file: normale e grassetto
        return ImageFont.truetype(str(f[1] if bold else f[0]), size)
    ft = ImageFont.truetype(str(f), size)
    if pesi:
        try:
            ft.set_variation_by_axes([pesi[1] if bold else pesi[0]])
        except Exception:
            pass
    return ft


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


def _unisci_virgolette(parole: list[tuple[str, bool]]) -> list[tuple[str, bool]]:
    """02/01 (Gabriele, titolo 'QUEL "DECIDI / TU" TI STA'): una frase corta tra virgolette (fino a 4 parole)
    non si spezza mai a capo: diventa un pezzo unico."""
    apre, chiude = "“\"«", "”\"»"
    out, buf = [], None
    for w, ev in parole:
        fine = w.rstrip(".,!?;:")[-1:]
        if buf is None and w[:1] in apre and not (len(w) > 1 and fine in chiude):
            buf = [(w, ev)]
            continue
        if buf is not None:
            buf.append((w, ev))
            if fine in chiude:
                out.append((" ".join(x for x, _ in buf), any(e for _, e in buf)))
                buf = None
            elif len(buf) >= 4:
                out.extend(buf)
                buf = None
            continue
        out.append((w, ev))
    if buf:
        out.extend(buf)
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
    par = [(w.upper() if stile()["maiuscolo"] else w, ev) for w, ev in _unisci_virgolette(_parole(primo))]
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
            sticker: bool = False, layout: str = "sinistra", immagine: Path | None = None,
            elementi: list | None = None, base: Image.Image | None = None, limite_base: int = 0,
            box_sotto: bool = False, top_testo: int | None = None) -> Image.Image:
    """layout: sinistra (come @convincimii), centro (righe centrate, avatar in basso al centro),
    fascia (titolo dentro una fascia piena del colore d'accento). immagine: copertina del libro al posto
    dell'avatar (in basso al centro, con ombra)."""
    _STILE["slug"] = slug                       # caratteri e dettagli della pagina (STILI)
    stl = stile(slug)
    img = base.copy() if base is not None else Image.new("RGB", (W, H), pal["bg"])
    d = ImageDraw.Draw(img)
    larg = W - 2 * M - (40 if stl.get("barra") else 0)
    titolo, corpo = _titolo_e_corpo(blocchi)
    top = int(H * 0.36) if (sticker and not box_sotto) else (top_testo or TOP)   # sticker sondaggio: parte alta
    # Gabriele 17/12: il BOX DOMANDE di Instagram va SOTTO il testo: si lascia libero uno spazio della sua misura
    # (circa 1080x520 px, sticker grande e leggibile) tra il testo e l'avatar
    riserva = 560 if box_sotto else 0
    kc = stl.get("corpo", 1.0)
    fs, fs_min = int(62 * kc), int(52 * kc)
    # 02/01 (Gabriele: "pessima come storia slide 1", titolo enorme su 4 righe): titolo più contenuto e mai
    # oltre 3 righe
    size = int((150 if titolo and not corpo else 128) * stl["scala"])
    size_min = int(96 * stl["scala"])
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
        lh = int(size * stl["passo"])
        ftx, ftb = _font_testo(fs), _font_testo(fs, True)
        rc = [_a_capo(_parole(c), ftx, ftb, larg, d) for c in corpo]
        alt_corpo = sum(len(b) * int(fs * 1.34) for b in rc) + len(rc) * int(fs * 0.85)
        alt = len(rt) * lh + (int(fs * 1.3) if rt and rc else 0) + alt_corpo
        spazio_av = H - (top + alt) - 40 - riserva
        limite = limite_base or ((BOTTOM_TESTO if not avatar else H - int(H * 0.26)) - riserva)
        serve_img = H * (0.30 if immagine else 0.16 if box_sotto else 0.28)
        if ((top + alt <= limite and (not (avatar or immagine) or spazio_av >= serve_img) and len(rt) <= 3)
                or size <= size_min):
            break
        if len(rt) > 3 and top + alt <= limite:
            size -= max(4, int(8 * stl["scala"]))
            continue
        if fs > fs_min:        # prima si stringe il testo sotto: il titolo deve restare grande
            fs -= 4
        else:
            size -= max(4, int(8 * stl["scala"]))
    y = top
    if immagine and spazio_av >= H * 0.20:
        from PIL import ImageFilter
        cv = Image.open(immagine).convert("RGB")
        h = int(min(H * 0.36, spazio_av - 190))      # la copertina finisce 150 px sopra il fondo
        w = int(cv.width * h / cv.height)
        cv = cv.resize((w, h), Image.LANCZOS)
        x0, y0 = (W - w) // 2, H - h - 150
        ombra = Image.new("L", (W, H), 0)
        ImageDraw.Draw(ombra).rectangle((x0 + 14, y0 + 22, x0 + w + 14, y0 + h + 22), fill=150)
        ombra = ombra.filter(ImageFilter.GaussianBlur(22))
        img.paste((0, 0, 0), (0, 0), ombra)
        img.paste(cv, (x0, y0))
        if elementi is not None:
            elementi.append({"tipo": "img", "im": cv.copy(), "box": (x0, y0, w, h)})
    elif avatar and spazio_av >= H * (0.13 if box_sotto else 0.20):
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
        if elementi is not None:
            elementi.append({"tipo": "img", "im": av.copy(), "box": (x, H - h, w, h)})
    elif not sticker and base is None:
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
        if elementi is not None:
            elementi.append({"tipo": "rett", "box": (0, top_b, W, bot_b), "colore": pal["accento"]})
    if elementi is not None and rt:
        col_t = ({False: pal["bg"], True: (255, 255, 255)} if layout == "fascia"
                 else {False: pal["titolo"], True: pal["accento"]})
        elementi.append({"tipo": "testo", "y": y, "righe": rt, "font": stl["titolo"][2], "size": size, "passo": lh,
                         "x": M - 4 + (40 if stl.get("barra") and layout != "fascia" else 0),
                         "colori": col_t, "bold": False, "centro": layout == "centro"})
    if stl.get("barra") and rt and layout != "fascia":     # Potere Sociale: riga d'accento a fianco del titolo
        bb = d.textbbox((M, y), "ÀQ", font=ft)
        y_fine = y + (len(rt) - 1) * lh + (bb[3] - y)
        d.rectangle((M - 4, bb[1], M + 6, y_fine), fill=pal["accento"])
        if elementi is not None:
            elementi.append({"tipo": "rett", "box": (M - 4, bb[1], M + 6, y_fine), "colore": pal["accento"]})
    x_barra = 40 if stl.get("barra") and layout != "fascia" else 0
    for riga in rt:
        x = x_riga(riga, lambda ev: ft) + x_barra
        for w, ev in riga:
            if layout == "fascia":
                col = pal["bg"] if not ev else (255, 255, 255)
            else:
                col = pal["accento"] if ev else pal["titolo"]
            d.text((x, y), w, font=ft, fill=col)
            x += d.textlength(w + " ", font=ft)
        y += lh
    if rt and rc:
        y += int(fs * 1.3) + (int(size * 0.35) if layout == "fascia" else 0)
    for b in rc:
        if elementi is not None:
            elementi.append({"tipo": "testo", "y": y, "righe": b, "font": stl["testo"][2], "size": fs,
                             "passo": int(fs * 1.34), "colori": {False: pal["testo"], True: pal["accento"]},
                             "bold": True, "centro": layout == "centro"})
        for riga in b:
            x = x_riga(riga, lambda ev: ftb if ev else ftx)
            for w, ev in riga:
                f = ftb if ev else ftx
                d.text((x, y), w, font=f, fill=pal["accento"] if ev else pal["testo"])
                x += d.textlength(w + " ", font=f)
            y += int(fs * 1.34)
        y += int(fs * 0.85)
    return img


def canva(serie: list[tuple[dict, list]], out_path: Path) -> Path:
    """File PowerPoint per Canva: sfondo a tinta unita, fascia, avatar/copertina come immagini e testi
    MODIFICABILI (Anton per i titoli, Lora per il testo, stessi colori e stesse righe).
    serie: [(palette, elementi raccolti da disegna), ...]"""
    import io
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_AUTO_SIZE, PP_ALIGN
    from pptx.util import Emu, Pt
    PX = 9525
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(W * PX), Emu(H * PX)
    for pal, els in serie:
        s = prs.slides.add_slide(prs.slide_layouts[6])
        s.background.fill.solid()
        s.background.fill.fore_color.rgb = RGBColor(*pal["bg"])
        for e in els:
            if e["tipo"] == "rett":
                x0, y0, x1, y1 = e["box"]
                forma = MSO_SHAPE.ROUNDED_RECTANGLE if e.get("raggio") else MSO_SHAPE.RECTANGLE
                r = s.shapes.add_shape(forma, Emu(int(x0 * PX)), Emu(int(y0 * PX)),
                                       Emu(int((x1 - x0) * PX)), Emu(int((y1 - y0) * PX)))
                if e.get("raggio"):
                    r.adjustments[0] = min(0.5, e["raggio"] / max(1, min(x1 - x0, y1 - y0)))
                if e.get("contorno"):              # cornice: solo il bordo
                    r.fill.background()
                    r.line.color.rgb = RGBColor(*e["colore"]); r.line.width = Emu(int(e["contorno"] * PX))
                else:
                    r.fill.solid(); r.fill.fore_color.rgb = RGBColor(*e["colore"]); r.line.fill.background()
            elif e["tipo"] == "img":
                buf = io.BytesIO(); e["im"].save(buf, "PNG"); buf.seek(0)
                x, y, w, h = e["box"]
                s.shapes.add_picture(buf, Emu(int(x * PX)), Emu(int(y * PX)), Emu(int(w * PX)), Emu(int(h * PX)))
            else:
                n = len(e["righe"])
                alto = e["passo"] * n + e["size"] * 0.4
                x_t = e.get("x", M - 4)
                box = s.shapes.add_textbox(Emu(int(x_t * PX)), Emu(int(e["y"] * PX)),
                                           Emu(int((W - x_t - M + 26) * PX)), Emu(int(alto * PX)))
                tf = box.text_frame
                tf.word_wrap = True
                tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                tf.auto_size = MSO_AUTO_SIZE.NONE
                for i, riga in enumerate(e["righe"]):
                    par = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                    par.alignment = PP_ALIGN.CENTER if e["centro"] else PP_ALIGN.LEFT
                    par.line_spacing = Pt(e["passo"] * 0.75)
                    for k, (w, ev) in enumerate(riga):
                        run = par.add_run()
                        run.text = w + (" " if k < len(riga) - 1 else "")
                        f = run.font
                        f.name = e["font"]
                        f.size = Pt(e["size"] * 0.75)
                        f.bold = bool(ev and e["bold"])
                        f.color.rgb = RGBColor(*e["colori"][bool(ev)])
    prs.save(out_path)
    return out_path


def storia_libro(blocchi: list[str], slug: str, mid: str, pal: dict, elementi: list | None = None) -> Image.Image | None:
    """Gabriele 17/12 (esempio del giullare col tablet): ultima storia di vendita a tutto schermo col nostro avatar
    che mostra il libro. Immagini con il libro verde (assets/cta_libri/<pagina>/libroN_*.png), copertina incollata
    sul verde; sopra il titolo grande e una frase; sotto lo spazio per lo sticker link. None se la pagina non le ha."""
    from . import cta_illustrata as ci
    covers = ci.BOOKS.get(mid, [mid])
    d = config.ROOT / "assets" / "cta_libri" / slug
    fs = sorted(d.glob(f"libro{len(covers)}_*.png")) if d.exists() else []
    if not fs:
        return _storia_da_cta_pronta(slug, mid, elementi)
    img = Image.open(random.choice(fs)).convert("RGB")
    quads, _ = ci._green_quads(img, len(covers))
    if len(quads) != len(covers):
        return None
    img = ci._incolla_chroma(img, quads, [ci._copertina(c) for c in covers])
    fg = img.resize((W, int(img.height * W / img.width)), Image.LANCZOS)
    fondo = fg.resize((1, 1), box=(0, 0, W, 20)).getpixel((0, 0))       # lo stesso nero della parte alta
    st = Image.new("RGB", (W, H), fondo)
    y = H - 300 - fg.height
    st.paste(fg, (0, y))
    st.paste(Image.new("RGB", (W, 160), fondo), (0, H - 460), Image.linear_gradient("L").resize((W, 160)))
    if elementi is not None:
        elementi.append({"tipo": "img", "im": st.copy(), "box": (0, 0, W, H)})
    pal2 = {**pal, "bg": fondo}
    bl = [b for b in blocchi if (b or "").strip()][:2]          # titolo e una frase: il resto lo dice l'immagine
    return disegna(bl, slug, pal2, base=st, limite_base=y + int(fg.height * 0.30), elementi=elementi)


def _storia_da_cta_pronta(slug: str, mid: str, elementi: list | None = None) -> Image.Image | None:
    """Gabriele 17/12 ("ti ho già mandato le foto con i manuali già impaginati"): sulle pagine senza le immagini
    col libro verde, l'ultima storia di vendita è la seconda slide di una CTA pronta (l'avatar col manuale vero,
    già impaginata), messa intera nella storia con lo sfondo sfocato e lo spazio sotto per lo sticker link."""
    from PIL import ImageFilter
    d = config.ROOT / "assets" / "cta_pronte" / slug / mid
    fs = sorted(d.glob("*_2.jpg")) if d.exists() else []
    if not fs:
        return None
    im = Image.open(random.choice(fs)).convert("RGB")
    fg = im.resize((W, int(im.height * W / im.width)), Image.LANCZOS)
    s = max(W / im.width, H / im.height)
    fondo = im.resize((int(im.width * s) + 1, int(im.height * s) + 1), Image.LANCZOS)
    fondo = fondo.crop(((fondo.width - W) // 2, 0, (fondo.width - W) // 2 + W, H)).filter(ImageFilter.GaussianBlur(30))
    fondo = Image.blend(fondo, Image.new("RGB", (W, H), (0, 0, 0)), 0.5)
    y = max(TOP - 60, H - 380 - fg.height)              # sotto restano ~380 px per lo sticker link
    fondo.paste(fg, (0, y))
    if elementi is not None:
        elementi.append({"tipo": "img", "im": fondo.copy(), "box": (0, 0, W, H)})
    return fondo


# ---------------------------------------------------------------- ultima slide "da lancio" (Gabriele 22/12)
# "Questo format mi piace molto a livello grafico, potremmo tenerlo sempre ... fammi le storie bene in automatico
# anche su tutte le altre pagine": in alto titolo e testo, sotto una FASCIA piena del colore d'accento con
# "IL MIO NUOVO LIBRO · IN ARRIVO" / il titolo del manuale, sotto la scena del nostro avatar con il libro in mano
# (copertina vera incollata sul verde) e, prima dell'uscita, un timbro "IN ARRIVO" / "DOMANI" sul libro.
# Le scene vengono da assets/cta_libri/<pagina>/ e, se la pagina non ne ha abbastanza, il bot se le genera dal
# personaggio della pagina (una per volta, salvate in DATA_DIR/cta_libri/<pagina>/).
FH = 200                     # altezza della fascia
SCENE_MINIME = 4             # sotto questo numero il bot ne genera una nuova quando serve

PROMPT_SCENA = (
    "Create a NEW vertical illustration of EXACTLY this character, in exactly the same art style, colors, "
    "lighting and rendering as the reference image. {desc}"
    "WIDE HORIZONTAL composition: the character is centered and seen from the head down to the waist, the WHOLE head visible "
    "with some empty space above it, facing the viewer. He or she holds ONE closed hardcover book perfectly "
    "upright and flat-on to the viewer at chest height, one hand at the bottom edge. The book is NOT tilted, has "
    "no perspective: a straight vertical rectangle about one third of the image height, clearly visible. Its FRONT COVER is a "
    "perfectly flat, solid, pure bright green (#00FF00) rectangle, evenly lit, no texture, no fingers over it. "
    "Background: dark and moody in the same palette as the reference, calm in the top quarter. "
    "IMPORTANT: absolutely NO text, letters, numbers or logos anywhere in the image (except any mark that is "
    "part of the character itself). Vary the setting and the pose from other images of this character.")


def _dir_scene_generate(slug: str) -> Path:
    from . import pagine
    return pagine._base_data() / "cta_libri" / slug


def scene_libro(slug: str, n_libri: int = 1) -> list[Path]:
    """Le immagini dell'avatar con n libri verdi in mano: quelle fatte da Gabriele più quelle generate dal bot."""
    fs = []
    for d in (config.ROOT / "assets" / "cta_libri" / slug, _dir_scene_generate(slug)):
        if d.exists():
            fs += sorted(d.glob(f"libro{n_libri}_*.png")) + sorted(d.glob(f"libro{n_libri}_*.jpg"))
    return fs


def genera_scena(slug: str) -> Path | None:
    """Una scena nuova dell'avatar della pagina con il libro verde (OpenAI/Gemini, dal personaggio della pagina).
    Si tiene solo se il verde del libro si trova bene; None se la pagina non ha un personaggio o non riesce."""
    from . import cta_illustrata as ci, images, writer
    brand = writer.load_brand()
    rel = str(brand.get("personaggio") or "").strip()
    p = config.ROOT / rel if rel else None
    if not p or not p.exists():
        return None
    ref = Image.open(p).convert("RGB")
    tela = Image.new("RGB", (1536, 1024), ref.resize((1, 1)).getpixel((0, 0)))     # orizzontale: testa e libro
    r = ref.copy()                                                                  # entrano sotto la fascia
    r.thumbnail((1536, 1024), Image.LANCZOS)
    tela.paste(r, ((1536 - r.width) // 2, (1024 - r.height) // 2))
    desc = str(brand.get("personaggio_descrizione") or "").strip()
    prompt = PROMPT_SCENA.format(desc=f"The character: {desc}. " if desc else "")
    try:
        img = images._gemini_edit(tela, prompt)
    except Exception:
        log.exception("Scena col libro non generata")
        return None
    if img is None:
        return None
    quads, _ = ci._green_quads(img, 1)
    if len(quads) != 1:
        log.warning("Scena col libro scartata: il libro verde non si trova")
        return None
    q = quads[0]
    w = float(np.linalg.norm(q[1] - q[0]))
    h = float(np.linalg.norm(q[3] - q[0]))
    if not (0.45 < w / max(h, 1) < 1.0) or h < img.height * 0.12 or q[:, 1].max() > img.height * 0.85:
        log.warning("Scena col libro scartata: il libro non è dritto o è troppo piccolo")
        return None
    d = _dir_scene_generate(slug)
    d.mkdir(parents=True, exist_ok=True)
    n = len(list(d.glob("libro1_*.png"))) + 1
    out = d / f"libro1_g{n:02d}.png"
    img.save(out)
    log.info("Scena col libro generata per %s: %s", slug, out.name)
    return out


def _scegli_scena(slug: str, n_libri: int) -> Path | None:
    from . import cta_illustrata as ci
    fs = scene_libro(slug, n_libri)
    if n_libri == 1 and len(fs) < SCENE_MINIME:
        nuova = genera_scena(slug)
        if nuova:
            return nuova                   # la nuova si usa subito
    if not fs:
        return None
    return fs[ci._turno(f"storia_finale_{n_libri}", len(fs))]


def _timbro(img: Image.Image, box, testo: str, pal: dict) -> None:
    x0, y0, x1, y1 = box
    w = x1 - x0
    f = _font_titolo(max(28, int(w * 0.30)))
    tw = ImageDraw.Draw(img).textlength(testo, font=f)
    bw, bh = int(max(w * 1.25, tw + 60)), int(w * 0.42)
    st = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    d = ImageDraw.Draw(st)
    d.rectangle((0, 0, bw, bh), fill=tuple(pal["accento"]) + (255,))
    d.rectangle((6, 6, bw - 7, bh - 7), outline=(255, 255, 255, 255), width=3)
    d.text((bw / 2, bh / 2), testo, font=f, fill=(255, 255, 255, 255), anchor="mm")
    st = st.rotate(14, expand=True, resample=Image.BICUBIC)
    cx, cy = (x0 + x1) / 2, y0 + (y1 - y0) * 0.62
    img.paste(st, (int(cx - st.width / 2), int(cy - st.height / 2)), st)


def _fascia(img: Image.Image, pal: dict, etichetta: str, titolo: str, y: int, elementi: list | None) -> None:
    """La fascia col nome del libro, diversa per pagina (STILI[...]["fascia"], Gabriele 22/12):
    piena (AttraiSeduci), linee (Reset), cornice (Potere Sociale), pillola (Il Pensatore), tonda (Amore Infedele),
    barra (Ascesa Mentale)."""
    stl = stile()
    tipo = stl.get("fascia", "piena")
    d = ImageDraw.Draw(img)
    acc, bg = tuple(pal["accento"]), tuple(pal["bg"])
    r, g, b = acc
    chiaro = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 > 0.62
    rett = []                                   # (box, colore, contorno, raggio) anche per il file Canva
    pieno = tipo in ("piena", "pillola", "tonda")
    if tipo == "piena":
        rett.append(((0, y, W, y + FH), acc, 0, 0))
    elif tipo == "linee":
        rett += [((60, y + 6, W - 60, y + 12), acc, 0, 0), ((60, y + FH - 12, W - 60, y + FH - 6), acc, 0, 0)]
    elif tipo == "cornice":
        rett.append(((40, y, W - 40, y + FH), acc, 5, 0))
    elif tipo == "pillola":
        rett.append(((50, y, W - 50, y + FH), acc, 0, FH // 2))
    elif tipo == "tonda":
        rett.append(((30, y, W - 30, y + FH), acc, 0, 36))
    elif tipo == "barra":
        mix = tuple(int(bg[k] * 0.8 + acc[k] * 0.2) for k in range(3))
        rett += [((0, y, W, y + FH), mix, 0, 0), ((0, y, 26, y + FH), acc, 0, 0)]
    for (x0, y0, x1, y1), col, cont, rag in rett:
        if cont:
            d.rectangle((x0, y0, x1, y1), outline=col, width=cont)
        elif rag:
            d.rounded_rectangle((x0, y0, x1, y1), radius=rag, fill=col)
        else:
            d.rectangle((x0, y0, x1, y1), fill=col)
    if pieno:
        col1, col2 = bg, (bg if chiaro else (255, 255, 255))
    else:
        col1, col2 = acc, tuple(pal["titolo"])
    larg = W - (200 if tipo == "pillola" else 120)
    s1 = 48
    while s1 > 30 and d.textlength(etichetta, font=_font_titolo(s1)) > larg:
        s1 -= 2
    s2 = 92
    while s2 > 44 and d.textlength(titolo, font=_font_titolo(s2)) > larg:
        s2 -= 4
    d.text((W / 2, y + 44), etichetta, font=_font_titolo(s1), fill=col1, anchor="mm")
    d.text((W / 2, y + 128), titolo, font=_font_titolo(s2), fill=col2, anchor="mm")
    if elementi is not None:
        for box, col, cont, rag in rett:
            elementi.append({"tipo": "rett", "box": box, "colore": col, "contorno": cont, "raggio": rag})
        nome = stl["titolo"][2]
        elementi.append({"tipo": "testo", "y": y + 44 - int(s1 * 0.62), "righe": [[(w, False) for w in etichetta.split()]],
                         "font": nome, "size": s1, "passo": int(s1 * 1.25), "colori": {False: col1, True: col1},
                         "bold": False, "centro": True})
        elementi.append({"tipo": "testo", "y": y + 128 - int(s2 * 0.62), "righe": [[(w, False) for w in titolo.split()]],
                         "font": nome, "size": s2, "passo": int(s2 * 1.2), "colori": {False: col2, True: col2},
                         "bold": False, "centro": True})


def _solo_copertine(covers: list[Path], pal: dict) -> tuple[Image.Image, tuple]:
    """Senza scene (pagina senza personaggio): le copertine affiancate con l'ombra, su fondo pieno."""
    from PIL import ImageFilter
    h = 760
    cvs = []
    for c in covers:
        im = Image.open(c).convert("RGB")
        cvs.append(im.resize((int(im.width * h / im.height), h), Image.LANCZOS))
    gap = 50
    tot = sum(c.width for c in cvs) + gap * (len(cvs) - 1)
    if tot > W - 120:
        k = (W - 120) / tot
        cvs = [c.resize((int(c.width * k), int(c.height * k)), Image.LANCZOS) for c in cvs]
        tot = W - 120
    hh = cvs[0].height
    sc = Image.new("RGB", (W, hh + 120), pal["bg"])
    ombra = Image.new("L", sc.size, 0)
    x = (W - tot) // 2
    pos = []
    for c in cvs:
        ImageDraw.Draw(ombra).rectangle((x + 14, 60 + 22, x + c.width + 14, 60 + c.height + 22), fill=160)
        pos.append(x)
        x += c.width + gap
    sc.paste((0, 0, 0), (0, 0), ombra.filter(ImageFilter.GaussianBlur(22)))
    for c, x in zip(cvs, pos):
        sc.paste(c, (x, 60))
    return sc, (pos[0], 60, pos[-1] + cvs[-1].width, 60 + hh)


def storia_finale(blocchi: list[str], slug: str, mid: str, pal: dict, layout: str, etichetta: str,
                  titolo_libro: str, timbro: str | None = None,
                  elementi: list | None = None) -> Image.Image | None:
    """L'ultima slide come nelle storie di lancio approvate da Gabriele (22/12)."""
    from PIL import ImageChops
    from . import cta_illustrata as ci
    covers = [ci._copertina(c) for c in ci.BOOKS.get(mid, [mid])]
    covers = [c for c in covers if c and Path(c).exists()]
    if not covers:
        return None
    # dove finisce il testo (titolo e corpo nella parte alta)
    prova: list = []
    disegna(blocchi, slug, pal, layout=layout, base=Image.new("RGB", (W, H), pal["bg"]),
            limite_base=int(H * 0.52), elementi=prova, top_testo=280)
    fine = max((e["y"] + len(e["righe"]) * e["passo"] for e in prova if e["tipo"] == "testo"), default=600)
    yb = fine + 30
    top_need = yb + FH + 10
    bot = H - 250                                  # sotto resta lo spazio per lo sticker link
    scena = _scegli_scena(slug, len(covers))
    base = Image.new("RGB", (W, H), pal["bg"])
    if scena is not None:
        sc = Image.open(scena).convert("RGB")
        quads, _ = ci._green_quads(sc, len(covers))
        if len(quads) != len(covers):
            scena = None
        else:
            sc = ci._incolla_chroma(sc, quads, covers)
            s = W / sc.width
            sc = sc.resize((W, int(sc.height * s)), Image.LANCZOS)
            xs = [p[0] * s for q in quads for p in q]
            ys = [p[1] * s for q in quads for p in q]
            bbox = (min(xs), min(ys), max(xs), max(ys))
    if scena is None:
        sc, bbox = _solo_copertine(covers, pal)
    rb, rt = bbox[3] / sc.height, (0.24 if scena is not None else 0.0)
    if scena is not None and sc.width / sc.height >= 1.2:
        # scena orizzontale (quelle generate): larga quanto la storia e oltre, fino in fondo; il bordo alto
        # sparisce sotto la fascia (Gabriele 22/12: si vedono testa e libro, come nella versione Reset)
        ws = int(W * 1.2)
        hs = int(sc.height * ws / sc.width)
        y_top = top_need - 60
        if y_top + bbox[3] * ws / sc.width > H - 40:          # il libro deve restare nella storia
            y_top = int(H - 40 - bbox[3] * ws / sc.width)
        rt = max(0.0, (top_need - y_top) / hs)
    else:
        hs = max(200, min(sc.height, int(max(1, bot - top_need) / max(rb - rt, 0.2))))
        ws = max(1, int(sc.width * hs / sc.height))
    # 02/01 (Gabriele: "guarda come è uscita male", testo sopra lo scheletro e il libro): la scena non può salire
    # sotto il testo. Il taglio alto della scena parte dopo la fine del testo; se così il libro esce dal fondo,
    # la scena si rimpicciolisce invece di finire sotto le scritte.
    limite = max(top_need, fine + 40)
    bb0 = bbox
    for _ in range(12):
        y0_try = max(top_need - int(rt * hs), limite - int(rt * hs))
        if y0_try + bb0[3] * hs / sc.height <= H - 40 or hs < 300:
            break
        hs, ws = int(hs * 0.92), int(ws * 0.92)
    hs, ws = max(1, hs), max(1, ws)
    scs = sc.resize((ws, hs), Image.LANCZOS)
    f = hs / sc.height
    bbox = tuple(v * f for v in bbox)
    x0 = (W - ws) // 2
    y0 = max(top_need - int(rt * hs), limite - int(rt * hs))
    m = Image.new("L", (ws, hs), 255)
    dm = ImageDraw.Draw(m)
    fx = 90 if ws < W else 0
    if ws > W:                                             # più larga della storia: si taglia ai lati
        x0 = (W - ws) // 2
    for q in range(fx):
        dm.line([(q, 0), (q, hs)], fill=int(255 * q / fx))
        dm.line([(ws - 1 - q, 0), (ws - 1 - q, hs)], fill=int(255 * q / fx))
    # sopra la fine del testo la scena è invisibile; poi compare sfumando in 120 px
    tm = Image.new("L", (ws, hs), 255)
    dt = ImageDraw.Draw(tm)
    nasc = max(0, fine + 20 - y0)
    for q in range(min(hs, nasc + 120)):
        a = 0 if q < nasc else int(255 * (q - nasc) / 120)
        dt.line([(0, q), (ws, q)], fill=a)
    base.paste(scs, (x0, y0), ImageChops.multiply(m, tm))
    if timbro:
        _timbro(base, (bbox[0] + x0, bbox[1] + y0, bbox[2] + x0, bbox[3] + y0), timbro, pal)
    el: list = []
    img = disegna(blocchi, slug, pal, layout=layout, base=base, limite_base=int(H * 0.52), elementi=el,
                  top_testo=280)
    _fascia(img, pal, etichetta, titolo_libro.upper(), yb, el)
    if elementi is not None:
        elementi.append({"tipo": "img", "im": base.copy(), "box": (0, 0, W, H)})
        elementi.extend(el)
    return img
