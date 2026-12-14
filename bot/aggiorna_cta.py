"""Gabriele 14/12: "ancora il problema delle CTA" su un post dell'archivio del 09/12, fatto prima che le CTA dei
manuali fossero riscritte e approvate (13/12). /aggiornacta rifà la slide CTA dei post NON ancora pubblicati
con una delle CTA approvate del loro manuale (testo identico, su 1 o 2 slide), senza costi AI."""
from __future__ import annotations

import base64
import json
import logging
import tempfile
from pathlib import Path

import httpx

from . import archivio, config, pagine, pipeline, writer

log = logging.getLogger(__name__)

PRIMA_DI = "2026-12-13 18:00"     # CTA approvate da quel momento: i post fatti prima hanno quelle vecchie

# manuali con CTA riscritte e approvate il 13/12, per pagina
APPROVATE = {
    "attraiseduci": {"attraiseduci", "friendzone", "potere-sociale", "perche-lei-ti-ha-lasciato"},
    "poteresociale": {"bundle-attrazione-potere", "potere-sociale-solo"},
    "amoreinfedele": {"partner-narcisista"},
    "ilpensatore": {"dipendenza-emotiva"},
    "resetrelazionale": {"friendzone", "perche-lei-ti-ha-lasciato"},
}


def _tutte() -> list[tuple[str, dict]]:
    out = []
    with httpx.Client(timeout=30) as http:
        r = http.get(f"{archivio.API}/repos/{config.GITHUB_REPO}/git/trees/{archivio.RAMO}",
                     headers=archivio._h(), params={"recursive": "1"})
        r.raise_for_status()
        for t in r.json().get("tree", []):
            p = t["path"]
            if not (p.startswith("archivio/") and p.endswith(".json")):
                continue
            b = http.get(f"{archivio.API}/repos/{config.GITHUB_REPO}/git/blobs/{t['sha']}", headers=archivio._h())
            if b.status_code == 200:
                try:
                    out.append((p, json.loads(base64.b64decode(b.json()["content"]))))
                except Exception:
                    pass
    return out


def piano() -> tuple[list[tuple[str, dict, str]], dict]:
    """(da rifare: percorso, scheda, manuale) e {(pagina, manuale): quanti} di quelli senza CTA approvate."""
    rifare, senza = [], {}
    for p, s in _tutte():
        cta = s.get("cta") or {}
        if (s.get("genere") or "post") != "post" or s.get("pubblicato") or cta.get("tipo") != "manuale":
            continue
        if (s.get("data") or "") >= PRIMA_DI or s.get("cta_aggiornata"):
            continue
        pag, man = s.get("pagina") or "", cta.get("manuale") or ""
        if man in APPROVATE.get(pag, set()):
            rifare.append((p, s, man))
        else:
            senza[(pag, man)] = senza.get((pag, man), 0) + 1
    return rifare, senza


def _modelli(pag: str, man: str) -> list[str]:
    pagine.imposta(pag)
    return [str(m).strip() for m in ((writer.load_cta_models().get(man) or {}).get("modelli") or []) if str(m).strip()]


def _render(pag: str, testo: str) -> list[bytes]:
    """Una o due slide CTA (monocolore della pagina) con il testo identico del modello."""
    pagine.imposta(pag)
    out = []
    with tempfile.TemporaryDirectory() as d:
        for i, parte in enumerate(pipeline.parti_cta(testo)):
            jd = Path(d) / str(i)
            jd.mkdir()
            r = pipeline._cta_monocolore({"_testo_cta_finale": parte, "slides": []}, jd, Path(d) / "nessuna.jpg")
            if r:
                out.append(Path(r[0]).read_bytes())
    return out


def _su_telegram(chat: int, nome: str, dati: bytes) -> dict:
    tok = config.TELEGRAM_BOT_TOKEN
    r = httpx.post(f"https://api.telegram.org/bot{tok}/sendDocument",
                   data={"chat_id": str(chat), "disable_notification": "true",
                         "disable_content_type_detection": "true"},
                   files={"document": (nome, dati)}, timeout=120).json()
    if not r.get("ok"):
        raise RuntimeError(r.get("description") or "Telegram non ha preso il file")
    m = r["result"]
    doc = m["document"]
    try:
        httpx.post(f"https://api.telegram.org/bot{tok}/deleteMessage",
                   data={"chat_id": str(chat), "message_id": m["message_id"]}, timeout=20)
    except Exception:
        pass
    th = doc.get("thumbnail") or doc.get("thumb") or {}
    return {"file": doc["file_id"], "anteprima": th.get("file_id") or doc["file_id"], "nome": nome}


def esegui(chat_deposito: int) -> tuple[int, int, dict]:
    """Rifà le CTA: (rifatti, errori, senza CTA approvate)."""
    rifare, senza = piano()
    giro: dict = {}
    ok = err = 0
    with httpx.Client(timeout=30) as http:
        for path, s, man in rifare:
            pag = s["pagina"]
            try:
                modelli = _modelli(pag, man)
                if not modelli:
                    senza[(pag, man)] = senza.get((pag, man), 0) + 1
                    continue
                k = (pag, man)
                testo = modelli[giro.get(k, 0) % len(modelli)]
                giro[k] = giro.get(k, 0) + 1
                imgs = _render(pag, testo)
                if not imgs:
                    raise RuntimeError("slide CTA non creata")
                job = s.get("job")
                nuove = [_su_telegram(chat_deposito, f"{pag}_{job}_cta_{i + 1}.jpg", b) for i, b in enumerate(imgs)]
                vecchie = list(s.get("slide") or [])
                s["slide"] = (vecchie[:-1] if vecchie else []) + nuove      # la vecchia CTA era l'ultima slide
                s["cta"] = {**(s.get("cta") or {}), "frase": pipeline.unisci_cta(testo)}
                s["cta_aggiornata"] = "2026-12-14"
                s["canva"] = s.get("canva")       # il file Canva resta quello di prima (ha la CTA vecchia)
                archivio.scrivi(http, path, s, f"Archivio: CTA approvata su {path}")
                ok += 1
            except Exception:
                log.exception("CTA non aggiornata: %s", path)
                err += 1
    archivio._conteggio.clear()
    return ok, err, senza
