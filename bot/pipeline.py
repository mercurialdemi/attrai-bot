"""Passaggi comuni a link manuali e report: dal post sorgente al post pronto, e invio su Telegram."""
from __future__ import annotations

import logging
import asyncio
import re
from pathlib import Path

from telegram import InputMediaDocument, Message

from . import canva, config, diagnostica, images, instagram, storage, writer


def job_dir(src_url: str, suffix: str) -> Path:
    code = re.sub(r"\W", "", src_url.rstrip("/").split("/")[-1])
    return config.DATA_DIR / "jobs" / f"{code}_{suffix}"


def _testo_frase(slide: dict, owner: str = "") -> str:
    """Il testo della frase di un post singolo SENZA il marchio della pagina di origine (Gabriele 14/12: era
    uscito "Masculine @wayofmens" sopra la frase): via handle, nome della pagina e watermark."""
    wm = " ".join(str(slide.get("watermark_originale") or "").lower().split())
    own = (owner or "").lower().lstrip("@")
    blocchi = [(b.get("testo") or "").strip() for b in (slide.get("blocchi") or []) if (b.get("testo") or "").strip()]
    def marchio(t: str) -> bool:
        tl = " ".join(t.replace("[[", "").replace("]]", "").lower().split())
        if "@" in tl or (own and own in tl.replace(" ", "")):
            return True
        if wm and (tl in wm or wm in tl):
            return True
        # nome di pagina: una o due parole, senza punteggiatura, quando c'è anche una frase vera
        return len(tl.split()) <= 2 and not re.search(r"[.!?:,…]", tl)
    tenuti = [t for t in blocchi if not marchio(t)]
    if not tenuti or sum(len(t.split()) for t in tenuti) < 3:
        tenuti = [t for t in blocchi if "@" not in t]
    return "\n".join(tenuti)


async def build_post(src: instagram.SourcePost, brand: dict, suffix: str,
                     on_status=None, originals: list[bytes] | None = None) -> tuple[dict, list[Path], list[int]]:
    """Scarica le slide (o usa quelle già fornite), scrive il post con Claude e rigenera le slide con Gemini."""
    images.nuova_posa()                    # 30/12: posa del personaggio nel logo diversa a ogni post
    async def status(text: str):
        if on_status:
            await on_status(text)

    if originals is None:
        originals = await asyncio.to_thread(instagram.download_images, src.image_urls)
    originals = [images.a_verticale(d) for d in originals]   # sempre 4:5 verticale (Gabriele 29/11)
    try:                                  # 02/01: anche le slide ORIGINALI su GitHub, per il confronto di Claude
        import threading as _th, re as _re
        from . import archivio as _arc
        _cod = _re.sub(r"[^A-Za-z0-9_-]", "", str(getattr(src, "url", "") or "").rstrip("/").split("/")[-1]) or "post"
        _own = _re.sub(r"[^A-Za-z0-9._-]", "", str(getattr(src, "owner", "") or "")) or "sconosciuto"
        _th.Thread(target=_arc.foglio_verifica, args=(f"{_own}_{_cod}", list(originals), "originali"), daemon=True).start()
    except Exception:
        pass
    await status(f"Traduco e adatto {len(originals)} slide…")
    post = await asyncio.to_thread(writer.create_post, src.caption, src.owner, originals, brand,
                                   storage.list_rules(), storage.recent_style())
    post["musica"] = src.musica
    post["slides"] = post["slides"][:len(originals)]

    jdir = job_dir(src.url, suffix)
    (jdir / "originali").mkdir(parents=True, exist_ok=True)
    for i, data in enumerate(originals, 1):
        (jdir / "originali" / f"{i:02d}.jpg").write_bytes(data)

    # Gabriele 14/12: post singolo (una sola immagine con una frase) -> la frase va sulla scena con il nostro
    # personaggio (scheletro su AttraiSeduci, il personaggio della pagina sulle altre). Una slide sola, niente CTA.
    # Gabriele 17/12: se l'immagine fa parte del messaggio (personaggi, dialogo, meme) il post singolo resta
    # sull'immagine originale con il testo tradotto sopra; lo scheletro solo per le frasi su sfondo semplice
    if len(originals) == 1 and post["slides"] and post.get("frase_su_sfondo", True):
        testo = _testo_frase(post["slides"][0], src.owner)
        if testo and len(testo.replace("[[", "").replace("]]", "").split()) <= 60:
            await status("Post singolo: metto la frase sulla scena con il nostro personaggio…")
            try:
                from . import frasi
                from . import pagine as _pg
                fr = await asyncio.to_thread(frasi.crea, testo, jdir,
                                             "muro" if _pg.corrente() == "attraiseduci" else "elegante")
            except Exception:
                import logging
                logging.getLogger(__name__).exception("Frase con il personaggio non creata")
                fr = None
            if fr:
                post["slides"][0].update({"_via": "frase-personaggio", "da_modificare": False,
                                          "_canva": {"tipo": "immagine"}, "_frase": testo,
                                          "_sfondo": frasi.ULTIMO_SFONDO})
                post["_fallite"] = []
                return post, [fr], []

    # Gabriele 02/01: un dialogo mandato col link si rifà nel format dialogo, con lo scheletro e UNA sola scena
    from . import dialogo as _dlg
    if len(originals) > 1 and _dlg.e_dialogo(post):
        await status("È un dialogo: lo rifaccio con il nostro personaggio, una sola scena…")
        try:
            dp = await asyncio.to_thread(_dlg.da_post, post, originals, brand, jdir)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("Dialogo da link non riuscito")
            dp = None
        if dp:
            paths, failed = apply_cta_slide(post, dp, [], jdir)
            post["_fallite"] = failed
            return post, paths, failed

    # Gabriele 30/12: post riadattato = hook della prima slide migliorato e prima immagine simile ma diversa
    if len(originals) > 1 and brand.get("riadatta_copertina", True):
        await status("Miglioro l'hook della prima slide…")
        await asyncio.to_thread(writer.migliora_hook, post, brand)
    da_fare = sum(1 for x in post["slides"] if x.get("da_modificare", True) or x.get("watermark_originale"))
    await status(f"Preparo le slide: {da_fare} da rifare in italiano, {len(post['slides']) - da_fare} già a posto…")
    async def progress(n, tot):
        await status(f"Preparo le slide: {n} di {tot} fatte…")
    paths, failed = await images.render_all(post, originals, brand, jdir, progress=progress)
    if (len(originals) > 1 and brand.get("riadatta_copertina", True) and paths and 1 not in failed
            and post["slides"] and post["slides"][0].get("sfondo") in ("foto", "disegno")
            and str(post["slides"][0].get("_via") or "").startswith("format-foto")):
        # 02/01 sera (Gabriele: "solo sfondo mono con scritte, cosa dovrebbe cambiare?"): solo se la copertina è
        # una foto o un disegno
        await status("Rifaccio la prima immagine, simile ma diversa…")
        if await asyncio.to_thread(images.variante_copertina, paths[0], post["slides"][0]):
            post["slides"][0]["_copertina_variata"] = True
    if len(originals) > 1:      # post singolo: mai una CTA in più (Gabriele 17/12)
        paths, failed = apply_cta_slide(post, paths, failed, jdir)
    post["_fallite"] = failed
    return post, paths, failed


def after_save(job_id: int, source_url: str, post: dict, paths: list[Path], failed: list[int]) -> None:
    """Registra il post per il rapporto notturno (non blocca mai il lavoro)."""
    try:
        diagnostica.record_post(job_id, source_url, post, paths, failed)
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Diagnostica non registrata")


def cta_dir() -> Path:
    return config.DATA_DIR / "cta"


def cta_file(key: str) -> Path | None:
    for k in dict.fromkeys((key, "segui")):
        p = cta_dir() / f"{k}.jpg"
        if k and p.exists():
            return p
    return None


def styled_cta_slide(post: dict, jdir: Path) -> tuple[Path, dict] | None:
    """Slide CTA con lo stesso stile grafico del post: si prende una slide di solo testo del carosello
    (stesso sfondo, font, colori, impaginazione) e ci si scrive il testo della nostra CTA."""
    from PIL import Image
    from . import textslide
    text = (post.get("_testo_cta_finale") or "").strip()
    if not text:
        return None
    slides = post.get("slides", [])
    plain = [i for i, sl in enumerate(slides) if sl.get("_via") == "testo-su-sfondo-uniforme" and not sl.get("e_cta")]
    plain = [i for i in plain if i != 0] or plain
    if not plain:
        return _cta_on_photo(post, text, jdir)
    i = plain[-1]
    op = jdir / "originali" / f"{i + 1:02d}.jpg"
    if not op.exists():
        return None
    original = Image.open(op).convert("RGB")
    lay = textslide.analyze(original, slides[i].get("testo_originale", ""),
                            has_mark=bool((slides[i].get("watermark_originale") or "").strip()))
    if not lay:
        return None
    if post.get("_peso_testo"):
        lay.weight = post["_peso_testo"]
    if post.get("_cta_piu_piccola"):
        lay.size = int(lay.size * 0.8)
    placements: list = []
    img = textslide.render(original, lay, text, placements, max_frac=0.62)   # la CTA mai oltre ~2/3 della slide
    out = jdir / "cta_stile_post.jpg"
    img.save(out, "JPEG", quality=95, subsampling=0)
    bg = jdir / "sfondo_cta_stile_post.jpg"
    textslide.background(original, lay).save(bg, "JPEG", quality=95)
    info = {"numero": 0, "testo": text, "testo_originale": "", "watermark_originale": "", "e_cta": True,
            "da_modificare": False, "_via": "cta-stile-post",
            "_canva": {"tipo": "testo", "righe": placements, "sfondo": str(bg)}}
    return out, info


def _light(c: str | None) -> str:
    """Sullo sfondo scurito il testo deve essere chiaro: un colore scuro diventa bianco."""
    c = (c or "#FFFFFF").lstrip("#")
    try:
        r, g, b = (int(c[k:k + 2], 16) for k in (0, 2, 4))
    except ValueError:
        return "#FFFFFF"
    return "#" + c if (0.299 * r + 0.587 * g + 0.114 * b) > 140 else "#FFFFFF"


def colore_sfondo_post(paths: list) -> tuple | None:
    """Gabriele 09/12: "mi fai tutto il post bianco tranne l'ultima slide nera". Colore di fondo delle slide del
    post (mediana dei bordi): se è un colore pieno, la CTA usa quello, così il post resta coerente dall'inizio
    alla fine. Sulle foto (bordi non uniformi) None: si usa il colore della pagina."""
    from PIL import Image
    import statistics
    cols = []
    for pth in paths or []:
        try:
            im = Image.open(pth).convert("RGB").resize((60, 75))
        except Exception:
            continue
        px = [im.getpixel((x, y)) for x in range(60) for y in range(75) if x < 4 or x > 55 or y < 4 or y > 70]
        med = tuple(int(statistics.median(c[i] for c in px)) for i in range(3))
        vicini = sum(1 for c in px if max(abs(c[i] - med[i]) for i in range(3)) < 24) / len(px)
        if vicini >= 0.8:
            cols.append(med)
    if not cols or len(cols) < max(1, len(paths or []) // 2):
        return None
    return tuple(int(statistics.median(c[i] for c in cols)) for i in range(3))


def _colori_cta(post: dict) -> tuple[tuple, str, str]:
    """(sfondo, colore testo, colore evidenziato) della slide CTA: il fondo del post se è pieno, altrimenti
    quello della pagina; testo scuro sui fondi chiari."""
    from . import pagine, storie
    try:
        from .images import colori_brand
        from . import writer
        cb = colori_brand(writer.load_brand())
    except Exception:
        cb = None
    if cb:                     # Gabriele 14/12: CTA nei colori del brand, come le slide
        return cb["sfondo"], cb["hex_testo"], cb["hex_accento"]
    pal = storie.PALETTE_PAGINA.get(pagine.corrente()) or {"bg": (12, 12, 12), "accento": "#E5605A"}
    bg = tuple(post.get("_sfondo_post") or pal["bg"])
    chiaro = (0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]) > 150
    return bg, ("#141414" if chiaro else "#FFFFFF"), pal["accento"]


def _cta_monocolore(post: dict, jdir: Path, ref_path: Path) -> tuple[Path, dict] | None:
    """CTA su sfondo pieno nel colore della pagina, con il font e i colori dei testi del post."""
    from PIL import Image
    from . import pagine, storie, textslide
    text = (post.get("_testo_cta_finale") or "").strip()
    if not text:
        return None
    sfondo, col_testo, accento = _colori_cta(post)
    try:
        W, H = Image.open(ref_path).size
    except Exception:
        W, H = 1080, 1350
    bg = Image.new("RGB", (W, H), sfondo)
    corpo = [b for sl in post.get("slides", []) if not sl.get("e_cta")
             for b in (sl.get("blocchi") or []) if (b.get("testo") or "").strip()]
    ref = next(iter(corpo), {})
    if corpo:
        # 14/12 (Gabriele: post bianco con scritte nere e verdi, CTA grigia in maiuscolo bianco): la CTA prende lo
        # stile del TESTO del post (non del titolo): maiuscolo solo se lo è quasi tutto il post, stessi colori.
        from collections import Counter
        peso_txt = lambda b: len(b.get("testo") or "")
        tot = sum(peso_txt(b) for b in corpo) or 1
        maiu = sum(peso_txt(b) for b in corpo if b.get("maiuscolo")) / tot > 0.6
        ref = dict(max(corpo, key=peso_txt))
        ref["maiuscolo"] = maiu
        try:
            from .images import colori_brand
            from . import writer
            _cb_on = bool(colori_brand(writer.load_brand()))
        except Exception:
            _cb_on = False
        if post.get("_sfondo_post") and not _cb_on:
            def _rgb(h):
                h = str(h or "").lstrip("#")
                return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) if len(h) == 6 else None
            lum = lambda c: 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]
            cols = Counter(str(b.get("colore") or "").upper() for b in corpo if _rgb(b.get("colore")))
            for c, _ in cols.most_common():
                if abs(lum(_rgb(c)) - lum(sfondo)) > 90:      # leggibile sul fondo
                    col_testo = c
                    break
            acc = Counter(str(b.get("colore_evidenziato") or "").upper() for b in corpo if _rgb(b.get("colore_evidenziato")))
            if acc:
                accento = acc.most_common(1)[0][0]
    paras = [p for p in text.split("\n\n") if p.strip()]
    if len(paras) > 1:
        paras[0] = "[[" + paras[0].replace("\n", " ") + "]]"
    carattere = ref.get("carattere") or "normale"
    if carattere == "fumetto":
        carattere = "normale"           # niente lettering da fumetto nella CTA (bocciato più volte)
    piccola = bool(post.get("_cta_piu_piccola"))     # richiesta "caratteri più piccoli": riquadro più basso
    block = {"testo": "\n\n".join(paras), "x": 90, "y": 320 if piccola else 250, "w": 820, "h": 360 if piccola else 500,
             "colore": col_testo, "colore_evidenziato": accento,
             "allineamento": "center", "carattere": carattere,
             "peso": ref.get("peso") or "semibold", "maiuscolo": bool(ref.get("maiuscolo"))}
    placements: list = []
    img = textslide.render_blocks(bg, bg, [block], placements, boxes=[(textslide.block_box(block, W, H), None)])
    out = jdir / "cta_monocolore.jpg"
    img.save(out, "JPEG", quality=95, subsampling=0)
    bgp = jdir / "sfondo_cta_monocolore.jpg"
    bg.save(bgp, "JPEG", quality=95)
    info = {"numero": 0, "testo": text, "testo_originale": "", "watermark_originale": "", "e_cta": True,
            "da_modificare": False, "_via": "cta-monocolore",
            "_canva": {"tipo": "testo", "righe": placements, "sfondo": str(bgp)}}
    return out, info


def _cta_on_photo(post: dict, text: str, jdir: Path) -> tuple[Path, dict] | None:
    """Post fatto solo di foto/illustrazioni: la CTA va sullo sfondo ripulito di una slide del post,
    scurito per leggerla bene, con lo stesso font e gli stessi colori dei testi del post."""
    from PIL import Image
    from . import textslide
    slides = post.get("slides", [])
    cands = [i for i, sl in enumerate(slides)
             if (sl.get("_canva") or {}).get("sfondo") and Path(sl["_canva"]["sfondo"]).exists()
             and sl.get("blocchi") and not sl.get("e_cta")]
    cands = [i for i in cands if i != 0] or cands
    if not cands:
        return None
    i = cands[-1]
    ref = next((b for b in slides[i]["blocchi"] if (b.get("testo") or "").strip()), {})
    from PIL import ImageFilter
    bg = Image.open(slides[i]["_canva"]["sfondo"]).convert("RGB")
    # sfondo sfocato e scurito: richiama il post, il testo si legge bene e non si vede nessun residuo
    bg = bg.filter(ImageFilter.GaussianBlur(max(8, bg.width // 45)))
    bg = Image.blend(bg, Image.new("RGB", bg.size, (0, 0, 0)), 0.55)
    paras = [p for p in text.split("\n\n") if p.strip()]
    hl = (ref.get("colore_evidenziato") or "").strip()
    if hl and len(paras) > 1:
        paras[0] = "[[" + paras[0].replace("\n", " ") + "]]"
    block = {"testo": "\n\n".join(paras), "x": 90, "y": 280, "w": 820, "h": 440,
             "colore": _light(ref.get("colore")), "colore_evidenziato": hl,
             "allineamento": "center", "carattere": ref.get("carattere") or "normale",
             "peso": ref.get("peso") or "semibold", "maiuscolo": bool(ref.get("maiuscolo"))}
    W, H = bg.size
    placements: list = []
    img = textslide.render_blocks(bg, bg, [block], placements, boxes=[(textslide.block_box(block, W, H), None)])
    out = jdir / "cta_stile_post.jpg"
    img.save(out, "JPEG", quality=95, subsampling=0)
    bgp = jdir / "sfondo_cta_stile_post.jpg"
    bg.save(bgp, "JPEG", quality=95)
    info = {"numero": 0, "testo": text, "testo_originale": "", "watermark_originale": "", "e_cta": True,
            "da_modificare": False, "_via": "cta-stile-post-foto",
            "_canva": {"tipo": "testo", "righe": placements, "sfondo": str(bgp)}}
    return out, info


def illustrated_cta(post: dict, jdir: Path, style: str | None = None):
    """Post disegnato o fotografico: due stili che si alternano da un post all'altro.
    'libri' = uomo nello stile del post che mostra le copertine vere, testi in caselle bianche (immagine generata);
    'alone' = l'immagine del post con davanti una casella scura semitrasparente e le copertine vere (gratis)."""
    import logging
    from . import cta_illustrata
    style = style or cta_illustrata.next_style()
    op = jdir / "originali" / "01.jpg"
    order = ["alone", "libri"] if style == "alone" else ["libri", "alone"]
    if cta_illustrata._personaggio(post) is not None:
        # 24/11: con il nostro scheletro serve la scena in cui LUI mostra il manuale; nello stile "casella" la
        # casella scura lo copriva quasi tutto
        order = ["libri"]      # 10/12: mai la casella sopra lo scheletro (gli copre il volto)
    for st in order:
        try:
            if st == "alone":
                r = cta_illustrata.make_alone(post, jdir)
            else:
                r = cta_illustrata.make(post, [op.read_bytes()], jdir) if op.exists() else None
        except Exception:
            logging.getLogger(__name__).exception("CTA illustrata (%s) non creata", st)
            r = None
        if r:
            return r
    return None


def _una_sola_cta(post: dict, paths: list[Path], failed: list[int], tieni: int):
    """Una sola CTA per post (Gabriele 29/11): tolte le altre slide che sono solo una CTA (quelle della pagina
    di origine rimaste a metà carosello), si tiene la nostra in posizione `tieni`."""
    slides = post["slides"]
    # solo le slide che sono SOLO una CTA (testo breve): una slide di contenuto con un invito in fondo resta
    # Gabriele 17/12 ("non usa mai le CTA a 2 slide"): le NOSTRE slide CTA (pronte o fatte dal bot) non si toccano,
    # si tolgono solo quelle rimaste dalla pagina di origine
    via = [i for i, sl in enumerate(slides) if sl.get("e_cta") and i != tieni and i < len(paths)
           and not str(sl.get("_via") or "").startswith("cta") and not sl.get("_cta_nostra")
           and len((sl.get("testo_originale") or sl.get("testo") or "").strip()) < 160]
    if not via or len(slides) - len(via) < 2:
        return paths, failed
    nuove_s, nuovi_p, mappa = [], [], {}
    for i, (sl, p) in enumerate(zip(slides, paths)):
        if i in via:
            continue
        mappa[i + 1] = len(nuove_s) + 1
        nuove_s.append({**sl, "numero": len(nuove_s) + 1})
        nuovi_p.append(p)
    post["slides"] = nuove_s + slides[len(paths):]
    import logging
    logging.getLogger(__name__).info("Tolte %d slide CTA in più (una sola CTA per post)", len(via))
    return nuovi_p, [mappa[n] for n in failed if n in mappa]


def apply_cta_slide(post: dict, paths: list[Path], failed: list[int], jdir: Path):
    paths, failed = _apply_cta_slide(post, paths, failed, jdir)
    ultima = len(paths) - 1
    slides = post.get("slides") or []
    if paths and ultima < len(slides) and slides[ultima].get("e_cta"):
        paths, failed = _una_sola_cta(post, paths, failed, ultima)
    return paths, failed


def _testo_cta_di_riserva(post: dict) -> None:
    """Gabriele 06/12: "su AmoreInfedele non metti mai le CTA". Se il testo della slide CTA esce vuoto (succedeva
    sui post 'segui', dove la descrizione chiude con 'Sei d'accordo con il post?'), la slide si fa lo stesso:
    con la CTA della descrizione se vende il manuale, altrimenti con un invito a seguire la pagina."""
    if (post.get("_testo_cta_finale") or "").strip():
        return
    brand = writer.load_brand()
    cta = post.get("cta") or {}
    frase = (cta.get("frase") or "").strip()
    if cta.get("tipo") == "manuale" and len(frase.split()) >= 8:
        post["_testo_cta_finale"] = frase
        return
    handle = brand.get("handle") or ""
    donna = "donn" in str(brand.get("pubblico") or "").lower()
    if donna:
        post["_testo_cta_finale"] = (f"Se ti sei ritrovata in queste parole, non sei sola.\n\n"
                                     f"Segui @{handle}: qui trovi quello che nessuno ti ha mai spiegato.")
    else:
        post["_testo_cta_finale"] = (f"Se questo post ti ha aperto gli occhi, è solo l'inizio.\n\n"
                                     f"Segui @{handle}: qui trovi quello che nessuno ti dice.")


CTA_MAX_PAROLE = 140   # Gabriele 13/12: le CTA approvate da lui non si tagliano (fino a ~130 parole)


def _cta_nomina_manuale(post: dict) -> None:
    """Gabriele 07-08/12, su TUTTE le pagine: mai un "lo trovi nel link in bio" su un manuale mai nominato. Ultimo
    controllo prima di disegnare la slide (vale anche per le CTA rifatte su richiesta e per quella di riserva):
    se manda al link/alla parola ma non dice che è un libro/manuale, si usa il modello della pagina che lo dice."""
    import re as _re
    t = (post.get("_testo_cta_finale") or "").strip()
    cta = post.get("cta") or {}
    if not t or not _re.search(r"link|bio|comment|dm|evidenza|scriv", t, _re.I):
        return
    if _re.search(r"\b(libr[oi]|manual[ei]|guida)\b", t, _re.I):
        return
    try:
        titoli = [x.lower() for m in writer.catalogo_manuali().values() for x in (m.get("titoli") or [m.get("nome", "")]) if x]
    except Exception:
        titoli = []
    if any(x in t.lower().replace("’", "'") for x in titoli):
        return
    if cta.get("tipo") != "manuale":
        return
    nuovo = writer.pick_cta_slide_text(t, cta)
    if nuovo and nuovo != t:
        post["_testo_cta_finale"] = writer.quote_titles(nuovo, writer.load_brand())


_SEP_CTA = re.compile(r"\n\s*-{3,}\s*\n")


def parti_cta(testo: str) -> list[str]:
    """Gabriele 13/12: le CTA lunghe vanno su 2 slide. Nel modello il punto di taglio è una riga '---': la prima
    parte crea tensione e chiude la penultima slide, la seconda (libro + chiusura) sta in piedi da sola."""
    return [p.strip() for p in _SEP_CTA.split("\n" + (testo or "") + "\n") if p.strip()]


def unisci_cta(testo: str) -> str:
    """La stessa CTA in un pezzo solo (per la descrizione, la CTA con il personaggio, le modifiche)."""
    return "\n".join(parti_cta(testo)) if testo else testo


def _accorcia_cta(post: dict) -> None:
    """Gabriele 05/12: CTA troppo lunghe uscivano dallo schermo (sotto un corpo minimo non si scende). Oltre
    60 parole si tolgono i paragrafi centrali: restano l'aggancio (primo) e l'invito finale con la parola o il link."""
    t = (post.get("_testo_cta_finale") or "").strip()
    if len(t.replace("[[", "").replace("]]", "").split()) <= CTA_MAX_PAROLE:
        return
    paras = [p for p in t.split("\n\n") if p.strip()]
    if len(paras) < 3:
        return
    testa, coda, mezzo = paras[0], [paras[-1]], paras[1:-1]
    conta = lambda ps: sum(len(p.replace("[[", "").replace("]]", "").split()) for p in ps)
    while mezzo and conta([testa, *mezzo, *coda]) > CTA_MAX_PAROLE:
        mezzo.pop()          # via l'ultimo paragrafo centrale finché ci sta
    post["_testo_cta_finale"] = "\n\n".join([testa, *mezzo, *coda])


def _cta_sfora(styled) -> bool:
    """Gabriele 11/12: "le call to action escono dalla slide". Vero se una riga della CTA disegnata finisce fuori
    dai margini della slide (le righe sono quelle salvate per il file Canva)."""
    if not styled:
        return False
    target, info = styled
    righe = ((info or {}).get("_canva") or {}).get("righe") or []
    if not righe:
        return False
    try:
        from PIL import Image
        W, H = Image.open(target).size
    except Exception:
        return False
    for r in righe:
        y, size = float(r.get("y", 0)), float(r.get("size", 0))
        x = float(r.get("x", 0))
        if y < H * 0.015 or y + size * 1.25 > H * 0.975 or x < 0:
            return True
    return False


def _cta_approvata(post: dict) -> bool:
    """Il testo della CTA è una delle CTA approvate da Gabriele (o un suo pezzo): allora non si riscrive mai."""
    from . import writer
    norm = lambda x: " ".join((x or "").replace("[[", "").replace("]]", "").lower().split())
    t = norm(post.get("_testo_cta_finale"))
    if not t:
        return False
    for v in (writer.load_cta_models() or {}).values():
        for m in (v or {}).get("modelli") or []:
            if t in norm(unisci_cta(str(m))) or norm(unisci_cta(str(m))) in t:
                return True
    return False


def _cta_con_scheletro(post: dict, parti: list[str], jdir: Path, paths: list):
    """Gabriele 14/12: "le call to action le voglio sempre con lo scheletro". CTA lunga (2 parti): penultima slide
    scritta (stile del post), ultima con lo scheletro e la chiusura. CTA breve: una slide con lo scheletro.
    Testo sempre quello approvato, intero. Restituisce (slide, slide_finale_o_None) oppure None."""
    import logging
    from . import cta_illustrata
    if not parti or cta_illustrata.personaggio_pagina() is None:
        return None
    post["_cta_scheletro_sempre"] = True
    op = jdir / "originali" / "01.jpg"
    orig = [op.read_bytes()] if op.exists() else ([Path(paths[0]).read_bytes()] if paths else [])
    if not orig:
        return None
    def frasi(t):
        out = []
        for r in t.splitlines():
            out += [f for f in re.split(r"(?<=[.!?…])\s+(?=[A-ZÀ-Ü\"«])", r.strip()) if f.strip()]
        return out

    def dividi(testa: str, coda: str):
        """Sposta frasi intere dall'inizio della coda alla penultima slide finché la coda sta sopra lo scheletro."""
        fr = frasi(coda)
        for k in range(len(fr) - 1, 0, -1):          # tieni in coda il più possibile
            if cta_illustrata.entra_con_scheletro(post, " ".join(fr[-k:])):
                prima = (testa + "\n" if testa else "") + " ".join(fr[:-k])
                return [prima.strip(), " ".join(fr[-k:])]
        return None

    if len(parti) == 1 and not cta_illustrata.entra_con_scheletro(post, parti[0]):
        # CTA "corta" ma troppo lunga per stare sopra lo scheletro: si divide tra frasi intere, l'ultima slide
        # tiene la chiusura (libro + commenta/link) con lo scheletro
        parti = dividi("", parti[0])
        if not parti:
            return None
    elif len(parti) == 2 and not cta_illustrata.entra_con_scheletro(post, parti[1]):
        parti = dividi(parti[0], parti[1])
        if not parti:
            return None
    try:
        if len(parti) == 2:
            post["_testo_cta_finale"] = parti[0]
            prima = _cta_monocolore(post, jdir, paths[0])
            if prima:
                import shutil
                p1 = prima[0].with_name(prima[0].stem + "_parte1" + prima[0].suffix)
                shutil.copyfile(prima[0], p1)
                prima = (p1, prima[1])
            post["_testo_cta_finale"] = parti[1]
            seconda = cta_illustrata.make(post, orig, jdir, intero=True)
            post["_testo_cta_finale"] = "\n".join(parti)
            if prima and seconda:
                return prima, seconda
            return None
        post["_testo_cta_finale"] = parti[0]
        sola = cta_illustrata.make(post, orig, jdir, intero=True)
        return (sola, None) if sola else None
    except Exception:
        logging.getLogger(__name__).exception("CTA con lo scheletro non creata")
        post["_testo_cta_finale"] = "\n".join(parti)
        return None


def _cta_dentro(post: dict, crea):
    """Disegna la CTA con `crea()`; se esce dalla slide la accorcia (prima a ~45 parole, poi a ~28) e la ridisegna."""
    import logging
    styled = crea()
    if _cta_approvata(post):
        return styled          # 14/12: le CTA approvate non si accorciano mai (il testo rimpicciolisce da solo)
    for parole in (45, 28):
        if not _cta_sfora(styled):
            return styled
        testo = (post.get("_testo_cta_finale") or "").strip()
        from . import writer
        breve = writer.cta_breve(testo, post.get("cta"), parole=parole)
        if not breve or breve == testo:
            continue
        logging.getLogger(__name__).info("CTA fuori dalla slide: accorciata a %d parole", parole)
        post["_testo_cta_finale"] = breve
        styled = crea() or styled
    return styled


def rifai_cta(post: dict, jdir: Path, ref_path: Path):
    """Gabriele 05/12: "gli chiedo di modificare la CTA e mi manda solo la descrizione". La CTA rifatta su
    richiesta segue le stesse regole di quella del primo invio: personaggio nostro se il post ha personaggi,
    altrimenti sfondo pieno della pagina; nei post di solo testo, lo stile del post."""
    import logging
    if "_sfondo_post" not in post:
        n = len([sl for sl in post.get("slides", []) if not sl.get("e_cta")]) or 1
        post["_sfondo_post"] = colore_sfondo_post(sorted(jdir.glob("slide_[0-9][0-9].jpg"))[:n] or [ref_path])
    post["_testo_cta_finale"] = unisci_cta(post.get("_testo_cta_finale") or "")
    _cta_nomina_manuale(post)
    _accorcia_cta(post)
    return _cta_dentro(post, lambda: _rifai_cta_una(post, jdir, ref_path))


def _rifai_cta_una(post: dict, jdir: Path, ref_path: Path):
    import logging
    plain_post = any(sl.get("_via") == "testo-su-sfondo-uniforme" for sl in post.get("slides", []))
    styled = None
    if not plain_post:
        from . import cta_illustrata
        if cta_illustrata._personaggio(post) is not None:
            op = jdir / "originali" / "01.jpg"
            try:
                styled = cta_illustrata.make(post, [op.read_bytes()], jdir) if op.exists() else None
            except Exception:
                logging.getLogger(__name__).exception("CTA con il personaggio non rifatta")
        if styled is None:
            try:
                styled = _cta_monocolore(post, jdir, ref_path)
            except Exception:
                logging.getLogger(__name__).exception("CTA monocolore non rifatta")
    if styled is None:
        try:
            styled = styled_cta_slide(post, jdir)
        except Exception:
            logging.getLogger(__name__).exception("CTA nello stile del post non rifatta")
    if styled is None:
        try:
            styled = _cta_monocolore(post, jdir, ref_path)
        except Exception:
            pass
    return styled


def _adatta_formato(src: Path, dst: Path, rif: tuple[int, int] | None) -> None:
    """Porta la CTA pronta alle misure delle altre slide senza tagliare niente.
    28/12 Gabriele ("non voglio lo sfondo impaginato così"): niente più la stessa immagine sfocata ai lati. Lo sfondo
    della CTA viene ALLARGATO col codice (prosegue a specchio dai bordi, sfumato e scurito verso l'esterno) e la CTA
    originale resta identica al centro. Le CTA del bot sono già sistemate in assets/cta_pronte_estese: costo zero."""
    import hashlib
    import shutil
    from PIL import Image
    im = Image.open(src).convert("RGB")
    if not rif or abs(im.width / im.height - rif[0] / rif[1]) < 0.02:
        shutil.copyfile(src, dst)
        return
    W, H = rif
    # 31/12 (Gabriele: "la call to action tutta ritagliata di merda"): prima si prova a portarla al formato
    # senza inventare sfondo: si taglia il vuoto sopra e sotto se il contenuto ci sta, oppure, se il fondo della
    # CTA è un colore pieno, si allarga con lo stesso colore pieno. Solo se nessuna delle due va, lo sfondo esteso.
    nuova = _adatta_pulita(im, W, H)
    if nuova is not None:
        nuova.save(dst, "JPEG", quality=94)
        return
    chiave = hashlib.md5(src.read_bytes()).hexdigest()[:16] + f"_{W}x{H}"
    pronta = config.ROOT / "assets" / "cta_pronte_estese" / f"{chiave}.jpg"   # già sistemate nel bot: gratis
    if pronta.exists():
        shutil.copyfile(pronta, dst)
        return
    cache = config.DATA_DIR / "cta_estese" / f"{chiave}.jpg"
    if cache.exists():
        shutil.copyfile(cache, dst)
        return
    k = min(W / im.width, H / im.height)
    fg = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    x0, y0 = (W - fg.width) // 2, (H - fg.height) // 2
    base = _estendi_bordi(fg, W, H, x0, y0)
    out = None                     # 28/12 Gabriele: "così non si paga" -> solo codice, niente modello immagini
    if out is None:
        out = base
    out = _rimetti_centro(out, fg, x0, y0)
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        out.save(cache, "JPEG", quality=94)
    except OSError:
        pass
    out.save(dst, "JPEG", quality=94)


def _adatta_pulita(im, W: int, H: int):
    """CTA al formato W x H senza bordi inventati. None se non si può fare pulito."""
    import numpy as np
    from PIL import Image
    a = np.asarray(im, dtype=np.int16)
    h, w = a.shape[:2]
    bordo = np.concatenate([a[:max(2, h // 40)].reshape(-1, 3), a[-max(2, h // 40):].reshape(-1, 3),
                            a[:, :max(2, w // 40)].reshape(-1, 3), a[:, -max(2, w // 40):].reshape(-1, 3)])
    fondo = np.median(bordo, axis=0)
    pieno = float(np.abs(bordo - fondo).max(axis=1).mean()) < 14
    contenuto = np.abs(a - fondo).max(axis=2) > 45
    righe = np.where(contenuto.sum(axis=1) > max(3, w // 200))[0]
    colonne = np.where(contenuto.sum(axis=0) > max(3, h // 200))[0]
    if len(righe) < 10 or len(colonne) < 10:
        return None
    y0, y1, x0, x1 = int(righe[0]), int(righe[-1]) + 1, int(colonne[0]), int(colonne[-1]) + 1
    # 1) taglio: la CTA si porta alla larghezza (o altezza) giusta e si taglia solo il vuoto
    k = max(W / w, H / h)
    sw, sh = round(w * k), round(h * k)
    cy0, cy1, cx0, cx1 = y0 * k, y1 * k, x0 * k, x1 * k
    marg_y, marg_x = H * 0.04, W * 0.04
    if (cy1 - cy0) <= H - 2 * marg_y and (cx1 - cx0) <= W - 2 * marg_x:
        top = int(min(max((cy0 + cy1) / 2 - H / 2, 0), sh - H))
        left = int(min(max((cx0 + cx1) / 2 - W / 2, 0), sw - W))
        top = int(min(top, cy0 - marg_y)) if cy0 - top < marg_y else top
        left = int(min(left, cx0 - marg_x)) if cx0 - left < marg_x else left
        top, left = max(0, min(top, sh - H)), max(0, min(left, sw - W))
        if top <= cy0 and top + H >= cy1 and left <= cx0 and left + W >= cx1:
            return im.resize((sw, sh), Image.LANCZOS).crop((left, top, left + W, top + H))
    # 2) fondo pieno: si toglie il vuoto della CTA e la si mette al centro su quel colore pieno, più grande possibile
    if pieno:
        m = int(0.03 * max(w, h))
        pezzo = im.crop((max(0, x0 - m), max(0, y0 - m), min(w, x1 + m), min(h, y1 + m)))
        k2 = min(W * 0.94 / pezzo.width, H * 0.94 / pezzo.height)
        pezzo = pezzo.resize((round(pezzo.width * k2), round(pezzo.height * k2)), Image.LANCZOS)
        out = Image.new("RGB", (W, H), tuple(int(c) for c in fondo))
        out.paste(pezzo, ((W - pezzo.width) // 2, (H - pezzo.height) // 2))
        return out
    # 3) fondo scuro ma non pieno (fumo, texture): la CTA intera al centro, i suoi bordi sfumano nel nero
    lum = bordo.mean(axis=1)
    if float(np.median(lum)) < 45:
        k3 = min(W / w, H / h)
        fg = im.resize((round(w * k3), round(h * k3)), Image.LANCZOS)
        scuro = tuple(int(c) for c in np.percentile(bordo, 20, axis=0))
        out = Image.new("RGB", (W, H), scuro)
        m = np.ones((fg.height, fg.width), dtype=np.float32)
        fx, fy = max(1, int(fg.width * 0.07)), max(1, int(fg.height * 0.05))
        if fg.width < W - 4:
            r = np.linspace(0, 1, fx)
            m[:, :fx] *= r[None, :]
            m[:, -fx:] *= r[::-1][None, :]
        if fg.height < H - 4:
            r = np.linspace(0, 1, fy)
            m[:fy, :] *= r[:, None]
            m[-fy:, :] *= r[::-1][:, None]
        out.paste(fg, ((W - fg.width) // 2, (H - fg.height) // 2),
                  Image.fromarray((m * 255).astype(np.uint8)))
        return out
    return None


def _estendi_bordi(fg, W: int, H: int, x0: int, y0: int):
    """Riserva col codice (28/12, v2): lo sfondo prosegue a specchio dai bordi della CTA, sfocato in modo crescente
    verso l'esterno e scurito appena, così sembra lo stesso fondo e non una copia o una striscia tirata."""
    import cv2
    import numpy as np
    from PIL import Image
    a = np.asarray(fg)
    dx_s, dy_s = x0, y0
    dx_d, dy_d = W - x0 - fg.width, H - y0 - fg.height
    pad = cv2.copyMakeBorder(a, dy_s, dy_d, dx_s, dx_d, cv2.BORDER_REFLECT_101)
    lato = max(1, max(x0, W - x0 - fg.width, y0, H - y0 - fg.height))
    sf = cv2.GaussianBlur(pad, (0, 0), sigmaX=max(6, W / 60))
    forte = cv2.GaussianBlur(pad, (0, 0), sigmaX=max(14, lato * 0.7))   # lati larghi: solo colore e luce, niente forme
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dist = np.maximum.reduce([np.clip(x0 - xx, 0, None), np.clip(xx - (x0 + fg.width - 1), 0, None),
                              np.clip(y0 - yy, 0, None), np.clip(yy - (y0 + fg.height - 1), 0, None)])
    t = np.clip(dist / min(lato, 60), 0, 1)[..., None]
    out = sf * (1 - t) + forte * t
    t2 = np.clip(dist / lato, 0, 1)[..., None]
    out = out * (1 - 0.4 * t2)                               # più scuro verso l'esterno
    out = np.clip(out, 0, 255).astype(np.uint8)
    img = Image.fromarray(out)
    img.paste(fg, (x0, y0))
    return img


def _rimetti_centro(out, fg, x0: int, y0: int):
    """La CTA originale torna al centro identica, con un bordo sfumato di pochi pixel per non vedere la cucitura."""
    from PIL import Image, ImageDraw, ImageFilter
    m = Image.new("L", fg.size, 0)
    f = max(6, fg.width // 60)
    ImageDraw.Draw(m).rectangle((f, f, fg.width - f - 1, fg.height - f - 1), fill=255)
    m = m.filter(ImageFilter.GaussianBlur(f / 2))
    if x0 == 0:
        m = Image.composite(Image.new("L", fg.size, 255), m, Image.new("L", fg.size, 0))
    out = out.copy()
    out.paste(fg, (x0, y0), m)
    return out


def _testi_cta_pronte(d: Path, gruppi: list[str]) -> dict[str, str]:
    """Testo di ogni CTA pronta (letto una volta sola dall'immagine e messo da parte), per sceglierla in base al post."""
    import json
    from . import pagine
    f = pagine._base_data() / "cta_pronte_testi.json"
    try:
        cache = json.loads(f.read_text())
    except Exception:
        cache = {}
    out, cambiato = {}, False
    for g in gruppi:
        imgs = sorted(d.glob(f"{g}_*.jpg"))
        chiave = "|".join(f"{x.relative_to(config.ROOT)}:{int(x.stat().st_mtime)}" for x in imgs)
        if chiave in cache:
            out[g] = cache[chiave]
            continue
        try:
            content = [writer._image_block(x.read_bytes(), 1024) for x in imgs]
            r = writer._tool_call(
                "Trascrivi il testo italiano presente nelle immagini, nell'ordine, senza commenti.", content,
                {"name": "testo_cta", "description": "Testo letto nelle immagini",
                 "input_schema": {"type": "object", "properties": {"testo": {"type": "string"}},
                                  "required": ["testo"], "additionalProperties": False}},
                model=config.CHECK_MODEL, max_tokens=1500)
            out[g] = cache[chiave] = (r.get("testo") or "").strip()
            cambiato = True
        except Exception:
            logging.getLogger(__name__).warning("Testo della CTA pronta %s/%s non letto", d.name, g)
    if cambiato:
        try:
            f.write_text(json.dumps(cache, ensure_ascii=False))
        except OSError:
            pass
    return out


def _cta_piu_adatta(post: dict, d: Path, liberi: list[str]) -> str | None:
    """Gabriele 26/12: tra le CTA pronte del manuale giusto (non ancora uscite) il bot sceglie quella che si
    collega meglio al dolore e all'argomento del post, invece di pescarla a caso."""
    if len(liberi) < 2:
        return None
    try:
        testi = _testi_cta_pronte(d, liberi)
        if len(testi) < 2:
            return None
        corpo = "\n".join(str(sl.get("testo") or "") for sl in post.get("slides", []) if not sl.get("e_cta"))[:2500]
        if not corpo.strip():
            corpo = str(post.get("description") or post.get("caption") or "")[:1500]
        if not corpo.strip():
            return None
        elenco = "\n\n".join(f"[{g}] {t[:700]}" for g, t in testi.items())
        r = writer._tool_call(
            "Sei il social media manager della pagina. Scegli quale CTA chiude meglio questo carosello: quella che "
            "riprende lo stesso dolore, la stessa situazione o lo stesso meccanismo psicologico del post, così chi "
            "legge sente che la CTA continua il discorso. Se nessuna è collegata, scegli la più generale.",
            [{"type": "text", "text": f"CAROSELLO:\n{corpo}\n\nCTA DISPONIBILI:\n{elenco}"}],
            {"name": "scegli_cta", "description": "La CTA scelta",
             "input_schema": {"type": "object", "properties": {"gruppo": {"type": "string", "enum": list(testi)},
                                                               "perche": {"type": "string"}},
                              "required": ["gruppo", "perche"], "additionalProperties": False}},
            model=config.CHECK_MODEL, max_tokens=400)
        g = str(r.get("gruppo") or "")
        if g in testi:
            logging.getLogger(__name__).info("CTA pronta scelta per il post: %s (%s)", g, str(r.get("perche"))[:160])
            return g
    except Exception:
        logging.getLogger(__name__).warning("Scelta della CTA in base al post non riuscita: vado a rotazione")
    return None


def _cta_pronte(post: dict, jdir: Path, rif: tuple[int, int] | None = None, solo_scelta: bool = False):
    """Gabriele 16/12 ("CTA definitive"): per i manuali che hanno le CTA già fatte in immagine (1 o 2 slide), il bot
    usa quelle, a rotazione e senza ripetere finché non sono uscite tutte. Niente testo generato, niente grafica
    rifatta: sono definitive. File: assets/cta_pronte/<pagina>/<manuale>/NN_1.jpg (+ NN_2.jpg se sono due slide)."""
    import json
    import shutil
    from . import pagine
    cta = dict(post.get("cta") or {})
    base = config.ROOT / "assets" / "cta_pronte" / pagine.corrente()
    if not base.exists():
        return None
    # Gabriele 17/12: su ogni pagina che le ha, la CTA finale è SEMPRE una di queste immagini, anche quando il bot
    # avrebbe messo "segui la pagina": si usa il manuale principale della pagina
    if cta.get("manuale") and not writer.manuale_uscito(str(cta["manuale"])):
        cta = {"tipo": "segui", "manuale": ""}          # Gabriele 17/12: libro non ancora uscito, niente CTA su quello
    if cta.get("tipo") != "manuale" or not cta.get("manuale") or not (base / str(cta["manuale"])).exists():
        principale = {"attraiseduci": "attraiseduci", "amoreinfedele": "partner-narcisista",
                      "ilpensatore": "dipendenza-emotiva",
                      "resetrelazionale": "perche-lei-ti-ha-lasciato",
                      # Gabriele 17/12: su Potere Sociale le CTA del bundle che abbiamo già
                      "poteresociale": "bundle-attrazione-potere"}.get(pagine.corrente())
        if not principale or not (base / principale).exists() or not writer.manuale_uscito(principale):
            return None
        cta = {"tipo": "manuale", "manuale": principale}
        post["cta"] = {**(post.get("cta") or {}), **cta}
    d = base / str(cta["manuale"])
    gruppi = sorted({f.name.split("_")[0] for f in d.glob("*_1.jpg")})
    if not gruppi:
        return None
    st_f = pagine._base_data() / "cta_pronte_usate.json"
    try:
        st = json.loads(st_f.read_text())
    except Exception:
        st = {}
    chiave = str(cta["manuale"])
    usati = [g for g in st.get(chiave, []) if g in gruppi]
    liberi = [g for g in gruppi if g not in usati] or gruppi
    if len(liberi) == len(gruppi):
        usati = []
    import random
    g = _cta_piu_adatta(post, d, liberi) or random.choice(liberi)
    st[chiave] = usati + [g]
    try:
        st_f.write_text(json.dumps(st))
    except OSError:
        pass
    if solo_scelta:                          # 02/01: la CTA nel format usa il TESTO di questa CTA approvata
        return sorted(d.glob(f"{g}_*.jpg")), f"{chiave}/{g}"
    out = []
    for f in sorted(d.glob(f"{g}_*.jpg")):
        t = jdir / f"cta_pronta_{f.name}"
        _adatta_formato(f, t, rif)
        out.append((t, {"numero": 0, "testo": f"(CTA pronta {chiave} {g})", "testo_originale": "",
                        "watermark_originale": "", "e_cta": True, "da_modificare": False, "_via": "cta-pronta",
                        "_canva": {"tipo": "immagine"}}))
    import logging
    logging.getLogger(__name__).info("CTA pronta: %s/%s gruppo %s (%d slide)", pagine.corrente(), chiave, g, len(out))
    return (out[0], out[1] if len(out) > 1 else None) if out else None


def _testo_cta_immagine(f: Path) -> str:
    """Testo ESATTO di una CTA pronta (approvata da Gabriele), letto una volta sola dall'immagine e messo da parte,
    con le parole in rosso tra [[ ]] e i paragrafi separati da una riga vuota."""
    import json
    from . import pagine
    cf = pagine._base_data() / "cta_pronte_testi_slide_v2.json"     # v2 02/01: senza il testo della copertina
    try:
        cache = json.loads(cf.read_text())
    except Exception:
        cache = {}
    k = f"{f.relative_to(config.ROOT)}:{int(f.stat().st_mtime)}"
    if k in cache:
        return cache[k]
    r = writer._tool_call(
        "Trascrivi ESATTAMENTE il testo della CTA nell'immagine, parola per parola, senza cambiare niente. Metti tra "
        "[[ ]] le parole scritte in un colore diverso (rosso o evidenziate). Separa i paragrafi con una riga vuota: "
        "un paragrafo è una FRASE intera, anche se nell'immagine è spezzata su più righe o ha una parola in grande "
        "(es. 'commenta \"ATTRAZIONE\" e te lo invio in DM' è UN paragrafo). NON trascrivere: il testo scritto sulla "
        "copertina del libro o sul prodotto disegnato (titolo, sottotitolo, nome dell'autore), il nome della pagina, "
        "il logo, le frecce. Solo il testo che parla al lettore.", [writer._image_block(f.read_bytes(), 1280)],
        {"name": "testo_cta", "description": "Testo della CTA",
         "input_schema": {"type": "object", "properties": {"testo": {"type": "string"}},
                          "required": ["testo"], "additionalProperties": False}},
        model=config.CLAUDE_MODEL, max_tokens=1500)
    t = (r.get("testo") or "").strip()
    if t:
        cache[k] = t
        try:
            cf.write_text(json.dumps(cache, ensure_ascii=False))
        except OSError:
            pass
    return t


def _copertina_manuale(post: dict):
    """Copertina del manuale della CTA (assets/manuali/<id>.png), o None."""
    from PIL import Image
    cta = post.get("cta") or {}
    man = str(cta.get("manuale") or "") if cta.get("tipo") == "manuale" else ""
    if not man:
        return None
    # 02/01 (Gabriele: "il nostro libro si chiama in un altro modo"): prima le copertine NUOVE (bordeaux)
    from . import pagine as _pg
    f = config.ROOT / "assets" / "manuali" / "nuove" / _pg.corrente() / f"{man}.jpg"   # copertina della pagina
    if not f.exists():
        f = config.ROOT / "assets" / "manuali" / "nuove" / f"{man}.jpg"
    if not f.exists():
        f = config.ROOT / "assets" / "manuali" / f"{man}.png"
    if not f.exists():
        return None
    try:
        with Image.open(f) as im:
            return im.convert("RGBA").copy()
    except Exception:
        return None


def _riquadri_testo(righe: list | None, size: tuple[int, int]) -> list:
    """Riquadri occupati dalle righe di testo (con un po' di margine), perché il logo non ci vada sopra."""
    W, H = size
    out = []
    for r in righe or []:
        sz = int(r.get("size") or 40)
        x, y = int(r.get("x") or 0), int(r.get("y") or 0)
        w = int(len(str(r.get("testo") or "")) * sz * 0.62)
        out.append((max(0, x - 20), max(0, y - 10), min(W, x + w + 60), min(H, y + int(sz * 1.5))))
    return out


def _cta_nel_format(post: dict, paths: list[Path], jdir: Path):
    """02/01 (Gabriele: "in base al format, lasciare la call to action nello stesso stile del format"): se il post
    è fatto con un format, la CTA finale si DISEGNA con lo stesso format (stessi font, colori, fondo, posizione),
    invece di prendere una delle CTA pronte a rotazione. Due parti (---) -> due slide. Se il post non ha un format
    o qualcosa non va, None e si usa il giro di prima."""
    import logging
    from PIL import Image
    from . import sezioni, images, dialogo
    log_ = logging.getLogger(__name__)
    slides = [sl for sl in post.get("slides") or [] if not sl.get("e_cta")]
    sez = [sl.get("_sezione") for sl in slides]
    if not any(sez):
        return None
    tipo = max(set(x for x in sez if x), key=lambda x: sez.count(x))
    # Gabriele 02/01: "dove ci sono i dialoghi o i personaggi in tutte le slide, mi lasci lo scheletro": lì la CTA
    # finale resta quella con lo scheletro (CTA approvate in immagine), non si ridisegna nel format
    # 02/01: contano solo le slide con un'immagine (foto/disegno) dove si vede qualcuno; le slide di testo mai
    con_pers = [sl for sl in slides if sl.get("_sezione") == "dialogo" or (
        sl.get("_sezione") not in ("testo", "tweet") and sl.get("sfondo") in ("foto", "disegno")
        and (sl.get("personaggio") or sl.get("_scheletro") or sl.get("uomo_disegnato")))]
    if tipo == "dialogo" or (slides and len(con_pers) >= 0.8 * len(slides)):
        log_.info("Post con personaggi in tutte le slide: CTA finale con lo scheletro")
        return None
    if tipo not in ("testo", "tweet", "foto"):
        return None
    # Gabriele 02/01: "i testi devono rimanere uguali e usare la CTA giusta per ogni post": si sceglie la CTA
    # approvata giusta per il post (manuale giusto, quella che riprende il suo dolore) e se ne usa il TESTO
    # esatto, slide per slide; cambia solo la grafica. Le pagine senza CTA approvate usano il testo scritto dal bot.
    parti, scelta = [], None
    try:
        sc_ = _cta_pronte(post, jdir, None, solo_scelta=True)
        if sc_:
            files, scelta = sc_
            parti = [_testo_cta_immagine(f) for f in files]
            if not all(parti):
                parti = []
    except Exception:
        log_.exception("Testo della CTA approvata non letto")
        parti = []
    # Gabriele 02/01 sera (post di Convincimi, "dobbiamo agganciare molto meglio le CTA"): per i post che
    # vendono un manuale, slide PONTE + CTA scritte su misura per il post (il testo approvato dà solo dove si
    # compra e la parola chiave). Se non riesce, il testo approvato come prima.
    su_misura = False
    if scelta and tipo in ("testo", "tweet", "foto"):
        try:
            pc = writer.ponte_e_cta(post, writer.load_brand(), str(scelta).split("/")[0], "\n\n".join(parti))
            if pc:
                parti, su_misura = pc, True
        except Exception:
            log_.exception("Ponte e CTA su misura non scritti")
    if not parti:
        parti = parti_cta(post.get("_testo_cta_finale") or "")
    if not parti:
        return None
    # 02/01: una CTA troppo lunga per una slide sola (dentro i bordi, lontano dal logo) va su due slide, divisa
    # tra paragrafi
    if not su_misura and len(parti) == 1 and len(parti[0].split()) > 75:
        par = [x for x in re.split(r"\n\s*\n", parti[0]) if x.strip()]
        if len(par) >= 2:
            tot, acc, cut = sum(len(x.split()) for x in par), 0, 1
            for j, x in enumerate(par):
                acc += len(x.split())
                if acc >= tot / 2:
                    cut = min(len(par) - 1, max(1, j + 1))
                    break
            parti = ["\n\n".join(par[:cut]), "\n\n".join(par[cut:])]
    brand = writer.load_brand()
    try:
        with Image.open(paths[0]) as p0:
            size = p0.size
    except Exception:
        size = (1080, 1350)
    modello = next(sl for sl in slides if sl.get("_sezione") == tipo)
    out = []
    # 02/01: le slide della CTA hanno tutte la stessa grandezza di testo (quella che fa stare la più piena)
    cp_cta = None
    if tipo == "testo":
        try:
            gr = [sezioni.grandezze({"testo": t_, "_senza_titoli": not su_misura, "_corpi_post": modello.get("_corpi_post")},
                                    size, brand) for t_ in parti]
            cp_cta = (min(g[0] for g in gr), min(g[1] for g in gr))
            if modello.get("_corpi_post"):
                cp_cta = (min(cp_cta[0], modello["_corpi_post"][0]), min(cp_cta[1], modello["_corpi_post"][1]))
        except Exception:
            cp_cta = modello.get("_corpi_post")
    for k, testo in enumerate(parti, 1):
        base = {"numero": 0, "testo": testo, "blocchi": [], "sfondo": "tinta_unita", "da_modificare": False,
                "e_cta": False, "_senza_titoli": not su_misura}
        try:
            if tipo == "testo":
                cp_k = cp_cta
                if su_misura and tipo == "testo" and modello.get("_corpi_post"):
                    # Gabriele 02/01: la slide ponte ha le STESSE grandezze di titolo e paragrafi del post
                    try:
                        g_ = sezioni.grandezze({"testo": testo, "_corpi_post": modello.get("_corpi_post")}, size, brand)
                        cp_k = (min(g_[0], modello["_corpi_post"][0]), min(g_[1], modello["_corpi_post"][1]))
                    except Exception:
                        pass
                sl = {**base, "_corpi_post": cp_k, "_fondo_post": modello.get("_fondo_post"),
                      "_palette": modello.get("_palette")}
                cop = _copertina_manuale(post) if k == len(parti) else None
                if cop is not None:                 # 02/01: sull'ultima slide della CTA la copertina del manuale
                    sl["_zona_testo"] = (0.37, 0.90) if su_misura else (0.43, 0.88)
                    sl["_corpi_post"] = None
                img, _, righe = (sezioni.disegna_elenco if modello.get("_elenco") else sezioni.disegna_testo)(sl, size, brand)
                if cop is not None:
                    W_, H_ = size
                    ch = int(H_ * (0.25 if su_misura else 0.31))
                    cw = int(cop.width * ch / cop.height)
                    cop = cop.resize((cw, ch))
                    img.paste(cop, ((W_ - cw) // 2, int(H_ * 0.07)), cop if cop.mode == "RGBA" else None)
                img = images.add_brand_mark(img, brand, _riquadri_testo(righe, size))
            elif tipo == "tweet":
                # 02/01 (Gabriele: "non è centrato"): la CTA tweet ha lo stesso corpo delle altre slide ma il
                # blocco intestazione+testo centrato nella slide (non all'altezza fissa delle slide corte)
                corpi = [x.get("_corpi_post")[0] for x in slides if x.get("_sezione") == "tweet" and x.get("_corpi_post")]
                sl = {**base, "_fondo_tweet": modello.get("_fondo_tweet"),
                      "_corpi_post": (min(corpi),) if corpi else None}
                img, _, righe = sezioni.disegna_tweet(sl, size, brand)
            elif tipo == "foto":
                pul = next((s_.get("_pulita") for s_ in reversed(slides) if s_.get("_pulita")), None)
                if not pul or not Path(pul).exists():
                    return None
                with Image.open(pul) as pi:
                    clean = pi.convert("RGB").resize(size)
                sl = {**base, "sfondo": "foto", **{c: modello.get(c) for c in ("_stile_foto", "_corpo_foto", "_fondo_post")}}
                img, righe, velata = sezioni.testo_su_foto(clean, sl, brand)
                img = images.add_brand_mark(img, brand, _riquadri_testo(righe, size))
            elif tipo == "dialogo":
                sc_p = jdir / "scena_dialogo.jpg"
                if not sc_p.exists():
                    return None
                with Image.open(sc_p) as sc:
                    sc = sc.convert("RGB")
                    img = dialogo.slide(sc, {"chi": "personaggio", "testo": sezioni._pulisci(testo).replace("[[", "")
                                             .replace("]]", ""), "attacco": ""}, len(slides) + k, False)
                righe = None
            else:
                return None
        except Exception:
            log_.exception("CTA nel format %s non creata", tipo)
            return None
        t = jdir / f"cta_format_{k}.jpg"
        img.convert("RGB").resize(size).save(t, "JPEG", quality=95, subsampling=0)
        info = {"numero": 0, "testo": testo, "testo_originale": "", "watermark_originale": "", "e_cta": True,
                "da_modificare": False, "_via": f"cta-format-{tipo}", "_cta_approvata": scelta,
                "_canva": ({"tipo": "testo", "righe": righe} if righe else {"tipo": "immagine"})}
        out.append((t, info))
    log_.info("CTA disegnata nel format del post (%s), %s slide, testo %s%s", tipo, len(out),
              scelta or "scritto dal bot", " (ponte + CTA su misura)" if su_misura else "")
    return (out[0], out[1] if len(out) > 1 else None)



def _apply_cta_slide(post: dict, paths: list[Path], failed: list[int], jdir: Path):
    """In fondo al carosello va sempre la nostra slide CTA: sostituisce la CTA della pagina di origine
    (se c'è) oppure si aggiunge come ultima slide. Prima scelta: CTA scritta nello stesso stile del post."""
    if paths:
        styled = None
        _cta_src = {i for i, sl in enumerate(post.get("slides", [])) if sl.get("e_cta")}
        post["_sfondo_post"] = colore_sfondo_post([q for i, q in enumerate(paths)
                                                   if i not in failed and i not in _cta_src])
        _testo_cta_di_riserva(post)
        _cta_nomina_manuale(post)
        _accorcia_cta(post)
        def _crea():
            styled = None
            plain_post = any(sl.get("_via") == "testo-su-sfondo-uniforme" for sl in post.get("slides", []))
            if plain_post and post.get("_sfondo_post"):
                # 14/12: post di solo testo su fondo pieno -> CTA con lo stesso fondo e gli stessi colori del post,
                # non nello stile della CTA della pagina di origine (era grigia con scritte bianche)
                try:
                    styled = _cta_monocolore(post, jdir, paths[0])
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception("CTA nello stile del post non creata")
            if not plain_post:
                # Gabriele 01/12: post con personaggi (es. dialogo tra A e B) -> l'ultima slide è la CTA fatta dal
                # NOSTRO personaggio della pagina (che tiene il manuale, testo in alto senza coprirlo). Tutti gli altri
                # post -> CTA su sfondo monocolore della pagina (le caselle bianche sul disegno "sono brutte").
                from . import cta_illustrata
                if cta_illustrata._personaggio(post) is not None:
                    op = jdir / "originali" / "01.jpg"
                    try:
                        styled = cta_illustrata.make(post, [op.read_bytes()], jdir) if op.exists() else None
                    except Exception:
                        import logging
                        logging.getLogger(__name__).exception("CTA con il personaggio non creata")
                try:
                    styled = styled or _cta_monocolore(post, jdir, paths[0])
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception("CTA monocolore non creata")
            try:
                styled = styled or styled_cta_slide(post, jdir)
            except Exception:
                import logging
                logging.getLogger(__name__).exception("Slide CTA nello stile del post non creata")
                styled = None
            return styled
        parti = parti_cta(post.get("_testo_cta_finale") or "")
        plain = any(sl.get("_via") == "testo-su-sfondo-uniforme" for sl in post.get("slides", []))
        extra = None
        rif = None
        try:
            from PIL import Image as _I
            with _I.open(paths[0]) as _p:
                rif = _p.size
        except Exception:
            pass
        # 02/01: prima di tutto la CTA disegnata nel format del post (niente rotazione di CTA pronte)
        scheletro = (_cta_nel_format(post, paths, jdir) or _cta_pronte(post, jdir, rif)
                     or _cta_con_scheletro(post, parti, jdir, paths))
        if scheletro:
            styled, extra = scheletro
        try:
            from . import cta_illustrata
            con_personaggio = (not plain) and cta_illustrata._personaggio(post) is not None
        except Exception:
            con_personaggio = False
        if scheletro:
            pass                        # CTA con lo scheletro già fatta
        elif len(parti) == 2 and not con_personaggio:
            # Gabriele 13/12: penultima slide = tensione, ultima = libro e chiusura; ognuna ha senso da sola
            import shutil
            post["_testo_cta_finale"] = parti[0]
            prima = _cta_dentro(post, _crea)
            if prima:
                p1 = prima[0].with_name(prima[0].stem + "_parte1" + prima[0].suffix)
                shutil.copyfile(prima[0], p1)
                prima = (p1, prima[1])
            post["_testo_cta_finale"] = parti[1]
            seconda = _cta_dentro(post, _crea)
            post["_testo_cta_finale"] = "\n".join(parti)
            if prima and seconda:
                styled, extra = prima, seconda
            else:                       # una delle due non è venuta: CTA intera su una slide
                styled = _cta_dentro(post, _crea)
        else:
            post["_testo_cta_finale"] = "\n".join(parti) if parti else post.get("_testo_cta_finale")
            styled = _cta_dentro(post, _crea)
        if styled:
            target, info = styled
            slides = post["slides"]
            cta_idx = [i for i, sl in enumerate(slides) if sl.get("e_cta")]
            if cta_idx and cta_idx[-1] >= len(slides) - 2:
                i = cta_idx[-1]
                info["numero"] = i + 1
                slides[i] = info
                paths = paths[:i] + [target] + paths[i + 1:]
                failed = [n for n in failed if n != i + 1]
            else:
                info["numero"] = len(slides) + 1
                slides.append(info)
                paths = paths + [target]
            info["_cta_nostra"] = True
            if extra:
                t2, info2 = extra
                info2["_cta_nostra"] = True
                info2["numero"] = len(slides) + 1 if not (cta_idx and cta_idx[-1] >= len(slides) - 2) else info["numero"] + 1
                pos = info["numero"]          # subito dopo la penultima
                slides.insert(pos, info2)
                for k, sl in enumerate(slides, 1):
                    sl["numero"] = k
                paths = paths[:pos] + [t2] + paths[pos:]
                failed = [n if n <= pos else n + 1 for n in failed]
            return paths, failed
    cta = post.get("cta") or {}
    key = (cta.get("manuale") if cta.get("tipo") == "manuale" else "segui") or "segui"
    # slide del manuale giusto; se non c'è, una vostra slide "segui la pagina";
    # solo se non c'è nessuna vostra slide CTA resta quella della pagina di origine riscritta per noi
    rewritten = any(sl.get("_cta_riscritta") for sl in post.get("slides", []))
    src = cta_file(key)
    if src and src.stem != key:
        key = src.stem
    if not src and rewritten:
        return paths, failed
    if not src:
        if not src:
            post["_avviso"] = ((post.get("_avviso") or "") + "\nManca la vostra slide CTA finale: mandamela come "
                               "immagine con didascalia \"cta segui\" (o \"cta friendzone\", ecc.).").strip()
        return paths, failed
    slides = post["slides"]
    target = paths[0].parent / f"cta_{key}.jpg"
    target.write_bytes(src.read_bytes())
    cta_idx = [i for i, sl in enumerate(slides) if sl.get("e_cta")]
    if cta_idx and cta_idx[-1] >= len(slides) - 2:          # la CTA originale è in fondo: la sostituiamo
        i = cta_idx[-1]
        paths = paths[:i] + [target] + paths[i + 1:]
        slides[i] = {**slides[i], "_canva": {"tipo": "immagine"}, "testo": "(slide CTA " + writer.load_brand()["nome"] + ")"}
        failed = [n for n in failed if n != i + 1]
    else:
        paths = paths + [target]
        slides.append({"numero": len(slides) + 1, "testo": "(slide CTA " + writer.load_brand()["nome"] + ")", "testo_originale": "",
                       "watermark_originale": "", "e_cta": True, "da_modificare": False,
                       "_canva": {"tipo": "immagine"}})
    return paths, failed


def summary(post: dict, failed: list[int], header: str = "") -> str:
    """Messaggio finale: solo intestazione (se c'è) e avvisi importanti. Vuoto se non c'è niente da dire."""
    lines = [header] if header else []
    if failed:
        motivi = []
        for n in failed:
            if 1 <= n <= len(post.get("slides", [])):
                pr = post["slides"][n - 1].get("_problema")
                if pr:
                    motivi.append(f"slide {n}: {pr}")
        lines.insert(0, f"⚠️ POST INCOMPLETO, non pubblicarlo: slide {', '.join(map(str, failed))} non riuscite "
                        "dopo tutti i tentativi e quindi non inviate. Scrivi \"riprova\" per rifarle."
                        + ("\nMotivo: " + " | ".join(motivi)[:600] if motivi else ""))
    if post.get("_avviso"):
        lines.append(post["_avviso"])
    return "\n".join(lines).strip()


async def send_post(bot, chat_id: int, job_id: int, post: dict, paths: list[Path], failed: list[int],
                    only_text: bool = False, header: str = "", numbers: list[int] | None = None,
                    con_descrizione: bool = True) -> None:
    """Invia slide, descrizione e riepilogo. Le slide fallite non vengono inviate.
    `numbers` = numero di slide di ogni percorso (se si invia solo una parte delle slide)."""
    try:   # sempre nei 2200 caratteri di Instagram e sempre con gli hashtag finali (Gabriele 01/12)
        from . import writer
        post["descrizione"] = writer.descrizione_instagram(post.get("descrizione", ""))
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Controllo descrizione non riuscito")
    sent: list[Message] = []
    numbers_given = numbers is not None
    if not only_text:
        numbers = numbers or list(range(1, len(paths) + 1))
        good = [(n, p) for n, p in zip(numbers, paths) if n not in set(failed)]
        for start in range(0, len(good), 10):
            chunk = good[start:start + 10]
            if len(chunk) == 1:   # Telegram vuole almeno 2 file in un gruppo
                n, p = chunk[0]
                sent.append(await bot.send_document(chat_id, p.read_bytes(),
                                                    filename=f"{_nome_file()}_{job_id}_slide_{n:02d}.jpg"))
            else:
                sent += await bot.send_media_group(chat_id, [
                    InputMediaDocument(p.read_bytes(), filename=f"{_nome_file()}_{job_id}_slide_{n:02d}.jpg")
                    for n, p in chunk])
    slide_msgs = list(sent)
    canva_msg = None
    if not only_text and numbers_given is False:
        m = await send_canva(bot, chat_id, job_id, post, paths, failed)
        if m:
            sent.append(m)
            canva_msg = m
        try:                                 # 02/01 sera: foglio con tutte le slide, per il controllo di Claude
            from . import archivio as _arc
            import threading as _th
            _th.Thread(target=_arc.foglio_verifica, args=(job_id, list(paths)), daemon=True).start()
        except Exception:
            pass
        if not failed:   # post completo: va nell'archivio (Gabriele 01/12)
            try:
                from . import archivio
                archivio.registra(job_id, post, slide_msgs, canva_msg)
            except Exception:
                import logging
                logging.getLogger(__name__).exception("Archivio non aggiornato")
    if numbers_given or only_text:   # correzione di un post già consegnato: l'archivio prende le slide nuove
        try:
            from . import archivio
            nuove = {}
            if not only_text:
                fatte = [n for n, _p in good]
                nuove = {n: m for n, m in zip(fatte, slide_msgs)}
            archivio.aggiorna(job_id, post, nuove, solo_testo=only_text)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("Archivio non aggiornato dopo la correzione")
    if con_descrizione:
        # Gabriele 25/12: sotto ogni post 👍 Lo pubblico / 👎 Lo butto (+ motivo), per contare scarti e spesa vera
        try:
            from . import valutazioni
            tasti = valutazioni.tastiera(job_id)
        except Exception:
            tasti = None
        testo = summary(post, failed, header)
        sent.append(await bot.send_message(chat_id, post["descrizione"], reply_markup=None if testo else tasti))
        if testo:
            sent.append(await bot.send_message(chat_id, testo, reply_markup=tasti))
    if failed and paths:
        orig_dir = paths[0].parent / "originali"
        for n in failed:
            op = orig_dir / f"{n:02d}.jpg"
            if op.exists():
                pr = post["slides"][n - 1].get("_problema", "") if n <= len(post["slides"]) else ""
                sent.append(await bot.send_photo(chat_id, op.read_bytes(),
                                                 caption=f"Questa è la slide {n} originale, non riuscita. {pr}"[:1000]))
    for m in sent:
        storage.link_message(chat_id, m.message_id, job_id)


async def send_canva(bot, chat_id: int, job_id: int, post: dict, paths: list[Path], failed: list[int]):
    """File PowerPoint da importare in Canva (testi modificabili nelle slide di solo testo)."""
    try:
        if not paths or len(failed) >= len(paths):
            return None
        out = paths[0].parent / f"{_nome_file()}_{job_id}_Canva.pptx"
        await asyncio.to_thread(canva.build, post, paths, out, failed)
        return await bot.send_document(
            chat_id, out.read_bytes(), filename=out.name,
            caption="File per Canva: in Canva → Crea → Importa file. I testi delle slide di solo testo sono modificabili.")
    except Exception:
        import logging
        logging.getLogger(__name__).exception("File Canva non creato")
        return None


def _nome_file() -> str:
    try:
        return "".join(ch for ch in writer.load_brand()["nome"] if ch.isalnum()) or "Post"
    except Exception:
        return "Post"
