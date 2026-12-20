"""Gabriele 20/12: storie "sempre con sfondo senza personaggi, e come unico personaggio il nostro avatar"; scelta:
"libreria fissa". Ogni pagina ha una libreria di sfondi vuoti (luoghi, niente persone) generati una volta sola:
finché ce ne sono meno di OBIETTIVO, a ogni serie se ne genera uno nuovo (~4 centesimi); poi si ruotano gratis.
L'avatar si mette sopra, ritagliato, solo sull'ultima slide."""
from __future__ import annotations

import base64
import io
import logging
import random
from pathlib import Path

from PIL import Image

from . import config, pagine

log = logging.getLogger(__name__)

OBIETTIVO = 20

STILE = {
    "attraiseduci": "dark noir, deep reds and warm gold lights, elegant and masculine, cinematic",
    "resetrelazionale": "melancholic night, dark brown and warm orange tones, rain, cinematic",
    "poteresociale": "dark luxurious, black and gold, power and status, cinematic",
    "ilpensatore": "moody, desaturated blue and grey, contemplative, cinematic",
    "amoreinfedele": "dark romantic, deep wine red and soft pink light, cinematic",
    "ascesamentale": "dark minimal, cold steel blue, discipline, cinematic",
}

LUOGHI = [
    "an empty elegant bar counter at night with a glass of whisky",
    "a rainy city street at night seen through a car windshield",
    "an empty hotel room with a big window over the city lights",
    "a dark wooden desk with an open notebook, a pen and a lamp",
    "an empty train station platform at night under the rain",
    "a phone face down on a dark table next to a glass of red wine",
    "an empty rooftop terrace over a city at dusk",
    "an empty leather armchair in a dim private library",
    "a window with raindrops and blurred city lights behind",
    "an empty restaurant table for two with a single candle",
    "a quiet empty street with wet cobblestones and warm street lamps",
    "an empty staircase in an old elegant palazzo",
    "a car interior at night, dashboard lights, empty seat",
    "an empty balcony with a view of the sea at night",
    "a chessboard on a dark table with dramatic light",
    "an empty gym at night with a single light on",
    "a red rose lying on a dark marble surface",
    "an empty cinema hall with red velvet seats",
    "a dark kitchen at night with only the city glow through the window",
    "a mirror in an empty dark corridor with warm light",
]


def cartella(slug: str) -> Path:
    return pagine._base_data() / "storie_sfondi_vuoti" / slug


def disponibili(slug: str) -> list[Path]:
    d = cartella(slug)
    return sorted(d.glob("*.jpg")) if d.exists() else []


def _genera(slug: str) -> Path | None:
    if not config.OPENAI_API_KEY:
        return None
    from openai import OpenAI
    from . import costi
    fatti = {p.stem.split("_")[0] for p in disponibili(slug)}
    liberi = [i for i in range(len(LUOGHI)) if f"{i:02d}" not in fatti] or list(range(len(LUOGHI)))
    i = random.choice(liberi)
    prompt = (f"Vertical photograph, {LUOGHI[i]}. Style: {STILE.get(slug, STILE['attraiseduci'])}. "
              "Absolutely NO people, no faces, no hands, no silhouettes, no text, no logos. "
              "Leave calm, dark areas where text can be written. Photorealistic, high detail.")
    try:
        costi.controlla("immagini_openai")
        cl = OpenAI(api_key=config.OPENAI_API_KEY, timeout=180, max_retries=1)
        resp = cl.images.generate(model=config.OPENAI_IMAGE_MODEL, prompt=prompt, size="1024x1536",
                                  quality="medium")
        costi.registra_openai(getattr(resp, "usage", None), "medium")
        data = resp.data[0].b64_json if resp.data else None
        if not data:
            return None
        im = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
        d = cartella(slug)
        d.mkdir(parents=True, exist_ok=True)
        import time
        p = d / f"{i:02d}_{int(time.time())}.jpg"
        im.save(p, "JPEG", quality=92)
        log.info("Sfondo vuoto nuovo per %s: %s (%d/%d)", slug, LUOGHI[i], len(disponibili(slug)), OBIETTIVO)
        return p
    except Exception as e:
        log.warning("Sfondo vuoto non generato: %s", e)
        return None


def scegli(slug: str, usati: list[str] | None = None) -> Path | None:
    """Uno sfondo vuoto della pagina: se la libreria non è completa se ne genera uno nuovo, altrimenti il meno
    recente fra quelli non usati nelle ultime serie."""
    tutti = disponibili(slug)
    if len(tutti) < OBIETTIVO:
        nuovo = _genera(slug)
        if nuovo:
            return nuovo
    if not tutti:
        return None
    usati = usati or []
    freschi = [p for p in tutti if p.name not in usati] or tutti
    return random.choice(freschi)
