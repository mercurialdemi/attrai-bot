"""Storie Instagram (9:16) per la pagina corrente, nel formato del prompt di Gabriele (2/11).

- /storie                 -> il bot propone 6 temi (didattiche, di vendita se la pagina ha manuali, box domande)
- /storie 3               -> crea la serie del tema 3 della proposta
- /storie <tema>          -> serie didattica sul tema
- /storie vendita <tema>  -> forza il tipo: didattica, vendita, domande
- /storie pas <tema>      -> forza una delle 6 strutture (pas, bab, epifania, mito, scqa, ciclo)
- foto del box domande con "risposta" (o /risposta <domanda>) -> risposta in 3 slide

Una serie = 3-4 slide con la stessa foto, costruita su una delle 6 strutture di brands/comuni/storie_strutture.yaml
(scelta a rotazione). Le serie di vendita alternano la chiusura col manuale citato e quella senza citarlo. Il prompt
è in brands/comuni/storie_prompt.md (modificabile). Grafica fatta dal codice (gratis): foto della pagina
(assets/storie_sfondi/<pagina>/<categoria>_NN.jpg) con velo nero al 55%, rettangoli neri pieni a sinistra, testo
bianco Carlito Bold con le parole chiave in rosso, handle in basso a destra. Esce anche il file per Canva.
"""
from __future__ import annotations

import json
import logging
import random
import re
from datetime import datetime, timezone
from pathlib import Path

import yaml
from PIL import Image, ImageDraw

from . import pagine, config, costi, textslide, writer

log = logging.getLogger(__name__)

W, H = 1080, 1920
TOP_SAFE, BOTTOM_SAFE = 270, 420          # zone coperte dall'interfaccia di Instagram (nome in alto, risposte in basso)
TIPI = ["didattica", "vendita", "domande", "lancio"]
TIPI_TEMI = ["didattica", "vendita", "domande"]   # il lancio si chiede apposta (/storie lancio ...), non si propone
SINONIMI = {"didattico": "didattica", "didattiche": "didattica", "marketing": "vendita", "lancio": "lancio", "prelancio": "lancio", "hype": "lancio", "countdown": "lancio", "uscita": "lancio", "manuale": "vendita",
            "vendite": "vendita", "domanda": "domande", "box": "domande", "qa": "domande", "risposte": "domande"}

# colori per pagina (sfondo a tinta unita, accento per i titoli)
PALETTE_PAGINA = {
    "attraiseduci":     {"bg": (12, 12, 12),  "accento": "#E5605A"},
    "resetrelazionale": {"bg": (196, 88, 28), "accento": "#FFE2C2"},
    "ilpensatore":      {"bg": (18, 38, 74),  "accento": "#8FB8FF"},
    "amoreinfedele":    {"bg": (74, 14, 28),  "accento": "#F2B8C6"},
    "ascesamentale":    {"bg": (22, 22, 22),  "accento": "#D4A853"},
}



def _proposte_file() -> Path:
    return config.DATA_DIR / "storie_proposte.json"


def _storico_file() -> Path:
    return config.DATA_DIR / "storie_fatte.json"


def _storico() -> list[dict]:
    try:
        return json.loads(_storico_file().read_text(encoding="utf-8"))
    except Exception:
        return []


def _ricorda(item: dict) -> None:
    h = (_storico() + [item])[-60:]
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _storico_file().write_text(json.dumps(h, ensure_ascii=False), encoding="utf-8")


def _profilo(brand: dict) -> str:
    manuali = "\n".join(f"- {m['nome']} (titolo: \"{(m.get('titoli') or [m['nome']])[0]}\"): "
                        f"{' '.join(str(m.get('dolori', '')).split())[:500]}" for m in brand.get("manuali") or [])
    return (f"PAGINA: {brand['nome']} (@{brand.get('handle', '')})\n"
            f"PUBBLICO: {brand.get('pubblico') or '-'}\n"
            f"DI COSA PARLA: {' '.join(str(brand.get('temi_report') or brand.get('posizionamento') or '').split())}\n"
            f"POSIZIONAMENTO: {' '.join(str(brand.get('posizionamento') or '').split())}\n"
            f"TONO: {' '.join(brand.get('tono') or [])}\n"
            + (f"VOCE DELLE STORIE (ha la precedenza sul tono qui sopra): {' '.join(str(brand['storie_voce']).split())}\n"
               if brand.get("storie_voce") else "")
            + (("LEVE DELLE STORIE (esempi di dolori da usare a rotazione, sviluppandoli a modo tuo):\n"
                + "\n".join(f"- {' '.join(str(x).split())}" for x in brand["storie_leve"]) + "\n")
               if brand.get("storie_leve") else "")
            + f"MANUALI IN VENDITA:\n{manuali or '- nessuno: niente storie di vendita; chiudi con condividi o rispondi'}\n"
            f"PAROLE DA CENSURARE (penultima lettera con *): {', '.join(brand.get('parole_censurate') or [])}"
            + (f"\n\nGUIDA EDITORIALE DELLA PAGINA (scritta da Gabriele: ha la precedenza su voce, pubblico, temi e "
               f"scelta del manuale; il FORMATO delle storie e la chiusura col link restano quelli del prompt qui sotto, "
               f"niente sondaggi né 'link in bio'). IMPORTANTE: proponi SOLO i manuali dell'elenco MANUALI della pagina; quelli citati nella guida ma non in elenco non sono ancora in vendita, non nominarli. \n{writer.guida_pagina(brand)}" if writer.guida_pagina(brand) else ""))


# ---------------------------------------------------------------- temi

TEMI_TOOL = {
    "name": "temi_storie",
    "description": "Propone temi per serie di storie Instagram.",
    "input_schema": {"type": "object", "properties": {"temi": {"type": "array", "items": {"type": "object", "properties": {
        "tipo": {"type": "string", "enum": TIPI_TEMI},
        "tema": {"type": "string", "description": "Il tema in una frase concreta (il dolore o la situazione precisa)."},
        "perche": {"type": "string", "description": "Perché funziona per questo pubblico, in poche parole."},
    }, "required": ["tipo", "tema", "perche"]}}}, "required": ["temi"]},
}


def proponi_temi(brand: dict) -> list[dict]:
    fatti = [f"{s.get('tipo')}: {s.get('tema')}" for s in _storico()[-60:]]
    vendita = 3 if brand.get("manuali") else 0
    # 12/11 (Gabriele): i temi partono da quello che rende davvero (studio dei caroselli virali della pagina)
    try:
        sv = writer.load_style().get("studio_virali") or {}
    except Exception:
        sv = {}
    # 17/11 (Gabriele): su Potere Sociale servono storie miste seduzione + potere per il bundle; su AttraiSeduci ogni tanto
    mix = ""
    if any("potere" in (m.get("id") or "") for m in brand.get("manuali") or []):
        slug = pagine.corrente()
        mix = ("\nMIX SEDUZIONE + POTERE (per il bundle AttraiSeduci + Potere Sociale): "
               + ("almeno 2 degli 8 temi" if slug == "poteresociale" else
                  "almeno 3 degli 8 temi, e ALMENO 2 DEI TEMI DI VENDITA sono per il bundle (Gabriele 20/11 e 18/12: le "
                  "storie di vendita erano quasi sempre per il solo manuale di seduzione, servono tante storie col bundle)")
               + " deve unire le due cose: come la posizione di un uomo nel gruppo, il rispetto che ottiene e il suo "
               "frame cambiano l'attrazione di lei (es. ignorato al tavolo mentre lei guarda; dice sempre sì agli "
               "amici e lei lo sente; un altro prende la parola e lei si gira verso di lui). Se è di vendita, il "
               "manuale è il bundle. Nei temi di VENDITA scrivi all'inizio del tema il manuale tra parentesi quadre, "
               "es. [bundle], [seduzione], [friendzone].")
    dati = ("\nTEMI E DOLORI CHE RENDONO DI PIÙ SU QUESTA PAGINA (dai post virali, dal più forte):\n"
            + "\n".join(f"- {t}" for t in (sv.get("temi") or [])[:12])) if sv.get("temi") else ""
    richiesta = (f"Proponi 8 temi per serie di storie: {7 - vendita} didattica, {vendita} vendita, 1 domande "
                 "(box domande). Parti dai dolori che rendono di più (sotto, se ci sono): ogni tema è una situazione "
                 "precisa che il lettore riconosce come sua, con dentro un meccanismo che può sorprenderlo. Tutti "
                 "diversi tra loro" + (" e diversi da quelli già fatti:\n" + "\n".join(fatti) if fatti else ".")
                 + "\nVARIARE SEMPRE (Gabriele 30/11): non basta cambiare le parole. Ogni tema nuovo deve avere un "
                 "DOLORE diverso dalle ultime 10 serie (non lo stesso dolore detto con un'altra scena), un momento "
                 "diverso della storia con lei (prima di conoscerla, la chat, l'appuntamento, la coppia, la rottura, "
                 "dopo), e un angolo diverso (errore da smontare, meccanismo nella testa di lei, verità scomoda, "
                 "scena quotidiana, confronto tra due uomini). Nei temi di vendita ruota i manuali." + mix + dati)
    out = writer._tool_call("Sei lo stratega delle storie Instagram di una pagina italiana.\n" + _profilo(brand),
                            [{"type": "text", "text": richiesta}], TEMI_TOOL, model=config.CLAUDE_MODEL, max_tokens=6000)
    temi = [t for t in out.get("temi") or [] if t.get("tipo") in TIPI_TEMI and (t.get("tema") or "").strip()][:8]
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _proposte_file().write_text(json.dumps(temi, ensure_ascii=False), encoding="utf-8")
    return temi


def proposta(n: int) -> dict | None:
    try:
        temi = json.loads(_proposte_file().read_text(encoding="utf-8"))
        return temi[n - 1] if 1 <= n <= len(temi) else None
    except Exception:
        return None


def capisci_richiesta(testo: str) -> tuple[str | None, str]:
    """'vendita friendzone e gelosia' -> ('vendita', 'friendzone e gelosia'); 'gelosia' -> (None, 'gelosia').
    Una struttura scritta prima del tema (es. 'vendita pas gelosia') resta nel tema: la legge struttura_chiesta."""
    parole = (testo or "").strip().split(maxsplit=1)
    if parole:
        t = SINONIMI.get(parole[0].lower(), parole[0].lower())
        if t in TIPI:
            return t, (parole[1] if len(parole) > 1 else "")
    return None, (testo or "").strip()


# ---------------------------------------------------------------- le 6 strutture (Gabriele, 6/11)

def strutture() -> dict:
    p = config.ROOT / "brands" / "comuni" / "storie_strutture.yaml"
    try:
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except Exception as e:
        log.warning("Strutture delle storie non lette: %s", e)
        return {}


def struttura_chiesta(tema: str) -> tuple[str | None, str]:
    """'pas gelosia dopo la rottura' -> ('pas', 'gelosia dopo la rottura')."""
    parole = (tema or "").strip().split(maxsplit=1)
    if parole:
        w = parole[0].lower().strip(":,.")
        for k, v in strutture().items():
            if w == k or w in [str(x).lower() for x in v.get("parole") or []]:
                return k, (parole[1] if len(parole) > 1 else "")
    return None, (tema or "").strip()


def scegli_struttura(tipo: str, chiesta: str | None = None) -> str | None:
    """La struttura chiesta, oppure quella adatta al tipo usata meno di recente (rotazione, niente ripetizioni)."""
    tutte = strutture()
    if chiesta in tutte:
        return chiesta
    adatte = [k for k, v in tutte.items() if tipo in (v.get("tipi") or ["didattica", "vendita"])]
    if not adatte:
        return None
    usate = [h.get("struttura") for h in _storico()]
    def ultima(k):                      # indice dell'ultimo uso (-1 = mai usata)
        return max((i for i, u in enumerate(usate) if u == k), default=-1)
    meno = min(ultima(k) for k in adatte)
    return random.choice([k for k in adatte if ultima(k) == meno])


def modo_cta() -> str:
    """Le serie di vendita alternano: manuale citato / non citato (Gabriele: 'teniamo entrambe le opzioni')."""
    ultimi = [h.get("cta") for h in _storico() if h.get("cta")]
    return "non_citato" if ultimi and ultimi[-1] == "citato" else "citato"


def _testo_struttura(k: str | None) -> str:
    v = strutture().get(k or "") or {}
    if not v:
        return ""
    passi = "\n".join(f"  Slide {i}: {t}" for i, t in enumerate(v.get("slide") or [], 1))
    return (f"STRUTTURA DELLA SERIE: {v.get('nome', k)} (categoria: {v.get('categoria', '')}). "
            f"{len(v.get('slide') or [])} passaggi; se un passaggio è segnato facoltativo puoi fare 3 slide. "
            f"Ogni riga dice la FUNZIONE della slide: scrivila con parole tue, non copiare le parole della "
            f"descrizione (niente 'Oggi:', 'Ora immagina', 'La differenza tra i due è una sola').\n{passi}")


def riepilogo_strutture(chiave: str = "") -> str:
    """/strutture: le 6 strutture, quale tocca adesso, le ultime serie fatte. /strutture pas: il dettaglio di una."""
    tutte = strutture()
    k, _ = struttura_chiesta(chiave)
    if k:
        v = tutte[k]
        passi = "\n".join(f"{i}. {t}" for i, t in enumerate(v.get("slide") or [], 1))
        return (f"{v.get('nome', k)}\nCategoria: {v.get('categoria', '')} · per serie: {', '.join(v.get('tipi') or [])}\n"
                f"Da forzare con: /storie {'vendita ' if 'vendita' in (v.get('tipi') or []) else ''}{k} <tema>\n\n{passi}")
    nomi = {kk: vv.get("nome", kk) for kk, vv in tutte.items()}
    righe = ["Le 6 strutture delle storie (scritte /strutture pas per vederne una per intero):"]
    for kk, vv in tutte.items():
        righe.append(f"· {kk}: {vv.get('nome', kk)} ({', '.join(vv.get('tipi') or [])})")
    prossime = {t: scegli_struttura(t) for t in ("didattica", "vendita")}
    righe.append(f"\nProssima a rotazione: didattica → {nomi.get(prossime['didattica'], '-')}; "
                 f"vendita → {nomi.get(prossime['vendita'], '-')} (manuale {modo_cta().replace('_', ' ')})")
    fatte = [h for h in _storico() if h.get("tema")][-10:]
    if fatte:
        righe.append("\nUltime serie fatte:")
        for h in reversed(fatte):
            quando = (h.get("quando") or "")[:10]
            st = h.get("struttura") or ("risposta box" if str(h.get("tipo", "")).startswith("risposta") else "-")
            cta = {"citato": ", manuale citato", "non_citato": ", manuale non citato"}.get(h.get("cta") or "", "")
            righe.append(f"· {quando} · {h.get('tipo')} · {st}{cta} · {h.get('tema')}")
    righe.append("\nI temi proposti li vedi con /storie. Per cambiare una struttura dimmelo in chat (sta nel file "
                 "brands/comuni/storie_strutture.yaml).")
    return "\n".join(righe)


# Gabriele 27/11: "per le storie deve seguire bene il mio pensiero e saper creare bene hype"
LANCIO_TESTO = (
    "Serie di LANCIO (hype) per un manuale in uscita. Dal tema capisci QUALE manuale e la FASE; se la fase non c'è, "
    "deducila, e se non si capisce fai l'annuncio. Fasi:\n"
    "- annuncio: sta arrivando qualcosa su questo dolore. Non dire tutto: niente prezzo, il titolo puoi tenerlo per dopo.\n"
    "- lavori: dietro le quinte (lo stiamo completando): un assaggio vero del contenuto, una domanda a cui il manuale risponde.\n"
    "- data: esce il giorno X alle Y (solo date e orari scritti nel tema).\n"
    "- vigilia: domani alle Y.\n"
    "- uscita: è uscito; prezzo di lancio e copie scontate SOLO come scritti nel tema o nei dati del manuale; chiusura "
    "col manuale citato per titolo e 'Ti lascio il link qua.'\n"
    "- ultime copie / riapertura: solo se il tema lo dice, con i numeri del tema.\n"
    "COME SI CREA HYPE:\n"
    "- Si parte sempre dal DOLORE del lettore, letto con la visione della pagina, non dalle caratteristiche del libro: "
    "prima deve pensare 'questo parla di me', poi scopre che sta arrivando la risposta.\n"
    "- Rivela a pezzi: ogni serie dà un assaggio vero (un'idea forte del manuale, un meccanismo, il nome di un "
    "capitolo) e lascia aperta una domanda che solo il manuale chiude. Mai riassumere tutto il libro.\n"
    "- Il lettore è dentro: lo sa prima degli altri, vede il dietro le quinte.\n"
    "- Date e orari concreti battono 'presto' e 'a breve'.\n"
    "- Nelle storie niente parole da commentare o da rispondere (Gabriele 29/11: le parole funzionano nei post, "
    "nelle storie vuole i clic sul link). Prima dell'uscita chiudi con data e ora e lo sticker conto alla "
    "rovescia di Instagram; all'uscita chiudi con lo sticker link al manuale.\n"
    "- Scarsità e urgenza SOLO vere (prezzo di lancio, copie, data). MAI inventare numeri di richieste, vendite, "
    "messaggi ricevuti o testimonianze: se il tema li riporta, usali uguali, altrimenti non parlarne.\n"
    "- Niente toni da televendita ('imperdibile', 'occasione unica', esclamativi a raffica): l'hype nasce dalla "
    "tensione e dal dolore, non dagli aggettivi.\n"
    "FORMATO DEL LANCIO (Gabriele 10/12: 'così non convertono'). Una storia si legge in 3 secondi, quindi:\n"
    "- 3 o 4 slide (mai di più), UNA sola idea per slide, MASSIMO 30 parole per slide, 1-2 blocchi brevi (non muri di testo).\n"
    "- Slide 1: il momento esatto del dolore in 1-2 frasi grandi (es. 'Ha letto alle 21. Sono le 23.'). MAI aprire "
    "con 'Finalmente è uscito' o 'è disponibile': la notizia non interessa finché il lettore non si è riconosciuto. "
    "Nella metà alta resta lo spazio per lo sticker SONDAGGIO: scrivilo in sticker_testo come 'Domanda? / "
    "Risposta 1 / Risposta 2' (es. 'Ti è mai successo? / Sì / Troppe volte').\n"
    "- Slide 2: la falsa credenza ribaltata in 1-2 frasi ('Non è amore che cresce. È un'abitudine che si stringe').\n"
    "- Slide 3: la notizia (titolo esatto del manuale, uscito oggi) + 2-3 promesse concrete brevissime, dette come "
    "azioni su quel momento ('cosa fare nei 10 minuti in cui l'ansia sale').\n"
    "- Ultima slide: solo l'offerta vera, chiara in un colpo d'occhio: prezzo nuovo e vecchio, la condizione vera "
    "(es. 'solo per le prime 30 copie'), cosa è incluso, e 'Tocca il link qui sotto'. Lo sticker link va subito "
    "sotto il testo. Rispetta ESATTAMENTE l'offerta scritta nei dati del manuale (es. un bonus incluso per tutti "
    "non diventa 'in omaggio alle prime 30 copie').")

CTA_TESTO = {
    "citato": "Chiusura di vendita col MANUALE CITATO (titolo + 'trovi esattamente: 3 cose concrete' + 'Ti lascio il link qua.').",
    "non_citato": "Chiusura di vendita col MANUALE NON CITATO: niente titolo né contenuti, solo dolore, costo del non "
                  "agire e 'Ho scritto un manuale che ti spiega come [risultato] senza [rischio]… ti lascio il link "
                  "qua.' Il titolo si può omettere, ma deve essere SEMPRE chiaro che il link porta a un libro/manuale "
                  "(mai un link a qualcosa mai nominato).",
}


# ---------------------------------------------------------------- testi (formato del prompt di Gabriele, 2/11)

SFONDI = ["sicura", "distante", "elegante", "primo_piano", "complice"]   # complice = ride, sembra amica (friendzone)
AUTORI_BASE = ["Robert Greene", "Rollo Tomassi", "Neil Strauss", "Mystery", "David DeAngelo", "Esther Perel"]

_SLIDE = {"type": "object", "properties": {
    "blocchi": {"type": "array", "items": {"type": "string"},
                "description": "1-3 blocchi di testo, ognuno un ragionamento compiuto di 3-5 righe; parole chiave tra **...**."},
}, "required": ["blocchi"]}

STORIE_TOOL = {
    "name": "serie_storie",
    "description": "Una serie di storie Instagram pronte (3-4 slide secondo la struttura; 1 slide per il box domande).",
    "input_schema": {"type": "object", "properties": {
        "tesi": {"type": "string", "description": "PRIMA di scrivere: l'UNICA idea che il lettore deve portarsi via, in una frase semplice. Tutta la serie serve a farcelo arrivare da solo."},
        "filo": {"type": "array", "items": {"type": "string"}, "description": "PRIMA di scrivere: una riga per slide, in ordine: cosa fa capire quella slide e quale domanda lascia nella testa del lettore, a cui risponde la slide dopo. Nessuna slide introduce un argomento nuovo."},
        "tipo": {"type": "string", "enum": TIPI},
        "sfondo": {"type": "string", "enum": SFONDI, "description": "Categoria di foto di sfondo più coerente col tema."},
        "slides": {"type": "array", "items": _SLIDE},
        "sticker_testo": {"type": "string", "description": "Box domande: il testo dello sticker DOMANDA (breve). Lancio: lo sticker SONDAGGIO della prima slide ('Domanda? / Risposta 1 / Risposta 2'). Altrimenti vuoto."},
    }, "required": ["tesi", "filo", "tipo", "sfondo", "slides", "sticker_testo"]},
}


def _prompt_base() -> str:
    p = config.ROOT / "brands" / "comuni" / "storie_prompt.md"
    try:
        return "\n".join(r for r in p.read_text(encoding="utf-8").splitlines() if not r.startswith("#"))
    except Exception:
        return ""


def _system(brand: dict, rules: list[dict]) -> str:
    autori = brand.get("storie_autori") or AUTORI_BASE
    manuali = [f"\"{(m.get('titoli') or [m['nome']])[0]}\"" for m in brand.get("manuali") or []]
    return ("Sei il copywriter delle storie Instagram di una pagina italiana.\n" + _profilo(brand) + "\n"
            f"AUTORI che puoi nominare (solo per idee davvero loro): {', '.join(autori)}\n"
            f"TITOLI DEI MANUALI: {', '.join(manuali) or 'nessuno (niente vendita)'}\n\n"
            + _prompt_base()
            + "\n\nPRIMA SLIDE CON LA SCENA (Gabriele 02/01): chi arriva deve capire subito di cosa si parla e "
              "rivedersi. La prima slide mostra la situazione concreta (con chi, dove, cosa è stato detto) e poi la "
              "frase che la ribalta. Mai titoli che rimandano a qualcosa non ancora mostrato ('quel \"decidi tu\"', "
              "'quella sensazione', 'quella frase').\n"
            + "\n\nREGOLE FISSE DI GABRIELE (hanno la precedenza):\n"
            + "\n".join(f"- {r['text']}" for r in rules))


# Gabriele 20/12: "un formato per tipo" + "più formati grafici". Si può sempre forzare scrivendolo nel tema.
# Gabriele 22/12 (storie di lancio): "questo format mi piace molto a livello grafico, potremmo tenerlo sempre".
FORMATO_PER_TIPO = {"didattica": "monocolore", "vendita": "monocolore", "lancio": "monocolore",
                    "domande": "monocolore"}


def scegli_formato(tema: str, tipo: str | None) -> tuple[str, str]:
    """Il formato grafico è fisso per tipo di serie (FORMATO_PER_TIPO); "monocolore ...", "classico ...",
    "copertina ..." all'inizio del tema lo forzano."""
    m = re.match(r"\s*(monocolore|mono|tinta unita|classic[oa]|copertina)\b[\s:,-]*", tema or "", re.I)
    if m:
        k = m.group(1).lower()
        f = "classico" if k.startswith("classic") else ("copertina" if k == "copertina" else "monocolore")
        return f, tema[m.end():]
    return FORMATO_PER_TIPO.get(tipo or "didattica", "monocolore"), tema


def scrivi(brand: dict, tema: str, tipo: str | None, rules: list[dict]) -> dict:
    chiesta, tema = struttura_chiesta(tema)
    formato, tema = scegli_formato(tema, tipo)
    if tipo is None:
        tipo = "didattica"
    if tipo in ("vendita", "lancio") and not brand.get("manuali"):
        tipo = "didattica"
    struttura = scegli_struttura(tipo, chiesta) if tipo not in ("domande", "lancio") else None
    if struttura and tipo not in (strutture()[struttura].get("tipi") or [tipo]):
        tipo = (strutture()[struttura].get("tipi") or [tipo])[0]        # es. SCQA chiesta per la vendita: è didattica
    cta = modo_cta() if tipo == "vendita" else ""
    bundle = False
    if tipo == "vendita" and _ha_bundle(brand):
        # Gabriele 18/12: "ci servono tante storie con la CTA al bundle, non le fa mai". Si chiede con la parola
        # "bundle" nel tema; altrimenti una serie di vendita su due va al bundle (se non è già indicato un manuale).
        if re.search(r"\bbundle\b", tema, re.I):
            bundle = True
        elif not re.match(r"\s*\[", tema):
            ultime = [h for h in _storico() if h.get("tipo") == "vendita"][-1:]
            bundle = not (ultime and ultime[0].get("manuale") == "bundle")
        if bundle and not re.match(r"\s*\[", tema):
            tema = "[bundle] " + tema
    richiesta = {
        "didattica": "Serie DIDATTICA: chiusura senza vendere.\n" + _testo_struttura(struttura),
        "vendita": ("Serie di VENDITA, col manuale più adatto al tema (se il tema indica il manuale tra parentesi "
                    "quadre, es. [bundle], usa QUEL manuale; il bundle è AttraiSeduci + Potere Sociale).\n" + _testo_struttura(struttura) + "\n"
                    + CTA_TESTO.get(cta, "")),
        "lancio": LANCIO_TESTO,
        "domande": ("BOX DOMANDE: 1 slide sola. Un blocco di 3-4 righe che apre il tema con un gancio e invita a fare "
                    "la domanda che non farebbero a nessuno (la metà alta resta libera per lo sticker DOMANDA). "
                    "Scrivi anche sticker_testo, breve (es. 'Chiedimi tutto su [tema]')."),
    }[tipo]
    if formato in ("monocolore", "copertina"):
        from . import storie_mono
        richiesta += "\n" + storie_mono.ISTRUZIONI
        if formato == "copertina":
            richiesta += ("\nFORMATO COPERTINA: il testo sta nella metà BASSA della storia (sopra c'è la foto): "
                          "titolo di massimo 6 parole e 25-40 parole in tutto per slide.")
        if tipo == "domande":
            richiesta += "\n" + storie_mono.ISTRUZIONI_DOMANDE
    out = writer._tool_call(_system(brand, rules),
                            [{"type": "text", "text": f"Tema: {tema}\n{richiesta}\nScrivi con lo strumento serie_storie."}],
                            STORIE_TOOL, model=config.STORIE_MODEL, max_tokens=4000, cache_ora=True)
    out = _revisione(brand, rules, out, STORIE_TOOL, f"Tema: {tema}\n{richiesta}")
    if tipo in ("vendita", "lancio") and not _nomina_manuale(out, brand):
        # Gabriele 08/12: "non puoi mettermi un link di un manuale mai citato" -> si rifà la chiusura
        out = _revisione(brand, rules, out, STORIE_TOOL, f"Tema: {tema}\n{richiesta}\nERRORE DA CORREGGERE: "
                         "l'ultima slide manda al link ma non dice mai che è un manuale/libro. Riscrivi la chiusura "
                         "dicendo che è un manuale scritto da noi (es. 'ho scritto un manuale che…'), poi il link.")
    if tipo == "lancio":
        lunghe = [i + 1 for i, sl in enumerate(out.get("slides") or [])
                  if len(" ".join(sl.get("blocchi") or []).replace("**", "").split()) > (60 if formato == "monocolore" else 38)]
        if lunghe:
            # Gabriele 10/12: storie di lancio con muri di testo non convertono
            out = _revisione(brand, rules, out, STORIE_TOOL, f"Tema: {tema}\n{richiesta}\nERRORE DA CORREGGERE: le "
                             f"slide {lunghe} sono troppo lunghe. Accorciale: una sola idea per slide, massimo "
                             f"{50 if formato == 'monocolore' else 30} parole, stesso senso, stessa offerta.")
    out["tipo"] = tipo
    out["formato"] = formato
    out["_bundle"] = bundle
    out["struttura"] = struttura or ""
    out["cta"] = cta
    out["slides"] = (out.get("slides") or [])[:1 if tipo == "domande" else 4]
    _pulisci(out, brand)
    return out


def _ha_bundle(brand: dict) -> bool:
    ids = " ".join(m.get("id") or "" for m in brand.get("manuali") or [])
    return "bundle" in ids or ("potere" in ids and pagine.corrente() in ("attraiseduci", "poteresociale"))


def _nomina_manuale(out: dict, brand: dict) -> bool:
    import re as _re
    testo = " ".join(b for s in out.get("slides") or [] for b in (s.get("blocchi") or [])).lower().replace("’", "'")
    titoli = [t.lower() for m in brand.get("manuali") or [] for t in (m.get("titoli") or [m.get("nome", "")]) if t]
    return any(t in testo for t in titoli) or bool(_re.search(r"\b(libr[oi]|manual[ei]|guida)\b", testo))


def _revisione(brand: dict, rules: list[dict], bozza: dict, tool: dict, richiesta: str) -> dict:
    """Secondo passaggio da editor: rilegge la serie come un copywriter italiano e la riscrive dove suona da AI,
    non scorre o ha errori (Gabriele, 8/11). Se fallisce si tiene la bozza."""
    import json as _json
    try:
        testo = ("Sei l'EDITOR della pagina. Qui sotto c'è la bozza di una serie di storie scritta da un collega. "
                 "Rileggila come la leggerebbe un follower e riscrivila dove serve, seguendo il prompt (soprattutto "
                 "RITMO E VOCE e PROFONDITÀ):\n"
                 "- elimina tutto ciò che suona da AI: frasi da libro, metafore accumulate, aforismi in fila, formule "
                 "ripetute, aperture meccaniche, frasi che sembrano prese dalle istruzioni ('Oggi:', 'Ora immagina', "
                 "'La differenza è una sola', 'X lo spiega bene'), cliché ('psicologo gratis', 'cerotto');\n"
                 "- il lieto fine facile non esiste: niente 'e dopo qualche giorno è lei a cercarti';\n"
                 "- PRIMA controlla il filo: scrivi la tesi (una sola idea) e una riga per slide con la domanda che "
                 "ogni slide lascia aperta e che la slide dopo risolve. Ogni blocco che introduce un pensiero nuovo, "
                 "non collegato al precedente, va tolto o riscritto: il lettore non deve mai essere 'sballottato';\n"
                 "- deve essere un discorso unico e fluido dalla prima all'ultima slide, con un'idea forte e chiara; "
                 "il valore o la CTA arrivano in modo naturale, come conseguenza logica del ragionamento (mai uno "
                 "stacco da spot);\n"
                 "- formato a blocchi (2-3 per slide, scritti di seguito, senza a capo), parole rosse **…** sui "
                 "concetti chiave; la prima slide breve e intrigante, deve fermare lo scroll;\n"
                 "- LA PRIMA SLIDE METTE IL LETTORE NELLA SCENA (Gabriele 02/01: 'Quel \"decidi tu\" ti sta "
                 "misurando' è decontestualizzato: chi arriva non capisce di cosa si parla e non si rivede). Prima "
                 "la situazione concreta che il lettore ha vissuto, con chi, dove, cosa ha detto lei o lui ('Le "
                 "chiedi dove andare a cena e lei risponde: \"decidi tu\"'), poi la frase che la ribalta. Mai un "
                 "titolo che cita una cosa che il lettore non sa ancora: ogni riferimento ('quel', 'quella frase', "
                 "'quella sensazione') deve essere già stato mostrato;\n"
                 "- correggi ogni errore di italiano e ogni salto logico;\n"
                 "- tieni la stessa struttura, lo stesso numero di slide, lo stesso tipo di chiusura, sfondo e "
                 "domanda (se c'è). Se una frase è già perfetta, lasciala.\n\n"
                 f"RICHIESTA ORIGINALE: {richiesta}\n\nBOZZA:\n{_json.dumps(bozza, ensure_ascii=False)}\n\n"
                 f"Restituisci la versione finale con lo strumento {tool['name']}.")
        nuova = writer._tool_call(_system(brand, rules), [{"type": "text", "text": testo}], tool,
                                  model=config.STORIE_MODEL, max_tokens=4000, cache_ora=True)
        if nuova.get("slides"):
            return {**bozza, **nuova}
    except costi.TettoSpesa:
        raise
    except Exception as e:
        log.warning("Revisione delle storie non riuscita, tengo la bozza: %s", e)
    return bozza


def _pulisci(out: dict, brand: dict) -> None:
    for s in out.get("slides") or []:
        s["blocchi"] = [_pulisci_blocco(b, brand) for b in (s.get("blocchi") or []) if (b or "").strip()][:3]


def _pulisci_blocco(testo: str, brand: dict) -> str:
    """Pulisce e censura il testo tenendo i ** delle parole chiave (la pulizia normale toglierebbe gli asterischi)."""
    testo = (testo or "").replace("\\n", "\n")            # a volte il modello scrive "\n" alla lettera
    pezzi = testo.split("**")
    def pulito(p: str) -> str:            # la pulizia toglie gli spazi ai bordi: si rimettono (servono tra le parole)
        if not p.strip():
            return p
        testa = " " if p[0].isspace() else ""
        coda = " " if p[-1].isspace() else ""
        return testa + writer.clean_text(writer.censor(p, brand)) + coda
    return "**".join(pulito(p) for p in pezzi)


# ---------------------------------------------------------------- grafica

ROSSO = (230, 57, 70)            # #E63946


def colore_chiave(brand: dict) -> tuple:
    """Colore delle parole chiave delle storie per pagina (scheda: storie_colore, es. "#4DA3FF"); default rosso."""
    h = str(brand.get("storie_colore") or "").strip().lstrip("#")
    try:
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) if len(h) == 6 else ROSSO
    except ValueError:
        return ROSSO
GRIGIO = (221, 221, 221)          # #DDDDDD
FONT_BOLD = config.ROOT / "assets" / "carlito_bold.ttf"
FONT_CORSIVO = config.ROOT / "assets" / "carlito_italic.ttf"
FONT_GRASSETTO_CORSIVO = config.ROOT / "assets" / "carlito_bold_italic.ttf"
FONT_SERIF = config.ROOT / "assets" / "serif_dm.ttf"          # stile libro "editoriale" (Il Pensatore)
FONT_STRETTO = config.ROOT / "assets" / "titolo_oswald_bold.ttf"   # stile libro "cornice" (Reset Relazionale)
MARGINE_X = 54                   # rettangoli larghi il 90% della slide
PAD_X, PAD_Y, GAP = 24, 12, 28


def _font(path: Path, size: int):
    from PIL import ImageFont
    try:
        return ImageFont.truetype(str(path), size)
    except Exception:
        return textslide._font("bold", size)


def _parole(testo: str) -> list[list[tuple[str, bool]]]:
    """'**Non ne dipendono.** Le usano **voto**.' -> parole fatte di pezzi (testo, rosso), così la punteggiatura
    attaccata a una parola rossa ('voto' rosso + '.' bianco) resta senza spazio in mezzo."""
    parole: list[list[tuple[str, bool]]] = []
    attaccato = False
    for i, pezzo in enumerate(re.split(r"\*\*", testo or "")):
        rosso = i % 2 == 1
        if not pezzo:
            continue
        toks = pezzo.split()
        if not toks:
            attaccato = False
            continue
        for k, t in enumerate(toks):
            if k == 0 and parole and attaccato and not pezzo[0].isspace():
                parole[-1].append((t, rosso))
            else:
                parole.append([(t, rosso)])
        attaccato = not pezzo[-1].isspace()
    return parole


def _testo(parola: list[tuple[str, bool]]) -> str:
    return "".join(t for t, _ in parola)


CENTRATO = False   # True: righe centrate (storie di lancio)


def _righe(draw, testo: str, font, max_w: int) -> list[list[list[tuple[str, bool]]]]:
    """A capo dove lo scrive il testo (\\n: una frase per riga, come nelle storie vere) e quando la riga è piena."""
    righe = []
    aperti = 0                                        # ** aperti nelle righe prima (parola rossa a cavallo)
    for pezzo in (testo or "").split("\n"):
        riga_txt = ("**" if aperti % 2 else "") + pezzo
        aperti += pezzo.count("**")
        cur = []
        for p in _parole(riga_txt):
            prova = " ".join(_testo(w) for w in cur + [p])
            if cur and draw.textlength(prova, font=font) > max_w:
                righe.append(cur)
                cur = [p]
            else:
                cur.append(p)
        if cur:
            righe.append(cur)
    return righe


def textslide_wrap(draw, testo: str, font, max_w: int) -> list[str]:
    """La domanda in alto su due righe di lunghezza simile (come nel modello di Gabriele); se è lunga, a capo
    normale, massimo 3 righe."""
    parole = (testo or "").split()
    if len(parole) >= 4:
        migliore = None
        for i in range(1, len(parole)):
            a, b = " ".join(parole[:i]), " ".join(parole[i:])
            la, lb = draw.textlength(a, font=font), draw.textlength(b, font=font)
            if max(la, lb) <= max_w and (migliore is None or max(la, lb) < migliore[0]):
                migliore = (max(la, lb), [a, b])
        if migliore:
            return migliore[1]
    righe, cur = [], ""
    for p in (testo or "").split():
        prova = (cur + " " + p).strip()
        if cur and draw.textlength(prova, font=font) > max_w:
            righe.append(cur)
            cur = p
        else:
            cur = prova
    if cur:
        righe.append(cur)
    return righe[:3]


def _sfondi_caricati(slug: str) -> Path:
    """Foto aggiunte dal bot (didascalia "sfondo"): disco persistente, cartella per pagina."""
    from . import pagine
    return pagine._base_data() / "storie_sfondi" / slug


def sfondi_disponibili(slug: str) -> list[Path]:
    out = []
    for d in (config.ROOT / "assets" / "storie_sfondi" / slug, _sfondi_caricati(slug)):
        if d.exists():
            out += sorted(d.glob("*.jpg"))
    return out


CLASSIFICA_TOOL = {
    "name": "categoria_sfondo",
    "description": "Categoria della foto da usare come sfondo delle storie.",
    "input_schema": {"type": "object", "properties": {
        "categoria": {"type": "string", "enum": SFONDI},
        "scritte": {"type": "boolean", "description": "true se nella foto ci sono scritte, loghi o @ di altre pagine "
                                                       "in sovrimpressione (non contano marche su vestiti o insegne)."}},
        "required": ["categoria", "scritte"]},
}


def aggiungi_sfondo(slug: str, data: bytes, categoria: str | None = None) -> tuple[str, bool]:
    """Salva una foto tra gli sfondi delle storie della pagina. Senza categoria la sceglie Claude (modello economico).
    Restituisce (categoria, scritte_sovrapposte)."""
    import io
    import time
    from . import writer
    scritte = False
    if categoria not in SFONDI:
        try:
            out = writer._tool_call(
                "Classifichi foto da usare come sfondo di storie Instagram. Categorie: sicura = consapevole del proprio "
                "valore, posa decisa; distante = di spalle o lontana; elegante = distaccata, fredda, curata; "
                "primo_piano = ravvicinata, intima; complice = ride, sembra complice o amica.",
                [writer._image_block(data, 768), {"type": "text", "text": "Categoria di questa foto?"}],
                CLASSIFICA_TOOL, model=config.CHECK_MODEL, max_tokens=200)
            categoria = out.get("categoria") if out.get("categoria") in SFONDI else "primo_piano"
            scritte = bool(out.get("scritte"))
        except Exception as e:
            log.warning("Categoria sfondo non riconosciuta: %s", e)
            categoria = "primo_piano"
    im = Image.open(io.BytesIO(data)).convert("RGB")
    if im.height > 1920:
        im = im.resize((round(im.width * 1920 / im.height), 1920), Image.LANCZOS)
    d = _sfondi_caricati(slug)
    d.mkdir(parents=True, exist_ok=True)
    im.save(d / f"{categoria}_{int(time.time() * 1000)}.jpg", "JPEG", quality=90)
    return categoria, scritte


def conta_sfondi(slug: str) -> str:
    tutte = sfondi_disponibili(slug)
    if not tutte:
        return "nessuna foto (le storie escono su tinta unita)"
    cont = {c: sum(1 for p in tutte if p.name.startswith(c + "_")) for c in SFONDI}
    return ", ".join(f"{c.replace('_', ' ')} {n}" for c, n in cont.items()) + f" · totale {len(tutte)}"


def scegli_sfondo(slug: str, categoria: str) -> Path | None:
    tutte = sfondi_disponibili(slug)
    if not tutte:
        return None
    usate = [s.get("sfondo_file") for s in _storico()[-10:]]
    giuste = [p for p in tutte if p.name.startswith(categoria + "_")] or tutte
    fresche = [p for p in giuste if p.name not in usate] or giuste
    return random.choice(fresche)


def _base(slug: str, foto: Path | None) -> Image.Image:
    """Foto a tutta pagina (ritaglio 9:16) con velo nero al 55%; senza foto: tinta unita della pagina."""
    if foto is None:
        return Image.new("RGB", (W, H), PALETTE_PAGINA.get(slug, PALETTE_PAGINA["attraiseduci"])["bg"])
    im = Image.open(foto).convert("RGB")
    s = max(W / im.width, H / im.height)
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    x, y = (im.width - W) // 2, max(0, int((im.height - H) * 0.3))      # il viso di solito sta in alto
    im = im.crop((x, y, x + W, y + H))
    return Image.blend(im, Image.new("RGB", (W, H), (0, 0, 0)), 0.55)


def disegna(blocchi: list[str], prima: bool, brand: dict, base: Image.Image,
            placements: list | None = None, domanda: str = "", sticker: bool = False) -> tuple[Image.Image, Image.Image]:
    """Rettangoli neri pieni allineati a sinistra, testo bianco con parole chiave rosse. Restituisce
    (storia finita, sfondo con i rettangoli ma senza testo, per Canva)."""
    img = base.copy()
    draw = ImageDraw.Draw(img)
    max_w = W - 2 * MARGINE_X - 2 * PAD_X
    # testo centrato in verticale su tutte le slide (Gabriele, 6/11); solo la storia che apre il box domande
    # tiene libera la metà alta per lo sticker DOMANDA
    zona_alta = int(H * 0.34) if sticker else TOP_SAFE   # lo sticker DOMANDA occupa circa il terzo alto
    zona_bassa = H - BOTTOM_SAFE
    if prima and domanda:
        # risposta al box domande: domanda del follower in alto (25%), gancio al centro (45-50%)
        zona_alta, zona_bassa = int(H * 0.36), int(H * 0.64)
    corto = sum(len(b) for b in blocchi) < 160
    size = 68 if (prima and corto) else 50    # gancio breve: più grande (6/11); slide piene tipo AscesaMentale (11/11): 50
    # blocco che inizia con "^" = citazione del libro/manuale: riquadro rosso, testo più grande (Gabriele 13/11)
    # altri stili per far risaltare il libro senza ripetere sempre il rosso (13/11): "°" riquadro bianco con testo
    # nero, "§" riquadro nero con barra rossa a sinistra
    STILI = {"^": "rosso", "°": "bianco", "§": "barra", "!": "titolo"}   # "!" = titolo grande in maiuscolo
    stile = [STILI.get(b[:1]) for b in blocchi]
    # ogni pagina può avere il SUO modo di far risaltare il libro (Gabriele 19/11: "per ogni pagina qualcosa di
    # originale"). Scheda: storie_libro: editoriale -> pannello velato con filetti sottili e carattere serif.
    modo_libro = str(brand.get("storie_libro") or "").strip().lower()
    if modo_libro == "editoriale":
        stile = [("ed_titolo" if st == "titolo" else "ed") if st else None for st in stile]
    elif modo_libro == "cornice":     # Reset Relazionale: cornice arancio, carattere stretto come la copertina
        stile = [("co_titolo" if st == "titolo" else "co") if st else None for st in stile]
    risalto = [bool(x) for x in stile]
    blocchi = [b[1:].strip() if r else b for b, r in zip(blocchi, risalto)]
    blocchi = [b.upper() if st in ("titolo", "ed_titolo", "co_titolo") else b for b, st in zip(blocchi, stile)]
    while True:
        tutte, misure = [], []
        for b, r, st in zip(blocchi, risalto, stile):
            sz = int(size * 1.7) if st == "titolo" else (int(size * 1.15) if st == "ed_titolo" else
                 int(size * 1.35) if st == "co_titolo" else
                 (size + 10 if st == "ed" else size + 6 if st == "co" else (size + 8 if r else size)))
            fb = _font(FONT_SERIF if st in ("ed", "ed_titolo") else FONT_STRETTO if st in ("co", "co_titolo")
                       else FONT_BOLD, sz)
            tutte.append(_righe(draw, b, fb, max_w))
            misure.append((sz, fb, int(sz * 1.22)))
        alto = sum(len(r) * m[2] + 2 * PAD_Y for r, m in zip(tutte, misure)) + GAP * (len(tutte) - 1)
        if alto <= zona_bassa - zona_alta or size <= 34:
            break
        size -= 2
    y = zona_alta + max(0, (zona_bassa - zona_alta - alto) // 2)
    sfondo = base.copy()
    righe_out = []
    for righe, (bsize, f, lh), ris, st in zip(tutte, misure, risalto, stile):
        h_blocco = len(righe) * lh + 2 * PAD_Y
        fondo = {"rosso": colore_chiave(brand), "bianco": (255, 255, 255)}.get(st, (0, 0, 0))
        testo_col = (0, 0, 0) if st == "bianco" else (colore_chiave(brand) if st in ("ed_titolo", "co_titolo")
                                                      else (255, 255, 255))
        acc = colore_chiave(brand)
        for im_ in (img, sfondo):
            d = ImageDraw.Draw(im_)
            if st == "ed":                    # pannello velato blu notte, filetti sottili sopra e sotto
                box = (MARGINE_X, y, W - MARGINE_X, y + h_blocco)
                im_.paste((8, 14, 28), box, Image.new("L", (box[2] - box[0], box[3] - box[1]), 200))
                for yy in (y, y + h_blocco - 3):
                    d.rectangle((MARGINE_X + 40, yy, W - MARGINE_X - 40, yy + 2), fill=acc)
            elif st == "co":                  # pannello bruno velato con cornice arancio piena
                box = (MARGINE_X, y, W - MARGINE_X, y + h_blocco)
                im_.paste((28, 16, 8), box, Image.new("L", (box[2] - box[0], box[3] - box[1]), 215))
                d.rectangle(box, outline=acc, width=4)
            elif st == "co_titolo":           # titolo stretto arancio, senza riquadro, con trattino bianco sotto
                bx = W // 2 - 50 if CENTRATO else MARGINE_X + PAD_X
                d.rectangle((bx, y + h_blocco - 6, bx + 100, y + h_blocco - 1), fill=(255, 255, 255))
            elif st == "ed_titolo":           # nessun riquadro: titolo serif nel colore della pagina con filetto
                cx = W // 2
                d.rectangle((cx - 60, y + h_blocco - 4, cx + 60, y + h_blocco - 2), fill=acc)
            else:
                d.rectangle((MARGINE_X, y, W - MARGINE_X, y + h_blocco), fill=fondo)
                if st == "barra":
                    d.rectangle((MARGINE_X, y, MARGINE_X + 14, y + h_blocco), fill=acc)
        draw = ImageDraw.Draw(img)
        ty = y + PAD_Y - int(bsize * 0.08)
        for r in righe:
            x = MARGINE_X + PAD_X
            if CENTRATO or st in ("ed", "ed_titolo"):   # righe centrate (lancio Potere Sociale; stile editoriale)
                spazio = draw.textlength("a a", font=f) - draw.textlength("aa", font=f)
                lw = sum(draw.textlength(t, font=f) for parola in r for t, _ in parola) + spazio * (len(r) - 1)
                x = (W - lw) / 2
            x0 = x
            runs = []
            for k, parola in enumerate(r):
                for j, (t, rosso) in enumerate(parola):
                    col = testo_col if st in ("ed_titolo", "co_titolo") else (
                        ((0, 0, 0) if st == "rosso" else colore_chiave(brand)) if rosso else testo_col)
                    draw.text((x, ty), t, font=f, fill=col)
                    x += draw.textlength(t, font=f)
                    ultimo = j == len(parola) - 1
                    runs.append([t + (" " if ultimo and k < len(r) - 1 else ""), col])
                if k < len(r) - 1:
                    x += draw.textlength("a a", font=f) - draw.textlength("aa", font=f)   # lo spazio da solo misura 0
            righe_out.append({"testo": " ".join(_testo(w) for w in r), "x": float(x0), "y": float(ty),
                              "size": bsize, "weight": "elegante" if st in ("ed", "ed_titolo") else
                              "stretto" if st in ("co", "co_titolo") else "bold_carlito",
                              "color": testo_col, "runs": runs,
                              "spazi": True})
            ty += lh
        y += h_blocco + GAP
    if prima and domanda:
        qf = _font(FONT_GRASSETTO_CORSIVO, 30)                  # piccola e stretta (modello: 17pt contro 46 del gancio)
        q_righe = textslide_wrap(draw, domanda, qf, int(W * 0.62))
        qy = int(H * 0.25) - len(q_righe) * 38 // 2
        for r in q_righe:
            qx = (W - draw.textlength(r, font=qf)) / 2
            draw.text((qx, qy), r, font=qf, fill=(255, 255, 255))
            righe_out.append({"testo": r, "x": float(qx), "y": float(qy), "size": 30, "weight": "bold_carlito",
                              "color": (255, 255, 255)})
            qy += 38
    nome = "@" + (brand.get("handle") or brand["nome"])
    nf = _font(FONT_CORSIVO, 30)
    nx, ny = W - MARGINE_X - draw.textlength(nome, font=nf), H - BOTTOM_SAFE + 40
    draw.text((nx, ny), nome, font=nf, fill=GRIGIO)
    righe_out.append({"testo": nome, "x": float(nx), "y": float(ny), "size": 30, "weight": "italic_carlito", "color": GRIGIO})
    if placements is not None:
        placements.extend(righe_out)
    return img, sfondo


def _manuale_citato(serie: dict, brand: dict) -> str | None:
    """Il manuale nominato nell'ultima slide della serie di vendita (per metterne il mockup)."""
    ultima = " ".join((serie.get("slides") or [{}])[-1].get("blocchi") or []).lower().replace("**", "")
    for m in sorted(brand.get("manuali") or [], key=lambda m: -max((len(t) for t in m.get("titoli") or [""]), default=0)):
        if any(t and t.lower() in ultima for t in (m.get("titoli") or []) + [m.get("nome", "")]):
            return m["id"]
    return None


def _titolo_manuale(brand: dict, mid: str) -> str:
    """Il nome breve del manuale per la fascia (quello scritto in copertina: "AttraiSeduci", "Abitudini")."""
    from . import cta_illustrata as ci
    for m in list(brand.get("manuali") or []) + [{"id": k, **v} for k, v in writer.catalogo_manuali().items()]:
        if m.get("id") != mid:
            continue
        nome = re.sub(r"\s*\(.*?\)", "", str(m.get("nome") or "")).split(" - ")[0].strip()
        if len(ci.BOOKS.get(mid, [mid])) > 1 or "bundle" in mid:          # bundle: si nominano tutti e due
            return re.sub(r"(?i)^bundle\s+", "", nome) or mid
        cand = [t for t in (m.get("titoli") or []) + [nome] if t]
        return min(cand, key=len) if cand else mid
    t = mid.replace("-", " ")
    return re.sub(r"\bperche\b", "perché", t)


def _etichetta_finale(serie: dict) -> tuple[str, str | None]:
    """Gabriele 22/12 (storie di lancio approvate): la fascia dice a che punto è il libro, il timbro sul libro
    c'è solo prima dell'uscita."""
    if serie.get("tipo") != "lancio":
        return "IL MANUALE · LINK QUI SOTTO", None
    testo = (str(serie.get("tema") or "") + " " + " ".join(
        " ".join(sl.get("blocchi") or []) for sl in (serie.get("slides") or [])[-2:])).lower().replace("**", "")
    if re.search(r"disponibile|è uscit|uscito oggi|esce oggi|link qui sotto|prezzo di lancio solo", testo):
        return "IL MIO NUOVO LIBRO · DISPONIBILE ORA", None
    if re.search(r"\bdomani\b", testo):
        return "IL MIO NUOVO LIBRO · ESCE DOMANI", "DOMANI"
    if re.search(r"sta per uscire|quasi pronto|ultimi giorni|tra pochi giorni", testo):
        return "IL MIO NUOVO LIBRO · STA PER USCIRE", "IN ARRIVO"
    return "IL MIO NUOVO LIBRO · IN ARRIVO", "IN ARRIVO"


def _disegna_mono(serie: dict, slug: str, jdir: Path, nome: str, brand: dict | None = None) -> tuple[list[Path], Path | None]:
    """Formato monocolore: avatar sempre sull'ultima slide e, una serie su due, anche sulla prima
    (Gabriele 17/12: "non in tutte le slide, magari nella prima e nell'ultima o solo nell'ultima")."""
    from . import storie_mono
    jdir.mkdir(parents=True, exist_ok=True)
    # Gabriele 22/12: vendita e lancio con la palette scura delle storie di lancio approvate
    pal = storie_mono.scegli_palette(slug, 0 if serie.get("tipo") in ("vendita", "lancio") else None)
    # Gabriele 17/12: "più format per le storie": impaginazione a turno (sinistra, centro, fascia)
    ultimo = next((x.get("layout") for x in reversed(_storico()) if x.get("layout")), "")
    ammessi = storie_mono.stile(slug)["layout"]           # Gabriele 22/12: ogni pagina la sua impaginazione
    layout = serie.get("layout") if serie.get("layout") in ammessi else None
    layout = layout or random.choice([l for l in ammessi if l != ultimo] or ammessi)
    serie["layout"] = layout
    tutte = serie.get("slides") or []
    av = storie_mono.avatar_file(slug)
    # sticker in alto sulla prima slide: sondaggio del lancio, oppure il BOX DOMANDE (Gabriele 17/12)
    sticker1 = serie.get("tipo") == "domande" or (serie.get("tipo") == "lancio" and bool(serie.get("sticker_testo")))
    anche_prima = False                     # Gabriele 20/12: l'avatar solo sull'ultima slide
    paths, slides, per_canva = [], [], []
    mid = None
    if serie.get("tipo") in ("vendita", "lancio"):
        try:
            brand = brand or writer.load_brand()
            mid = _manuale_citato(serie, brand)
        except Exception:
            mid = None
    for i, sl in enumerate(tutte, 1):
        con_av = av if (i == len(tutte) or (i == 1 and anche_prima)) else None
        els: list = []
        img = None
        if mid and i == len(tutte):          # Gabriele 22/12: ultima slide come nelle storie di lancio approvate
            try:
                etichetta, timbro = _etichetta_finale(serie)
                img = storie_mono.storia_finale(sl.get("blocchi") or [], slug, mid, pal, layout, etichetta,
                                                _titolo_manuale(brand, mid), timbro, elementi=els)
            except Exception:
                log.exception("Ultima storia col libro non riuscita")
                img, els = None, []
            if img is None:                  # come prima: avatar a tutto schermo col libro
                try:
                    els = []
                    img = storie_mono.storia_libro(sl.get("blocchi") or [], slug, mid, pal, elementi=els)
                except Exception:
                    log.exception("Storia col libro non riuscita")
                    img, els = None, []
        if img is not None:
            p = jdir / f"{nome}_{i:02d}.jpg"
            img.save(p, quality=95)
            paths.append(p)
            slides.append({"_canva": {"tipo": "immagine"}})
            per_canva.append((pal, els))
            continue
        img = storie_mono.disegna(sl.get("blocchi") or [], slug, pal, avatar=con_av, sticker=(i == 1 and sticker1),
                                  layout=layout, elementi=els,
                                  box_sotto=(i == 1 and serie.get("tipo") == "domande"))
        per_canva.append((pal, els))
        p = jdir / f"{nome}_{i:02d}.jpg"
        img.save(p, quality=95)
        paths.append(p)
        slides.append({"_canva": {"tipo": "immagine"}})
    serie["sfondo_file"] = "monocolore"
    canva_path = None
    try:                                    # testi modificabili in Canva (Gabriele 17/12: "voglio il canva")
        canva_path = storie_mono.canva(per_canva, jdir / f"{nome.capitalize()}_{slug}.pptx")
    except Exception as e:
        log.warning("File Canva delle storie non creato: %s", e)
    return paths, canva_path


def _disegna_serie(serie: dict, brand: dict, slug: str, jdir: Path, nome: str) -> tuple[list[Path], Path | None]:
    if serie.get("formato") == "monocolore":
        try:
            return _disegna_mono(serie, slug, jdir, nome, brand)
        except Exception:
            log.exception("Storie monocolore non riuscite: uso il formato classico")
    if serie.get("formato") == "copertina":
        try:
            return _disegna_copertina(serie, slug, jdir, nome)
        except Exception:
            log.exception("Storie copertina non riuscite: uso il formato classico")
    # Gabriele 20/12: sfondi senza persone (libreria fissa della pagina), l'avatar solo sull'ultima slide
    from . import sfondi_vuoti
    foto = sfondi_vuoti.scegli(slug, [h.get("sfondo_file") for h in _storico()[-10:]])
    base = _base(slug, foto)
    serie["sfondo_file"] = foto.name if foto else ""
    jdir.mkdir(parents=True, exist_ok=True)
    paths, slides = [], []
    global TOP_SAFE
    tutte = serie.get("slides") or []
    mid = _manuale_citato(serie, brand) if serie.get("tipo") in ("vendita", "lancio") else None
    if mid and serie.get("tipo") == "vendita" and not serie.get("_mockup_sempre"):     # Gabriele 15/11: mockup in 1 storia di vendita ogni 3
        fatte = sum(1 for x in _storico() if x.get("tipo") == "vendita")
        if fatte % 3:
            mid = None
    for i, s in enumerate(tutte, 1):
        pl: list = []
        base_i, top_prima = base, TOP_SAFE
        if mid and i == len(tutte):          # ultima slide di vendita: mockup del manuale in alto (Gabriele 15/11)
            try:
                from . import mockup
                fatto = mockup.su_sfondo(base, mid, altezza=620, colore=colore_chiave(brand))
                if fatto:
                    base_i, fine = fatto
                    TOP_SAFE = fine + 30
            except Exception as e:
                log.warning("Mockup del manuale non riuscito: %s", e)
        if i == len(tutte):
            base_i = _con_avatar(base_i, slug)
        img, sf = disegna(s.get("blocchi") or [], i == 1, brand, base_i, pl,
                          domanda=(serie.get("domanda") or "").strip() if serie.get("_mostra_domanda") else "",
                          sticker=i == 1 and (serie.get("tipo") == "domande"
                                                  or (serie.get("tipo") == "lancio" and bool(serie.get("sticker_testo")))))
        TOP_SAFE = top_prima
        p = jdir / f"{nome}_{i:02d}.jpg"
        img.save(p, quality=95)
        bg = jdir / f"{nome}_{i:02d}_sfondo.jpg"
        sf.save(bg, quality=95)
        paths.append(p)
        slides.append({"_canva": {"tipo": "testo", "righe": pl, "sfondo": str(bg)}})
    canva_path = None
    try:
        from . import canva
        canva_path = canva.build({"slides": slides}, paths, jdir / f"{nome.capitalize()}_{slug}.pptx")
    except Exception as e:
        log.warning("File Canva delle storie non creato: %s", e)
    return paths, canva_path


def _con_avatar(base: Image.Image, slug: str) -> Image.Image:
    """L'avatar della pagina in basso a destra (ultima slide del formato classico)."""
    from . import storie_mono
    av = storie_mono.avatar_file(slug)
    if not av:
        return base
    im = base.copy()
    a = Image.open(av).convert("RGBA")
    h = int(H * 0.36)
    a = a.resize((round(a.width * h / a.height), h), Image.LANCZOS)
    im.paste(a, (W - a.width + int(a.width * 0.08), H - h - 230), a)
    return im


def _disegna_copertina(serie: dict, slug: str, jdir: Path, nome: str) -> tuple[list[Path], Path | None]:
    from . import sfondi_vuoti, storie_copertina, storie_mono
    jdir.mkdir(parents=True, exist_ok=True)
    pal = storie_mono.scegli_palette(slug, 0)
    usati = [h.get("sfondo_file") for h in _storico()[-10:]]
    foto = sfondi_vuoti.scegli(slug, usati)
    serie["sfondo_file"] = foto.name if foto else ""
    tutte = serie.get("slides") or []
    paths = []
    for i, sl in enumerate(tutte, 1):
        if i > 1 and i == len(tutte) - 1 and len(tutte) >= 4:     # a metà serie cambia sfondo, per varietà
            altro = sfondi_vuoti.scegli(slug, usati + [serie["sfondo_file"]])
            foto = altro or foto
        img = storie_copertina.disegna(sl.get("blocchi") or [], slug, pal, foto,
                                       avatar=storie_mono.avatar_file(slug) if i == len(tutte) else None)
        p = jdir / f"{nome}_{i:02d}.jpg"
        img.save(p, quality=95)
        paths.append(p)
    canva_path = None
    try:
        from . import canva
        canva_path = canva.build({"slides": [{"_canva": {"tipo": "immagine"}} for _ in paths]}, paths,
                                 jdir / f"{nome.capitalize()}_{slug}.pptx")
    except Exception as e:
        log.warning("File Canva delle storie non creato: %s", e)
    return paths, canva_path


def _con_in_arrivo(brand: dict) -> dict:
    """Per il lancio contano anche i manuali IN ARRIVO della pagina (il lancio si fa proprio prima che siano in
    vendita); restano solo quelli di questa pagina."""
    presenti = {m.get("id") for m in brand.get("manuali") or []}
    extra = [{"id": mid, "nome": m.get("nome", mid), "titoli": m.get("titoli") or [m.get("nome", mid)],
              "dolori": m.get("dolori", ""), "vendita": m.get("vendita", "")}
             for mid, m in writer.catalogo_manuali().items() if mid not in presenti]
    return {**brand, "manuali": list(brand.get("manuali") or []) + extra} if extra else brand


def crea(brand: dict, slug: str, tema: str, tipo: str | None, rules: list[dict], jdir: Path) -> tuple[dict, list[Path], Path | None]:
    if tipo == "lancio":
        brand = _con_in_arrivo(brand)
    serie = scrivi(brand, tema, tipo, rules)
    try:                                                   # 23/12: niente errori di ortografia nelle storie
        from . import ortografia
        rif = [(sl["blocchi"], k) for sl in serie.get("slides") or [] for k in range(len(sl.get("blocchi") or []))]
        corr = ortografia.correggi([b[k] for b, k in rif])
        for (b, k), t in zip(rif, corr):
            b[k] = t
    except Exception:
        log.exception("Controllo ortografico delle storie non riuscito")
    paths, canva_path = _disegna_serie(serie, brand, slug, jdir, "storia")
    serie["tema"] = struttura_chiesta(tema)[1]
    _ricorda({"tipo": serie.get("tipo"), "tema": serie["tema"], "sfondo_file": serie.get("sfondo_file"),
              "formato": serie.get("formato", "classico"), "layout": serie.get("layout", ""),
              "struttura": serie.get("struttura", ""), "cta": serie.get("cta", ""),
              "manuale": serie.get("_bundle") and "bundle" or "",
              "quando": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return serie, paths, canva_path


def istruzioni(serie: dict) -> str:
    """Il testo che accompagna le storie."""
    tipo = serie.get("tipo", "")
    nome_s = (strutture().get(serie.get("struttura") or "") or {}).get("nome", "")
    righe = [f"STORIE · {tipo} · {serie.get('tema', '')}" + (f"\nStruttura: {nome_s}" if nome_s else "")
             + ({"citato": " · manuale citato", "non_citato": " · manuale non citato"}.get(serie.get("cta") or "", ""))]
    if tipo == "domande":
        righe.append(f"Metti lo sticker DOMANDA nella metà alta: \"{serie.get('sticker_testo', '')}\".")
        righe.append("Quando arrivano le domande, mandami lo screenshot di ognuna con scritto \"risposta\" "
                     "(o /risposta <domanda>): ogni risposta sono 3 slide, con la domanda scritta in alto sulla prima.")
    else:
        if tipo == "vendita":
            righe.append("Ultima slide: metti lo sticker link MANUALE in basso, sotto il libro.")
        if tipo == "lancio":
            if serie.get("sticker_testo"):
                righe.append(f"Prima slide: metti lo sticker SONDAGGIO nella metà alta: \"{serie['sticker_testo']}\".")
            righe.append("Se è la storia d'uscita: sticker link sull'ultima slide, in basso sotto il libro. Prima "
                         "dell'uscita: sticker conto alla rovescia con la data e l'ora del lancio.")
    righe.append("Il file Canva ha i testi modificabili.")
    return "\n".join(righe)


# ---------------------------------------------------------------- risposte ai box domanda

RISPOSTA_TOOL = {
    "name": "risposta_storia",
    "description": "Risposta in 3 slide a una domanda arrivata dal box domande delle storie.",
    "input_schema": {"type": "object", "properties": {
        "domanda": {"type": "string", "description": "La domanda trascritta parola per parola (corretta solo negli errori di battitura evidenti)."},
        "tesi": {"type": "string", "description": "PRIMA di scrivere: l'UNICA idea che il lettore deve portarsi via, in una frase semplice. Tutta la serie serve a farcelo arrivare da solo."},
        "filo": {"type": "array", "items": {"type": "string"}, "description": "PRIMA di scrivere: una riga per slide, in ordine: cosa fa capire quella slide e quale domanda lascia nella testa del lettore, a cui risponde la slide dopo. Nessuna slide introduce un argomento nuovo."},
        "chiusura": {"type": "string", "enum": ["didattica", "vendita"],
                     "description": "vendita se la domanda tocca da vicino il dolore di un nostro manuale, altrimenti didattica."},
        "sfondo": {"type": "string", "enum": SFONDI},
        "slides": {"type": "array", "items": _SLIDE, "description": "Esattamente 3 slide: gancio che risponde alla domanda, didattica, chiusura."},
    }, "required": ["domanda", "tesi", "filo", "chiusura", "sfondo", "slides"]},
}


def rispondi(brand: dict, slug: str, rules: list[dict], jdir: Path, foto: bytes | None = None,
             domanda: str = "", chiusura: str | None = None) -> tuple[dict, list[Path], Path | None]:
    """Legge la domanda (dalla foto del box domande o dal testo) e prepara la risposta in 3 slide nel formato
    delle storie: sulla prima la metà alta resta libera per lo sticker con la domanda (lo mette Instagram)."""
    content = []
    if foto:
        content += [{"type": "text", "text": "Screenshot della domanda arrivata nel box domande:"}, writer._image_block(foto, 1024)]
    if domanda:
        content.append({"type": "text", "text": f"Domanda: {domanda}"})
    if not brand.get("manuali"):
        chiusura = "didattica"
    cta = modo_cta()
    forza = ((f"La chiusura deve essere {chiusura.upper()}." if chiusura else
              "Scegli tu la chiusura: vendita solo se la domanda tocca da vicino il dolore di un manuale.")
             + " Se la chiusura è di vendita: " + CTA_TESTO[cta])
    content.append({"type": "text", "text": "MODELLO RISPOSTA BOX DOMANDE: rispondi in 3 slide (gancio che risponde alla "
                    "domanda, spiegazione, chiusura). Applica la sezione PROFONDITÀ: la slide 2 spiega il meccanismo psicologico "
                    "(perché lei fa così, cosa comunica, cosa succede nella sua testa) con un esempio concreto e "
                    "un'intuizione non ovvia, in 2-3 blocchi. In domanda scrivi solo la domanda del follower (niente 'Risposta a "
                    "@username', niente nomi o dati personali): il bot la stampa in alto sulla prima slide. Slide 1: un "
                    "solo blocco di 3-4 righe, negazione netta, verità ribaltata, conseguenza. Slide 2: 2-3 blocchi; nel "
                    "primo, se l'idea è davvero di un autore della lista, nominalo (regola autori). Slide 3: chiusura "
                    "didattica aperta ('Finché non capirai…, continuerai a…') oppure, se vendita, la chiusura di vendita "
                    "indicata sotto. Tono duro e lucido, mai moralizzante, mai "
                    "motivazionale, mai da coach gentile. " + forza + " Usa lo strumento risposta_storia."})
    out = writer._tool_call(_system(brand, rules), content, RISPOSTA_TOOL, model=config.STORIE_MODEL, max_tokens=4000, cache_ora=True)
    out = _revisione(brand, rules, out, RISPOSTA_TOOL, "Risposta a una domanda del box: " + str(out.get("domanda", "")))
    if chiusura:
        out["chiusura"] = chiusura
    out["slides"] = (out.get("slides") or [])[:3]
    _pulisci(out, brand)
    out["domanda"] = writer.clean_text(writer.censor(out.get("domanda") or domanda or "", brand))
    out["_mostra_domanda"] = True                       # la domanda in alto sulla prima slide, al 25%
    paths, canva_path = _disegna_serie(out, brand, slug, jdir, "risposta")
    out["cta"] = cta if out.get("chiusura") == "vendita" else ""
    _ricorda({"tipo": "risposta_" + str(out.get("chiusura")), "tema": out.get("domanda", ""), "cta": out["cta"],
              "sfondo_file": out.get("sfondo_file"), "quando": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return out, paths, canva_path
