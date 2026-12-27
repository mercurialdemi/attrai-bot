"""Video col volto di Gabriele (27/12): le tecniche dei migliori comunicatori trasformate in schemi di copione.

/analizzareel <profilo> studia un comunicatore (fotogrammi + parole dette) e salva l'analisi.
/schemivideo mette insieme tutte le analisi salvate in 6-10 SCHEMI fissi (struttura, apertura, ritmo, gancio scritto).
/video [tema] scrive un copione sui nostri dolori usando a turno uno schema diverso: la rotazione la fa il codice,
non l'AI, così i video non escono tutti uguali (stesso errore dei caroselli da zero)."""
from __future__ import annotations

import json
import logging
from pathlib import Path

from . import config, pagine, writer

log = logging.getLogger(__name__)

PROFILI = ["theianchristianson", "kallawaymarketing", "marcushullaster", "gentlerainman", "rick_avenali"]

SCHEMI_TOOL = {
    "name": "schemi_video",
    "description": "Schemi di copione per video col volto",
    "input_schema": {"type": "object", "properties": {"schemi": {"type": "array", "items": {
        "type": "object", "properties": {
            "nome": {"type": "string", "description": "nome breve e chiaro, es. 'Osservazione sulle persone'"},
            "da_chi": {"type": "string", "description": "da quali profili viene"},
            "quando_usarlo": {"type": "string", "description": "per che tipo di tema o dolore funziona"},
            "passi": {"type": "array", "items": {"type": "string"},
                      "description": "la sequenza del parlato, passo per passo, con quanti secondi ciascuno"},
            "apertura": {"type": "string", "description": "come sono le prime parole (primi 2 secondi), con 2 formule"},
            "parlato": {"type": "string", "description": "regole del modo di parlare: frasi, ritmo, pause, tono"},
            "gancio_scritto": {"type": "string", "description": "il testo a schermo: dove, quante parole, che tipo"},
            "ripresa": {"type": "string", "description": "inquadratura, luce, sfondo, montaggio"},
            "durata": {"type": "string"}},
        "required": ["nome", "da_chi", "quando_usarlo", "passi", "apertura", "parlato", "gancio_scritto", "ripresa",
                     "durata"], "additionalProperties": False}}},
        "required": ["schemi"], "additionalProperties": False},
}

COPIONE_TOOL = {
    "name": "copione_video",
    "description": "Copione di un video col volto",
    "input_schema": {"type": "object", "properties": {
        "tema": {"type": "string"},
        "dolore": {"type": "string"},
        "manuale": {"type": "string", "description": "id del manuale collegato, o vuoto"},
        "gancio_scritto": {"type": "string", "description": "il testo a schermo dei primi secondi"},
        "copione": {"type": "array", "items": {"type": "string"},
                    "description": "le battute, una per riga, esattamente come vanno dette"},
        "indicazioni": {"type": "string", "description": "come girarlo: inquadratura, tono, pause, dove guardare"},
        "descrizione": {"type": "string", "description": "descrizione del reel con la CTA"}},
        "required": ["tema", "dolore", "manuale", "gancio_scritto", "copione", "indicazioni", "descrizione"],
        "additionalProperties": False},
}


def _dir() -> Path:
    return config.DATA_DIR / "analisi_reel"


def _da_github() -> dict[str, str]:
    """Le analisi fatte prima del 27/12 sera erano solo su GitHub (ramo diagnostica, reel/<profilo>/analisi.md)."""
    import base64
    import httpx
    from . import diagnostica
    if not diagnostica.enabled():
        return {}
    out = {}
    api = f"{diagnostica.API}/repos/{config.GITHUB_REPO}/contents/reel"
    try:
        with httpx.Client(timeout=60) as http:
            r = http.get(api, headers=diagnostica._h(), params={"ref": config.DIAG_BRANCH})
            for it in (r.json() if r.status_code == 200 else []):
                if it.get("type") != "dir" or it["name"] == "diventa_semidio":
                    continue
                f = http.get(f"{api}/{it['name']}/analisi.md", headers=diagnostica._h(),
                             params={"ref": config.DIAG_BRANCH})
                if f.status_code == 200:
                    t = base64.b64decode(f.json().get("content", "")).decode("utf-8", "replace")
                    if "(analisi in corso)" not in t[:40]:
                        out[it["name"]] = t
    except Exception as e:
        log.warning("Analisi reel non lette da GitHub: %s", e)
    return out


def analisi_salvate() -> dict[str, str]:
    out = _da_github()
    for f in sorted(_dir().glob("*.txt")):
        try:
            out[f.stem] = f.read_text(encoding="utf-8")
        except OSError:
            pass
    return out


def _schemi_file() -> Path:
    return config.DATA_DIR / "schemi_video.json"


def schemi() -> list[dict]:
    try:
        return json.loads(_schemi_file().read_text(encoding="utf-8"))
    except Exception:
        return []


def sintetizza() -> tuple[list[dict], list[str]]:
    """Dalle analisi salvate agli schemi fissi. Restituisce (schemi, profili mancanti tra quelli consigliati)."""
    an = analisi_salvate()
    mancanti = [p for p in PROFILI if p not in an]
    if not an:
        return [], mancanti
    testo = "\n\n".join(f"===== @{h} =====\n{t[:14000]}" for h, t in an.items())
    r = writer._tool_call(
        "Sei uno stratega di video brevi. Qui sotto ci sono le analisi dei reel dei migliori comunicatori su "
        "Instagram (fotogrammi e parole dette). Ricava 6-10 SCHEMI DI COPIONE diversi tra loro e riutilizzabili per i "
        "video col volto di Gabriele (AttraiSeduci: psicologia maschile, attrazione, seduzione, dinamiche sociali; "
        "pubblico di uomini italiani; tono diretto e crudo, mai romantico). Ogni schema deve essere concreto e "
        "seguibile alla lettera: sequenza dei passi con i secondi, com'è la prima frase, regole del parlato, testo "
        "a schermo, ripresa. Tieni gli schemi davvero diversi (storia, osservazione, smonto un mito, consiglio "
        "pratico, domanda...). Basati solo su quello che c'è nelle analisi.",
        [{"type": "text", "text": testo}], SCHEMI_TOOL, model=config.CAPTION_MODEL, max_tokens=12000)
    sc = [s for s in r.get("schemi") or [] if s.get("nome")]
    if sc:
        _schemi_file().write_text(json.dumps(sc, ensure_ascii=False, indent=1), encoding="utf-8")
    return sc, mancanti


def testo_schemi(sc: list[dict]) -> str:
    righe = []
    for i, s in enumerate(sc, 1):
        righe.append(f"{i}. {s['nome'].upper()} (da {s['da_chi']}, {s['durata']})\n"
                     f"Quando: {s['quando_usarlo']}\n"
                     + "\n".join(f"  · {p}" for p in s["passi"])
                     + f"\nApertura: {s['apertura']}\nParlato: {s['parlato']}\n"
                       f"Scritta: {s['gancio_scritto']}\nRipresa: {s['ripresa']}")
    return "\n\n".join(righe)


def _uso_file() -> Path:
    return pagine._base_data() / "video_fatti.json"


def _usati() -> list[dict]:
    try:
        return json.loads(_uso_file().read_text(encoding="utf-8"))
    except Exception:
        return []


def prossimo_schema(sc: list[dict], scelto: int | None = None) -> dict:
    if scelto and 1 <= scelto <= len(sc):
        return sc[scelto - 1]
    usati = [u.get("schema") for u in _usati()]
    conta = {s["nome"]: usati.count(s["nome"]) for s in sc}
    ultimo = usati[-1] if usati else None
    candidati = sorted(sc, key=lambda s: (conta[s["nome"]], s["nome"] == ultimo))
    return candidati[0]


def scrivi_copione(brand: dict, rules: list[dict], tema: str = "", scelto: int | None = None) -> tuple[dict, dict]:
    sc = schemi()
    if not sc:
        raise RuntimeError("Prima servono gli schemi: lancia /schemivideo.")
    s = prossimo_schema(sc, scelto)
    fatti = _usati()[-25:]
    voci = {str(m.get("id")): m for m in (brand.get("manuali") or []) if isinstance(m, dict) and m.get("id")}
    manuali = "\n".join(f"- {k}: {str(m.get('dolori') or m.get('nome') or '')[:400]}" for k, m in voci.items())
    system = (
        f"Scrivi il copione di un video col volto di Gabriele per la pagina {brand.get('nome', '')}. Gabriele parla "
        "in camera, in italiano parlato e naturale, come parla davvero un ragazzo italiano: niente frasi da libro, "
        "niente traduzioni dall'inglese. Segui ALLA LETTERA lo schema dato: passi, durata, apertura, regole del "
        "parlato, scritta a schermo. Parti da un dolore vero del pubblico, non dal prodotto. Il video non vende a "
        "voce: la CTA verso il manuale (o segui la pagina) va solo nella descrizione, e non descrive il manuale.\n\n"
        "MODO DI PENSARE DELLA PAGINA:\n" + writer.guida_pagina(brand)[:6000]
        + "\n\nMANUALI:\n" + (manuali or "(nessuno)") + writer._rules_block(rules))
    req = (f"Tema chiesto da Gabriele: {tema}\n" if tema else "Scegli tu un dolore forte del pubblico.\n")
    req += ("\nSCHEMA DA USARE:\n" + testo_schemi([s])
            + ("\n\nVideo già fatti (non ripetere il tema):\n" + "\n".join(f"- {u.get('tema')}" for u in fatti)
               if fatti else ""))
    c = writer._tool_call(system, [{"type": "text", "text": req}], COPIONE_TOOL, model=config.CAPTION_MODEL,
                          max_tokens=4000)
    c["copione"] = [writer.clean_text(x) for x in c.get("copione") or [] if x.strip()]
    try:
        f = _uso_file()
        f.write_text(json.dumps((_usati() + [{"tema": c.get("tema"), "schema": s["nome"]}])[-80:],
                                ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return c, s


def testo_copione(c: dict, s: dict) -> str:
    return (f"🎬 VIDEO · schema: {s['nome']} · {s['durata']}\nTema: {c.get('tema')}\nDolore: {c.get('dolore')}\n\n"
            f"SCRITTA A SCHERMO: {c.get('gancio_scritto')}\n\nCOPIONE\n" + "\n".join(c.get("copione") or [])
            + f"\n\nCOME GIRARLO\n{c.get('indicazioni')}\n\nDESCRIZIONE\n{writer.censor(c.get('descrizione') or '')}")
