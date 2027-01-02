"""Controllo ortografico di tutti i testi italiani che il bot scrive (slide, descrizioni, CTA, storie).

Gabriele 23/12: "a volte mi manchi le doppie ... se io ti faccio fare il testo e poi te lo faccio anche
ricontrollare, non esiste che ci sia un errore". Esempio: "Jack gelà nell'acqua" invece di "gela".

Due passaggi:
1. il codice cerca le parole che non esistono in italiano (dizionario pyspellchecker 'it', con i pronomi attaccati
   ai verbi e le desinenze di genere e numero);
2. un correttore di bozze (modello di controllo) legge tutti i testi insieme, con l'elenco delle parole sospette, e
   restituisce SOLO le correzioni puntuali (parola sbagliata -> parola giusta), che il codice applica parola per
   parola. Così prende anche gli errori che formano un'altra parola esistente (doppie, accenti, concordanze) e non
   può riscrivere le frasi.
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

_DIZ = None
_CLITICI = ["glielo", "gliela", "glieli", "gliele", "gliene", "lo", "la", "li", "le", "gli", "ne", "mi", "ti",
            "ci", "vi", "si", "me", "te", "ce", "ve", "se"]
# parole che non sono nel dizionario ma vanno bene (prestiti usati dalle pagine, nomi frequenti)
_OK = set("""friendzone ghosting red flag green flag love bombing gaslighting body count simp alpha beta
no contact match date crush social like story stories reel post feed follower followers online offline single
partner playboy mindset standard flirt flirtare sexy boss frame red pill manuale ok okay link bio dm
attraiseduci instagram tiktok whatsapp telegram stan""".split())

_PAROLA = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ']+")
_SEGNI = re.compile(r"\[\[|\]\]|\{\{|\}\}")


def _diz():
    global _DIZ
    if _DIZ is None:
        try:
            from spellchecker import SpellChecker
            _DIZ = SpellChecker(language="it", distance=1)
        except Exception as e:                     # senza dizionario resta solo il correttore di bozze
            log.warning("Dizionario italiano non disponibile: %s", e)
            _DIZ = False
    return _DIZ


def _in(w: str) -> bool:
    d = _diz()
    return bool(d) and w in d


def parola_ok(w: str) -> bool:
    """La parola esiste in italiano? (anche con pronomi attaccati e con desinenza cambiata)."""
    w = w.lower().strip("'")
    if len(w) <= 2 or w in _OK or not _diz():
        return True
    if _in(w):
        return True
    if "'" in w:                                   # dell'uomo, un'altra, c'è
        return all(parola_ok(p) for p in w.split("'") if p)
    cands = {w}
    for _ in range(2):                             # fino a due pronomi attaccati: risponderle, riprendersela
        nuovi = set()
        for c in cands:
            for cl in _CLITICI:
                if c.endswith(cl) and len(c) - len(cl) >= 3:
                    nuovi.add(c[: -len(cl)])
        cands |= nuovi
    for c in cands:
        for x in (c, c + "e", c + "re", c[:-1] + "i" if c.endswith("e") else c):
            if _in(x):
                return True
    if w[-1] in "aeio":                            # milionaria -> milionario
        for v in "aeio":
            if _in(w[:-1] + v):
                return True
    return False


def sospette(testo: str) -> list[str]:
    """Parole del testo che non esistono in italiano. Le parole con la maiuscola in mezzo alla frase (nomi
    propri: Jack, Titanic) non si contano."""
    out = []
    t = _SEGNI.sub("", testo or "")
    for m in _PAROLA.finditer(t):
        w = m.group(0)
        prima = t[:m.start()].rstrip()
        inizio_frase = not prima or prima[-1] in ".!?:\n«\"“"
        nome = w[:1].isupper() and not w.isupper() and not inizio_frase
        if not nome and not parola_ok(w):
            out.append(w)
    return out


CORREZIONI_TOOL = {
    "name": "correzioni",
    "description": "Gli errori di ortografia e grammatica trovati, con la correzione.",
    "input_schema": {
        "type": "object",
        "properties": {
            "correzioni": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "testo": {"type": "integer", "description": "Numero del testo in cui c'è l'errore."},
                        "sbagliato": {"type": "string", "description": "La parola o le poche parole sbagliate, "
                                      "copiate ESATTAMENTE come sono scritte nel testo (stesse maiuscole)."},
                        "giusto": {"type": "string", "description": "La forma corretta, con le stesse maiuscole."},
                    },
                    "required": ["testo", "sbagliato", "giusto"],
                },
                "description": "Lista vuota se non ci sono errori.",
            },
        },
        "required": ["correzioni"],
    },
}


def _applica(testo: str, sbagliato: str, giusto: str) -> str:
    if not sbagliato or sbagliato == giusto:
        return testo
    pat = r"(?<![\wÀ-ÿ])" + re.escape(sbagliato) + r"(?![\wÀ-ÿ])"
    return re.sub(pat, lambda m: giusto, testo, count=1)


def correggi(testi: list[str], contesto: str = "") -> list[str]:
    """Restituisce i testi con gli errori di ortografia e grammatica corretti (solo correzioni puntuali)."""
    if not any((t or "").strip() for t in testi):
        return testi
    from . import config, writer
    sosp = sorted({w for t in testi for w in sospette(t)})
    system = ("Sei un correttore di bozze italiano pignolo. Leggi i testi e trova OGNI errore di ortografia e "
              "grammatica: doppie mancanti o in più (es. 'sopravive' -> 'sopravvive', 'abastanza' -> 'abbastanza'), "
              "accenti sbagliati (es. 'gelà' -> 'gela', 'perchè' -> 'perché', 'pò' -> 'po''), apostrofi (qual è, "
              "un'amica, un amico), concordanze di genere e numero, verbi sbagliati, parole che non esistono. "
              "NON toccare: lo stile, le scelte di parole, la punteggiatura voluta, le parolacce censurate con "
              "l'asterisco (ses*o), i nomi propri, i prestiti inglesi usati in italiano (friendzone, red flag...), "
              "i segni [[ ]] e {{ }}. Se un testo è corretto non segnalare niente. Ti do anche le parole che il "
              "dizionario non conosce: controllale una per una, ma segnala solo quelle davvero sbagliate.")
    corpo = "\n\n".join(f"TESTO {k + 1}:\n<<<\n{t}\n>>>" for k, t in enumerate(testi) if (t or "").strip())
    content = [{"type": "text", "text": (f"{contesto}\n\n" if contesto else "") + corpo
                + ("\n\nPAROLE CHE IL DIZIONARIO NON CONOSCE: " + ", ".join(sosp) if sosp else "")}]
    try:
        out = writer._tool_call(system, content, CORREZIONI_TOOL,
                                model=(writer.modello_testo(config.CHECK_MODEL) if config.RILETTURA_MOTORE == "openai"
                                       else config.CLAUDE_MODEL), max_tokens=2000)
        # 02/01: col modello economico "STA" diventava "STA'" e "SCEGLIAMO" diventava "SCEGLIERE": ora Sonnet
    except Exception as e:
        log.warning("Correttore di bozze non riuscito: %s", e)
        return testi
    nuovi = list(testi)
    for c in out.get("correzioni") or []:
        k = int(c.get("testo") or 0) - 1
        if 0 <= k < len(nuovi):
            prima = nuovi[k]
            nuovi[k] = _applica(prima, str(c.get("sbagliato") or ""), str(c.get("giusto") or ""))
            if nuovi[k] != prima:
                log.info("Corretto: %r -> %r", c.get("sbagliato"), c.get("giusto"))
    return nuovi


def correggi_slides(slides: list[dict], contesto: str = "") -> None:
    """Corregge sul posto il testo di tutti i blocchi delle slide (e il testo intero della slide)."""
    rif = []
    for sl in slides:
        bl = sl.get("blocchi") or []
        if bl:
            rif += [(b, "testo") for b in bl if (b.get("testo") or "").strip()]
        elif (sl.get("testo") or "").strip():
            rif.append((sl, "testo"))
    if not rif:
        return
    nuovi = correggi([o[k] for o, k in rif], contesto)
    for (o, k), t in zip(rif, nuovi):
        o[k] = t
    for sl in slides:
        if sl.get("blocchi"):
            sl["testo"] = "\n\n".join(b["testo"] for b in sl["blocchi"] if (b.get("testo") or "").strip())
