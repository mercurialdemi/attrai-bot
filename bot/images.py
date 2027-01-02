"""Gemini + Pillow: testo italiano sulla slide originale, rimozione watermark, nostro logo."""
from __future__ import annotations

import asyncio
import io
from datetime import datetime

import numpy as np
import re
import logging
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from . import config, textslide, writer

log = logging.getLogger(__name__)

_gclient = None
RATIOS = ["1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9"]
OUT_WIDTH = 1080


def gclient():
    global _gclient
    if _gclient is None:
        from google import genai
        from google.genai import types
        # mai bloccati all'infinito: se Gemini non risponde entro 2 minuti si passa oltre
        _gclient = genai.Client(api_key=config.GEMINI_API_KEY, http_options=types.HttpOptions(timeout=120_000))
    return _gclient


# ---------------------------------------------------------------- utilità

def _font(size: int) -> ImageFont.FreeTypeFont:
    if config.FONT_PATH.exists():
        return ImageFont.truetype(str(config.FONT_PATH), size)
    return ImageFont.load_default(size=size)


def _hex(c: str, alpha: int = 255) -> tuple:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4)) + (alpha,)


def nearest_ratio(w: int, h: int) -> str:
    r = w / h
    return min(RATIOS, key=lambda s: abs(int(s.split(":")[0]) / int(s.split(":")[1]) - r))


def _fit(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Ridimensiona e ritaglia al centro per riempire esattamente `size`."""
    tw, th = size
    scale = max(tw / img.width, th / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left, top = (img.width - tw) // 2, (img.height - th) // 2
    return img.crop((left, top, left + tw, top + th))


def a_verticale(data: bytes) -> bytes:
    """Le slide escono sempre verticali 4:5 come i post di Instagram (Gabriele 29/11). Un originale più largo
    (quadrato, orizzontale) si allunga in alto e in basso senza tagliare niente: con lo stesso colore se i bordi
    sono a tinta unita, altrimenti con la foto stessa sfocata e scurita dietro."""
    try:
        im = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return data
    w, h = im.size
    if w / h < 0.8 * 0.98:
        # più alto di 4:5 (3:4, 9:16): si allarga ai lati, sempre senza tagliare niente (Gabriele 30/11: un post
        # in 3:4 con la CTA in 4:5 è uscito con le scritte tagliate ai lati su Instagram)
        W = round(h * 4 / 5)
        pad_sx = (W - w) // 2
        a = np.asarray(im).astype(np.float32)
        k = max(2, w // 40)
        sx, dx = a[:, :k].reshape(-1, 3), a[:, -k:].reshape(-1, 3)
        if float(np.concatenate([sx, dx]).std(axis=0).max()) < 12:
            out = Image.new("RGB", (W, h), tuple(int(c) for c in np.median(sx, axis=0)))
            out.paste(Image.new("RGB", (W - pad_sx - w, h), tuple(int(c) for c in np.median(dx, axis=0))), (pad_sx + w, 0))
        else:
            dietro = _fit(im, (W, h)).filter(ImageFilter.GaussianBlur(max(20, w // 30)))
            out = ImageEnhance.Brightness(dietro).enhance(0.55)
        out.paste(im, (pad_sx, 0))
        buf = io.BytesIO()
        out.save(buf, "JPEG", quality=95)
        return buf.getvalue()
    if w / h <= 0.8 * 1.02:
        return data
    H = round(w * 5 / 4)
    pad_top = (H - h) // 2
    a = np.asarray(im).astype(np.float32)
    bordo_su, bordo_giu = a[: max(2, h // 40)].reshape(-1, 3), a[-max(2, h // 40):].reshape(-1, 3)
    unita = float(np.concatenate([bordo_su, bordo_giu]).std(axis=0).max()) < 12
    if unita:
        out = Image.new("RGB", (w, H), tuple(int(c) for c in np.median(bordo_su, axis=0)))
        giu = Image.new("RGB", (w, H - pad_top - h), tuple(int(c) for c in np.median(bordo_giu, axis=0)))
        out.paste(giu, (0, pad_top + h))
    else:
        dietro = _fit(im, (w, H)).filter(ImageFilter.GaussianBlur(max(20, w // 30)))
        out = ImageEnhance.Brightness(dietro).enhance(0.55)
    out.paste(im, (0, pad_top))
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=95)
    return buf.getvalue()


def output_size(original: Image.Image) -> tuple[int, int]:
    """Stessa risoluzione dell'originale: nessun ridimensionamento, nessuna perdita di qualità."""
    return original.size


def ritaglia_schermata(img: Image.Image) -> Image.Image:
    """Schermata del telefono (barra in alto, intestazione, icone e didascalia di Instagram attorno al post):
    si tiene solo il post (riquadro 4:5, 1:1 o 3:4 largo quanto lo schermo). Se il post ha lo sfondo a tinta
    unita, si tolgono anche le scritte di Instagram sovrapposte (nome della pagina, "3/16", cuore e numeri).
    Un'immagine che non è una schermata torna identica."""
    import numpy as np
    W, H = img.size
    if H / W < 1.6:
        return img
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    edge = np.median(np.concatenate([a[:, 1:7], a[:, W - 7:W - 1]], axis=1), axis=1)   # bordi, riga per riga
    app = np.median(edge[:max(8, int(H * 0.03))], axis=0)                             # sfondo dell'app
    diff = np.abs(edge - app).max(axis=1) > 7
    best, s, e, gap = (0, -1), None, 0, 0
    for y, f in enumerate(diff):
        if f:
            s = y if s is None else s
            e, gap = y, 0
        elif s is not None:
            gap += 1
            if gap > 3:
                best = max(best, (s, e), key=lambda r: r[1] - r[0])
                s = None
    if s is not None:
        best = max(best, (s, e), key=lambda r: r[1] - r[0])
    y0, y1 = best
    ratio = next((r for r in (1.25, 1.0, 4 / 3) if abs((y1 - y0 + 1) / W - r) < 0.03), None)
    if ratio is None:
        return img
    y0 = max(0, y1 + 1 - round(W * ratio))
    post = img.convert("RGB").crop((0, y0, W, y1 + 1))
    try:
        post = _togli_interfaccia(post, a[y1 + 1:], W)
    except Exception as ex:                       # la pulizia è un di più: il ritaglio resta comunque
        log.warning("Schermata: interfaccia non tolta (%s)", ex)
    log.info("Schermata del telefono: tenuto solo il post (%dx%d)", post.width, post.height)
    return post


def _togli_interfaccia(post: Image.Image, below, W: int) -> Image.Image:
    """Su un post a tinta unita copre col colore dello sfondo le scritte di Instagram sovrapposte: intestazione
    in alto, contatore "3/16" in alto a destra, colonna di icone e numeri a destra (che continua sotto il post)."""
    import cv2
    import numpy as np
    a = np.asarray(post).astype(np.int16)
    h, w, _ = a.shape
    border = np.concatenate([a[:, :4].reshape(-1, 3), a[:, -4:].reshape(-1, 3), a[-4:].reshape(-1, 3)])
    bg = np.median(border, axis=0)
    dist = np.abs(a - bg).max(axis=2)
    if (dist < 30).mean() < 0.78:                 # foto o illustrazione: non si tocca
        return post
    # colonna delle icone: dove c'è inchiostro subito sotto il post, nel quarto destro dello schermo
    col = None
    if below is not None and len(below):
        bl = below[:max(1, int(h * 0.4)), int(W * 0.75):]
        bd = np.abs(bl - np.median(bl.reshape(-1, 3), axis=0)).max(axis=2) > 60
        xs = np.where(bd.any(axis=0))[0]
        if len(xs):
            col = (int(W * 0.75) + xs.min(), int(W * 0.75) + xs.max())
    ink = (dist > 60).astype(np.uint8)
    # lettere vicine (anche tra parole) = un solo pezzo: una riga di testo non si spezza
    joined = cv2.dilate(ink, np.ones((5, max(9, w // 40)), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(joined)
    out = np.asarray(post).copy()
    fill = tuple(int(c) for c in bg)
    for i in range(1, n):
        x, y, bw, bh, _area = stats[i]
        x1, y1 = x + bw, y + bh
        cx = x + bw / 2
        header = y1 < h * 0.115
        counter = y1 < h * 0.23 and x > w * 0.75
        action = (col is not None and x >= col[0] - 8 and x1 <= col[1] + 8 and y > h * 0.4
                  and abs(cx - (col[0] + col[1]) / 2) < w * 0.06)
        if header or counter or action:
            out[max(0, y - 3):min(h, y1 + 3), max(0, x - 3):min(w, x1 + 3)] = fill
            if counter:
                # anche la pillola grigio scuro attorno al contatore (troppo tenue per la soglia del testo)
                zy, zx = int(h * 0.23), int(w * 0.75)
                ys, xs = np.where(dist[:zy, zx:] > 12)
                if len(xs):
                    out[max(0, ys.min() - 3):min(h, ys.max() + 4), max(0, zx + xs.min() - 3):min(w, zx + xs.max() + 4)] = fill
    return Image.fromarray(out)


def ritaglia_schermata_bytes(data: bytes) -> bytes:
    img = Image.open(io.BytesIO(data))
    out = ritaglia_schermata(img)
    if out is img:
        return data
    b = io.BytesIO()
    out.save(b, "JPEG", quality=95, subsampling=0)
    return b.getvalue()


def _wm_bands(slide: dict, W: int, H: int) -> list[tuple[int, int, int, int]]:
    pos = (slide.get("watermark_originale") or "").lower()
    if not pos.strip():
        return []
    bands = []
    if any(k in pos for k in ("basso", "bottom", "sotto")) or not any(k in pos for k in ("alto", "top", "sopra", "centro", "metà", "mezzo")):
        bands.append((0, int(H * 0.84), W, H))
    if any(k in pos for k in ("alto", "top", "sopra")):
        bands.append((0, 0, W, int(H * 0.14)))
    if any(k in pos for k in ("centro", "metà", "mezzo")):
        bands.append((0, int(H * 0.35), W, int(H * 0.65)))
    return bands


def _composite(original: Image.Image, edited: Image.Image, boxes: list[tuple[int, int, int, int]],
               pad: float = 0.02) -> Image.Image:
    """Dell'immagine rifatta da Gemini si prendono SOLO le zone del testo (e del watermark):
    tutto il resto resta il pixel originale, identico e alla stessa qualità."""
    from PIL import ImageFilter
    W, H = original.size
    edited = edited if edited.size == original.size else _fit(edited, original.size)
    import numpy as np
    mask = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(mask)
    px, py = int(W * pad), int(H * pad)
    for x0, y0, x1, y1 in boxes:
        d.rectangle((max(0, x0 - px), max(0, y0 - py), min(W, x1 + px), min(H, y1 + py)), fill=255)
    # i riquadri di Claude possono essere un po' stretti: si prende da Gemini anche ciò che ha cambiato
    # (lettere cancellate) nei dintorni dei riquadri, così non restano pezzi di parole
    near = Image.new("L", (W, H), 0)
    dn = ImageDraw.Draw(near)
    qx, qy = int(W * 0.12), int(H * 0.08)
    for x0, y0, x1, y1 in boxes:
        dn.rectangle((max(0, x0 - qx), max(0, y0 - qy), min(W, x1 + qx), min(H, y1 + qy)), fill=255)
    diff = np.abs(np.asarray(edited, np.int16) - np.asarray(original, np.int16)).max(axis=2) > 60
    # solo dove nell'originale c'erano lettere (pixel molto diversi dallo sfondo sfocato), non dove Gemini
    # ha "reinventato" la foto: così la foto resta quella vera, nitida
    g = np.asarray(original.convert("L"), np.int16)
    blur = np.asarray(original.convert("L").filter(ImageFilter.BoxBlur(12)), np.int16)
    letters = np.abs(g - blur) > 40
    diff = diff & np.asarray(Image.fromarray((letters * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(7))) > 0
    changed = Image.fromarray((diff * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(9))
    changed = Image.fromarray(np.minimum(np.asarray(changed), np.asarray(near)))
    mask = Image.fromarray(np.maximum(np.asarray(mask), np.asarray(changed)))
    mask = mask.filter(ImageFilter.GaussianBlur(max(2, W // 200)))
    return Image.composite(edited, original, mask)


# ---------------------------------------------------------------- Gemini

def _base_prompt(slide: dict, mode: str, feedback: str = "") -> str:
    wm = slide.get("watermark_originale") or "any handle, page name, username or logo of the original page"
    remove = (f"Completely remove the watermark of the original page ({wm}) and rebuild the background "
              "underneath so that no trace of it remains.")
    keep = ("Keep the illustration, characters, background, colors and composition exactly as they are. "
            "Do not add any other text, logo, handle or watermark. Keep the bottom-right corner clean.")
    testo = (slide.get("testo") or "").strip()

    if mode == "overlay":
        return ("Edit this Instagram slide. Remove ALL the text on it, rebuilding the background where the text was. "
                f"{remove} {keep}")
    if not testo:
        if (slide.get("testo_originale") or "").strip():
            return f"Edit this Instagram slide. Remove all the text on it, rebuilding the background. {remove} {keep}"
        return f"Edit this Instagram slide. {remove} {keep}"
    return (
        "Edit this Instagram slide.\n"
        "1. Replace all the existing text with the Italian text below. Use exactly the same font style, weight, size, "
        "color, alignment, line breaks and position as the original text, so it looks like the original designer wrote it. "
        "Spell every word EXACTLY as given, including accents and punctuation:\n"
        f'"""\n{testo}\n"""\n'
        f"2. {remove}\n"
        f"3. {keep}"
    )


def _chi_sostituire(brand: dict) -> str:
    """Chi diventa il personaggio della pagina nei post disegnati (Gabriele 30/11): "uomo" o "donna" (vuoto = no)."""
    chi = str(brand.get("personaggio_al_posto") or "").strip().lower()
    return chi or ("uomo" if brand.get("scheletro_al_posto_uomo") else "")


def _scheletro_al_posto_uomo(slide: dict, brand: dict) -> Image.Image | None:
    """Gabriele 30/11: nei post disegnati (es. "good woman / bad woman") l'uomo (o la donna, per Amore Infedele)
    diventa il personaggio della pagina. Restituisce il riferimento del personaggio se la slide va trattata così."""
    # 02/01 sera (Gabriele: "non hai capito dove mettere il nostro avatar, aveva più senso senza mai l'avatar"):
    # nei post presi dai link il personaggio della pagina NON sostituisce più nessuno. Si riaccende con
    # sostituisci_personaggio: true nella scheda della pagina.
    # Gabriele 02/01: "se capisci dove mettere l'avatar, il dialogo magari è fatto con 2 persone e basta, metti
    # il nostro avatar": solo quando è chiaro (dialogo tra due persone e si sa chi è il nostro)
    if not (brand.get("sostituisci_personaggio", False) or (slide.get("_avatar_sicuro") and slide.get("_avatar_chi"))):
        return None
    chi = _chi_sostituire(brand)
    flag = {"uomo": "uomo_disegnato", "donna": "donna_disegnata"}.get(chi)
    if not (flag and slide.get(flag) and config.OPENAI_API_KEY):
        return None
    if slide.get("_avatar_qui") is False:     # in questa slide la persona-avatar non c'è: nessuno diventa avatar
        return None
    rel = str(brand.get("personaggio") or "").strip()
    try:
        return Image.open(config.ROOT / rel).convert("RGB") if rel else None
    except Exception:
        return None


SCHELETRO_DESC = ("an elegant skeleton with a black hat with a red band, dark pinstripe three-piece suit, white shirt, red tie and red "
                  "flower on the lapel; he stays clearly recognizable (skull face, black hat with red band, suit, red tie). His hat is BLACK with a red band, as in the reference.")


def scambio_prompt(brand: dict, persona: str = "") -> str:
    chi = _chi_sostituire(brand)
    desc = str(brand.get("personaggio_descrizione") or "").strip() or SCHELETRO_DESC
    if persona:
        # Gabriele 18/12: in un dialogo A/B l'avatar resta sempre sullo stesso personaggio
        pron = "her" if chi == "donna" else "his"
        return (
            f"\n4. CHARACTER SWAP: replace ONLY this one character (described in Italian): \"{persona}\" with the "
            f"character of the SECOND reference image (the mascot of the page): {desc}. Every other person in the "
            "illustration, including other men or women, stays EXACTLY as drawn. Keep "
            f"{pron} pose, position, size, gestures, body language and the interaction with the other characters. "
            "Draw the new character in the SAME art style, line work, shading and colors as this slide, clearly "
            "recognizable as the reference character; exactly two arms and two hands. Everyone fully and elegantly "
            "dressed; nothing suggestive."
        )
    desc = str(brand.get("personaggio_descrizione") or "").strip() or SCHELETRO_DESC
    chi_en = "adult WOMAN" if chi == "donna" else "adult MAN"
    pron = "her" if chi == "donna" else "his"
    return (
        f"\n4. CHARACTER SWAP: replace every {chi_en} in the illustration with the character of the SECOND reference "
        f"image (the mascot of the page): {desc}. Keep exactly {pron} pose, position, size, gestures, body language "
        "and the interaction with the other characters (if they were hugging, the new character hugs the same way). "
        "Draw the new character in the SAME art style, line work, shading and colors as this slide, so it looks like "
        "part of the original illustration, but clearly recognizable as the reference character; exactly two arms and "
        "two hands. Everyone and everything else (the other characters, background, text areas) stays exactly as it "
        "is. Everyone fully and elegantly dressed; nothing suggestive."
    )


def _openai_text_prompt(slide: dict) -> str:
    """Prompt per OpenAI quando scrive lui il testo italiano (come nella Carousel Factory del collaboratore:
    testo esatto tra due marcatori, mai aggiungere o togliere parole), ma partendo dalla slide originale."""
    wm = slide.get("watermark_originale") or "any handle, page name, username or logo of the original page"
    testo = (slide.get("testo") or "").strip().replace("[[", "").replace("]]", "").replace("{{", "").replace("}}", "")
    evid = [b.get("colore_evidenziato") for b in (slide.get("blocchi") or []) if b.get("colore_evidenziato")]
    hl = ""
    if "[[" in (slide.get("testo") or ""):
        parti = re.findall(r"\[\[(.+?)\]\]", slide.get("testo") or "", flags=re.S)
        hl = (" Words highlighted in a different color in the original stay highlighted in the same color"
              + (f" ({evid[0]})" if evid else "") + ": " + "; ".join(" ".join(x.split()) for x in parti) + ".")
    if not testo:      # slide senza testo da tradurre (solo il cambio del personaggio)
        return ("Edit this Instagram carousel slide. Produce ONE single finished slide, same format, no grid, no "
                "frame, no Instagram interface.\n1. Keep any existing text exactly as it is.\n"
                f"2. Completely remove the watermark of the original page ({wm}) and rebuild the background underneath.\n"
                "3. Keep everything else IDENTICAL to the original. Do not add any other text, logo, handle or "
                "watermark. Keep the bottom-right corner clean.")
    return (
        "Edit this Instagram carousel slide. Produce ONE single finished slide, same format, no grid, no frame, "
        "no Instagram interface.\n"
        "1. Replace ALL the existing text with the Italian text below. Typeset it EXACTLY as written: never add, "
        "translate, omit or rewrite a word; keep accents, punctuation and the line breaks. Use the same font style, "
        "weight, size, color, alignment and position as the original text, inside the same text areas, with the same "
        "margins: it must look like the original designer wrote it in Italian. Nothing may touch or cross the edges. SAFE AREA: every letter must stay at least 7% of the slide width away from the LEFT and RIGHT edges, because the Instagram profile grid crops the sides; if a line would go closer, break it into one more line or make it slightly smaller, even if the original text was wider. READABILITY: every piece of text must have strong contrast with what is behind it. Never pale orange, light yellow, beige or pastel text on a white or light background: if the original uses a light colour on a light background, use a darker, saturated version of that colour (deep orange, dark red) so it reads at a glance on a phone. "
        "READABILITY FIRST: the letters must be as BIG and as BOLD as the original ones (same letter height, same "
        "thick strokes, same heavy lettering style); never switch to a thinner, lighter or more condensed font and "
        "never make the text visibly smaller than the original. If the Italian text is longer, use the EMPTY "
        "background around it (one more line, or wider lines only where the background is empty) instead of "
        "shrinking it; reduce the size only as a last resort and never by more than about 10%. "
        "The text must never touch or overlap the illustration, characters, objects or furniture: keep at least the "
        "same clear gap from them as the original text had. "
        "Accented capitals (È, À, Ù, Ì, Ò) need room: their accents must never touch or overlap the line above; "
        "add a little more space between lines. "
        "Speech bubbles: every line, including the first and the last word, stays well inside its bubble with clear "
        "empty space between the letters and the bubble outline on every side (like the original)."
        + hl + "\nTEXT_BEGIN\n" + testo + "\nTEXT_END\n"
        f"2. Completely remove the watermark of the original page ({wm}) and rebuild the background underneath.\n"
        "3. Keep everything else IDENTICAL to the original: illustration, characters and their poses, speech bubbles "
        "(shape and position), photo, background texture and grain, colors, composition. Do not add any other text, "
        "logo, handle or watermark. Keep the bottom-right corner clean. EXCEPTION (Gabriele 28/12): small words that "
        "are PART OF THE DRAWING (labels, signs, phone or TV screens, book covers, words in small bubbles or "
        "thought clouds) must not stay in Spanish, English or any other language: write them in natural Italian, in "
        "the same lettering style and position (e.g. MESES -> MESI, HORAS -> ORE, Errores -> Errori)."
    )


def _prompt(slide: dict, mode: str, feedback: str = "") -> str:
    p = _openai_text_prompt(slide) if mode == "openai-testo" else _base_prompt(slide, mode)
    if slide.get("_scheletro") and mode == "openai-testo":
        p += slide.get("_scambio_prompt") or ""
    if feedback:
        p += f"\n\nA previous attempt had these problems, fix them: {feedback}"
    return p


_oclient = None


_ULTIMO_MOTORE = {"nome": ""}


def _motore() -> str:
    if _ULTIMO_MOTORE["nome"]:
        return _ULTIMO_MOTORE["nome"]
    return "OpenAI" if (config.MOTORE_IMMAGINI == "openai" and config.OPENAI_API_KEY) else "Gemini"


def _openai_edit(original: Image.Image, prompt: str, extra: list | None = None) -> Image.Image | None:
    """Stessa cosa di Gemini con il modello immagini di OpenAI: riceve la slide e il prompt, restituisce la slide nuova.
    `extra`: altre immagini di riferimento dopo la prima (es. il nostro personaggio, lo scheletro)."""
    global _oclient
    try:                                   # Gabriele 17/12: il sigaro ce l'ha solo l'avatar di AttraiSeduci
        from . import pagine
        if pagine.corrente() != "attraiseduci" and re.search(r"personaggio|character|skeleton|scheletro", prompt, re.I):
            prompt = (re.sub(r",?\s*(il fumo del sigaro che sale|cigar smoke rising|sigaro|cigar)", "", prompt)
                      + " Il personaggio NON fuma: niente sigaro, niente sigaretta, niente fumo in mano o in bocca.")
    except Exception:
        pass
    import base64
    from openai import OpenAI
    if _oclient is None:
        _oclient = OpenAI(api_key=config.OPENAI_API_KEY, timeout=180, max_retries=1)
    scale = 1088 / original.width                               # stessa proporzione, lati multipli di 16
    w, h = 1088, max(16, round(original.height * scale / 16) * 16)
    h = min(max(h, w // 3 // 16 * 16 + 16), w * 3)
    buf = io.BytesIO()
    original.convert("RGB").save(buf, "PNG")
    img_arg = ("slide.png", buf.getvalue(), "image/png")
    if extra:
        img_arg = [img_arg]
        for k, im in enumerate(extra):
            b = io.BytesIO()
            im.convert("RGB").save(b, "PNG")
            img_arg.append((f"riferimento{k + 2}.png", b.getvalue(), "image/png"))
    args = dict(model=config.OPENAI_IMAGE_MODEL, image=img_arg,
                prompt=prompt, quality=config.OPENAI_IMAGE_QUALITY)
    if config.OPENAI_IMAGE_MODEL.startswith("gpt-image-2"):
        args["size"] = f"{w}x{h}"
    else:                                                       # modelli vecchi: tre formati fissi, fedeltà alta
        args["size"] = "1024x1536" if h > w * 1.1 else ("1536x1024" if w > h * 1.1 else "1024x1024")
        args["input_fidelity"] = "high"
    from bot import costi
    costi.controlla("immagini_openai")                          # tetto di spesa del giorno (Claude + OpenAI)
    resp = _oclient.images.edit(**args)
    costi.registra_openai(getattr(resp, "usage", None), config.OPENAI_IMAGE_QUALITY)
    data = resp.data[0].b64_json if resp.data else None
    if not data:
        return None
    return Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")


def _openai_scrive(slide: dict) -> bool:
    """OpenAI scrive direttamente il testo italiano (stile Carousel Factory) quando è il motore scelto."""
    return (config.MOTORE_IMMAGINI == "openai" and bool(config.OPENAI_API_KEY)
            and bool((slide.get("testo") or "").strip()))


def _gemini_edit(original: Image.Image, prompt: str, extra: list | None = None) -> Image.Image | None:
    """Motore immagini scelto (il nome è rimasto per compatibilità). Con "gemini-poi-openai" si prova Gemini e,
    solo se non risponde, non produce l'immagine o il credito è finito, si passa a OpenAI."""
    m = config.MOTORE_IMMAGINI
    if (m == "openai" or extra) and config.OPENAI_API_KEY:
        _ULTIMO_MOTORE["nome"] = "OpenAI"
        return _openai_edit(original, prompt, extra)
    if m == "gemini-poi-openai" and config.OPENAI_API_KEY:
        try:
            out = _gemini_only(original, prompt)
            if out is not None:
                _ULTIMO_MOTORE["nome"] = "Gemini"
                return out
            log.warning("Gemini non ha prodotto l'immagine: passo a OpenAI")
        except Exception as e:
            log.warning("Gemini non disponibile (%s): passo a OpenAI", str(e)[:150])
        _ULTIMO_MOTORE["nome"] = "OpenAI"
        return _openai_edit(original, prompt)
    _ULTIMO_MOTORE["nome"] = "Gemini"
    return _gemini_only(original, prompt)


def _gemini_only(original: Image.Image, prompt: str) -> Image.Image | None:
    from google.genai import types
    resp = gclient().models.generate_content(
        model=config.GEMINI_IMAGE_MODEL,
        contents=[prompt, original],
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio=nearest_ratio(original.width, original.height)),
        ),
    )
    parts = getattr(resp, "parts", None)
    if not parts and getattr(resp, "candidates", None):
        content = resp.candidates[0].content
        parts = content.parts if content else None
    for part in parts or []:
        if getattr(part, "inline_data", None) and part.inline_data.data:
            return Image.open(io.BytesIO(part.inline_data.data)).convert("RGB")
    return None


# ---------------------------------------------------------------- testo e logo con Pillow

def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> list[str]:
    from .textslide import a_capo_bello          # 23/12: niente parole sole né articoli in fondo alla riga
    lines: list[str] = []
    wo = lambda ws: draw.textlength(" ".join(ws), font=font)
    for paragraph in text.split("\n"):
        righe = a_capo_bello(paragraph.split(), wo, max_w)
        lines += [" ".join(r) for r in righe] or [""]
    return lines


def draw_text_overlay(img: Image.Image, text: str, brand: dict) -> Image.Image:
    """Scrive il testo italiano centrato, con dimensione automatica (modalità overlay)."""
    if not text.strip():
        return img
    style = brand.get("testo_overlay", {})
    img = img.convert("RGBA")
    draw = ImageDraw.Draw(img)
    max_w, max_h = int(img.width * 0.84), int(img.height * 0.62)
    size = int(img.width * 0.075)
    while size > 22:
        font = _font(size)
        lines = _wrap(draw, text, font, max_w)
        line_h = int(size * 1.25)
        if line_h * len(lines) <= max_h:
            break
        size -= 3
    block_h = line_h * len(lines)
    pos = style.get("posizione", "centro")
    y = {"alto": int(img.height * 0.12), "basso": img.height - block_h - int(img.height * 0.16)}.get(
        pos, (img.height - block_h) // 2)
    for ln in lines:
        w = draw.textlength(ln, font=font)
        draw.text(((img.width - w) / 2, y), ln, font=font, fill=_hex(style.get("colore", "#FFFFFF")),
                  stroke_width=max(2, size // 18), stroke_fill=_hex(style.get("contorno", "#000000")))
        y += line_h
    return img.convert("RGB")


# 30/12 Gabriele: "per tutti i post, nell'immagine profilo cambiamo almeno la posa". Ogni pagina può avere una
# raccolta di pose del suo personaggio (fatte una volta sola con /pose); ogni post ne usa una diversa, sempre la
# stessa dentro lo stesso post.
import contextvars as _cv
_POSA = _cv.ContextVar("posa_logo", default=None)

POSE = [
    "standing, leaning with one shoulder against a dark wall, arms crossed, looking at the viewer",
    "sitting at a bar counter, one elbow on the counter, a glass of whisky in his hand",
    "standing by a tall window at night, looking out, hands in his pockets",
    "adjusting his tie with one hand, slight confident smile",
    "sitting in the same red armchair but leaning forward, elbows on his knees, hands joined",
    "tipping his hat with one hand, as a greeting",
    "standing with one hand in his pocket, the other holding a lit match near his face",
    "sitting on a step of an elegant staircase, relaxed, one arm on his knee",
]


def _pose_dir() -> Path:
    from . import pagine
    return pagine._base_data() / "pose_logo" / pagine.corrente()


def pose_disponibili() -> list[Path]:
    try:
        return sorted(_pose_dir().glob("*.png"))
    except OSError:
        return []


def nuova_posa() -> None:
    """Da chiamare all'inizio di ogni post: sceglie la posa del logo per quel post (diversa dall'ultima)."""
    import random
    pose = pose_disponibili()
    if not pose:
        _POSA.set(None)
        return
    ultima = _pose_dir() / ".ultima"
    try:
        prima = ultima.read_text().strip()
    except OSError:
        prima = ""
    scelte = [p for p in pose if p.name != prima] or pose
    p = random.choice(scelte)
    _POSA.set(str(p))
    try:
        ultima.write_text(p.name)
    except OSError:
        pass


def genera_pose(n: int = 6) -> list[Path]:
    """Crea n pose del personaggio partendo dal logo della pagina (una volta sola, circa 3 centesimi l'una)."""
    if not config.LOGO_PATH.exists():
        return []
    base = Image.open(config.LOGO_PATH).convert("RGB")
    d = _pose_dir()
    d.mkdir(parents=True, exist_ok=True)
    gia = len(pose_disponibili())
    fatte = []
    for k, posa in enumerate(POSE[gia:gia + n]):
        prompt = ("This is the profile picture of an Instagram page: its mascot character. Make a NEW profile picture "
                  "of the SAME character, same face, same clothes, same colors, same painting style, same dark "
                  f"background and lighting, square format, centered so it works inside a circle. New pose: {posa}. "
                  "The character stays clearly recognizable. No text, no logo, no frame.")
        try:
            im = _openai_edit(base, prompt)
        except Exception:
            log.exception("Posa del logo non generata")
            im = None
        if im is None:
            continue
        side = min(im.size)
        im = im.crop(((im.width - side) // 2, (im.height - side) // 2,
                      (im.width + side) // 2, (im.height + side) // 2)).resize((736, 736), Image.LANCZOS)
        f = d / f"posa_{gia + k + 1:02d}.png"
        im.save(f)
        fatte.append(f)
    return fatte


def _circle_logo(diameter: int) -> Image.Image | None:
    posa = _POSA.get()
    sorgente = Path(posa) if posa and Path(posa).exists() else config.LOGO_PATH
    if not sorgente.exists():
        return None
    logo = Image.open(sorgente).convert("RGBA")
    side = min(logo.size)
    logo = logo.crop(((logo.width - side) // 2, (logo.height - side) // 2,
                      (logo.width + side) // 2, (logo.height + side) // 2))
    logo = logo.resize((diameter, diameter), Image.LANCZOS)
    mask = Image.new("L", (diameter * 4, diameter * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, diameter * 4 - 1, diameter * 4 - 1), fill=255)
    mask = mask.resize((diameter, diameter), Image.LANCZOS)
    alpha = Image.composite(logo.getchannel("A"), Image.new("L", logo.size, 0), mask)
    logo.putalpha(alpha)
    return logo


def _free_spot(img: Image.Image, w: int, h: int, margin: int, preferred: str,
               avoid: list[tuple[int, int, int, int]]) -> tuple[int, int]:
    """Sceglie l'angolo dove il logo non copre scritte: niente sovrapposizione con le zone di testo
    e zona il più possibile 'calma' (senza lettere o dettagli)."""
    import numpy as np
    W, H = img.size
    spots = {
        "basso-destra": (W - margin - w, H - margin - h), "basso-sinistra": (margin, H - margin - h),
        "alto-destra": (W - margin - w, margin), "alto-sinistra": (margin, margin),
        "basso-centro": ((W - w) // 2, H - margin - h), "alto-centro": ((W - w) // 2, margin),
    }
    order = [preferred] + [k for k in spots if k != preferred]
    g = np.asarray(img.convert("L")).astype(np.int16)
    best, best_score = spots.get(preferred, spots["basso-destra"]), None
    for k in order:
        x, y = spots.get(k, spots["basso-destra"])
        r = (x - 12, y - 12, x + w + 12, y + h + 12)
        if any(not (r[2] < b[0] or r[0] > b[2] or r[3] < b[1] or r[1] > b[3]) for b in avoid):
            continue
        z = g[max(0, r[1]):min(H, r[3]), max(0, r[0]):min(W, r[2])]
        if z.size == 0:
            continue
        busy = float(np.abs(np.diff(z, axis=1)).mean() + np.abs(np.diff(z, axis=0)).mean())
        if busy < 6:                       # zona calma: va bene, nell'ordine di preferenza
            return x, y
        if best_score is None or busy < best_score:
            best, best_score = (x, y), busy
    return best


def misura_watermark(original: Image.Image, slide: dict) -> None:
    """Misura quanto è alto il watermark della pagina di origine (logo/scritta), così il nostro marchio
    prende la stessa grandezza: se il loro era piccolo, il nostro è piccolo. Salva l'altezza come frazione
    della larghezza della slide in slide['_wm_alto']."""
    import numpy as np
    W, H = original.size
    wb = textslide.wm_box(slide, W, H)
    if not wb:
        return
    bh = wb[3] - wb[1]
    alto = bh
    try:
        px, py = int(W * 0.01), int(H * 0.01)
        x0, y0, x1, y1 = max(0, wb[0] - px), max(0, wb[1] - py), min(W, wb[2] + px), min(H, wb[3] + py)
        g = np.asarray(original.convert("L").crop((x0, y0, x1, y1))).astype(np.int16)
        bordo = np.concatenate([g[0], g[-1], g[:, 0], g[:, -1]])
        bg = float(np.median(bordo))
        if float(np.abs(bordo - bg).mean()) < 18:          # sfondo abbastanza uniforme: si misurano le lettere vere
            ink = np.abs(g - bg) > 45
            rows = np.where(ink.sum(axis=1) >= max(2, ink.shape[1] // 200))[0]
            if rows.size:
                h_ink = int(rows[-1] - rows[0] + 1)
                if bh * 0.3 <= h_ink <= bh * 1.6:
                    alto = h_ink
    except Exception as e:
        log.debug("Misura watermark non riuscita: %s", e)
    slide["_wm_alto"] = round(alto / W, 4)


def _scritte_nuove(img: Image.Image, orig: Image.Image):
    """Maschera dei pixel con scritte NUOVE rispetto all'originale (testo italiano che OpenAI ha messo dove
    prima non c'era niente): il pixel è molto più chiaro o più scuro di tutto ciò che c'era lì attorno."""
    import numpy as np
    a = img.convert("L")
    o = orig.convert("L").resize(a.size)
    k = max(3, (a.width // 90) | 1)
    hi = np.asarray(o.filter(ImageFilter.MaxFilter(k))).astype(np.int16)
    lo = np.asarray(o.filter(ImageFilter.MinFilter(k))).astype(np.int16)
    g = np.asarray(a).astype(np.int16)
    return (g > hi + 70) | (g < lo - 70)


def add_brand_mark(img: Image.Image, brand: dict, avoid: list | None = None,
                   at: tuple | None = None, alto: float | None = None,
                   originale: Image.Image | None = None) -> Image.Image:
    """Logo circolare + nome della pagina: al posto del watermark della pagina di origine (`at`, il suo riquadro)
    se lì non copre scritte, altrimenti nell'angolo più libero. Con `originale` (slide riscritta da OpenAI,
    che può spostare il testo) si controllano anche le scritte vere dell'immagine, non solo le caselle stimate."""
    wm = brand.get("watermark", {})
    W, H = img.size
    d = max(36, int(W * float(wm.get("larghezza_logo", 0.075))))
    if at and alto and wm.get("stessa_grandezza", True):
        # stessa grandezza del watermark che sostituiamo (entro limiti leggibili)
        # minimo alzato (Gabriele 20/11, post 155: "logo troppo piccolo" al posto di un handle sottile)
        d = int(min(max(W * alto, W * 0.062, 40), W * 0.11))
    margin = int(W * 0.04)
    text = wm.get("testo", brand.get("nome", ""))
    font = _font(int(d * 0.42))
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    text_w = int(draw.textlength(text, font=font))
    gap = int(d * 0.25)
    logo = _circle_logo(d)
    total_w = (d + gap if logo else 0) + text_w

    pos = wm.get("posizione", "basso-destra")
    x, y = _free_spot(img, total_w, d, margin, pos, avoid or [])
    # 02/01 (Gabriele: "mi hai messo il logo in mezzo all'immagine, fa schifo"): il logo va al posto del loro
    # watermark SOLO se quello stava vicino a un bordo; un watermark in mezzo alla foto non si imita, il logo va
    # nell'angolo più libero
    if at:
        _cx, _cy = (at[0] + at[2]) / 2, (at[1] + at[3]) / 2
        if 0.22 * W < _cx < 0.78 * W and 0.14 * H < _cy < 0.84 * H:
            at = None
    if at:
        cx, cy = (at[0] + at[2]) / 2, (at[1] + at[3]) / 2
        ax = int(min(max(margin // 2, cx - total_w / 2), W - total_w - margin // 2))
        ay = int(min(max(margin // 2, cy - d / 2), H - d - margin // 2))
        nuove = None
        if originale is not None:
            try:
                nuove = _scritte_nuove(img, originale)
            except Exception as e:
                log.debug("Controllo scritte nuove non riuscito: %s", e)
        import numpy as _np
        _g = _np.asarray(img.convert("L")).astype(_np.int16)

        def pulito(r):
            # 14/12 (Gabriele: "il logo non deve essere tagliato dall'immagine"): niente bordi di foto, cornici o
            # linee che passano sotto il marchio. Si guardano i salti netti di luminosità nella zona.
            z = _g[max(0, r[1]):min(H, r[3]), max(0, r[0]):min(W, r[2])]
            if z.shape[0] < 3 or z.shape[1] < 3:
                return False
            dx = _np.abs(_np.diff(z, axis=1)) > 45
            dy = _np.abs(_np.diff(z, axis=0)) > 45
            if (dy.mean(axis=1) > 0.35).any() or (dx.mean(axis=0) > 0.35).any():   # una linea attraversa la zona
                return False
            # 17/12 (Gabriele, post 306: logo in mezzo alla foto, sopra la coppia): mai sopra una foto piena di
            # dettagli (persone, vestiti, capelli); va su una zona calma, altrimenti nell'angolo più libero
            if float(z.std()) > 26 or (dx.mean() + dy.mean()) > 0.06:
                return False
            return True

        def free(yy):
            r = (ax - 8, yy - 8, ax + total_w + 8, yy + d + 8)
            if any(not (r[2] < b[0] or r[0] > b[2] or r[3] < b[1] or r[1] > b[3]) for b in (avoid or [])):
                return False
            if not pulito(r):
                return False
            if nuove is not None:
                # 27/11 (Gabriele, post 189: "il logo è sovrapposto"): OpenAI aveva alzato il titolo italiano
                # fin dove c'era il watermark e il nostro marchio finiva sopra le lettere
                z = nuove[max(0, r[1]):min(H, r[3]), max(0, r[0]):min(W, r[2])]
                if z.size and (z.mean() > 0.012 or (z.sum(axis=1) >= max(3, z.shape[1] // 40)).sum() >= max(2, d // 6)):
                    return False
            return True
        # al posto del watermark; se il testo italiano (più lungo) arriva fin lì, ci si sposta restando dalla
        # STESSA parte del testo: intestazione sopra il testo (stile tweet) → il nostro marchio resta sopra
        sopra = bool(avoid) and cy < (min(b_[1] for b_ in avoid) + max(b_[3] for b_ in avoid)) / 2
        verso = range(ay, margin // 2 - 1, -4) if sopra else range(ay, H - d - 6, 4)
        for yy in verso:
            if free(yy):
                x, y = ax, yy
                break
        else:
            trovato = False
            if sopra:
                for yy in range(ay, H - d - 6, 4):
                    if free(yy):
                        x, y = ax, yy
                        trovato = True
                        break
            if not trovato:
                # nessun punto pulito in quella colonna: si prova anche dall'altra parte, poi l'angolo libero
                for yy in (range(ay, H - d - 6, 4) if sopra else range(ay, margin // 2 - 1, -4)):
                    if free(yy):
                        x, y = ax, yy
                        trovato = True
                        break
            if not trovato:
                log.info("Marchio: nessun punto pulito vicino al watermark, uso l'angolo più libero")

    if logo:
        layer.alpha_composite(logo, (x, y))
        tx = x + d + gap
    else:
        tx = x
    bbox = draw.textbbox((0, 0), text, font=font)
    ty = y + (d - (bbox[3] - bbox[1])) // 2 - bbox[1]
    # ombra morbida per leggibilità su qualsiasi sfondo
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).text((tx + 2, ty + 2), text, font=font, fill=(0, 0, 0, 170))
    shadow = shadow.filter(ImageFilter.GaussianBlur(3))
    layer = Image.alpha_composite(shadow, layer)
    colore = str(wm.get("colore_testo", "auto"))
    if colore.lower() == "auto":   # testo bianco su sfondi scuri, nero su sfondi chiari
        zona = img.convert("L").crop((max(0, tx - 10), y, min(W, tx + text_w + 10), min(H, y + d)))
        lum = sum(zona.getdata()) / max(1, zona.width * zona.height)
        colore = "#111111" if lum > 150 else "#FFFFFF"
        if lum > 150:
            layer = Image.new("RGBA", img.size, (0, 0, 0, 0))   # niente ombra scura su sfondo chiaro
            if logo:
                layer.alpha_composite(logo, (x, y))
    ImageDraw.Draw(layer).text((tx, ty), text, font=font, fill=_hex(colore))
    return Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB")


# ---------------------------------------------------------------- slide complete

def _jpeg(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def _remove_watermark(clean: Image.Image, orig_fit: Image.Image, slide: dict):
    """Watermark della pagina di origine: lo cancella col codice se sta su sfondo uniforme nella fascia bassa
    o alta (dove di solito si trova), altrimenti lo lascia a Gemini con un'unica modifica mirata."""
    W, H = clean.size
    pos = (slide.get("watermark_originale") or "").lower()
    bands = []
    if any(k in pos for k in ("basso", "bottom", "sotto")) or not any(k in pos for k in ("alto", "top", "sopra")):
        bands.append((8, int(H * 0.86), W - 8, H - 8))
    if any(k in pos for k in ("alto", "top", "sopra")):
        bands.append((8, 8, W - 8, int(H * 0.12)))
    done = False
    for band in bands:
        bg = textslide.local_background(clean, band)
        if bg is not None:
            clean, _, _ = textslide.erase_local(clean, band, bg)
            done = True
    if done:
        return clean
    wb = textslide.wm_box(slide, W, H)
    if wb:
        # fascia non uniforme (es. una foto che scende fin quasi in fondo) ma attorno alla firma lo sfondo è
        # pulito: si cancella con precisione solo lì (20/11, post 70: l'inpaint lasciava un'ombra)
        bg = textslide.local_background(clean, wb)
        if bg is not None:
            clean, _, _ = textslide.erase_local(clean, wb, bg)
            if not textslide.other_marks(slide, W, H):
                return clean
            wb = None                                  # già cancellata: restano solo gli altri marchi
    marks = ([wb] if wb else []) + textslide.other_marks(slide, W, H)
    if marks:
        try:
            return textslide.inpaint_boxes(clean, marks)
        except Exception as e:
            log.warning("Watermark non ricostruito col codice: %s", e)
    try:
        edited = _gemini_edit(clean, _prompt({**slide, "testo": ""}, "gemini"))
        if edited is not None:
            return _composite(clean, edited, _wm_bands(slide, W, H) or [(0, int(H * 0.84), W, H)], pad=0.0)
    except Exception as e:
        log.warning("Rimozione watermark con Gemini fallita: %s", e)
    return clean


def _firma_in_basso(img: Image.Image, blocchi: list) -> tuple | None:
    """Riquadro di una firma piccola isolata in basso (es. '-@astoicsmind-') su sfondo uniforme, fuori dai blocchi
    di testo. None se non c'è o se la zona non è abbastanza pulita per esserne sicuri."""
    import numpy as np
    g = np.asarray(img.convert("L")).astype(np.int16)
    H, W = g.shape
    y0, y1, x0, x1 = int(H * 0.86), int(H * 0.985), int(W * 0.02), W - int(W * 0.02)
    band = g[y0:y1, x0:x1]
    bg = float(np.median(band[-max(3, band.shape[0] // 4):]))     # colore di fondo: le righe più in basso
    ink = np.abs(band - bg) > 40
    rows = textslide._runs(ink.sum(axis=1) >= 2, min_gap=max(2, int(H * 0.006)))
    if not rows:
        return None
    if len(rows) > 1:
        # sopra c'è altro (il fondo di una foto): si guarda solo sotto, se c'è uno stacco pulito
        top = rows[-2][1] + 1
        if rows[-1][0] - top < H * 0.015:
            return None
        y0, band, ink = y0 + top, band[top:], ink[top:]
        rows = [(rows[-1][0] - top, rows[-1][1] - top)]
    if ink.mean() > 0.08 or float(band[~ink].std()) > 12:
        return None                                    # zona non uniforme (foto, disegno): meglio non toccare
    ry0, ry1 = rows[0]
    if ry0 < H * 0.01 or not (H * 0.006 <= ry1 - ry0 + 1 <= H * 0.04):
        return None                                    # tocca la zona sopra (continua un'immagine) o troppo grande
    cols = np.where(ink[ry0:ry1 + 1].any(axis=0))[0]
    cx0, cx1 = int(cols.min()), int(cols.max())
    if not (W * 0.03 <= cx1 - cx0 + 1 <= W * 0.5):
        return None
    box = (x0 + cx0, y0 + ry0, x0 + cx1 + 1, y0 + ry1 + 1)
    for b in blocchi or []:
        try:
            bb = textslide.block_box(b, W, H)
        except (KeyError, TypeError):
            continue
        if not (box[2] < bb[0] or box[0] > bb[2] or box[3] < bb[1] or box[1] > bb[3]):
            return None                                # è testo del post, non una firma
    return box


def trova_firme(slides: list[dict], originals: list[bytes]) -> int:
    """Rete di sicurezza (Gabriele 20/11, post 70: '-@astoicsmind-' in basso non era stato segnalato da Claude,
    quindi restava e il nostro logo non veniva messo). Se nessuna slide ha un watermark segnalato e il post non è
    nostro, cerca col codice una firma piccola nella stessa posizione in basso su più slide. Restituisce quante."""
    if any((s.get("watermark_originale") or "").strip() for s in slides) or any(s.get("_nostra") for s in slides):
        return 0
    cand = [i for i, s in enumerate(slides[:len(originals)])
            if not s.get("e_cta") and not s.get("_cta_riscritta") and "(slide CTA " not in (s.get("testo") or "")]
    trovate = {}
    for i in cand:
        try:
            im = Image.open(io.BytesIO(originals[i])).convert("RGB")
            box = _firma_in_basso(im, slides[i].get("blocchi"))
        except Exception as e:
            log.debug("Ricerca firma slide %s non riuscita: %s", i + 1, e)
            continue
        if box:
            W, H = im.size
            trovate[i] = ((box[0] + box[2]) / 2 / W, (box[1] + box[3]) / 2 / H, box, W, H)
    if not trovate or (len(cand) >= 2 and len(trovate) < 2):
        return 0
    if len(trovate) >= 2:
        mx = sorted(v[0] for v in trovate.values())[len(trovate) // 2]
        my = sorted(v[1] for v in trovate.values())[len(trovate) // 2]
        trovate = {i: v for i, v in trovate.items() if abs(v[0] - mx) <= 0.04 and abs(v[1] - my) <= 0.03}
        if len(trovate) < 2:
            return 0                                   # non è la stessa firma ripetuta: non si tocca niente
    for i, (cx, _cy, box, W, H) in trovate.items():
        lato = "a sinistra" if cx < 0.35 else "a destra" if cx > 0.65 else "al centro"
        px, py = W * 0.006, H * 0.006
        slides[i]["watermark_originale"] = f"firma della pagina di origine in basso {lato}"
        slides[i]["watermark_riquadro"] = {
            "x": int(max(0, box[0] - px) / W * 1000), "y": int(max(0, box[1] - py) / H * 1000),
            "w": int(min(W - box[0], box[2] - box[0] + 2 * px) / W * 1000) + 1,
            "h": int(min(H - box[1], box[3] - box[1] + 2 * py) / H * 1000) + 1}
    log.info("Firma della pagina di origine trovata col codice sulle slide %s", [i + 1 for i in trovate])
    return len(trovate)


def needs_logo(slide: dict, brand: dict) -> bool:
    """Il nostro logo va solo sulla prima slide (deciso per tutto il post in render_all)."""
    return bool(slide.get("_metti_logo"))


def _avoid_boxes(slide: dict, W: int, H: int) -> list[tuple[int, int, int, int]]:
    """Zone con testo, dove il logo non deve andare."""
    from . import textslide as ts
    righe = (slide.get("_canva") or {}).get("righe", [])
    # se il testo italiano è già scritto si usano le sue righe vere (le caselle stimate di Claude sono larghe
    # e possono coprire anche l'intestazione dell'altra pagina, spingendo il nostro marchio lontano)
    boxes = [] if righe else [ts.block_box(b, W, H) for b in (slide.get("blocchi") or []) if (b.get("testo") or "").strip()]
    for r in righe:
        size = r.get("size", 30)
        boxes.append((int(r["x"]), int(r["y"]), int(r["x"] + size * 0.62 * len(r.get("testo", ""))),
                      int(r["y"] + size * 1.12)))
    return boxes


REBUILD_PROMPT = (
    "Recreate this exact image as a clean version WITHOUT ANY TEXT. Keep everything else identical: same "
    "characters, faces, poses, clothes, objects, background, composition, framing, colors, drawing style and line "
    "quality. Remove every letter, word, caption, number, watermark, handle and logo. Keep empty speech bubbles "
    "and their tails if there are any, but with no text inside. Where text was written directly on the background "
    "(wall, sky), continue the background naturally. Output a single image with the same aspect ratio."
)


def _rebuild_drawing(original, orig_fit, size, slide, blocks0, brand, testo, original_jpeg):
    """Slide disegnata: Gemini la ricostruisce da zero senza scritte, il codice scrive l'italiano nelle caselle
    del testo originale. Restituisce (img, True, "") oppure None se non riesce (si passa al metodo normale)."""
    boxes = textslide.ink_boxes(orig_fit, blocks0)
    for attempt in range(2):
        try:
            gen = _gemini_edit(original, REBUILD_PROMPT)
        except Exception as e:
            log.warning("Ricostruzione disegno: Gemini non ha risposto (%s)", e)
            slide["_motivo_codice"] = f"ricostruzione: Gemini non ha risposto ({str(e)[:100]})"
            return None
        if gen is None:
            continue
        clean = _fit(gen, size)
        placements: list = []
        img = textslide.render_blocks(clean, orig_fit, blocks0, placements, boxes=boxes)
        ok, problems = (True, "")
        if config.SLIDE_CHECK:
            ok, problems = writer.check_slide(_jpeg(img), testo, slide.get("watermark_originale", ""), original_jpeg)
        if ok:
            slide["_canva"] = {"tipo": "testo", "righe": placements}
            slide["_via"] = "disegno-ricostruito"
            slide["_sfondo"] = clean
            if needs_logo(slide, brand):
                slide["_sfondo"] = add_brand_mark(clean, brand, _avoid_boxes(slide, *clean.size), textslide.wm_box(slide, *clean.size), slide.get('_wm_alto'))
                img = add_brand_mark(img, brand, _avoid_boxes(slide, *img.size), textslide.wm_box(slide, *img.size), slide.get('_wm_alto'))
            return img, True, ""
        slide["_motivo_codice"] = f"ricostruzione: {problems}"
        log.info("Slide %s ricostruita ma scartata: %s", slide.get("numero"), problems)
    return None


def _fix_block_scale(slide: dict, W: int, H: int) -> None:
    """Claude a volte misura l'altezza in pixel di una slide 1000×1250 invece che in millesimi (0-1000):
    i blocchi finiscono oltre il fondo e le prime righe del testo originale restano non cancellate.
    Se un blocco sfora chiaramente e riportando tutto in scala ogni blocco rientra, si corregge."""
    blocks = [b for b in (slide.get("blocchi") or []) if isinstance(b, dict) and "y" in b and "h" in b]
    if not blocks or H <= W * 1.05:
        return
    try:
        if max(float(b["y"]) + float(b["h"]) for b in blocks) <= 1015:
            return
        k = W / H
        if max(float(b["y"]) + float(b["h"]) for b in blocks) * k > 1005:
            return
        for b in blocks:
            b["y"], b["h"] = int(round(float(b["y"]) * k)), int(round(float(b["h"]) * k))
        log.info("Slide %s: altezze dei blocchi riportate in millesimi (erano misurate su %d)",
                 slide.get("numero"), round(1000 / k))
    except (TypeError, ValueError):
        return


def _stringi_blocchi_interi(img: Image.Image, blocks: list[dict]) -> None:
    """Post 331 (23/12): Claude a volte dà un unico blocco grande quanto TUTTA la slide (0,0,1000,1000). Su una
    foto il codice cancellava l'intera immagine e la slide usciva come un fondo marrone pieno di testo.
    Un blocco così si restringe al testo vero, cercando le lettere del suo colore nella slide."""
    W, H = img.size
    for b in blocks:
        try:
            if float(b.get("w") or 0) < 900 or float(b.get("h") or 0) < 900:
                continue
            cerca = dict(b, colore=b.get("_colore_orig") or b.get("colore"))   # il colore dell'originale
            (x0, y0, x1, y1), _p, _l = textslide.ink_boxes(img, [cerca])[0]
        except Exception as e:
            log.warning("Blocco a tutta slide non ristretto: %s", e)
            continue
        if (x1 - x0) * (y1 - y0) > 0.6 * W * H or (y1 - y0) < 0.04 * H:
            continue
        px, py = int(W * 0.01), int(H * 0.01)
        x0, y0, x1, y1 = max(0, x0 - px), max(0, y0 - py), min(W, x1 + px), min(H, y1 + py)
        b.update(x=round(x0 / W * 1000), y=round(y0 / H * 1000),
                 w=round((x1 - x0) / W * 1000), h=round((y1 - y0) / H * 1000))
        log.info("Blocco a tutta slide ristretto al testo: %s", {k: b[k] for k in ("x", "y", "w", "h")})


def colori_brand(brand: dict) -> dict | None:
    """Colori del brand da usare al posto di quelli della pagina di origine (Gabriele 14/12), se attivi."""
    cb = (brand or {}).get("colori_brand") or {}
    if not cb.get("attivo"):
        return None
    rgb = lambda h: tuple(int(str(h).lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    return {"sfondo": rgb(cb.get("sfondo", "#0E0B09")), "testo": rgb(cb.get("testo", "#F4EAD2")),
            "accento": rgb(cb.get("accento", "#DE0014")), "hex_testo": cb.get("testo", "#F4EAD2"),
            "hex_accento": cb.get("accento", "#DE0014")}


def _blocchi_brand(blocks: list[dict], cb: dict, fondo_pieno: bool) -> None:
    """Scritte nei colori del brand. Su fondo pieno (diventato nero) tutto crema + evidenziato rosso; sulle
    illustrazioni solo le scritte chiare diventano crema (quelle scure restano scure, per leggersi) e l'evidenziato
    diventa rosso."""
    lum = lambda c: 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]
    for b in blocks:
        b.setdefault("_colore_orig", b.get("colore"))   # serve alla pulizia per riconoscere il testo originale
        h = str(b.get("colore") or "").lstrip("#")
        c = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) if len(h) == 6 else (255, 255, 255)
        if fondo_pieno or lum(c) > 150:
            b["colore"] = cb["hex_testo"]
        if b.get("colore_evidenziato") or "[[" in (b.get("testo") or ""):
            b["colore_evidenziato"] = cb["hex_accento"]


def correggi_italiano(slide: dict, problemi: str) -> bool:
    """Post 339 (25/12): il controllo trova un errore nel testo italiano ('all’uomini -> all’uomo') ma il testo
    della slide restava quello: ogni tentativo veniva bocciato, la foto finiva da OpenAI (che la rifiutava) e la
    fascia scura saliva fino a coprire il viso. Qui le correzioni indicate dal controllo si applicano al testo
    della slide e dei blocchi. Restituisce True se è cambiato qualcosa."""
    import re
    m = re.search(r"Italiano da correggere:\s*(.+)$", problemi or "", re.S)
    if not m:
        return False
    cambiato = False
    for voce in m.group(1).split(";"):
        if "->" not in voce:
            continue
        sbagliato, giusto = (x.strip().strip("'\"“”«»").strip() for x in voce.split("->", 1))
        giusto = re.split(r"\s+[(\[]", giusto)[0].strip().strip("'\"“”«»").strip()   # via le spiegazioni tra parentesi
        if len(sbagliato) < 2 or not giusto or sbagliato.lower() == giusto.lower() or len(sbagliato) > 80:
            continue
        pat = re.compile(r"(?<!\w)" + "".join("['’]" if c in "'’" else re.escape(c) for c in sbagliato)
                         + r"(?!\w)", re.I)

        def _sost(mm, giusto=giusto):
            t = mm.group(0)
            g = giusto.upper() if t.isupper() else (giusto.lower() if t.islower() and giusto.isupper() else giusto)
            ap = next((c for c in t if c in "'’"), None)     # stesso apostrofo del testo della slide
            return "".join(ap if (ap and c in "'’") else c for c in g)

        for d in [slide] + [b for b in (slide.get("blocchi") or []) if isinstance(b, dict)]:
            t = d.get("testo") or ""
            n = pat.sub(_sost, t)
            if n != t:
                d["testo"], cambiato = n, True
    if cambiato:
        log.info("Slide %s: testo corretto dopo il controllo: %s", slide.get("numero"), m.group(1)[:200])
    return cambiato


def render_slide(original_bytes: bytes, slide: dict, brand: dict, mode: str) -> tuple[Image.Image, bool, str]:
    """Restituisce (slide, ok, problemi). ok=False se dopo tutti i tentativi la slide non è corretta:
    in quel caso NON va consegnata come pronta."""
    img, ok, problemi = _render_slide(original_bytes, slide, brand, mode)
    if not ok and correggi_italiano(slide, problemi):
        # testo corretto: si rifà la slide una volta sola (di solito basta il codice, senza OpenAI)
        slide.pop("_motivo_codice", None)
        img2, ok2, problemi2 = _render_slide(original_bytes, slide, brand, mode)
        if ok2:
            return img2, ok2, problemi2
        return img2, False, problemi2
    if not ok and slide.get("_via") == "openai-testo" and "Italiano da correggere" in (problemi or ""):
        # Post 343 (26/12, "perché non è riuscita?"): il testo della slide era giusto ("opzioni") ma il modello
        # delle immagini l'ha scritto sbagliato ("opcioni", dallo spagnolo). Si rifà una volta sola, dicendo
        # al modello quale parola ha sbagliato.
        slide.pop("_motivo_codice", None)
        slide["_feedback0"], slide["_tentativi_max"] = problemi, 1
        img2, ok2, problemi2 = _render_slide(original_bytes, slide, brand, mode)
        slide.pop("_feedback0", None)
        slide.pop("_tentativi_max", None)
        if ok2:
            return img2, ok2, problemi2
    return img, ok, problemi


def _render_slide(original_bytes: bytes, slide: dict, brand: dict, mode: str) -> tuple[Image.Image, bool, str]:
    original = Image.open(io.BytesIO(original_bytes)).convert("RGB")
    size = output_size(original)
    misura_watermark(original, slide)
    _fix_block_scale(slide, *original.size)
    rif_scheletro = _scheletro_al_posto_uomo(slide, brand)
    slide["_scheletro"] = rif_scheletro is not None
    if rif_scheletro is not None:
        slide["_scambio_prompt"] = scambio_prompt(brand, slide.get("_avatar_chi") or "")
    if (rif_scheletro is None and not slide.get("da_modificare", True) and not slide.get("_sezione")
            and not (slide.get("watermark_originale") or "").strip()):
        # già in italiano e senza marchi di altre pagine: si consegna l'originale, nessun ritocco
        slide["_via"] = "originale"
        if needs_logo(slide, brand):
            return add_brand_mark(original, brand, _avoid_boxes(slide, *original.size), textslide.wm_box(slide, *original.size), slide.get('_wm_alto')), True, ""
        return original, True, ""
    if slide.get("_sezione") == "tweet":
        try:
            from . import sezioni
            img, fondo, righe = sezioni.disegna_tweet(slide, size, brand)
            slide["_canva"] = {"tipo": "testo", "righe": righe}
            slide["_sfondo"] = fondo
            slide["_via"] = "sezione-tweet"
            return img, True, ""
        except Exception:
            log.exception("Sezione tweet non riuscita sulla slide %s: uso il percorso di prima", slide.get("numero"))
    if slide.get("_sezione") == "testo" and rif_scheletro is None:
        # 02/01: sezione 1, solo testo: stile fisso della pagina, disegnata da zero (niente pixel dell'originale)
        try:
            from . import sezioni
            disegna = sezioni.disegna_elenco if slide.get("_elenco") else sezioni.disegna_testo
            img, fondo, righe = disegna(slide, size, brand)
            slide["_canva"] = {"tipo": "testo", "righe": righe}
            slide["_via"] = "sezione-elenco" if slide.get("_elenco") else "sezione-testo"
            if needs_logo(slide, brand):
                W_, H_ = img.size
                img = add_brand_mark(img, brand, _avoid_boxes(slide, W_, H_), textslide.wm_box(slide, W_, H_),
                                     slide.get('_wm_alto'))
                fondo = add_brand_mark(fondo, brand, _avoid_boxes(slide, W_, H_), textslide.wm_box(slide, W_, H_),
                                       slide.get('_wm_alto'))
            slide["_sfondo"] = fondo
            return img, True, ""
        except Exception:
            log.exception("Sezione testo non riuscita sulla slide %s: uso il percorso di prima", slide.get("numero"))
    if slide.get("_sezione") == "foto" and rif_scheletro is None:
        # 02/01 sera (Gabriele: "cos'è che ti ferma dal farli tutti perfetti?"): le slide con foto passano SOLO da
        # qui, mai dai vecchi percorsi che copiavano l'impaginazione dell'originale
        try:
            return _render_foto(original, slide, brand, size)
        except Exception:
            log.exception("Format foto non riuscito sulla slide %s", slide.get("numero"))
    # '{1.}' (graffa singola di Claude): niente graffe stampate. Non si passa al percorso a blocchi (testo più
    # piccolo): il testo resta come le altre slide del post (26/11, post 179)
    testo = textslide.graffe_doppie(slide.get("testo") or "").replace("{{", "").replace("}}", "").strip()
    # serve il percorso a blocchi solo per titoli con font stretti o parole evidenziate davvero ([[ ]])
    special = any(b.get("carattere") in ("titolo", "stretto", "fumetto") or "[[" in (b.get("testo") or "") or "{{" in (b.get("testo") or "")
                  for b in (slide.get("blocchi") or []))
    def _marchi(im):
        W_, H_ = im.size
        wb_ = textslide.wm_box(slide, W_, H_)
        return ([wb_] if wb_ else []) + textslide.other_marks(slide, W_, H_)
    if config.SLIDE_TEXT_MODE != "gemini-sempre" and not special and rif_scheletro is None:
        lay = textslide.analyze(original, slide.get("testo_originale", ""),
                                has_mark=bool((slide.get("watermark_originale") or "").strip()),
                                escludi=_marchi(original))
        if lay and _marchi(original):
            # il riquadro del marchio dell'altra pagina (stile tweet) a volte sconfina sulla prima riga di testo:
            # la riga tagliata fa misurare un corpo minuscolo (post 196 del 28/11: scritta a 22 px invece di 52).
            # Si misura anche senza i riquadri: se il corpo viene molto più grande, vale quello
            lay_libero = textslide.analyze(original, slide.get("testo_originale", ""),
                                           has_mark=bool((slide.get("watermark_originale") or "").strip()))
            if lay_libero and lay.size < 0.75 * lay_libero.size:
                log.info("Slide %s: corpo %s tagliato dal riquadro del marchio, uso %s", slide.get("numero"),
                         lay.size, lay_libero.size)
                lay.size, lay.line_ratio = lay_libero.size, lay_libero.line_ratio
                lay.width = max(lay.width, lay_libero.width)
                lay.centered_v = lay.centered_v or lay_libero.centered_v
        if lay:
            # mai scritte illeggibili su Instagram: almeno ~36 px su 1080 (Gabriele 28/11, "scritta troppo piccola")
            minimo = int(original.width * textslide.MIN_CORPO)
            if lay.size < minimo:
                log.info("Slide %s: corpo %s sotto il minimo leggibile, porto a %s", slide.get("numero"), lay.size, minimo)
                lay.size = minimo
        if lay and slide.get("_peso_post"):
            lay.weight = slide["_peso_post"]          # stesso font e spessore in tutte le slide del post
        st_post = slide.get("_stile_post") or {}
        if lay and st_post:
            if st_post.get("colore"):
                lay.color = tuple(st_post["colore"])
                lay.para_colors = None
            if lay.head_color or lay.head_weight:     # il titoletto: stesso colore e spessore in tutto il post
                if st_post.get("titolo_colore"):
                    lay.head_color = tuple(st_post["titolo_colore"])
                if st_post.get("titolo_peso"):
                    lay.head_weight = st_post["titolo_peso"]
        if lay and slide.get("_size_post") and lay.size < 0.8 * slide["_size_post"]:
            log.info("Slide %s: corpo misurato %s, molto sotto quello del post (%s): uso quello del post",
                     slide.get("numero"), lay.size, slide["_size_post"])
            W_o = original.width
            lay.size = int(slide["_size_post"])
            lay.width = min(max(lay.width, int(slide.get("_width_post") or 0)),
                            W_o - max(lay.left, int(W_o * textslide.SAFE_X)) - int(W_o * textslide.SAFE_X))
        fp = slide.get("_fondo_post")
        if lay and fp:
            lay.bg, lay.color = tuple(fp["fondo"]), tuple(fp["testo"])
            lay.head_color = tuple(fp["accento"]) if lay.head_color else None
            lay.para_colors = None
            slide["_colori_brand"] = True
        cb = colori_brand(brand)
        if lay and not fp and cb and textslide._is_flat(original, lay) and not slide.get("_niente_colori_brand"):
            # fondo pieno della pagina di origine -> nero del brand, testo crema, titoletto rosso
            lay.bg, lay.color = cb["sfondo"], cb["testo"]
            lay.head_color = cb["accento"] if lay.head_color else None
            lay.para_colors = None
            slide["_colori_brand"] = True
        if lay:
            placements: list = []
            # emoji dell'originale (❌ ✅ a inizio riga...) che la traduzione ha perso: si rimettono (19/11, post 148)
            testo_e = textslide.rimetti_emoji(slide.get("testo_originale", ""), testo)
            base = Image.new("RGB", original.size, lay.bg) if slide.get("_colori_brand") else original
            img = textslide.render(base, lay, testo_e, placements)
            slide["_canva"] = {"tipo": "testo", "righe": placements}
            slide["_via"] = "testo-su-sfondo-uniforme"
            slide["_sfondo"] = textslide.background(base, lay)
            img = add_brand_mark(img, brand, _avoid_boxes(slide, *img.size), textslide.wm_box(slide, *img.size), slide.get('_wm_alto')) if needs_logo(slide, brand) else img
            if slide.get("_sfondo") is not None and needs_logo(slide, brand):
                slide["_sfondo"] = add_brand_mark(slide["_sfondo"], brand, _avoid_boxes(slide, *slide["_sfondo"].size), textslide.wm_box(slide, *slide["_sfondo"].size), slide.get('_wm_alto'))
            return img, True, ""
    original_jpeg = _jpeg(original)
    orig_fit = _fit(original, size)
    blocks0 = [b for b in (slide.get("blocchi") or []) if (b.get("testo") or "").strip()]
    pulita_codice = None       # foto ripulita dal codice: riserva nitida se poi OpenAI rifiuta la slide
    peso_post = slide.get("_peso_post") or ""
    fam = peso_post.partition("_")[2]
    if peso_post:
        # il post usa un font riconosciuto (compatto, Montserrat, Poppins): stesso font per copertina e titoli
        for b in blocks0:
            # 31/12: vale il font del post anche se la slide ne aveva riconosciuto un altro (un font per post)
            if (b.get("carattere") or "normale") == "normale":
                b["peso"] = (b.get("peso") or "bold").partition("_")[0] + ("_" + fam if fam else "")
    st_post = slide.get("_stile_post") or {}
    fp = slide.get("_fondo_post")
    if fp:
        # 02/01: testo normale in un colore, titoli/maiuscolo/parole evidenziate nell'altro, su tutte le slide
        def _hx(c):
            return "#%02X%02X%02X" % tuple(int(x) for x in c)
        for b in blocks0:
            t = (b.get("testo") or "").replace("[[", "").replace("]]", "")
            lettere = [ch for ch in t if ch.isalpha()]
            evid = (b.get("carattere") in ("titolo", "stretto")
                    or (lettere and sum(ch.isupper() for ch in lettere) / len(lettere) > 0.8))
            b["colore"] = _hx(fp["accento"] if evid else fp["testo"])
    elif st_post.get("colore") and slide.get("sfondo") == "tinta_unita":
        # ogni blocco prende il colore del post più vicino al suo: testo o titoletto (es. bianco / rosso)
        def _hex(c):
            return "#%02X%02X%02X" % tuple(int(x) for x in c)
        def _rgb(h):
            h = (h or "").lstrip("#")
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) if len(h) == 6 else None
        candidati = [tuple(st_post["colore"])] + ([tuple(st_post["titolo_colore"])] if st_post.get("titolo_colore") else [])
        for b in blocks0:
            c = _rgb(b.get("colore"))
            if c:
                vicino = min(candidati, key=lambda k: sum((a - bb) ** 2 for a, bb in zip(c, k)))
                b["colore"] = _hex(vicino)
    if rif_scheletro is None and mode == "codice" and blocks0 and slide.get("sfondo") == "disegno" and config.RICOSTRUISCI_DISEGNI == "gemini":
        rebuilt = _rebuild_drawing(original, orig_fit, size, slide, blocks0, brand, testo, original_jpeg)
        if rebuilt is not None:
            return rebuilt
    # FUMETTI: con OpenAI attivo li rifà direttamente OpenAI (testo che riempie la nuvoletta, contorni intatti);
    # col codice le nuvolette vengono ancora imperfette. Senza OpenAI resta il codice.
    # Fumetti, disegni e dipinti: il disegno originale resta com'è e il codice cambia solo i testi (gratis).
    # OpenAI ridisegna la slide solo se il controllo la boccia (scelta di Gabriele, 1/11, per risparmiare).
    # FUMETTI_OPENAI=subito su Render riporta i fumetti direttamente a OpenAI come prima.
    # (3/11, Gabriele: col codice i disegni del Pensatore venivano peggio) FUMETTI_OPENAI=subito: disegni e fumetti
    # li rifà subito OpenAI; "se-serve" = prima il codice, OpenAI solo se il controllo boccia la slide.
    fumetto_ai = (config.FUMETTI_OPENAI == "subito" and mode == "codice" and _openai_scrive(slide)
                  and (slide.get("sfondo") == "disegno" or any(b.get("carattere") == "fumetto" for b in blocks0)))
    fumetto_ai = fumetto_ai or rif_scheletro is not None      # lo scheletro lo disegna solo OpenAI
    if fumetto_ai:
        slide["_motivo_codice"] = ""
    if mode == "codice" and blocks0 and not fumetto_ai:
        uni = textslide.analyze(orig_fit, slide.get("testo_originale", ""),
                                has_mark=bool((slide.get("watermark_originale") or "").strip()),
                                escludi=_marchi(orig_fit))
        if uni:
            # slide tutta su colore pieno: si cancella TUTTO ciò che non è sfondo (nessun residuo, anche
            # se un blocco è stato misurato male) e si riscrivono i blocchi nelle loro caselle
            clean = textslide.background(orig_fit, uni)
            placements: list = []
            Wf, Hf = orig_fit.size
            marchi = ([textslide.wm_box(slide, Wf, Hf)] if textslide.wm_box(slide, Wf, Hf) else []) \
                + textslide.other_marks(slide, Wf, Hf)
            caselle = textslide.boxes_on_plain(orig_fit, uni, blocks0, escludi=marchi)
            # colore misurato sull'originale (non stimato) e stesso font riconosciuto per i blocchi di testo normale
            textslide.colori_veri(orig_fit, uni, blocks0, caselle)
            for b_ in blocks0:
                if (b_.get("carattere") or "normale") == "normale" and uni.weight in textslide.FONTS:
                    b_["peso"] = uni.weight
            cb = colori_brand(brand)
            if cb and textslide._is_flat(orig_fit, uni):
                clean = Image.new("RGB", clean.size, cb["sfondo"])
                _blocchi_brand(blocks0, cb, True)
                slide["_colori_brand"] = True
            img = textslide.render_blocks(clean, orig_fit, blocks0, placements, boxes=caselle)
            ok, problems = (True, "")
            if config.SLIDE_CHECK:
                ok, problems = writer.check_slide(_jpeg(img), testo, slide.get("watermark_originale", ""),
                                                  original_jpeg)
            if ok:
                slide["_canva"] = {"tipo": "testo", "righe": placements}
                slide["_via"] = "blocchi-sfondo-pieno"
                slide["_sfondo"] = (add_brand_mark(clean, brand, _avoid_boxes(slide, *clean.size), textslide.wm_box(slide, *clean.size), slide.get('_wm_alto'))
                                    if needs_logo(slide, brand) else clean)
                img = add_brand_mark(img, brand, _avoid_boxes(slide, *img.size), textslide.wm_box(slide, *img.size), slide.get('_wm_alto')) if needs_logo(slide, brand) else img
                return img, True, ""
            slide["_motivo_codice"] = problems
        if colori_brand(brand) and not slide.get("_colori_brand"):
            _blocchi_brand(blocks0, colori_brand(brand), False)
        _stringi_blocchi_interi(orig_fit, blocks0)
        local = textslide.try_local_clean(orig_fit, blocks0)
        if local:
            # il testo sta su fasce/zone di colore uniforme: cancellazione precisa col codice, niente Gemini
            clean, boxes = local
            if (slide.get("watermark_originale") or "").strip():
                clean = _remove_watermark(clean, orig_fit, slide) or clean
            placements: list = []
            img = textslide.render_blocks(clean, orig_fit, blocks0, placements, boxes=boxes)
            slide["_canva"] = {"tipo": "testo", "righe": placements}
            slide["_via"] = "blocchi-pulizia-codice"
            slide["_sfondo"] = add_brand_mark(clean, brand, _avoid_boxes(slide, *clean.size), textslide.wm_box(slide, *clean.size), slide.get('_wm_alto')) if needs_logo(slide, brand) else clean
            ok, problems = (True, "")
            if config.SLIDE_CHECK:
                ok, problems = writer.check_slide(_jpeg(img), testo, slide.get("watermark_originale", ""),
                                                  original_jpeg)
            if ok:
                img = add_brand_mark(img, brand, _avoid_boxes(slide, *img.size), textslide.wm_box(slide, *img.size), slide.get('_wm_alto')) if needs_logo(slide, brand) else img
                return img, True, ""
            log.info("Slide %s pulita col codice ma scartata al controllo: %s", slide.get("numero"), problems)
            slide["_motivo_codice"] = problems
            slide.pop("_canva", None)
            slide.pop("_sfondo", None)
        # testo su foto o sfumature: le lettere si cancellano col codice ricostruendo lo sfondo attorno
        # (l'immagine resta quella originale, niente Gemini: niente rifiuti e nessuna perdita di qualità)
        try:
            W_, H_ = orig_fit.size
            areas = [textslide.block_box(b, W_, H_) for b in blocks0]
            cols = [[c for c in (textslide._hex(b.get("colore")),
                                 textslide._hex(b.get("colore_evidenziato")) if b.get("colore_evidenziato") else None) if c]
                    for b in blocks0]
            wb = textslide.wm_box(slide, W_, H_)
            testo_box = list(areas)
            marchi = ([textslide.allarga_marchio(orig_fit, wb, testo_box)] if wb else []) \
                + [textslide.allarga_marchio(orig_fit, m, testo_box) for m in textslide.other_marks(slide, W_, H_)]
            # se la prima o l'ultima riga è misurata troppo stretta, il riquadro scende/sale sulle lettere rimaste
            areas = [textslide.estendi_su_testo(orig_fit, ar, c) for ar, c in zip(areas, cols)]
            clean = textslide.inpaint_boxes(orig_fit, areas, colors=cols)
            if marchi:
                # marchi dell'altra pagina (avatar, @handle, filetti): ricostruzione liscia, senza riportare la
                # "grana" presa dalle zone vicine (7/11: rimetteva l'ombra di @themasculinecreed)
                clean = textslide.inpaint_boxes(clean, marchi, texture=False)
            # caselle misurate PRIMA della sfumatura (dopo, tutta la fascia risulterebbe "cambiata")
            pre = []
            for b_ in blocks0:
                bx, _c = textslide.refine_box(orig_fit, clean, textslide.block_box(b_, W_, H_))
                pt, lh_ = textslide._metrics_from_diff(orig_fit, clean, bx)
                pre.append((bx, pt, lh_))
            clean = textslide.dark_fade(clean, orig_fit, [p_[0] for p_ in pre])
            pulita_codice = clean
            placements = []
            img = textslide.render_blocks(clean, orig_fit, blocks0, placements, boxes=pre)
            ok, problems = (True, "")
            if config.SLIDE_CHECK:
                ok, problems = writer.check_slide(_jpeg(img), testo, slide.get("watermark_originale", ""),
                                                  original_jpeg)
            if ok:
                slide["_canva"] = {"tipo": "testo", "righe": placements}
                slide["_via"] = "blocchi-ricostruzione-codice"
                slide["_sfondo"] = (add_brand_mark(clean, brand, _avoid_boxes(slide, *clean.size), textslide.wm_box(slide, *clean.size), slide.get('_wm_alto'))
                                    if needs_logo(slide, brand) else clean)
                img = add_brand_mark(img, brand, _avoid_boxes(slide, *img.size), textslide.wm_box(slide, *img.size), slide.get('_wm_alto')) if needs_logo(slide, brand) else img
                return img, True, ""
            log.info("Slide %s ricostruita col codice ma scartata al controllo: %s", slide.get("numero"), problems)
            slide.setdefault("_motivo_codice", problems)
        except Exception as e:
            log.warning("Ricostruzione col codice non riuscita: %s", e)
    feedback, problems = slide.get("_feedback0") or "", ""
    best: Image.Image | None = None
    slide["_via"] = (f"{_motore().lower()}-pulizia+blocchi" if (mode == "codice" and blocks0)
                    else f"{_motore().lower()}-{mode}")
    rifiutata = False
    for attempt in range(slide.get("_tentativi_max") or max(1, config.SLIDE_ATTEMPTS)):
        slide["_tentativi"] = attempt + 1
        try:
            has_blocks = any((b.get("testo") or "").strip() for b in (slide.get("blocchi") or []))
            # con OpenAI il testo italiano lo scrive direttamente il modello (è molto bravo con il testo);
            # con Gemini, che sbaglia le lettere, Gemini pulisce e il testo lo scrive il codice
            gmode = ("openai-testo" if ((_openai_scrive(slide) or rif_scheletro is not None) and mode in ("codice", "gemini"))
                     else "overlay" if (mode == "codice" and has_blocks) else ("gemini" if mode == "codice" else mode))
            if slide.get("_sezione") == "foto" and rif_scheletro is None and has_blocks:
                gmode = "overlay"            # 02/01: l'AI pulisce soltanto, il testo lo scrive il codice
            if slide.get("_rifai_foto") and not slide.get("_rifatta"):
                # 02/01 (Gabriele: "non facciamo prima a generare direttamente un'immagine con OpenAI se dà
                # problemi? Così è completamente nostra"): la pulizia non è passata -> foto nuova, simile
                slide["_rifatta"] = True
                edited = rifai_foto_sicura(original_jpeg, size)
                if edited is None:
                    raise RuntimeError("foto nuova non generata")
                gmode = "overlay"
                log.info("Slide %s: pulizia non riuscita, foto rifatta nuova", slide.get("numero"))
            else:
                edited = _gemini_edit(original, _prompt(slide, gmode, feedback),
                                      [rif_scheletro] if (rif_scheletro is not None and gmode == "openai-testo") else None)
        except Exception as e:  # rete, quota, filtri di sicurezza
            log.warning("Gemini tentativo %s fallito: %s", attempt + 1, e)
            problems = f"{_motore()} non ha risposto ({str(e)[:140]})"
            if "safety" in str(e).lower() or "moderation" in str(e).lower():
                # rifiuto per contenuto (es. foto sensuale): riprovare la stessa immagine non serve
                problems = f"{_motore()} rifiuta questa immagine per i suoi filtri sui contenuti"
                # 02/01: prima della fascia scura si prova Gemini, che di solito accetta le foto solo sensuali.
                # Gemini pulisce soltanto (testo e marchi via); il testo italiano lo scrive il codice.
                edited = None
                # Gabriele 02/01: Gemini non lo usiamo (la chiave c'è ma resta ferma): solo se il motore scelto è Gemini
                if (config.MOTORE_IMMAGINI != "openai" and config.GEMINI_API_KEY and not slide.get("_gemini_provato")
                        and mode == "codice" and blocks0):
                    slide["_gemini_provato"] = True
                    gmode = "overlay"
                    try:
                        edited = _gemini_only(original, _prompt(slide, gmode, feedback))
                    except Exception as e2:
                        log.warning("Anche Gemini rifiuta la slide %s: %s", slide.get("numero"), str(e2)[:120])
                    if edited is not None:
                        _ULTIMO_MOTORE["nome"] = "Gemini"
                        log.info("Slide %s: OpenAI l'ha rifiutata, ripulita con Gemini", slide.get("numero"))
                if edited is None and _e_foto(slide) and not slide.get("_rifatta"):
                    # 02/01: la foto si rifà da zero, simile ma nei limiti dei filtri
                    slide["_rifatta"] = True
                    edited = rifai_foto_sicura(original_jpeg, size)
                    if edited is not None:
                        gmode = "overlay"
                        log.info("Slide %s: foto rifiutata, rifatta simile e nei limiti", slide.get("numero"))
                if edited is None:
                    rifiutata = True
                    break
            else:
                continue
        if edited is None:
            problems = f"{_motore()} non ha prodotto l'immagine"
            continue
        img = _fit(edited, size)
        blocks = [b for b in (slide.get("blocchi") or []) if (b.get("testo") or "").strip()]
        if (slide.get("_sezione") == "foto" or slide.get("_rifatta")) and gmode == "overlay" and blocks:
            from . import sezioni
            W_, H_ = size
            if slide.get("_rifatta"):
                clean = img                    # foto nuova: niente pezzi dell'originale
            else:
                img = _composite(orig_fit, img, [textslide.block_box(b, W_, H_) for b in blocks]
                                 + ([textslide.wm_box(slide, W_, H_)] if textslide.wm_box(slide, W_, H_) else [])
                                 + textslide.other_marks(slide, W_, H_), pad=0.012)
                clean = textslide.flatten_ghosts(img, blocks)
            try:                               # 02/01: la CTA finale del post si fa su questa foto pulita
                _pd = config.DATA_DIR / "pulite"
                _pd.mkdir(parents=True, exist_ok=True)
                import time as _t
                for _old in _pd.glob("*.jpg"):
                    if _t.time() - _old.stat().st_mtime > 3 * 86400:
                        _old.unlink(missing_ok=True)
                _pf = _pd / f"{datetime.now().strftime('%Y%m%d%H%M%S%f')}_{slide.get('numero')}.jpg"
                clean.convert("RGB").save(_pf, "JPEG", quality=92)
                slide["_pulita"] = str(_pf)
            except Exception:
                pass
            img, placements, velata = sezioni.testo_su_foto(clean, slide, brand)
            slide["_canva"] = {"tipo": "testo", "righe": placements}
            slide["_via"] = "sezione-foto"
            avoid = _avoid_boxes(slide, *velata.size)
            slide["_sfondo"] = (add_brand_mark(velata, brand, avoid, textslide.wm_box(slide, *velata.size),
                                               slide.get('_wm_alto')) if needs_logo(slide, brand) else velata)
        elif gmode == "openai-testo":
            slide["_via"] = "openai-testo"
        elif mode == "codice" and blocks:
            W_, H_ = size
            img = _composite(orig_fit, img, [textslide.block_box(b, W_, H_) for b in blocks]
                             + ([textslide.wm_box(slide, W_, H_)] if textslide.wm_box(slide, W_, H_) else [])
                             + textslide.other_marks(slide, W_, H_), pad=0.012)
            # Gemini ha solo ripulito: il testo di Claude lo scrive il codice negli stessi riquadri
            clean = textslide.flatten_ghosts(img, blocks)
            placements: list = []
            img = textslide.render_blocks(clean, orig_fit, blocks, placements)
            slide["_canva"] = {"tipo": "testo", "righe": placements}
            slide["_sfondo"] = add_brand_mark(clean, brand, _avoid_boxes(slide, *clean.size), textslide.wm_box(slide, *clean.size), slide.get('_wm_alto')) if needs_logo(slide, brand) else clean
        elif mode == "overlay":
            img = draw_text_overlay(img, testo, brand)
        if config.SLIDE_CHECK:
            ok, problems = writer.check_slide(
                _jpeg(img), testo, slide.get("watermark_originale", ""), original_jpeg,
                nota=(f"VOLUTO, NON è un errore: {'la donna' if _chi_sostituire(brand) == 'donna' else 'l uomo'} del "
                      "disegno è stato sostituito apposta dal personaggio della pagina (come nell'immagine di "
                      "riferimento). È un errore solo se il personaggio è deformato (braccia o mani in più) o se la "
                      "persona originale sostituita è ancora visibile."
                      if slide.get("_scheletro") else
                      ("VOLUTO, NON è un errore: la foto è stata rifatta nuova, simile all'originale ma con la "
                       "persona vestita (l'originale era bloccato dai filtri). Controlla solo il testo e che non ci "
                       "siano scritte o marchi dell'originale." if slide.get("_rifatta") else "")))
            if not ok:
                log.info("Slide %s scartata al controllo (tentativo %s): %s", slide.get("numero"), attempt + 1, problems)
                feedback, best = problems, img
                if _e_foto(slide) and not slide.get("_rifatta") and rif_scheletro is None:
                    slide["_rifai_foto"] = True       # al prossimo tentativo una foto nuova, non un'altra pulizia
                continue
        img = (add_brand_mark(img, brand, _avoid_boxes(slide, *img.size), textslide.wm_box(slide, *img.size),
                              slide.get('_wm_alto'), originale=orig_fit if gmode == "openai-testo" else None)
               if needs_logo(slide, brand) else img)
        return img, True, ""
    if rifiutata and blocks0:
        # 11/11 (Gabriele): foto rifiutata -> una foto di riserva della pagina; il testo italiano lo scrive il codice negli stessi riquadri dell'originale
        try:
            sost = _immagine_sostitutiva(slide, orig_fit, blocks0, original_jpeg, pulita_codice)
        except Exception as e:
            log.warning("Immagine sostitutiva non riuscita: %s", e)
            sost = None
        if _e_foto(slide) and not slide.get("_rifatta") and blocks0:
            # 02/01 (Gabriele: "se non riesce facciamo fare l'immagine da OpenAI, almeno abbiamo l'immagine
            # nuova"): prima della vecchia fascia scura, una FOTO NUOVA simile, tutta nostra, col testo del format
            slide["_rifatta"] = True
            nuova = rifai_foto_sicura(original_jpeg, size)
            if nuova is not None:
                from . import sezioni
                img_n, placements_n, velata_n = sezioni.testo_su_foto(_fit(nuova, size), slide, brand)
                ok_n, prob_n = (True, "")
                if config.SLIDE_CHECK:
                    ok_n, prob_n = writer.check_slide(
                        _jpeg(img_n), testo, slide.get("watermark_originale", ""), original_jpeg,
                        nota="VOLUTO, NON è un errore: la foto è stata rifatta nuova, simile all'originale. Controlla "
                             "solo il testo e che non ci siano scritte o marchi dell'originale.")
                if ok_n:
                    log.info("Slide %s: pulizia non riuscita, foto nuova generata", slide.get("numero"))
                    slide["_canva"] = {"tipo": "testo", "righe": placements_n}
                    slide["_via"] = "foto-nuova+format-foto"
                    rig = [(int(p_["x"]), int(p_["y"]), int(p_["x"] + len(p_["testo"]) * p_["size"] * 0.6),
                            int(p_["y"] + p_["size"] * 1.4)) for p_ in placements_n]
                    slide["_sfondo"] = add_brand_mark(velata_n, brand, rig) if needs_logo(slide, brand) else velata_n
                    img_n = add_brand_mark(img_n, brand, rig) if needs_logo(slide, brand) else img_n
                    return img_n, True, ""
                log.info("Slide %s: anche la foto nuova scartata al controllo: %s", slide.get("numero"), prob_n)
        if sost is not None:
            base0, via = sost
            W_, H_ = base0.size
            areas0 = [textslide.estendi_su_testo(orig_fit, textslide.block_box(b, W_, H_),
                                                 [c for c in (textslide._hex(b.get("colore")),) if c])
                      for b in blocks0]
            # Gabriele 20/12 (copertina "8 TYPES OF WOMEN"): qui la slide usciva senza controllo e coi pezzi del
            # titolo inglese rimasti sopra. Adesso si controlla; se restano residui, la fascia scura sale fino a
            # coprirli (anche le righe dell'originale misurate male) e si ricontrolla.
            # 21/12 (post 320, "13 SIGNS SHE'S HORNY"): Claude aveva misurato solo la prima riga e restavano la
            # seconda riga e @theconfidentmove SOTTO il titolo; la fascia saliva verso il viso (foto tagliata sotto
            # il mento) senza mai scendere. Ora la fascia copre anche il marchio dell'altra pagina che sta sotto il
            # testo, e ai tentativi successivi scende prima di salire.
            top0 = min(a[1] for a in areas0)
            # 02/01 (Gabriele: "lascia ancora il watermark", logo ALPHA MOTIVAÇÃO appena SOPRA la fascia): anche i
            # marchi subito sopra il testo (fino al 12% dell'altezza) finiscono sotto la fascia
            marchi_sotto = [m for m in ([textslide.wm_box(slide, W_, H_)] + textslide.other_marks(slide, W_, H_))
                            if m and m[3] >= top0 - H_ * 0.12]
            areas0 = areas0 + marchi_sotto
            img, base = None, base0
            if slide.get("_sezione") == "foto":
                # 02/01 (Gabriele: "uno me lo lasci portoghese, mi tagli la frase con un blocco di colore, le altre
                # ci scrivi dentro"): anche la foto rifiutata segue il format foto del post; dove stava il testo
                # originale il velo diventa quasi nero, e se restano residui sale
                from . import sezioni
                for k, extra in enumerate((0.0, 0.06, 0.12, 0.18)):
                    img, placements, base = sezioni.testo_su_foto(base0, slide, brand, int(top0 - H_ * extra))
                    if not config.SLIDE_CHECK:
                        break
                    ok_s, prob_s = writer.check_slide(_jpeg(img), testo, slide.get("watermark_originale", ""),
                                                      original_jpeg)
                    if ok_s:
                        break
                    log.info("Slide %s (%s, format foto) residui, velo più alto (%d): %s", slide.get("numero"),
                             via, k + 1, prob_s)
                else:
                    return img, False, f"immagine rifiutata dai filtri e residui del testo originale: {prob_s}"
                slide["_canva"] = {"tipo": "testo", "righe": placements}
                slide["_via"] = via + "+format-foto"
                slide["_sfondo"] = (add_brand_mark(base, brand, _avoid_boxes(slide, *base.size), None,
                                                   slide.get('_wm_alto')) if needs_logo(slide, brand) else base)
                img = (add_brand_mark(img, brand, _avoid_boxes(slide, *img.size), None, slide.get('_wm_alto'))
                       if needs_logo(slide, brand) else img)
                return img, True, ""
            for k, (su, giu) in enumerate(((0.0, 0.0), (0.0, 0.12), (0.10, 0.12), (0.15, 0.15))):
                areas = [(a[0], max(0, int(a[1] - H_ * su)), a[2], min(H_, int(a[3] + H_ * giu))) for a in areas0]
                if su or giu:
                    areas = [(0, min(a[1] for a in areas), W_, max(a[3] for a in areas))]
                base = textslide.dark_fade(base0, orig_fit, areas)
                placements = []
                # 02/01: testo largo e subito sotto la foto (niente fascia vuota, niente testo in fondo)
                try:
                    from . import sezioni
                    img, placements = sezioni.testo_in_fascia(base, slide, brand, min(a[1] for a in areas))
                except Exception:
                    log.exception("Testo in fascia non riuscito: uso le posizioni dell'originale")
                    placements = []
                    img = textslide.render_blocks(base, orig_fit, blocks0, placements)
                if not config.SLIDE_CHECK:
                    break
                ok_s, prob_s = writer.check_slide(_jpeg(img), testo, slide.get("watermark_originale", ""),
                                                  original_jpeg)
                if ok_s:
                    break
                log.info("Slide %s (%s) scartata al controllo, fascia più alta (%d): %s",
                         slide.get("numero"), via, k + 1, prob_s)
            else:
                return img, False, f"immagine rifiutata dai filtri e residui del testo originale: {prob_s}"
            slide["_canva"] = {"tipo": "testo", "righe": placements}
            slide["_via"] = via
            slide["_sfondo"] = (add_brand_mark(base, brand, _avoid_boxes(slide, *base.size), None, slide.get('_wm_alto'))
                                if needs_logo(slide, brand) else base)
            img = (add_brand_mark(img, brand, _avoid_boxes(slide, *img.size), None, slide.get('_wm_alto'))
                   if needs_logo(slide, brand) else img)
            return img, True, ""
    # Nessun tentativo valido: restituiamo l'ultima prova (o l'originale) solo per riferimento, segnata come fallita.
    img = best or _fit(original, size)
    if slide.get("_motivo_codice"):
        problems = f"{slide['_motivo_codice']} | poi: {problems}" if problems else slide["_motivo_codice"]
    return img, False, problems or "non verificata"


DESCR_TOOL = {"name": "descrivi", "description": "Descrizione della foto per rifarla",
              "input_schema": {"type": "object", "properties": {
                  "prompt": {"type": "string", "description": "Prompt IN INGLESE per generare una foto nuova molto "
                             "simile: soggetto (età, capelli, espressione, posa), inquadratura, luogo, luce, colori, "
                             "atmosfera. Vestiti SEMPRE completi e normali (se nell'originale la persona è scoperta, "
                             "descrivila vestita in modo elegante). Niente di sessuale o provocante. Niente testo."},
                  "c_e_un_uomo": {"type": "boolean", "description": "true se nella foto c'è un uomo adulto ben visibile"},
                  "prompt_senza_uomo": {"type": "string", "description": "Lo stesso prompt IN INGLESE ma dove l'uomo "
                                        "è sostituito dalla parola CHARACTER (stessa posa, stesso posto nella scena), "
                                        "vuoto se non c'è un uomo"}},
                  "required": ["prompt", "c_e_un_uomo", "prompt_senza_uomo"]}}


def _render_foto(original: Image.Image, slide: dict, brand: dict, size: tuple[int, int]) -> tuple[Image.Image, bool, str]:
    """Format foto, unica strada per le slide con foto o disegno: 1) OpenAI toglie testo e marchi, 2) il testo lo
    scrive il codice nel format del post, 3) controllo; se la pulizia è rifiutata o lascia residui, foto NUOVA
    simile generata con OpenAI (tutta nostra) e testo nel format. Mai fascia, mai testo copiato dall'originale."""
    from . import sezioni
    original_jpeg = _jpeg(original)
    orig_fit = _fit(original, size)
    W_, H_ = size
    blocks = [b for b in (slide.get("blocchi") or []) if (b.get("testo") or "").strip()]
    testo = textslide.graffe_doppie(slide.get("testo") or "").replace("{{", "").replace("}}", "").strip()

    def finisci(clean: Image.Image, via: str, controlla: bool):
        img, placements, velata = sezioni.testo_su_foto(clean, slide, brand)
        rig = [(int(p_["x"]), int(p_["y"]), int(p_["x"] + len(p_["testo"]) * p_["size"] * 0.6),
                int(p_["y"] + p_["size"] * 1.4)) for p_ in placements]
        ok, prob = True, ""
        if controlla and config.SLIDE_CHECK:
            ok, prob = writer.check_slide(_jpeg(img), testo, slide.get("watermark_originale", ""), original_jpeg,
                                          nota=("VOLUTO, NON è un errore: la foto è stata rifatta nuova, simile "
                                                "all'originale. Controlla solo il testo e che non ci siano scritte "
                                                "o marchi dell'originale." if slide.get("_rifatta") else
                                                "Il testo nuovo è scritto sopra un velo scuro: va bene."))
        slide["_canva"] = {"tipo": "testo", "righe": placements}
        slide["_via"] = via
        slide["_sfondo"] = add_brand_mark(velata, brand, rig) if needs_logo(slide, brand) else velata
        img = add_brand_mark(img, brand, rig) if needs_logo(slide, brand) else img
        return img, ok, prob

    # 1) pulizia
    prob = ""
    try:
        edited = _gemini_edit(original, _prompt(slide, "overlay", ""))
    except Exception as e:
        log.info("Slide %s: pulizia rifiutata o non riuscita (%s): faccio una foto nuova", slide.get("numero"),
                 str(e)[:120])
        edited = None
    if edited is not None:
        img = _fit(edited, size)
        img = _composite(orig_fit, img, [textslide.block_box(b, W_, H_) for b in blocks]
                         + ([textslide.wm_box(slide, W_, H_)] if textslide.wm_box(slide, W_, H_) else [])
                         + textslide.other_marks(slide, W_, H_), pad=0.012)
        clean = textslide.flatten_ghosts(img, blocks) if blocks else img
        out, ok, prob = finisci(clean, "format-foto", True)
        if ok:
            return out, True, ""
        log.info("Slide %s: pulizia con residui (%s): faccio una foto nuova", slide.get("numero"), prob[:160])
    # 2) foto nuova
    slide["_rifatta"] = True
    nuova = rifai_foto_sicura(original_jpeg, size)
    if nuova is not None:
        out, ok, prob2 = finisci(_fit(nuova, size), "format-foto-nuova", True)
        if not ok:
            log.info("Slide %s: foto nuova, il controllo segnala: %s", slide.get("numero"), prob2[:160])
        return out, True, ""        # foto nuova: niente dell'originale, il testo è il nostro
    return orig_fit, False, f"foto non pulita e foto nuova non generata. {prob}"


def _e_foto(slide: dict) -> bool:
    """Slide con una foto o un disegno dietro il testo (non il nostro scheletro, non una CTA)."""
    return (slide.get("sfondo") in ("foto", "disegno") and not slide.get("_scheletro") and not slide.get("e_cta")
            and not slide.get("_cta_nostra"))


def rifai_foto_sicura(original_jpeg: bytes, size: tuple[int, int]) -> Image.Image | None:
    """02/01 (Gabriele: "quando OpenAI blocca l'immagine non possiamo rifarla seguendo le linee guida?"): la foto
    rifiutata si rifà da zero, simile (stessa persona tipo, posa, luogo, luce) ma vestita e tranquilla, così i
    filtri la accettano. Poi il testo lo scrive il format foto come sulle altre slide. ~5 centesimi."""
    import base64
    from openai import OpenAI
    from . import costi
    try:
        d = writer._tool_call("Descrivi questa foto per rifarne una molto simile che rispetti le regole sui "
                              "contenuti (niente nudità, niente pose provocanti).",
                              [writer._image_block(original_jpeg, 768)], DESCR_TOOL,
                              model=config.CLAUDE_MODEL, max_tokens=600)
        descr = (d.get("prompt") or "").strip()
        if not descr:
            return None
        # 02/01 (Gabriele: "non so perché non ci hai messo il mio scheletro"): nella foto nuova l'uomo diventa il
        # personaggio della pagina (lo scheletro su AttraiSeduci), con la sua immagine come riferimento
        try:
            from .cta_illustrata import personaggio_pagina, _descrizione_personaggio
            pers = personaggio_pagina() if d.get("c_e_un_uomo") and (d.get("prompt_senza_uomo") or "").strip() else None
        except Exception:
            pers = None
        if pers is not None:
            desc_p, _ = _descrizione_personaggio()
            chi = ("an elegant skeleton in a dark pinstripe suit, white shirt, tie, red rose, BLACK hat with a RED "
                   "band, confident" if _ else desc_p)
            pr = (f"Vertical photograph, realistic, cinematic light. {d['prompt_senza_uomo']} CHARACTER = the "
                  f"character from the reference image: {chi}. Keep him clearly recognizable. Everyone fully and "
                  "normally dressed; nothing sexual or suggestive. No text, no letters, no logos, no watermark. "
                  "Leave calm space in the lower third of the image.")
            ref = pers.convert("RGB")
            r_ = min(1024 / ref.width, 1536 / ref.height)
            ref = ref.resize((int(ref.width * r_), int(ref.height * r_)))
            base = Image.new("RGB", (1024, 1536), (14, 10, 8))
            base.paste(ref, ((1024 - ref.width) // 2, (1536 - ref.height) // 2))
            try:
                im = _openai_edit(base, pr)
                if im is not None:
                    log.info("Foto nuova con il personaggio della pagina al posto dell'uomo")
                    return _cover(im.convert("RGB"), size)
            except Exception as e:
                log.warning("Foto nuova col personaggio non riuscita: %s", str(e)[:120])
        prompt = (f"Vertical photograph, realistic, natural light, Instagram aesthetic. {descr} "
                  "The person is fully and normally dressed; nothing sexual or suggestive. "
                  "No text, no letters, no logos, no watermark. Leave calm space in the lower part of the image.")
        costi.controlla("immagini_openai")
        cl = OpenAI(api_key=config.OPENAI_API_KEY, timeout=180, max_retries=1)
        resp = cl.images.generate(model=config.OPENAI_IMAGE_MODEL, prompt=prompt, size="1024x1536",
                                  quality="medium")
        costi.registra_openai(getattr(resp, "usage", None), "medium")
        data = resp.data[0].b64_json if resp.data else None
        if not data:
            return None
        im = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
        return _cover(im, size)
    except Exception as e:
        log.warning("Foto rifatta non riuscita: %s", str(e)[:160])
        return None


def togli_marchi_rimasti(img: Image.Image, orig_fit: Image.Image, slide: dict) -> Image.Image:
    """02/01 (Gabriele: "non possiamo lasciare così i watermark"): rete di sicurezza gratuita. Per ogni marchio
    di un'altra pagina trovato sulla slide originale, se nella slide finita quel riquadro è ancora uguale
    all'originale, il marchio è rimasto: lo si cancella ricostruendo lo sfondo attorno (inpainting)."""
    import cv2
    if img is None or orig_fit is None or img.size != orig_fit.size:
        return img
    W, H = img.size
    boxes = [b for b in ([textslide.wm_box(slide, W, H)] + textslide.other_marks(slide, W, H)) if b]
    if not boxes:
        return img
    a = np.asarray(img.convert("RGB")).copy()
    o = np.asarray(orig_fit.convert("RGB"))
    maschera = np.zeros((H, W), np.uint8)
    for (x0, y0, x1, y1) in boxes:
        px, py = max(4, int((x1 - x0) * 0.08)), max(4, int((y1 - y0) * 0.25))
        x0, y0, x1, y1 = max(0, x0 - px), max(0, y0 - py), min(W, x1 + px), min(H, y1 + py)
        if x1 - x0 < 6 or y1 - y0 < 6:
            continue
        diff = np.abs(a[y0:y1, x0:x1].astype(np.int16) - o[y0:y1, x0:x1].astype(np.int16)).mean()
        if diff < 14:                                  # quasi identico all'originale: il marchio c'è ancora
            maschera[y0:y1, x0:x1] = 255
            log.info("Slide %s: marchio dell'altra pagina rimasto in %s, lo cancello", slide.get("numero"),
                     (x0, y0, x1, y1))
    if not maschera.any():
        return img
    out = cv2.inpaint(cv2.cvtColor(a, cv2.COLOR_RGB2BGR), maschera, 9, cv2.INPAINT_TELEA)
    return Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))


def _cover(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Riempie tutta la slide (ritaglio centrale), senza bande."""
    W, H = size
    s = max(W / img.width, H / img.height)
    im = img.convert("RGB").resize((max(W, round(img.width * s)), max(H, round(img.height * s))), Image.LANCZOS)
    x, y = (im.width - W) // 2, (im.height - H) // 2
    return im.crop((x, y, x + W, y + H))


def cartella_riserva() -> Path:
    return config.DATA_DIR / "riserva"


def _immagine_sostitutiva(slide: dict, orig_fit: Image.Image, blocks0: list, original_jpeg: bytes,
                          pulita: Image.Image | None = None):
    """Quando OpenAI rifiuta la foto: una foto a caso tra quelle di riserva della pagina (/riserva).
    Niente immagine nuova da OpenAI: costerebbe quanto un'altra slide (Gabriele 11/11: abbassare i costi)."""
    import random
    foto = [p for p in cartella_riserva().glob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")]
    if foto:
        return _cover(Image.open(random.choice(foto)), orig_fit.size), "foto-di-riserva"
    if pulita is not None and pulita.size == orig_fit.size:
        # la stessa foto, nitida, ripulita dal codice (testo e marchi cancellati): Gabriele 25/11, post 179,
        # "la foto è sfocata". La sfocatura resta solo se il codice non è riuscito a ripulirla
        return pulita.copy(), "foto-ripulita-codice"
    # nessuna foto di riserva: la stessa foto sfocata e scurita, così il post esce comunque completo (costo zero)
    sf = orig_fit.convert("RGB").filter(ImageFilter.GaussianBlur(radius=max(12, orig_fit.width // 40)))
    return Image.blend(sf, Image.new("RGB", sf.size, (0, 0, 0)), 0.35), "foto-sfocata"


_SEM: asyncio.Semaphore | None = None
_SEM_LOOP = None


def _post_weight(slides: list[dict], originals: list[bytes]) -> str | None:
    from collections import Counter
    votes = Counter()
    misure: list[tuple[int, int]] = []
    colori_testo: list = []
    titoli: list = []
    for sl, data in zip(slides, originals):
        # 31/12 (Gabriele: "a volte cambi i font"): si misurano anche le slide con un titoletto; prima venivano
        # saltate e spesso restava una sola slide misurata, il voto non scattava e ogni slide sceglieva il suo font
        if not sl.get("da_modificare", True) or sl.get("e_cta") or sl.get("sfondo") not in (None, "tinta_unita"):
            continue
        try:
            lay = textslide.analyze(Image.open(io.BytesIO(data)).convert("RGB"), sl.get("testo_originale", ""),
                                    has_mark=bool((sl.get("watermark_originale") or "").strip()))
        except Exception:
            lay = None
        if lay:
            votes[lay.weight] += 1
            misure.append((lay.size, lay.width))
            colori_testo.append(tuple(lay.color))
            if lay.head_color or lay.head_weight:
                titoli.append((tuple(lay.head_color) if lay.head_color else None, lay.head_weight))
    _free_memory()
    # 31/12 (Gabriele: "un font per il titolino e uno per il paragrafo, stessi colori in tutte le slide"):
    # colore del testo, colore e spessore del titoletto più frequenti nel post, uguali per tutte le slide
    def _piu_frequente(cs):
        cs = [c for c in cs if c]
        if not cs:
            return None
        return max(cs, key=lambda c: sum(1 for o in cs if max(abs(a - b) for a, b in zip(c, o)) < 40))
    stile = {"colore": _piu_frequente(colori_testo)}
    if titoli:
        stile["titolo_colore"] = _piu_frequente([t[0] for t in titoli])
        pesi = Counter(t[1] for t in titoli if t[1])
        stile["titolo_peso"] = pesi.most_common(1)[0][0] if pesi else ""
    for sl in slides:
        sl["_stile_post"] = stile
    # 11/11: stesso corpo in tutto il post. Se su una slide la misura esce molto più piccola delle altre
    # (post 108: una slide col testo minuscolo), quella slide usa il corpo e la larghezza tipici del post
    if len(misure) >= 2:
        sz = sorted(m[0] for m in misure)[len(misure) // 2]
        wd = sorted(m[1] for m in misure)[len(misure) // 2]
        for sl in slides:
            sl["_size_post"], sl["_width_post"] = sz, wd
    return votes.most_common(1)[0][0] if sum(votes.values()) >= 1 else None


def _free_memory() -> None:
    """Restituisce al sistema la memoria delle immagini già lavorate (il server ha solo 512 MB)."""
    import ctypes
    import gc
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass


def _sem() -> asyncio.Semaphore:
    """Limite unico per tutto il bot: anche con più post in parallelo non si satura la memoria del server."""
    global _SEM, _SEM_LOOP
    loop = asyncio.get_running_loop()
    if _SEM is None or _SEM_LOOP is not loop:
        _SEM, _SEM_LOOP = asyncio.Semaphore(config.MAX_PARALLEL_IMAGES), loop
    return _SEM


def _slide_di_testo(sl: dict) -> bool:
    return (sl.get("sfondo") == "tinta_unita" and sl.get("da_modificare", True) and not sl.get("e_cta")
            and not sl.get("_cta_nostra"))


def _stile_fisso_post(slides: list[dict], originals: list[bytes], brand: dict) -> None:
    testo = [i for i, sl in enumerate(slides) if _slide_di_testo(sl)]
    if not testo:
        return
    cb = colori_brand(brand)
    if cb:
        fondo, col, acc = tuple(cb["sfondo"]), tuple(cb["testo"]), tuple(cb["accento"])
    else:
        fondi = []
        for i in testo:
            try:
                im = np.asarray(Image.open(io.BytesIO(originals[min(i, len(originals) - 1)])).convert("RGB"))
                bordo = np.concatenate([im[:20].reshape(-1, 3), im[-20:].reshape(-1, 3)])
                fondi.append(tuple(int(v) for v in np.median(bordo, axis=0)))
            except Exception:
                pass
        if not fondi:
            return
        fondo = max(fondi, key=lambda c: sum(1 for o in fondi if max(abs(a - b) for a, b in zip(c, o)) < 30))
        lum = 0.299 * fondo[0] + 0.587 * fondo[1] + 0.114 * fondo[2]
        st = (slides[testo[0]].get("_stile_post") or {})
        col = tuple(st.get("colore") or ((245, 240, 230) if lum < 128 else (25, 25, 25)))
        acc = tuple(st.get("titolo_colore") or (210, 40, 40))
    for i in testo:
        slides[i]["_fondo_post"] = {"fondo": list(fondo), "testo": list(col), "accento": list(acc)}


def appiattisci_fondo(img: Image.Image, sfondo: Image.Image, fondo: tuple) -> tuple[Image.Image, Image.Image]:
    """Slide di solo testo: il fondo diventa un colore pieno vero. Restano solo il testo (ciò che la slide ha in
    più rispetto al suo sfondo) e le cose nette dello sfondo (il nostro logo); spariscono le scritte fantasma e i
    marchi sbiaditi dell'originale."""
    from PIL import ImageFilter as _F
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    b = np.asarray(sfondo.convert("RGB")).astype(np.int16)
    f = np.array(fondo, dtype=np.int16)
    testo = np.abs(a - b).max(axis=2) > 22
    netto_s = np.abs(b - f).max(axis=2) > 70
    netto_i = np.abs(a - f).max(axis=2) > 70
    tieni = testo | (netto_s & netto_i)
    m = Image.fromarray((tieni * 255).astype(np.uint8)).filter(_F.MaxFilter(3)).filter(_F.GaussianBlur(0.8))
    piatto = Image.new("RGB", img.size, tuple(int(v) for v in fondo))
    out = Image.composite(img.convert("RGB"), piatto, m)
    ms = Image.fromarray((netto_s * 255).astype(np.uint8)).filter(_F.MaxFilter(3)).filter(_F.GaussianBlur(0.8))
    sf = Image.composite(sfondo.convert("RGB"), piatto, ms)
    return out, sf


async def render_all(post: dict, originals: list[bytes], brand: dict, job_dir: Path,
                     only: set[int] | None = None,
                     existing: list[Path] | None = None, progress=None) -> tuple[list[Path], list[int]]:
    """Genera le slide (solo quelle in `only`, se indicato). Restituisce percorsi e slide non riuscite."""
    job_dir.mkdir(parents=True, exist_ok=True)
    sem = _sem()
    slides = post["slides"]
    paths: list[Path] = [job_dir / f"slide_{i + 1:02d}.jpg" for i in range(len(slides))]
    failed: list[int] = []
    version = len(list(job_dir.glob("*.jpg")))
    # stesso font in tutto il post: si misura il testo di ogni slide di solo testo e si usa quello più frequente
    peso = await asyncio.to_thread(_post_weight, slides, originals)
    if peso:
        post["_peso_testo"] = peso
        for sl in slides:
            sl["_peso_post"] = peso
    # 02/01 (Gabriele: "quando lo sfondo è monocolore tenerlo monocolore… cambia sempre qualcosa, non rimane mai
    # costante"): tutte le slide di solo testo del post su UN fondo pieno, con UN colore per il testo e UNO per
    # l'evidenziato. Con i colori della pagina se ci sono, altrimenti quelli più frequenti nell'originale.
    try:
        _stile_fisso_post(slides, originals, brand)
    except Exception as e:
        log.warning("Stile fisso del post non impostato: %s", e)
    # 02/01 sera: SMISTAMENTO UNICO. Ogni slide con testo (non CTA, non scheletro su disegno) va in un format:
    # foto/disegno o persona -> format foto; tutto il resto -> format testo. Nessuna slide resta ai vecchi percorsi.
    try:
        from . import sezioni as _szr
        # 02/01 sera (Gabriele): "se c'è l'immagine in tutte le slide, togliamo il testo e lo riscriviamo in
        # italiano impaginato bene; se solo la prima ha l'immagine e le altre sono monocolore, format monocolore".
        # Si decide per TUTTO il post: immagine su almeno 2/3 delle slide dopo la copertina -> post di foto.
        _dopo = [x for x in slides[1:] if not x.get("e_cta") and not x.get("_cta_nostra") and _szr._pezzi(x)]
        # conta come "immagine" solo una foto/disegno con qualcuno dentro (una carta grigia, un alone, una
        # texture dietro al testo NON sono immagini: il post "Capitolo 1…" faceva 6 foto nuove inutili)
        _con_img = [x for x in _dopo if x.get("sfondo") in ("foto", "disegno")
                    and (x.get("personaggio") or x.get("uomo_disegnato"))]
        _post_di_foto = bool(_dopo) and len(_con_img) * 3 >= len(_dopo) * 2
        log.info("Post %s", "di foto (immagine su ogni slide)" if _post_di_foto else
                 "copertina + slide monocolore")
        for _i, _sl in enumerate(slides):
            if _sl.get("e_cta") or _sl.get("_cta_nostra") or not _szr._pezzi(_sl):
                continue
            if (_i == 0 or _post_di_foto) and _sl.get("uomo_disegnato") and _sl.get("sfondo") == "disegno":
                continue                      # disegno con un uomo: lo scheletro al posto dell'uomo
            # 02/01 sera (Gabriele: "un post è sempre: prima slide immagine, poi solo scritte, mai cambiare font
            # né sfondi"): dopo la copertina OGNI slide è testo, anche se nell'originale aveva una foto
            if _i > 0 and _sl.get("sfondo") in ("foto", "disegno") and not (
                    _post_di_foto and (_sl.get("personaggio") or _sl.get("uomo_disegnato"))):
                # 02/01 sera (post "Capitolo 1…" su carta grigia: 5 foto nuove inutili): dopo la copertina, una
                # slide di testo senza persone è TESTO, qualunque sia il fondo (alone, grana, carta, texture)
                _sl["sfondo"], _sl["_fondo_sfumato"] = "tinta_unita", True
            if _i > 0 and not _post_di_foto:
                _sl["sfondo"] = "tinta_unita"   # solo la copertina ha l'immagine: tutte le altre monocolore
                _sl["personaggio"] = False
            elif _i > 0:
                pass                            # post con l'immagine su ogni slide: ogni slide resta foto
            elif _sl.get("sfondo") in ("foto", "disegno") or _sl.get("personaggio"):
                if _sl.get("sfondo") not in ("foto", "disegno"):
                    _sl["sfondo"] = "foto"
            else:
                _sl["sfondo"] = "tinta_unita"
            for _b in _sl.get("blocchi") or []:
                if _b.get("carattere") == "fumetto":
                    _b["carattere"] = "normale"
    except Exception as e:
        log.warning("Smistamento nei format non riuscito: %s", e)
    # 02/01: palette monocolore a rotazione (una per post) per le slide di testo/elenco e la CTA disegnata
    try:
        _pal = brand.get("palette_testo") or []
        if _pal and only is None:
            import json as _json
            from . import pagine as _pg
            _pf = config.DATA_DIR / "palette_rotazione.json"
            try:
                _st = _json.loads(_pf.read_text())
            except Exception:
                _st = {}
            _k = _pg.corrente()
            _n = int(_st.get(_k, -1)) + 1
            _st[_k] = _n
            _pf.parent.mkdir(parents=True, exist_ok=True)
            _pf.write_text(_json.dumps(_st))
            _p = _pal[_n % len(_pal)]
            _h = lambda x: [int(str(x).lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
            _fp = {"fondo": _h(_p["fondo"]), "testo": _h(_p["testo"]), "accento": _h(_p["accento"])}
            for _sl in slides:
                _sl["_palette"] = _fp
            log.info("Palette del post: %s", _p.get("nome"))
    except Exception as e:
        log.warning("Palette non scelta: %s", e)
    # 02/01, sezione 1 (solo testo): le slide si disegnano da zero con lo stile della pagina, tutte con la stessa
    # grandezza di testo e titoli (quella che fa stare la slide più piena)
    # 02/01, sezione 4 (stile tweet): nostra intestazione su ogni slide, slide di testo tutte uguali
    try:
        from . import sezioni
        if sezioni.e_post_tweet(slides):
            fondo_t = sezioni.fondo_tweet(slides, originals)
            tw = [i for i, sl in enumerate(slides) if sl.get("sfondo") == "tinta_unita"
                  and not sl.get("e_cta") and not sl.get("_cta_nostra")]
            _tolte = sezioni.togli_sottotitolo_tweet([slides[i] for i in tw])
            if _tolte:
                log.info("Post tweet: tolta la riga sotto il nome dell'altra pagina: %s", _tolte)
            for i, sl in enumerate(slides):
                if i in tw:
                    sl["_sezione"], sl["_fondo_tweet"] = "tweet", list(fondo_t)
                elif not sl.get("e_cta") and not sl.get("_cta_nostra") and (sl.get("intestazione_riquadro") or {}).get("h"):
                    sl["_tweet_foto"] = True
            corpi = []
            for i in tw:
                with Image.open(io.BytesIO(originals[min(i, len(originals) - 1)])) as _o:
                    dim = output_size(_o.convert("RGB"))
                prova = dict(slides[i])
                _, _, pl = sezioni.disegna_tweet(prova, dim, brand)
                if pl:
                    corpi.append((pl[0]["size"], prova.get("_tweet_y_calc")))
            for i in tw:
                slides[i]["_corpi_post"] = (min(c[0] for c in corpi),) if corpi else None
                ys = [c[1] for c in corpi if c[1] is not None]
                if ys:
                    slides[i]["_tweet_y"] = min(ys)     # la slide più piena decide dove sta l'intestazione
            log.info("Post stile tweet: slide di testo %s, fondo %s", [i + 1 for i in tw], fondo_t)
    except Exception as e:
        log.warning("Sezione tweet non impostata: %s", e)
    # 02/01, sezione 2 (foto e disegni con testo): testo scritto dal codice, uguale su tutte le foto del post
    try:
        from . import sezioni
        ft = [i for i, sl in enumerate(slides) if not sl.get("_sezione") and sezioni.e_foto(sl)]
        if ft:
            stf = sezioni.stile_foto_post(slides, ft)
            for i in ft:
                slides[i]["_sezione"], slides[i]["_stile_foto"] = "foto", stf
            corpi = []
            for i in ft:
                with Image.open(io.BytesIO(originals[min(i, len(originals) - 1)])) as _o:
                    dim = output_size(_o.convert("RGB"))
                corpi.append(sezioni.grandezza_foto(slides[i], dim, brand))
            for i in ft:
                slides[i]["_corpo_foto"] = min(corpi)
            log.info("Sezione foto: slide %s, zona %s, maiuscolo %s, corpo %s", [i + 1 for i in ft], stf["zona"],
                     stf["maiuscolo"], min(corpi))
    except Exception as e:
        log.warning("Sezione foto non impostata: %s", e)
    try:
        from . import sezioni
        _uf = sezioni.uniforma_testo(slides, originals)
        if _uf:
            log.info("Slide di testo su fondo sfumato messe nel format testo come le altre: %s", _uf)
        sez = [i for i, sl in enumerate(slides) if sezioni.e_testo(sl) and not sl.get("_sezione")]
        if sez:
            corpi = []
            for i in sez:
                slides[i]["_sezione"] = "testo"
                with Image.open(io.BytesIO(originals[min(i, len(originals) - 1)])) as _o:
                    dim = output_size(_o.convert("RGB"))
                corpi.append(sezioni.grandezze(slides[i], dim, brand))
            cp = (min(c[0] for c in corpi), min(c[1] for c in corpi))
            elenco = sezioni.e_elenco([slides[i] for i in sez])      # 02/01: caroselli a elenco -> stile 1B
            for i in sez:
                slides[i]["_corpi_post"] = cp
                slides[i]["_elenco"] = elenco
            log.info("Sezione testo (elenco=%s):", elenco)
            log.info("Sezione testo: slide %s, corpo %s, titoli %s", [i + 1 for i in sez], *cp)
    except Exception as e:
        log.warning("Sezione testo non impostata: %s", e)
    # firma dell'altra pagina sfuggita a Claude: la si cerca col codice (gratis)
    try:
        await asyncio.to_thread(trova_firme, slides, originals)
    except Exception as e:
        log.warning("Ricerca della firma non riuscita: %s", e)
    # il nostro logo: solo sulla prima slide, e solo se il post è di un'altra pagina (aveva il suo watermark)
    wm_post = any((sl.get("watermark_originale") or "").strip() for sl in slides
                  if not sl.get("_cta_riscritta") and "(slide CTA " not in (sl.get("testo") or ""))
    if not brand.get("watermark", {}).get("solo_se_presente", True):
        wm_post = True

    done = [0]
    todo = len(slides) if only is None else len(only)

    async def one(i: int):
        if only is not None and (i + 1) not in only and existing and i < len(existing) and existing[i].exists():
            paths[i] = existing[i]
            return
        src = originals[min(i, len(originals) - 1)]
        slides[i]["_metti_logo"] = (i == 0 and wm_post)
        async with sem:
            img, ok, problems = await asyncio.to_thread(render_slide, src, slides[i], brand, config.SLIDE_TEXT_MODE)
            _free_memory()
        done[0] += 1
        if progress:
            try:
                await progress(done[0], todo)
            except Exception:
                pass
        if not ok:
            failed.append(i + 1)
            slides[i]["_problema"] = problems
        p = job_dir / f"slide_{i + 1:02d}_v{version}.jpg"
        sfondo = slides[i].pop("_sfondo", None)
        # 02/01: rete di sicurezza sui watermark delle altre pagine rimasti (anche nello sfondo per Canva)
        if img is not None and not slides[i].get("e_cta"):
            try:
                import io as _io
                of = _fit(Image.open(_io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src), img.size)
                img = await asyncio.to_thread(togli_marchi_rimasti, img, of, slides[i])
                if sfondo is not None and sfondo.size == of.size:
                    sfondo = await asyncio.to_thread(togli_marchi_rimasti, sfondo, of, slides[i])
            except Exception as e:
                log.warning("Controllo marchi rimasti non riuscito sulla slide %s: %s", i + 1, e)
        if ok and img is not None and slides[i].get("_tweet_foto"):
            try:
                from . import sezioni
                img = await asyncio.to_thread(sezioni.rimetti_intestazione, img, slides[i], brand)
                if sfondo is not None:
                    sfondo = await asyncio.to_thread(sezioni.rimetti_intestazione, sfondo, slides[i], brand)
            except Exception as e:
                log.warning("Intestazione non rimessa sulla slide %s: %s", i + 1, e)
        fp = slides[i].get("_fondo_post")
        if ok and fp and sfondo is not None and img is not None and sfondo.size == img.size and not slides[i].get("_sezione"):
            try:
                img, sfondo = await asyncio.to_thread(appiattisci_fondo, img, sfondo, tuple(fp["fondo"]))
            except Exception as e:
                log.warning("Fondo pieno non riuscito sulla slide %s: %s", i + 1, e)
        # 31/12 (Gabriele: "metti tutti i post ben centrati"): slide di solo testo -> blocco al centro
        if (ok and sfondo is not None and img is not None and slides[i].get("sfondo") == "tinta_unita"
                and slides[i].get("da_modificare", True) and not slides[i].get("e_cta")
                and not slides[i].get("_sezione")):       # 02/01: i format sono già impaginati, non si spostano
            try:
                img = await asyncio.to_thread(textslide.centra_testo, img, sfondo,
                                              (slides[i].get("_canva") or {}).get("righe"))
            except Exception as e:
                log.warning("Slide %s non centrata: %s", i + 1, e)
        if sfondo is not None:
            bp = job_dir / f"sfondo_{i + 1:02d}_v{version}.jpg"
            await asyncio.to_thread(sfondo.save, bp, "JPEG", quality=95)
            slides[i]["_canva"]["sfondo"] = str(bp)
        if (ok and not slides[i].get("da_modificare", True) and not (slides[i].get("watermark_originale") or "").strip()
                and not slides[i].get("_metti_logo") and not slides[i].get("_sezione")):
            p = job_dir / f"slide_{i + 1:02d}_v{version}.jpg"
            p.write_bytes(src)                     # copia esatta dell'originale, nessuna perdita di qualità
        else:
            await asyncio.to_thread(img.save, p, "JPEG", quality=95, subsampling=0)
        paths[i] = p

    await asyncio.gather(*(one(i) for i in range(len(slides))))
    # Gabriele 31/12: "non mi puoi fare slide con colori diversi, quasi tutte bianche e alcune nere". Il nero del
    # brand si mette solo alle slide dove il codice riesce a ricostruire il testo; le altre restano col fondo
    # originale. Se nello stesso post ne escono di tutti e due i tipi, le slide portate al nero tornano ai colori
    # originali, così il carosello è tutto uguale.
    if only is None:
        nere = [i for i, sl in enumerate(slides) if sl.get("_colori_brand") and not sl.get("_fondo_post")
                and not sl.get("_sezione")]
        altre_testo = [i for i, sl in enumerate(slides)
                       if not sl.get("_colori_brand") and sl.get("sfondo") == "tinta_unita" and not sl.get("e_cta")
                       and i > 0 and not sl.get("_fondo_post") and not sl.get("_sezione")]
        if nere and altre_testo:
            log.info("Colori misti nel post (nere %s, altre %s): tolgo il nero del brand", nere, altre_testo)
            for i in nere:
                slides[i].pop("_colori_brand", None)
                slides[i]["_niente_colori_brand"] = True
                if i + 1 in failed:
                    failed.remove(i + 1)
            await asyncio.gather(*(one(i) for i in nere))
    return paths, sorted(failed)



def variante_copertina(path: Path, slide: dict) -> bool:
    """Gabriele 30/12: sui post riadattati la prima immagine deve essere SIMILE a quella di prima ma DIVERSA.
    Si prende la copertina già finita in italiano e il modello immagini rifà l'illustrazione con lo stesso soggetto,
    stile e colori ma con posa, inquadratura e dettagli diversi, lasciando il testo identico. Il controllo rilegge
    il testo: se è cambiato anche di una lettera, resta la copertina di prima."""
    if not config.OPENAI_API_KEY or (slide.get("sfondo") not in ("foto", "disegno")):
        return False
    try:
        orig = Image.open(path).convert("RGB")
        prompt = (
            "This is the cover slide of an Instagram carousel. Make a NEW VERSION of the picture that is clearly "
            "SIMILAR but DIFFERENT: same subject, same characters, same mood, same colors, same art or photo style, "
            "but a different pose, angle, framing or details, as if it were another shot of the same scene. "
            "ALL TEXT must stay EXACTLY the same: same words, same letters, same font, same color, same size, same "
            "position. Keep the logo in the corner exactly as it is. Text must not overlap faces or important "
            "parts. Same format, no borders.")
        nuova = _openai_edit(orig, prompt)
        if nuova is None:
            return False
        nuova = nuova.convert("RGB").resize(orig.size, Image.LANCZOS)
        ok, problemi = writer.check_slide(_jpeg(nuova), slide.get("testo") or "", "")
        if not ok:
            log.info("Copertina variata scartata: %s", problemi[:200])
            return False
        nuova.save(path, "JPEG", quality=95)
        return True
    except Exception:
        log.exception("Variante della copertina non fatta")
        return False
