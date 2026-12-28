"""Gabriele 26/12: "voglio analizzare i suoi ultimi 15 caroselli del tutto" (@convincimii).
/raccogli @pagina [n]: legge gli ultimi n caroselli di una pagina (anche non nostra) SOLO per studiarli:
slide (ridotte), descrizione e numeri finiscono in un'unica commit sul ramo "archivio", in studi/<pagina>/,
dove Claude li legge per l'analisi. Niente traduzione, niente pubblicazione: la regola "il bot lavora solo
con le nostre pagine" resta per i post."""
from __future__ import annotations

import base64
import io
import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from PIL import Image

from . import archivio, config, instagram

log = logging.getLogger(__name__)


def _riduci(b: bytes) -> bytes:
    im = Image.open(io.BytesIO(b)).convert("RGB")
    im.thumbnail((1080, 1350), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85)
    return out.getvalue()


def _commit(file: dict[str, bytes], messaggio: str) -> None:
    """Tutti i file in UNA commit (Git Data API): blob, albero, commit, ramo."""
    api, repo, h = archivio.API, config.GITHUB_REPO, archivio._h()
    with httpx.Client(timeout=120) as http:
        archivio._ramo(http)
        ref = http.get(f"{api}/repos/{repo}/git/ref/heads/{archivio.RAMO}", headers=h)
        ref.raise_for_status()
        base = ref.json()["object"]["sha"]
        base_tree = http.get(f"{api}/repos/{repo}/git/commits/{base}", headers=h).json()["tree"]["sha"]
        albero = []
        for path, dati in file.items():
            r = http.post(f"{api}/repos/{repo}/git/blobs", headers=h,
                          json={"content": base64.b64encode(dati).decode(), "encoding": "base64"})
            r.raise_for_status()
            albero.append({"path": path, "mode": "100644", "type": "blob", "sha": r.json()["sha"]})
        t = http.post(f"{api}/repos/{repo}/git/trees", headers=h, json={"base_tree": base_tree, "tree": albero})
        t.raise_for_status()
        c = http.post(f"{api}/repos/{repo}/git/commits", headers=h,
                      json={"message": messaggio, "tree": t.json()["sha"], "parents": [base]})
        c.raise_for_status()
        http.patch(f"{api}/repos/{repo}/git/refs/heads/{archivio.RAMO}", headers=h,
                   json={"sha": c.json()["sha"]}).raise_for_status()


def raccogli(handle: str, n: int = 15) -> tuple[int, int]:
    """Ultimi n caroselli di @handle sul ramo archivio. Restituisce (caroselli, slide)."""
    if not archivio.attivo():
        raise instagram.InstagramError("Manca il collegamento a GitHub (GITHUB_TOKEN/GITHUB_REPO su Render).")
    handle = handle.lower().lstrip("@").strip("/")
    letti = instagram.fetch_profiles([handle], per_page=max(n * 2, 30))
    caroselli = [p for p in letti if (p.owner or handle) == handle and p.kind.lower() == "sidecar"]
    caroselli.sort(key=lambda p: p.timestamp or "", reverse=True)
    caroselli = caroselli[:n]
    if not caroselli:
        raise instagram.InstagramError(f"Non ho trovato caroselli su @{handle} (profilo privato o nome sbagliato?).")
    return _salva(caroselli, f"studi/{handle}", handle)


# 28/12: i dialoghi che Gabriele ha mandato a Claude in chat. "/raccogli dialoghi" senza link scarica questi.
DIALOGHI_GABRIELE = [f"https://www.instagram.com/p/{c}/" for c in (
    "DV6NutrjH4e", "DV1P2hcgrOJ", "DVtzqadDvOy", "DVo_tNoDHz1", "DVmAbTjjEh9", "DVb-3-XjDCY", "DVbROoEDLLa",
    "DVYHXmSDI-B", "DVWyJJ_jpj4")]


def raccogli_link(urls: list[str], nome: str = "dialoghi") -> tuple[int, int]:
    """28/12: post scelti a mano (es. i dialoghi di Gabriele, migliori e peggiori) in studi/<nome>/."""
    if not archivio.attivo():
        raise instagram.InstagramError("Manca il collegamento a GitHub (GITHUB_TOKEN/GITHUB_REPO su Render).")
    posts = []
    for u in urls:
        try:
            posts.append(instagram.fetch_post(u.split("?")[0]))
        except instagram.InstagramError as e:
            log.warning("Post %s non letto: %s", u, e)
    if not posts:
        raise instagram.InstagramError("Non sono riuscito a leggere nessuno di questi post.")
    return _salva(posts, f"studi/{nome}", nome)


def _salva(caroselli, cartella: str, handle: str) -> tuple[int, int]:
    file: dict[str, bytes] = {}
    indice = []
    slide_tot = 0
    for i, p in enumerate(caroselli, 1):
        codice = p.url.rstrip("/").split("/")[-1]
        sub = f"{cartella}/{i:02d}_{codice}"
        try:
            imgs = instagram.download_images(p.image_urls)
        except instagram.InstagramError:
            imgs = []
        nomi = []
        for k, b in enumerate(imgs, 1):
            try:
                file[f"{sub}/{k:02d}.jpg"] = _riduci(b)
                nomi.append(f"{k:02d}.jpg")
            except Exception:
                log.warning("Slide %s/%d illeggibile", codice, k)
        slide_tot += len(nomi)
        scheda = {"url": p.url, "data": p.timestamp, "like": p.likes, "commenti": p.comments,
                  "salvataggi": p.salvataggi, "condivisioni": p.condivisioni, "slide_dichiarate": p.figli,
                  "slide": nomi, "descrizione": p.caption}
        file[f"{sub}/post.json"] = json.dumps(scheda, ensure_ascii=False, indent=1).encode()
        indice.append({k: v for k, v in scheda.items() if k != "descrizione"} | {"cartella": sub})
    file[f"{cartella}/indice.json"] = json.dumps(
        {"pagina": handle, "letto": datetime.now(ZoneInfo("Europe/Rome")).strftime("%Y-%m-%d %H:%M"),
         "caroselli": indice}, ensure_ascii=False, indent=1).encode()
    _commit(file, f"Studio: {len(caroselli)} post in {cartella}")
    log.info("Raccolta studio @%s: %d caroselli, %d slide", handle, len(caroselli), slide_tot)
    return len(caroselli), slide_tot
