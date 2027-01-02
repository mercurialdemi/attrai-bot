"""Archivio dei post (Gabriele 01/12): ogni post completo che il bot consegna finisce nell'archivio web, una
griglia per pagina con slide, descrizione e stato "pubblicato".

Niente spazio nuovo da pagare: le slide restano su Telegram (il bot le ha appena mandate come file, a qualità
piena: si salvano i loro file_id) e la scheda del post (testi, CTA, file_id) va su GitHub, nel ramo "archivio",
in archivio/<pagina>/<job>.json. Il sito (web/archivio_app.py) legge da lì.
"""
from __future__ import annotations

import base64
import json
import logging
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from . import config, pagine

log = logging.getLogger(__name__)
API = "https://api.github.com"
RAMO = "archivio"


def attivo() -> bool:
    return bool(config.GITHUB_TOKEN and config.GITHUB_REPO)


def _h() -> dict:
    return {"Authorization": f"Bearer {config.GITHUB_TOKEN}", "Accept": "application/vnd.github+json"}


def _ramo(http: httpx.Client) -> None:
    r = http.get(f"{API}/repos/{config.GITHUB_REPO}/git/ref/heads/{RAMO}", headers=_h())
    if r.status_code == 200:
        return
    main = http.get(f"{API}/repos/{config.GITHUB_REPO}/git/ref/heads/main", headers=_h()).json()
    http.post(f"{API}/repos/{config.GITHUB_REPO}/git/refs", headers=_h(),
              json={"ref": f"refs/heads/{RAMO}", "sha": main["object"]["sha"]}).raise_for_status()


_SCRITTURA = threading.Lock()


def scrivi(http: httpx.Client, path: str, data: dict, messaggio: str) -> None:
    """Gabriele 17/12: 10 recensioni mandate insieme, 9 perse per '409 Conflict' (GitHub rifiuta due commit nello
    stesso istante sullo stesso ramo). Ora si scrive una cosa alla volta e, se GitHub dice conflitto, si riprova."""
    import time
    with _SCRITTURA:
        for tentativo in range(6):
            try:
                _scrivi(http, path, data, messaggio)
                return
            except httpx.HTTPStatusError as e:
                if e.response.status_code not in (409, 422, 500, 502, 503) or tentativo == 5:
                    raise
                time.sleep(1.5 * (tentativo + 1))


def _scrivi(http: httpx.Client, path: str, data: dict, messaggio: str) -> None:
    url = f"{API}/repos/{config.GITHUB_REPO}/contents/{path}"
    r = http.get(url, headers=_h(), params={"ref": RAMO})
    body = {"message": messaggio, "branch": RAMO,
            "content": base64.b64encode(json.dumps(data, ensure_ascii=False, indent=1).encode()).decode()}
    if r.status_code == 200:
        vecchio = json.loads(base64.b64decode(r.json()["content"]))
        data.setdefault("pubblicato", vecchio.get("pubblicato", False))   # un nuovo invio non toglie la spunta
        body["content"] = base64.b64encode(json.dumps(data, ensure_ascii=False, indent=1).encode()).decode()
        body["sha"] = r.json()["sha"]
    http.put(url, headers=_h(), json=body).raise_for_status()


def _titolo(post: dict) -> str:
    for sl in post.get("slides") or []:
        t = " ".join((sl.get("testo") or "").split())
        if t:
            return t[:90]
    return (post.get("descrizione") or "Post").split("\n")[0][:90]


def registra(job_id, post: dict, messaggi: list, canva=None, genere: str = "post") -> None:
    """Da chiamare dopo l'invio di un post completo (o di una serie di storie, genere="storie"): `messaggi` sono i
    messaggi Telegram delle slide (documenti)."""
    if not attivo():
        return
    slide, ids, chat = [], [], None
    for m in messaggi:
        doc = getattr(m, "document", None)
        if not doc:
            continue
        thumb = getattr(doc, "thumbnail", None) or getattr(doc, "thumb", None)
        slide.append({"file": doc.file_id, "anteprima": thumb.file_id if thumb else doc.file_id,
                      "nome": doc.file_name or ""})
        ids.append(getattr(m, "message_id", None))
        chat = chat or getattr(m, "chat_id", None)
    if not slide:
        return
    slug = pagine.corrente()
    cta = post.get("cta") or {}
    scheda = {
        "job": job_id, "pagina": slug, "genere": genere,
        "data": datetime.now(ZoneInfo("Europe/Rome")).strftime("%Y-%m-%d %H:%M"),
        "titolo": post.get("_titolo") or _titolo(post),
        "descrizione": post.get("descrizione") or "",
        "cta": {"tipo": cta.get("tipo") or "", "manuale": cta.get("manuale") or "", "frase": cta.get("frase") or ""},
        "slide": slide,
        "canva": getattr(getattr(canva, "document", None), "file_id", None),
        "fonte": post.get("_url") or post.get("url") or "",
    }
    if chat and all(ids):   # dove stanno le slide su Telegram: se Gabriele cancella il post, esce dall'archivio
        scheda["tg"] = {"chat": chat, "msg": ids}
    if genere == "storie":   # sezione storie divisa in vendita / didattiche (Gabriele 01/12)
        scheda["categoria"] = "vendita" if (cta.get("tipo") or "") in ("vendita", "lancio") else "didattica"

    def lavoro():
        try:
            with httpx.Client(timeout=30) as http:
                _ramo(http)
                scrivi(http, f"archivio/{slug}/{job_id}.json", scheda, f"Archivio: {slug} {genere} {job_id}")
            log.info("Post %s (%s) nell'archivio", job_id, slug)
        except Exception as e:
            log.warning("Archivio: post %s non salvato (%s)", job_id, e)

    threading.Thread(target=lavoro, daemon=True).start()


def aggiorna(job_id, post: dict, nuove: dict, solo_testo: bool = False) -> None:
    """Gabriele 05/12: "se rifaccio fare un post, nell'archivio non ci deve essere più la slide vecchia ma quella
    nuova". Dopo una correzione la scheda del post si aggiorna: le slide rifatte prendono il posto delle vecchie
    (stessa posizione) e la descrizione diventa quella nuova."""
    if not attivo():
        return
    cambi, nuovi_id = {}, {}
    for n, m in (nuove or {}).items():
        doc = getattr(m, "document", None)
        if doc:
            if getattr(m, "message_id", None):
                nuovi_id[int(n)] = m.message_id
            thumb = getattr(doc, "thumbnail", None) or getattr(doc, "thumb", None)
            cambi[int(n)] = {"file": doc.file_id, "anteprima": thumb.file_id if thumb else doc.file_id,
                             "nome": doc.file_name or ""}
    if not cambi and not solo_testo:
        return
    slug = pagine.corrente()

    def lavoro():
        try:
            with httpx.Client(timeout=30) as http:
                url = f"{API}/repos/{config.GITHUB_REPO}/contents/archivio/{slug}/{job_id}.json"
                r = http.get(url, headers=_h(), params={"ref": RAMO})
                if r.status_code != 200:
                    return                       # post mai finito nell'archivio (es. incompleto)
                scheda = json.loads(base64.b64decode(r.json()["content"]))
                slide = scheda.get("slide") or []
                for n, nuovo in sorted(cambi.items()):
                    if 1 <= n <= len(slide):
                        slide[n - 1] = nuovo
                    elif n == len(slide) + 1:
                        slide.append(nuovo)
                scheda["slide"] = slide
                tg = scheda.get("tg") or {}
                if tg.get("msg"):
                    for n, mid in nuovi_id.items():
                        if 1 <= n <= len(tg["msg"]):
                            tg["msg"][n - 1] = mid
                        elif n == len(tg["msg"]) + 1:
                            tg["msg"].append(mid)
                if post.get("descrizione"):
                    scheda["descrizione"] = post["descrizione"]
                cta = post.get("cta") or {}
                if cta:
                    scheda["cta"] = {"tipo": cta.get("tipo") or "", "manuale": cta.get("manuale") or "",
                                     "frase": cta.get("frase") or ""}
                scheda["modificato"] = datetime.now(ZoneInfo("Europe/Rome")).strftime("%Y-%m-%d %H:%M")
                http.put(url, headers=_h(), json={
                    "message": f"Archivio: {slug} {job_id} slide rifatte {sorted(cambi)}", "branch": RAMO,
                    "sha": r.json()["sha"],
                    "content": base64.b64encode(json.dumps(scheda, ensure_ascii=False, indent=1).encode()).decode(),
                }).raise_for_status()
            log.info("Archivio: post %s aggiornato (slide %s)", job_id, sorted(cambi))
        except Exception as e:
            log.warning("Archivio: post %s non aggiornato (%s)", job_id, e)

    threading.Thread(target=lavoro, daemon=True).start()


def deposito(chat_id: int) -> None:
    """Dice al sito dell'archivio in quale chat Telegram appoggiare le slide caricate a mano (servono i file_id).
    I messaggi vengono cancellati subito dopo: il file resta su Telegram."""
    if not attivo():
        return

    def lavoro():
        try:
            with httpx.Client(timeout=30) as http:
                _ramo(http)
                url = f"{API}/repos/{config.GITHUB_REPO}/contents/_config/deposito.json"
                r = http.get(url, headers=_h(), params={"ref": RAMO})
                if r.status_code == 200 and json.loads(base64.b64decode(r.json()["content"])).get("chat") == chat_id:
                    return
                body = {"message": "Archivio: chat deposito", "branch": RAMO,
                        "content": base64.b64encode(json.dumps({"chat": chat_id}).encode()).decode()}
                if r.status_code == 200:
                    body["sha"] = r.json()["sha"]
                http.put(url, headers=_h(), json=body).raise_for_status()
        except Exception as e:
            log.warning("Archivio: deposito non scritto (%s)", e)

    threading.Thread(target=lavoro, daemon=True).start()


_conteggio: dict[str, tuple[float, dict]] = {}
_schede_sha: dict[str, dict] = {}


def da_pubblicare(slug: str) -> dict | None:
    """Quanti post pronti e non ancora pubblicati ci sono nell'archivio di una pagina, per tipo di CTA:
    {"manuale": n, "segui": n}. Serve a bilanciare la CTA del prossimo post (Gabriele 01/12)."""
    if not attivo():
        return None
    import time as _t
    c = _conteggio.get(slug)
    if c and _t.time() - c[0] < 120:
        return c[1]
    try:
        with httpx.Client(timeout=15) as http:
            r = http.get(f"{API}/repos/{config.GITHUB_REPO}/git/trees/{RAMO}", headers=_h(), params={"recursive": "1"})
            if r.status_code != 200:
                return None
            n = {"manuale": 0, "segui": 0}
            for t in r.json().get("tree", []):
                p = t["path"]
                if not (p.startswith(f"archivio/{slug}/") and p.endswith(".json")):
                    continue
                if t["sha"] not in _schede_sha:
                    b = http.get(f"{API}/repos/{config.GITHUB_REPO}/git/blobs/{t['sha']}", headers=_h())
                    if b.status_code != 200:
                        continue
                    _schede_sha[t["sha"]] = json.loads(base64.b64decode(b.json()["content"]))
                s = _schede_sha[t["sha"]]
                if s.get("pubblicato") or s.get("genere") in ("storie", "recensioni"):
                    continue
                cat = s.get("categoria")
                cta = s.get("cta") or {}
                manuale = cat == "didattici" if cat else ((cta.get("tipo") or "") not in ("", "segui") or bool(cta.get("manuale")))
                n["manuale" if manuale else "segui"] += 1
        _conteggio[slug] = (_t.time(), n)
        return n
    except Exception as e:
        log.warning("Archivio: conteggio non riuscito (%s)", e)
        return None


def schede_su_telegram() -> list[tuple[str, dict]]:
    """Le schede non ancora pubblicate che sanno dove stanno le loro slide su Telegram: (percorso, scheda)."""
    if not attivo():
        return []
    out = []
    with httpx.Client(timeout=20) as http:
        r = http.get(f"{API}/repos/{config.GITHUB_REPO}/git/trees/{RAMO}", headers=_h(), params={"recursive": "1"})
        if r.status_code != 200:
            return []
        for t in r.json().get("tree", []):
            p = t["path"]
            if not (p.startswith("archivio/") and p.endswith(".json")):
                continue
            if t["sha"] not in _schede_sha:
                b = http.get(f"{API}/repos/{config.GITHUB_REPO}/git/blobs/{t['sha']}", headers=_h())
                if b.status_code != 200:
                    continue
                _schede_sha[t["sha"]] = json.loads(base64.b64decode(b.json()["content"]))
            s = _schede_sha[t["sha"]]
            if not s.get("pubblicato") and (s.get("tg") or {}).get("msg"):
                out.append((p, s))
    return out


def togli(path: str) -> bool:
    """Gabriele 11/12: "se elimino il post da Telegram vuol dire che l'ho già postato, toglilo dall'archivio".
    Cancella la scheda dal ramo archivio (resta comunque nella storia di GitHub)."""
    try:
        with httpx.Client(timeout=20) as http:
            url = f"{API}/repos/{config.GITHUB_REPO}/contents/{path}"
            r = http.get(url, headers=_h(), params={"ref": RAMO})
            if r.status_code != 200:
                return False
            http.request("DELETE", url, headers=_h(), json={
                "message": f"Archivio: {path} tolto (post cancellato da Telegram)", "branch": RAMO,
                "sha": r.json()["sha"]}).raise_for_status()
        _conteggio.clear()
        log.info("Archivio: %s tolto, post cancellato da Telegram", path)
        return True
    except Exception as e:
        log.warning("Archivio: %s non tolto (%s)", path, e)
        return False


def recensione(slug: str, file_id: str, anteprima: str, nota: str = "") -> None:
    """Gabriele 13/12: recensioni vere dei clienti (foto o screenshot) caricate da Telegram, una scheda per foto,
    nella sezione Recensioni dell'archivio di quella pagina. Il file resta su Telegram, come le slide."""
    if not attivo():
        return
    import random
    ora = datetime.now(ZoneInfo("Europe/Rome"))
    job = "r" + ora.strftime("%Y%m%d_%H%M%S") + f"_{random.randint(100, 999)}"
    scheda = {"job": job, "pagina": slug, "genere": "recensioni", "categoria": "recensioni",
              "data": ora.strftime("%Y-%m-%d %H:%M"), "titolo": (nota or "Recensione")[:90],
              "descrizione": nota, "cta": {"tipo": "", "manuale": "", "frase": ""},
              "slide": [{"file": file_id, "anteprima": anteprima or file_id, "nome": f"{job}.jpg"}],
              "canva": None, "fonte": "recensione", "pubblicato": False}

    def lavoro():
        try:
            with httpx.Client(timeout=30) as http:
                _ramo(http)
                scrivi(http, f"archivio/{slug}/{job}.json", scheda, f"Archivio: recensione {slug}")
            log.info("Recensione %s salvata (%s)", job, slug)
        except Exception as e:
            log.warning("Archivio: recensione non salvata (%s)", e)

    threading.Thread(target=lavoro, daemon=True).start()


_cache_scarti = {"t": 0.0, "lista": []}


def scarti(pagina: str | None = None, n: int = 15) -> list[dict]:
    """31/12: i post che Gabriele ha scartato dall'archivio, con motivo e nota (scarti.json sul ramo archivio).
    Tenuti in memoria 20 minuti."""
    import base64
    import json
    import time
    if not attivo():
        return []
    if time.time() - _cache_scarti["t"] > 1200:
        try:
            with httpx.Client(timeout=20) as http:
                r = http.get(f"{API}/repos/{config.GITHUB_REPO}/contents/scarti.json", headers=_h(),
                             params={"ref": RAMO})
                _cache_scarti["lista"] = json.loads(base64.b64decode(r.json()["content"])) if r.status_code == 200 else []
        except Exception:
            log.exception("Scarti non letti")
        _cache_scarti["t"] = time.time()
    lista = [v for v in _cache_scarti["lista"] if not pagina or v.get("pagina") == pagina]
    return lista[-n:]


def lezioni_scarti(pagina: str | None = None, n: int = 15) -> str:
    """Testo da mettere nelle istruzioni di chi scrive: cosa Gabriele ha buttato e perché."""
    righe = []
    for v in scarti(pagina, n):
        nota = (v.get("nota") or "").strip()
        if not nota and v.get("motivo") not in ("testo", "contenuto", "cta"):
            continue                       # impaginazione/grafica senza nota: non serve a chi scrive il testo
        pezzo = f"- [{v.get('motivo_testo') or v.get('motivo')}] {nota or '(nessuna nota)'}"
        if v.get("descrizione") and v.get("motivo") in ("cta", "contenuto"):
            pezzo += f" — post: «{v['descrizione'][:160]}»"
        righe.append(pezzo)
    if not righe:
        return ""
    return ("POST CHE GABRIELE HA SCARTATO E PERCHÉ (errori da non ripetere mai):\n" + "\n".join(righe))


def foglio_verifica(job_id, paths: list, cartella: str | None = None) -> None:
    """02/01 sera: un foglio con tutte le slide del post (piccole) salvato su GitHub (archivio/verifiche/<job>.jpg),
    così Claude può GUARDARE ogni post prodotto e controllarlo prima di Gabriele."""
    if not attivo() or not paths:
        return
    import io
    from PIL import Image
    try:
        ims = []
        for p in paths:
            with Image.open(io.BytesIO(p) if isinstance(p, (bytes, bytearray)) else p) as im:
                ims.append(im.convert("RGB").resize((360, 450)))
        col = 5
        rig = (len(ims) + col - 1) // col
        foglio = Image.new("RGB", (col * 370 + 10, rig * 460 + 10), (60, 60, 60))
        for k, im in enumerate(ims):
            foglio.paste(im, (10 + (k % col) * 370, 10 + (k // col) * 460))
        buf = io.BytesIO()
        foglio.save(buf, "JPEG", quality=80)
        from . import pagine
        path = f"verifiche/{cartella or pagine.corrente()}/{job_id}.jpg"
        with httpx.Client(timeout=60) as http, _SCRITTURA:
            _ramo(http)
            url = f"{API}/repos/{config.GITHUB_REPO}/contents/{path}"
            r = http.get(url, headers=_h(), params={"ref": RAMO})
            body = {"message": f"foglio di verifica {job_id}", "branch": RAMO,
                    "content": base64.b64encode(buf.getvalue()).decode()}
            if r.status_code == 200:
                body["sha"] = r.json()["sha"]
            http.put(url, headers=_h(), json=body).raise_for_status()
    except Exception as e:
        log.warning("Foglio di verifica non salvato: %s", e)
