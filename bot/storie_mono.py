"""Formato storie "monocolore" (Gabriele 17/12, sul modello delle storie di @convincimii): sfondo a tinta unita,
titolo grande e stretto in maiuscolo in due colori, sotto 1-2 frasi in serif (Lora) con le parole chiave colorate,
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


def _font_titolo(size: int):
    return ImageFont.truetype(str(config.ROOT / "assets" / "titolo_anton.ttf"), size)


def _font_testo(size: int, bold: bool = False):
    # Gabriele 22/12: il Playfair era troppo fine; Lora resta elegante ma si legge meglio
    f = ImageFont.truetype(str(config.ROOT / "assets" / "fonts" / "Lora.ttf"), size)
    try:
        f.set_variation_by_axes([700 if bold else 470])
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
            sticker: bool = False, layout: str = "sinistra", immagine: Path | None = None,
            elementi: list | None = None, base: Image.Image | None = None, limite_base: int = 0,
            box_sotto: bool = False) -> Image.Image:
    """layout: sinistra (come @convincimii), centro (righe centrate, avatar in basso al centro),
    fascia (titolo dentro una fascia piena del colore d'accento). immagine: copertina del libro al posto
    dell'avatar (in basso al centro, con ombra)."""
    img = base.copy() if base is not None else Image.new("RGB", (W, H), pal["bg"])
    d = ImageDraw.Draw(img)
    larg = W - 2 * M
    titolo, corpo = _titolo_e_corpo(blocchi)
    top = int(H * 0.36) if (sticker and not box_sotto) else TOP   # lo sticker sondaggio sta nella parte alta
    # Gabriele 17/12: il BOX DOMANDE di Instagram va SOTTO il testo: si lascia libero uno spazio della sua misura
    # (circa 1080x520 px, sticker grande e leggibile) tra il testo e l'avatar
    riserva = 560 if box_sotto else 0
    fs = 62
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
        alt = len(rt) * lh + (int(fs * 1.3) if rt and rc else 0) + alt_corpo
        spazio_av = H - (top + alt) - 40 - riserva
        limite = limite_base or ((BOTTOM_TESTO if not avatar else H - int(H * 0.26)) - riserva)
        serve_img = H * (0.30 if immagine else 0.16 if box_sotto else 0.28)
        if (top + alt <= limite and (not (avatar or immagine) or spazio_av >= serve_img)) or size <= 96:
            break
        if fs > 52:            # prima si stringe il testo sotto: il titolo deve restare grande
            fs -= 4
        else:
            size -= 8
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
        elementi.append({"tipo": "testo", "y": y, "righe": rt, "font": "Anton", "size": size, "passo": lh,
                         "colori": col_t, "bold": False, "centro": layout == "centro"})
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
        y += int(fs * 1.3) + (int(size * 0.35) if layout == "fascia" else 0)
    for b in rc:
        if elementi is not None:
            elementi.append({"tipo": "testo", "y": y, "righe": b, "font": "Lora", "size": fs,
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
                r = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(int(x0 * PX)), Emu(int(y0 * PX)),
                                       Emu(int((x1 - x0) * PX)), Emu(int((y1 - y0) * PX)))
                r.fill.solid(); r.fill.fore_color.rgb = RGBColor(*e["colore"]); r.line.fill.background()
            elif e["tipo"] == "img":
                buf = io.BytesIO(); e["im"].save(buf, "PNG"); buf.seek(0)
                x, y, w, h = e["box"]
                s.shapes.add_picture(buf, Emu(int(x * PX)), Emu(int(y * PX)), Emu(int(w * PX)), Emu(int(h * PX)))
            else:
                n = len(e["righe"])
                alto = e["passo"] * n + e["size"] * 0.4
                box = s.shapes.add_textbox(Emu(int((M - 4) * PX)), Emu(int(e["y"] * PX)),
                                           Emu(int((W - 2 * M + 30) * PX)), Emu(int(alto * PX)))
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
