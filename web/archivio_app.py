"""Sito dell'archivio dei post (Gabriele 01/12): griglia per pagina, post con slide, descrizione da copiare,
download e spunta "pubblicato". Gira come servizio web gratuito su Render, separato dal bot.

Legge le schede dei post dal ramo "archivio" del repository GitHub (le scrive il bot, bot/archivio.py) e le
immagini da Telegram (file_id dei documenti che il bot ha mandato), senza mai mostrare i token al browser.

Variabili d'ambiente: ARCHIVIO_PASSWORD, TELEGRAM_BOT_TOKEN, GITHUB_TOKEN, GITHUB_REPO (facoltativa), PORT.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import re
import threading
import time
import zipfile
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import httpx
import yaml

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = os.getenv("ARCHIVIO_PASSWORD", "").strip()
TG = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
GH = os.getenv("GITHUB_TOKEN", "").strip()
REPO = os.getenv("GITHUB_REPO", "mercurialdemi/attrai-bot").strip()
RAMO = "archivio"
API = "https://api.github.com"
CACHE = Path(os.getenv("ARCHIVIO_CACHE", "/tmp/archivio_cache"))
CACHE.mkdir(parents=True, exist_ok=True)
http = httpx.Client(timeout=40)
_lock = threading.Lock()
_albero = {"t": 0.0, "voci": []}
_blob: dict[str, dict] = {}

SIGLE = {"attraiseduci": "AS", "amoreinfedele": "AI", "resetrelazionale": "RR", "ilpensatore": "IP",
         "poteresociale": "PS", "ascesamentale": "AM"}
COLORI = {"attraiseduci": "#b8863a", "amoreinfedele": "#c23a3a", "resetrelazionale": "#e07a2c",
          "ilpensatore": "#6b8fd6", "poteresociale": "#9da3ad", "ascesamentale": "#3f8f86"}


def _gh() -> dict:
    return {"Authorization": f"Bearer {GH}", "Accept": "application/vnd.github+json"}


def _chiave() -> str:
    return hmac.new(PASSWORD.encode(), b"archivio-attraiseduci", hashlib.sha256).hexdigest()


def pagine() -> list[dict]:
    out = []
    for p in sorted((ROOT / "brands").glob("*.yaml")):
        if p.stem.endswith("_cta"):
            continue
        try:
            nome = (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("nome") or p.stem
        except Exception:
            nome = p.stem
        out.append({"id": p.stem, "nome": nome, "colore": COLORI.get(p.stem, "#888"),
                    "sigla": SIGLE.get(p.stem) or "".join(w[0] for w in nome.split()[:2]).upper()})
    out.sort(key=lambda x: (x["id"] != "attraiseduci", x["nome"]))
    return out


def schede(forza: bool = False) -> list[dict]:
    with _lock:
        if forza or time.time() - _albero["t"] > 30:
            r = http.get(f"{API}/repos/{REPO}/git/trees/{RAMO}", headers=_gh(), params={"recursive": "1"})
            voci = []
            if r.status_code == 200:
                voci = [(t["path"], t["sha"]) for t in r.json().get("tree", [])
                        if t["path"].startswith("archivio/") and t["path"].endswith(".json")]
            _albero.update(t=time.time(), voci=voci)
        voci = list(_albero["voci"])
    out = []
    for path, sha in voci:
        if sha not in _blob:
            b = http.get(f"{API}/repos/{REPO}/git/blobs/{sha}", headers=_gh())
            if b.status_code != 200:
                continue
            try:
                _blob[sha] = json.loads(base64.b64decode(b.json()["content"]))
            except Exception:
                continue
        out.append({**_blob[sha], "_path": path})
    out.sort(key=lambda s: s.get("data", ""), reverse=True)
    # Gabriele 05/12: lo stesso post rifatto dallo stesso link compare una volta sola, nella versione più nuova
    # (che eredita la spunta "pubblicato" della vecchia)
    visti, tenuti = {}, []
    for sc in out:
        chiave = (sc.get("pagina"), sc.get("genere", "post"), (sc.get("fonte") or "").split("?")[0].rstrip("/"))
        if not chiave[2].startswith("http"):     # aggiunti a mano (fonte "manuale"): mai uniti tra loro (09/12)
            tenuti.append(sc)
            continue
        if chiave in visti:
            if sc.get("pubblicato") and not visti[chiave].get("pubblicato"):
                visti[chiave]["pubblicato"] = True
            continue
        visti[chiave] = sc
        tenuti.append(sc)
    return tenuti


def segna(path: str, pubblicato: bool) -> None:
    url = f"{API}/repos/{REPO}/contents/{path}"
    r = http.get(url, headers=_gh(), params={"ref": RAMO})
    r.raise_for_status()
    dati = json.loads(base64.b64decode(r.json()["content"]))
    dati["pubblicato"] = bool(pubblicato)
    http.put(url, headers=_gh(), json={
        "message": f"Archivio: {path} {'pubblicato' if pubblicato else 'da pubblicare'}", "branch": RAMO,
        "sha": r.json()["sha"],
        "content": base64.b64encode(json.dumps(dati, ensure_ascii=False, indent=1).encode()).decode()}).raise_for_status()
    schede(forza=True)


MOTIVI_SCARTO = {"testo": "Testo / italiano", "impag": "Impaginazione", "grafica": "Grafica / immagine",
                 "cta": "CTA / descrizione", "contenuto": "Contenuto non adatto", "altro": "Altro"}


def scarta(path: str, motivo: str = "", nota: str = "", annulla: bool = False) -> None:
    """31/12 (Gabriele: "dall'archivio dirti quali post non sono buoni"): il post esce dai da pubblicare come
    "scartato" con il motivo, e finisce in scarti.json, che il bot legge per non ripetere gli stessi errori."""
    url = f"{API}/repos/{REPO}/contents/{path}"
    r = http.get(url, headers=_gh(), params={"ref": RAMO})
    r.raise_for_status()
    dati = json.loads(base64.b64decode(r.json()["content"]))
    quando = time.strftime("%Y-%m-%d %H:%M")
    if annulla:
        dati.pop("scartato", None)
        dati["pubblicato"] = False
    else:
        dati["scartato"] = {"motivo": motivo, "nota": nota.strip()[:1000], "quando": quando}
        dati["pubblicato"] = True
    http.put(url, headers=_gh(), json={
        "message": f"Archivio: {path} {'ripreso' if annulla else 'scartato'}", "branch": RAMO,
        "sha": r.json()["sha"],
        "content": base64.b64encode(json.dumps(dati, ensure_ascii=False, indent=1).encode()).decode()}).raise_for_status()
    # registro degli scarti per il bot
    url2 = f"{API}/repos/{REPO}/contents/scarti.json"
    for _ in range(3):
        r2 = http.get(url2, headers=_gh(), params={"ref": RAMO})
        lista = json.loads(base64.b64decode(r2.json()["content"])) if r2.status_code == 200 else []
        lista = [v for v in lista if v.get("path") != path]
        if not annulla:
            lista.append({"path": path, "job": dati.get("job"), "pagina": dati.get("pagina"),
                          "genere": dati.get("genere", "post"), "fonte": dati.get("fonte", ""),
                          "descrizione": (dati.get("descrizione") or "")[:600], "motivo": motivo,
                          "motivo_testo": MOTIVI_SCARTO.get(motivo, motivo), "nota": nota.strip()[:1000],
                          "quando": quando})
        body = {"message": "Archivio: registro scarti", "branch": RAMO,
                "content": base64.b64encode(json.dumps(lista[-300:], ensure_ascii=False, indent=1).encode()).decode()}
        if r2.status_code == 200:
            body["sha"] = r2.json()["sha"]
        if http.put(url2, headers=_gh(), json=body).status_code in (200, 201):
            break
    schede(forza=True)


def modifica_slide(path: str, azione: str, k: int, dopo: int = -1, files: list | None = None) -> dict:
    """Gabriele 14/12: modificare un post dall'archivio: togliere una slide, spostarla, aggiungerne."""
    if not path.startswith("archivio/") or not path.endswith(".json"):
        raise ValueError("post sconosciuto")
    url = f"{API}/repos/{REPO}/contents/{path}"
    r = http.get(url, headers=_gh(), params={"ref": RAMO})
    r.raise_for_status()
    dati = json.loads(base64.b64decode(r.json()["content"]))
    sl = list(dati.get("slide") or [])
    if azione == "togli":
        if len(sl) <= 1:
            raise ValueError("un post deve avere almeno una slide")
        sl.pop(k)
    elif azione in ("su", "giu"):
        j = k - 1 if azione == "su" else k + 1
        if 0 <= k < len(sl) and 0 <= j < len(sl):
            sl[k], sl[j] = sl[j], sl[k]
    elif azione == "aggiungi":
        imgs = [f for f in (files or []) if f[1]]
        if not imgs:
            raise ValueError("nessuna immagine")
        chat = _deposito()
        nuove = [su_telegram(chat, nome, dat) for _, nome, dat in imgs]
        pos = 0 if dopo == -2 else (len(sl) if dopo < 0 or dopo >= len(sl) else dopo + 1)
        sl[pos:pos] = nuove
    else:
        raise ValueError("azione sconosciuta")
    dati["slide"] = sl
    dati["modificato_a_mano"] = True
    http.put(url, headers=_gh(), json={
        "message": f"Archivio: {path} slide ({azione})", "branch": RAMO, "sha": r.json()["sha"],
        "content": base64.b64encode(json.dumps(dati, ensure_ascii=False, indent=1).encode()).decode()}).raise_for_status()
    schede(forza=True)
    return dati


def _deposito() -> int:
    r = http.get(f"{API}/repos/{REPO}/contents/_config/deposito.json", headers=_gh(), params={"ref": RAMO})
    if r.status_code != 200:
        raise RuntimeError("il bot non ha ancora impostato la chat deposito: riavvialo una volta")
    return int(json.loads(base64.b64decode(r.json()["content"]))["chat"])


def su_telegram(chat: int, nome: str, dati: bytes) -> dict:
    """Appoggia il file su Telegram (come fa il bot), tiene il file_id e cancella subito il messaggio."""
    r = http.post(f"https://api.telegram.org/bot{TG}/sendDocument",
                  data={"chat_id": str(chat), "disable_notification": "true",
                        "disable_content_type_detection": "true"},
                  files={"document": (nome, dati)}, timeout=120)
    j = r.json()
    if not j.get("ok"):
        raise RuntimeError(f"Telegram: {j.get('description', 'errore')}")
    m = j["result"]
    doc = m.get("document") or m.get("video") or m.get("audio") or m.get("voice") or m.get("animation")
    if not doc:
        raise RuntimeError("Telegram non ha restituito il file")
    try:
        http.post(f"https://api.telegram.org/bot{TG}/deleteMessage", data={"chat_id": str(chat), "message_id": m["message_id"]})
    except Exception:
        pass
    th = doc.get("thumbnail") or doc.get("thumb") or {}
    return {"file": doc["file_id"], "anteprima": th.get("file_id") or doc["file_id"], "nome": nome}


def aggiungi(campi: dict, files: list[tuple[str, str, bytes]]) -> str:
    pagina = campi.get("pagina", "")
    if pagina not in {p["id"] for p in pagine()}:
        raise ValueError("pagina sconosciuta")
    genere = campi.get("genere") if campi.get("genere") in ("storie", "recensioni") else "post"
    validi = {"post": ("didattici", "virali"), "storie": ("vendita", "didattica"), "recensioni": ("recensioni",)}[genere]
    categoria = campi.get("categoria") if campi.get("categoria") in validi else validi[0]
    slide_f = [f for f in files if f[0] == "slide"]
    if not slide_f:
        raise ValueError("nessuna slide")
    chat = _deposito()
    slide = [su_telegram(chat, nome, dati) for _, nome, dati in slide_f]
    if genere == "recensioni":   # Gabriele 13/12: una recensione per immagine, ognuna la sua scheda
        ultimo = ""
        for sl in slide:
            ultimo = _salva_scheda(pagina, genere, categoria, campi, [sl], None)
        schede(forza=True)
        return ultimo
    canva = next((su_telegram(chat, nome, dati)["file"] for k, nome, dati in files if k == "canva"), None)
    path = _salva_scheda(pagina, genere, categoria, campi, slide, canva)
    schede(forza=True)
    return path


def _salva_scheda(pagina: str, genere: str, categoria: str, campi: dict, slide: list, canva) -> str:
    import random
    ora = time.strftime("%Y%m%d_%H%M%S", time.gmtime()) + f"_{random.randint(100, 999)}"   # mai due file uguali
    from datetime import datetime
    from zoneinfo import ZoneInfo
    scheda = {"job": f"m{ora}", "pagina": pagina, "genere": genere, "categoria": categoria,
              "data": datetime.now(ZoneInfo("Europe/Rome")).strftime("%Y-%m-%d %H:%M"),
              "titolo": (campi.get("titolo") or campi.get("descrizione") or "").strip().split("\n")[0][:90],
              "descrizione": campi.get("descrizione", ""), "cta": {"tipo": "", "manuale": "", "frase": ""},
              "slide": slide, "canva": canva, "fonte": "manuale", "pubblicato": False}
    if genere == "recensioni":
        scheda["fonte"] = "recensione"
        scheda["titolo"] = scheda["titolo"] or "Recensione"
    path = f"archivio/{pagina}/m{ora}.json"
    for tentativo in range(6):        # 17/12: se il bot scrive nello stesso istante GitHub dà 409: si riprova
        r = http.put(f"{API}/repos/{REPO}/contents/{path}", headers=_gh(), json={
            "message": f"Archivio: {pagina} {genere} aggiunto a mano", "branch": RAMO,
            "content": base64.b64encode(json.dumps(scheda, ensure_ascii=False, indent=1).encode()).decode()})
        if r.status_code in (409, 422, 500, 502, 503) and tentativo < 5:
            time.sleep(1.5 * (tentativo + 1))
            continue
        r.raise_for_status()
        break
    return path


_lavori_blob: dict[str, dict] = {}


def lavori_studio() -> list[dict]:
    r = http.get(f"{API}/repos/{REPO}/contents/studio", headers=_gh(), params={"ref": RAMO})
    if r.status_code != 200:
        return []
    out = []
    for x in r.json():
        if not x["name"].endswith(".json"):
            continue
        if x["sha"] not in _lavori_blob:
            b = http.get(f"{API}/repos/{REPO}/git/blobs/{x['sha']}", headers=_gh())
            if b.status_code != 200:
                continue
            _lavori_blob[x["sha"]] = json.loads(base64.b64decode(b.json()["content"]))
        out.append(_lavori_blob[x["sha"]])
    out.sort(key=lambda j: j.get("creato", ""), reverse=True)
    return out[:60]


def nuovo_lavoro(campi: dict, files: list) -> str:
    pagina = campi.get("pagina", "")
    if pagina not in {p["id"] for p in pagine()}:
        raise ValueError("pagina sconosciuta")
    clip_f = [f for f in files if f[0] == "clip"]
    if not clip_f:
        raise ValueError("carica almeno una clip")
    for _, nome, dati in files:
        if len(dati) > 19_500_000:
            raise ValueError(f"{nome} supera i 20 MB: esportala più leggera")
    chat = _deposito()
    clip = [su_telegram(chat, nome, dati) for _, nome, dati in clip_f]
    audio = next(({**su_telegram(chat, nome, dati), "nome": nome} for k, nome, dati in files if k == "audio"), None)
    musica = next(({**su_telegram(chat, nome, dati), "nome": nome} for k, nome, dati in files if k == "musica"), None)
    effetti = [{**su_telegram(chat, nome, dati), "nome": nome} for k, nome, dati in files if k == "effetto"][:12]
    copertina = next(({**su_telegram(chat, nome, dati), "nome": nome} for k, nome, dati in files if k == "copertina"), None)
    for k, nome, dati in files:                 # effetto attaccato a una clip: il nome arriva come "3__fuoco.mp3"
        if k == "effetto_clip" and "__" in nome and nome.split("__", 1)[0].isdigit() and len(effetti) < 24:
            n, vero = nome.split("__", 1)
            effetti.append({**su_telegram(chat, vero, dati), "nome": vero, "scena": int(n)})
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ora = datetime.now(ZoneInfo("Europe/Rome"))
    jid = ora.strftime("%Y%m%d_%H%M%S")
    job = {"id": jid, "pagina": pagina, "creato": ora.strftime("%Y-%m-%d %H:%M"), "stato": "in coda",
           "titolo": (campi.get("titolo") or "").strip()[:80] or f"Video del {ora.strftime('%d/%m %H:%M')}",
           "sottotitoli": campi.get("sottotitoli", "1") == "1", "formato": "4:5" if campi.get("formato") == "4:5" else "9:16", "modo": campi.get("modo") if campi.get("modo") in ("parlate", "mix") else "voce", "enfasi": [int(x) for x in (campi.get("enfasi") or "").split(",") if x.strip().isdigit()],
           "clip": [{"file": c["file"], "nome": c["nome"], **({"testo": t} if t else {})}
                    for c, t in zip(clip, (json.loads(campi.get("testi") or "[]") + [""] * len(clip))[:len(clip)])],
           "audio": audio,
           "secondi_immagine": max(1.0, min(15.0, float(campi.get("secondi_immagine") or 3))),
           "anima_immagini": campi.get("anima_immagini", "1") != "0",
           "musica": musica and {"file": musica["file"], "nome": musica["nome"]},
           "copertina": copertina and {"file": copertina["file"], "nome": copertina["nome"]},
           "clip_con_audio": [int(x) for x in (campi.get("con_audio") or "").split(",") if x.strip().isdigit()],
           "volume_musica": max(0, min(60, int(campi.get("volume_musica") or 15))) if str(campi.get("volume_musica") or "15").isdigit() else 15,
           "abbassa_musica": max(0, min(100, int(campi.get("abbassa_musica")))) if str(campi.get("abbassa_musica") or "").isdigit() else 30,
           "effetti": [{"file": e["file"], "nome": e["nome"], **({"scena": e["scena"]} if "scena" in e else {})}
                       for e in effetti]}
    http.put(f"{API}/repos/{REPO}/contents/studio/{jid}.json", headers=_gh(), json={
        "message": f"Studio: nuovo video {pagina}", "branch": RAMO,
        "content": base64.b64encode(json.dumps(job, ensure_ascii=False, indent=1).encode()).decode()}).raise_for_status()
    return jid


def modifica_lavoro(campi: dict, files: list) -> str:
    """Gabriele 03/12: dal video montato si accorcia una scena, si mette un effetto in un punto preciso, si
    aggiunge o toglie la musica, e si rimonta senza ricaricare le clip."""
    jid = re.sub(r"[^0-9_]", "", campi.get("id", ""))
    m = json.loads(campi.get("modifiche") or "{}")
    path = f"studio/{jid}.json"
    r = http.get(f"{API}/repos/{REPO}/contents/{path}", headers=_gh(), params={"ref": RAMO})
    r.raise_for_status()
    job = json.loads(base64.b64decode(r.json()["content"]))
    for _, nome, dati in files:
        if len(dati) > 19_500_000:
            raise ValueError(f"{nome} supera i 20 MB")
    chat = _deposito() if files else None
    nuovi = {}
    for k, nome, dati in files:
        if k == "nuovo_effetto" and "__" in nome:
            n, vero = nome.split("__", 1)
            nuovi[n] = {**su_telegram(chat, vero, dati), "nome": vero}
    # Gabriele 03/12: "cambiare semplicemente la clip di una scena": la nuova prende il posto della vecchia,
    # stessi tagli sulla voce, si rimonta il resto uguale
    for k, nome, dati in files:
        if k == "nuova_clip" and "__" in nome and nome.split("__", 1)[0].isdigit():
            n, vero = nome.split("__", 1)
            if 0 <= int(n) < len(job.get("clip") or []):
                c = su_telegram(chat, vero, dati)
                job["clip"][int(n)] = {"file": c["file"], "nome": vero}
    n_scene = len((job.get("info") or {}).get("scene") or job.get("clip") or [])
    eff = []
    for e in (m.get("effetti") or [])[:30]:
        src = nuovi.get(str(e.get("nuovo"))) if e.get("nuovo") is not None else {"file": e.get("file"), "nome": e.get("nome")}
        sc = int(e.get("scena", -1))
        if not src or not src.get("file") or not (0 <= sc < max(1, n_scene)):
            continue
        eff.append({"file": src["file"], "nome": src["nome"], "scena": sc,
                    "offset": max(0.0, min(60.0, float(e.get("offset") or 0))), "continuo": bool(e.get("continuo")),
                    "volume": max(0.05, min(1.0, float(e.get("volume") or 0.8)))})
    job["effetti"] = eff
    job.pop("effetti_posizioni", None)
    mus = m.get("musica", "tieni")
    nuova = next(({**su_telegram(chat, nome, dati), "nome": nome} for k, nome, dati in files if k == "musica"), None)
    if mus == "togli":
        job["musica"] = None
    elif nuova:
        job["musica"] = {"file": nuova["file"], "nome": nuova["nome"]}
    job["volume_musica"] = max(0, min(60, int(m.get("volume_musica") or job.get("volume_musica") or 15)))
    if str(m.get("abbassa_musica", "")).isdigit():
        job["abbassa_musica"] = max(0, min(100, int(m["abbassa_musica"])))
    mds = m.get("musica_da_scena")
    job["musica_da_scena"] = int(mds) if str(mds).isdigit() else None
    job["taglia"] = {str(int(k)): round(max(0.0, min(3.0, float(v))), 2) for k, v in (m.get("taglia") or {}).items()
                     if str(k).isdigit() and float(v) > 0}
    if isinstance(m.get("enfasi"), list):
        job["enfasi"] = [int(x) for x in m["enfasi"] if str(x).isdigit()]
    if isinstance(m.get("volume_clip"), dict):
        job["volume_clip"] = {str(int(k)): max(0, min(200, int(v))) for k, v in m["volume_clip"].items()
                              if str(k).isdigit() and str(v).lstrip("-").isdigit()}
    if isinstance(m.get("con_audio"), list):
        nuovo = sorted(int(x) for x in m["con_audio"] if str(x).isdigit())
        if nuovo != sorted(job.get("clip_con_audio") or []):
            job["clip_con_audio"] = nuovo
            (job.get("info") or {}).pop("tagli_voce", None)   # cambiano le clip che portano la voce: tagli nuovi
    tv = (job.get("info") or {}).get("tagli_voce")
    if tv:
        job["tagli"] = tv                       # stessi stacchi di prima: cambia solo ciò che si è toccato
    for k in ("video", "info", "errore", "fine", "inizio"):
        job.pop(k, None)
    job.update(stato="in coda", tentativi=0)
    http.put(f"{API}/repos/{REPO}/contents/{path}", headers=_gh(), json={
        "message": f"Studio: modifica {jid}", "branch": RAMO, "sha": r.json()["sha"],
        "content": base64.b64encode(json.dumps(job, ensure_ascii=False, indent=1).encode()).decode()}).raise_for_status()
    return jid


def copertina_lavoro(campi: dict, files: list) -> dict | None:
    """Gabriele 03/12: copertina del video (per le serie, copertine coerenti). Si salva sulla scheda, senza
    rimontare: su Instagram si sceglie con 'Aggiungi dal rullino'."""
    jid = re.sub(r"[^0-9_]", "", campi.get("id", ""))
    path = f"studio/{jid}.json"
    r = http.get(f"{API}/repos/{REPO}/contents/{path}", headers=_gh(), params={"ref": RAMO})
    r.raise_for_status()
    job = json.loads(base64.b64decode(r.json()["content"]))
    img = next(((nome, dati) for k, nome, dati in files if k == "copertina"), None)
    if campi.get("togli") == "1":
        job["copertina"] = None
    elif img:
        if len(img[1]) > 19_500_000:
            raise ValueError("immagine oltre i 20 MB")
        c = su_telegram(_deposito(), img[0], img[1])
        job["copertina"] = {"file": c["file"], "nome": img[0]}
    else:
        raise ValueError("nessuna immagine")
    http.put(f"{API}/repos/{REPO}/contents/{path}", headers=_gh(), json={
        "message": f"Studio: copertina {jid}", "branch": RAMO, "sha": r.json()["sha"],
        "content": base64.b64encode(json.dumps(job, ensure_ascii=False, indent=1).encode()).decode()}).raise_for_status()
    return job["copertina"]


def leggi_form(tipo: str, corpo: bytes) -> tuple[dict, list]:
    import email
    from email import policy
    msg = email.message_from_bytes(b"Content-Type: " + tipo.encode() + b"\r\n\r\n" + corpo, policy=policy.default)
    campi, files = {}, []
    for part in msg.iter_parts():
        nome = part.get_param("name", header="content-disposition")
        fn = part.get_filename()
        if fn:
            files.append((nome, fn, part.get_payload(decode=True) or b""))
        else:
            campi[nome] = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    return campi, files


def file_tg(file_id: str) -> bytes:
    dest = CACHE / hashlib.sha1(file_id.encode()).hexdigest()
    if dest.exists():
        return dest.read_bytes()
    r = http.get(f"https://api.telegram.org/bot{TG}/getFile", params={"file_id": file_id})
    r.raise_for_status()
    path = r.json()["result"]["file_path"]
    data = http.get(f"https://api.telegram.org/file/bot{TG}/{path}").content
    dest.write_bytes(data)
    return data


# 14/12 (Gabriele: dall'icona sulla home il numero avanza ma in galleria non arriva niente): nell'app installata
# Android il download di un blob creato dalla pagina si perde. Il PNG fatto dal telefono passa un attimo dal server
# e torna come download vero (Content-Disposition), che Android salva in Download e mostra in galleria.
_DL: dict[str, tuple[float, str, bytes]] = {}


def _dl_metti(nome: str, dati: bytes) -> str:
    import secrets
    import time as _t
    for k in [k for k, v in _DL.items() if _t.time() - v[0] > 900]:
        _DL.pop(k, None)
    k = secrets.token_urlsafe(16)
    _DL[k] = (_t.time(), nome, dati)
    return k


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _ok(self) -> bool:
        if not PASSWORD:
            return False          # senza password il sito resta chiuso
        c = SimpleCookie(self.headers.get("Cookie", ""))
        return "arch" in c and hmac.compare_digest(c["arch"].value, _chiave())

    def _send(self, code: int, body: bytes, tipo: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                   {"Cache-Control": "no-store"})

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/salute":
            return self._send(200, b"ok", "text/plain")
        # app sulla schermata Home del telefono (Gabriele 01/12): manifest e icone sono pubblici, i dati no
        if u.path == "/studio.webmanifest":
            return self._send(200, MANIFEST_STUDIO.encode(), "application/manifest+json")
        if u.path in ("/studio-180.png", "/studio-192.png", "/studio-512.png"):
            return self._send(200, (Path(__file__).parent / u.path[1:]).read_bytes(), "image/png",
                              {"Cache-Control": "public, max-age=604800"})
        if u.path == "/manifest.webmanifest":
            return self._send(200, MANIFEST.encode(), "application/manifest+json")
        if u.path in ("/icona-180.png", "/icona-192.png", "/icona-512.png", "/apple-touch-icon.png"):
            nome = "icona-180.png" if u.path == "/apple-touch-icon.png" else u.path[1:]
            return self._send(200, (Path(__file__).parent / nome).read_bytes(), "image/png",
                              {"Cache-Control": "public, max-age=604800"})
        if not PASSWORD:
            return self._send(503, "Archivio chiuso: manca ARCHIVIO_PASSWORD nelle impostazioni di Render.".encode(),
                              "text/plain; charset=utf-8")
        if not self._ok():
            return self._send(200, LOGIN.encode(), "text/html; charset=utf-8")
        try:
            if u.path == "/":
                return self._send(200, PAGINA.encode(), "text/html; charset=utf-8", {"Cache-Control": "no-store"})
            if u.path == "/studio":
                return self._send(200, STUDIO.encode(), "text/html; charset=utf-8", {"Cache-Control": "no-store"})
            if u.path == "/api/studio/lavori":
                return self._json({"pagine": pagine(), "lavori": lavori_studio()})
            if u.path == "/api/dati":
                return self._json({"pagine": pagine(), "post": schede()})
            if u.path.startswith("/dl/"):
                v = _DL.get(u.path[4:])
                if not v:
                    return self._send(404, "Download scaduto: riprova.".encode(), "text/plain; charset=utf-8")
                return self._send(200, v[2], "image/png", {
                    "Content-Disposition": f"attachment; filename*=UTF-8''{quote(v[1])}", "Cache-Control": "no-store"})
            if u.path.startswith("/f/"):
                fid = u.path[3:]
                q = parse_qs(u.query)
                extra = {"Cache-Control": "private, max-age=604800"}
                if "nome" in q:
                    extra["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(q['nome'][0])}"
                nome = q.get("nome", [""])[0]
                tipo = ("application/octet-stream" if nome.endswith(".pptx") else
                        "video/mp4" if (nome.endswith(".mp4") or q.get("tipo", [""])[0] == "mp4") else "image/jpeg")
                dati = file_tg(fid)
                rng = self.headers.get("Range", "")
                if tipo == "video/mp4":
                    extra["Accept-Ranges"] = "bytes"
                if rng.startswith("bytes="):
                    a_, _, b_ = rng[6:].partition("-")
                    a_ = int(a_ or 0)
                    b_ = min(len(dati) - 1, int(b_) if b_ else len(dati) - 1)
                    extra["Content-Range"] = f"bytes {a_}-{b_}/{len(dati)}"
                    return self._send(206, dati[a_:b_ + 1], tipo, extra)
                return self._send(200, dati, tipo, extra)
            if u.path == "/zip":
                path = parse_qs(u.query).get("p", [""])[0]
                s = next((x for x in schede() if x["_path"] == path), None)
                if not s:
                    return self._send(404, b"Post non trovato", "text/plain")
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
                    for i, sl in enumerate(s.get("slide") or [], 1):
                        z.writestr(f"{i:02d}.jpg", file_tg(sl["file"]))
                    z.writestr("descrizione.txt", s.get("descrizione", ""))
                nome = f"{s.get('pagina', 'post')}_{s.get('job', '')}.zip"
                return self._send(200, buf.getvalue(), "application/zip",
                                  {"Content-Disposition": f"attachment; filename={nome}"})
            return self._send(404, b"Non trovato", "text/plain")
        except Exception as e:
            return self._send(502, f"Errore: {e}".encode()[:300], "text/plain; charset=utf-8")

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        if n > 120_000_000:
            return self._json({"errore": "file troppo grandi (max 120 MB in tutto)"}, 413)
        corpo = self.rfile.read(n) if n else b""
        if u.path == "/login":
            form = parse_qs(corpo.decode())
            pw = form.get("password", [""])[0]
            torna = form.get("torna", ["/"])[0]
            torna = torna if torna in ("/", "/studio") else "/"
            if PASSWORD and hmac.compare_digest(pw, PASSWORD):
                self.send_response(303)
                self.send_header("Set-Cookie", f"arch={_chiave()}; Path=/; Max-Age=31536000; HttpOnly; Secure; SameSite=Lax")
                self.send_header("Location", torna)
                self.end_headers()
                return
            return self._send(200, LOGIN.replace("<!--err-->", '<p class="err">Password sbagliata</p>').encode(),
                              "text/html; charset=utf-8")
        if not self._ok():
            return self._json({"errore": "accesso"}, 401)
        if u.path == "/api/dl":
            nome = re.sub(r"[^\w.\-]", "_", self.headers.get("X-Nome", "immagine.png"))[:80] or "immagine.png"
            return self._json({"id": _dl_metti(nome, corpo)})
        if u.path == "/api/studio/rimonta":       # rifà un video con lo Studio aggiornato, senza ricaricare le clip
            try:
                jid = re.sub(r"[^0-9_]", "", json.loads(corpo or b"{}").get("id", ""))
                path = f"studio/{jid}.json"
                r = http.get(f"{API}/repos/{REPO}/contents/{path}", headers=_gh(), params={"ref": RAMO})
                r.raise_for_status()
                job = json.loads(base64.b64decode(r.json()["content"]))
                for k in ("video", "info", "errore", "fine", "inizio"):
                    job.pop(k, None)
                job["stato"] = "in coda"
                http.put(f"{API}/repos/{REPO}/contents/{path}", headers=_gh(), json={
                    "message": f"Studio: rimonta {jid}", "branch": RAMO, "sha": r.json()["sha"],
                    "content": base64.b64encode(json.dumps(job, ensure_ascii=False, indent=1).encode()).decode()
                }).raise_for_status()
                return self._json({"ok": True})
            except Exception as e:
                return self._json({"errore": str(e)[:200]}, 400)
        if u.path == "/api/studio/copertina":
            try:
                campi, files = leggi_form(self.headers.get("Content-Type", ""), corpo)
                return self._json({"ok": True, "copertina": copertina_lavoro(campi, files)})
            except Exception as e:
                return self._json({"errore": str(e)[:200]}, 400)
        if u.path == "/api/studio/modifica":      # pannello Modifica: tagli di fine scena, effetti, musica, enfasi
            try:
                campi, files = leggi_form(self.headers.get("Content-Type", ""), corpo)
                return self._json({"ok": True, "id": modifica_lavoro(campi, files)})
            except Exception as e:
                return self._json({"errore": str(e)[:200]}, 400)
        if u.path == "/api/studio/carica":
            try:
                campi, files = leggi_form(self.headers.get("Content-Type", ""), corpo)
                return self._json({"ok": True, "id": nuovo_lavoro(campi, files)})
            except Exception as e:
                return self._json({"errore": str(e)[:200]}, 400)
        if u.path == "/api/carica":
            try:
                campi, files = leggi_form(self.headers.get("Content-Type", ""), corpo)
                return self._json({"ok": True, "path": aggiungi(campi, files)})
            except Exception as e:
                return self._json({"errore": str(e)[:200]}, 400)
        if u.path == "/api/slide":
            try:
                if "multipart" in (self.headers.get("Content-Type") or ""):
                    campi, files = leggi_form(self.headers.get("Content-Type", ""), corpo)
                else:
                    campi, files = json.loads(corpo or b"{}"), []
                d = modifica_slide(str(campi.get("path", "")), str(campi.get("azione", "")),
                                   int(campi.get("k") or 0),
                                   int(campi["dopo"]) if str(campi.get("dopo", "")).strip() not in ("", "None") else -1, files)
                return self._json({"ok": True, "slide": d.get("slide")})
            except Exception as e:
                return self._json({"errore": str(e)[:200]}, 400)
        if u.path == "/api/scarta":
            try:
                d = json.loads(corpo or b"{}")
                scarta(d["path"], str(d.get("motivo", "")), str(d.get("nota", "")), bool(d.get("annulla")))
                return self._json({"ok": True})
            except Exception as e:
                return self._json({"errore": str(e)[:200]}, 502)
        if u.path == "/api/pubblicato":
            try:
                d = json.loads(corpo or b"{}")
                segna(d["path"], d.get("pubblicato", True))
                return self._json({"ok": True})
            except Exception as e:
                return self._json({"errore": str(e)[:200]}, 502)
        return self._send(404, b"Non trovato", "text/plain")


LOGIN = """<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Archivio</title><link rel="manifest" href="/manifest.webmanifest"><link rel="apple-touch-icon" href="/icona-180.png">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Archivio"><meta name="theme-color" content="#0e0d0c"><style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0e0d0c;color:#f3efe9;font-family:system-ui,sans-serif}
form{display:grid;gap:10px;width:min(320px,90vw)}h1{font-weight:600;letter-spacing:.5px;text-transform:uppercase;margin:0 0 6px}
input,button{font:inherit;padding:12px;border-radius:10px;border:1px solid #2a2724;background:#181614;color:inherit}
button{background:#f3efe9;color:#0e0d0c;font-weight:600;cursor:pointer}.err{color:#e07a6a;margin:0}</style></head>
<body><form method="post" action="/login"><h1>Archivio</h1><!--err--><input type="password" name="password" placeholder="Password" autofocus required>
<input type="hidden" name="torna" id="torna" value="/"><button>Entra</button></form>
<script>document.getElementById("torna").value=location.pathname</script></body></html>"""

MANIFEST = json.dumps({"name": "Archivio", "short_name": "Archivio", "start_url": "/", "scope": "/",
                       "display": "standalone", "background_color": "#0e0d0c", "theme_color": "#0e0d0c",
                       "icons": [{"src": "/icona-192.png", "sizes": "192x192", "type": "image/png"},
                                 {"src": "/icona-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]})

MANIFEST_STUDIO = json.dumps({"name": "Studio Video", "short_name": "Studio", "start_url": "/studio", "scope": "/",
                              "id": "/studio", "display": "standalone", "background_color": "#0e0d0c",
                              "theme_color": "#0e0d0c",
                              "icons": [{"src": "/studio-192.png", "sizes": "192x192", "type": "image/png"},
                                        {"src": "/studio-512.png", "sizes": "512x512", "type": "image/png",
                                         "purpose": "any maskable"}]})
STUDIO = (Path(__file__).parent / "studio.html").read_text(encoding="utf-8")
PAGINA = (Path(__file__).parent / "archivio.html").read_text(encoding="utf-8")


def main():
    porta = int(os.getenv("PORT", "10000"))
    print(f"Archivio in ascolto sulla porta {porta}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", porta), H).serve_forever()


if __name__ == "__main__":
    main()
