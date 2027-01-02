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

from PIL import Image, ImageDraw, ImageFont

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
    if slide.get("sfondo") != "tinta_unita" or not slide.get("da_modificare", True):
        return False
    if slide.get("e_cta") or slide.get("_cta_nostra") or slide.get("personaggio"):
        return False
    wr = slide.get("watermark_riquadro") or {}
    if wr.get("h") and int(wr.get("y") or 0) < 250 and int(wr.get("w") or 0) > 0:
        return False                          # intestazione in alto (stile tweet): sezione 4, per ora com'era
    if any(b.get("carattere") == "fumetto" for b in (slide.get("blocchi") or [])):
        return False
    return bool(_pezzi(slide))


# ---------------------------------------------------------------- testo -> pezzi con ruolo
def _pulisci(t: str) -> str:
    t = textslide.graffe_doppie(t or "").replace("{{", "").replace("}}", "")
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
    out = []
    for k, (car, t) in enumerate(grezzi):
        parole = len(t.replace("[[", "").replace("]]", "").split())
        titolo = (car in ("titolo", "stretto") or (_maiuscolo(t) and parole <= 16)
                  or (k == 0 and len(grezzi) > 1 and parole <= 10
                      and (re.match(r"^\s*\d+\s*[.)°]", t) or not re.search(r"[.!?…]$", t.strip()))))
        out.append(("titolo" if titolo else "testo", t))
    return out


# ---------------------------------------------------------------- disegno
def _font(peso: str, size: int) -> ImageFont.FreeTypeFont:
    return textslide._font(peso, size)


def _parole(t: str) -> list[tuple[str, bool]]:
    out, ev = [], False
    for tok in re.split(r"(\[\[|\]\])", t):
        if tok == "[[":
            ev = True
            continue
        if tok == "]]":
            ev = False
            continue
        for w in tok.split():
            if out and re.match(r"^[,.;:!?…»”\")]+$", w):
                out[-1] = (out[-1][0] + w, out[-1][1])
            else:
                out.append((w, ev))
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
    for riga_orig in t.split("\n"):
        righe.extend(_a_capo_migliore(d, _parole(riga_orig), f, fb, larg))
    return righe


def _bilanciate(d, t, f, larg):
    """Righe del titolo lunghe più o meno uguali (niente 'IL SUO CAOS RICHIEDE LA / TUA CALMA.')."""
    rr = _righe(d, t, f, f, larg)
    if len(rr) < 2:
        return rr
    meglio = rr
    for k in range(95, 50, -5):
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
    st = stile_pagina(brand, slide.get("_fondo_post"))
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    return _adatta(d, _pezzi(slide), st, W, H)[:2]


def _adatta(d, pezzi, st, W, H, s_txt=None, s_tit=None):
    larg = int(W * 0.82)
    alto_max = int(H * 0.70)
    minimo = int(W * textslide.MIN_CORPO)
    s_txt = s_txt or int(W * 0.050)
    s_tit = s_tit or int(W * (0.085 if any(r == "testo" for r, _ in pezzi) else 0.11))
    while True:
        blocchi, alto = _misura(d, pezzi, st, s_tit, s_txt, larg)
        troppe = any(r == "titolo" and len(rr) > 4 for r, rr, _ in blocchi)
        if (alto <= alto_max and not troppe) or (s_txt <= minimo and s_tit <= int(W * 0.055)):
            break
        if s_txt > int(W * 0.042):
            s_txt -= 2
        if s_tit > int(W * 0.055) and (troppe or s_txt <= int(W * 0.042)):
            s_tit -= 3
        elif s_txt > minimo:
            s_txt -= 2
    return s_txt, s_tit, blocchi, alto


def disegna_testo(slide: dict, size: tuple[int, int], brand: dict) -> tuple[Image.Image, Image.Image, list]:
    """(slide finita, sfondo pieno senza testo, righe per il file Canva). Con slide["_corpi_post"] tutte le slide
    del post hanno la stessa grandezza del testo e dei titoli."""
    W, H = size
    st = stile_pagina(brand, slide.get("_fondo_post"))
    pezzi = _pezzi(slide)
    fondo = Image.new("RGB", (W, H), st["fondo"])
    img = fondo.copy()
    d = ImageDraw.Draw(img)
    cp = slide.get("_corpi_post") or (None, None)
    s_txt, s_tit, blocchi, alto = _adatta(d, pezzi, st, W, H, cp[0], cp[1])
    zona_alta, zona_bassa = int(H * 0.08), int(H * 0.88)
    y = max(zona_alta, zona_alta + (zona_bassa - zona_alta - alto) // 2)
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
                col = st["accento"] if (ruolo == "titolo" or ev) else st["colore"]
                d.text((x, y), w, font=(fb if ev else f), fill=col)
                runs.append([w, list(col), bool(ev)])
                x += larghezze[j] + (spazi[j] if j < len(spazi) else 0)
            placements.append({"testo": " ".join(w for w, _ in riga), "x": float(x0), "y": float(y),
                               "size": size_r, "weight": peso, "color": list(st["accento"] if ruolo == "titolo"
                                                                              else st["colore"]),
                               "runs": runs})
            y += passo
        if k < len(blocchi) - 1:
            y += int(s_txt * 0.9)
    return img, fondo, placements
