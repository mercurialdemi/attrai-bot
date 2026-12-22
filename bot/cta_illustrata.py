"""Slide CTA illustrata per i post disegnati/fotografici con CTA a un manuale.

1. Gemini disegna la scena nello stile del post (uomo che mostra i manuali), con le copertine come
   rettangoli verdi pieni e senza nessuna scritta.
2. Il codice trova i rettangoli verdi e ci applica le copertine vere in prospettiva (nitide e identiche).
3. Il codice scrive i testi (titolo in stile fumetto con parole rosse, testo, chiusura) dentro riquadri bianchi.
Se qualcosa non riesce si torna alla CTA normale.
"""
from __future__ import annotations

import io
import logging
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config

log = logging.getLogger(__name__)

COVERS = config.ROOT / "assets" / "manuali"
COMIC = config.ROOT / "assets" / "fumetto_chewy.ttf"

# quali copertine mostrare per ogni CTA
BOOKS = {
    "attraiseduci": ["attraiseduci"],
    "potere-sociale": ["attraiseduci", "potere-sociale"],     # il bundle: si vedono tutti e due
    "friendzone": ["friendzone"],
    "abitudini": ["abitudini"],
    "perche-lei-ti-ha-lasciato": ["perche-lei-ti-ha-lasciato"],
    "potere-sociale-solo": ["potere-sociale"],                 # pagina Potere Sociale: il manuale da solo
    "bundle-attrazione-potere": ["attraiseduci", "potere-sociale"],
}


def _copertina(b: str):
    """13/12: se la pagina ha una sua versione della copertina (assets/manuali/<id>@<pagina>.png) usa quella."""
    from . import copertine, pagine
    scelta = copertine.copertina_salvata(b, pagine.corrente())      # caricata da Telegram ("copertina <id>")
    if scelta:
        return scelta
    alt = COVERS / f"{b}@{pagine.corrente()}.png"
    return alt if alt.exists() else COVERS / f"{b}.png"

PROMPT = (
    "Create a NEW vertical 4:5 illustration in EXACTLY the same art style, colors and rendering as the reference "
    "image (same kind of drawing, same lighting, same mood). Scene: a confident, well-dressed man, the kind of "
    "character that appears in the reference style, standing or sitting and proudly holding up {n} towards the "
    "viewer. The books are seen from the front, slightly tilted, really GRIPPED by the hands like a real book: "
    "fingers wrapped around the side edges and the thumbs resting ON the front cover near its outer edges, "
    "covering only a small part of the edge, never the middle (the 3D thickness will be added later, do not draw it). "
    "Each book's FRONT COVER must be a perfectly flat, solid, pure bright green (#00FF00) rectangle, "
    "with no texture and no drawing on it; only the thumbs may overlap it. "
    "The background is a stylish city/office setting in the same style. "
    "IMPORTANT: absolutely NO text, letters, numbers, logos or speech bubbles anywhere in the image. "
    "Keep the top 30% of the image and the bottom 16% of the image calm and simple (sky, wall or floor), "
    "because text will be added there later."
)


PROMPT_SEGUI = (
    "Create a NEW vertical 4:5 image in EXACTLY the same style, colors and rendering as the reference image "
    "(same kind of drawing or photo, same lighting, same mood, same kind of characters or setting). "
    "Scene: a confident, well-dressed man in a calm, powerful pose, in a setting coherent with the reference. "
    "IMPORTANT: absolutely NO text, letters, numbers, logos or speech bubbles anywhere in the image. "
    "Keep the top 30% and the bottom 20% of the image calm and simple, because text will be added there later."
)


def _al_pubblico(prompt: str) -> str:
    """Pagine che parlano alle donne (es. AmoreInfedele): nella slide CTA disegnata c'è una donna, non un uomo."""
    from . import writer
    pubblico = str(writer.load_brand().get("pubblico") or "").strip().lower()
    if not pubblico.startswith("donne"):
        return prompt
    return (prompt.replace("a confident, well-dressed man", "a confident, elegant woman")
            .replace("same man, same woman if present", "same woman, same man if present"))


SCHELETRO = (
    "the character from the SECOND reference image (our mascot): an elegant skeleton with a black hat with a red band, dark "
    "pinstripe three-piece suit, white shirt, red tie and red flower on the lapel, confident and slightly mocking "
    "attitude. Redraw him in the art style of the FIRST image, but keep him clearly recognizable (skull face, black "
    "hat with red band, suit, red tie). The FIRST image gives only the style, colors and setting; the SECOND image gives only the "
    "character (ignore any chess pieces or furniture in it). His hat is BLACK with a red band, as in the reference. He has exactly two arms and two bony hands. "
    "Everyone in the scene is elegantly and fully dressed; nothing suggestive"
)


def _personaggio(post: dict) -> Image.Image | None:
    """Il personaggio della pagina (AttraiSeduci: lo scheletro), se la pagina ne ha uno (brand: personaggio)
    e SOLO se nell'ultima slide del post originale c'è una persona o un personaggio (Gabriele 19/11)."""
    from . import writer
    # 24/11: prima guardava solo l'ultima slide, che nei caroselli è quasi sempre la CTA scritta dell'altra pagina,
    # così lo scheletro non usciva quasi mai. Ora basta che una slide del post (non la loro CTA) mostri una persona.
    slides = [sl for sl in (post.get("slides") or []) if not sl.get("e_cta")]
    if not any(sl.get("personaggio") for sl in slides):
        return None
    rel = str(writer.load_brand().get("personaggio") or "").strip()
    if not rel or not config.OPENAI_API_KEY:
        return None
    p = config.ROOT / rel
    try:
        return Image.open(p).convert("RGB") if p.exists() else None
    except OSError:
        return None


def personaggio_pagina() -> Image.Image | None:
    """Il personaggio della pagina, anche se nel post non ci sono persone (Gabriele 14/12: CTA sempre con lo
    scheletro)."""
    from . import writer
    rel = str(writer.load_brand().get("personaggio") or "").strip()
    if not rel or not config.OPENAI_API_KEY:
        return None
    p = config.ROOT / rel
    try:
        return Image.open(p).convert("RGB") if p.exists() else None
    except OSError:
        return None


def _descrizione_personaggio() -> tuple[str, bool]:
    """Descrizione del personaggio della pagina (brand: personaggio_descrizione); di default lo scheletro.
    Restituisce (descrizione, è_lo_scheletro)."""
    from . import writer
    d = str(writer.load_brand().get("personaggio_descrizione") or "").strip()
    if not d:
        return SCHELETRO, True
    return (f"the character from the SECOND reference image (our page mascot): {d}. Redraw this character in the "
            "art style of the FIRST image, but keep it clearly recognizable. The FIRST image gives only the style, "
            "colors and setting; the SECOND image gives only the character. Exactly two arms and two hands. "
            "Everyone in the scene is fully dressed; nothing suggestive"), False


def _con_personaggio(prompt: str) -> str:
    """Gabriele 19/11: se nel post c'è una persona, nella scena finale c'è il personaggio della pagina
    (AttraiSeduci lo scheletro; dal 26/11 anche Reset, Amore Infedele e Il Pensatore hanno il loro)."""
    desc, scheletro = _descrizione_personaggio()
    chi = "the only man in the scene is " if scheletro else "the main character in the scene is "
    prompt = prompt.replace("reference image", "first reference image", 1)   # prima, o finiva nella descrizione
    return (prompt.replace("a confident, well-dressed man, the kind of character that appears in the reference style",
                           desc)
            .replace("a confident, well-dressed man", desc)
            .replace("a confident, elegant woman", desc)
            .replace("same kind of characters and setting (same man, same woman if present, same place and light)",
                     "same setting and light of the first image (same woman if present); " + chi + desc))


def _genera(post: dict, ref: Image.Image, prompt: str) -> Image.Image | None:
    """Scena della CTA: con il personaggio della pagina (OpenAI con 2 riferimenti) oppure come prima."""
    from . import images
    pers = _personaggio(post)
    if pers is None and post.get("_cta_scheletro_sempre"):
        # 14/12: CTA sempre con lo scheletro, anche nei post senza persone: lo stile lo dà il personaggio stesso
        # (il quadro scuro di AttraiSeduci), non la slide di solo testo del post
        pers = personaggio_pagina()
        if pers is not None:
            ref = pers
    if pers is not None:
        log.info("CTA illustrata: scena con il personaggio della pagina")
        return images._openai_edit(ref, _con_personaggio(prompt), extra=[pers])
    return images._gemini_edit(ref, prompt)


def _green_quads(img: Image.Image, want: int) -> list[np.ndarray]:
    import cv2
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mask = ((g > 150) & (g - r > 70) & (g - b > 70)).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    H, W = mask.shape
    quads = []
    for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:want]:
        if cv2.contourArea(c) < W * H * 0.01:
            continue
        rect = cv2.minAreaRect(c)
        hull = cv2.convexHull(c)
        approx = cv2.approxPolyDP(hull, 0.03 * cv2.arcLength(hull, True), True)
        pts = approx.reshape(-1, 2) if len(approx) == 4 else cv2.boxPoints(rect)
        pts = np.array(pts, dtype=np.float32)
        s, d = pts.sum(axis=1), np.diff(pts, axis=1).ravel()
        ordered = np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]],
                           dtype=np.float32)          # alto-sx, alto-dx, basso-dx, basso-sx
        quads.append(ordered)
    quads.sort(key=lambda q: q[:, 0].mean())          # da sinistra a destra
    return quads, mask


def _book_face(cover: Image.Image) -> Image.Image:
    """La copertina come quella di un libro stampato: bordo scuro sottile, piega vicino al dorso,
    leggera lucentezza e ombra, così non sembra un rettangolo piatto incollato."""
    cov = cover.convert("RGB")
    W, H = cov.size
    a = np.asarray(cov).astype(np.float32)
    x = np.linspace(0, 1, W)[None, :, None]
    y = np.linspace(0, 1, H)[:, None, None]
    shade = 1.0 - 0.28 * np.clip(1 - x / 0.06, 0, 1)                 # zona del dorso più scura
    shade *= 1.0 - 0.10 * np.clip((x - 0.85) / 0.15, 0, 1)            # bordo esterno leggermente in ombra
    hinge = np.exp(-((x - 0.045) ** 2) / 0.00012) * 0.18               # piega della copertina rigida
    gloss = 0.10 * np.exp(-(((x - 0.30) - (y - 0.15) * 0.6) ** 2) / 0.02)   # riflesso diagonale
    a = a * (shade - hinge) + 255 * gloss
    a = np.clip(a, 0, 255).astype(np.uint8)
    img = Image.fromarray(a)
    d = ImageDraw.Draw(img)
    e = max(2, W // 120)
    d.rectangle((0, 0, W - 1, H - 1), outline=(25, 22, 20), width=e)   # bordo della copertina
    return img


def _draw_thickness(out: np.ndarray, q: np.ndarray) -> None:
    """Corpo del libro rigido sotto la copertina: ombra, blocco delle pagine a destra e sotto, dorso a sinistra."""
    import cv2
    tl, tr, br, bl = q
    wv, hv = tr - tl, bl - tl
    w, h = np.linalg.norm(wv), np.linalg.norm(hv)
    t = (wv / max(w, 1)) * w * 0.065 + (hv / max(h, 1)) * h * 0.045      # spessore verso destra e in basso
    # ombra morbida
    sh = np.zeros(out.shape[:2], np.uint8)
    cv2.fillConvexPoly(sh, (q + t * 2.2).astype(np.int32), 255)
    sh = cv2.GaussianBlur(sh, (0, 0), max(4, w * 0.03))
    out[:] = (out * (1 - 0.45 * sh[..., None] / 255.0)).astype(np.uint8)
    paper, dark, line = (205, 222, 232), (35, 30, 28), (150, 165, 175)        # BGR
    right = np.array([tr, tr + t, br + t, br], np.int32)
    bottom = np.array([bl, br, br + t, bl + t], np.int32)
    cv2.fillConvexPoly(out, right, paper)
    cv2.fillConvexPoly(out, bottom, paper)
    for k in range(1, 7):                                                     # righe delle pagine
        f = k / 7
        cv2.line(out, tuple((tr + t * f).astype(int)), tuple((br + t * f).astype(int)), line, 1, cv2.LINE_AA)
        cv2.line(out, tuple((bl + t * f).astype(int)), tuple((br + t * f).astype(int)), line, 1, cv2.LINE_AA)
    # copertina rigida che sporge un filo attorno alle pagine
    cv2.polylines(out, [np.array([tr + t, br + t, bl + t], np.int32)], False, dark, max(2, int(w * 0.012)),
                  cv2.LINE_AA)


def _paste_covers(img: Image.Image, quads: list[np.ndarray], covers: list[Path], mask: np.ndarray,
                  spessore: bool = True) -> Image.Image:
    import cv2
    out = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)
    orig = out.copy()
    H, W = out.shape[:2]
    # Gabriele 26/11 (post 190): il manuale non deve sembrare incollato sopra la mano. Le dita che nella scena
    # stanno DAVANTI al rettangolo verde (dentro la copertina ma non verdi) si rimettono sopra la copertina,
    # e attorno a loro si toglie lo spessore del libro, così la mano lo tiene davvero.
    oa = orig.astype(np.int16)
    verde = (oa[..., 1] > 120) & (oa[..., 1] - oa[..., 2] > 40) & (oa[..., 1] - oa[..., 0] > 40)
    davanti = np.zeros((H, W), np.uint8)
    intorno = np.zeros((H, W), np.uint8)
    for q in quads:
        qm = np.zeros((H, W), np.uint8)
        cv2.fillConvexPoly(qm, q.astype(np.int32), 255)
        dentro = cv2.erode(qm, np.ones((7, 7), np.uint8))
        occ = ((dentro > 0) & ~verde).astype(np.uint8) * 255
        occ = cv2.morphologyEx(occ, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        if cv2.countNonZero(occ) > 0.6 * cv2.countNonZero(dentro):
            continue                                   # non è una mano: meglio non toccare niente
        davanti |= occ
        lato = int(max(np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[3] - q[0])) * 0.15) + 3
        vicino = cv2.dilate(occ, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (lato, lato)))
        # fuori dalla copertina si rimette solo la continuazione delle dita (stesso colore), non lo sfondo
        if cv2.countNonZero(occ):
            col = orig[occ > 0].reshape(-1, 3).astype(np.int16)
            simile = (np.abs(oa - np.median(col, axis=0)).sum(axis=2) < 75)
            intorno |= ((vicino > 0) & (qm == 0) & simile).astype(np.uint8) * 255
    for q, cp in zip(quads, covers):
        if spessore:      # le immagini pronte hanno già il loro libro con lo spessore: niente pagine sopra le dita
            _draw_thickness(out, q)
        cov = cv2.cvtColor(np.asarray(_book_face(Image.open(cp))), cv2.COLOR_RGB2BGR)
        ch, cw = cov.shape[:2]
        src = np.array([[0, 0], [cw - 1, 0], [cw - 1, ch - 1], [0, ch - 1]], dtype=np.float32)
        M = cv2.getPerspectiveTransform(src, q)
        warped = cv2.warpPerspective(cov, M, (W, H), flags=cv2.INTER_LANCZOS4)
        m = np.zeros((H, W), np.uint8)
        cv2.fillConvexPoly(m, q.astype(np.int32), 255)
        out[m > 0] = warped[m > 0]
    # Gabriele 01/12: le dita possono stare sulla copertina, ma DAVANTI (realistiche), mai "stampate" nella copertina
    rimetti = (davanti > 0) | (intorno > 0)
    out[rimetti] = orig[rimetti]
    # dita "tinte di verde" dal riquadro verde (post Reset del 30/11: mani dell'angelo verdi): attorno ai libri
    # il verde che domina su rosso e blu si riporta neutro (despill), la pelle torna del suo colore
    zona = np.zeros((H, W), np.uint8)
    for q in quads:
        cv2.fillConvexPoly(zona, q.astype(np.int32), 255)
    lato_z = max(15, int(0.08 * max(H, W)))
    zona = cv2.dilate(zona, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (lato_z, lato_z)))
    b_, g_, r_ = out[..., 0].astype(np.int16), out[..., 1].astype(np.int16), out[..., 2].astype(np.int16)
    tetto = np.maximum(r_, b_)
    spill = (zona > 0) & (g_ - tetto > 18)
    if spill.any():
        out[..., 1][spill] = np.minimum(g_, tetto + 6)[spill].astype(np.uint8)
    # bordini verdi rimasti attorno alle copertine: si ricostruiscono
    a = out.astype(np.int16)
    left = ((a[..., 1] > 140) & (a[..., 1] - a[..., 2] > 60) & (a[..., 1] - a[..., 0] > 60)).astype(np.uint8) * 255
    if left.any():
        left = cv2.dilate(left, np.ones((3, 3), np.uint8), iterations=2)
        out = cv2.inpaint(out, left, 3, cv2.INPAINT_TELEA)
    return Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))


def _fit_font(draw, path: Path, text_lines: list[str], max_w: int, start: int, min_size: int = 18):
    size = start
    while size > min_size:
        f = ImageFont.truetype(str(path), size)
        if all(draw.textlength(t, font=f) <= max_w for t in text_lines):
            return f
        size -= 2
    return ImageFont.truetype(str(path), min_size)


def _wrap(draw, text: str, font, max_w: int) -> list[str]:
    out = []
    for para in text.split("\n"):
        words, line = para.split(), ""
        for w in words:
            t = (line + " " + w).strip()
            if not line or draw.textlength(t.replace("[[", "").replace("]]", ""), font=font) <= max_w:
                line = t
            else:
                out.append(line)
                line = w
        if line:
            out.append(line)
    return out


def _draw_rich(draw, x, y, line: str, font, color, red):
    """Riga con le parole tra [[ ]] in rosso."""
    hl = False
    for word in line.split(" "):
        start, end = word.startswith("[["), word.endswith("]]")
        clean = word.replace("[[", "").replace("]]", "")
        if start:
            hl = True
        draw.text((x, y), clean, font=font, fill=red if hl else color)
        x += draw.textlength(clean + " ", font=font)
        if end:
            hl = False


def _panel(img: Image.Image, box, radius: int):
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x0, y0, x1, y1 = box
    d.rounded_rectangle((x0 + 6, y0 + 8, x1 + 6, y1 + 8), radius, fill=(0, 0, 0, 90))      # ombra
    d.rounded_rectangle(box, radius, fill=(255, 255, 255, 242), outline=(20, 20, 20, 255), width=5)
    return Image.alpha_composite(img.convert("RGBA"), layer)


def _texts(img: Image.Image, text: str, font_path: Path = COMIC) -> Image.Image:
    """Titolo in alto, frase e chiusura in basso, in riquadri bianchi stile fumetto."""
    W, H = img.size
    paras = [p.strip() for p in text.split("\n\n") if p.strip()]
    if not paras:
        return img
    # dentro i riquadri il testo scorre su righe pari (gli "a capo" del testo lasciavano righe orfane)
    paras = [" ".join(p.split()) for p in paras]
    if len(paras) == 1:
        # un solo paragrafo finiva tutto nel riquadro in alto e lasciava vuoto il fondo (10/11): si divide
        # alla fine di una frase (o ai due punti) più vicina alla metà, la seconda parte va nel riquadro in basso
        import re as _re
        t = paras[0]
        tagli = [m.end() for m in _re.finditer(r"[.!?:](?=\s)", t)]
        if tagli:
            cut = min(tagli, key=lambda i: abs(i - len(t) * 0.5))
            if 0.2 * len(t) < cut < 0.85 * len(t):
                paras = [t[:cut].strip(), t[cut:].strip()]
    head = paras[0].upper()
    body = "\n".join(paras[1:-1]) if len(paras) > 2 else ""
    if Path(font_path) == COMIC:
        body = body.upper()                  # il lettering dei fumetti è sempre maiuscolo
    close = paras[-1].upper() if len(paras) > 1 else ""
    red = (205, 30, 30)
    margin = int(W * 0.065)
    inner = W - 2 * margin - int(W * 0.06)
    d = ImageDraw.Draw(img)
    # titolo (le parole tra [[ ]] in rosso; se non ce ne sono, l'ultima parola forte in rosso)
    if "[[" not in head:
        words = head.split()
        if len(words) > 2:
            head = " ".join(words[:-2] + ["[[" + " ".join(words[-2:]) + "]]"])
    # un solo font in tutta la slide: quello del post (lettering da fumetto nei post disegnati)
    MARKER = BODY = font_path
    fh = ImageFont.truetype(str(MARKER), int(W * 0.075))
    lines_h = _wrap(d, head, fh, inner)
    # il soggetto al centro deve restare visibile (segnalazione 5/11: "non coprire tutto il soggetto"):
    # riquadro in alto al massimo il 21% della slide, quello in basso al massimo il 29%; se il testo è lungo
    # si rimpicciolisce il carattere invece di allargare i riquadri
    max_top, max_bot = int(H * 0.21), int(H * 0.29)
    while fh.size > 30 and (len(lines_h) > 3 or int(fh.size * 1.12) * len(lines_h) + int(fh.size * 0.7) > max_top):
        fh = ImageFont.truetype(str(MARKER), fh.size - 2)
        lines_h = _wrap(d, head, fh, inner)
    lh = int(fh.size * 1.12)
    top_box = (margin, int(H * 0.035), W - margin, int(H * 0.035) + lh * len(lines_h) + int(fh.size * 0.7))
    img = _panel(img, top_box, 34)
    d = ImageDraw.Draw(img)
    y = top_box[1] + int(fh.size * 0.3)
    for ln in lines_h:
        w = d.textlength(ln.replace("[[", "").replace("]]", ""), font=fh)
        _draw_rich(d, (W - w) / 2, y, ln, fh, (15, 15, 15), red)
        y += lh
    # testo + chiusura in basso
    fb = ImageFont.truetype(str(BODY), int(W * 0.04))
    fc = ImageFont.truetype(str(MARKER), int(W * 0.058))
    min_b, min_c = int(W * 0.042), int(W * 0.046)   # mai sotto il minimo leggibile (01/12)
    while True:
        lines_b = _wrap(d, body, fb, inner) if body else []
        lines_c = _wrap(d, close, fc, inner) if close else []
        hb = int(fb.size * 1.25) * len(lines_b) + (int(fc.size * 1.15) * len(lines_c)) + int(W * 0.05)
        if hb <= max_bot or (fb.size <= min_b and fc.size <= min_c):
            break
        if fc.size > min_c and fc.size >= fb.size * 1.3:     # prima si riduce la chiusura rossa
            fc = ImageFont.truetype(str(MARKER), fc.size - 2)
        elif fb.size > min_b:
            fb = ImageFont.truetype(str(BODY), fb.size - 2)
        else:
            fc = ImageFont.truetype(str(MARKER), fc.size - 2)
    if lines_b or lines_c:
        bot_box = (margin, H - int(H * 0.035) - hb, W - margin, H - int(H * 0.035))
        img = _panel(img, bot_box, 34)
        d = ImageDraw.Draw(img)
        y = bot_box[1] + int(W * 0.025)
        for ln in lines_b:
            w = d.textlength(ln.replace("[[", "").replace("]]", ""), font=fb)
            _draw_rich(d, (W - w) / 2, y, ln, fb, (25, 25, 25), red)
            y += int(fb.size * 1.25)
        for ln in lines_c:
            w = d.textlength(ln.replace("[[", "").replace("]]", ""), font=fc)
            _draw_rich(d, (W - w) / 2, y, ln, fc, red, red)
            y += int(fc.size * 1.15)
    return img.convert("RGB")


SOTTO = (" COMPOSITION (very important): place the character and everything he/she holds entirely in the LOWER 58% "
         "of the image, fully visible and not cut by the frame. The UPPER 42% must be empty, calm background only "
         "(sky, wall, darkness, clouds), with no head, wings, hands, hat or objects reaching into it, because the "
         "text will be placed there and must not cover the character.")


def _texts_sopra(img: Image.Image, text: str, font_path: Path = COMIC) -> Image.Image:
    """Gabriele 26/11: se nell'ultima slide c'è il personaggio, la scritta non lo deve coprire. Tutto il testo
    (titolo, frase, chiusura) va in un solo riquadro nella parte alta, che il personaggio lascia libera."""
    W, H = img.size
    paras = [" ".join(p.split()) for p in text.split("\n\n") if p.strip()]
    if not paras:
        return img
    head = paras[0].upper()
    if "[[" not in head:
        words = head.split()
        if len(words) > 2:
            head = " ".join(words[:-2] + ["[[" + " ".join(words[-2:]) + "]]"])
    body = " ".join(paras[1:-1]) if len(paras) > 2 else ""
    close = paras[-1].upper() if len(paras) > 1 else ""
    red = (205, 30, 30)
    # margini larghi: anche se Instagram ritaglia un po' i lati, nessuna lettera si perde (Gabriele 30/11)
    margin = int(W * 0.07)
    inner = W - 2 * margin - int(W * 0.08)
    d = ImageDraw.Draw(img)
    max_h = int(H * 0.40)
    sh, sb, sc = int(W * 0.062), int(W * 0.036), int(W * 0.046)
    while True:
        fh = ImageFont.truetype(str(font_path), sh)
        fb = ImageFont.truetype(str(font_path), sb)
        fc = ImageFont.truetype(str(font_path), sc)
        lh_, lb_, lc_ = _wrap(d, head, fh, inner), (_wrap(d, body, fb, inner) if body else []), \
            (_wrap(d, close, fc, inner) if close else [])
        tot = (int(sh * 1.12) * len(lh_) + int(sb * 1.25) * len(lb_) + int(sc * 1.15) * len(lc_)
               + int(W * 0.03) * (bool(lb_) + bool(lc_)) + int(W * 0.05))
        if tot <= max_h or sb <= int(W * 0.042):
            break
        sh, sb, sc = max(int(W * 0.04), sh - 2), sb - 1, max(int(W * 0.03), sc - 2)
    box = (margin, int(H * 0.03), W - margin, int(H * 0.03) + tot)
    img = _panel(img, box, 34)
    d = ImageDraw.Draw(img)
    y = box[1] + int(W * 0.025)
    for lines, f, col, hl, step in ((lh_, fh, (15, 15, 15), red, 1.12), (lb_, fb, (25, 25, 25), red, 1.25),
                                    (lc_, fc, red, red, 1.15)):
        if not lines:
            continue
        for ln in lines:
            w = d.textlength(ln.replace("[[", "").replace("]]", ""), font=f)
            _draw_rich(d, (W - w) / 2, y, ln, f, col, hl)
            y += int(f.size * step)
        y += int(W * 0.03)
    return img.convert("RGB")


POCO_TESTO = 30   # parole (30 dal 10/12, CTA accorciata per lo scheletro): oltre, la CTA va su sfondo pieno senza immagine (Gabriele 03/12)


def poco_testo(text: str) -> bool:
    return len((text or "").replace("[[", "").replace("]]", "").split()) <= POCO_TESTO


def _texts_separati(img: Image.Image, text: str, font_path: Path, bg: tuple, accento: str,
                    col_testo: str = "#FFFFFF") -> Image.Image:
    """Gabriele 03/12: "o scrivi tanto e non ci metti l'immagine, o scrivi poco e ci metti l'immagine; se c'è
    l'immagine non deve essere coperta dalla scritta". Testo breve in alto sul colore pieno della pagina,
    sotto l'immagine intera (ridotta quanto serve, mai tagliata né coperta)."""
    W, H = img.size
    paras = [" ".join(p.split()) for p in text.split("\n\n") if p.strip()]
    head = (paras[0] if paras else "").upper()
    if head and "[[" not in head:
        words = head.split()
        if len(words) > 2:
            head = " ".join(words[:-2] + ["[[" + " ".join(words[-2:]) + "]]"])
    rest = " ".join(paras[1:])
    acc = tuple(int(accento.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    margin = int(W * 0.08)
    inner = W - 2 * margin
    canvas = Image.new("RGB", (W, H), tuple(bg))
    d = ImageDraw.Draw(canvas)
    from . import textslide
    minimo = int(W * textslide.MIN_CORPO)
    sh, sb = int(W * 0.064), int(W * 0.046)
    while True:
        fh = ImageFont.truetype(str(font_path), sh)
        fb = ImageFont.truetype(str(font_path), sb)
        lh_, lb_ = _wrap(d, head, fh, inner), (_wrap(d, rest, fb, inner) if rest else [])
        tot = int(sh * 1.12) * len(lh_) + int(sb * 1.28) * len(lb_) + (int(W * 0.03) if lb_ else 0)
        if tot <= int(H * 0.34) or sb <= minimo:
            break
        sh, sb = max(minimo + 6, sh - 2), max(minimo, sb - 1)
    y = int(H * 0.05)
    ct = tuple(int(col_testo.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    ct2 = tuple(min(255, c + 20) if sum(ct) > 380 else max(0, c + 30) for c in ct)
    for lines, f, col, step in ((lh_, fh, ct, 1.12), (lb_, fb, ct2, 1.28)):
        for ln in lines:
            w = d.textlength(ln.replace("[[", "").replace("]]", ""), font=f)
            _draw_rich(d, (W - w) / 2, y, ln, f, col, acc)
            y += int(f.size * step)
        y += int(W * 0.03)
    # l'immagine intera nello spazio che resta, con angoli arrotondati: nessuna scritta sopra
    top = y + int(H * 0.01)
    box_w, box_h = W - 2 * int(W * 0.05), H - top - int(H * 0.04)
    k = min(box_w / img.width, box_h / img.height)
    im = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=int(W * 0.035), fill=255)
    canvas.paste(im, ((W - im.width) // 2, top + (box_h - im.height) // 2), mask)
    return canvas


def _texts_testo_intero(img: Image.Image, text: str, font_path: Path, bg: tuple, accento: str,
                        col_testo: str = "#FFFFFF") -> Image.Image | None:
    """Gabriele 14/12: CTA sempre con lo scheletro e con il testo APPROVATO intero (mai riscritto). Il testo va in
    alto, in minuscolo normale, la frase col libro/chiusura nel colore d'accento; sotto lo scheletro intero.
    None se il testo non ci sta neanche al corpo minimo (allora si usa la CTA scritta)."""
    W, H = img.size
    righe = [" ".join(r.split()) for r in text.replace("[[", "").replace("]]", "").splitlines() if r.strip()]
    if not righe:
        return None
    acc = tuple(int(accento.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    ct = tuple(int(col_testo.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    margin = int(W * 0.06)
    inner = W - 2 * margin
    canvas = Image.new("RGB", (W, H), tuple(bg))
    d = ImageDraw.Draw(canvas)
    from . import textslide
    minimo = int(W * textslide.MIN_CORPO)
    size = int(W * 0.05)
    while True:
        f = ImageFont.truetype(str(font_path), size)
        blocchi = [_wrap(d, r, f, inner) for r in righe]
        tot = sum(int(size * 1.2) * len(b) for b in blocchi) + int(size * 0.4) * (len(blocchi) - 1)
        if tot <= int(H * 0.56):
            break
        if size <= minimo:
            return None
        size -= 2
    y = int(H * 0.05)
    for i, b in enumerate(blocchi):
        ultima = i == len(blocchi) - 1 and len(blocchi) > 1
        for ln in b:
            w = d.textlength(ln, font=f)
            d.text(((W - w) / 2, y), ln, font=f, fill=acc if ultima else ct)
            y += int(size * 1.2)
        y += int(size * 0.4)
    top = y + int(H * 0.01)
    box_w, box_h = W - 2 * int(W * 0.05), H - top - int(H * 0.04)
    if box_h < H * 0.42:
        return None                    # lo scheletro verrebbe troppo piccolo
    k = min(box_w / img.width, box_h / img.height)
    im = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=int(W * 0.035), fill=255)
    canvas.paste(im, ((W - im.width) // 2, top + (box_h - im.height) // 2), mask)
    return canvas


def entra_con_scheletro(post: dict, text: str) -> bool:
    """Il testo intero ci sta sopra lo scheletro (prova su una slide 4:5 finta, senza generare niente)."""
    finta = Image.new("RGB", (1080, 1350), (40, 40, 40))
    return _texts_testo_intero(finta, text, _post_font(post), (0, 0, 0), "#E5605A") is not None


def _post_font(post: dict) -> Path:
    from . import textslide
    blocks = [b for sl in post.get("slides", []) for b in (sl.get("blocchi") or [])]
    if any(b.get("carattere") == "fumetto" for b in blocks):
        # niente lettering da fumetto (Chewy) nella CTA: Gabriele l'ha bocciato più volte ("non è bello").
        # Un bastoni pulito e pesante si legge meglio sopra il disegno.
        return config.ROOT / "assets" / "montserrat_bold.ttf"
    w = post.get("_peso_testo") or ""
    if w:
        base, _, fam = w.partition("_")
        key = "bold" + ("_" + fam if fam else "")
        if key in textslide.FONTS and textslide.FONTS[key].exists():
            return textslide.FONTS[key]
    cars = [b.get("carattere") for b in blocks]
    for c in ("titolo", "stretto"):
        if c in cars:
            return textslide.FONTS[c]
    return textslide.FONTS["bold"]


# ---------------------------------------------------------------- libreria di Gabriele (14/12)
# Immagini pronte dello scheletro con un libro VERDE in mano (fatte con ChatGPT): il bot incolla la copertina del
# manuale giusto sul verde e scrive la CTA nel nero in alto. Costo zero, stesso stile ogni volta, a rotazione.
# File: assets/cta_libri/<pagina>/libro1_NN.png (un libro) e libro2_NN.png (due libri, per i bundle).
SEGUI_LIBRI = {"attraiseduci": ["attraiseduci", "friendzone"]}   # CTA "segui": i manuali della pagina a turno


def _libreria(n_libri: int) -> list[Path]:
    from . import pagine
    d = config.ROOT / "assets" / "cta_libri" / pagine.corrente()
    return sorted(d.glob(f"libro{n_libri}_*.png")) + sorted(d.glob(f"libro{n_libri}_*.jpg")) if d.exists() else []


def _turno(chiave: str, n: int) -> int:
    """Indice a rotazione (mai lo stesso due volte di fila) salvato per pagina."""
    import json
    from . import pagine
    f = pagine._base_data() / "cta_libri_turno.json"
    try:
        st = json.loads(f.read_text())
    except Exception:
        st = {}
    i = (int(st.get(chiave, -1)) + 1) % max(1, n)
    st[chiave] = i
    try:
        f.write_text(json.dumps(st))
    except OSError:
        pass
    return i


def _testo_sul_nero(img: Image.Image, text: str, font_path: Path, accento: str, col_testo: str) -> Image.Image | None:
    """CTA scritta nel nero in alto dell'immagine (come le frasi), senza riquadri. Ultimo paragrafo nel colore
    d'accento. None se non ci sta neanche al corpo minimo."""
    W, H = img.size
    g = np.asarray(img.convert("L")).astype(np.int16)
    scure = np.percentile(g, 99, axis=1) < 45
    nero = 0
    while nero < H and scure[nero]:
        nero += 1
    spazio = max(nero, int(H * 0.30)) - int(H * 0.05)
    righe = [" ".join(r.split()) for r in text.replace("[[", "").replace("]]", "").split("\n\n") if r.strip()]
    righe = [r for blocco in righe for r in [blocco]]
    if not righe:
        return None
    acc = tuple(int(accento.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    ct = tuple(int(col_testo.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    out = img.convert("RGB").copy()
    d = ImageDraw.Draw(out)
    from . import textslide
    minimo = int(W * textslide.MIN_CORPO)
    inner = W - 2 * int(W * 0.07)
    size = int(W * 0.052)
    while True:
        f = ImageFont.truetype(str(font_path), size)
        blocchi = []
        for r in righe:            # niente parola sola sull'ultima riga ("due."): si restringe un po' la riga
            b = _wrap(d, r, f, inner)
            for k in (0.92, 0.85, 0.78):
                if len(b) < 2 or len(b[-1].split()) > 1:
                    break
                b2 = _wrap(d, r, f, int(inner * k))
                if len(b2) == len(b):
                    b = b2
            blocchi.append(b)
        tot = sum(int(size * 1.22) * len(b) for b in blocchi) + int(size * 0.5) * (len(blocchi) - 1)
        if tot <= spazio:
            break
        if size <= minimo:
            return None
        size -= 2
    y = int(H * 0.04) + max(0, (spazio - tot) // 2)
    if y + tot > nero:          # il testo scende sulla scena: si scurisce la parte alta con una sfumatura
        fine = min(H, y + tot + int(H * 0.06))
        vel = Image.new("L", (1, fine), 0)
        for yy in range(fine):
            vel.putpixel((0, yy), 235 if yy < nero else int(235 * max(0.0, 1 - (yy - nero) / max(1, fine - nero))))
        nero_img = Image.new("RGB", (W, fine), (0, 0, 0))
        out.paste(nero_img, (0, 0), vel.resize((W, fine)))
        d = ImageDraw.Draw(out)
    for i, b in enumerate(blocchi):
        ultima = i == len(blocchi) - 1 and len(blocchi) > 1
        for ln in b:
            w = d.textlength(ln, font=f)
            d.text(((W - w) / 2, y), ln, font=f, fill=acc if ultima else ct)
            y += int(size * 1.22)
        y += int(size * 0.5)
    return out


def _incolla_chroma(img: Image.Image, quads: list[np.ndarray], covers: list[Path]) -> Image.Image:
    """Come un green screen: la copertina sostituisce SOLO i pixel verdi (con i bordi sfumati). Tutto ciò che non è
    verde (dita, pollici, ombre della mano) resta com'è, quindi nessuna linea dritta attraversa le dita."""
    import cv2
    a = np.asarray(img.convert("RGB")).astype(np.float32)
    H, W = a.shape[:2]
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    verdezza = g - np.maximum(r, b)                       # quanto il pixel è "verde schermo"
    alpha = np.clip((verdezza - 25) / 70.0, 0, 1)         # 0 = niente verde, 1 = verde pieno; in mezzo i bordi
    out = a.copy()
    for q, cp in zip(quads, covers):
        cov = np.asarray(_book_face(Image.open(cp))).astype(np.float32)
        ch, cw = cov.shape[:2]
        # la copertina si allarga di un filo oltre il contorno, così i bordi sfumati del verde hanno sotto la copertina
        c = q.mean(axis=0)
        qq = (c + (q - c) * 1.015).astype(np.float32)
        src = np.array([[0, 0], [cw - 1, 0], [cw - 1, ch - 1], [0, ch - 1]], dtype=np.float32)
        M = cv2.getPerspectiveTransform(src, qq)
        warped = cv2.warpPerspective(cov, M, (W, H), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE)
        zona = np.zeros((H, W), np.uint8)
        cv2.fillConvexPoly(zona, cv2.convexHull(qq.astype(np.int32)), 255)
        zona = cv2.dilate(zona, np.ones((9, 9), np.uint8)) > 0
        al = (alpha * zona)[..., None]
        out = out * (1 - al) + warped * al
    # despill: i pixel di confine (dita, bordo del libro) non restano tinti di verde
    o = out
    tetto = np.maximum(o[..., 0], o[..., 2])
    spill = (alpha > 0) & (alpha < 1) | ((o[..., 1] - tetto) > 15)
    o[..., 1] = np.where(spill, np.minimum(o[..., 1], tetto + 4), o[..., 1])
    return Image.fromarray(np.clip(o, 0, 255).astype(np.uint8))


def da_libreria(post: dict, jdir: Path, books: list[Path], text: str) -> tuple[Path, dict] | None:
    """Slide CTA da un'immagine pronta della libreria, con la copertina vera sul libro verde."""
    from . import images, pagine
    if not books:
        return None
    imm = _libreria(len(books))
    if not imm:
        return None
    src = imm[_turno(f"libro{len(books)}", len(imm))]
    img = Image.open(src).convert("RGB")
    W, H = 1080, 1350
    k = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
    x0, y0 = (img.width - W) // 2, img.height - H
    img = img.crop((x0, y0, x0 + W, y0 + H))
    quads, mask = _green_quads(img, len(books))
    if len(quads) != len(books):
        log.warning("CTA libreria: %s libri verdi trovati in %s (servivano %s)", len(quads), src.name, len(books))
        return None
    img = _incolla_chroma(img, quads, books)
    bg = img.copy()
    from .pipeline import _colori_cta
    _sf, col_testo, accento = _colori_cta(post)
    lum = lambda c: 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]
    if lum(tuple(int(col_testo.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))) < 128:
        col_testo = "#F4EAD2"                 # sul nero il testo è sempre chiaro
    fin = _testo_sul_nero(img, text, _post_font(post), accento, col_testo)
    if fin is None:
        log.info("CTA libreria: il testo non ci sta nel nero di %s", src.name)
        return None
    out = jdir / "cta_illustrata.jpg"
    fin.save(out, "JPEG", quality=95, subsampling=0)
    bg.save(jdir / "sfondo_cta_illustrata.jpg", "JPEG", quality=95)
    log.info("CTA dalla libreria: %s, copertine %s", src.name, [b.name for b in books])
    info = {"numero": 0, "testo": text.replace("[[", "").replace("]]", ""), "testo_originale": "",
            "watermark_originale": "", "e_cta": True, "da_modificare": False, "_via": "cta-libreria",
            "_canva": {"tipo": "immagine"}}
    return out, info


def da_scena(post: dict, jdir: Path, text: str) -> tuple[Path, dict] | None:
    """CTA "segui la pagina": una scena con lo scheletro (sfondi delle frasi), testo nel nero in alto. Costo zero."""
    from . import frasi
    scene = frasi.sfondi_libreria()
    if not scene:
        return None
    src = scene[_turno("scena_segui", len(scene))]
    img = Image.open(src).convert("RGB")
    W, H = 1080, 1350
    img = img.resize((W, round(img.height * W / img.width)), Image.LANCZOS)
    if img.height >= H:
        # 17/12: ancorata in basso il nero spariva e il testo finiva sulla testa dello scheletro: si tiene sopra
        # abbastanza nero per il testo (fino al 42% dell'altezza), poi la scena
        g = np.asarray(img.convert("L")).astype(np.int16)
        scure = np.percentile(g, 99, axis=1) < 45
        nero = 0
        while nero < len(scure) and scure[nero]:
            nero += 1
        top = max(0, min(nero - int(H * 0.42), img.height - H))
        img = img.crop((0, top, W, top + H))
    else:
        img = img.resize((W, H), Image.LANCZOS)
    from .pipeline import _colori_cta
    _sf, col_testo, accento = _colori_cta(post)
    lum = lambda c: 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]
    if lum(tuple(int(col_testo.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))) < 128:
        col_testo = "#F4EAD2"
    fin = _testo_sul_nero(img, text, _post_font(post), accento, col_testo)
    if fin is None:
        return None
    out = jdir / "cta_illustrata.jpg"
    fin.save(out, "JPEG", quality=95, subsampling=0)
    img.save(jdir / "sfondo_cta_illustrata.jpg", "JPEG", quality=95)
    log.info("CTA segui su scena: %s", src.name)
    info = {"numero": 0, "testo": text.replace("[[", "").replace("]]", ""), "testo_originale": "",
            "watermark_originale": "", "e_cta": True, "da_modificare": False, "_via": "cta-scena",
            "_canva": {"tipo": "immagine"}}
    return out, info


def make(post: dict, originals: list[bytes], jdir: Path, intero: bool = False) -> tuple[Path, dict] | None:
    """`intero` (Gabriele 14/12): CTA approvata da mettere con lo scheletro parola per parola, mai accorciata."""
    cta = post.get("cta") or {}
    books = []
    if cta.get("tipo") == "manuale":
        books = [_copertina(b) for b in BOOKS.get(cta.get("manuale") or "", [])]
        if not books or not all(b.exists() for b in books):
            return None
    text = (post.get("_testo_cta_finale") or "").strip()
    # 14/12, Gabriele: prima le immagini pronte (scheletro con il libro), a rotazione e a costo zero
    if text:
        from . import pagine
        # Gabriele 15/12: dove NON vendiamo il manuale (segui la pagina) niente scheletro col libro: si usa una
        # delle sue scene con lo scheletro (gli sfondi delle frasi), a rotazione
        libri = books if cta.get("tipo") == "manuale" else []
        pronta = da_libreria(post, jdir, libri, text) if libri else (
            da_scena(post, jdir, text) if cta.get("tipo") != "manuale" else None)
        if pronta:
            return pronta
    if intero and text and (config.GEMINI_API_KEY or config.OPENAI_API_KEY):
        pass
    elif text and not poco_testo(text) and _personaggio(post) is not None:
        # Gabriele 10/12: con lo scheletro la scritta non copre mai il volto -> CTA accorciata, testo sopra,
        # immagine intera sotto
        from . import writer
        breve = writer.cta_breve(text, cta)
        if poco_testo(breve):
            text = breve
            post["_testo_cta_finale"] = breve
    if not text or not (config.GEMINI_API_KEY or config.OPENAI_API_KEY) or (not intero and not poco_testo(text)):
        return None                       # tanto testo -> niente immagine: CTA su sfondo pieno
    from . import images
    ref = Image.open(io.BytesIO(originals[0])).convert("RGB")
    n = "one book" if len(books) == 1 else f"{len(books)} books, one in each hand"
    prompt = _al_pubblico(PROMPT.format(n=n) if books else PROMPT_SEGUI)
    # Gabriele 01/12: su tutte le pagine, se nell'ultima slide c'è un personaggio le scritte non lo coprono mai
    con_pers = True
    if con_pers:
        prompt = (prompt.replace("Keep the top 30% of the image and the bottom 16% of the image calm and simple (sky, "
                                 "wall or floor), because text will be added there later.", "")
                  .replace("Keep the top 30% and the bottom 20% of the image calm and simple, because text will be "
                           "added there later.", "") + " The character and everything he/she holds must be fully visible, never "
                  "cut by the frame. No text in the image.")
    for attempt in range(2):
        try:
            gen = _genera(post, ref, prompt)
        except Exception as e:
            log.warning("CTA illustrata: Gemini non ha risposto (%s)", e)
            gen = None
        if gen is None:
            continue
        size = images.output_size(ref)
        gen = images._fit(gen, size)
        if books:
            quads, mask = _green_quads(gen, len(books))
            if len(quads) != len(books):
                log.info("CTA illustrata: trovati %s libri su %s, riprovo", len(quads), len(books))
                continue
            img = _paste_covers(gen, quads, books, mask)
        else:
            img = gen
        bg = img.copy()
        from .pipeline import _colori_cta
        sfondo, col_testo, accento = _colori_cta(post)        # stesso fondo del post (Gabriele 09/12)
        if intero:
            img = _texts_testo_intero(img, text, _post_font(post), sfondo, accento, col_testo)
            if img is None:
                log.info("CTA con lo scheletro: il testo intero non ci sta, uso la CTA scritta")
                return None
        else:
            img = _texts_separati(img, text, _post_font(post), sfondo, accento, col_testo)
        out = jdir / "cta_illustrata.jpg"
        img.save(out, "JPEG", quality=95, subsampling=0)
        bgp = jdir / "sfondo_cta_illustrata.jpg"
        bg.save(bgp, "JPEG", quality=95)
        info = {"numero": 0, "testo": text.replace("[[", "").replace("]]", ""), "testo_originale": "",
                "watermark_originale": "", "e_cta": True, "da_modificare": False, "_via": "cta-illustrata",
                "_canva": {"tipo": "immagine"}}
        return out, info
    return None


# ---------------------------------------------------------------- stile "alone" (come @convincimii)

def _flat_cover(cover: Path, h: int) -> Image.Image:
    """Copertina vera, dritta, con un filo d'ombra: per lo stile con la casella."""
    c = Image.open(cover).convert("RGBA")
    w = int(c.width * h / c.height)
    c = c.resize((w, h), Image.LANCZOS)
    sh = Image.new("RGBA", (w + 24, h + 24), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((12, 16, w + 12, h + 20), 8, fill=(0, 0, 0, 140))
    sh = sh.filter(ImageFilter.GaussianBlur(7))
    sh.alpha_composite(c, (6, 6))
    return sh


def alone(bg: Image.Image, text: str, font_path: Path, covers: list[Path] | None = None,
          hl=(229, 96, 90)) -> Image.Image:
    """L'immagine del post resta visibile; davanti, una casella scura semitrasparente con angoli arrotondati
    e il testo della CTA in bianco, centrato. Se c'è un manuale, le copertine vere sotto la casella."""
    img = bg.convert("RGBA")
    W, H = img.size
    covers = [c for c in (covers or []) if Path(c).exists()]
    paras = [p.strip() for p in text.split("\n\n") if p.strip()] or [text.strip()]
    flat = "\n".join(p.replace("\n", " ") for p in paras)
    if Path(font_path) == COMIC:
        flat = flat.upper()
    d = ImageDraw.Draw(img)
    pad = int(W * 0.06)
    box_w = int(W * 0.84)
    inner = box_w - 2 * pad
    cov_h = int(H * 0.2) if covers else 0
    max_h = int(H * (0.62 if covers else 0.8))
    size = int(W * 0.052)
    while True:
        f = ImageFont.truetype(str(font_path), size)
        lines = _wrap(d, flat, f, inner)
        lh = int(size * 1.28)
        th = lh * len(lines)
        if th + 2 * pad <= max_h or size <= 24:
            break
        size -= 2
    box_h = th + 2 * pad
    gap = int(H * 0.03) if covers else 0
    top = (H - (box_h + gap + cov_h)) // 2
    x0 = (W - box_w) // 2
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle((x0, top, x0 + box_w, top + box_h), int(W * 0.045),
                                            fill=(12, 12, 12, 195))
    img = Image.alpha_composite(img, layer)
    d = ImageDraw.Draw(img)
    y = top + pad - int(size * 0.1)
    for ln in lines:
        w = d.textlength(ln.replace("[[", "").replace("]]", ""), font=f)
        _draw_rich(d, (W - w) / 2, y, ln, f, (255, 255, 255), hl)
        y += lh
    if covers:
        cs = [_flat_cover(c, cov_h) for c in covers]
        tot = sum(c.width for c in cs) + int(W * 0.04) * (len(cs) - 1)
        x = (W - tot) // 2
        yc = top + box_h + gap - 6
        for c in cs:
            img.alpha_composite(c, (x, yc))
            x += c.width + int(W * 0.04)
    return img.convert("RGB")


def _post_background(post: dict, originals_dir: Path) -> Image.Image | None:
    """Sfondo per lo stile 'alone': l'immagine ripulita (senza scritte) di una slide del post."""
    slides = post.get("slides", [])
    cands = [i for i, sl in enumerate(slides)
             if (sl.get("_canva") or {}).get("sfondo") and Path(sl["_canva"]["sfondo"]).exists()
             and not sl.get("e_cta")]
    cands = [i for i in cands if i != 0] or cands
    if not cands:
        return None
    return Image.open(slides[cands[-1]]["_canva"]["sfondo"]).convert("RGB")


PROMPT_SCENA = (
    "Create a NEW vertical 4:5 illustration in EXACTLY the same art style, colors and rendering as the reference "
    "image, with the same kind of characters and setting (same man, same woman if present, same place and light). "
    "A quiet, evocative moment of the same story, no one talking. "
    "IMPORTANT: absolutely NO speech bubbles, NO balloons, NO captions, NO text, letters, numbers or logos "
    "anywhere in the image. The center of the image will be covered by a dark text box, so keep the faces and "
    "the main subjects visible around it."
)


def _is_comic(post: dict) -> bool:
    return any(b.get("carattere") == "fumetto" for sl in post.get("slides", []) for b in (sl.get("blocchi") or [])) \
        or any(sl.get("sfondo") == "disegno" for sl in post.get("slides", []))


def make_alone(post: dict, jdir: Path) -> tuple[Path, dict] | None:
    """CTA stile 'alone': un'immagine nello stile del post SENZA nuvolette né scritte (nessuno che parla dietro
    la casella), con davanti la casella scura semitrasparente e le copertine vere.
    Fumetti e disegni: la scena si rigenera senza nuvolette. Foto: si usa lo sfondo già ripulito del post."""
    text = (post.get("_testo_cta_finale") or "").strip()
    if not text:
        return None
    bg = None
    op = jdir / "originali" / "01.jpg"
    if _is_comic(post) or _post_background(post, jdir / "originali") is None:
        if not op.exists() or not (config.GEMINI_API_KEY or config.OPENAI_API_KEY):
            return None
        from . import images
        ref = Image.open(op).convert("RGB")
        for _ in range(2):
            try:
                gen = _genera({**post, "slides": []}, ref, _al_pubblico(PROMPT_SCENA))
            except Exception as e:
                log.warning("CTA casella: scena non generata (%s)", e)
                gen = None
            if gen is not None:
                bg = images._fit(gen, images.output_size(ref))
                break
        if bg is None and _personaggio(post) is not None:
            log.info("CTA casella: scena con lo scheletro non riuscita, uso lo sfondo del post")
            bg = _post_background(post, jdir / "originali")
    else:
        bg = _post_background(post, jdir / "originali")
    if bg is None:
        return None
    cta = post.get("cta") or {}
    books = [_copertina(b) for b in BOOKS.get(cta.get("manuale") or "", [])] if cta.get("tipo") == "manuale" else []
    img = alone(bg, text, _post_font(post), books)
    out = jdir / "cta_alone.jpg"
    img.save(out, "JPEG", quality=95, subsampling=0)
    info = {"numero": 0, "testo": text.replace("[[", "").replace("]]", ""), "testo_originale": "",
            "watermark_originale": "", "e_cta": True, "da_modificare": False, "_via": "cta-alone",
            "_canva": {"tipo": "immagine"}}
    return out, info


def next_style() -> str:
    """Alterna i due stili di CTA illustrata da un post all'altro: 'libri' (uomo con i manuali) e 'alone'."""
    p = config.DATA_DIR / "cta_turno.txt"
    try:
        last = p.read_text().strip()
    except OSError:
        last = ""
    cur = "alone" if last == "libri" else "libri"
    try:
        p.write_text(cur)
    except OSError:
        pass
    return cur
