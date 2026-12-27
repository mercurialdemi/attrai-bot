"""Gabriele 14/12: "mando un link, il bot capisce che è un post singolo e ci mette sotto il nostro scheletro".
Formato dei suoi reel-frase che vanno meglio (esempi del 14/12, fino a 1,7 mln di visualizzazioni): 9:16, fascia
nera in alto con la frase in bianco bold, sotto un dipinto scuro a tutta larghezza. Da noi il dipinto ha il
personaggio della pagina (AttraiSeduci lo scheletro). La foto si pubblica come reel aggiungendo la musica."""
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


def _scena(personaggio: Image.Image, scena: str, stile: str = "elegante") -> Image.Image | None:
    from .images import _openai_edit
    from .cta_illustrata import _descrizione_personaggio
    desc, scheletro = _descrizione_personaggio()
    if pagine.corrente() != "attraiseduci":      # Gabriele 17/12: il sigaro ce l'ha solo l'avatar di AttraiSeduci
        scena = scena.replace(", il fumo del sigaro che sale", "")
    chi = ("uno scheletro elegante in completo scuro gessato, camicia bianca, cravatta e rosa rossa, cappello NERO "
           "con fascia ROSSA, con il suo atteggiamento sicuro e un po' beffardo" if scheletro else desc)
    if stile == "reel":
        prompt = ("Crea un dipinto a olio classico, scuro e drammatico, come un quadro da museo dell'Ottocento o un "
                  "fotogramma di un vecchio film noir: neri profondi, rossi intensi, luce calda e laterale, texture "
                  f"pittorica. Il protagonista è il personaggio dell'immagine di riferimento: {chi}. Scena: il "
                  f"personaggio {scena}. Il personaggio è al centro, ben visibile, con lo sguardo e la postura che "
                  "raccontano qualcosa. Inquadratura quasi quadrata. Nessuna scritta, nessuna lettera, nessun logo.")
    else:
        prompt = ("Crea un'illustrazione verticale 4:5 nello stile di un dipinto a olio cinematografico e scuro, "
                  "elegante, neri profondi, rossi intensi e luce calda dorata. Il protagonista è il personaggio "
                  f"dell'immagine di riferimento: {chi}. Scena: il personaggio {scena}. Il personaggio sta nella metà "
                  "BASSA dell'immagine, intero o a mezzo busto, e la sua TESTA (cappello compreso) è sotto la metà "
                  "dell'altezza: nella metà alta non c'è nessuna parte del personaggio. La metà ALTA deve essere uno spazio scuro e calmo "
                  "(cielo notturno, muro, penombra), senza figure né oggetti importanti, perché lì andrà una frase. "
                  "Nessuna scritta, nessuna lettera, nessun logo nell'immagine.")
    lato_h = 1088 if stile == "reel" else 1360
    ref = personaggio.convert("RGB")
    r = min(1088 / ref.width, lato_h / ref.height)
    ref = ref.resize((int(ref.width * r), int(ref.height * r)), Image.LANCZOS)
    base = Image.new("RGB", (1088, lato_h), (14, 10, 8))
    base.paste(ref, ((1088 - ref.width) // 2, (lato_h - ref.height) // 2))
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
    """Stile elegante 4:5. 14/12 (Gabriele: la frase era finita sopra il teschio): prima si misura la frase, poi la
    scena va SOTTO la frase; sopra resta la parte alta della scena sfocata e scurita. La scritta non tocca mai il
    personaggio, qualunque scena generi OpenAI."""
    sc = scena.convert("RGB")
    d0 = ImageDraw.Draw(Image.new("RGB", (W, H)))
    font_path = str(config.ROOT / "assets" / "montserrat_bold.ttf")
    m = int(W * 0.08)
    testo = testo.strip()
    if "[[" not in testo and len(testo.split()) > 3:   # parole in rosso: se non ci sono, le ultime due
        testo = re.sub(r"(\S+\s+\S+)\s*$", r"[[\1]]", testo)
    paragrafi = [p for p in re.split(r"\n\s*\n|\n", testo) if p.strip()]
    size = int(W * 0.068)
    while True:
        f, _ = _font_frase(size)
        blocchi = [_righe(d0, p, f, W - 2 * m) for p in paragrafi]
        alto = sum(len(b) for b in blocchi) * int(size * 1.2) + (len(blocchi) - 1) * int(size * 0.45)
        if alto <= H * 0.34 or size <= int(W * 0.045):
            break
        size -= 2
    top_testo = int(H * 0.07)
    inizio_scena = top_testo + alto + int(H * 0.05)
    # scena a tutta larghezza, dal fondo della frase in giù (se avanza, si taglia sopra il cielo, mai i piedi)
    k = W / sc.width
    sc_r = sc.resize((W, int(sc.height * k)), Image.LANCZOS)
    spazio = H - inizio_scena
    if sc_r.height > spazio:
        taglio = min(sc_r.height - spazio, int(sc_r.height * 0.18))
        sc_r = sc_r.crop((0, taglio, W, taglio + spazio)) if sc_r.height - taglio >= spazio else sc_r.crop((0, taglio, W, sc_r.height))
    img = sc.resize((W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(28))
    img = Image.blend(img, Image.new("RGB", (W, H), (8, 6, 6)), 0.72)
    y0 = H - sc_r.height
    # attacco morbido tra la parte sfocata e la scena
    sfuma = Image.new("L", sc_r.size, 255)
    dd = ImageDraw.Draw(sfuma)
    fascia = min(120, sc_r.height // 5)
    for yy in range(fascia):
        dd.line([(0, yy), (W, yy)], fill=int(255 * yy / fascia))
    img.paste(sc_r, (0, y0), sfuma)
    d = ImageDraw.Draw(img)
    y = top_testo
    bianco = (245, 240, 232)
    for b in blocchi:
        for riga in b:
            lw = d.textlength(" ".join(x for x, _ in riga), font=f)
            x = (W - lw) / 2
            for kk, (parola, ros) in enumerate(riga):
                t = parola + (" " if kk < len(riga) - 1 else "")
                d.text((x + 2, y + 3), t, font=f, fill=(0, 0, 0))
                d.text((x, y), t, font=f, fill=accento if ros else bianco)
                x += d.textlength(t, font=f)
            y += int(size * 1.2)
        y += int(size * 0.45)
    img.info["box_testo"] = (0, max(0, top_testo - 30), W, y + 20)    # il marchio non ci va sopra
    return img


def impagina_reel(scena: Image.Image, testo: str, accento: tuple) -> Image.Image:
    """9:16 come i reel-frase di AttraiSeduci: fascia nera con la frase bianca in bold, sotto il dipinto."""
    RW, RH = 1080, 1920
    img = Image.new("RGB", (RW, RH), (0, 0, 0))
    top_img = 860                                   # da qui in giù il dipinto, a tutta larghezza
    sc = scena.convert("RGB")
    k = max(RW / sc.width, (RH - top_img) / sc.height)
    sc = sc.resize((int(sc.width * k), int(sc.height * k)), Image.LANCZOS)
    x0 = (sc.width - RW) // 2
    img.paste(sc.crop((x0, 0, x0 + RW, RH - top_img)), (0, top_img))
    d = ImageDraw.Draw(img)
    font_path = str(config.ROOT / "assets" / "poppins_bold.ttf")
    m = 110                                          # a destra Instagram mette i tasti: margini larghi
    paragrafi = [p for p in re.split(r"\n\s*\n|\n", testo.strip()) if p.strip()]
    size = 56
    while True:
        f = ImageFont.truetype(font_path, size)
        blocchi = [_righe(d, p, f, RW - 2 * m) for p in paragrafi]
        alto = sum(len(b) for b in blocchi) * int(size * 1.28) + (len(blocchi) - 1) * int(size * 0.9)
        if alto <= 520 or size <= 40:
            break
        size -= 2
    zona_top, zona_bot = 300, top_img - 50          # sotto la barra in alto di Instagram, sopra il dipinto
    y = zona_top + max(0, (zona_bot - zona_top - alto) // 2)
    for b in blocchi:
        for riga in b:
            lw = d.textlength(" ".join(x for x, _ in riga), font=f)
            x = (RW - lw) / 2
            for kk, (parola, ros) in enumerate(riga):
                t = parola + (" " if kk < len(riga) - 1 else "")
                d.text((x, y), t, font=f, fill=accento if ros else (255, 255, 255))
                x += d.textlength(t, font=f)
            y += int(size * 1.28)
        y += int(size * 0.9)
    return img


# 14/12: Gabriele preferisce l'impaginazione delle prime citazioni (M: Montserrat Bold bianco con ombra, parole finali
# nel colore della pagina) sui suoi sfondi; restano 4 caratteri alternativi (/fontfrase M|A|B|C|D)
FONT_FRASE = {
    "M": ("../montserrat_bold.ttf", None, False, "cartiglio come le citazioni", 84),
    "A": ("PlayfairDisplay.ttf", "Bold", False, "Playfair Display", 92),
    "B": ("Cinzel.ttf", "Bold", True, "Cinzel", 80),
    "C": ("BebasNeue-Regular.ttf", None, True, "Bebas Neue", 135),
    "D": ("CormorantGaramond.ttf", "Bold", False, "Cormorant Garamond", 104),
}


def font_scelto() -> str:
    try:
        v = (pagine._base_data() / "frasi_font.txt").read_text().strip().upper()
        return v if v in FONT_FRASE else "M"
    except OSError:
        return "M"


def imposta_font(lettera: str) -> None:
    (pagine._base_data() / "frasi_font.txt").write_text(lettera.upper())


def _font_frase(size: int, lettera: str | None = None):
    nome, var, maiu = FONT_FRASE[lettera or font_scelto()][:3]
    f = ImageFont.truetype(str(config.ROOT / "assets" / "fonts" / nome), size)
    if var:
        try:
            f.set_variation_by_name(var)
        except Exception:
            pass
    return f, maiu


def sfondi_libreria() -> list[Path]:
    """Gli sfondi con lo scheletro e il nero in alto mandati da Gabriele (14/12): zero costi, stile suo."""
    d = config.ROOT / "assets" / "frasi_sfondi" / pagine.corrente()
    return sorted(d.glob("*.jpg")) if d.exists() else []


def _prossimo_sfondo() -> Path | None:
    tutti = sfondi_libreria()
    if not tutti:
        return None
    f = pagine._base_data() / "frasi_sfondi_usati.json"
    import json
    try:
        usati = json.loads(f.read_text())
    except Exception:
        usati = []
    liberi = [p for p in tutti if p.name not in usati] or tutti
    scelto = random.choice(liberi)
    usati = ([u for u in usati if u != scelto.name] + [scelto.name])[-max(1, len(tutti) - 2):]
    try:
        f.write_text(json.dumps(usati))
    except OSError:
        pass
    return scelto


SCELTA_TOOL = {
    "name": "sfondo_scelto",
    "description": "Gli sfondi più adatti alla frase, dal migliore.",
    "input_schema": {"type": "object", "properties": {"sfondi": {"type": "array", "items": {"type": "string"},
        "description": "I nomi file dei 3 sfondi più adatti al senso della frase, dal migliore."}},
        "required": ["sfondi"], "additionalProperties": False}}


def scegli_sfondo(testo: str) -> Path | None:
    """14/12, Gabriele: il bot abbina da solo la foto alla frase. Ogni sfondo ha una scheda (scena e temi) in
    schede.json; il modello di testo sceglie tra quelli non ancora usati nel giro (frazione di centesimo). Nessuno
    sfondo si ripete finché non sono usciti tutti; poi il giro ricomincia."""
    import json
    tutti = sfondi_libreria()
    if not tutti:
        return None
    try:
        schede = json.loads((tutti[0].parent / "schede.json").read_text())
    except Exception:
        schede = {}
    nomi = {p.name: p for p in tutti}
    f = pagine._base_data() / "frasi_sfondi_usati.json"
    try:
        usati = [u for u in json.loads(f.read_text()) if u in nomi]
    except Exception:
        usati = []
    liberi = [n for n in nomi if n not in usati]
    if not liberi:                       # giro finito: si ricomincia
        usati, liberi = [], list(nomi)
    descritti = {k: v for k, v in schede.items() if k in liberi}
    nome = None
    if len(descritti) >= 2:              # Gabriele 14/12: mai lo stesso sfondo finché non sono usciti tutti
        elenco = "\n".join(f"{k}: {v}" for k, v in descritti.items())
        try:
            out = writer._tool_call(
                "Abbini una frase per un post Instagram di psicologia maschile allo sfondo illustrato più adatto: "
                "la scena deve raccontare lo stesso senso della frase (situazione, emozione, dinamica tra lui e lei).",
                [{"type": "text", "text": f"Sfondi disponibili:\n{elenco}\n\nFrase:\n"
                  + testo.replace('[[', '').replace(']]', '').replace('**', '')}],
                SCELTA_TOOL, model=writer.modello_testo(config.CHECK_MODEL), max_tokens=300)
            nome = next((n for n in (out.get("sfondi") or []) if n in liberi), None)
        except Exception:
            log.exception("Sfondo non scelto dal modello")
    if nome is None:
        nome = random.choice(liberi)
    usati.append(nome)
    try:
        f.write_text(json.dumps(usati))
    except OSError:
        pass
    log.info("Frase: sfondo %s (%d/%d del giro)", nome, len(usati), len(nomi))
    return nomi[nome]


def impagina_libreria(sfondo: Image.Image, testo: str, accento: tuple, lettera: str | None = None) -> Image.Image:
    """Frase nel nero in alto dello sfondo (come gli sfondi di Gabriele), niente riquadri né sfocature."""
    import numpy as np
    sc = sfondo.convert("RGB")
    sc = sc.resize((W, int(sc.height * W / sc.width)), Image.LANCZOS)
    if sc.height >= H:
        # sfondi 9:16: si inquadra la parte con il personaggio lasciando sopra ~40% di nero per la frase
        gg = np.asarray(sc.convert("L")).astype(np.int16)
        scure = np.percentile(gg, 99, axis=1) < 32
        inizio = 0
        while inizio < len(scure) and scure[inizio]:
            inizio += 1
        top = int(min(max(0, inizio - H * 0.40), sc.height - H))
        img = sc.crop((0, top, W, top + H))
    else:
        img = sc.resize((W, H), Image.LANCZOS)
    g = np.asarray(img.convert("L")).astype(np.int16)
    righe_scure = np.percentile(g, 99, axis=1) < 32
    nero = 0
    while nero < H and righe_scure[nero]:
        nero += 1
    nero = max(int(H * 0.25), min(nero, int(H * 0.55)))
    d = ImageDraw.Draw(img)
    testo = testo.strip()
    if "[[" not in testo and len(testo.split()) > 3:
        testo = re.sub(r"(\S+\s+\S+)\s*$", r"[[\1]]", testo)
    _, maiu = _font_frase(40, lettera)
    if maiu:
        testo = testo.upper()
    paragrafi = [p for p in re.split(r"\n\s*\n|\n", testo) if p.strip()]
    m = int(W * 0.09)
    area_top, area_bot = int(H * 0.06), nero - int(H * 0.05)
    size = FONT_FRASE[lettera or font_scelto()][4]
    interl = 1.22 if (lettera or font_scelto()) == "M" else 1.15
    while True:
        f, _ = _font_frase(size, lettera)
        blocchi = [_righe(d, p, f, W - 2 * m) for p in paragrafi]
        alto = sum(len(b) for b in blocchi) * int(size * interl) + (len(blocchi) - 1) * int(size * 0.45)
        if alto <= area_bot - area_top or size <= 44:
            break
        size -= 3
    y = area_top + max(0, (area_bot - area_top - alto) // 2)
    for b in blocchi:
        for riga in b:
            lw = d.textlength(" ".join(x for x, _ in riga), font=f)
            x = (W - lw) / 2
            for kk, (parola, ros) in enumerate(riga):
                t = parola + (" " if kk < len(riga) - 1 else "")
                if (lettera or font_scelto()) == "M":
                    d.text((x + 2, y + 3), t, font=f, fill=(0, 0, 0))
                d.text((x, y), t, font=f, fill=accento if ros else (245, 240, 232))
                x += d.textlength(t, font=f)
            y += int(size * interl)
        y += int(size * 0.45)
    img.info["box_testo"] = (0, 0, W, nero)
    return img


PAROLE_TOOL = {
    "name": "citazione_pronta",
    "description": "La frase pronta per il cartiglio: testo, parole chiave e firma dell'autore se va tenuta.",
    "input_schema": {"type": "object", "properties": {
        "testo": {"type": "string", "description":
            "SOLO la frase, senza l'autore e senza virgolette intorno, con le stesse parole dell'originale. Se è "
            "tutta in MAIUSCOLO riscrivila con maiuscole e minuscole normali. 1-3 parole chiave (il concetto o il "
            "contrasto) tra ** ** (vanno in rosso)."},
        "firma": {"type": "string", "description":
            "Autore (e opera, se indicata) SOLO se è un autore classico o storico riconosciuto: filosofi, scrittori, "
            "poeti, condottieri, personaggi storici (es. 'Ovidio, L'arte di amare', 'Seneca', 'Nietzsche'). "
            "Stringa VUOTA se l'autore è una celebrità o un personaggio di oggi (attori, cantanti, sportivi, "
            "influencer, es. Johnny Depp, Keanu Reeves), se è anonimo o se non c'è autore: quelle attribuzioni "
            "sono spesso inventate e la frase deve restare senza nome."}},
        "required": ["testo", "firma"], "additionalProperties": False}}


def _senza_autore(testo: str) -> str:
    """Toglie a mano una riga finale di firma ("- Johnny Depp sulle relazioni -", "— Seneca") e le virgolette."""
    righe = [r for r in testo.strip().splitlines() if r.strip()]
    if len(righe) > 1 and re.match(r"^\s*[-–—~]", righe[-1]):
        righe = righe[:-1]
    t = "\n".join(righe).strip()
    t = re.sub(r"\s*[-–—]\s*[A-ZÀ-Ü][^.!?\n]{2,60}[-–—]?\s*$", "", t) if re.search(r"[.!?\"”»]\s*[-–—]", t) else t
    t = t.strip().strip('"“”«»').strip()
    if t.isupper():
        t = t.lower()
        t = re.sub(r"(^|[.!?]\s+)([a-zà-ù])", lambda m: m.group(1) + m.group(2).upper(), t)
    return t


def prepara_citazione(testo: str) -> tuple[str, str]:
    """14/12, Gabriele: (frase con le parole rosse, firma). L'autore va in piccolo sotto la frase, con un carattere
    elegante, e solo se è un autore classico o storico; con le celebrità di oggi (Johnny Depp & co.) si toglie."""
    grezzo = re.sub(r"\[\[(.+?)\]\]", r"**\1**", testo.strip())
    try:
        out = writer._tool_call(
            "Prepari frasi e citazioni per i post Instagram di AttraiSeduci (psicologia maschile): italiano "
            "corretto, nessuna parola cambiata.",
            [{"type": "text", "text": grezzo}], PAROLE_TOOL,
            model=writer.modello_testo(config.CHECK_MODEL), max_tokens=500)
        t = (out.get("testo") or "").strip().strip('"“”«»').strip()
        firma = (out.get("firma") or "").strip().strip("-–—").strip()
        base = {w.strip(".,;:!?\"“”«»*").lower() for w in grezzo.replace("**", "").split()}
        nuove = [w.strip(".,;:!?\"“”«»*").lower() for w in t.replace("**", "").split()]
        if t and nuove and sum(w in base for w in nuove) >= 0.85 * len(nuove):
            if "**" not in t:
                t = re.sub(r"(\S+\s+\S+)\s*$", r"**\1**", t) if len(t.split()) > 3 else t
            return t, firma
    except Exception:
        log.exception("Citazione non preparata")
    t = _senza_autore(grezzo)
    if "**" not in t and len(t.split()) > 3:
        t = re.sub(r"(\S+\s+\S+)\s*$", r"**\1**", t)
    return t, ""


def segna_parole(testo: str) -> str:
    return prepara_citazione(testo)[0]


FONT_FIRMA = config.ROOT / "assets" / "fonts" / "Lora-Italic.ttf"


def _font_firma(size: int):
    f = ImageFont.truetype(str(FONT_FIRMA), size)
    try:
        f.set_variation_by_name("Medium Italic")
    except Exception:
        pass
    return f


def _unisci_righe(d, testo: str, f, larg: int) -> str:
    """Post 348 (26/12): gli a capo della frase originale inglese, in italiano, lasciavano una parola da sola su una
    riga ("...con gli / uomini / che hanno..."). Se una riga non ci sta, gli a capo a metà frase diventano spazi
    (restano quelli dopo un punto e le righe vuote) e la frase va a capo da sola."""
    pezzi = [x for x in testo.split("\n") if x.strip()]
    if len(storie._righe(d, testo, f, larg)) <= len(pezzi):
        return testo
    testo = re.sub(r"(?<=[^\s.!?:;…\"”»*\]])[ \t]*\n(?=[ \t]*\S)", " ", testo)

    def a_capo(parole, w):
        righe, cur = [], []
        for p in parole:
            prova = " ".join(cur + [p]).replace("**", "").replace("[[", "").replace("]]", "")
            if cur and d.textlength(prova, font=f) > w:
                righe.append(cur)
                cur = [p]
            else:
                cur.append(p)
        return righe + ([cur] if cur else [])

    out = []
    for par in testo.split("\n"):        # niente parola sola nell'ultima riga: righe un po' più corte, stesse righe
        parole = par.split()
        righe = a_capo(parole, larg)
        if len(righe) > 1 and len(righe[-1]) == 1:
            for w in range(larg - 10, int(larg * 0.7), -10):
                prova = a_capo(parole, w)
                if len(prova) == len(righe) and len(prova[-1]) > 1:
                    righe = prova
                    break
        out.append("\n".join(" ".join(r) for r in righe) if parole else par)
    return "\n".join(out)


def _disegna_cartiglio(img: Image.Image, testo: str, y0: int, size: int, handle: str, firma: str = "") -> Image.Image:
    """Cartiglio delle citazioni di Gabriele (fondo crema, bordo scuro, ombra, testo scuro, parole chiave rosse)."""
    W_, H_ = img.size
    d = ImageDraw.Draw(img)
    f = storie._font(storie.FONT_BOLD, size)
    larg = int(W_ * 0.78)
    testo = _unisci_righe(d, testo, f, larg)
    righe = storie._righe(d, testo, f, larg)
    passo = int(size * 1.26)
    h = len(righe) * passo + int(size * 1.4) + (int(size * 1.05) if firma else 0)
    x0, x1 = int(W_ * 0.085), int(W_ * 0.915)
    d.rectangle((x0 + 8, y0 + 8, x1 + 8, y0 + h + 8), fill=(40, 30, 20))
    d.rectangle((x0, y0, x1, y0 + h), fill=(244, 234, 210), outline=(60, 45, 30), width=5)
    y = y0 + int(size * 0.62)
    for r in righe:
        lw = sum(d.textlength(t, font=f) for par in r for t, _ in par) + d.textlength(" ", font=f) * (len(r) - 1)
        x = (W_ - lw) / 2
        for par in r:
            for t, ros in par:
                d.text((x, y), t, font=f, fill=(222, 0, 20) if ros else (35, 28, 22))
                x += d.textlength(t, font=f)
            x += d.textlength(" ", font=f)
        y += passo
    if firma:     # l'autore in piccolo, corsivo elegante, sotto la frase
        ff = _font_firma(max(24, int(size * 0.6)))
        t = "— " + firma
        while d.textlength(t, font=ff) > larg and len(t) > 10:
            t = t[:-2].rstrip(" ,") + "…"
        d.text(((W_ - d.textlength(t, font=ff)) / 2, y + int(size * 0.12)), t, font=ff, fill=(110, 72, 45))
    fs = storie._font(storie.FONT_BOLD, 30)
    tag = "@" + handle
    w = d.textlength(tag, font=fs)
    d.text(((W_ - w) / 2 + 2, H_ - 62), tag, font=fs, fill=(0, 0, 0))
    d.text(((W_ - w) / 2, H_ - 64), tag, font=fs, fill=(255, 255, 255))
    return img


def _misura_cartiglio(testo: str, W_: int, size: int, firma: str = "") -> int:
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    f = storie._font(storie.FONT_BOLD, size)
    testo = _unisci_righe(d, testo, f, int(W_ * 0.78))
    return len(storie._righe(d, testo, f, int(W_ * 0.78))) * int(size * 1.26) + int(size * 1.4) \
        + (int(size * 1.05) if firma else 0)


def _scena_sotto(sc: Image.Image, WS: int, HS: int, serve: int, testa: float | None = None) -> Image.Image:
    """La scena intera nella parte sotto il cartiglio (da y=serve in giù), con fondo sfocato e scuro e una
    sfumatura morbida sul bordo alto, così non si vede lo stacco.
    testa: dove comincia la testa del personaggio (0-1). Se la scena non ci sta tutta si taglia il cielo SOPRA la
    testa, non il corpo sotto (Gabriele 26/12, post 348: "lo scheletro non si vede è troppo in basso")."""
    from PIL import ImageEnhance
    fondo = sc.resize((WS, HS), Image.LANCZOS).filter(ImageFilter.GaussianBlur(30))
    fondo = ImageEnhance.Brightness(fondo).enhance(0.35)
    alto = HS - serve
    # larga quanto il post se così si vedono almeno due terzi della scena (si perde il fondo, la testa resta);
    # altrimenti più stretta, ai lati la stessa scena sfocata
    k = WS / sc.width
    if alto < sc.height * k * 0.65:
        k = alto / (sc.height * 0.65)
    piccola = sc.resize((round(sc.width * k), round(sc.height * k)), Image.LANCZOS)
    if piccola.width > WS:
        x = (piccola.width - WS) // 2
        piccola = piccola.crop((x, 0, x + WS, piccola.height))
    if piccola.height > alto:
        top = 0
        if testa is not None:
            # la testa appena sotto la sfumatura del bordo alto: si vede il personaggio, non il cielo vuoto
            margine = min(140, alto // 5) + 30
            top = max(0, min(int(testa * piccola.height) - margine, piccola.height - alto))
        piccola = piccola.crop((0, top, piccola.width, top + alto))
    maschera = Image.new("L", piccola.size, 255)
    sfuma = min(140, piccola.height // 5)
    d = ImageDraw.Draw(maschera)
    for i in range(sfuma):
        d.line([(0, i), (piccola.width, i)], fill=int(255 * i / sfuma))
    lati = min(90, piccola.width // 8) if piccola.width < WS else 0
    if lati:
        import numpy as np
        m = np.asarray(maschera).astype(np.float32)
        rampa = np.clip(np.arange(piccola.width) / lati, 0, 1) * np.clip((piccola.width - 1 - np.arange(piccola.width)) / lati, 0, 1)
        maschera = Image.fromarray((m * rampa[None, :]).astype(np.uint8))
    fondo.paste(piccola, ((WS - piccola.width) // 2, HS - piccola.height), maschera)
    return fondo


def impagina_cartiglio(sfondo: Image.Image, testo: str, testa: float | None = None) -> Image.Image:
    """14/12, Gabriele: le frasi come le sue citazioni (cartiglio crema, parole chiave rosse, @pagina in basso) sul
    suo sfondo con lo scheletro. Formato post 4:5: la copertina deve leggersi tutta anche nell'anteprima del profilo
    (griglia 3:4 al centro), quindi il cartiglio sta dentro la zona sicura e il testo è grande."""
    import numpy as np
    WS, HS = 1080, 1440   # 16/12: 3:4, il formato che Instagram usa ora per i post (non taglia più ai lati)
    testo, firma = prepara_citazione(testo)
    size = 64
    while size > 44 and _misura_cartiglio(testo, WS, size, firma) > HS * 0.40:
        size -= 2
    h_box = _misura_cartiglio(testo, WS, size, firma)
    sc = sfondo.convert("RGB")
    sc = sc.resize((WS, round(sc.height * WS / sc.width)), Image.LANCZOS)
    g = np.asarray(sc.convert("L")).astype(np.int16)
    scure = np.percentile(g, 99, axis=1) < 40
    nero = 0
    while nero < len(scure) and scure[nero]:
        nero += 1
    serve = int(HS * 0.07) + h_box + int(HS * 0.05)        # nero da tenere sopra la scena
    # testa: dove comincia la testa del personaggio (0 = in alto, 1 = in basso). Il cartiglio non la copre mai.
    testa_px = int(testa * sc.height) if testa is not None else None
    if nero < serve - int(HS * 0.04) or (testa_px is not None and testa_px < serve + 20):
        # Gabriele 18/12 ("tagliata malissimo"): la scena generata non lascia abbastanza scuro in alto e il
        # cartiglio copriva la testa dello scheletro. Allora la scena si rimpicciolisce e scende sotto il cartiglio,
        # intera, e sopra e ai lati si riempie con la stessa scena sfocata e scurita.
        sc = _scena_sotto(sc, WS, HS, serve, testa)
        nero = serve
    if sc.height >= HS:
        top = max(0, min(nero - serve, sc.height - HS))      # si taglia sopra il nero in più, poi il fondo della scena
        sc = sc.crop((0, top, WS, top + HS))
        nero_out = nero - top
    else:
        sc = sc.resize((WS, HS), Image.LANCZOS)
        nero_out = int(nero * HS / sc.height)
    y0 = max(int(HS * 0.06), (min(nero_out, int(HS * 0.55)) - h_box) // 2)
    try:
        handle = writer.load_brand().get("handle") or pagine.corrente()
    except Exception:
        handle = pagine.corrente()
    return _disegna_cartiglio(sc, testo, y0, size, handle, firma)


ULTIMO_SFONDO = ""     # nome dello sfondo usato dall'ultima crea(): si salva nel post per le correzioni
NUOVA_OGNI_VOLTA = True   # Gabriele 17/12: per ogni post singolo una scena nuova col personaggio (circa 3 centesimi)

SCENA_TOOL = {
    "name": "scena_frase",
    "description": "La scena da illustrare per la frase.",
    "input_schema": {"type": "object", "properties": {
        "scena": {"type": "string", "description": "Una riga in italiano che completa 'il personaggio ...': luogo, momento, "
                                                   "cosa fa, postura e sguardo, ed eventualmente lei sullo sfondo."}},
        "required": ["scena"]},
}


TESTA_TOOL = {
    "name": "posizione_personaggio",
    "description": "Dove si trova il personaggio principale (l'avatar della pagina) nell'immagine.",
    "input_schema": {"type": "object", "properties": {
        "testa": {"type": "number", "description": "Altezza del punto più alto della testa (cappello compreso) del "
                                                  "personaggio principale, da 0 (bordo alto) a 1 (bordo basso)."}},
        "required": ["testa"]},
}


def trova_testa(p: Path) -> float | None:
    """Gabriele 18/12: 'il bot deve capire che c'è un avatar'. Un modello economico guarda la scena e dice dove
    comincia la testa del personaggio, così il cartiglio non la copre. Il risultato si salva accanto all'immagine."""
    import json
    try:
        data = p.read_bytes()
        out = writer._tool_call(
            "Guardi un'illustrazione e indichi dove si trova la testa del personaggio principale (l'avatar della "
            "pagina: per AttraiSeduci lo scheletro col cappello, per le altre pagine il loro personaggio).",
            [writer._image_block(data, 768), {"type": "text", "text": "Dove comincia la testa del personaggio?"}],
            TESTA_TOOL, model=writer.modello_testo(config.CHECK_MODEL), max_tokens=200)
        t = float(out.get("testa"))
        if not 0 <= t <= 1:
            return None
        p.with_suffix(".json").write_text(json.dumps({"testa": t}))
        log.info("Frase: testa del personaggio a %.0f%% dell'altezza", t * 100)
        return t
    except Exception as e:
        log.warning("Posizione del personaggio non trovata: %s", e)
        return None


def _testa_personaggio(sf: Path) -> float | None:
    import json
    if sf.name != "scena_generata.jpg":
        return None
    try:
        return float(json.loads(sf.with_suffix(".json").read_text())["testa"])
    except Exception:
        return trova_testa(sf)


def scena_nuova(testo: str, jdir: Path) -> Path | None:
    """Scena nuova col personaggio della pagina, pensata per QUESTA frase (situazione, emozione, dinamica), con la
    metà alta scura per il cartiglio. Mai la stessa delle ultime 10. None se non riesce (si usa la libreria)."""
    import json
    from .cta_illustrata import personaggio_pagina
    pers = personaggio_pagina()
    if pers is None:
        return None
    f = pagine._base_data() / "frasi_scene_usate.json"
    try:
        recenti = json.loads(f.read_text())[-10:]
    except Exception:
        recenti = []
    pulito = testo.replace("[[", "").replace("]]", "").replace("**", "")
    try:
        out = writer._tool_call(
            "Sei l'art director di una pagina Instagram di psicologia maschile. Per una frase inventi la scena di "
            "un'illustrazione con il personaggio della pagina: deve raccontare lo stesso senso della frase "
            "(situazione, emozione, dinamica tra lui e lei), elegante e cinematografica, di notte o in penombra. "
            "Concreta e visiva, una riga. Niente scritte, niente telefoni con testo leggibile. Il personaggio non fuma "
            "a meno che la pagina sia AttraiSeduci.",
            [{"type": "text", "text": f"Pagina: {pagine.corrente()}\nFrase:\n{pulito}\n\nScene già usate di recente "
              "(non ripeterle):\n" + ("\n".join(recenti) or "(nessuna)")}],
            SCENA_TOOL, model=writer.modello_testo(config.CHECK_MODEL), max_tokens=300)
        descr = (out.get("scena") or "").strip().rstrip(".")
    except Exception:
        log.exception("Scena per la frase non pensata")
        descr = ""
    if not descr:
        descr = random.choice(SCENE)
    img = None
    for _ in range(2):
        img = _scena(pers, descr, "elegante")
        if img is not None:
            break
    if img is None:
        return None
    jdir.mkdir(parents=True, exist_ok=True)
    p = jdir / "scena_generata.jpg"
    img.convert("RGB").save(p, "JPEG", quality=95)
    try:
        f.write_text(json.dumps((recenti + [descr])[-20:], ensure_ascii=False))
    except OSError:
        pass
    log.info("Frase: scena nuova generata (%s)", descr[:80])
    return p.resolve()


def crea(testo: str, jdir: Path, stile: str = "elegante", sfondo: str = "") -> Path | None:
    """La slide-frase finita (con il marchio della pagina), oppure None se la pagina non ha un personaggio.
    sfondo: nome di uno sfondo della libreria da riusare (correzioni: la frase cambia, la scena resta)."""
    global ULTIMO_SFONDO
    from .cta_illustrata import personaggio_pagina
    from . import images
    if not testo.strip():
        return None
    jdir.mkdir(parents=True, exist_ok=True)
    if stile == "muro":                    # Gabriele 27/12: post singoli di AttraiSeduci sul muro col faretto
        from . import muro
        img = muro.crea_ai(testo)                 # 27/12: lettere 3D come i suoi esempi (circa 3 centesimi)
        box = None
        if img is None:
            img, box = muro.crea(testo)           # riserva gratis, fatta col codice
        try:
            img = images.add_brand_mark(img, writer.load_brand(), avoid=[box] if box else None)
        except Exception:
            log.exception("Marchio non messo sulla frase (muro)")
        out = jdir / "frase.jpg"
        img.save(out, "JPEG", quality=95, subsampling=0)
        return out
    pal = storie.PALETTE_PAGINA.get(pagine.corrente()) or {"accento": "#E5605A"}
    acc = pal["accento"].lstrip("#")
    accento = tuple(int(acc[i:i + 2], 16) for i in (0, 2, 4))
    sf = None
    if sfondo and stile != "reel":
        sp = Path(sfondo)
        if sp.is_absolute() and sp.exists():             # scena generata apposta per questo post: si riusa
            sf = sp
        else:
            sf = next((p for p in sfondi_libreria() if p.name == sfondo), None)
    if sf is None and stile != "reel" and NUOVA_OGNI_VOLTA:
        # Gabriele 17/12: "i post singoli generati ogni volta nuovi in base al contesto, spendiamo quei 3 centesimi"
        sf = scena_nuova(testo, jdir)
    if sf is None:
        sf = scegli_sfondo(testo) if stile != "reel" else None
    ULTIMO_SFONDO = ("" if sf is None else str(sf) if sf.name == "scena_generata.jpg" else sf.name)
    if sf is not None:                      # sfondi di Gabriele: niente immagine da generare (costo zero)
        if (font_scelto() or "M") == "M":    # come le sue citazioni: cartiglio e @pagina (niente logo sopra)
            img = impagina_cartiglio(Image.open(sf), testo, testa=_testa_personaggio(sf))
        else:
            img = impagina_libreria(Image.open(sf), testo, accento)
            try:
                box = img.info.get("box_testo")
                img = images.add_brand_mark(img, writer.load_brand(), avoid=[box] if box else None)
            except Exception:
                log.exception("Marchio non messo sulla frase")
        out = jdir / "frase.jpg"
        img.save(out, "JPEG", quality=95, subsampling=0)
        return out
    pers = personaggio_pagina()
    if pers is None:
        return None
    scena = None
    for _ in range(2):
        scena = _scena(pers, random.choice(SCENE), stile)
        if scena is not None:
            break
    if scena is None:
        return None
    pal = storie.PALETTE_PAGINA.get(pagine.corrente()) or {"accento": "#E5605A"}
    acc = pal["accento"].lstrip("#")
    accento = tuple(int(acc[i:i + 2], 16) for i in (0, 2, 4))
    if stile == "reel":       # come i suoi reel: fascia nera, testo tutto bianco (colore solo se segnato), niente logo
        img = impagina_reel(scena, testo, accento)
    else:                     # Gabriele 14/12: frasi e citazioni nello stile elegante (frase sulla scena, logo)
        img = impagina(scena, testo, accento)
        try:
            box = img.info.get("box_testo")
            img = images.add_brand_mark(img, writer.load_brand(), avoid=[box] if box else None)
        except Exception:
            log.exception("Marchio non messo sulla frase")
    out = jdir / "frase.jpg"
    img.save(out, "JPEG", quality=95, subsampling=0)
    return out


def carosello(brand: dict, rules: list, recent: dict, frase: str) -> tuple[dict, list[Path]]:
    """Gabriele 14/12: "prima slide lo scheletro con la frase, poi nelle slide dopo la spieghiamo". Carosello:
    1) la frase (testo identico) sulla scena con il personaggio, stile elegante; 2..n) la spiegazione scritta nello
    stile dei nostri caroselli; ultima) CTA approvata con lo scheletro."""
    from datetime import datetime, timezone
    from . import crea, pipeline
    pulita = frase.replace("[[", "").replace("]]", "").strip()
    hint = ("La PRIMA slide è già fatta ed è questa frase, identica: «" + pulita + "». Scrivi le slide SUCCESSIVE che "
            "la spiegano: perché è vera, il meccanismo psicologico che c'è sotto, uno o due esempi concreti di vita "
            "reale, cosa deve fare il lettore. Ogni slide nasce dalla precedente. La prima slide del tuo carosello "
            "ripeti pure la frase (verrà sostituita), le altre non la ripetono.")
    post = crea.write_carousel(brand, rules, recent, hint)
    if post["slides"]:
        post["slides"][0].update({"testo": pulita, "blocchi": [{"testo": pulita}]})
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S") + f"_{random.randint(100, 999)}"
    jdir = config.DATA_DIR / "jobs" / f"frase_{stamp}"
    paths = crea.render_post(post, brand, jdir)
    prima = crea_in(frase, jdir, "elegante")
    if prima:
        paths[0] = prima
        post["slides"][0].update({"_via": "frase-personaggio", "_canva": {"tipo": "immagine"}})
    # CTA: quella approvata, con lo scheletro (penultima scritta + ultima con lo scheletro, o una sola se breve)
    testo_cta = (post.get("_testo_cta_finale") or "").strip()
    if testo_cta and post["slides"] and post["slides"][-1].get("e_cta"):
        try:
            sk = pipeline._cta_con_scheletro(post, pipeline.parti_cta(testo_cta), jdir, paths[:1])
        except Exception:
            log.exception("CTA con lo scheletro non creata (frase)")
            sk = None
        if sk:
            (p1, i1), extra = sk
            post["slides"] = post["slides"][:-1] + [{**i1, "e_cta": True}]
            paths = paths[:-1] + [p1]
            if extra:
                p2, i2 = extra
                post["slides"].append({**i2, "e_cta": True})
                paths.append(p2)
            for k, sl in enumerate(post["slides"], 1):
                sl["numero"] = k
    return post, paths


def crea_in(testo: str, jdir: Path, stile: str = "elegante") -> Path | None:
    jdir.mkdir(parents=True, exist_ok=True)
    return crea(testo, jdir, stile)
