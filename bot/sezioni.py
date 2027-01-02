"""Sezioni dei post (Gabriele 02/01: "dividere i tipi di post a sezioni").

Ogni tipo di slide ha regole e stile FISSI della pagina, scritti qui una volta sola, invece di copiare ogni volta
dai pixel dell'originale (font, grandezze, colori e posizioni indovinati slide per slide: era la causa degli
errori che cambiavano da una slide all'altra).

Sezioni:
1. testo      - slide di solo testo su fondo pieno (QUI)
2. foto       - foto con testo                       (da fare)
3. disegno    - disegno o quadro con testo            (da fare)
4. tweet      - avatar + nome + testo                 (da fare)
5. singolo    - muro 3D / frase col personaggio       (frasi.py, muro.py)
6. dialogo    - personaggio + interlocutore          (dialogo.py)
7. cta        - CTA pronte                            (pipeline.py)

SEZIONE 1 - SOLO TESTO
Dall'originale si prendono SOLO le parole (già tradotte). Tutto il resto è fisso per la pagina:
- fondo pieno (colori della pagina, oppure quello deciso per il post),
- titoletti (titoli, righe in maiuscolo, punti numerati brevi in testa) in carattere condensato maiuscolo,
  colore d'accento,
- testo in un solo carattere, colore del testo; le parole [[evidenziate]] nel colore d'accento,
- tutto centrato, margini uguali, blocco a metà altezza, mai sotto il 12% finale (lì va il logo),
- corpo mai sotto il minimo leggibile.
"""
from __future__ import annotations

import logging
import re

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config, textslide

log = logging.getLogger(__name__)

# carattere per ruolo (chiavi di textslide.FONTS); si possono cambiare per pagina con "stile_testo" nel file
# della pagina (brands/<pagina>.yaml)
STILE_BASE = {"titolo": "titolo", "testo": "semibold", "evidenza": "bold"}


def stile_pagina(brand: dict, fondo_post: dict | None) -> dict:
    st = dict(STILE_BASE)
    st.update({k: v for k, v in ((brand or {}).get("stile_testo") or {}).items() if k in STILE_BASE})
    fp = fondo_post or {}
    st["fondo"] = tuple(fp.get("fondo") or (14, 11, 9))
    st["colore"] = tuple(fp.get("testo") or (244, 234, 210))
    st["accento"] = tuple(fp.get("accento") or (222, 0, 20))
    return st


def e_testo(slide: dict) -> bool:
    """Slide della sezione 1: fondo pieno, da tradurre, niente persone, non CTA, non stile tweet."""
    # 02/01: anche le slide già in italiano (da_modificare false) entrano nel format, se no nello stesso post
    # restavano slide col disegno originale accanto a slide rifatte (Gabriele: "me li hai fatti esattamente come il primo")
    if slide.get("sfondo") != "tinta_unita":
        return False
    if slide.get("e_cta") or slide.get("_cta_nostra"):
        return False
    # 02/01 sera: niente più esclusioni (marchio in alto, fumetti): lo stile tweet si riconosce prima, a livello
    # di post; qui ogni slide di testo su fondo pieno entra nel format
    return bool(_pezzi(slide))


# ---------------------------------------------------------------- testo -> pezzi con ruolo
_GLIFI: set | None = None


def _senza_glifi_mancanti(t: str) -> str:
    """02/01 sera ("VERITÀ CRUDA [quadratino]"): via i caratteri che i nostri font non hanno (emoji, simboli)."""
    global _GLIFI
    if _GLIFI is None:
        try:
            from fontTools.ttLib import TTFont
            _GLIFI = set(TTFont(str(textslide.FONTS["titolo"])).getBestCmap()) & set(
                TTFont(str(textslide.FONTS["semibold"])).getBestCmap())
        except Exception:
            _GLIFI = set()
    if not _GLIFI:
        return re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", t)
    return "".join(c for c in t if c in "\n\t []" or ord(c) in _GLIFI or ord(c) < 32)


def _pulisci(t: str) -> str:
    t = _senza_glifi_mancanti(textslide.graffe_doppie(t or "").replace("{{", "").replace("}}", ""))
    return re.sub(r"[ \t]+", " ", t).strip()


def _maiuscolo(t: str) -> bool:
    lettere = [c for c in t.replace("[[", "").replace("]]", "") if c.isalpha()]
    return len(lettere) >= 3 and sum(c.isupper() for c in lettere) / len(lettere) > 0.8


def _pezzi(slide: dict) -> list[tuple[str, str]]:
    """[(ruolo, testo)] con ruolo "titolo" o "testo". Dai blocchi se ci sono, altrimenti dai paragrafi."""
    blocchi = [b for b in (slide.get("blocchi") or []) if _pulisci(b.get("testo") or "")]
    if blocchi:
        grezzi = [(b.get("carattere") or "normale", _pulisci(b["testo"])) for b in blocchi]
    else:
        grezzi = [("normale", p) for p in re.split(r"\n\s*\n", _pulisci(slide.get("testo") or "")) if p.strip()]
    # un blocco con righe vuote dentro sono più paragrafi
    grezzi = [(car, p.strip()) for car, t in grezzi for p in re.split(r"\n\s*\n", t) if p.strip()]
    # 02/01 sera: via i crediti dell'immagine dell'originale ("Immagine di copertina: La Sylphe (1903)…")
    grezzi = [(car, p) for car, p in grezzi if not _CREDITI.search(p.replace("[[", "").replace("]]", ""))]
    out = []
    for k, (car, t) in enumerate(grezzi):
        parole = len(t.replace("[[", "").replace("]]", "").split())
        titolo = (car in ("titolo", "stretto") or (_maiuscolo(t) and parole <= 16)
                  or (k == 0 and len(grezzi) > 1 and parole <= 10
                      and (re.match(r"^\s*\d+\s*[.)°]", t)
                           or not re.search(r"[.!?…:]$", t.replace("[[", "").replace("]]", "").strip()))))
        if slide.get("_senza_titoli"):
            titolo = False                    # 02/01: la CTA non ha titoletti
        # Gabriele 02/01 sera ("ci sono titoli e poi paragrafi, perché non li mantieni?"): UN solo titolo per
        # slide, il primo; tutto il resto è paragrafo (prima, se l'originale era tutto in maiuscolo, ogni pezzo
        # diventava titolo e la slide era un muro di titoli)
        if titolo and any(r == "titolo" for r, _ in out):
            titolo = False
        if not titolo and _maiuscolo(t) and len(t.replace("[[", "").replace("]]", "").split()) >= 4:
            t = _frase_normale(t)             # paragrafo scritto tutto in maiuscolo -> maiuscole normali
        out.append(("titolo" if titolo else "testo", t))
    return out


_CREDITI = re.compile(r"(immagine di copertina|immagine:|foto di copertina|cover image|image credit|credits?:|"
                      r"dipinto:|opera:|\bolio su tela\b|\(\d{4}\)\s*$)", re.I)


def _frase_normale(t: str) -> str:
    """'SPESSO CHI ACCETTA. POI…' -> 'Spesso chi accetta. Poi…' (tiene i segni [[ ]])."""
    low = t.lower()
    out, su = [], True
    for ch in low:
        if su and ch.isalpha():
            out.append(ch.upper())
            su = False
        else:
            out.append(ch)
        if ch in ".!?…:\n":
            su = True
    return "".join(out)


# ---------------------------------------------------------------- disegno
def _font(peso: str, size: int) -> ImageFont.FreeTypeFont:
    return textslide._font(peso, size)


def _parole(t: str) -> list[tuple[str, bool]]:
    out, ev = [], False
    aperta = ""
    for tok in re.split(r"(\[\[|\]\])", t):
        if tok == "[[":
            ev = True
            continue
        if tok == "]]":
            ev = False
            continue
        for w in tok.split():
            chiusa = w == '"' and sum(x.count('"') for x, _ in out) % 2 == 1   # " che chiude una citazione
            if re.match(r"^[«“\"(]+$", w) and not chiusa:           # virgolette/parentesi APERTE: vanno sulla parola DOPO
                aperta += w
                continue
            if aperta:
                w, aperta = aperta + w, ""
            if out and (chiusa or re.match(r"^[,.;:!?…»”\")]+$", w)):
                out[-1] = (out[-1][0] + w, out[-1][1])
            else:
                out.append((w, ev))
    if aperta and out:
        out[-1] = (out[-1][0] + aperta, out[-1][1])
    return out


# parole che non possono chiudere una riga: restano attaccate alla parola dopo
_LEGATE = set("""il lo la i gli le un uno una l' un' di a da in con su per tra fra del dello della dei degli delle
al allo alla ai agli alle dal dallo dalla dai dagli dalle nel nello nella nei negli nelle col sul sullo sulla sui
sugli sulle e ed o od ma se che chi non ne ci ti mi si vi lo è più come quando perché anche solo sempre mai
ogni quel quella quei quelle quello questo questa tuo tua tuoi tue suo sua suoi sue mio mia""".split())


def _costo_a_capo(riga: list[tuple[str, bool]], lw: float, larg: int, ultima: bool) -> float:
    """Quanto è brutto andare a capo dopo questa riga: righe corte, riga che finisce con un articolo o una
    preposizione, e frase spezzata dove non c'è punteggiatura."""
    if not riga:
        return 0.0
    vuoto = (larg - lw) / larg
    c = 0.0 if ultima else vuoto * vuoto * 70
    fine = riga[-1][0]
    if not ultima:
        if fine.lower().strip("«“\"'(") in _LEGATE or fine.endswith("'") or fine.endswith("’"):
            c += 400                                     # "la" / "di" / "che" a fine riga: mai
        if re.search(r"[.!?…:;]$", fine):
            c -= 60                                      # a capo dopo il punto: bene
        elif re.search(r"[,)»”\"]$", fine):
            c -= 55                                      # dopo la virgola: va bene
        else:
            c += 45                                      # a metà frase: solo se serve
    if ultima and len(riga) == 1 and len(fine) < 8:
        c += 80                                          # parola sola in fondo
    return c


def _a_capo_migliore(d, parole: list[tuple[str, bool]], f, fb, larg: int) -> list[list[tuple[str, bool]]]:
    n = len(parole)
    if not n:
        return []
    lw = [d.textlength(w, font=(fb if ev else f)) for w, ev in parole]
    sp = [d.textlength(" ", font=(fb if ev else f)) for w, ev in parole]
    INF = float("inf")
    best = [INF] * (n + 1)
    dove = [0] * (n + 1)
    best[0] = 0.0
    for j in range(1, n + 1):
        w = 0.0
        for i in range(j - 1, -1, -1):
            w += lw[i] + (sp[i] if i < j - 1 else 0)
            if w > larg and i < j - 1:
                break
            costo = best[i] + _costo_a_capo(parole[i:j], w, larg, j == n) + 10
            if costo < best[j]:
                best[j], dove[j] = costo, i
    righe, j = [], n
    while j > 0:
        i = dove[j]
        righe.append(parole[i:j])
        j = i
    return righe[::-1]


def _righe(d: ImageDraw.ImageDraw, t: str, f, fb, larg: int) -> list[list[tuple[str, bool]]]:
    """A capo dove ha senso (02/01, Gabriele: "va a capo spezzando una frase quando non c'è nessun punto"):
    si sceglie il modo migliore per tutto il paragrafo, preferendo andare a capo dopo punto e virgola e mai
    dopo un articolo o una preposizione. Le righe dell'originale che iniziano un elenco restano a sé."""
    righe: list = []
    # 02/01 (Gabriele: "vedi che è una frase, si vede male"): gli a capo dell'originale spesso spezzano la frase
    # ("le riversa addosso attenzioni / e le gonfia l'ego"). Si tengono solo se la riga prima finisce con un punto
    # (. ! ? : …) o se la riga dopo inizia un elenco; altrimenti la frase si riunisce e va a capo il codice.
    pezzi_r: list[str] = []
    for r in [x.strip() for x in t.split("\n") if x.strip()]:
        if pezzi_r and not re.search(r"[.!?:…»\"”]\W*$", pezzi_r[-1].replace("]]", "")) \
                and not re.match(r"^(\d+\s*[.)°]|[-–•·✓✔❌✅→])", r):
            pezzi_r[-1] += " " + r
        else:
            pezzi_r.append(r)
    for riga_orig in pezzi_r:
        righe.extend(_a_capo_migliore(d, _parole(riga_orig), f, fb, larg))
    return righe


def _bilanciate(d, t, f, larg, minimo: int = 50):
    """Righe del titolo lunghe più o meno uguali (niente 'IL SUO CAOS RICHIEDE LA / TUA CALMA.')."""
    rr = _righe(d, t, f, f, larg)
    if len(rr) < 2:
        return rr
    meglio = rr
    for k in range(95, minimo, -5):
        prova = _righe(d, t, f, f, int(larg * k / 100))
        if len(prova) != len(rr):
            break
        meglio = prova
    return meglio


def _misura(d, pezzi, st, s_tit, s_txt, larg):
    blocchi = []
    for ruolo, t in pezzi:
        if ruolo == "titolo":
            f = _font(st["titolo"], s_tit)
            rr = _bilanciate(d, t.upper(), f, larg)
            passo = int(s_tit * 1.08)
        else:
            f, fb = _font(st["testo"], s_txt), _font(st["evidenza"], s_txt)
            rr = _righe(d, t, f, fb, larg)
            passo = int(s_txt * 1.32)
        blocchi.append((ruolo, rr, passo))
    alto = 0
    for k, (ruolo, rr, passo) in enumerate(blocchi):
        alto += len(rr) * passo
        if k < len(blocchi) - 1:
            alto += int(s_txt * 0.9)
    return blocchi, alto


def grandezze(slide: dict, size: tuple[int, int], brand: dict) -> tuple[int, int]:
    """Corpo del testo e del titolo che fanno stare la slide (il più grande possibile)."""
    W, H = size
    st = stile_pagina(brand, slide.get("_palette") or slide.get("_fondo_post"))
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    return _adatta(d, _pezzi(slide), st, W, H)[:2]


def _adatta(d, pezzi, st, W, H, s_txt=None, s_tit=None, alto_frac: float = 0.70):
    larg = int(W * 0.82)
    alto_max = int(H * alto_frac)
    minimo = int(W * textslide.MIN_CORPO)
    # 02/01: si parte più grandi (si deve leggere dall'anteprima) e si scende solo se non sta
    s_txt = s_txt or int(W * 0.072)     # frasi brevi belle grandi; se non sta si scende
    s_tit = s_tit or int(W * (0.095 if any(r == "testo" for r, _ in pezzi) else 0.11))
    while True:
        blocchi, alto = _misura(d, pezzi, st, s_tit, s_txt, larg)
        troppe = any(r == "titolo" and len(rr) > 4 for r, rr, _ in blocchi)
        if alto <= alto_max and not troppe:
            break
        # 02/01 (Gabriele: "ci sono dei bordi in Instagram, manteniamoli"): il testo non esce MAI dalla zona
        # 8%-88% e non va sul logo: sotto il minimo di leggibilità si scende ancora un po' piuttosto che sforare
        if s_txt <= minimo and s_tit <= int(W * 0.055):
            if s_txt > int(W * 0.034) and alto > alto_max:
                s_txt -= 2
                s_tit = max(int(W * 0.045), s_tit - 2)
                continue
            break
        if s_txt > int(W * 0.042):
            s_txt -= 2
        if s_tit > int(W * 0.055) and (troppe or s_txt <= int(W * 0.042)):
            s_tit -= 3
        elif s_txt > minimo:
            s_txt -= 2
    return s_txt, s_tit, blocchi, alto


# ---------------------------------------------------------------- SEZIONE 1B - ELENCO (02/01)
# Gabriele 02/01 ("mi piace anche questo di format", il post "9. NIENTE VALORE, NIENTE AMORE"): per i caroselli a
# ELENCO (titoli numerati) le slide di testo hanno: fondo scuro con un alone rosso leggero, tutto allineato a
# sinistra, numero rosso + titolo chiaro in Anton, testo Inter regular con l'evidenziato rosso in grassetto, e
# la frase di chiusura breve in grassetto corsivo. Si AGGIUNGE al format 1 (centrato), non lo sostituisce.

def e_elenco(slides: list[dict]) -> bool:
    num = [sl for sl in slides if (_pezzi(sl) or [("", "")])[0][0] == "titolo"
           and re.match(r"^\s*(\[\[)?\d+\s*[.)°]", (_pezzi(sl) or [("", "")])[0][1])]
    return len(num) >= 2


def fondo_alone(W: int, H: int, fondo, accento) -> Image.Image:
    img = Image.new("RGB", (W, H), fondo)
    al = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(al)
    d.ellipse((int(W * 0.35), int(-H * 0.25), int(W * 1.35), int(H * 0.30)), fill=120)
    d.ellipse((int(-W * 0.4), int(H * 0.78), int(W * 0.7), int(H * 1.25)), fill=90)
    al = al.filter(ImageFilter.GaussianBlur(W * 0.16))
    rosso = tuple(int(c * 0.45) for c in accento)
    return Image.composite(Image.new("RGB", (W, H), rosso), img, al)


def _corsivo(img: Image.Image, riga, f, x: float, y: float, col, d) -> None:
    """Riga in grassetto corsivo (Inter non ha il corsivo: si inclina la riga)."""
    testo = " ".join(w for w, _ in riga)
    w_ = int(d.textlength(testo, font=f)) + 40
    h_ = int(f.size * 1.5)
    lay = Image.new("L", (w_, h_), 0)
    ImageDraw.Draw(lay).text((10, 0), testo, font=f, fill=255)
    k = 0.2
    lay = lay.transform((w_ + int(h_ * k), h_), Image.AFFINE, (1, k, -h_ * k, 0, 1, 0), Image.BICUBIC)
    img.paste(Image.new("RGB", lay.size, col), (int(x - 10), int(y)), lay)


def disegna_elenco(slide: dict, size: tuple[int, int], brand: dict) -> tuple[Image.Image, Image.Image, list]:
    W, H = size
    st = stile_pagina(brand, slide.get("_palette") or slide.get("_fondo_post"))
    st = {**st, "testo": "regular", "evidenza": "bold"}
    pezzi = _pezzi(slide)
    testi = [i for i, (r, _) in enumerate(pezzi) if r == "testo"]
    chiusa = testi[-1] if len(testi) >= 2 and len(pezzi[testi[-1]][1].split()) <= 22 else None
    fondo = fondo_alone(W, H, st["fondo"], st["accento"])
    img = fondo.copy()
    d = ImageDraw.Draw(img)
    cp = slide.get("_corpi_post") or (None, None)
    _zt = slide.get("_zona_testo")
    s_txt, s_tit, blocchi, alto = _adatta(d, pezzi, st, W, H, cp[0], cp[1],
                                          (_zt[1] - _zt[0] - 0.10) if _zt else 0.70)
    mx = int(W * 0.095)
    _z = slide.get("_zona_testo") or (0.08, 0.88)
    zona_alta, zona_bassa = int(H * _z[0]), int(H * _z[1])
    y = max(zona_alta, zona_alta + (zona_bassa - zona_alta - alto) // 2)
    if not _zt and alto <= zona_bassa - int(H * 0.26):      # 02/01 sera: stessa altezza di partenza ovunque
        y = int(H * 0.26)
    chiaro = (250, 246, 238)
    placements: list = []
    for k, (ruolo, rr, passo) in enumerate(blocchi):
        if ruolo == "titolo":
            f = fb = _font(st["titolo"], s_tit)
            size_r, peso = s_tit, st["titolo"]
        elif k == chiusa:
            f = fb = _font("bold", s_txt)
            size_r, peso = s_txt, "bold"
            rr = _bilanciate(d, pezzi[k][1], f, int(W * 0.82))      # niente parola sola sull'ultima riga
        else:
            f, fb = _font(st["testo"], s_txt), _font(st["evidenza"], s_txt)
            size_r, peso = s_txt, st["testo"]
        for n_r, riga in enumerate(rr):
            x, runs = float(mx), []
            if k == chiusa:
                _corsivo(img, riga, f, x, y, chiaro, d)
                runs = [[" ".join(w for w, _ in riga), list(chiaro), True]]
            else:
                for j, (w, ev) in enumerate(riga):
                    numero = ruolo == "titolo" and n_r == 0 and j == 0 and re.match(r"^\d+[.)°]?$", w)
                    col = st["accento"] if (numero or (ruolo != "titolo" and ev)) else (chiaro if ruolo == "titolo"
                                                                                       else st["colore"])
                    ff = fb if (ev and ruolo != "titolo") else f
                    d.text((x, y), w, font=ff, fill=col)
                    runs.append([w, list(col), bool(ev)])
                    x += d.textlength(w + " ", font=ff)
            placements.append({"testo": " ".join(w for w, _ in riga), "x": float(mx), "y": float(y),
                               "size": size_r, "weight": peso, "color": list(chiaro if ruolo == "titolo"
                                                                             else st["colore"]), "runs": runs})
            y += passo
        if k < len(blocchi) - 1:
            y += int(s_txt * 0.9)
    return img, fondo, placements


def disegna_testo(slide: dict, size: tuple[int, int], brand: dict) -> tuple[Image.Image, Image.Image, list]:
    """(slide finita, sfondo pieno senza testo, righe per il file Canva). Con slide["_corpi_post"] tutte le slide
    del post hanno la stessa grandezza del testo e dei titoli."""
    W, H = size
    st = stile_pagina(brand, slide.get("_palette") or slide.get("_fondo_post"))
    pezzi = _pezzi(slide)
    # 02/01 (Gabriele: "perché me l'hai messo in rosso a caso?"): il rosso è per il TITOLETTO corto sopra un
    # testo. Una slide fatta solo di frasi in maiuscolo (nessun testo sotto) o un blocco lungo in maiuscolo non è
    # un titoletto: resta del colore del testo (crema), in Anton come l'originale
    solo_titoli = not any(r == "testo" for r, _ in pezzi)

    def tit_rosso(k: int) -> bool:
        # 02/01 sera (Gabriele: "è sempre tutto rosso e non si legge"): i titoli sono color crema come il testo;
        # in rosso restano solo il NUMERO dei punti ("9.") e le parole evidenziate, come nel format elenco
        return False
    fondo = Image.new("RGB", (W, H), st["fondo"])
    img = fondo.copy()
    d = ImageDraw.Draw(img)
    cp = slide.get("_corpi_post") or (None, None)
    _zt = slide.get("_zona_testo")
    s_txt, s_tit, blocchi, alto = _adatta(d, pezzi, st, W, H, cp[0], cp[1],
                                          (_zt[1] - _zt[0] - 0.10) if _zt else 0.70)
    _z = slide.get("_zona_testo") or (0.08, 0.88)
    zona_alta, zona_bassa = int(H * _z[0]), int(H * _z[1])
    y = max(zona_alta, zona_alta + (zona_bassa - zona_alta - alto) // 2)
    # Gabriele 02/01 sera (come Convincimi): il titolo parte SEMPRE alla stessa altezza in tutte le slide, non
    # centrato slide per slide (così si spostava su e giù). Solo se il testo non ci sta si centra.
    if not _zt and alto <= zona_bassa - int(H * 0.26):
        y = int(H * 0.26)
    placements: list = []
    for k, (ruolo, rr, passo) in enumerate(blocchi):
        if ruolo == "titolo":
            f = fb = _font(st["titolo"], s_tit)
            size_r, peso, peso_ev = s_tit, st["titolo"], st["titolo"]
        else:
            f, fb = _font(st["testo"], s_txt), _font(st["evidenza"], s_txt)
            size_r, peso, peso_ev = s_txt, st["testo"], st["evidenza"]
        for riga in rr:
            larghezze = [d.textlength(w, font=(fb if ev else f)) for w, ev in riga]
            spazi = [d.textlength(" ", font=(fb if ev else f)) for w, ev in riga[:-1]]
            lw = sum(larghezze) + sum(spazi)
            x = (W - lw) / 2
            x0 = x
            runs = []
            for j, (w, ev) in enumerate(riga):
                numero = ruolo == "titolo" and riga is rr[0] and j == 0 and re.match(r"^\d+[.)°:]?$", w)
                col = st["accento"] if ((ruolo == "titolo" and tit_rosso(k)) or ev or numero) else st["colore"]
                d.text((x, y), w, font=(fb if ev else f), fill=col)
                runs.append([w, list(col), bool(ev)])
                x += larghezze[j] + (spazi[j] if j < len(spazi) else 0)
            placements.append({"testo": " ".join(w for w, _ in riga), "x": float(x0), "y": float(y),
                               "size": size_r, "weight": peso, "color": list(st["accento"] if ruolo == "titolo" and tit_rosso(k)
                                                                              else st["colore"]),
                               "runs": runs})
            y += passo
        if k < len(blocchi) - 1:
            y += int(s_txt * 0.9)
    return img, fondo, placements


# ================================================================ SEZIONE 4 - STILE TWEET
# (Gabriele 02/01: "per quale motivo mi hai lasciato il nome dell'altra pagina… alcune slide nere con lo
# sfondo, altre solo bianche"). In un post stile tweet OGNI slide ha la nostra intestazione (avatar + nome della
# pagina) nello stesso posto; le slide di testo si disegnano da zero, tutte con lo stesso fondo.

def _riq(slide: dict, W: int, H: int):
    r = slide.get("intestazione_riquadro") or {}
    if not r.get("w") or not r.get("h"):
        return None
    return (int(r["x"] * W / 1000), int(r["y"] * H / 1000), int((r["x"] + r["w"]) * W / 1000),
            int((r["y"] + r["h"]) * H / 1000))


def e_post_tweet(slides: list[dict]) -> bool:
    """Post stile tweet: almeno metà delle slide non-CTA hanno un'intestazione avatar + nome."""
    utili = [s for s in slides if not s.get("e_cta") and not s.get("_cta_nostra")]
    con = [s for s in utili if (s.get("intestazione_riquadro") or {}).get("h")]
    return bool(utili) and len(con) * 2 >= len(utili)


def _intestazione(img: Image.Image, x: int, yc: int, d_av: int, brand: dict, colore) -> tuple[int, int, int, int]:
    """Avatar tondo + nome della pagina, centrati in altezza su yc. Restituisce il riquadro occupato."""
    from . import images
    av = images._circle_logo(d_av)
    dr = ImageDraw.Draw(img)
    if av is not None:
        img.paste(av, (x, yc - d_av // 2), av)
    nome = (brand or {}).get("nome") or "AttraiSeduci"
    f = _font("bold", max(24, int(d_av * 0.34)))
    tx = x + d_av + int(d_av * 0.18)
    bb = dr.textbbox((0, 0), nome, font=f)
    ty = yc - (bb[1] + bb[3]) // 2
    dr.text((tx, ty), nome, font=f, fill=colore)
    fine = tx + int(dr.textlength(nome, font=f))
    if (brand or {}).get("verificato"):
        r = int(f.size * 0.42)
        cx, cy = fine + int(r * 1.5), yc
        dr.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(29, 155, 240))
        dr.line([(cx - r * 0.45, cy), (cx - r * 0.1, cy + r * 0.38), (cx + r * 0.5, cy - r * 0.35)],
                fill=(255, 255, 255), width=max(2, r // 3))
        fine = cx + r
    return (x, yc - d_av // 2, fine, yc + d_av // 2)


def fondo_tweet(slides: list[dict], originals: list[bytes]) -> tuple:
    """Fondo delle slide di testo del post tweet: il più frequente tra bianco e nero negli originali."""
    import io
    import numpy as np
    chiari = scuri = 0
    for i, s in enumerate(slides):
        if s.get("sfondo") != "tinta_unita" or s.get("e_cta"):
            continue
        try:
            a = np.asarray(Image.open(io.BytesIO(originals[min(i, len(originals) - 1)])).convert("L"))
            if float(np.median(a)) > 128:
                chiari += 1
            else:
                scuri += 1
        except Exception:
            pass
    return (255, 255, 255) if chiari >= scuri else (0, 0, 0)


def disegna_tweet(slide: dict, size: tuple[int, int], brand: dict) -> tuple[Image.Image, Image.Image, list]:
    """Slide di testo stile tweet, da zero: intestazione nostra + testo allineato a sinistra, blocco centrato."""
    W, H = size
    fondo_c = tuple(slide.get("_fondo_tweet") or (255, 255, 255))
    scuro = sum(fondo_c) < 384
    col = (245, 245, 245) if scuro else (20, 20, 20)
    fondo = Image.new("RGB", (W, H), fondo_c)
    img = fondo.copy()
    d = ImageDraw.Draw(img)
    pezzi = [(r, t) for r, t in _pezzi(slide)]
    larg = int(W * 0.84)
    x0 = (W - larg) // 2
    s_txt = (slide.get("_corpi_post") or (int(W * 0.046),))[0]
    while True:
        f, fb = _font("semibold", s_txt), _font("bold", s_txt)
        righe = []
        for k, (_, t) in enumerate(pezzi):
            rr = _righe(d, t, f, fb, larg)
            righe.append(rr)
        passo = int(s_txt * 1.3)
        alto = sum(len(rr) * passo for rr in righe) + int(s_txt * 0.9) * max(0, len(righe) - 1)
        if alto <= H * 0.62 or s_txt <= int(W * 0.03):
            break
        s_txt -= 2                      # 02/01 sera: si scende anche sotto il minimo piuttosto che uscire dal bordo
    d_av = int(W * 0.12)
    gap = int(H * 0.045)
    tot = d_av + gap + alto
    # intestazione sempre alla stessa altezza in tutte le slide del post (quella della slide più piena)
    y = slide.get("_tweet_y")
    if y is None:
        y = max(int(H * 0.06), (H - tot) // 2)
    y = min(y, max(int(H * 0.04), H - int(H * 0.06) - tot))
    slide["_tweet_y_calc"] = max(int(H * 0.06), (H - tot) // 2)
    box = _intestazione(img, x0, y + d_av // 2, d_av, brand, col)
    _intestazione(fondo, x0, y + d_av // 2, d_av, brand, col)
    y += d_av + gap
    placements = []
    for k, rr in enumerate(righe):
        for riga in rr:
            x = x0
            runs = []
            for j, (w, ev) in enumerate(riga):
                fn = fb if ev else f
                d.text((x, y), w, font=fn, fill=col)
                runs.append([w, list(col), bool(ev)])
                x += d.textlength(w, font=fn) + d.textlength(" ", font=fn)
            placements.append({"testo": " ".join(w for w, _ in riga), "x": float(x0), "y": float(y), "size": s_txt,
                               "weight": "semibold", "color": list(col), "runs": runs})
            y += passo
        y += int(s_txt * 0.9)
    slide["_box_intestazione"] = box
    return img, fondo, placements


def rimetti_intestazione(img: Image.Image, slide: dict, brand: dict) -> Image.Image:
    """Slide con foto o disegno in un post tweet: l'intestazione dell'altra pagina si cancella e al suo posto va
    la nostra, nello stesso punto."""
    import cv2
    import numpy as np
    W, H = img.size
    r = _riq(slide, W, H)
    if not r:
        return img
    x0, y0, x1, y1 = r
    px, py = int(W * 0.02), int((y1 - y0) * 0.25)
    X0, Y0, X1, Y1 = max(0, x0 - px), max(0, y0 - py), min(W, x1 + int(W * 0.06)), min(H, y1 + py)
    a = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)
    m = np.zeros((H, W), np.uint8)
    m[Y0:Y1, X0:X1] = 255
    a = cv2.inpaint(a, m, 11, cv2.INPAINT_TELEA)
    out = Image.fromarray(cv2.cvtColor(a, cv2.COLOR_BGR2RGB))
    zona = np.asarray(out.convert("L"))[Y0:Y1, X0:X1]
    col = (20, 20, 20) if float(zona.mean()) > 140 else (245, 245, 245)
    d_av = max(40, min(int(W * 0.12), int((y1 - y0) * 0.95)))
    _intestazione(out, x0, (y0 + y1) // 2, d_av, brand, col)
    return out


# ================================================================ FASCIA SOTTO LA FOTO
def testo_in_fascia(base: Image.Image, slide: dict, brand: dict, top: int) -> tuple[Image.Image, list]:
    """02/01 (Gabriele, copertina "TI BLOCCHI QUANDO LEI È BELLISSIMA?": "scritto bassissimo… potevamo farlo più
    largo, andando meno volte a capo, senza lasciare tutto quello spazio nero"): nella fascia scura sotto la foto
    il testo parte subito sotto la foto, largo l'86% della slide, il più grande possibile, centrato; l'ultimo 10%
    resta libero per il logo (e l'anteprima di Instagram lo legge tutto)."""
    W, H = base.size
    st = stile_pagina(brand, slide.get("_fondo_post"))
    img = base.copy()
    d = ImageDraw.Draw(img)
    pezzi = _pezzi(slide)
    larg = int(W * 0.86)
    y0 = top + int(H * 0.025)
    y_max = int(H * 0.90)
    s_tit, s_txt = int(W * 0.12), int(W * 0.06)
    while True:
        blocchi, alto = _misura(d, pezzi, st, s_tit, s_txt, larg)
        if y0 + alto <= y_max or s_txt <= int(W * textslide.MIN_CORPO):
            break
        s_tit = max(int(W * 0.05), s_tit - 3)
        s_txt = max(int(W * textslide.MIN_CORPO), s_txt - 2)
    if y0 + alto > y_max:                      # non ci sta: si sale (la fascia sale con il testo)
        y0 = max(int(H * 0.08), y_max - alto)
    y = y0
    placements = []
    for k, (ruolo, rr, passo) in enumerate(blocchi):
        if ruolo == "titolo":
            f = fb = _font(st["titolo"], s_tit)
            size_r, peso = s_tit, st["titolo"]
        else:
            f, fb = _font(st["testo"], s_txt), _font(st["evidenza"], s_txt)
            size_r, peso = s_txt, st["testo"]
        for riga in rr:
            lw = sum(d.textlength(w, font=(fb if ev else f)) for w, ev in riga) + \
                 sum(d.textlength(" ", font=(fb if ev else f)) for w, ev in riga[:-1])
            x = (W - lw) / 2
            x0 = x
            runs = []
            for w, ev in riga:
                fn = fb if ev else f
                col = st["accento"] if ev else st["colore"]
                d.text((x, y), w, font=fn, fill=col)
                runs.append([w, list(col), bool(ev)])
                x += d.textlength(w, font=fn) + d.textlength(" ", font=fn)
            placements.append({"testo": " ".join(w for w, _ in riga), "x": float(x0), "y": float(y),
                               "size": size_r, "weight": peso, "color": list(st["colore"]), "runs": runs})
            y += passo
        if k < len(blocchi) - 1:
            y += int(s_txt * 0.9)
    return img, placements


# ================================================================ SEZIONE 2 - FOTO (E DISEGNI) CON TESTO
# (Gabriele 02/01: "l'altra slide me la fai con un font diverso… abbiamo parlato apposta di farlo uguale").
# L'AI pulisce SOLO la foto (testo e marchi via); il testo lo scrive il codice, uguale su tutte le foto del post:
# stesso carattere, stessa grandezza, stessa zona (alto / centro / basso), colore crema + evidenziato rosso,
# un velo scuro dietro per leggerlo.

def e_foto(slide: dict) -> bool:
    return (slide.get("sfondo") in ("foto", "disegno")
            and not slide.get("e_cta") and not slide.get("_cta_nostra") and not slide.get("_tweet_foto")
            and bool(_pezzi(slide)))


def zona_testo(slide: dict) -> str:
    """Dove stava il testo nell'originale: alto, centro o basso."""
    bl = [b for b in (slide.get("blocchi") or []) if (b.get("testo") or "").strip()]
    if not bl:
        return "basso"
    y0 = min(int(b.get("y") or 0) for b in bl)
    y1 = max(int(b.get("y") or 0) + int(b.get("h") or 0) for b in bl)
    c = (y0 + y1) / 2
    return "alto" if c < 380 else ("basso" if c > 600 else "centro")


def stile_foto_post(slides: list[dict], idx: list[int]) -> dict:
    from collections import Counter
    zone = Counter(zona_testo(slides[i]) for i in idx)
    maiu = sum(1 for i in idx if _maiuscolo(" ".join(t for _, t in _pezzi(slides[i]))))
    return {"zona": zone.most_common(1)[0][0] if zone else "basso", "maiuscolo": maiu * 2 >= len(idx)}


def _layout_foto(d, slide: dict, st: dict, W: int, H: int, size: int | None):
    pezzi = [t for _, t in _pezzi(slide)]
    sf = slide.get("_stile_foto") or {}
    maiu = sf.get("maiuscolo", True)
    peso = st["titolo"] if maiu else st["testo"]
    # 02/01 (Gabriele: "puoi usare tutto lo spazio a destra e a sinistra fino al bordo dell'anteprima"): il
    # testo usa quasi tutta la larghezza (l'anteprima di Instagram taglia solo ~3% per lato), niente colonna stretta
    larg = int(W * 0.88)
    alto_max = int(H * 0.36)
    s = size or int(W * (0.085 if maiu else 0.058))
    minimo = int(W * textslide.MIN_CORPO)
    while True:
        f = _font(peso, s)
        fb = f if maiu else _font(st["evidenza"], s)
        passo = int(s * (1.08 if maiu else 1.3))
        blocchi = [_bilanciate(d, t.upper(), f, larg, 80) if maiu else _righe(d, t, f, fb, larg) for t in pezzi]
        alto = sum(len(rr) * passo for rr in blocchi) + int(s * 0.6) * max(0, len(blocchi) - 1)
        if alto <= alto_max or s <= minimo:
            return s, f, fb, passo, blocchi, alto
        s -= 2


def grandezza_foto(slide: dict, size: tuple[int, int], brand: dict) -> int:
    W, H = size
    st = stile_pagina(brand, slide.get("_fondo_post"))
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    return _layout_foto(d, slide, st, W, H, None)[0]


def testo_su_foto(clean: Image.Image, slide: dict, brand: dict, copri_da: int | None = None
                  ) -> tuple[Image.Image, list, Image.Image]:
    """copri_da: y da cui il velo deve diventare quasi nero (foto rifiutata dall'AI e ripulita col codice: lì
    sotto potevano restare pezzi del testo originale)."""
    W, H = clean.size
    st = stile_pagina(brand, slide.get("_fondo_post"))
    sf = slide.get("_stile_foto") or {}
    img = clean.convert("RGB").copy()
    d = ImageDraw.Draw(img)
    s, f, fb, passo, blocchi, alto = _layout_foto(d, slide, st, W, H, slide.get("_corpo_foto"))
    zona = sf.get("zona", "basso")
    if slide.get("_rifatta") or zona == "centro":
        zona = "basso"     # 02/01 (Gabriele: "perché l'hai messo lì e non un po' più in basso?"): mai sui volti
    if zona == "alto":
        y0 = int(H * 0.08)
    elif zona == "centro":
        y0 = (H - alto) // 2
    else:
        y0 = int(H * 0.84) - alto          # 02/01: sotto resta spazio per il logo, staccato dal testo
    # velo scuro dietro al testo (sfuma verso la foto)
    import numpy as np
    a = np.asarray(img, dtype=np.float32)
    ys = np.arange(H, dtype=np.float32)
    top, bot = y0 - int(H * 0.10), y0 + alto + int(H * 0.08)
    if zona == "basso":
        bot = H
    if zona == "alto":
        top = 0
    peso_v = np.clip(np.minimum((ys - top) / max(1, H * 0.10), (bot - ys) / max(1, H * 0.08)), 0, 1) * 0.62
    if zona == "basso":
        peso_v = np.clip((ys - top) / max(1, H * 0.12), 0, 1) * 0.62
    if zona == "alto":
        peso_v = np.clip((bot - ys) / max(1, H * 0.12), 0, 1) * 0.62
    if copri_da is not None:
        forte = np.clip((ys - (copri_da - H * 0.06)) / max(1, H * 0.06), 0, 1) * 0.98
        peso_v = np.maximum(peso_v, forte)
    a = a * (1 - peso_v[:, None, None])
    img = Image.fromarray(a.astype(np.uint8))
    velata = img.copy()
    d = ImageDraw.Draw(img)
    y = y0
    placements = []
    for k, rr in enumerate(blocchi):
        for riga in rr:
            lw = sum(d.textlength(w, font=(fb if ev else f)) for w, ev in riga) + \
                 sum(d.textlength(" ", font=(fb if ev else f)) for w, ev in riga[:-1])
            x = (W - lw) / 2
            x0 = x
            runs = []
            for w, ev in riga:
                fn = fb if ev else f
                col = st["accento"] if ev else st["colore"]
                d.text((x, y), w, font=fn, fill=col, stroke_width=max(1, s // 40), stroke_fill=(0, 0, 0))
                runs.append([w, list(col), bool(ev)])
                x += d.textlength(w, font=fn) + d.textlength(" ", font=fn)
            placements.append({"testo": " ".join(w for w, _ in riga), "x": float(x0), "y": float(y), "size": s,
                               "weight": st["titolo"] if sf.get("maiuscolo", True) else st["testo"],
                               "color": list(st["colore"]), "runs": runs})
            y += passo
        y += int(s * 0.6)
    slide["_box_testo_foto"] = (int(W * 0.07), y0, int(W * 0.93), y0 + alto)
    return img, placements, velata


def fondo_liscio(orig: bytes, soglia: float = 0.9) -> bool:
    """Dietro il testo non c'è niente (tolte le scritte il fondo è liscio: colore, sfumatura, alone)."""
    import cv2
    import numpy as np
    a = cv2.imdecode(np.frombuffer(orig, np.uint8), cv2.IMREAD_GRAYSCALE)
    if a is None:
        return False
    g = cv2.resize(a, (216, 270), interpolation=cv2.INTER_AREA)
    bg = cv2.medianBlur(cv2.medianBlur(g, 21), 21)
    return float(np.abs(cv2.Laplacian(bg.astype(np.float32), cv2.CV_32F)).mean()) < soglia


def uniforma_testo(slides: list[dict], originals: list[bytes]) -> list[int]:
    """02/01: in un post dove ci sono slide di solo testo, una slide di testo su fondo scuro con alone o grana presa
    per "foto" (senza persone) va nello stesso format delle altre, così il post resta tutto uguale."""
    # 02/01 sera: anche quando NESSUNA slide è a tinta unita (post tutto su fondo scuro con alone): le slide dopo la
    # copertina senza persone e col fondo liscio sono di solo testo (prima finivano nei vecchi percorsi)
    fatte = []
    for i, sl in enumerate(slides):
        if sl.get("sfondo") not in ("foto", "disegno") or sl.get("personaggio") or sl.get("uomo_disegnato"):
            continue
        if sl.get("e_cta") or sl.get("_cta_nostra") or not _pezzi(sl) or i == 0:
            continue
        try:
            if fondo_liscio(originals[min(i, len(originals) - 1)]):
                sl["sfondo"], sl["_fondo_sfumato"] = "tinta_unita", True
                fatte.append(i + 1)
        except Exception:
            continue
    return fatte


def togli_sottotitolo_tweet(slides: list[dict]) -> list[str]:
    """02/01 (Gabriele: "perché hai messo Relazioni | Verità per uomini? A caso"): nei post tweet sotto il nome
    dell'altra pagina c'è spesso la sua descrizione ("Relationships | Truth for men"). Il traduttore la prende per
    testo. Una prima riga che si ripete in più slide, o che ha il separatore |, è parte della loro intestazione: via."""
    from collections import Counter
    def prima(sl):
        t = _pulisci(sl.get("testo") or "")
        return (t.split("\n")[0].strip() if t else "")
    conta = Counter(prima(sl) for sl in slides if prima(sl))
    marchi = " ".join(str(sl.get("watermark_originale") or "") for sl in slides).lower()

    def e_nome(r: str) -> bool:
        # 02/01 (Gabriele: "sotto le slide mi metti Mirk"): il nome dell'altra pagina rimasto come prima riga:
        # una o due parole senza punteggiatura finale, o una riga che sta nel loro watermark
        pulita = r.replace("[[", "").replace("]]", "").strip()
        return (len(pulita.split()) <= 2 and not re.search(r"[.!?…:,]$", pulita)) or (
            len(pulita) >= 3 and pulita.lower().lstrip("@") in marchi)
    via = {r for r, n in conta.items() if (n >= 2 and len(slides) >= 2) or ("|" in r and len(r.split()) <= 8)
           or e_nome(r)}
    if not via:
        return []
    for sl in slides:
        r = prima(sl)
        if r in via:
            t = _pulisci(sl.get("testo") or "")
            sl["testo"] = t.split("\n", 1)[1].strip() if "\n" in t else ""
            for b in sl.get("blocchi") or []:
                if _pulisci(b.get("testo") or "").split("\n")[0].strip() == r:
                    bt = _pulisci(b["testo"])
                    b["testo"] = bt.split("\n", 1)[1].strip() if "\n" in bt else ""
                    break
    return sorted(via)
