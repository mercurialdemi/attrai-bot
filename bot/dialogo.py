"""Caroselli a DIALOGO (Gabriele 27/12, sul modello dei post di @convincimii che vendono di più).

Una sola scena per tutto il carosello: il personaggio della pagina (AttraiSeduci: lo scheletro) e un interlocutore
che crede a un mito comune. Ogni slide e' una battuta: l'inquadratura si stringe su chi parla, la battuta breve
dell'altro sta in alto a destra, quella principale in basso. Il personaggio smonta il mito a domande, l'altro
obietta come obietterebbe il lettore, e alla fine chiede "e come si fa?": li' arriva la CTA pronta del manuale.

La struttura e' fissa (e' un formato), l'AI scrive solo dentro il formato."""
from __future__ import annotations

import json
import logging
import random
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config, pagine, writer

log = logging.getLogger(__name__)

W, H = 1080, 1350
FONT_B = config.ROOT / "assets" / "poppins_semibold.ttf"
FONT_BB = config.ROOT / "assets" / "poppins_bold.ttf"
MARGINE = 90                       # dentro l'anteprima del profilo (taglio 3:4) e lontano dai bordi

ESEMPIO = """Esempio di STRUTTURA (pagina di coppia, non copiare il tema):
1. Lei: «Il patriarcato è la rovina della società.»   (attacco di lui: «Dimmi una cosa...»)
2. Lui: «Cosa intendi per patriarcato? Spesso questa parola viene usata per qualsiasi cosa non ti piaccia.»
3. Lei: «Non giustifico nessuna oppressione.»   (attacco di lui: «Nemmeno io.»)
4. Lui: «Nessuno la sta giustificando. Ma chiamarla oppressione è guardare la storia con gli occhi del 2026. Vedi...»
5. Lui: «Per 200.000 anni la sopravvivenza richiedeva specializzazione. Gli uomini cacciavano perché potevano permettersi di morire. Mentre le donne...»
6. Lei: «Ma questo rendeva le donne dipendenti...»   (attacco di lui: «Ingenua...»)
7. Lui: «Non era oppressione ma una divisione funzionale. Guarda così...»
...
12. Lei: «E oggi allora?»
13. Lui: «Oggi hai libertà che nessuna generazione ha mai avuto. Ma quella libertà ha un costo: confusione di ruoli.»
14. Lei: «Quindi dovremmo tornare indietro?»
15. Lui: «No. Ma dovresti capire che uomini e donne sono diversi e cercano cose diverse.»
16. Lei: «Ma come si capisce cosa vuole l'altro?»   (attacco di lui: «Prima bisogna capirsi.»)
→ poi la CTA del manuale."""

DIALOGO_TOOL = {
    "name": "dialogo",
    "description": "Carosello a dialogo tra il personaggio della pagina e un interlocutore",
    "input_schema": {
        "type": "object",
        "properties": {
            "tema": {"type": "string", "description": "il mito o la convinzione da smontare, in poche parole"},
            "dolore": {"type": "string", "description": "il dolore del lettore che c'è sotto"},
            "manuale": {"type": "string", "description": "id del manuale che risolve quel dolore, o vuoto"},
            "interlocutore": {"type": "string", "enum": ["uomo", "donna"],
                              "description": "chi crede al mito: di solito un ragazzo come il lettore"},
            "aspetto_interlocutore": {"type": "string",
                                      "description": "in inglese, una riga: età, aspetto, espressione (es. 'a 25 year "
                                                     "old man, short dark hair, frustrated and defensive look')"},
            "slides": {
                "type": "array",
                "items": {"type": "object", "properties": {
                    "chi": {"type": "string", "enum": ["interlocutore", "personaggio"],
                            "description": "chi dice la battuta principale di questa slide"},
                    "attacco": {"type": "string",
                                "description": "battuta brevissima dell'ALTRO prima della principale (max 6 parole), "
                                               "o vuoto. Usala in circa una slide su tre."},
                    "testo": {"type": "string", "description": "la battuta principale, max 35 parole"}},
                    "required": ["chi", "attacco", "testo"], "additionalProperties": False}},
        },
        "required": ["tema", "dolore", "manuale", "interlocutore", "aspetto_interlocutore", "slides"],
        "additionalProperties": False,
    },
}


def _storia_file() -> Path:
    return pagine._base_data() / "dialoghi_fatti.json"


def _storia() -> list[dict]:
    try:
        return json.loads(_storia_file().read_text(encoding="utf-8"))
    except Exception:
        return []


def _system(brand: dict, rules: list[dict]) -> str:
    voci = {str(m.get("id")): m for m in (brand.get("manuali") or []) if isinstance(m, dict) and m.get("id")}
    voci.update({k: v for k, v in (writer.catalogo_manuali() or {}).items() if k not in voci})
    elenco = "\n".join(f"- {mid}: {str((m or {}).get('dolori') or (m or {}).get('nome') or '')[:500]}"
                       for mid, m in voci.items() if writer.manuale_uscito(mid))
    return (
        f"Scrivi caroselli Instagram per la pagina {brand.get('nome', '')} nel formato DIALOGO.\n\n"
        "IL FORMATO\n"
        "- Due voci. L'INTERLOCUTORE crede a un mito comune che il lettore stesso crede (una frase che divide e fa "
        "commentare). Il PERSONAGGIO della pagina lo smonta, non con una lezione ma con domande, esempi concreti e "
        "risposte secche.\n"
        "- L'interlocutore obietta come obietterebbe il lettore: «Ma non è normale...?», «Quindi dovrei...?», «E "
        "allora?». Ogni sua obiezione è una che il lettore ha in testa.\n"
        "- Slide 1: l'interlocutore dice il mito, deciso, quasi provocatorio, in una frase. Il personaggio lo "
        "aggancia con un attacco brevissimo («Dimmi una cosa...»).\n"
        "- Ogni slide finisce lasciando aperta la successiva (puntini, domanda, «Guarda...», «Mentre...»), così si "
        "continua a scorrere.\n"
        "- Verso la fine il ribaltamento: il meccanismo psicologico vero che il lettore non vedeva.\n"
        "- ULTIMA slide: l'interlocutore chiede come si fa, cosa deve fare adesso. Il personaggio risponde con un "
        "attacco breve («Finalmente una domanda seria.»). Non spiegare la soluzione: dopo arriva la slide del "
        "manuale.\n"
        "- 12-16 slide. Battute brevi e parlate, max 35 parole, frasi corte. Il personaggio parla poco più "
        "dell'interlocutore. Niente elenchi, niente titoli.\n"
        "- Il personaggio non è mai gentile per forza: è diretto, un po' beffardo, mai volgare per niente, mai "
        "romantico.\n\n"
        + ESEMPIO + "\n\n"
        "IL MODO DI PENSARE DELLA PAGINA (il personaggio ragiona così):\n" + writer.guida_pagina(brand)[:6000]
        + "\n\nMANUALI (scegli quello il cui dolore è il tema; vuoto se nessuno):\n" + (elenco or "(nessuno)")
        + "\n\n" + writer.regola_genere(brand)
        + "\n\nScrivi in italiano naturale e parlato. Niente trattini lunghi, niente asterischi, niente emoji."
        + writer._rules_block(rules))


def scrivi(brand: dict, rules: list[dict], hint: str = "") -> dict:
    fatti = _storia()[-20:]
    gia = "\n".join(f"- {d.get('tema')}" for d in fatti)
    req = (f"Tema chiesto da Gabriele: {hint}\n" if hint else
           "Scegli tu il mito più forte da smontare oggi, su un dolore che porta a uno dei manuali.\n")
    content = [{"type": "text", "text": req + ("\nDialoghi già fatti (non ripetere il tema):\n" + gia if gia else "")}]
    d = writer._tool_call(_system(brand, rules), content, DIALOGO_TOOL, model=config.CAPTION_MODEL,
                          max_tokens=6000, cache_ora=True)
    slides = [s for s in d.get("slides") or [] if (s.get("testo") or "").strip()]
    for s in slides:
        s["testo"] = writer.censor(writer.clean_text(s["testo"]), brand)
        s["attacco"] = writer.censor(writer.clean_text(s.get("attacco") or ""), brand)
    try:
        from . import ortografia
        testi = ortografia.correggi([s["testo"] for s in slides] + [s["attacco"] for s in slides],
                                    "battute di un dialogo")
        n = len(slides)
        for i, s in enumerate(slides):
            s["testo"], s["attacco"] = testi[i], testi[n + i]
    except Exception as e:
        log.warning("Ortografia del dialogo non controllata: %s", e)
    d["slides"] = slides
    return d


# ------------------------------------------------------------------ immagine

def scena(d: dict, jdir: Path) -> Image.Image | None:
    """Una sola scena per tutto il carosello: l'interlocutore a sinistra, il personaggio a destra, vicini, entrambi
    ben riconoscibili, perché ogni slide stringe l'inquadratura su chi parla."""
    from .cta_illustrata import personaggio_pagina, _descrizione_personaggio
    from .images import _openai_edit
    pers = personaggio_pagina()
    if pers is None:
        return None
    desc, scheletro = _descrizione_personaggio()
    chi = ("an elegant skeleton in a dark pinstripe suit, white shirt, tie, red rose, BLACK hat with a RED band, "
           "confident and slightly mocking" if scheletro else desc)
    altro = d.get("aspetto_interlocutore") or ("a young man" if d.get("interlocutore") == "uomo" else "a young woman")
    prompt = (
        "Create a dark, cinematic, dramatic portrait image, like a moody oil painting or a film still: deep blacks, "
        "warm side light, rich reds. TWO characters close together, both from the chest up, both faces large and "
        f"clearly visible. On the LEFT half: {altro}, looking a bit away, with a strong readable emotion. On the "
        f"RIGHT half, slightly behind and leaning towards them: the character from the reference image: {chi}, "
        "looking at them with a knowing, slightly mocking expression. COMPOSITION IS STRICT: both characters (heads, "
        "faces, hats, shoulders) stay ENTIRELY in the TOP 50% of the image. The BOTTOM 50% is empty dark space (a "
        "dark table, deep shadow, a dark wall), with no people, no hands and no important objects, because the text "
        "goes there. Vertical 4:5. No text, no letters, no logo. Everyone fully dressed, nothing "
        "suggestive. The character does not smoke unless it is the skeleton.")
    ref = pers.convert("RGB")
    r = min(1088 / ref.width, 1360 / ref.height)
    ref = ref.resize((int(ref.width * r), int(ref.height * r)), Image.LANCZOS)
    base = Image.new("RGB", (1088, 1360), (14, 10, 8))
    base.paste(ref, ((1088 - ref.width) // 2, (1360 - ref.height) // 2))
    for _ in range(2):
        try:
            img = _openai_edit(base, prompt)
        except Exception:
            log.exception("Scena del dialogo non generata")
            img = None
        if img is not None:
            img = _copri(img.convert("RGB"), (W, H))
            jdir.mkdir(parents=True, exist_ok=True)
            img.save(jdir / "scena_dialogo.jpg", "JPEG", quality=95)
            return img
    return None


def _copri(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    r = max(size[0] / img.width, size[1] / img.height)
    img = img.resize((round(img.width * r), round(img.height * r)), Image.LANCZOS)
    x, y = (img.width - size[0]) // 2, (img.height - size[1]) // 2
    return img.crop((x, y, x + size[0], y + size[1]))


def _inquadra(sc: Image.Image, chi: str, k: int) -> Image.Image:
    """Stringe sull'interlocutore (sinistra) o sul personaggio (destra), con un leggero zoom diverso a ogni slide."""
    z = 1.22 + 0.05 * (k % 3)
    w, h = round(W / z), round(H / z)
    x = 0 if chi == "interlocutore" else W - w
    y = 0                                  # dall'alto: i personaggi restano su, il fondo scuro resta libero per il testo
    return sc.crop((x, y, x + w, y + h)).resize((W, H), Image.LANCZOS)


def _font(p: Path, s: int):
    return ImageFont.truetype(str(p), s)


def _a_capo(d: ImageDraw.ImageDraw, t: str, f, larg: int) -> list[str]:
    righe, cur = [], ""
    for w in t.split():
        prova = (cur + " " + w).strip()
        if d.textlength(prova, font=f) <= larg or not cur:
            cur = prova
        else:
            righe.append(cur)
            cur = w
    if cur:
        righe.append(cur)
    return righe


def _scrivi(img: Image.Image, righe: list[str], f, x: int, y: int, a_destra: bool, interl: int) -> int:
    """Testo bianco con ombra morbida scura (come convincimi). Restituisce la y sotto l'ultima riga."""
    ombra = Image.new("L", img.size, 0)
    od = ImageDraw.Draw(ombra)
    d = ImageDraw.Draw(img)
    yy = y
    pos = []
    for r in righe:
        w = d.textlength(r, font=f)
        xx = x - w if a_destra else x
        pos.append((xx, yy, r))
        od.text((xx, yy + 3), r, font=f, fill=255)
        yy += interl
    ombra = ombra.filter(ImageFilter.GaussianBlur(9))
    nero = Image.new("RGB", img.size, (0, 0, 0))
    img.paste(nero, (0, 0), ombra.point(lambda v: min(255, int(v * 1.6))))
    d = ImageDraw.Draw(img)
    for xx, yy_, r in pos:
        d.text((xx, yy_), r, font=f, fill=(255, 255, 255))
    return yy


def _sfuma(img: Image.Image) -> Image.Image:
    """Scurisce il basso (dove va la battuta principale) e un po' l'alto a destra (l'attacco)."""
    g = Image.new("L", (1, H), 0)
    for y in range(H):
        t = y / H
        v = 0 if t < 0.44 else min(1.0, (t - 0.44) / 0.14) * 215
        g.putpixel((0, y), int(v))
    g = g.resize((W, H))
    return Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), img, g)


def slide(sc: Image.Image, s: dict, k: int, prima: bool) -> Image.Image:
    img = _sfuma(_inquadra(sc, s["chi"], k))
    d = ImageDraw.Draw(img)
    larg = W - 2 * MARGINE
    testo = s["testo"].strip()
    size = 70 if prima else (62 if len(testo) < 90 else 54 if len(testo) < 170 else 48)
    f = _font(FONT_BB if prima else FONT_B, size)
    righe = _a_capo(d, testo, f, larg)
    while len(righe) > 7 and size > 40:
        size -= 3
        f = _font(FONT_BB if prima else FONT_B, size)
        righe = _a_capo(d, testo, f, larg)
    interl = round(size * 1.22)
    # Gabriele 27/12: le scritte non vanno mai sui personaggi -> tutto nella metà bassa scura, attacco compreso
    fa = _font(FONT_BB, 46)
    ra = _a_capo(d, s["attacco"].strip(), fa, round(larg * 0.7)) if s.get("attacco") else []
    blocco = (len(ra) * 56 + 34 if ra else 0) + interl * len(righe)
    while round(H * 0.55) + blocco > H - 120 and size > 38:
        size -= 3
        f = _font(FONT_BB if prima else FONT_B, size)
        righe = _a_capo(d, testo, f, larg)
        interl = round(size * 1.22)
        blocco = (len(ra) * 56 + 34 if ra else 0) + interl * len(righe)
    y = max(round(H * 0.55), (H - 120) - blocco - 20) if blocco < H * 0.3 else round(H * 0.55)
    y = round(H * 0.55) + max(0, ((H - 120) - round(H * 0.55) - blocco) // 2)
    if ra:
        y = _scrivi(img, ra, fa, W - MARGINE, y, True, 56) + 34
    y0 = y
    _scrivi(img, righe, f, MARGINE, y0, False, interl)
    return img


# ------------------------------------------------------------------ carosello

def make(brand: dict, rules: list[dict], recent: dict, hint: str = "") -> tuple[dict, list[Path]]:
    d = scrivi(brand, rules, hint)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S") + f"_{random.randint(100, 999)}"
    jdir = config.DATA_DIR / "jobs" / f"dialogo_{stamp}"
    jdir.mkdir(parents=True, exist_ok=True)
    sc = scena(d, jdir)
    if sc is None:
        raise RuntimeError("Scena del dialogo non generata (immagini non disponibili).")
    paths, slides = [], []
    for k, s in enumerate(d["slides"], 1):
        p = jdir / f"slide_{k:02d}.jpg"
        im = slide(sc, s, k, k == 1)
        if k == 1:
            from . import images
            try:
                im = images.add_brand_mark(im, brand)
            except Exception:
                log.exception("Marchio non messo sul dialogo")
        im.convert("RGB").save(p, "JPEG", quality=95, subsampling=0)
        paths.append(p)
        voce = "Personaggio" if s["chi"] == "personaggio" else "Lui" if d.get("interlocutore") == "uomo" else "Lei"
        altro = "Lui" if voce == "Personaggio" and d.get("interlocutore") == "uomo" else \
            "Lei" if voce == "Personaggio" else "Personaggio"
        testo = (f"{altro}: {s['attacco']}\n" if s.get("attacco") else "") + f"{voce}: {s['testo']}"
        slides.append({"numero": k, "testo": testo, "testo_originale": "", "da_modificare": False, "e_cta": False,
                       "_via": "dialogo", "_canva": {"tipo": "immagine"}})
    out = {"concetto": d.get("tema", ""), "senso": d.get("tema", ""), "formato": "carosello",
           "natura": "didattico" if d.get("manuale") else "virale", "slides": slides}
    cap = writer.write_caption(out, "", brand, rules, recent)
    for k in ("slide_cta", "formato_post", "testo_slide_finale"):
        cap.pop(k, None)
    post = writer._finalize({**out, **cap})
    post["_originale"] = True
    if d.get("manuale") and writer.manuale_uscito(d["manuale"]):
        post["cta"] = {**(post.get("cta") or {}), "tipo": "manuale", "manuale": d["manuale"]}
    post["_idea"] = {"tema": d.get("tema"), "dolore": d.get("dolore"), "manuale": d.get("manuale"),
                     "formato": "dialogo", "tipo_hook": "dialogo-scontro"}
    from .pipeline import _cta_pronte
    try:
        cp = _cta_pronte(post, jdir, (W, H))
    except Exception:
        log.exception("CTA pronta non trovata per il dialogo")
        cp = None
    if cp:
        for t, sl in [x for x in cp if x]:
            sl["numero"] = len(paths) + 1
            paths.append(t)
            post["slides"].append(sl)
    try:
        f = _storia_file()
        f.write_text(json.dumps((_storia() + [{"tema": d.get("tema"), "dolore": d.get("dolore"),
                                               "quando": stamp}])[-60:], ensure_ascii=False))
    except OSError:
        pass
    return post, paths
