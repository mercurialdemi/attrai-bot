"""Gabriele 25/12: quanti post butta e perché. Sotto ogni post due tasti, 👍 "Lo pubblico" / 👎 "Lo butto";
con 👎 si sceglie il motivo. Servono a sapere la spesa vera per post buono e quali slide vengono male più spesso."""
from __future__ import annotations

import datetime as dt
import json
import logging
import threading
from collections import Counter
from pathlib import Path

from . import config

log = logging.getLogger(__name__)
_lock = threading.Lock()

MOTIVI = {
    "testo": "Testo / italiano",
    "impag": "Impaginazione",
    "grafica": "Grafica / immagine",
    "cta": "CTA / descrizione",
    "contenuto": "Contenuto non adatto",
    "altro": "Altro",
}


def _file() -> Path:
    return Path(config.DATA_DIR) / "valutazioni.json"


def _leggi() -> dict:
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except Exception:
        return {}


def registra(job_id: int, pagina: str, voto: str, motivo: str = "") -> None:
    """voto: "su" (lo pubblica) o "giu" (lo butta). Conta l'ultimo voto dato a quel post."""
    with _lock:
        d = _leggi()
        d[str(job_id)] = {"pagina": pagina, "voto": voto, "motivo": motivo,
                          "quando": dt.datetime.now().isoformat(timespec="seconds")}
        f = _file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    log.info("Post %s (%s): %s %s", job_id, pagina, voto, motivo)


def tastiera(job_id: int, stato: str = ""):
    """I tasti sotto il post. stato: "" (da votare), "su", "giu" (scegli il motivo), "giu:<motivo>"."""
    from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as K
    j = str(job_id)
    if stato == "giu":
        righe = [[B(t, callback_data=f"v:{j}:m:{k}")] for k, t in MOTIVI.items()]
        return K(righe)
    if stato == "su":
        return K([[B("✅ Lo pubblichi", callback_data=f"v:{j}:ok"), B("👎 Lo butto", callback_data=f"v:{j}:giu")]])
    if stato.startswith("giu:"):
        m = MOTIVI.get(stato[4:], "")
        return K([[B(f"🗑 Buttato · {m}", callback_data=f"v:{j}:ok"), B("👍 Lo pubblico", callback_data=f"v:{j}:su")]])
    return K([[B("👍 Lo pubblico", callback_data=f"v:{j}:su"), B("👎 Lo butto", callback_data=f"v:{j}:giu")]])


def _spesa(giorni: int) -> tuple[float, int]:
    """Spesa del bot e post preparati negli ultimi `giorni` (dal contatore dei costi)."""
    try:
        from . import costi
        d = json.loads(costi._file().read_text(encoding="utf-8"))
    except Exception:
        return 0.0, 0
    oggi = dt.date.today()
    eur, post = 0.0, 0
    for k in range(giorni):
        g = d.get((oggi - dt.timedelta(days=k)).isoformat(), {})
        eur += sum(v.get("euro", 0.0) for v in g.values())
        post += g.get("descrizione e CTA", {}).get("chiamate", 0)
    return eur, post


def _scarti_archivio(giorni: int) -> str:
    """31/12: i post scartati dall'archivio (tasto "Non va bene: scartalo"), con le note."""
    try:
        from . import archivio
        da = (dt.datetime.now() - dt.timedelta(days=giorni)).strftime("%Y-%m-%d")
        lista = [v for v in archivio.scarti(None, 300) if (v.get("quando") or "") >= da]
    except Exception:
        return ""
    if not lista:
        return ""
    c = Counter(v.get("motivo_testo") or v.get("motivo") or "?" for v in lista)
    note = [f"· {v.get('pagina')}: {v['nota'][:140]}" for v in lista[-8:] if v.get("nota")]
    return ("\n\nScartati dall'archivio: " + str(len(lista)) + " (" + ", ".join(f"{k} {n}" for k, n in c.most_common())
            + ")" + ("\nUltime note:\n" + "\n".join(note) if note else ""))


def riepilogo(giorni: int = 30) -> str:
    return _riepilogo(giorni) + _scarti_archivio(giorni)


def _riepilogo(giorni: int = 30) -> str:
    d = _leggi()
    da = (dt.datetime.now() - dt.timedelta(days=giorni)).isoformat()
    voti = [v for v in d.values() if v.get("quando", "") >= da]
    if not voti:
        return ("Post valutati: ancora nessuno. Sotto ogni post ci sono 👍 Lo pubblico / 👎 Lo butto: "
                "più ne segni, più il conto è preciso.")
    righe = [f"Post valutati negli ultimi {giorni} giorni: {len(voti)}"]
    per_pagina: dict[str, Counter] = {}
    motivi = Counter()
    for v in voti:
        per_pagina.setdefault(v.get("pagina") or "?", Counter())[v["voto"]] += 1
        if v["voto"] == "giu":
            motivi[v.get("motivo") or "altro"] += 1
    for p, c in sorted(per_pagina.items(), key=lambda x: -sum(x[1].values())):
        tot = c["su"] + c["giu"]
        righe.append(f"· {p}: {c['su']} pubblicati, {c['giu']} buttati ({c['giu'] * 100 // max(tot, 1)}% scartati)")
    if motivi:
        righe.append("Perché li butti: " + ", ".join(f"{MOTIVI.get(k, k)} {n}" for k, n in motivi.most_common()))
    buoni = sum(c["su"] for c in per_pagina.values())
    scarto = sum(c["giu"] for c in per_pagina.values()) / max(len(voti), 1)
    eur, preparati = _spesa(giorni)
    if eur and preparati and buoni:
        righe.append(f"Spesa del bot nel periodo: {eur:.2f} € per {preparati} post preparati "
                     f"({eur / preparati:.2f} € a post). Con lo scarto che segni ({scarto:.0%}), "
                     f"un post buono costa circa {eur / preparati / max(1 - scarto, 0.05):.2f} €.")
    return "\n".join(righe)


def scartati_da_rifare(giorni: int = 7) -> list[tuple[str, str, str]]:
    """02/01 (Gabriele: "quelli che ho già dato da buttare su Telegram, le possiamo rifare?"): i post buttati negli
    ultimi giorni e non ancora rifatti, tranne quelli buttati per il contenuto (lì il problema è il post di
    partenza). [(job_id, pagina, motivo)] dal più vecchio."""
    limite = dt.datetime.now() - dt.timedelta(days=giorni)
    out = []
    for j, v in _leggi().items():
        if v.get("voto") != "giu" or v.get("rifatto") or v.get("motivo") == "contenuto":
            continue
        try:
            if dt.datetime.fromisoformat(v.get("quando", "")) < limite:
                continue
        except ValueError:
            continue
        out.append((j, v.get("pagina", ""), v.get("motivo", "")))
    return sorted(out, key=lambda x: int(x[0]) if x[0].isdigit() else 0)


def segna_rifatto(job_id: str) -> None:
    with _lock:
        d = _leggi()
        if job_id in d:
            d[job_id]["rifatto"] = dt.datetime.now().isoformat(timespec="seconds")
            _file().write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
