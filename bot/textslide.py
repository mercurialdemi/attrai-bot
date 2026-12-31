"""Slide di solo testo su sfondo uniforme: il testo italiano lo scrive il codice, non Gemini.

Per questo tipo di slide (frasi su sfondo scuro o chiaro, stile tweet) l'IA che genera immagini
sbaglia spesso le lettere. Qui invece:
1. si riconosce lo sfondo (colore dei bordi) e si verifica che la slide sia quasi tutta sfondo;
2. si trovano i pixel del testo (e di eventuali watermark/avatar) e si cancellano col colore dello sfondo;
3. si misurano posizione, allineamento, dimensione, colore e peso del testo originale;
4. si scrive il testo italiano nello stesso punto e nello stesso stile, con ortografia perfetta.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import logging

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config

log = logging.getLogger(__name__)

FONTS = {
    "regular": config.ROOT / "assets" / "testo_regular.otf",
    "semibold": config.ROOT / "assets" / "testo_semibold.otf",
    "bold": config.ROOT / "assets" / "testo_bold.otf",
    "titolo": config.ROOT / "assets" / "titolo_anton.ttf",          # titoli stretti e pesanti (stile Anton/Bebas)
    "stretto": config.ROOT / "assets" / "titolo_oswald_bold.ttf",   # stretto ma meno pesante (stile Oswald)
    "fumetto": config.ROOT / "assets" / "fumetto_chewy.ttf",        # lettering a mano dei fumetti
    "elegante": config.ROOT / "assets" / "serif_dm.ttf",            # titoli eleganti e autorevoli (post creati)
    # testo con lettere strette e ravvicinate (stile Helvetica Neue / SF compatto)
    "regular_tight": config.ROOT / "assets" / "stretto_testo_regular.ttf",
    "semibold_tight": config.ROOT / "assets" / "stretto_testo_semibold.ttf",
    "bold_tight": config.ROOT / "assets" / "stretto_testo_bold.ttf",
}
for _fam in ("montserrat", "poppins", "arimo"):
    for _w in ("regular", "semibold", "bold"):
        FONTS[f"{_w}_{_fam}"] = config.ROOT / "assets" / f"{_fam}_{_w}.ttf"
SAFE_X = 0.065   # margine laterale minimo: dentro la zona che Instagram mostra sempre (anche nella griglia 3:4)
SAFE_Y = 0.05    # margine minimo sopra e sotto
# Gabriele 01/12: "c'è una dimensione sotto la quale non possiamo andare col font", qualunque sia il post
# originale. 4,2% della larghezza = 45 px su 1080: mai meno, per nessun testo delle slide.
MIN_CORPO = 0.042
for _fam, _file in (("gaegu", "mano_gaegu.ttf"), ("schoolbell", "mano_schoolbell.ttf"), ("architects", "mano_architects.ttf")):
    for _w in ("regular", "semibold", "bold"):                 # scrittura a mano: un solo spessore
        FONTS[f"{_w}_{_fam}"] = config.ROOT / "assets" / _file
FAMILIES = ["", "_tight", "_montserrat", "_poppins", "_arimo", "_gaegu", "_schoolbell", "_architects"]   # Inter, Inter Tight, Montserrat, Poppins, Arimo (tipo Helvetica/Arial)
# Gabriele 23/12: "aggiungiamo più caratteri". 85 famiglie Google Fonts (licenza OFL/Apache) in
# assets/fonts/famiglie: <famiglia>_regular/semibold/bold.ttf + catalogo.json (nome per Canva, pesi veri).
# Il riconoscimento a pixel (_identify_font) le prova tutte e tiene quella che combacia di più.
CATALOGO_FONT: dict = {}
try:
    import json as _json
    _dir_fam = config.ROOT / "assets" / "fonts" / "famiglie"
    CATALOGO_FONT = _json.loads((_dir_fam / "catalogo.json").read_text(encoding="utf-8"))
    for _slug in CATALOGO_FONT:
        if all((_dir_fam / f"{_slug}_{_w}.ttf").exists() for _w in ("regular", "semibold", "bold")):
            for _w in ("regular", "semibold", "bold"):
                FONTS[f"{_w}_{_slug}"] = _dir_fam / f"{_slug}_{_w}.ttf"
            FAMILIES.append(f"_{_slug}")
except Exception as _e:
    log.warning("Catalogo dei caratteri non caricato: %s", _e)


@dataclass
class Layout:
    bg: tuple
    color: tuple
    weight: str
    align: str            # left | center
    left: int
    top: int
    bottom: int
    width: int            # larghezza massima del blocco di testo
    size: int             # dimensione del carattere stimata
    centered_v: bool
    mask: np.ndarray      # pixel da cancellare (testo + marchi)
    line_ratio: float = 1.32
    blank_ratio: float = 0.8
    right: int = 0        # bordo destro del testo originale (per capire se il blocco era centrato nella slide)
    head_color: tuple | None = None   # colore del primo paragrafo (titoletto) se diverso dal resto
    para_colors: list | None = None   # parti di colore diverso dell'originale [(colore, righe)] (es. grigio poi bianco)
    head_weight: str = ""


import re as _re
_EMOJI = _re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D\u2B00-\u2BFF]")


def no_emoji(text: str) -> str:
    """Le emoji non esistono nei font delle slide (uscirebbe un quadratino): si tolgono."""
    t = _re.sub(r"[ \t]{2,}", " ", _EMOJI.sub("", text or ""))
    return "\n".join(line.strip() for line in t.split("\n")).strip()


# ---------------------------------------------------------------- emoji del post originale (❌ ✅ a inizio riga...)
# 19/11 (post 148): le emoji dell'originale sparivano. I font delle slide non le hanno: si disegnano come immagini
# (assets/emoji/, o il font a colori del sistema se c'è). Quelle che non si sanno disegnare si tolgono come prima.
_EMOJI_SEQ = _re.compile("(?:[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF][\uFE0F]?)"
                         "(?:\u200D[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF][\uFE0F]?)*")
_EMOJI_DIR = config.ROOT / "assets" / "emoji"
_EMOJI_FONT = Path("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf")
_PH0 = 0xE000                     # segnaposto (zona privata Unicode) al posto di ogni emoji durante l'impaginazione
_emoji_cache: dict = {}


def _emoji_png(seq: str):
    key = "-".join("%x" % ord(c) for c in seq if c != "\uFE0F")
    if key in _emoji_cache:
        return _emoji_cache[key]
    im = None
    p = _EMOJI_DIR / f"{key}.png"
    try:
        if p.exists():
            im = Image.open(p).convert("RGBA")
        elif _EMOJI_FONT.exists():
            f = ImageFont.truetype(str(_EMOJI_FONT), 109)
            tmp = Image.new("RGBA", (200, 160), (0, 0, 0, 0))
            ImageDraw.Draw(tmp).text((10, 10), seq, font=f, embedded_color=True)
            bb = tmp.getbbox()
            im = tmp.crop(bb) if bb else None
    except Exception:
        im = None
    _emoji_cache[key] = im
    return im


def rimetti_emoji(originale: str, italiano: str) -> str:
    """Se un paragrafo dell'originale inizia (o finisce) con un'emoji e la traduzione l'ha persa, la rimette
    nello stesso paragrafo italiano. Solo se i paragrafi si corrispondono uno a uno."""
    pi = (italiano or "").split("\n\n")
    n_it = len([x for x in pi if x.strip()])
    po = [x.strip() for x in (originale or "").split("\n\n") if x.strip()]
    if len(po) != n_it:
        # 28/11 (post 197): l'originale letto da Claude separa le righe con ❌ e ✅ con un solo a capo, la
        # traduzione con una riga vuota. Si raggruppano le righe dell'originale: ogni riga che inizia con
        # un'emoji apre un nuovo paragrafo (le righe senza emoji continuano quello prima)
        gruppi: list = []
        for r in (originale or "").split("\n"):
            r = r.strip()
            if not r:
                continue
            if not gruppi or _re.match(_EMOJI_SEQ.pattern, r):
                gruppi.append(r)
            else:
                gruppi[-1] += " " + r
        if len(gruppi) == n_it and any(_re.match(_EMOJI_SEQ.pattern, g) for g in gruppi):
            po = gruppi
    if not po or len(po) != n_it or _EMOJI_SEQ.search(italiano or ""):
        return italiano
    out, k = [], 0
    for par in pi:
        if not par.strip():
            out.append(par)
            continue
        o = po[k]
        k += 1
        m1 = _re.match(r"((?:%s)\s*)+" % _EMOJI_SEQ.pattern, o)
        m2 = _re.search(r"(\s*(?:%s))+$" % _EMOJI_SEQ.pattern, o)
        if m1:
            par = " ".join(_EMOJI_SEQ.findall(m1.group(0))) + " " + par.lstrip()
        if m2 and not (m1 and m2.start() <= m1.end()):
            par = par.rstrip() + " " + " ".join(_EMOJI_SEQ.findall(m2.group(0)))
        out.append(par)
    return "\n\n".join(out)


def _segnaposto_emoji(text: str):
    """Sostituisce le emoji disegnabili con un segnaposto; le altre si tolgono. Ritorna (testo, {segnaposto: seq})."""
    mappa: dict = {}
    def sub(m):
        seq = m.group(0)
        if _emoji_png(seq) is None:
            return ""
        ph = next((k for k, v in mappa.items() if v == seq), None)
        if ph is None:
            ph = chr(_PH0 + len(mappa))
            mappa[ph] = seq
        return ph
    # 31/12: le frecce (→ ⇒ ⟶) non esistono nei font delle slide e uscivano come quadratini: diventano un trattino
    t = _re.sub(r"\s*[\u2190-\u21FF\u27F0-\u27FF\u2900-\u297F]\s*", " – ", text or "")
    t = _EMOJI_SEQ.sub(sub, t)
    t = no_emoji(t)              # resti (selettori di variante ecc.) e spazi doppi
    # qualsiasi altro simbolo che i font non hanno (sopra le frecce, tranne i segnaposto delle emoji) si toglie
    t = "".join(c for c in t if ord(c) < 0x2190 or c in mappa)
    t = _re.sub(r"[ \t]{2,}", " ", t)
    return t, mappa


class _DrawEmoji:
    """Come ImageDraw ma misura ogni segnaposto come un'emoji larga circa una lettera e mezza."""
    def __init__(self, draw, mappa):
        self.d, self.m = draw, mappa

    def textlength(self, s, font=None):
        n = sum(s.count(ph) for ph in self.m)
        for ph in self.m:
            s = s.replace(ph, "")
        return self.d.textlength(s, font=font) + n * _emoji_adv(font)


def _emoji_adv(font) -> float:
    return round(getattr(font, "size", 40) * 1.18)


def _scrivi_riga(img: Image.Image, draw, xy, ln: str, font, col, mappa: dict) -> None:
    """Scrive una riga; i segnaposto diventano le immagini delle emoji, alte quanto le maiuscole un po' abbondanti."""
    if not mappa or not any(ph in ln for ph in mappa):
        draw.text(xy, ln, font=font, fill=col)
        return
    x, y = xy
    size = getattr(font, "size", 40)
    try:
        _, hy0, _, hy1 = font.getbbox("H")
    except Exception:
        hy0, hy1 = size * 0.2, size * 0.93
    cy = y + (hy0 + hy1) / 2
    lato = int(round(size * 1.05))
    pezzo = ""
    for ch in ln + "\0":
        if ch in mappa or ch == "\0":
            if pezzo:
                draw.text((x, y), pezzo, font=font, fill=col)
                x += draw.textlength(pezzo, font=font)
                pezzo = ""
            if ch in mappa:
                em = _emoji_png(mappa[ch])
                sc = lato / max(em.size)
                e2 = em.resize((max(1, int(em.width * sc)), max(1, int(em.height * sc))), Image.LANCZOS)
                adv = _emoji_adv(font)
                img.paste(e2, (int(x + (adv - lato) / 2 + (lato - e2.width) / 2), int(cy - e2.height / 2)), e2)
                x += adv
        else:
            pezzo += ch


def testo_canva(ln: str, mappa: dict) -> str:
    for ph, seq in (mappa or {}).items():
        ln = ln.replace(ph, seq)
    return ln


def _font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    p = FONTS.get(weight) or FONTS["regular"]
    if not p.exists():
        p = FONTS["bold"] if weight in ("titolo", "stretto") else FONTS["regular"]
    if p.exists():
        return ImageFont.truetype(str(p), size)
    return ImageFont.truetype(str(config.FONT_PATH), size) if config.FONT_PATH.exists() else ImageFont.load_default(size=size)


def _runs(flags: np.ndarray, min_gap: int = 1) -> list[tuple[int, int]]:
    out, start, gap = [], None, 0
    for i, f in enumerate(flags):
        if f:
            if start is None:
                start = i
            gap = 0
            end = i
        elif start is not None:
            gap += 1
            if gap > min_gap:
                out.append((start, end))
                start, gap = None, 0
    if start is not None:
        out.append((start, end))
    return out


def _cut_run(seg: np.ndarray, thr: float):
    """Tagli dentro un blocco di righe che si toccano (posizioni relative) e altezze delle fasce piene."""
    strong = seg >= thr * float(np.percentile(seg, 90))
    bands = [b for b in _runs(strong, min_gap=1) if b[1] - b[0] + 1 >= 4]
    if len(bands) < 2:
        return [], []
    hmax = max(b[1] - b[0] + 1 for b in bands)
    bands = [b for b in bands if b[1] - b[0] + 1 >= 0.5 * hmax]
    cuts = [e + int(np.argmin(seg[e:s + 1])) for (_, e), (s, _) in zip(bands, bands[1:]) if s - e >= 3]
    return cuts, ([b[1] - b[0] + 1 for b in bands] if cuts else [])


def _pieces(y0: int, y1: int, cuts: list) -> list[tuple[int, int]]:
    out, start = [], y0
    for c in cuts:
        out.append((start, y0 + c - 1))
        start = y0 + c + 1
    out.append((start, y1))
    return out


def _split_touching(raw: list[tuple[int, int]], prof: np.ndarray, bande: list | None = None) -> list[tuple[int, int]]:
    """Interlinea serratissima: le gambe di g/p/y di una riga toccano le aste della riga sotto e tutto il
    paragrafo sembra una riga sola, alta quanto tre o quattro righe (il testo italiano usciva enorme: post 100
    e 102, segnalati da Gabriele il 10/11). Dentro ogni blocco si cercano le fasce "piene" (il corpo delle
    lettere minuscole); tra due fasce piene c'è una valle quasi vuota: lì si taglia.
    In `bande` (se data) si aggiungono le altezze delle fasce piene dei blocchi tagliati: servono a misurare il corpo."""
    found: list = []
    out = []
    for y0, y1 in raw:
        seg = prof[y0:y1 + 1].astype(float)
        cuts, bh = _cut_run(seg, 0.35) if len(seg) >= 12 else ([], [])
        found += bh
        out += _pieces(y0, y1, cuts)
    if found:
        # seconda passata: un pezzo ancora alto quasi due righe si riprova con un'altra soglia (più alta: valle
        # piena di aste e gambe; più bassa: l'ultima riga del paragrafo è corta, es. "the next.").
        # Solo se altrove nella slide si sono già viste righe che si toccano.
        riga = float(np.median(found)) / 0.546
        again = []
        for y0, y1 in out:
            if y1 - y0 + 1 > 1.7 * riga:
                seg = prof[y0:y1 + 1].astype(float)
                for thr in (0.5, 0.25, 0.15):
                    c2, _ = _cut_run(seg, thr)
                    pezzi = np.diff([0] + c2 + [len(seg)])
                    if c2 and all(0.6 * riga <= h <= 1.6 * riga for h in pezzi):
                        again += _pieces(y0, y1, c2)
                        break
                else:
                    again.append((y0, y1))
            else:
                again.append((y0, y1))
        out = again
    if bande is not None:
        bande += found
    return out


def _size_from_text(text_lines, original_text: str, weight: str) -> int | None:
    """Corpo del carattere ricavato confrontando la larghezza delle righe misurate con il testo letto da Claude."""
    orig = [ln.strip() for ln in (original_text or "").split("\n") if ln.strip()]
    if not orig or len(orig) != len(text_lines):
        return None
    probe = _font(weight, 100)
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    est = []
    for ln, (y0, y1, x0, x1) in zip(orig, text_lines):
        w100 = d.textlength(ln, font=probe)
        if w100 > 50 and len(ln) >= 4:
            est.append(100 * (x1 - x0 + 1) / w100)
    return int(np.median(est)) if est else None


def _identify_font(ink: np.ndarray, text_lines: list, orig_lines: list[str]):
    """Restituisce (nome font, dimensione) del font disponibile più simile all'originale, o None."""
    if not orig_lines or len(orig_lines) != len(text_lines):
        return None
    pairs = sorted([(t, l) for t, l in zip(orig_lines, text_lines) if len(t) >= 6],
                   key=lambda p: -(p[1][3] - p[1][2]))[:3]
    if not pairs:
        return None
    crops = []
    for t, (y0, y1, x0, x1) in pairs:
        c = ink[y0:y1 + 1, x0:x1 + 1]
        ys, xs = np.where(c)
        if len(xs) < 30:
            continue
        crops.append((t, c[ys.min():ys.max() + 1, xs.min():xs.max() + 1], x1 - x0 + 1))
    if not crops:
        return None
    cand = []
    provati = set()
    for fam in FAMILIES:
        for w in ("regular", "semibold", "bold"):
            name = w + fam
            if FONTS.get(name) in provati:         # famiglie con un solo spessore: un file, una prova
                continue
            provati.add(FONTS.get(name))
            f = _font(name, 100)
            scores, sizes = [], []
            for t, crop, width in crops:
                bb = f.getbbox(t)
                tw, th = bb[2] - bb[0], bb[3] - bb[1]
                if tw <= 0 or th <= 0:
                    continue
                im = Image.new("L", (tw + 4, th + 4), 0)
                ImageDraw.Draw(im).text((2 - bb[0], 2 - bb[1]), t, font=f, fill=255)
                ch, cw = crop.shape
                r = np.asarray(im.resize((cw, ch))) > 110
                # tratti sottili (scrittura a mano): si confrontano le forme un po' "ingrossate",
                # altrimenti basta un pixel di spostamento per non sovrapporsi
                import cv2
                prop = min(th / tw, ch / cw) / max(th / tw, ch / cw)   # a parità di larghezza l'altezza deve tornare
                raw = (r & crop).sum() / max(1, (r | crop).sum()) * prop
                k = max(1, int(ch * 0.06))
                ker = np.ones((k, k), np.uint8)
                rd = cv2.dilate(r.astype(np.uint8), ker) > 0
                cd = cv2.dilate(crop.astype(np.uint8), ker) > 0
                thick = (rd & cd).sum() / max(1, (rd | cd).sum()) * prop
                scores.append((raw, thick))
                # dimensione: media tra quella che dà la stessa larghezza e quella che dà la stessa altezza
                sizes.append(50 * width / tw + 50 * ch / th)
            if scores:
                cand.append((name, int(np.median(sizes)), float(np.mean([a_ for a_, _ in scores])),
                             float(np.mean([b_ for _, b_ in scores]))))
    if not cand:
        return None
    # prima il confronto preciso; se nessun font somiglia abbastanza (tratti sottili, scrittura a mano)
    # si confrontano le forme ingrossate
    top = max(cand, key=lambda c_: c_[2])
    if top[2] > 0.25:
        return top[0], top[1]
    HAND = ("_gaegu", "_schoolbell", "_architects")
    hand = [c_ for c_ in cand if c_[0].endswith(HAND)]
    if not hand:
        return None
    top = max(hand, key=lambda c_: c_[3])                                   # solo i font scritti a mano
    base = max((c_[3] for c_ in cand if not c_[0].endswith(HAND)), default=0)
    # si cambia font solo se è chiaramente più simile di Inter (altrimenti resta il riconoscimento normale)
    return (top[0], top[1]) if top[3] > 0.25 and top[3] > base else None


def analyze(img: Image.Image, original_text: str = "", has_mark: bool = False,
            escludi: list | None = None) -> Layout | None:
    """Restituisce il layout se la slide è testo su sfondo uniforme, altrimenti None.
    `escludi`: riquadri dei marchi dell'altra pagina (avatar, nome, @handle): si cancellano ma non si misurano
    come testo (Gabriele, 6/11: il pezzo d'oro dell'avatar di @dominatemanhood_ era diventato il colore del titolo)."""
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    H, W, _ = a.shape
    b = max(4, int(min(H, W) * 0.02))
    border = np.concatenate([a[:b].reshape(-1, 3), a[-b:].reshape(-1, 3),
                             a[:, :b].reshape(-1, 3), a[:, -b:].reshape(-1, 3)])
    bg = np.median(border, axis=0)
    dist = np.abs(a - bg).max(axis=2)
    if (dist < 30).mean() < 0.78:          # troppa grafica: non è una slide di solo testo
        return None
    if np.percentile(np.abs(border - bg).max(axis=1), 90) > 25:   # bordi non uniformi (gradiente o foto)
        return None

    ink = dist > 70
    if escludi:
        ink = ink.copy()
        for (x0, y0, x1, y1) in escludi:
            px, py = int(W * 0.015), int(H * 0.015)
            ya, yb = max(0, y0 - py), min(H, y1 + py)
            cols = ink[ya:yb].any(axis=0)
            gap = int(W * 0.06)
            xa, xb = max(0, x0 - px), min(W, x1 + px)
            while xb < W and cols[xb:min(W, xb + gap)].any():
                xb = xb + int(np.where(cols[xb:min(W, xb + gap)])[0].max()) + 1
            while xa > 0 and cols[max(0, xa - gap):xa].any():
                xa = max(0, xa - gap) + int(np.where(cols[max(0, xa - gap):xa])[0].min())
            ink[ya:yb, xa:xb] = False
    if ink.sum() < 50:
        return None
    lines = []
    prof = ink.sum(axis=1)
    bande: list = []
    raw = _split_touching(_runs(prof >= 2, min_gap=1), prof, bande)
    # quante righe di testo ha l'originale (dalla trascrizione di Claude, che mantiene gli a capo)
    n_orig = len([ln for ln in (original_text or "").split("\n") if ln.strip()])
    text_runs = [r for r in raw if r[0] < H * 0.9 and r[1] - r[0] >= 6]
    unit = None
    if n_orig > len(text_runs) >= 1:
        # interlinea serrata: più righe si toccano e sembrano un blocco unico. Si divide ogni blocco
        # in parti uguali, tante quante le righe che contiene
        unit = sum(r[1] - r[0] + 1 for r in text_runs) / n_orig
    for y0, y1 in raw:
        parts = [(y0, y1)]
        if unit and y0 < H * 0.9:
            k = int(round((y1 - y0 + 1) / unit))
            if k >= 2:
                step = (y1 - y0 + 1) / k
                parts = [(int(y0 + q * step), int(y0 + (q + 1) * step) - 1) for q in range(k)]
        for p0, p1 in parts:
            cols = np.where(ink[p0:p1 + 1].any(axis=0))[0]
            if len(cols):
                lines.append((p0, p1, int(cols.min()), int(cols.max())))
    if not lines:
        return None
    if has_mark:
        # pezzi stretti attaccati sotto un elemento più largo (es. la parte bassa dell'avatar, sotto il nome
        # della pagina): non sono righe di testo
        tenute = []
        for l in lines:
            # (anche un po' staccati, se l'elemento sopra è molto più alto di una riga: con una compressione
            # JPEG diversa il fondo dell'avatar di @dominatemanhood_ si staccava di 13 px e diventava "testo")
            sopra = [q for q in tenute if q[2] <= l[2] and l[3] <= q[3]
                     and (0 <= l[0] - q[1] <= 12
                          or (0 <= l[0] - q[1] <= H * 0.03 and (q[1] - q[0]) > 1.6 * (l[1] - l[0])))]
            if sopra and (l[3] - l[2]) < W * 0.08:
                continue
            tenute.append(l)
        lines = tenute
    heights = np.array([l[1] - l[0] + 1 for l in lines])
    med_h = float(np.median(heights))
    # un blocco molto più alto di una riga di testo, fuori dalle fasce alta e bassa dei marchi, è un'illustrazione:
    # quella slide la lascia a Gemini per non cancellarla
    header_rows = []
    for (y0, y1, x0, x1), h in zip(lines, heights):
        # (anche un disegno grande che arriva fino al bordo in basso: post 73 del 22/11, ragazzo col corvo
        # su carta grigia, cancellato e restava solo la scritta)
        if h > 2.6 * med_h and y0 > H * 0.22 and (y1 < H * 0.86 or (y0 < H * 0.86 and h > H * 0.2)):
            # con un marchio di un'altra pagina, un elemento piccolo è il suo avatar (stile tweet): si cancella
            if has_mark and h < H * 0.14:
                header_rows.append((y0, y1))
                continue
            return None
    # dove inizia tutto il contenuto (anche avatar e nome di un'altra pagina in alto, stile tweet)
    head_top = min([l[0] for l in lines if l[0] < H * 0.9] or [None]) if has_mark else None
    if header_rows:
        # le righe accanto all'avatar (nome e @handle della pagina) non sono testo da tradurre
        hy0 = min(r[0] for r in header_rows)
        hy1 = max(r[1] for r in header_rows)
        keep = [not (l[1] >= hy0 - 4 and l[0] <= hy1 + 4) for l in lines]
        lines = [l for l, k in zip(lines, keep) if k]
        heights = np.array([l[1] - l[0] + 1 for l in lines])
        if not lines:
            return None
        med_h = float(np.median(heights))
    # righe di testo vere: altezza simile alla mediana, non nella fascia in basso dove stanno i marchi
    text_lines = [l for l, h in zip(lines, heights)
                  if 0.45 * med_h <= h <= 1.9 * med_h and l[0] < H * 0.9]
    if not text_lines:
        return None
    t_heights = [l[1] - l[0] + 1 for l in text_lines]
    lefts = np.array([l[2] for l in text_lines])
    rights = np.array([l[3] for l in text_lines])
    centers = (lefts + rights) / 2
    align = "left" if np.std(lefts) <= max(6, W * 0.012) else ("center" if np.std(centers) <= W * 0.03 else "left")
    left = int(np.min(lefts)) if align == "left" else int(np.min(lefts))
    top, bottom = text_lines[0][0], text_lines[-1][1]
    size = int(np.percentile(t_heights, 75) / 0.93)    # riga con maiuscole e discendenti ≈ 0.93 del corpo

    strong = np.zeros_like(ink)
    for l in text_lines:                    # il colore si misura solo sulle righe di testo (non su avatar e loghi)
        strong[l[0]:l[1] + 1, l[2]:l[3] + 1] = dist[l[0]:l[1] + 1, l[2]:l[3] + 1] > 120
    color = tuple(int(c) for c in np.median(a[strong], axis=0)) if strong.any() else (255, 255, 255)
    if strong.sum() >= 50:
        # solo il "cuore" delle lettere: i bordi sfumati verso lo sfondo, nei caratteri sottili, sono la
        # maggioranza e la mediana usciva più spenta dell'originale (26/11, post 179: "colore troppo chiaro",
        # testo bianco reso grigio-azzurro)
        d_s = dist[strong]
        core = d_s >= np.percentile(d_s, 60)
        if core.sum() >= 20:
            color = tuple(int(c) for c in np.median(a[strong][core], axis=0))
    # peso: spessore medio dei tratti verticali (lunghezza delle corse orizzontali di inchiostro) rispetto al corpo
    runs = []
    for l in text_lines:
        mid = (l[0] + l[1]) // 2
        for y in range(max(l[0], mid - 3), min(l[1], mid + 3) + 1):
            runs += [e - s0 + 1 for s0, e in _runs(ink[y, l[2]:l[3] + 1], min_gap=0)]
    stroke = (np.median(runs) / max(size, 1)) if runs else 0.1
    weight = "bold" if stroke > 0.125 else ("semibold" if stroke > 0.105 else "regular")
    # RICONOSCIMENTO DEL FONT: ogni riga dell'originale (con il suo testo letto da Claude) si confronta con la
    # stessa riga scritta in ogni font e spessore disponibile, portata alla stessa larghezza: vince quello
    # con la forma più simile (sovrapposizione dei pixel). Da lì si ricava anche la dimensione esatta.
    orig_lines = [ln.strip() for ln in (original_text or "").split("\n") if ln.strip()]
    family, found = "", _identify_font(ink, text_lines, orig_lines)
    if found:
        wname, size = found
        stroke_w = weight                              # spessore misurato sui tratti (affidabile)
        weight, _, family = wname.partition("_")
        family = "_" + family if family else ""
        order = ["regular", "semibold", "bold"]
        if stroke_w in order and abs(order.index(stroke_w) - order.index(weight)) > 1:
            weight = stroke_w                          # forma giusta ma spessore sbagliato: vale lo spessore misurato
    else:
        h75 = float(np.percentile(t_heights, 75))
        for cand in range(max(12, int(h75 * 0.6)), int(h75 * 1.7) + 1):
            bb = _font(weight, cand).getbbox("Hgjy")
            if bb[3] - bb[1] >= h75:
                size = cand
                break
        weight = weight
        if len(bande) >= 3:
            # righe che si toccavano: l'altezza dei pezzi tagliati comprende anche la valle tra le righe (corpo
            # sovrastimato e interlinea schiacciata). Vale l'altezza del corpo delle lettere: occhio delle minuscole
            # (circa 0.55 del corpo) o, se il testo è tutto maiuscolo, l'altezza delle maiuscole (circa 0.73)
            lett = [c for c in (original_text or "") if c.isalpha()]
            minusc = sum(c.islower() for c in lett) > 0.3 * max(1, len(lett))
            size = int(round(float(np.median(bande)) / (0.546 if minusc else 0.727)))

    # interlinea misurata: distanza tipica tra l'inizio di due righe consecutive
    tops = [l[0] for l in text_lines]
    gaps = np.diff(tops) if len(tops) > 1 else np.array([size * 1.32])
    pitch = float(np.percentile(gaps, 30)) if len(gaps) else size * 1.32
    step0 = float(np.min(gaps)) if len(tops) > 1 else pitch
    if len(bande) >= 3 and len(tops) > 2:
        # righe tagliate: l'inizio di ogni pezzo cade nella valle e la distanza minima esce più corta del vero;
        # si prende la distanza tipica tra righe dello stesso paragrafo
        stretti = [g for g in gaps if g < 1.5 * size]
        if stretti:
            step0 = float(np.median(stretti))
    # interlinea vera (anche serratissima, righe che quasi si toccano) e stacco vero tra i paragrafi
    line_ratio = float(np.clip(step0 / max(size, 1), 0.95, 1.8))
    big = [g - step0 for g in gaps if g > step0 * 1.22]
    blank_ratio = float(np.clip((np.median(big) / max(size, 1)) if big else 0.8, 0.12, 1.6))
    # titoletto colorato: il primo paragrafo ha un colore diverso dal resto (es. "3. Titolo" in rosso)
    head_color, head_weight = None, ""
    def _line_color(l):
        reg = a[l[0]:l[1] + 1, l[2]:l[3] + 1]
        m = np.abs(reg - bg).max(axis=2) > 120
        return np.median(reg[m], axis=0) if m.sum() > 10 else None
    para_end = len(text_lines)
    for k in range(1, len(text_lines)):
        if text_lines[k][0] - text_lines[k - 1][0] > pitch * 1.4:
            para_end = k
            break
    if 0 < para_end < len(text_lines):
        hc = [c for c in (_line_color(l) for l in text_lines[:para_end]) if c is not None]
        bc = [c for c in (_line_color(l) for l in text_lines[para_end:]) if c is not None]
        if hc and bc:
            h, b_ = np.median(hc, axis=0), np.median(bc, axis=0)
            if np.abs(h - b_).max() > 60:
                head_color = tuple(int(c) for c in h)
                color = tuple(int(c) for c in b_)
                hr = []
                for l in text_lines[:para_end]:
                    mid = (l[0] + l[1]) // 2
                    hr += [e - s0 + 1 for s0, e in _runs(ink[mid, l[2]:l[3] + 1], min_gap=0)]
                st = (np.median(hr) / max(size, 1)) if hr else 0.1
                head_weight = "bold" if st > 0.125 else ("semibold" if st > 0.105 else "regular")
                br = []
                for l in text_lines[para_end:]:
                    mid = (l[0] + l[1]) // 2
                    for yy in range(max(l[0], mid - 3), min(l[1], mid + 3) + 1):
                        br += [e - s0 + 1 for s0, e in _runs(ink[yy, l[2]:l[3] + 1], min_gap=0)]
                if br:                          # peso del testo normale, senza il titoletto
                    sb = np.median(br) / max(size, 1)
                    weight = "bold" if sb > 0.125 else ("semibold" if sb > 0.105 else "regular")
    # paragrafi dell'originale (anche con stacchi piccoli) e il loro colore: es. prima parte grigia, poi bianca
    para_colors = None
    groups, cur = [], [text_lines[0]]
    step = float(np.min(gaps)) if len(tops) > 1 else pitch      # distanza tra righe dello stesso paragrafo
    for k in range(1, len(text_lines)):
        if text_lines[k][0] - text_lines[k - 1][0] > step * 1.22:
            groups.append(cur)
            cur = []
        cur.append(text_lines[k])
    groups.append(cur)
    if len(groups) >= 2:
        cols = []
        for g in groups:
            cs = [c for c in (_line_color(l) for l in g) if c is not None]
            cols.append(np.median(cs, axis=0) if cs else None)
        if all(c is not None for c in cols):
            arr = np.array(cols)
            if (arr.max(axis=0) - arr.min(axis=0)).max() > 60:
                # paragrafi vicini con lo stesso colore diventano un'unica parte: [(colore, righe), ...]
                segs = []
                for c, g in zip(cols, groups):
                    c = tuple(int(v) for v in c)
                    if segs and max(abs(a_ - b_) for a_, b_ in zip(segs[-1][0], c)) < 40:
                        segs[-1] = (segs[-1][0], segs[-1][1] + len(g))
                    else:
                        segs.append((c, len(g)))
                para_colors = segs
                head_color = None                    # i colori per paragrafo comprendono il titoletto
                # colore principale = quello del paragrafo più chiaro/contrastato (il testo "forte")
                color = max((c for c, _ in para_colors), key=lambda c: abs(np.array(c) - bg).max())
    if family:
        weight = weight + family
        if head_weight:
            head_weight = head_weight + family
    block_center = (top + bottom) / 2
    centered_v = abs(block_center - H / 2) < H * 0.03
    if (head_top is not None and head_top < top - 2 * med_h
            and abs((head_top + bottom) / 2 - H / 2) < H * 0.05):
        # stile tweet: avatar + nome + testo erano centrati insieme. Tolta l'intestazione dell'altra pagina,
        # il testo da solo va centrato (altrimenti resta basso con un vuoto sopra)
        centered_v = True
    if align == "center":
        width = int(min(W * 0.9, (np.max(rights) - np.min(lefts)) * 1.1))
    else:
        width = int(W - max(left, W * SAFE_X) - max(left, W * SAFE_X))
    # maschera da cancellare: tutto ciò che non è sfondo (testo, watermark, avatar), un po' allargata
    # soglia di cancellazione in base al rumore dello sfondo: su un nero pulito si tolgono anche gli aloni grigi
    noise = float(np.percentile(np.abs(border - bg).max(axis=1), 95))
    erase = dist > max(10.0, noise * 2 + 4)
    erase = _dilate(erase, max(2, size // 10))
    return Layout(bg=tuple(int(c) for c in bg), color=color, weight=weight, align=align, left=left,
                  top=int(top), bottom=int(bottom), width=width, size=max(14, size),
                  centered_v=centered_v, mask=erase,
                  line_ratio=line_ratio, blank_ratio=blank_ratio, right=int(np.max(rights)),
                  head_color=head_color, head_weight=head_weight, para_colors=para_colors)


def _dilate(m: np.ndarray, r: int) -> np.ndarray:
    out = m.copy()
    for dy in range(-r, r + 1, max(1, r // 2)):
        for dx in range(-r, r + 1, max(1, r // 2)):
            out |= np.roll(np.roll(m, dy, axis=0), dx, axis=1)
    return out


def _clean(img: Image.Image, lay: Layout) -> Image.Image:
    a = np.asarray(img.convert("RGB")).copy()
    m = lay.mask
    # riempie riga per riga con il colore di sfondo di quella riga (regge anche lievi sfumature verticali)
    for y in range(a.shape[0]):
        row_m = m[y]
        if row_m.any():
            keep = ~row_m
            col = np.median(a[y][keep], axis=0) if keep.sum() > 10 else np.array(lay.bg)
            a[y][row_m] = col.astype(np.uint8)
    # aloni grigi rimasti attorno al testo cancellato (compressione JPEG): nella fascia del testo
    # tutto ciò che è vicino al colore di sfondo diventa sfondo pieno
    H = a.shape[0]
    y0, y1 = 0, H          # tutta la slide: anche l'ombra del watermark cancellato in basso
    band = a[y0:y1].astype(np.int16)
    near = np.abs(band - np.array(lay.bg)).max(axis=2) < 70
    band[near] = np.array(lay.bg)
    a[y0:y1] = band.astype(np.uint8)
    return Image.fromarray(a)


def _greedy(words, width_of, max_w):
    lines, line = [], []
    for w in words:
        if not line or width_of(line + [w]) <= max_w:
            line.append(w)
        else:
            lines.append(line)
            line = [w]
    if line:
        lines.append(line)
    return lines


def _balanced(words, width_of, max_w):
    """Stesso numero di righe del ritorno a capo normale, ma lunghe uguali: niente parola sola nell'ultima riga."""
    lines = _greedy(words, width_of, max_w)
    if len(lines) < 2:
        return lines
    lo, hi = max(width_of([w]) for w in words), max_w
    best = lines
    while hi - lo > 2:
        mid = (lo + hi) / 2
        cand = _greedy(words, width_of, mid)
        if len(cand) <= len(lines):
            best, hi = cand, mid
        else:
            lo = mid
    return best


def _flow(draw, words: list[str], font, max_w: int) -> list[str]:
    wo = lambda ws: draw.textlength(" ".join(ws), font=font)
    return [" ".join(l) for l in a_capo_bello(words, wo, max_w)]


def _flow_old(draw, words: list[str], font, max_w: int) -> list[str]:
    lines, line = [], ""
    for w in words:
        test = f"{line} {w}".strip()
        if not line or draw.textlength(test, font=font) <= max_w:
            line = test
        else:
            lines.append(line)
            line = w
    if line:
        lines.append(line)
    return lines


_FINE_FRASE = ('.', '!', '?', ':', ';', '…', '"', '»', ')', '”')


def _riempi(draw, words: list[str], font, max_w: int) -> list[str]:
    """A capo come un testo normale (tweet, paragrafo), con le regole di a_capo_bello (23/12)."""
    wo = lambda ws: draw.textlength(" ".join(ws), font=font)
    return [" ".join(l) for l in a_capo_bello(words, wo, max_w)]


def _soft_groups(rows: list[str]) -> list[str]:
    """Unisce gli a capo 'a metà frase' (la riga non finisce con un segno di fine frase e la successiva inizia
    in minuscolo): sono a capo copiati dall'inglese, non voluti. Gli a capo di elenchi e frasi brevi restano."""
    groups: list[str] = []
    for r in rows:
        if groups and not groups[-1].endswith(_FINE_FRASE) and r[:1].islower():
            groups[-1] += " " + r
        else:
            groups.append(r)
    return groups


_PALLINO = _re.compile(r"^(?:[•▪◦·→✓✔\-–—]|\d{1,2}[.)])\s+")
RIENTRO = "\x01"      # inizio riga che continua una voce d'elenco: si scrive rientrata sotto il testo della voce


def _voci_elenco(rows: list[str]) -> list[str] | None:
    """Gabriele 23/12 ("Accettare il suo passato." finito sotto il pallino): in un elenco puntato la riga senza
    pallino che segue una voce è il seguito di quella voce, non una voce nuova. None se il paragrafo non è un elenco."""
    if not any(_PALLINO.match(r) for r in rows):
        return None
    out: list[str] = []
    for r in rows:
        if out and _PALLINO.match(out[-1]) and not _PALLINO.match(r):
            out[-1] += " " + r
        else:
            out.append(r)
    return out


def _wrap_voce(draw, voce: str, font, max_w: int) -> list[str]:
    """Una voce d'elenco troppo lunga: va a capo con il rientro sotto il testo (non sotto il pallino)."""
    m = _PALLINO.match(voce)
    pref, resto = voce[:m.end()], voce[m.end():]
    rientro = draw.textlength(pref, font=font)
    wo = lambda ws: draw.textlength(" ".join(ws), font=font)
    righe = [" ".join(l) for l in a_capo_bello(resto.split(), wo, max_w - rientro)]
    return [pref + righe[0]] + [RIENTRO + r for r in righe[1:]]


def _wrap(draw, text: str, font, max_w: int, soft: bool = False) -> list[str]:
    """Mantiene gli a capo dell'originale; se in un paragrafo una riga non ci sta, ridistribuisce
    tutto il paragrafo in modo uniforme (niente parole rimaste da sole).
    soft=True (testo allineato a sinistra): gli a capo a metà frase si tolgono e la frase riempie la larghezza
    del blocco originale, così il testo non resta stretto con un vuoto a destra."""
    out: list[str] = []
    paragraphs = text.split("\n\n")
    for k, para in enumerate(paragraphs):
        rows = [r.strip() for r in para.split("\n") if r.strip()]
        voci = _voci_elenco(rows)
        if voci is not None:
            for v in voci:
                if draw.textlength(v, font=font) <= max_w:
                    out.append(v)
                elif _PALLINO.match(v):
                    out += _wrap_voce(draw, v, font, max_w)
                else:
                    out += _riempi(draw, v.split(), font, max_w)
            if k < len(paragraphs) - 1:
                out.append("")
            continue
        groups = _soft_groups(rows) if soft else rows
        if soft and len(groups) < len(rows):
            for g in groups:
                out += [g] if draw.textlength(g, font=font) <= max_w else _riempi(draw, g.split(), font, max_w)
        elif rows and all(draw.textlength(r, font=font) <= max_w for r in rows):
            out += rows
        elif rows:
            # una riga non ci sta: si ridistribuisce solo la frase che la contiene. Dove una frase finisce
            # (punto, punto di domanda, virgolette chiuse...) si va sempre a capo, come nell'originale
            sent: list[list[str]] = [[]]
            for r in rows:
                sent[-1].append(r)
                if r.endswith(_FINE_FRASE):
                    sent.append([])
            for g in (x for x in sent if x):
                if all(draw.textlength(r, font=font) <= max_w for r in g):
                    out += g
                else:
                    out += _flow(draw, " ".join(g).split(), font, max_w)
        if k < len(paragraphs) - 1:
            out.append("")
    return out


def _is_flat(img: Image.Image, lay: Layout) -> bool:
    """Sfondo davvero a tinta unita (niente sfumature né texture)?"""
    a = np.asarray(img.convert("RGB").resize((108, 135))).astype(np.int16)
    bgp = np.abs(a - np.array(lay.bg)).max(axis=2) < 40          # pixel di sfondo (il resto è testo)
    if bgp.mean() < 0.6:
        return False
    return float(np.percentile(np.abs(a[bgp] - np.array(lay.bg)).max(axis=1), 95)) <= 5   # grana/carta: non piatto


def background(img: Image.Image, lay: Layout) -> Image.Image:
    """La slide senza testo. Se lo sfondo è a tinta unita si ricrea da zero dello stesso colore identico:
    nessuna sbavatura possibile. Altrimenti si cancella il testo riga per riga."""
    if _is_flat(img, lay):
        return Image.new("RGB", img.size, tuple(int(c) for c in lay.bg))
    return _clean(img, lay)


def render(img: Image.Image, lay: Layout, text: str, placements: list | None = None,
           max_frac: float = 0.84) -> Image.Image:
    """Scrive il testo. Se `placements` è una lista, ci aggiunge (riga, x, y, corpo, peso, colore) per il file Canva."""
    out = background(img, lay)
    text = graffe_doppie(text).replace("{{", "").replace("}}", "")     # niente graffe stampate sulla slide
    text, mappa = _segnaposto_emoji(text)
    if not text:
        return out
    W, H = out.size
    draw_img = ImageDraw.Draw(out)
    draw = _DrawEmoji(draw_img, mappa) if mappa else draw_img
    minimo = int(W * MIN_CORPO)
    size = max(lay.size, minimo)
    max_h = H * max_frac
    largo = lay.width
    while True:
        font = _font(lay.weight, size)
        lines = _wrap(draw, text, font, largo, soft=lay.align != "center")
        line_h = int(size * lay.line_ratio)
        blank_h = int(size * lay.blank_ratio)
        total = sum(blank_h if not ln else line_h for ln in lines)
        if total <= max_h:
            break
        if size <= minimo:
            # Gabriele 05/12: "le CTA escono dallo schermo". Al corpo minimo il testo non ci sta ancora: invece di
            # sforare, il blocco si allarga a tutta la slide (margini di sicurezza) e si riprova
            pieno = int(W * (1 - 2 * SAFE_X))
            if largo < pieno:
                largo, size = pieno, max(lay.size, minimo)
                continue
            # Gabriele 23/12: "facciamo caratteri un pelino più piccolini... cerchiamo di farlo stare bene dentro".
            # Prima si accettava un blocco fino al 90% dell'altezza (testo attaccato al bordo): ora il corpo scende
            # un poco (fino a ~52 px su 1536, ancora leggibile) finché il blocco sta nei margini
            if total > max_h and size > int(W * 0.034):
                size -= 1
                continue
            # Gabriele 11/12: ancora fuori dalla slide anche a tutta larghezza -> ultima difesa: si scende sotto il
            # corpo minimo quanto basta perché il testo resti dentro (a monte la CTA viene già accorciata)
            if total > H * 0.9 and size > int(W * 0.028):
                size -= 1
                continue
            break
        size = max(minimo, size - 2)
    if largo != lay.width and lay.align != "center":
        lay.left = int(W * SAFE_X)
    if lay.centered_v or total > H - lay.top - H * 0.06:
        y = max(int(H * 0.04), int((H - total) / 2))
    else:
        y = max(int(H * max(0.06, SAFE_Y)), min(lay.top - int(size * 0.2), int(H - total - H * 0.08)))
    left = max(lay.left, int(W * SAFE_X))
    if lay.align != "center" and lay.right and abs((lay.left + lay.right) / 2 - W / 2) < W * 0.02:
        # testo allineato a sinistra ma blocco centrato nella slide: si ricentra il blocco italiano
        # (largo almeno quanto il blocco originale: se l'italiano va a capo prima, il bordo sinistro resta dov'era
        # invece di spostarsi verso il centro)
        block_w = max((draw.textlength(ln, font=font) for ln in lines if ln), default=0)
        block_w = max(block_w, lay.right - lay.left)
        left = max(int(W * SAFE_X), int((W - block_w) / 2))
    in_head = bool(lay.head_color or lay.head_weight)   # titoletto: colore e/o spessore suoi (es. rosso grassetto)
    # colore di ogni paragrafo italiano: si segue la posizione nel testo (prima parte grigia, poi bianca, ecc.)
    seg_of_line = []
    if lay.para_colors:
        tot_o = sum(n for _, n in lay.para_colors)
        bounds, acc = [], 0
        for _, n in lay.para_colors:
            acc += n
            bounds.append(acc / tot_o)
        real = [ln for ln in lines if ln]
        tot_i, done, k = max(1, len(real)), 0, 0
        para_start = []
        for ln in lines:
            if not ln:
                k = 0
                continue
            if k == 0:
                para_start.append(done)
            k += 1
            done += 1
        para_seg = []
        for st in para_start:
            frac = (st + 0.5) / tot_i
            para_seg.append(next((i for i, b_ in enumerate(bounds) if frac <= b_), len(bounds) - 1))
        if len(para_start) == len(lay.para_colors):
            # tanti paragrafi italiani quante parti colorate dell'originale: ognuno prende il colore della sua
            # parte (la traduzione può avere righe in più o in meno e la proporzione sbaglierebbe colore)
            para_seg = list(range(len(para_start)))
    para = 0
    pref_voce = ""
    for ln in lines:
        if not ln:
            y += blank_h
            in_head = False                     # il titoletto colorato è solo il primo paragrafo
            para += 1
            continue
        f, col, wt = font, lay.color, lay.weight
        rientro = 0.0
        mp = _PALLINO.match(ln)
        if mp:
            pref_voce = ln[:mp.end()]
        elif ln.startswith(RIENTRO):
            ln = ln[len(RIENTRO):]
            rientro = draw.textlength(pref_voce, font=font) if lay.align != "center" else 0.0
        if lay.para_colors:
            col = lay.para_colors[para_seg[min(para, len(para_seg) - 1)]][0]
        if in_head:
            col, wt = (lay.head_color or col), (lay.head_weight or lay.weight)
            f = _font(wt, size)
        if lay.align == "center":
            x = (W - draw.textlength(ln, font=f)) / 2
        else:
            x = left + rientro
        _scrivi_riga(out, draw_img, (x, y), ln, f, col, mappa)
        if placements is not None:
            placements.append({"testo": testo_canva(ln, mappa), "x": float(x), "y": float(y), "size": size,
                               "weight": wt, "color": col})
        y += line_h
    return out


# ---------------------------------------------------------------- slide con grafica: testo scritto sui blocchi

def _hex(c: str) -> tuple:
    c = (c or "#FFFFFF").lstrip("#")
    try:
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return (255, 255, 255)


def refine_box(original: Image.Image, cleaned: Image.Image, box: tuple[int, int, int, int]):
    """Stringe il riquadro indicato da Claude attorno ai pixel che Gemini ha davvero cancellato
    (dove originale e immagine pulita differiscono), e ricava il colore reale del testo."""
    W, H = original.size
    x0, y0, x1, y1 = box
    pad_x, pad_y = int(W * 0.04), int(H * 0.03)
    X0, Y0, X1, Y1 = max(0, x0 - pad_x), max(0, y0 - pad_y), min(W, x1 + pad_x), min(H, y1 + pad_y)
    a = np.asarray(original.crop((X0, Y0, X1, Y1)).convert("RGB")).astype(np.int16)
    b = np.asarray(cleaned.crop((X0, Y0, X1, Y1)).convert("RGB")).astype(np.int16)
    diff = np.abs(a - b).max(axis=2) > 90
    if diff.sum() < 30:
        return box, None
    # solo le righe con vere lettere: il "codino" della vignetta (una linea sottile) non fa parte della casella
    rows = diff.sum(axis=1)
    dense = rows >= max(4, int(diff.shape[1] * 0.025))
    core = diff & dense[:, None]
    if core.sum() >= 30:
        diff_box = core
    else:
        diff_box = diff
    ys, xs = np.where(diff_box)
    ry0, ry1 = np.percentile(ys, [1, 99]).astype(int)
    rx0, rx1 = np.percentile(xs, [1, 99]).astype(int)
    color = tuple(int(c) for c in np.median(a[diff], axis=0))
    new = (X0 + rx0, Y0 + ry0, X0 + rx1, Y0 + ry1)
    # accetta la correzione solo se è coerente con il riquadro di Claude (stessa zona, dimensioni simili):
    # se Gemini ha spostato o cambiato altri elementi, la differenza non è solo il testo e si tiene il riquadro di Claude
    area_new = (new[2] - new[0]) * (new[3] - new[1])
    area_old = max(1, (x1 - x0) * (y1 - y0))
    cx_shift = abs((new[0] + new[2]) - (x0 + x1)) / 2
    cy_shift = abs((new[1] + new[3]) - (y0 + y1)) / 2
    if (new[2] - new[0] < (x1 - x0) * 0.35 or new[3] - new[1] < (y1 - y0) * 0.3
            or area_new > area_old * 2.2 or cx_shift > W * 0.12 or cy_shift > H * 0.08):
        return box, (color if diff.mean() < 0.5 else None)
    return new, color


def graffe_doppie(text: str) -> str:
    """Il grassetto si segna con {{ }}; a volte Claude scrive una graffa sola ('{1.}') e le graffe uscivano
    stampate sulla slide (26/11, post 179: "perché hai messo le parentesi?"). Graffe singole -> doppie;
    graffe singole rimaste spaiate si tolgono (nel testo delle slide non servono mai)."""
    import re
    text = re.sub(r"(?<!\{)\{(?!\{)([^{}\n]+?)(?<!\})\}(?!\})", r"{{\1}}", text or "")
    return re.sub(r"(?<!\{)\{(?!\{)|(?<!\})\}(?!\})", "", text)


def _tokens(text: str) -> list[list[list[tuple[str, int]]]]:
    """Testo -> paragrafi -> righe -> parole (parola, stile). Stile: 1 = colore evidenziato ([[ ]]),
    2 = grassetto ({{ }}), 3 = entrambi."""
    paras = []
    text = graffe_doppie(text)
    hl, bd = False, False                  # un'evidenziazione può continuare sulla riga dopo
    for para in text.split("\n\n"):
        rows = []
        for row in para.split("\n"):
            words = []
            for w in row.split():
                if w.startswith("[["):
                    hl = True
                if w.startswith("{{") or w.startswith("[[{{") or w.startswith("{{[["):
                    bd = True
                end_hl, end_bd = "]]" in w, "}}" in w
                clean = w.replace("[[", "").replace("]]", "").replace("{{", "").replace("}}", "")
                if clean:
                    words.append((clean, int(hl) | (2 if bd else 0)))
                if end_hl:
                    hl = False
                if end_bd:
                    bd = False
            if words:
                rows.append(words)
        if rows:
            paras.append(rows)
    return paras


def _bold_weight(weight: str) -> str:
    base, _, fam = weight.partition("_")
    if base in ("regular", "semibold", "bold"):
        return "bold" + ("_" + fam if fam else "")
    return weight


def _wfont(font, bfont, flag):
    return bfont if (flag & 2 and bfont is not None) else font


def _line_w(draw, words, font, bfont=None) -> float:
    space = draw.textlength(" ", font=font)
    return sum(draw.textlength(w, font=_wfont(font, bfont, f)) for w, f in words) + space * max(0, len(words) - 1)


# parole che non restano mai in fondo alla riga (Gabriele 23/12: "il" a fine riga e "desiderio" a capo)
_DEBOLI = {"il", "lo", "la", "i", "gli", "le", "l'", "un", "uno", "una", "un'", "di", "a", "da", "in", "con", "su",
           "per", "tra", "fra", "e", "ed", "o", "che", "non", "si", "ti", "mi", "ci", "ne", "del", "della", "dei",
           "delle", "al", "alla", "ai", "alle", "nel", "nella", "sul", "sulla", "come", "ma", "se", "è"}


def _senza_deboli(lines, width_of, max_w):
    """Sposta alla riga dopo l'articolo o la preposizione rimasti in fondo a una riga, se ci sta."""
    for i in range(len(lines) - 1):
        while len(lines[i]) > 1:
            w = lines[i][-1]
            parola = (w[0] if isinstance(w, tuple) else w).lower().strip("«\"(")
            if parola not in _DEBOLI or width_of([w] + lines[i + 1]) > max_w:
                break
            lines[i + 1].insert(0, lines[i].pop())
    return lines


def _debole(w) -> bool:
    return (w[0] if isinstance(w, tuple) else w).lower().strip("«\"(") in _DEBOLI


def a_capo_bello(words: list, width_of, max_w) -> list[list]:
    """A capo per tutto il bot (Gabriele 23/12: "me li devi impaginare bene, non devi mai fare errori").
    Sceglie i punti di a capo guardando tutto il paragrafo insieme (come i programmi di impaginazione): righe di
    lunghezza simile, il minor numero di righe possibile, e scarta le soluzioni con una parola sola in una riga
    o con un articolo/preposizione/congiunzione in fondo alla riga. Mai oltre la larghezza."""
    words = list(words)
    n = len(words)
    if n == 0:
        return []
    if width_of(words) <= max_w:
        return [words]
    ww = [width_of([w]) for w in words]
    sp = max(0.0, width_of([words[0], words[0]]) - 2 * ww[0])
    INF = float("inf")
    best = [INF] * (n + 1)
    prev = [0] * (n + 1)
    best[0] = 0.0
    riga = max_w * max_w * 0.35                     # costo fisso per riga: meglio poche righe
    for j in range(1, n + 1):
        lw = -sp
        for i in range(j - 1, -1, -1):
            lw += ww[i] + sp
            if lw > max_w and j - i > 1:
                break
            if best[i] == INF:
                continue
            ultima = j == n
            k = j - i
            if ultima:
                c = max(0.0, max_w * 0.45 - lw) ** 2       # l'ultima riga può essere più corta, non troppo
            else:
                c = (max_w - lw) ** 2
            c += riga
            if k == 1 and n > 1:                            # parola sola in una riga: grave se è corta,
                parola = words[i][0] if isinstance(words[i], tuple) else words[i]
                c += max_w * max_w * (40 if len(parola) < 9 else 8)   # una parola lunga a fine frase va bene
            if not ultima and _debole(words[j - 1]):        # articolo/preposizione in fondo alla riga
                c += max_w * max_w * 25
            if not ultima:
                # Gabriele 23/12 ("Scriverle sempre tu per / primo."): se la frase va spezzata, meglio dove c'è
                # un punto o una virgola che a metà frase
                fine = words[j - 1][0] if isinstance(words[j - 1], tuple) else words[j - 1]
                fine = fine.rstrip('"»”’)\'')
                if not fine.endswith((".", "!", "?", ":", ";", "…")):
                    c += max_w * max_w * (0.4 if fine.endswith(",") else 1.0)
            if lw > max_w:                                  # parola più larga dello spazio (solo se da sola)
                c += max_w * max_w * 100
            if best[i] + c < best[j]:
                best[j], prev[j] = best[i] + c, i
    righe, j = [], n
    while j > 0:
        righe.append(words[prev[j]:j])
        j = prev[j]
    return righe[::-1]


def problemi_a_capo(righe: list[str], max_w=None, width_of=None) -> list[str]:
    """Controllo usato dai test: parole sole in una riga di un paragrafo, parole deboli in fondo alla riga,
    righe più larghe dello spazio."""
    out = []
    for i, r in enumerate(righe):
        ws = r.split()
        if not ws:
            continue
        nxt = righe[i + 1].split() if i + 1 < len(righe) else []
        prv = righe[i - 1].split() if i > 0 else []
        if len(ws) == 1 and (nxt or prv) and not ws[0].endswith(_FINE_FRASE) and not ws[0][:1].isdigit():
            out.append(f"parola sola: {r!r}")
        if nxt and ws[-1].lower().strip("«\"(") in _DEBOLI and len(ws) > 1:
            out.append(f"parola debole in fondo: {r!r}")
        if max_w and width_of and width_of(ws) > max_w + 1:
            out.append(f"riga troppo larga: {r!r}")
    return out


def _layout(draw, paras, font, max_w, bfont=None):
    """Come _wrap ma con le parole evidenziate. Restituisce righe di parole; None = riga vuota tra paragrafi.
    Gabriele 23/12: gli a capo a metà frase copiati dall'originale si tolgono (la riga non finisce con un segno di
    fine frase e la successiva inizia in minuscolo); se una frase non ci sta in una riga si ridistribuisce tutta,
    senza parole sole e senza articoli o preposizioni in fondo alla riga. Gli a capo voluti (elenchi, frasi brevi,
    fine frase) restano."""
    width_of = lambda ws: _line_w(draw, ws, font, bfont)
    out = []
    for k, rows in enumerate(paras):
        gruppi: list[list] = []
        for r in rows:
            prima = r[0][0] if r else ""
            if gruppi and not gruppi[-1][-1][0].endswith(_FINE_FRASE) and prima[:1].islower():
                gruppi[-1] = gruppi[-1] + r
            else:
                gruppi.append(list(r))
        for g in gruppi:
            if width_of(g) <= max_w:
                out.append(g)
                continue
            out += a_capo_bello(g, width_of, max_w)
        if k < len(paras) - 1:
            out.append(None)
    return out


def local_background(img: Image.Image, box: tuple[int, int, int, int], exclude: list | None = None):
    """Se attorno al riquadro del testo lo sfondo è di un colore uniforme (es. fascia nera sotto una foto)
    restituisce quel colore: il testo si può cancellare con precisione senza Gemini.
    `exclude` = altri riquadri di testo vicini, da non considerare sfondo."""
    W, H = img.size
    x0, y0, x1, y1 = box
    p = max(6, int(min(W, H) * 0.015))
    X0, Y0, X1, Y1 = max(0, x0 - p), max(0, y0 - p), min(W, x1 + p), min(H, y1 + p)
    if X1 <= X0 or Y1 <= Y0:
        return None
    # si lavora solo sul ritaglio attorno al riquadro (poca memoria anche con tante slide in parallelo)
    a = np.asarray(img.convert("RGB").crop((X0, Y0, X1, Y1))).astype(np.int16)
    keep = np.ones(a.shape[:2], dtype=bool)
    keep[max(0, y0 - Y0):max(0, y1 - Y0), max(0, x0 - X0):max(0, x1 - X0)] = False   # solo la cornice
    for ex in exclude or []:
        ex0, ey0, ex1, ey1 = ex
        keep[max(0, ey0 - p - Y0):max(0, ey1 + p - Y0), max(0, ex0 - p - X0):max(0, ex1 + p - X0)] = False
    ring = a[keep]
    if len(ring) < 50:
        return None
    # i quattro lati della cornice devono avere lo stesso colore: una sfumatura (foto che sfuma nel nero)
    # non è uno sfondo uniforme, riempirla con un colore solo lascerebbe un rettangolo visibile
    # i lati della cornice devono esserci (almeno 3) e avere lo stesso colore: una sfumatura (foto che sfuma
    # nel nero) non è uno sfondo uniforme, riempirla con un colore solo lascerebbe un rettangolo visibile
    ty, by_ = max(0, y0 - Y0), max(0, y1 - Y0)
    lx, rx = max(0, x0 - X0), max(0, x1 - X0)
    strips = [keep[:ty], keep[by_:], keep[:, :lx], keep[:, rx:]]
    datas = [a[:ty], a[by_:], a[:, :lx], a[:, rx:]]
    sides = [np.median(d[k_], axis=0) for k_, d in zip(strips, datas) if k_.sum() >= 20]
    if len(sides) < 3:
        return None
    sides_a = np.array(sides)
    if (sides_a.max(axis=0) - sides_a.min(axis=0)).max() > 22:
        return None
    bg = np.median(ring, axis=0)
    if (np.abs(ring - bg).max(axis=1) < 20).mean() < 0.93:     # davvero uniforme (non un disegno tratteggiato)
        return None
    return tuple(int(c) for c in bg)


def erase_local(img: Image.Image, box: tuple[int, int, int, int], bg: tuple,
                exclude: list | None = None) -> tuple[Image.Image, tuple, float | None]:
    """Cancella il testo dentro il riquadro (su sfondo uniforme). Restituisce l'immagine, il riquadro preciso
    del testo e la distanza tra le righe dell'originale (per non scrivere più grande dell'originale)."""
    a = np.asarray(img.convert("RGB")).copy()
    H, W, _ = a.shape
    x0, y0, x1, y1 = box
    p = max(6, int(min(W, H) * 0.015))
    X0, Y0, X1, Y1 = max(0, x0 - p), max(0, y0 - p), min(W, x1 + p), min(H, y1 + p)
    sub = a[Y0:Y1, X0:X1].astype(np.int16)
    ink = np.abs(sub - np.array(bg)).max(axis=2) > 22     # anche scritte grigie o sbiadite
    own = ink.copy()
    for ex in exclude or []:                       # i pixel degli altri blocchi non contano per questo riquadro
        ex0, ey0, ex1, ey1 = ex
        own[max(0, ey0 - Y0):max(0, ey1 - Y0), max(0, ex0 - X0):max(0, ex1 - X0)] = False
    # righe quasi tutte "non sfondo" sono una foto, non testo (il testo lascia sempre spazi tra le lettere)
    photo_rows = own.mean(axis=1) > 0.75
    if photo_rows.any():
        own[photo_rows] = False
        # e anche le righe di confine subito sotto/sopra (sfumatura della foto)
        idx = np.where(photo_rows)[0]
        for r_ in idx:
            for d_ in (-2, -1, 1, 2):
                if 0 <= r_ + d_ < own.shape[0] and own[r_ + d_].mean() > 0.4:
                    own[r_ + d_] = False
    # ciò che tocca il bordo esterno della zona (es. il fondo di una foto appena sopra la fascia nera)
    # non è testo: non si cancella, altrimenti resterebbe un rettangolo nero sulla foto
    try:
        import cv2
        n, lab = cv2.connectedComponents(own.astype(np.uint8), connectivity=8)
        if n > 1:
            border = np.zeros_like(own)
            border[0, :] = border[-1, :] = True
            border[:, 0] = border[:, -1] = True
            inside = np.zeros_like(own)
            inside[max(0, y0 - Y0):max(0, y1 - Y0), max(0, x0 - X0):max(0, x1 - X0)] = True
            touch = set(np.unique(lab[border & own]).tolist()) - {0}
            keep_in = set(np.unique(lab[inside & own]).tolist()) - {0}
            drop = [c for c in touch if c not in keep_in or (lab == c)[~inside].sum() > (lab == c)[inside].sum()]
            if drop:
                own[np.isin(lab, drop)] = False
    except ImportError:
        pass
    pitch = None
    if own.any():
        ys, xs = np.where(own)
        tight = (X0 + int(xs.min()), Y0 + int(ys.min()), X0 + int(xs.max()), Y0 + int(ys.max()))
        rows = _runs(own.sum(axis=1) >= 2, min_gap=2)
        if len(rows) >= 2:
            pitch = float(np.median(np.diff([r[0] for r in rows])))
        if rows:
            erase_local.last_line_h = float(np.median([r[1] - r[0] + 1 for r in rows]))
    else:
        tight = box
    m = _dilate(own, 3)
    _fill_like_background(sub, m, ink, bg)
    a[Y0:Y1, X0:X1] = sub.astype(np.uint8)
    return Image.fromarray(a), tight, pitch


def _fill_like_background(sub: np.ndarray, m: np.ndarray, ink: np.ndarray, bg: tuple) -> None:
    """Riempie la zona delle lettere col colore di sfondo. Attorno alle lettere di una foto JPEG resta un alone
    di pixel quasi-sfondo (sotto la soglia dell'inchiostro): riempiendo solo le lettere si vedeva la loro sagoma
    più scura. Si copre anche l'alone (vicino alle lettere, solo pixel già molto simili allo sfondo) e il bordo
    sfuma nello sfondo vero, così non resta nessuna sagoma."""
    import cv2
    flat = np.array(bg, dtype=np.float32)
    near = np.abs(sub - np.array(bg)).max(axis=2) <= 40
    halo = _dilate(m, 6) & near
    alpha = cv2.GaussianBlur((m | halo).astype(np.float32), (0, 0), 2.0)
    alpha[m] = 1.0
    out = sub.astype(np.float32) * (1 - alpha[..., None]) + flat * alpha[..., None]
    sub[:] = np.round(out).astype(sub.dtype)


def _testo_oltre(img: Image.Image, box, bg: tuple, colore, exclude: list | None = None) -> bool:
    """True se appena fuori dal riquadro (sopra, sotto, ai lati) ci sono ancora lettere del colore del testo,
    ben staccate dallo sfondo: vuol dire che il testo originale continua dove la pulizia locale non arriva."""
    h = str(colore or "").lstrip("#")
    if len(h) != 6:
        return False
    tc = np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], np.int16)
    W, H = img.size
    x0, y0, x1, y1 = [int(v) for v in box]
    bh, bw = max(1, y1 - y0), max(1, x1 - x0)
    fasce = [(x0, max(0, y0 - int(bh * 0.35)), x1, y0), (x0, y1, x1, min(H, y1 + int(bh * 0.35))),
             (max(0, x0 - int(bw * 0.12)), y0, x0, y1), (x1, y0, min(W, x1 + int(bw * 0.12)), y1)]
    a_all = np.asarray(img.convert("RGB")).astype(np.int16)
    for fx0, fy0, fx1, fy1 in fasce:
        if fx1 - fx0 < 8 or fy1 - fy0 < 8:
            continue
        a = a_all[fy0:fy1, fx0:fx1]
        m = (np.abs(a - tc).max(axis=2) < 45) & (np.abs(a - np.array(bg)).max(axis=2) > 90)
        for ex in exclude or []:
            m[max(0, ex[1] - fy0):max(0, ex[3] - fy0), max(0, ex[0] - fx0):max(0, ex[2] - fx0)] = False
        # 27/12 (post 355, testo nero su bianco sotto una foto): la fascia sopra il riquadro arrivava sul bordo
        # della foto e le sue parti scure sembravano "testo che continua". Ciò che tocca il lato lontano della
        # fascia prosegue oltre (foto, grafica): non sono lettere della riga accanto e non conta.
        try:
            import cv2
            n_, lab_, st_, _c = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
            hh, ww = m.shape
            lontano = (fy1 == y0, fy0 == y1, fx1 == x0, fx0 == x1)   # sopra, sotto, sinistra, destra
            # solo oggetti grandi (bordo di una foto largo quanto la fascia), mai lettere o firme
            via = [i for i in range(1, n_)
                   if (lontano[0] and st_[i, 1] == 0 and st_[i, 2] >= 0.5 * ww)
                   or (lontano[1] and st_[i, 1] + st_[i, 3] >= hh and st_[i, 2] >= 0.5 * ww)
                   or (lontano[2] and st_[i, 0] == 0 and st_[i, 3] >= 0.5 * hh)
                   or (lontano[3] and st_[i, 0] + st_[i, 2] >= ww and st_[i, 3] >= 0.5 * hh)]
            if via:
                m[np.isin(lab_, via)] = False
        except ImportError:
            pass
        righe = (m.mean(axis=1) > 0.06).sum()
        if m.mean() > 0.02 and righe >= 4:
            return True
    return False


def expand_to_ink(img: Image.Image, box: tuple[int, int, int, int], bg: tuple,
                  exclude: list | None = None) -> tuple[int, int, int, int]:
    """Le misure di Claude a volte tagliano una riga o la fine di una parola (es. "about." sotto il blocco):
    si allarga il riquadro finché appena fuori dai bordi non resta più nessuna lettera dello stesso testo.
    Si allarga solo verso zone di sfondo uniforme (mai dentro una foto)."""
    W, H = img.size
    bx0, by0, bx1, by1 = box
    # ritaglio della zona in cui il riquadro può allargarsi (coordinate locali: meno memoria)
    cx0, cy0 = max(0, bx0 - int(W * 0.55)), max(0, by0 - int(H * 0.24))
    cx1, cy1 = min(W, bx1 + int(W * 0.55)), min(H, by1 + int(H * 0.24))
    a = np.asarray(img.convert("RGB").crop((cx0, cy0, cx1, cy1))).astype(np.int16)
    diff = np.abs(a - np.array(bg)).max(axis=2)
    del a
    ink = diff > 40
    flat = diff < 20
    # 27/12 (post 355): la manina "scorri" nell'angolo in basso a destra, attaccata al bordo della slide, veniva
    # presa per una riga di testo, il riquadro la inglobava e la pulizia la cancellava. Ciò che tocca il bordo
    # della slide non è testo: non si allarga fin lì.
    try:
        import cv2
        Wi, Hi = img.size
        n_, lab_, st_, _c = cv2.connectedComponentsWithStats(
            cv2.dilate(ink.astype(np.uint8), np.ones((5, 5), np.uint8)), connectivity=8)
        if n_ > 1:
            bordo = set()
            if cx0 == 0:
                bordo |= set(np.unique(lab_[:, 0]).tolist())
            if cy0 == 0:
                bordo |= set(np.unique(lab_[0, :]).tolist())
            if cx1 == Wi:
                bordo |= set(np.unique(lab_[:, -1]).tolist())
            if cy1 == Hi:
                bordo |= set(np.unique(lab_[-1, :]).tolist())
            bordo.discard(0)
            if bordo:
                gx0, gy0, gx1, gy1 = bx0 - cx0, by0 - cy0, bx1 - cx0, by1 - cy0
                dentro = set(np.unique(lab_[max(0, gy0):max(0, gy1), max(0, gx0):max(0, gx1)]).tolist())
                # solo icone piccole (manina, freccia): una foto attaccata al bordo resta com'era
                fuori = [c for c in bordo if c not in dentro                # mai togliere ciò che è già nel riquadro
                         and st_[c, 2] < 0.15 * Wi and st_[c, 3] < 0.15 * Hi]
                if fuori:
                    ink[np.isin(lab_, fuori)] = False
    except ImportError:
        pass
    for ex in exclude or []:
        ex0, ey0, ex1, ey1 = ex[0] - cx0, ex[1] - cy0, ex[2] - cx0, ex[3] - cy0
        ink[max(0, ey0):max(0, ey1), max(0, ex0):max(0, ex1)] = False
        flat[max(0, ey0):max(0, ey1), max(0, ex0):max(0, ex1)] = True
    H, W = ink.shape
    x0, y0, x1, y1 = bx0 - cx0, by0 - cy0, bx1 - cx0, by1 - cy0
    W_full = img.size[0]
    sx, sy = max(8, int(W_full * 0.03)), max(8, int(img.size[1] * 0.03))
    lim_x, lim_y = int(W_full * 0.5), int(img.size[1] * 0.2)
    ox0, oy0, ox1, oy1 = x0, y0, x1, y1
    for _ in range(30):
        changed = False
        strips = {
            "top": (max(0, y0 - sy), y0, x0, x1), "bottom": (y1, min(H, y1 + sy), x0, x1),
            "left": (y0, y1, max(0, x0 - sx), x0), "right": (y0, y1, x1, min(W, x1 + sx)),
        }
        for side, (ya, yb, xa, xb) in strips.items():
            if yb <= ya or xb <= xa:
                continue
            m = ink[ya:yb, xa:xb]
            if m.sum() < 6 or m.mean() > 0.45 or (m | flat[ya:yb, xa:xb]).mean() < 0.9:
                # niente lettere, oppure è una foto/grafica (non sfondo uniforme): non si allarga
                continue
            ys, xs = np.where(m)
            if side == "top" and oy0 - y0 < lim_y:
                y0, changed = ya + int(ys.min()), True
            elif side == "bottom" and y1 - oy1 < lim_y:
                y1, changed = ya + int(ys.max()) + 1, True
            elif side == "left" and ox0 - x0 < lim_x:
                x0, changed = xa + int(xs.min()), True
            elif side == "right" and x1 - ox1 < lim_x:
                x1, changed = xa + int(xs.max()) + 1, True
        if not changed:
            break
    return (x0 + cx0, y0 + cy0, x1 + cx0, y1 + cy0)


def flatten_ghosts(img: Image.Image, blocks: list[dict]) -> Image.Image:
    """Dopo la pulizia di Gemini a volte restano ombre grigie del testo vecchio. Dove il testo sta su
    sfondo uniforme, la zona del blocco si ridipinge col colore pieno dello sfondo."""
    W, H = img.size
    a = np.asarray(img.convert("RGB")).copy()
    boxes = [block_box(bl, W, H) for bl in blocks]
    for box in boxes:
        x0, y0, x1, y1 = box
        gx, gy = int(W * 0.03), int(H * 0.02)
        exp = (max(0, x0 - gx), max(0, y0 - gy), min(W, x1 + gx), min(H, y1 + gy))
        bg = local_background(Image.fromarray(a), exp)
        if bg is None:
            continue
        sub = a[exp[1]:exp[3], exp[0]:exp[2]].astype(np.int16)
        near = np.abs(sub - np.array(bg)).max(axis=2) < 110      # ombre e residui, non elementi grafici forti
        sub[near] = np.array(bg)
        a[exp[1]:exp[3], exp[0]:exp[2]] = sub.astype(np.uint8)
    return Image.fromarray(a)


def _color_mask(a, box, colors, W, H):
    """Lettere di un colore noto (es. nero del fumetto): pixel di quel colore attorno al riquadro, tenendo
    solo i pezzi che toccano il riquadro (così si prendono anche le lettere che escono un po' dal riquadro
    di Claude, ma non i tratti del disegno lontani)."""
    import cv2
    x0, y0, x1, y1 = box
    ex, ey = int(W * 0.06), int(H * 0.015)      # in verticale poco margine: sotto le battute ci sono le teste
    X0, Y0, X1, Y1 = max(0, x0 - ex), max(0, y0 - ey), min(W, x1 + ex), min(H, y1 + ey)
    sub = cv2.cvtColor(a[Y0:Y1, X0:X1], cv2.COLOR_BGR2RGB).astype(np.int16)
    m = np.zeros(sub.shape[:2], bool)
    for c in colors:
        m |= np.abs(sub - np.array(c, np.int16)).max(axis=2) < 75
    m8 = m.astype(np.uint8) * 255
    # il contorno del fumetto ha lo stesso colore delle lettere: i pezzi lunghi e sottili (contorni, codine)
    # o che toccano il bordo della zona di ricerca non sono lettere e restano dove sono
    n0, lab0, st0, _c0 = cv2.connectedComponentsWithStats(m8, connectivity=8)
    bw, bh = max(1, x1 - x0), max(1, y1 - y0)
    sh, sw = m8.shape
    for i in range(1, n0):
        cx_, cy_, cw_, ch_, area_ = st0[i]
        tocca = cx_ <= 0 or cy_ <= 0 or cx_ + cw_ >= sw or cy_ + ch_ >= sh
        grande = cw_ > 0.55 * bw or ch_ > 0.9 * bh or cw_ > 0.3 * W or ch_ > 0.2 * H
        sottile = area_ < 0.22 * cw_ * ch_
        if (tocca and (cw_ > 0.15 * bw or ch_ > 0.5 * bh)) or (grande and sottile):
            m8[lab0 == i] = 0
    m = m8 > 0
    # le lettere vicine si uniscono in parole, così una lettera che esce dal riquadro viene presa con la sua parola
    # righe e parole della stessa battuta si uniscono (anche in verticale), così si cancella tutta la battuta
    joined = cv2.dilate(m8, np.ones((7, 11), np.uint8), iterations=2)
    n, lab = cv2.connectedComponents(joined, connectivity=8)
    core = np.zeros_like(m)
    cx0, cy0 = max(0, x0 - X0), max(0, y0 - Y0)
    core[cy0:max(cy0, y1 - Y0), cx0:max(cx0, x1 - X0)] = True
    lab_keep = None
    keep = set(np.unique(lab[core & (joined > 0)]).tolist()) - {0}
    out = np.zeros((H, W), np.uint8)
    if keep:
        sel = np.isin(lab, list(keep)) & m
        sel = cv2.dilate(sel.astype(np.uint8) * 255, np.ones((5, 5), np.uint8), iterations=2)
        out[Y0:Y1, X0:X1] = sel
    return out


def inpaint_boxes(img: Image.Image, boxes: list[tuple[int, int, int, int]], pad: float = 0.025,
                  colors: list | None = None, texture: bool = True) -> Image.Image:
    """Cancella col codice le scritte dentro i riquadri anche su foto o sfumature (senza Gemini):
    trova i pixel delle lettere confrontando con lo sfondo 'sfocato' e ricostruisce lo sfondo attorno.
    `colors` (per riquadro, facoltativo): colori del testo; se ci sono si cercano le lettere per colore."""
    import cv2
    a = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)
    H, W = a.shape[:2]
    mask = np.zeros((H, W), np.uint8)
    for bi, (x0, y0, x1, y1) in enumerate(boxes):
        cols = (colors or [None] * len(boxes))[bi] if colors and bi < len(colors) else None
        if cols:
            cm = _color_mask(a, (x0, y0, x1, y1), cols, W, H)
            if cm.any():
                mask = np.maximum(mask, cm)
                continue
        px, py = int(W * pad), int(H * pad)
        X0, Y0, X1, Y1 = max(0, x0 - px), max(0, y0 - py), min(W, x1 + px), min(H, y1 + py)
        if X1 - X0 < 4 or Y1 - Y0 < 4:
            continue
        sub = a[Y0:Y1, X0:X1]
        k = int(min(Y1 - Y0, X1 - X0, 151) // 2 * 2 + 1)
        k = max(15, min(k, 101))
        bg = cv2.medianBlur(sub, k)
        diff = np.abs(sub.astype(np.int16) - bg.astype(np.int16)).max(axis=2)
        # righe su fondo quasi uniforme (fasce scure, sfumature): lo sfondo è la mediana della riga,
        # così si prendono per intero anche le lettere grandi dei titoli
        s16 = sub.astype(np.int16)
        q = (sub // 32).astype(np.int32)
        codes = q[..., 0] * 64 + q[..., 1] * 8 + q[..., 2]
        # colore dominante del bordo del riquadro: di solito è lo sfondo dietro le lettere
        border = np.concatenate([codes[0], codes[-1], codes[:, 0], codes[:, -1]])
        bcode = int(np.bincount(border, minlength=512).argmax())
        for yy in range(sub.shape[0]):
            cnt = np.bincount(codes[yy], minlength=512)
            top = int(cnt.argmax())
            if cnt[bcode] >= 0.12 * sub.shape[1]:
                top = bcode                    # le lettere possono occupare quasi tutta la riga: vale lo sfondo del bordo
            elif cnt[top] < 0.3 * sub.shape[1]:
                continue                       # riga di foto/dettagli: resta il metodo sfocato
            sel = codes[yy] == top
            ref = np.median(s16[yy][sel], axis=0)  # colore dominante della riga (lo sfondo dietro le lettere)
            rd = np.abs(s16[yy] - ref).max(axis=1)
            diff[yy] = np.maximum(diff[yy], rd)
        # soglia bassa e allargamento generoso: si prendono anche ombre e aloni attorno alle lettere
        m = (diff > 26).astype(np.uint8) * 255
        m = cv2.dilate(m, np.ones((5, 5), np.uint8), iterations=3)
        mask[Y0:Y1, X0:X1] = np.maximum(mask[Y0:Y1, X0:X1], m)
    if not mask.any():
        return img.convert("RGB")
    out = cv2.inpaint(a, mask, 6, cv2.INPAINT_TELEA)
    out = _liscia_su_carta(a, out, mask)
    if texture:
        out = _retexture(a, out, mask)
    return Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))


def _liscia_su_carta(a: np.ndarray, telea: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Sfondi lisci (carta, cartoncino, sfumature morbide): la ricostruzione TELEA copia nel buco i pixel del
    bordo delle lettere (aloni grigi, puntini chiari) e lascia macchie chiare e scure lungo le righe cancellate
    (8/11, post 87: "rimangono le sfumature dietro lo sfondo"). Lì si riempie con la media dello sfondo vicino,
    scartando aloni e pixel anomali; su foto con dettagli (bordi, oggetti) resta la ricostruzione TELEA."""
    import cv2
    H, W = mask.shape
    af = a.astype(np.float32)
    g = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gm = cv2.cvtColor(cv2.medianBlur(a, 31), cv2.COLOR_BGR2GRAY).astype(np.float32)
    big = cv2.dilate(mask, np.ones((5, 5), np.uint8), iterations=2)
    regolare = np.abs(g - gm) < 18                   # pixel "normali" dello sfondo (non aloni, non dettagli)
    valid = (big == 0) & regolare
    v = valid.astype(np.float32)
    fill = np.zeros_like(af)
    done = np.zeros((H, W), bool)
    for s in (8, 16, 32, 64):
        den = cv2.GaussianBlur(v, (0, 0), s)
        est = cv2.GaussianBlur(af * v[..., None], (0, 0), s) / np.maximum(den, 1e-4)[..., None]
        ok = (den > 0.05) & ~done
        fill[ok] = est[ok]
        done |= ok
    gs = cv2.GaussianBlur(gm, (0, 0), 4)
    grad = np.hypot(cv2.Sobel(gs, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(gs, cv2.CV_32F, 0, 1, ksize=3)) / 8
    out = telea.copy()
    n, lab, st, _ = cv2.connectedComponentsWithStats((big > 0).astype(np.uint8), connectivity=8)
    for k in range(1, n):
        x, y, w, h, _a = st[k]
        r = max(10, int(min(W, H) * 0.012))
        X0, Y0, X1, Y1 = max(0, x - r), max(0, y - r), min(W, x + w + r), min(H, y + h + r)
        comp = lab[Y0:Y1, X0:X1] == k
        ring = (cv2.dilate(comp.astype(np.uint8), np.ones((2 * r + 1, 2 * r + 1), np.uint8)) > 0) \
            & (big[Y0:Y1, X0:X1] == 0)
        if ring.sum() < 50:
            continue
        # sfondo liscio: quasi tutto l'anello attorno è "normale" e il fondo cambia solo piano piano (la carta
        # può schiarirsi da un lato all'altro, ma senza bordi netti come in una foto)
        pend = float(np.percentile(grad[Y0:Y1, X0:X1][ring], 95))
        # anche attorno alle lettere deve esserci solo sfondo: se restano contorni o ombre delle lettere
        # (titoli con bordo chiaro) la media li lascerebbe in vista come lettere "fantasma"
        gap = comp & (mask[Y0:Y1, X0:X1] == 0)
        fondo_gap = float(regolare[Y0:Y1, X0:X1][gap].mean()) if gap.sum() > 30 else 1.0
        if regolare[Y0:Y1, X0:X1][ring].mean() < 0.8 or pend > 0.8 or fondo_gap < 0.8:
            continue
        sel = comp & (mask[Y0:Y1, X0:X1] > 0) & done[Y0:Y1, X0:X1]
        out[Y0:Y1, X0:X1][sel] = np.clip(fill[Y0:Y1, X0:X1][sel], 0, 255).astype(np.uint8)
    return out


def _retexture(orig: np.ndarray, filled: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """La ricostruzione 'liscia' lascia una macchia sfocata su sfondi con texture (tratteggio, grana).
    Si rimette la texture: alla zona riempita si aggiunge il dettaglio fine (alte frequenze) di una zona vicina
    senza testo (sopra o sotto), così il muro tratteggiato resta tratteggiato."""
    import cv2
    H, W = mask.shape
    n, lab, stats, _ = cv2.connectedComponentsWithStats((mask > 0).astype(np.uint8), connectivity=8)
    out = filled.astype(np.float32)
    detail = orig.astype(np.float32) - cv2.GaussianBlur(orig, (0, 0), 3).astype(np.float32)
    for k in range(1, n):
        x, y, w, h, area = stats[k]
        if area < 200:
            continue
        best, best_e = None, None
        vicini = (-h - 4, h + 4, -2 * h - 8, 2 * h + 8, -h // 2 - 4, h // 2 + 4)
        # righe fitte (blocchi di testo uno sotto l'altro): se sopra e sotto c'è altro testo si cerca la grana
        # un po' più lontano, altrimenti la zona resta una macchia liscia senza grana (8/11, post 87)
        lontani = tuple(s * (m * h + 4 * m) for m in (3, 4, 5, 6) for s in (-1, 1))
        for dy in vicini + lontani:
            if best is not None and dy in lontani and dy not in vicini:
                break
            sy = y + dy
            if sy < 0 or sy + h > H:
                continue
            if (mask[sy:sy + h, x:x + w] > 0).mean() > 0.05:
                continue
            d = detail[sy:sy + h, x:x + w]
            strong = (np.abs(d).max(axis=2) > 45).mean()        # contorni netti (linee, capelli): da evitare
            if strong > 0.04:
                continue
            e = float(np.abs(d).mean())
            if best_e is None or e < best_e:
                best, best_e = sy, e
        if best is None:
            continue
        reg = lab[y:y + h, x:x + w] == k
        soft = cv2.GaussianBlur(reg.astype(np.float32), (0, 0), 2)
        tex = np.clip(detail[best:best + h, x:x + w], -30, 30)
        out[y:y + h, x:x + w] += tex * soft[..., None]
    return np.clip(out, 0, 255).astype(np.uint8)


def boxes_on_plain(img: Image.Image, lay, blocks: list[dict], escludi: list | None = None) -> list:
    """Slide su colore pieno: per ogni blocco la casella vera del testo originale (righe misurate e assegnate
    al blocco più vicino), con interlinea e altezza delle lettere. Formato come try_local_clean.
    `escludi`: riquadri dei marchi della pagina di origine (avatar + nome in stile tweet): non sono testo, e se
    finissero nella casella del titolo lo farebbero salire dove stava l'intestazione."""
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    H, W, _ = a.shape
    ink = np.abs(a - np.array(lay.bg)).max(axis=2) > 70
    ink[int(H * 0.9):] = False                       # fascia bassa: marchi, non testo
    for (x0, y0, x1, y1) in escludi or []:
        px, py = int(W * 0.01), int(H * 0.01)
        ya, yb = max(0, y0 - py), min(H, y1 + py)
        # il riquadro stimato può tagliare il nome lungo della pagina: si allarga finché la scritta continua
        cols = ink[ya:yb].any(axis=0)
        gap = int(W * 0.06)
        xa, xb = max(0, x0 - px), min(W, x1 + px)
        while xb < W and cols[xb:min(W, xb + gap)].any():
            xb = xb + int(np.where(cols[xb:min(W, xb + gap)])[0].max()) + 1
        while xa > 0 and cols[max(0, xa - gap):xa].any():
            xa = max(0, xa - gap) + int(np.where(cols[max(0, xa - gap):xa])[0].min())
        ink[ya:yb, xa:xb] = False
    rows = [r for r in _runs(ink.sum(axis=1) >= 2, min_gap=1) if r[1] - r[0] >= 5]
    bbs = [block_box(b, W, H) for b in blocks]
    groups = [[] for _ in blocks]
    for r in rows:
        cy = (r[0] + r[1]) / 2
        d = [0 if b[1] <= cy <= b[3] else min(abs(cy - b[1]), abs(cy - b[3])) for b in bbs]
        k = int(np.argmin(d))
        if d[k] < H * 0.12:
            groups[k].append(r)
    out = []
    for b, g in zip(bbs, groups):
        if not g:
            out.append((b, None, None))
            continue
        y0, y1 = g[0][0], g[-1][1]
        cols = np.where(ink[y0:y1 + 1].any(axis=0))[0]
        box = (int(cols.min()), int(y0), int(cols.max()), int(y1))
        pitch = float(np.median(np.diff([r[0] for r in g]))) if len(g) >= 2 else None
        line_h = float(np.median([r[1] - r[0] + 1 for r in g]))
        out.append((box, pitch, line_h))
    # blocchi allineati a sinistra quasi sullo stesso margine: stesso margine esatto
    lefts = [b[0][0] for b, bl in zip(out, blocks) if (bl.get("allineamento") or "left") == "left"]
    if len(lefts) >= 2 and max(lefts) - min(lefts) < W * 0.04:
        m = min(lefts)
        out = [((m, b[0][1], b[0][2], b[0][3]), b[1], b[2]) if (bl.get("allineamento") or "left") == "left" else b
               for b, bl in zip(out, blocks)]
    return out


def dark_fade(img: Image.Image, original: Image.Image, boxes: list) -> Image.Image:
    """Testo su una fascia scura che sfuma nella foto (copertine): invece di ricostruire la foto dietro le lettere,
    si ridisegna la fascia scura con una sfumatura morbida verso l'alto, un po' più alta del testo nuovo.
    Si applica solo se dietro il testo originale lo sfondo era già scuro."""
    W, H = img.size
    if not boxes:
        return img
    top = min(b[1] for b in boxes)
    bot = max(b[3] for b in boxes)
    g = np.asarray(original.convert("L")).astype(np.int16)
    band = g[max(0, top):min(H, bot)]
    if band.size == 0:
        return img
    dark = band[band < 90]
    if dark.size < band.size * 0.5:
        return img                                   # dietro il testo non c'è una fascia scura
    rgb = np.asarray(original.convert("RGB")).astype(np.int16)[max(0, top):min(H, bot)]
    col = np.median(rgb[band < 90], axis=0)
    a = np.asarray(img.convert("RGB")).astype(np.float32)
    y = np.arange(H, dtype=np.float32)[:, None]
    # la fascia piena parte un po' sopra la prima riga: la prima riga non deve toccare il bordo della fascia
    # (19/11, post 149: "la prima riga termina precisa con lo sfondo nero dietro, lascia un pelino di spazio")
    margine = H * 0.035
    start, full = top - margine - H * 0.24, top - margine   # sfumatura lunga: nessun bordo netto sulla foto
    alpha = np.clip((y - start) / max(1.0, full - start), 0, 1)
    if bot < H * 0.8:                                # fascia in mezzo alla slide: sfuma anche sotto
        end0, end1 = bot + H * 0.02, bot + H * 0.14
        alpha = np.minimum(alpha, np.clip((end1 - y) / max(1.0, end1 - end0), 0, 1))
    alpha = alpha ** 1.3
    alpha = np.broadcast_to(alpha, (H, W)).copy()
    # sopra il testo si scurisce SOLO ciò che nell'originale era già scuro: elementi chiari o colorati
    # (badge col numero, foto) restano intatti; dentro la fascia del testo invece tutto diventa fascia piena
    # luminosità dell'immagine GIÀ ripulita: con l'originale i marchi cancellati (avatar, @handle) restavano
    # "esclusi" dalla sfumatura e ricomparivano come un'ombra chiara (7/11, @themasculinecreed)
    lum = np.asarray(img.convert("L")).astype(np.float32)
    dark_w = np.clip((140 - lum) / 90, 0, 1)
    above = np.arange(H)[:, None] < top - margine
    alpha = np.where(above, np.minimum(alpha, dark_w), alpha)
    a = a * (1 - alpha[..., None]) + col[None, None, :] * alpha[..., None]
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def ink_boxes(img: Image.Image, blocks: list[dict]) -> list:
    """Caselle precise del testo originale di ogni blocco, cercando le lettere per colore attorno al riquadro di
    Claude (per quando lo sfondo viene ricostruito da zero e non si può confrontare 'prima e dopo')."""
    import cv2
    a = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)
    rgb = np.asarray(img.convert("RGB")).astype(np.int16)
    H, W = a.shape[:2]
    claude = [block_box(bl, W, H) for bl in blocks]
    out = []
    for i, bl in enumerate(blocks):
        box = claude[i]
        cols = [c for c in (_hex(bl.get("colore")), _hex(bl.get("colore_evidenziato")) if bl.get("colore_evidenziato") else None) if c]
        m = _color_mask(a, box, cols, W, H) > 0
        # i pixel più vicini al riquadro di un altro blocco appartengono a quello
        for j, ob in enumerate(claude):
            if j == i:
                continue
            ys_, xs_ = np.nonzero(m)
            if not len(xs_):
                break
            d_me = np.maximum(np.maximum(box[0] - xs_, xs_ - box[2]), 0) + np.maximum(np.maximum(box[1] - ys_, ys_ - box[3]), 0)
            d_ot = np.maximum(np.maximum(ob[0] - xs_, xs_ - ob[2]), 0) + np.maximum(np.maximum(ob[1] - ys_, ys_ - ob[3]), 0)
            far = d_ot < d_me
            m[ys_[far], xs_[far]] = False
        ink = np.zeros((H, W), bool)
        for c in cols:
            ink |= np.abs(rgb - np.array(c)).max(axis=2) < 75
        ink &= m
        near = np.zeros((H, W), bool)                 # solo attorno al riquadro di Claude (non i tratti del disegno)
        ex, ey = int(W * 0.03), int(H * 0.012)
        near[max(0, box[1] - ey):min(H, box[3] + ey), max(0, box[0] - ex):min(W, box[2] + ex)] = True
        ink &= near
        # righe di testo vere: abbastanza inchiostro in orizzontale
        rowsum = ink.sum(axis=1)
        ink[rowsum < max(4, int((box[2] - box[0]) * 0.03))] = False
        ys, xs = np.nonzero(ink)
        if len(xs) < 30:
            out.append((box, None, None))
            continue
        tight = (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))
        rows = [r for r in _runs(ink.sum(axis=1)[tight[1]:tight[3] + 1] >= 3, min_gap=2) if r[1] - r[0] >= 6]
        pitch = float(np.median(np.diff([r[0] for r in rows]))) if len(rows) >= 2 else None
        line_h = float(np.median([r[1] - r[0] + 1 for r in rows])) if rows else None
        n_orig = max(1, len([x for x in (bl.get("testo") or "").split("\n") if x.strip()]))
        if len(rows) < min(n_orig, 2):            # righe attaccate: misure non affidabili, conta solo la casella
            pitch = line_h = None
        out.append((tight, pitch, line_h))
    return out


def other_marks(slide: dict, W: int, H: int) -> list:
    return [block_box(r, W, H) for r in (slide.get("altri_marchi") or []) if r.get("w") and r.get("h")]


def wm_box(slide: dict, W: int, H: int):
    r = slide.get("watermark_riquadro") or {}
    if not r or not r.get("w") or not r.get("h"):
        return None
    return block_box(r, W, H)


def block_box(bl: dict, W: int, H: int) -> tuple[int, int, int, int]:
    return (int(bl["x"] / 1000 * W), int(bl["y"] / 1000 * H),
            int((bl["x"] + bl["w"]) / 1000 * W), int((bl["y"] + bl["h"]) / 1000 * H))


def try_local_clean(original: Image.Image, blocks: list[dict]):
    """Pulisce col codice tutti i blocchi se ognuno sta su uno sfondo uniforme. Altrimenti None (serve Gemini)."""
    img, W, H = original, *original.size
    all_boxes = [block_box(bl, W, H) for bl in blocks]
    bgs = []
    for i in range(len(all_boxes)):
        others = [b for j, b in enumerate(all_boxes) if j != i]
        found = None
        # le misure di Claude sono approssimative: si allarga il riquadro a piccoli passi finché attorno c'è solo sfondo
        for grow in (0, 0.01, 0.02, 0.035, 0.05):
            x0, y0, x1, y1 = all_boxes[i]
            gx, gy = int(W * grow), int(H * grow)
            cand = (max(0, x0 - gx), max(0, y0 - gy), min(W, x1 + gx), min(H, y1 + gy))
            bg = local_background(img, cand, others)
            if bg is not None:
                found = (cand, bg)
                break
        if not found:
            return None
        others_now = [b for j, b in enumerate(all_boxes) if j != i]
        all_boxes[i] = expand_to_ink(img, found[0], found[1], others_now)
        if _testo_oltre(img, all_boxes[i], found[1], blocks[i].get("_colore_orig") or blocks[i].get("colore"),
                        others_now):
            # 16/12 (cover "6 TOUCHING HACKS": metà titolo restava sulla foto): il testo esce dal riquadro su una
            # zona non uniforme, dove il codice non può cancellarlo bene -> pulizia con l'immagine (AI)
            log.info("Pulizia col codice scartata: il testo originale continua sulla foto fuori dal riquadro")
            return None
        bgs.append(found[1])
    boxes = []
    for i, (box, bg) in enumerate(zip(all_boxes, bgs)):
        erase_local.last_line_h = None
        img, tight, pitch = erase_local(img, box, bg, [b for j, b in enumerate(all_boxes) if j != i])
        boxes.append((tight, pitch, erase_local.last_line_h))      # altezza delle lettere dell'originale
    return img, boxes


def _metrics_from_diff(original: Image.Image, cleaned: Image.Image, box) -> tuple[float | None, float | None]:
    """Interlinea e altezza delle lettere del testo originale, dove l'immagine pulita differisce dall'originale."""
    x0, y0, x1, y1 = [int(v) for v in box]
    if x1 - x0 < 10 or y1 - y0 < 10:
        return None, None
    a = np.asarray(original.crop((x0, y0, x1, y1)).convert("RGB"), np.int16)
    b = np.asarray(cleaned.crop((x0, y0, x1, y1)).convert("RGB"), np.int16)
    m = np.abs(a - b).max(axis=2) > 60
    rows = [r for r in _runs(m.sum(axis=1) >= max(4, int(m.shape[1] * 0.025)), min_gap=2) if r[1] - r[0] >= 6]
    if not rows:
        return None, None
    line_h = float(np.median([r[1] - r[0] + 1 for r in rows]))
    pitch = float(np.median(np.diff([r[0] for r in rows]))) if len(rows) >= 2 else None
    return pitch, line_h


def render_blocks(cleaned: Image.Image, original: Image.Image, blocks: list[dict],
                  placements: list | None = None, boxes: list | None = None) -> Image.Image:
    """Scrive i blocchi di testo italiano sull'immagine ripulita, nei riquadri del testo originale.
    `boxes` = riquadri già precisi (pulizia col codice); altrimenti si affinano confrontando con l'originale.

    26/11 (Gabriele: "in un elenco di 10 cose non c'è un punto enorme e uno microscopico"): i blocchi che
    nell'originale avevano la stessa grandezza (stesso carattere, grandezza di partenza entro il 20%) escono con
    la stessa grandezza. Prima si cerca la grandezza tipica del gruppo; un blocco che non ci sta può allungarsi
    in basso nello spazio libero invece di rimpicciolirsi; poi tutto il gruppo prende la grandezza più piccola
    rimasta, così nessuno esce dalla sua casella."""
    if boxes is None:
        # i riquadri si affinano una volta sola, poi si riusano nei passaggi successivi
        boxes = []
        for bl in blocks:
            box, _c = refine_box(original, cleaned, block_box(bl, *cleaned.size))
            pitch, line_h = _metrics_from_diff(original, cleaned, box)
            boxes.append((box, pitch, line_h, _c))
        misurati = True
    else:
        misurati = False
    if len(blocks) < 2:
        return _render_blocks_once(cleaned, original, blocks, placements, boxes, misurati=misurati)
    info: dict = {}
    _render_blocks_once(cleaned, original, blocks, None, boxes, info=info, misurati=misurati)
    gruppi: list[list[int]] = []
    colori = {i: (blocks[i].get("colore") or "").upper() for i in info}
    for i, (car, st, sz) in info.items():
        for g in gruppi:
            c0, s0, _ = info[g[0]]
            # stesso ruolo = stesso carattere, stesso colore (un titoletto rosso non è un punto dell'elenco)
            # e grandezza di partenza simile
            if c0 == car and colori[g[0]] == colori[i] and abs(st - s0) <= 0.35 * max(st, s0):
                g.append(i)
                break
        else:
            gruppi.append([i])
    # 31/12 (Gabriele: "vedi come impagina male", due punti di un elenco con grandezza, interlinea e margine
    # diversi): nello stesso gruppo anche la stessa INTERLINEA e lo stesso MARGINE SINISTRO per i blocchi a sinistra
    if boxes:
        boxes = list(boxes)
        for g in gruppi:
            if len(g) < 2:
                continue
            rapporti = sorted(boxes[i][1] / boxes[i][2] for i in g
                              if len(boxes[i]) > 2 and boxes[i][1] and boxes[i][2])
            r = rapporti[len(rapporti) // 2] if rapporti else None
            sx = [i for i in g if (blocks[i].get("allineamento") or "left") == "left"]
            x_min = min(boxes[i][0][0] for i in sx) if len(sx) >= 2 else None
            for i in g:
                e = list(boxes[i])
                if r and len(e) > 2 and e[2]:
                    e[1] = e[2] * r
                if x_min is not None and i in sx:
                    b = e[0]
                    e[0] = (x_min, b[1], b[2], b[3])
                boxes[i] = tuple(e)
    cap, grow = {}, set()
    for g in gruppi:
        if len(g) < 2:
            continue
        sizes = sorted(info[i][2] for i in g)
        tipica = sizes[len(sizes) // 2]
        for i in g:
            cap[i] = tipica
            # le battute dei fumetti stanno nella loro nuvoletta: non si allungano
            if info[i][2] < tipica and info[i][0] != "fumetto":
                grow.add(i)
    if not cap:
        return _render_blocks_once(cleaned, original, blocks, placements, boxes, misurati=misurati)
    info2: dict = {}
    _render_blocks_once(cleaned, original, blocks, None, boxes, info=info2, cap=cap, grow=grow, misurati=misurati)
    for g in gruppi:
        if len(g) < 2:
            continue
        sz2 = [info2[i][2] for i in g if i in info2]
        u = min(sz2)
        # tutti uguali solo se il più piccolo non è molto sotto gli altri: non si rimpiccioliscono i blocchi
        # buoni per colpa di uno che non ci sta (quello resta il più grande possibile)
        if u >= 0.85 * max(sz2):
            for i in g:
                cap[i] = u
    return _render_blocks_once(cleaned, original, blocks, placements, boxes, cap=cap, grow=grow, misurati=misurati)


def _render_blocks_once(cleaned: Image.Image, original: Image.Image, blocks: list[dict],
                        placements: list | None = None, boxes: list | None = None, info: dict | None = None,
                        cap: dict | None = None, grow: set | None = None, misurati: bool = False) -> Image.Image:
    out = cleaned.copy()
    W, H = out.size
    draw0 = ImageDraw.Draw(out)
    all_bb = [block_box(b, W, H) for b in blocks]
    for idx, bl in enumerate(blocks):
        # 23/12 (post 331): le emoji dell'originale (😈 prima del sottotitolo) si disegnano anche qui, come
        # nelle slide di solo testo; senza emoji disegnabili tutto resta come prima
        text, mappa = _segnaposto_emoji(bl.get("testo") or "")
        draw = _DrawEmoji(draw0, mappa) if mappa else draw0
        if not text.strip():
            continue
        if bl.get("maiuscolo"):
            text = text.upper()
        pitch, line_h = None, None
        if boxes:
            entry, color = boxes[idx], None
            box, pitch = entry[0], entry[1]
            line_h = entry[2] if len(entry) > 2 else None
            if misurati:
                color = entry[3] if len(entry) > 3 else None
        else:
            box, color = refine_box(original, cleaned, block_box(bl, W, H))
            pitch, line_h = _metrics_from_diff(original, cleaned, box)
        # con parole di due colori (es. nere e rosse) il colore misurato sarebbe una via di mezzo: vale quello di Claude
        color = _hex(bl.get("colore")) if ((boxes and not misurati) or not color or bl.get("colore_evidenziato")) else color
        hl_color = _hex(bl.get("colore_evidenziato")) if bl.get("colore_evidenziato") else color
        bw, bh = max(40, box[2] - box[0]), max(20, box[3] - box[1])
        # spazio in larghezza: l'italiano è più lungo dell'inglese. Invece di rimpicciolire o andare a capo
        # più volte, le righe possono allungarsi fino al margine simmetrico a quello di partenza
        al0 = bl.get("allineamento", "left")
        sx = int(W * SAFE_X)
        # il testo resta sempre dentro la zona sicura di Instagram (margini laterali minimi)
        box = (max(box[0], sx), box[1], min(box[2], W - sx), box[3])
        bw = max(40, box[2] - box[0])
        # limiti dati dagli ALTRI blocchi sulla stessa altezza (es. due battute di fumetto affiancate):
        # le righe possono allungarsi solo fino a poco prima del blocco vicino
        gap = int(W * 0.03)
        lim_l, lim_r = sx, W - sx
        me = all_bb[idx]
        mcx = (me[0] + me[2]) / 2
        for j, ob in enumerate(all_bb):
            ov = min(ob[3], me[3]) - max(ob[1], me[1])
            hov = min(ob[2], me[2]) - max(ob[0], me[0])
            if j == idx or ov < 0.3 * min(ob[3] - ob[1], me[3] - me[1]) or hov > 0.2 * min(ob[2] - ob[0], me[2] - me[0]):
                continue                      # affiancati solo se stessa altezza e uno a fianco dell'altro
            ocx = (ob[0] + ob[2]) / 2
            if ocx > mcx:                     # blocco alla mia destra: non lo supero
                lim_r = min(lim_r, max(ob[0] - gap, me[0] + int(W * 0.15)))
            else:                             # blocco alla mia sinistra
                lim_l = max(lim_l, min(ob[2] + gap, me[2] - int(W * 0.15)))
        # il riquadro misurato non può invadere il blocco vicino (le lettere dei due blocchi a volte si toccano)
        box = (max(box[0], lim_l if lim_l < box[2] - 40 else box[0]), box[1],
               min(box[2], lim_r if lim_r > box[0] + 40 else box[2]), box[3])
        bw = max(40, box[2] - box[0])
        # la casella non può scendere sul blocco successivo (es. titolo grande con sottotitolo piccolo sotto)
        for j, ob in enumerate(all_bb):
            if j == idx or ob[1] <= all_bb[idx][1] or ob[2] < box[0] or ob[0] > box[2]:
                continue
            if ob[1] < box[3] + int(H * 0.005):
                box = (box[0], box[1], box[2], max(box[1] + 20, ob[1] - int(H * 0.008)))
                bh = box[3] - box[1]
        if grow and idx in grow:
            # stessa grandezza del gruppo: la casella si allunga in basso nello spazio libero, fino al blocco
            # successivo o al margine sicuro, invece di rimpicciolire il testo
            fondo = H - int(H * max(0.05, SAFE_Y))
            for j, ob in enumerate(all_bb):
                if j != idx and ob[1] > all_bb[idx][1] and not (ob[2] < box[0] or ob[0] > box[2]):
                    fondo = min(fondo, ob[1] - int(H * 0.012))
            if fondo > box[3]:
                box = (box[0], box[1], box[2], fondo)
                bh = box[3] - box[1]
        # CASELLA DI TESTO: il testo italiano sta nello stesso riquadro occupato dall'originale.
        # Le righe si ridistribuiscono liberamente, ma non si esce mai dalla casella.
        max_w = int(bw * 1.02)
        car0 = bl.get("carattere") or "normale"
        if car0 != "fumetto":
            # titoli e testi su foto/fasce: le righe possono allungarsi fino al margine simmetrico
            # (l'italiano è più lungo: così resta grande come l'originale), ma mai oltre un blocco vicino
            if al0 == "left":
                wide = min(W - box[0] - max(box[0], sx), lim_r - box[0])
            elif al0 == "right":
                wide = min(box[2] - max(W - box[2], sx), box[2] - lim_l)
            else:
                half = min((box[0] + box[2]) / 2 - lim_l, lim_r - (box[0] + box[2]) / 2)
                wide = min(W - 2 * max(min(box[0], W - box[2]), sx), 2 * half)
            max_w = int(max(max_w, min(wide, W - 2 * sx)))
        # la casella si accorcia se esce dalla zona sicura in alto o in basso (il testo si rimpicciolisce
        # invece di essere spinto giù sopra i personaggi)
        top_eff, bot_eff = max(box[1], int(H * SAFE_Y)), min(box[3], H - int(H * SAFE_Y))
        if bot_eff - top_eff > 30:
            box = (box[0], top_eff, box[2], bot_eff)
            bh = box[3] - box[1]
        car = bl.get("carattere") or "normale"
        weight = car if car in ("titolo", "stretto", "fumetto") else (bl.get("peso") or "regular")
        paras = _tokens(text)
        ratio = 1.15 if car in ("titolo", "stretto", "fumetto") else 1.25   # spazio per gli accenti sulle maiuscole
        size, best = max(14, int(bh)), None
        if pitch:                                   # mai più grande dell'originale
            size = min(size, int(pitch / ratio * 1.02))
        if pitch and line_h and pitch < line_h * 1.02:
            # 25/11 (post 181, "le scritte in alto non si leggono"): un'interlinea più piccola dell'altezza delle
            # lettere è impossibile, è una misura sbagliata (es. riga corta "1." sopra il titolo). Prima il
            # testo veniva rimpicciolito fino a 22 px; ora si usa un'interlinea normale per quelle lettere.
            pitch = line_h * 1.15
        if pitch and line_h:
            # stessa altezza delle lettere e stessa interlinea dell'originale (titoli grandi e serrati)
            sample = "HÀ" if text.replace("[[", "").replace("]]", "").isupper() else "Hg"
            for cand in range(14, 400):
                bb = _font(weight, cand).getbbox(sample.replace("À", ""))
                if bb[3] - bb[1] >= line_h * 0.97:
                    size = cand
                    break
            ratio = float(np.clip(pitch / max(size, 1), 1.02, 1.6))
            size = min(size, int(pitch / 1.02))      # mai più grande di quanto permette l'interlinea originale
        start = size
        partenza = size
        if cap and idx in cap:
            start = min(start, cap[idx]) if not (grow and idx in grow) else cap[idx]
        flat = [[[w for r in rows for w in r]] for rows in paras]

        minimo = int(W * MIN_CORPO)
        start = max(start, minimo)

        def fit(p_):
            sz = start
            primo = None                 # 23/12: la prima grandezza che ci sta, se il suo a capo non è pulito
            while sz >= int(W * 0.028):
                f_, b_ = _font(weight, sz), _font(_bold_weight(weight), sz)
                lh_ = int(sz * ratio)
                cand = _layout(draw, p_, f_, int(max_w), b_)
                tot = sum(int(sz * 0.6) if ln is None else lh_ for ln in cand)
                if tot - lh_ + sz * 0.95 <= bh * 1.04 and \
                        max((_line_w(draw, ln, f_, b_) for ln in cand if ln), default=0) <= max_w:
                    pulito = not problemi_a_capo([" ".join(w for w, _ in ln) if ln else "" for ln in cand])
                    if pulito or sz <= minimo:
                        return (f_, b_, cand, lh_, tot)
                    primo = primo or (f_, b_, cand, lh_, tot)
                    if sz <= primo[0].size * 0.85:      # più piccolo di così no: si tiene la prima
                        return primo
                    sz = max(minimo, sz - (1 if sz < 40 else 2))
                    continue
                if primo:
                    return primo
                if sz <= minimo:      # al minimo non si scende più: il testo può occupare più spazio...
                    if tot - lh_ + sz * 0.95 <= H * 0.9 or sz <= int(W * 0.028):
                        return (f_, b_, cand, lh_, tot)
                    sz -= 1           # ...ma mai fuori dalla slide (Gabriele 11/12): ultima difesa sotto il minimo
                    continue
                sz = max(minimo, sz - (1 if sz < 40 else 2))
            return None
        # prima gli a capo dell'originale (elenchi, frasi brevi una per riga); le parole si ridistribuiscono
        # solo se così il testo verrebbe molto più piccolo
        keep_breaks = fit(paras)
        reflow = fit(flat) if any(len(rows) > 1 for rows in paras) else None
        best = keep_breaks
        if reflow and (not keep_breaks or reflow[0].size > keep_breaks[0].size * 1.2):
            best = reflow
        elif reflow and keep_breaks and pitch and reflow[0].size >= keep_breaks[0].size * 0.95:
            # l'italiano è andato a capo più volte dell'originale (es. 3 righe al posto di 2): se a grandezza
            # uguale ci sta nelle righe dell'originale, si torna a quelle (resta nello spazio, es. sulla fascia scura)
            n_orig = max(1, round((bh + pitch * 0.3) / pitch))
            n_keep = sum(1 for ln in keep_breaks[2] if ln)
            n_flow = sum(1 for ln in reflow[2] if ln)
            if n_keep > n_orig and n_flow <= n_orig:
                best = reflow
        if not best:
            font, bfont = _font(weight, minimo), _font(_bold_weight(weight), minimo)
            lines = _layout(draw, paras, font, bw, bfont)
            best = (font, bfont, lines, int(minimo * ratio), len(lines) * int(minimo * ratio))
        font, bfont, lines, lh, total = best
        if info is not None:
            info[idx] = (car, partenza, font.size)
        # dove cadono davvero le lettere rispetto al punto di scrittura (cambia da un font all'altro)
        first = next((ln for ln in lines if ln), None)
        last = next((ln for ln in reversed(lines) if ln), None)
        top_off = font.getbbox(" ".join(w for w, _ in first))[1] if first else 0
        bot_off = font.getbbox(" ".join(w for w, _ in last))[3] if last else font.size
        real_h = (total - lh) + bot_off - top_off
        y = box[1] + (bh - real_h) / 2 - top_off
        margin = int(H * max(0.05, SAFE_Y))
        if y + (total - lh) + bot_off > H - margin:            # mai attaccato al bordo in basso
            y = H - margin - (total - lh) - bot_off
        if y + top_off < margin:
            y = margin - top_off
        space = draw.textlength(" ", font=font)
        al = bl.get("allineamento", "left")
        x_left = box[0]
        shared_left = any(j != idx and (blocks[j].get("allineamento") or "left") == "left"
                          and abs(all_bb[j][0] - all_bb[idx][0]) < W * 0.04 for j in range(len(blocks)))
        if al == "left" and not shared_left and abs((box[0] + box[2]) / 2 - W / 2) < W * 0.045 \
                and (box[2] - box[0]) < W * 0.75:       # un blocco largo quanto la slide è allineato a sinistra, non centrato
            # blocco centrato nella slide: resta centrato anche se le righe italiane hanno lunghezza diversa
            widest = max((_line_w(draw, ln, font, bfont) for ln in lines if ln), default=0)
            x_left = int((W - widest) / 2)
        for ln in lines:
            if ln is None:
                y += int(font.size * 0.6)
                continue
            tw = _line_w(draw, ln, font, bfont)
            cx = (box[0] + box[2]) / 2
            if abs(cx - W / 2) < W * 0.05:
                cx = W / 2                                 # testo centrato nella slide: centro esatto
            x = x_left if al == "left" else (box[2] - tw if al == "right" else cx - tw / 2)
            x = min(max(x, sx), W - sx - tw) if tw <= W - 2 * sx else sx      # mai fuori dalla slide
            runs = []
            for w, fl in ln:
                c = hl_color if fl & 1 else color
                f = _wfont(font, bfont, fl)
                _scrivi_riga(out, draw0, (x, y), w, f, c, mappa)
                runs.append((testo_canva(w, mappa), c, bool(fl & 2)))
                x += draw.textlength(w, font=f) + space
            if placements is not None:
                x_start = x_left if al == "left" else (box[2] - tw if al == "right" else cx - tw / 2)
                x_start = min(max(x_start, sx), W - sx - tw) if tw <= W - 2 * sx else sx
                placements.append({"testo": testo_canva(" ".join(w for w, _ in ln), mappa), "x": float(x_start), "y": float(y),
                                   "size": font.size, "weight": weight, "color": color,
                                   "runs": [[w, list(c), b] for w, c, b in runs]})
            y += lh
    return out


def colori_veri(img: Image.Image, lay, blocks: list[dict], boxes: list) -> None:
    """Slide su colore pieno: il colore del testo si MISURA sull'originale, non si prende dalla stima di Claude
    (Gabriele, 6/11: un titolo bianco era uscito dorato). Le parole evidenziate [[ ]] restano solo se quel colore
    c'è davvero tra le lettere dell'originale; altrimenti si tolgono i segni e tutto prende il colore misurato."""
    import re
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    H, W, _ = a.shape
    for bl, entry in zip(blocks, boxes):
        x0, y0, x1, y1 = entry[0]
        sub = a[max(0, y0):min(H, y1 + 1), max(0, x0):min(W, x1 + 1)].reshape(-1, 3)
        if not len(sub):
            continue
        d = np.abs(sub - np.array(lay.bg)).max(axis=1)
        forte = sub[d > max(90, int(d.max() * 0.7))] if d.max() > 0 else sub[:0]
        if len(forte) < 30:
            continue
        hl = bl.get("colore_evidenziato")
        if hl:
            c = np.array(_hex(hl))
            vicini = (np.abs(forte - c).max(axis=1) < 60).mean()
            if vicini >= 0.04:
                # due colori davvero: il colore "normale" è quello delle lettere lontane dall'evidenziato
                resto = forte[np.abs(forte - c).max(axis=1) >= 60]
                if len(resto) >= 30:
                    bl["colore"] = "#%02X%02X%02X" % tuple(int(v) for v in np.median(resto, axis=0))
                continue
            bl["testo"] = re.sub(r"\[\[|\]\]", "", bl.get("testo") or "")
            bl["colore_evidenziato"] = ""
        bl["colore"] = "#%02X%02X%02X" % tuple(int(v) for v in np.median(forte, axis=0))


def allarga_marchio(img: Image.Image, box: tuple, evita: list | None = None) -> tuple:
    """Riquadro del marchio dell'altra pagina allargato alla scritta che continua fuori dalla stima di Claude
    (es. "@themasculinecreed" più largo dell'avatar sopra: 7/11 ne restava metà). Si cercano, nelle righe del
    marchio e poco sotto, i pixel che staccano dallo sfondo locale; ci si allarga finché la scritta continua.
    `evita`: caselle del testo da non toccare (il riquadro non scende fin lì)."""
    a = np.asarray(img.convert("L")).astype(np.int16)
    H, W = a.shape
    x0, y0, x1, y1 = [int(v) for v in box]
    giu = y1 + int(H * 0.035)
    for b in evita or []:
        if b[0] < x1 + W * 0.3 and b[2] > x0 - W * 0.3 and b[1] >= y0:
            giu = min(giu, int(b[1]) - 4)
    ya, yb = max(0, y0), max(min(H, giu), y1)
    fascia = a[ya:yb]
    if fascia.size == 0:
        return box
    fondo = np.median(fascia, axis=0)
    segno = np.abs(fascia - np.median(fondo)) > 60
    cols = segno.sum(axis=0) >= 2
    gap = int(W * 0.035)
    xa, xb = max(0, x0), min(W, x1)
    while xb < W and cols[xb:min(W, xb + gap)].any():
        xb = xb + int(np.where(cols[xb:min(W, xb + gap)])[0].max()) + 1
    while xa > 0 and cols[max(0, xa - gap):xa].any():
        xa = max(0, xa - gap) + int(np.where(cols[max(0, xa - gap):xa])[0].min())
    righe = np.where(segno[:, xa:xb].sum(axis=1) >= 2)[0]
    yb2 = ya + int(righe.max()) + 3 if len(righe) else y1
    # margine: le scritte sottili lasciano un'ombra se il riquadro le taglia appena
    py, px = int(H * 0.012), int(W * 0.01)
    return (max(0, xa - px), max(0, y0 - py), min(W, xb + px), min(max(y1, yb2) + py, max(yb, y1)))


def estendi_su_testo(img: Image.Image, box: tuple[int, int, int, int], colors: list,
                     soglia: float = 0.03) -> tuple[int, int, int, int]:
    """Allarga il riquadro in alto e in basso finché le righe appena fuori contengono ancora lettere del colore del
    testo (11/11: Claude misurava la prima riga troppo in basso e ne restavano le punte sopra la fascia nera)."""
    if not colors:
        return box
    import numpy as np
    x0, y0, x1, y1 = box
    W, H = img.size
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    lim = max(4, min(int(0.04 * H), int(0.15 * (y1 - y0))))

    def riga_testo(y: int) -> bool:
        r = a[y, max(0, x0):min(W, x1)]
        hit = np.zeros(r.shape[0], bool)
        for c in colors:
            hit |= np.abs(r - np.array(c[:3], np.int16)).sum(1) < 90
        return hit.mean() > soglia

    def spingi(y: int, passo: int, fine: int) -> int:
        ultimo, vuote = y, 0
        yy = y + passo
        while 0 <= yy < H and abs(yy - y) <= lim and vuote < 3:
            if riga_testo(yy):
                ultimo, vuote = yy, 0
            else:
                vuote += 1
            yy += passo
        return ultimo

    return (x0, spingi(y0, -1, 0), x1, spingi(y1 - 1, 1, H) + 1)


def centra_testo(img: Image.Image, sfondo: Image.Image, righe_canva: list | None = None) -> Image.Image:
    """31/12 (Gabriele: "metti tutti i post ben centrati"): sulle slide di solo testo il blocco di testo si
    sposta al centro della slide, con margini uguali a destra e a sinistra e spazio uguale sopra e sotto.
    Le righe restano allineate fra loro come erano. Il testo si riconosce confrontando la slide con il suo
    sfondo senza testo (il logo è in tutti e due, quindi non si muove)."""
    if sfondo is None or sfondo.size != img.size:
        return img
    W, H = img.size
    a = np.asarray(img.convert("RGB"), dtype=np.int16)
    b = np.asarray(sfondo.convert("RGB"), dtype=np.int16)
    diff = np.abs(a - b).max(axis=2) > 40
    righe, colonne = np.where(diff.sum(axis=1) >= 2)[0], np.where(diff.sum(axis=0) >= 2)[0]
    if len(righe) < 5 or len(colonne) < 5:
        return img
    x0, x1, y0, y1 = int(colonne[0]), int(colonne[-1]) + 1, int(righe[0]), int(righe[-1]) + 1
    bw, bh = x1 - x0, y1 - y0
    nx = (W - bw) // 2
    ny = (H - bh) // 2 if bh < 0.8 * H else y0
    ny = max(int(H * SAFE_Y), min(ny, int(H * 0.88) - bh)) if bh < 0.8 * H else ny
    # cose ferme sullo sfondo (logo, avatar e nome stile tweet, disegni): il testo spostato non deve toccarle
    med = np.median(b.reshape(-1, 3), axis=0)
    fermi = np.abs(b - med).max(axis=2) > 60
    fermi = np.asarray(Image.fromarray((fermi * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(25))) > 0
    ys, xs = np.where(diff)

    def libero(dx_, dy_):
        yy, xx = ys + dy_, xs + dx_
        dentro = (yy >= 0) & (yy < H) & (xx >= 0) & (xx < W)
        return dentro.all() and not fermi[yy, xx].any()

    dx, dy = nx - x0, ny - y0
    if not libero(dx, dy):
        dy = 0                                     # almeno centrato a destra e sinistra
        if not libero(dx, dy):
            return img
    if abs(dx) < 10 and abs(dy) < 10:
        return img
    pad = 6
    bx0, by0, bx1, by1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
    m = Image.fromarray((diff * 255).astype(np.uint8)).crop((bx0, by0, bx1, by1))
    m = m.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(1))
    pezzo = img.crop((bx0, by0, bx1, by1))
    out = sfondo.copy()
    out.paste(pezzo, (bx0 + dx, by0 + dy), m)
    for r in righe_canva or []:                    # anche il file per Canva ha il testo nello stesso posto
        if isinstance(r, dict) and "x" in r and "y" in r:
            r["x"], r["y"] = float(r["x"]) + dx, float(r["y"]) + dy
    return out
