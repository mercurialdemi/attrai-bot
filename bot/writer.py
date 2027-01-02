"""Claude: traduce le slide, scrive descrizione e CTA, controlla le slide generate, applica le modifiche.

Tre lavori separati, ognuno con le sue istruzioni:
1. translate_slides  -> traduzione delle slide (fedele o adattata, da profilo brand)
2. write_caption     -> descrizione e CTA nel tono di AttraiSeduci, con la guida di stile ricavata da /analizza
3. check_slide       -> controllo automatico di ogni slide prodotta da Gemini
"""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo
import base64
import io
import json
import logging
import random
import re

import anthropic
import yaml
from PIL import Image

from . import config

log = logging.getLogger(__name__)

_client: anthropic.Anthropic | None = None

HOOK_TYPES = ["frase secca", "confessione in prima persona", "verità brutale",
              "aneddoto di terzi", "domanda retorica"]

_SLIDE_ITEM = {
    "type": "object",
    "properties": {
        "numero": {"type": "integer"},
        "testo_originale": {"type": "string", "description": "Il testo che leggi sulla slide originale (vuoto se non ce n'è)."},
        "testo": {"type": "string", "description": "Il testo italiano che va sulla slide, con gli stessi a capo dell'originale. Vuoto se la slide non ha testo."},
        "watermark_originale": {"type": "string", "description": "Handle, nome o logo di una pagina DIVERSA dalla nostra visibile sulla slide e dove si trova (es. '@pagina in basso a destra'). Conta anche i LOGHI DISEGNATI (un simbolo + un nome, es. la testa di lupo + 'ALPHA MOTIVAÇÃO'), anche quando stanno su una linea o un separatore in mezzo alla slide. Vuoto se assente o se è il nostro."},
        "watermark_riquadro": {
            "type": "object",
            "description": "Riquadro stretto attorno al watermark/firma/handle della PAGINA CHE HA PUBBLICATO il post "
                           "(quella indicata come pagina di origine; spesso una firma piccola in basso), in millesimi della "
                           "slide. Lì andrà il nostro logo. Tutti 0 se non c'è.",
            "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}, "w": {"type": "integer"}, "h": {"type": "integer"}},
            "required": ["x", "y", "w", "h"],
        },
        "intestazione_riquadro": {
            "type": "object",
            "description": "Stile tweet: riquadro (millesimi) di TUTTA l'intestazione di una pagina in cima al testo, cioè "
                           "avatar tondo + nome + eventuale spunta blu + @handle insieme (es. avatar e 'Uomo di parola ✓'). "
                           "Tutti 0 se la slide non ha un'intestazione così.",
            "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}, "w": {"type": "integer"}, "h": {"type": "integer"}},
            "required": ["x", "y", "w", "h"],
        },
        "altri_marchi": {
            "type": "array",
            "description": "Riquadri (millesimi) di ALTRI watermark/handle/loghi di altre pagine sulla slide (es. la fonte della "
                           "foto, un logo disegnato con simbolo + nome su una linea o un separatore), da cancellare. "
                           "Riquadro largo: tutto il logo, simbolo compreso. Lista vuota se non ce ne sono.",
            "items": {"type": "object",
                      "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}, "w": {"type": "integer"}, "h": {"type": "integer"}},
                      "required": ["x", "y", "w", "h"]},
        },
        "blocchi": {
            "type": "array",
            "description": "Ogni blocco di testo separato della slide (titolo, paragrafo, didascalia), in ordine di lettura. Vuoto se la slide non ha testo.",
            "items": {
                "type": "object",
                "properties": {
                    "testo": {"type": "string", "description": "Il testo italiano di questo blocco, con gli a capo. Le parole che nell'originale hanno un colore diverso (evidenziate) vanno tra [[ ]], es. 'TRE [[FIGLI MILIONARI.]]'. Le parole in grassetto in mezzo a testo normale vanno tra {{ }}, es. 'non è {{debolezza}}'. Metti i segni sulle parole italiane che corrispondono a quelle evidenziate nell'originale."},
                    "x": {"type": "integer", "description": "Bordo sinistro del testo ORIGINALE, in millesimi della larghezza (0-1000)."},
                    "y": {"type": "integer", "description": "Bordo superiore del testo originale, in millesimi dell'altezza (0-1000)."},
                    "w": {"type": "integer", "description": "Larghezza del riquadro del testo originale, in millesimi della larghezza."},
                    "h": {"type": "integer", "description": "Altezza del riquadro del testo originale, in millesimi dell'altezza."},
                    "colore": {"type": "string", "description": "Colore del testo, es. #FFFFFF."},
                    "allineamento": {"type": "string", "enum": ["left", "center", "right"]},
                    "peso": {"type": "string", "enum": ["regular", "semibold", "bold"]},
                    "maiuscolo": {"type": "boolean", "description": "true se l'originale è tutto in maiuscolo."},
                    "carattere": {"type": "string", "enum": ["normale", "titolo", "stretto", "fumetto"],
                                  "description": "titolo = carattere stretto e molto pesante (tipo Anton, Bebas, Impact); stretto = condensato ma meno pesante (tipo Oswald); fumetto = lettering a mano maiuscolo dei fumetti/vignette; normale = tutti gli altri."},
                    "colore_evidenziato": {"type": "string", "description": "Colore delle parole evidenziate (es. #E5484D). Vuoto se non ce ne sono."},
                },
                "required": ["testo", "x", "y", "w", "h", "colore", "allineamento", "peso", "maiuscolo", "carattere", "colore_evidenziato"],
            },
        },
        "e_cta": {"type": "boolean", "description": "true se la slide è una call to action (segui la pagina, salva, condividi, link in bio, acquista), di qualsiasi pagina. true anche per le slide finali che parlano a chi è arrivato in fondo invece di dare contenuto (es. 'Arrivare fino alla fine dice qualcosa su di te', 'Ho una sfida speciale per te', 'Se sei arrivato qui...', 'Commenta…', 'Ti aspetto nella prossima'): sono la chiusura della pagina di origine e vanno sostituite dalla nostra CTA."},
        "sfondo": {"type": "string", "enum": ["tinta_unita", "foto", "disegno"],
                   "description": "Che cosa c'è dietro il testo: tinta_unita = colore pieno o sfumatura semplice, ANCHE un fondo scuro con alone colorato, vignettatura, grana o texture leggera, purché dietro il testo non ci siano persone, oggetti o scene (02/01: queste slide sono di SOLO TESTO); foto = fotografia vera; disegno = illustrazione, fumetto, vignetta, grafica disegnata."},
        "uomo_disegnato": {"type": "boolean", "description": "true se la slide è un DISEGNO (illustrazione, fumetto, anime, pittura digitale; non una foto) in cui compare un uomo adulto. false per foto, slide di solo testo, o disegni senza uomini."},
        "donna_disegnata": {"type": "boolean", "description": "true se la slide è un DISEGNO (illustrazione, fumetto, anime, pittura digitale; non una foto) in cui compare una donna adulta. false per foto, slide di solo testo, o disegni senza donne."},
        "personaggio": {"type": "boolean", "description": "true se nell'immagine della slide si vede una persona o un personaggio (fotografato o disegnato, anche solo il volto o una sagoma riconoscibile). false se ci sono solo testo, oggetti, paesaggi o grafica."},
        "da_modificare": {"type": "boolean", "description": "true solo se la slide va cambiata: testo non in italiano, oppure CTA/handle/watermark di un'altra pagina. false se è già in italiano e non ha riferimenti ad altre pagine: in quel caso la slide resta identica all'originale."},
    },
    "required": ["numero", "testo_originale", "testo", "sfondo", "personaggio", "watermark_originale", "watermark_riquadro", "intestazione_riquadro", "altri_marchi", "blocchi", "e_cta", "da_modificare"],
}

_CTA = {
    "type": "object",
    "properties": {
        "tipo": {"type": "string", "enum": ["segui", "manuale"]},
        "manuale": {"type": "string", "description": "id del manuale se tipo=manuale, altrimenti vuoto."},
        "frase": {"type": "string", "description": "La CTA esatta usata in fondo alla descrizione."},
        "motivo": {"type": "string", "description": "Perché questa CTA per questo post, in una frase."},
    },
    "required": ["tipo", "manuale", "frase", "motivo"],
}

# per la traduzione il testo intero della slide non si chiede: è la somma dei blocchi (si ricava nel codice)
_SLIDE_ITEM_TRAD = {**_SLIDE_ITEM,
                    "properties": {k: v for k, v in _SLIDE_ITEM["properties"].items() if k != "testo"},
                    "required": [k for k in _SLIDE_ITEM["required"] if k != "testo"]}

SLIDES_TOOL = {
    "name": "slide_tradotte",
    "description": "Restituisce la trascrizione e la traduzione italiana di ogni slide.",
    "input_schema": {
        "type": "object",
        "properties": {
            "concetto": {"type": "string", "description": "PRIMA di tradurre: il messaggio di tutto il carosello in 3-5 frasi, come lo spiegheresti a voce a un amico italiano, e il registro (provocatorio, ironico, motivazionale...)."},
            "senso": {"type": "string", "description": "1-2 frasi: di cosa parla il post e perché funziona."},
            "chi_parla": {"type": "object", "description": "PRIMA di tradurre (Gabriele 18/12: 'un uomo dirà la mia ex, una donna dirà il mio ex'): dal significato del post capisci chi parla e a chi. Tutte le concordanze dell'italiano (la mia ex / il mio ex, stanco/stanca, sei pronto/pronta, lui/lei) seguono QUESTA analisi, anche nei titoli. Sulle pagine per UOMINI (AttraiSeduci, Reset, Potere Sociale, Il Pensatore, Ascesa Mentale) una frase in prima persona che NON è un dialogo o un fumetto (citazione, presa di posizione, frase d'impatto) si scrive con la VOCE DI UN UOMO che parla a una donna, anche se nell'originale parlava una donna: voce='uomo', e si adatta tutto (Gabriele 19/12: 'non competo con la tua ex' -> 'non mi metto in gara con il tuo ex, con i tuoi amici o con quelli che ti riempiono i DM').",
                          "properties": {
                              "voce": {"type": "string", "enum": ["uomo", "donna", "narratore", "dialogo"], "description": "chi dice le frasi in prima persona ('io', 'my ex'): un uomo, una donna, una voce esterna, o un dialogo tra più persone"},
                              "pubblico": {"type": "string", "enum": ["uomini", "donne", "tutti"], "description": "a chi si rivolge il post ('tu')"},
                              "ex_e_partner": {"type": "string", "description": "come si chiamano in italiano le persone di cui si parla, già concordate: es. 'my ex' detto da un uomo -> 'la mia ex'; detto da una donna -> 'il mio ex'; 'my partner' -> 'la mia ragazza' / 'il mio ragazzo'. Vuoto se non serve."}},
                          "required": ["voce", "pubblico", "ex_e_partner"]},
            "avatar_su": {"type": "object", "description": "Solo per post DISEGNATI con personaggi (fumetti, dialoghi). Gabriele 18/12: 'se abbiamo A e B e B lo intendi come avatar, l'avatar resta SEMPRE sul personaggio B'. Scegli UNA sola persona del post che diventa il nostro avatar (sulle pagine maschili l'uomo; se ci sono due uomini, quello che rappresenta il nostro punto di vista: chi ha ragione, chi insegna, chi tiene il frame) e descrivila in modo che si riconosca in ogni slide (vestiti, capelli, lato, cosa dice). Resta lo stesso in TUTTO il carosello; gli altri personaggi restano come sono. chi vuoto e presente_in vuoto se non ci sono personaggi disegnati.",
                          "properties": {
                              "chi": {"type": "string", "description": "es. 'il ragazzo coi capelli castani e la felpa grigia, a destra, quello che risponde alla ragazza'"},
                              "presente_in": {"type": "array", "items": {"type": "integer"}, "description": "numeri delle slide in cui compare QUELLA persona"}},
                          "required": ["chi", "presente_in"]},
            "modi_di_dire": {"type": "array", "description": "PRIMA di tradurre (Gabriele 17/12: 'molti post sono fatti con queste frasette fatte che si traducono male'): ogni frase fatta, modo di dire, slang, battuta o espressione idiomatica del post (inglese, spagnolo o altra lingua). Per ognuna: il senso vero e come lo direbbe a voce un ragazzo italiano. Le slide usano QUESTA resa, mai il calco. Lista vuota se non ce ne sono.",
                             "items": {"type": "object", "properties": {
                                 "inglese": {"type": "string"},
                                 "senso": {"type": "string", "description": "cosa vuol dire davvero, in parole semplici"},
                                 "italiano": {"type": "string", "description": "come lo dice un italiano (es. 'If you need convincing' -> 'Se ti devo convincere'; 'She's not the one' -> 'Non è quella giusta'; 'Know your worth' -> 'Sappi quanto vali')"}},
                                 "required": ["inglese", "senso", "italiano"]}},
            "formato": {"type": "string", "enum": ["carosello", "singolo"]},
            "natura": {"type": "string", "enum": ["didattico", "virale"],
                       "description": "didattico = INSEGNA qualcosa di concreto: spiega un meccanismo, un trucco, cosa fare o non fare, segnali da riconoscere, errori con la soluzione. Chi lo legge ne esce sapendo fare o capire qualcosa in più -> CTA al manuale. virale = punta sull'EMOZIONE più che sull'insegnamento: provoca, polarizza, tocca l'ego o l'orgoglio, fa sentire rabbia, rivalsa, riconoscimento o nostalgia (frasi d'impatto, verità scomode, scene e dialoghi che fanno dire 'è proprio così', confronti uomo/donna, meme, citazioni). Anche se tocca un tema serio, se non spiega come fare è virale -> CTA segui la pagina. Un carosello a ELENCO di comportamenti, momenti, segnali o abitudini concrete (es. 6 momenti che avvicinano un uomo e una donna, 5 segnali che) è didattico anche se il tono è emotivo. Nel dubbio: se non c'è un insegnamento pratico né un elenco di cose concrete, è virale."},
            "frase_su_sfondo": {"type": "boolean", "description": "Solo per un post di UNA immagine. true = è una frase/citazione e l'immagine è solo uno sfondo (nero o tinta unita, foto generica o foto di una persona dietro la citazione): la frase si rimette sul nostro sfondo. false = l'immagine fa parte del messaggio: personaggi o figure che fanno una scena, dialogo tra due persone con le battute sopra, meme, vignetta, fumetto, illustrazione che racconta qualcosa. Per i caroselli: true."},
            "slides": {"type": "array", "items": _SLIDE_ITEM_TRAD},
        },
        "required": ["concetto", "senso", "chi_parla", "modi_di_dire", "formato", "natura", "frase_su_sfondo", "slides"],
    },
}

CAPTION_TOOL = {
    "name": "descrizione_pronta",
    "description": "Restituisce descrizione Instagram e CTA.",
    "input_schema": {
        "type": "object",
        "properties": {
            "descrizione": {"type": "string", "description": "Descrizione Instagram in italiano, max 2200 caratteri, che termina con la CTA."},
            "tipo_hook": {"type": "string", "enum": HOOK_TYPES},
            "autori_citati": {"type": "array", "items": {"type": "string"}},
            "cta": _CTA,
            "formato_post": {
                "type": "string", "enum": ["elenco", "scena", "riflessione", "storia", "domanda", "altro"],
                "description": "Com'è fatto il post: elenco (N segnali, N cose da fare, punti numerati), scena (dialogo o "
                               "fumetto tra personaggi), riflessione (frase o tesi), storia (racconto), domanda. Serve a "
                               "legare la CTA al post.",
            },
            "testo_slide_finale": {
                "type": "string",
                "description": "Testo della NOSTRA slide finale di CTA (c'è in OGNI post, anche 'segui la pagina'), scritto "
                               "poi con lo stesso stile grafico delle altre slide. Base: per un manuale, il MODELLO CTA SCRITTO DA "
                               "GABRIELE per quel manuale più coerente con questo post (se mancano, i TESTI DELLE NOSTRE SLIDE "
                               "CTA di quel manuale); per 'segui la pagina', i nostri testi 'segui'. Gabriele 06/12: le sue CTA originali "
                               "funzionavano, le versioni riscritte no. Quindi del modello tieni IDENTICI (parola per parola) "
                               "la presentazione del manuale, la leva e la chiusura con la parola da commentare o il link; "
                               "RISCRIVI SOLO l'aggancio iniziale (1-2 frasi) con lo STILE DI AGGANCIO "
                               "indicato nel messaggio (cambia da un post all'altro: Gabriele 20/11), legato a QUESTO post "
                               "e alla cosa concreta di cui parla (mai 'scena' se non c'è una scena). Chi legge deve sentire che la "
                               "CTA è la naturale conclusione del post, non un testo incollato. Mai partire dalle CTA delle "
                               "descrizioni. Righe corte con a capo. Niente emoji. Titolo del manuale sempre tra virgolette \"...\". "
                               "Se il modello è lungo, puoi togliere al massimo una frase centrale, mai riscriverlo.",
            },
            "slide_cta": {
                "type": "array",
                "description": "Solo se nel post ci sono slide CTA della pagina di origine (indicate nel messaggio): "
                               "per ognuna i nuovi testi dei blocchi, nello stesso ordine e con lunghezza simile. "
                               "Altrimenti lista vuota.",
                "items": {
                    "type": "object",
                    "properties": {
                        "numero": {"type": "integer"},
                        "blocchi": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["numero", "blocchi"],
                },
            },
        },
        "required": ["descrizione", "tipo_hook", "autori_citati", "cta", "formato_post", "testo_slide_finale", "slide_cta"],
    },
}

POST_TOOL = {
    "name": "post_pronto",
    "description": "Restituisce il post completo dopo la modifica.",
    "input_schema": {
        "type": "object",
        "properties": {
            **{**SLIDES_TOOL["input_schema"]["properties"], "slides": {"type": "array", "items": _SLIDE_ITEM}},
            **{k: v for k, v in CAPTION_TOOL["input_schema"]["properties"].items() if k not in ("slide_cta", "testo_slide_finale", "formato_post")},
            "slide_da_rifare": {
                "type": "array", "items": {"type": "integer"},
                "description": "Numeri delle slide da rigenerare anche se il testo non cambia (es. richiesta grafica). Altrimenti lista vuota.",
            },
        },
        "required": SLIDES_TOOL["input_schema"]["required"]
                    + [k for k in CAPTION_TOOL["input_schema"]["required"] if k not in ("slide_cta", "testo_slide_finale", "formato_post")] + ["slide_da_rifare"],
    },
}

CHECK_TOOL = {
    "name": "esito_controllo",
    "description": "Esito del controllo di una slide generata.",
    "input_schema": {
        "type": "object",
        "properties": {
            "testo_corretto": {"type": "boolean", "description": "Il testo sulla slide corrisponde a quello atteso, senza errori di battitura, lettere sbagliate o parole mancanti. True se non era atteso testo e non ce n'è."},
            "residui": {"type": "boolean", "description": "True se restano testo originale non tradotto, il vecchio watermark o il vecchio handle, oppure pezzi di lettere, parole sovrapposte o scritte che si accavallano."},
            "problemi": {"type": "string", "description": "Cosa c'è di sbagliato, in una o due frasi brevi in italiano semplice. Vuoto se tutto ok."},
            "errori_italiano": {"type": "array", "items": {"type": "string"},
                                "description": "(Gabriele 23/12) Errori nel TESTO stesso, anche se corrisponde a quello atteso: "
                                               "ortografia (doppie, accenti, apostrofi), grammatica, parole o frasi rimaste in "
                                               "inglese, spagnolo o altra lingua, la stessa frase scritta due volte sulla slide, una parola sola su una "
                                               "riga o un articolo/preposizione in fondo a una riga. Ogni voce: 'sbagliato -> "
                                               "giusto'. Lista vuota se il testo è italiano corretto e impaginato bene."},
        },
        "required": ["testo_corretto", "residui", "problemi", "errori_italiano"],
    },
}

TRADUZIONE = {
    "fedele": (
        "Fedele al SIGNIFICATO, non alle parole. Prima capisci il concetto di tutto il carosello (campo concetto), "
        "poi riscrivi ogni slide come la scriverebbe da zero un copywriter italiano che vuole dire esattamente "
        "la stessa cosa: stesse idee, stesso ordine, stessa forza, nessuna idea aggiunta o tolta. "
        "Cambia liberamente la costruzione delle frasi, i verbi, gli esempi culturali e i modi di dire perché "
        "suonino naturali in italiano. Vietati i calchi: 'cosa hai intenzione di fare al riguardo' diventa "
        "'e tu cosa fai per risolverlo?'; 'la risposta si riduceva a una sola cosa' diventa 'il segreto? Una cosa sola.'; "
        "'unless you're her side dude' diventa 'finché non diventi l'amante' (non 'finché l'amante non sei tu'). "
        "Ordine delle parole naturale, come si parla: niente soggetto o complemento spostati in avanti per "
        "imitare l'inglese o per fare effetto."
    ),
    "adattata": (
        "ADATTATA (Gabriele 14/12: ogni post deve avere lo stile narrativo della nostra pagina): stesse idee, stesso "
        "ordine e stessa struttura delle slide, ma raccontate con la NOSTRA voce (vedi TONO): maschile, crudo, "
        "diretto, da fratello maggiore che dice la verità scomoda, mai romantico, mai da manuale scolastico. "
        "Frasi corte e parlate, chiaro chi è chi (TU = l'uomo che legge, LEI = la donna). Nessuna idea aggiunta o "
        "tolta, mai parola per parola, niente calchi dall'inglese. Lunghezza: ogni slide al massimo +15% di "
        "caratteri rispetto all'originale, perché il testo deve entrare nello stesso spazio."
    ),
}


# ---------------------------------------------------------------- base

def client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, timeout=300, max_retries=2)
    return _client


def _pages_file():
    return config.DATA_DIR / "pagine.json"


def load_page_changes() -> dict:
    """Pagine aggiunte o tolte dal bot (/aggiungi, /studia, /rimuovi), senza toccare il profilo del brand."""
    try:
        return json.loads(_pages_file().read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_page_changes(d: dict) -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _pages_file().write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def load_brand() -> dict:
    with open(config.BRAND_FILE, encoding="utf-8") as f:
        brand = yaml.safe_load(f)
    # una riga di tono scritta con "parola: testo" diventa per YAML un dizionario: la si rimette in testo
    for k in ("tono", "regole_formato"):
        if isinstance(brand.get(k), list):
            brand[k] = [" ".join(f"{a}: {b}" for a, b in x.items()) if isinstance(x, dict) else str(x) for x in brand[k]]
    ch = load_page_changes()
    ver = str(brand.get("collaboratori_versione") or "")
    if ver and ch.get("_versione") != ver:
        # la lista dei collaboratori è stata riscritta: le vecchie aggiunte/rimozioni dal gruppo non valgono più
        ch = {"_versione": ver}
        try:
            save_page_changes(ch)
        except OSError:
            pass
    removed = set(ch.get("rimosse") or [])
    for key, extra in (("pagine_monitorate", "monitorate"), ("pagine_studio", "studio")):
        base = [h.lower().lstrip("@") for h in brand.get(key) or [] if h]
        brand[key] = [h for h in dict.fromkeys(base + list(ch.get(extra) or [])) if h not in removed]
    # manuali del catalogo comune attivati per questa pagina (file o /manuali attiva)
    presenti = {m.get("id") for m in brand.get("manuali") or []}
    for mid, m in catalogo_manuali().items():
        if m.get("attivo") and mid not in presenti:
            brand.setdefault("manuali", []).append({"id": mid, "nome": m.get("nome", mid), "titoli": m.get("titoli") or [m.get("nome", mid)],
                                                    "dolori": m.get("dolori", ""), "vendita": m.get("vendita", "")})
    return brand


def _attivazioni_file() -> Path:
    from . import pagine
    return pagine._base_data() / "manuali_attivi.json"


def catalogo_manuali(slug: str | None = None) -> dict:
    """Manuali del catalogo comune (brands/comuni/manuali.yaml) per la pagina, con lo stato attivo/in arrivo
    (l'attivazione dal bot ha la precedenza sul file)."""
    from . import pagine
    slug = slug or pagine.corrente()
    try:
        cat = yaml.safe_load((config.ROOT / "brands" / "comuni" / "manuali.yaml").read_text(encoding="utf-8")) or {}
    except Exception:
        return {}
    try:
        att = json.loads(_attivazioni_file().read_text(encoding="utf-8"))
    except Exception:
        att = {}
    out = {}
    for mid, m in cat.items():
        if slug != m.get("pagina") and slug not in (m.get("altre_pagine") or []):   # 13/12: anche su altre pagine
            continue
        # Gabriele 07/12: un manuale con "attivo_dal" si accende da solo quel giorno (lancio del Pensatore il 10/12)
        if slug != m.get("pagina"):
            # 13/12: su una pagina in più (AttraiSeduci) parte spento e si accende solo a mano con /manuali attiva,
            # indipendente dalla pagina principale (Gabriele: "non so quando pubblicheremo, te lo farò sapere")
            # 31/12: si può anche accendere da file per quella pagina ("attivo_dal_pagine: {attraiseduci: data}")
            dal_p = str((m.get("attivo_dal_pagine") or {}).get(slug) or "")
            oggi_p = datetime.now(ZoneInfo("Europe/Rome")).strftime("%Y-%m-%d")
            out[mid] = {**m, "attivo": bool(att.get(f"{mid}@{slug}", bool(dal_p) and oggi_p >= dal_p))}
            continue
        dal = str(m.get("attivo_dal") or "")
        oggi = datetime.now(ZoneInfo("Europe/Rome")).strftime("%Y-%m-%d") if dal else ""
        di_file = m.get("stato") == "attivo" or (bool(dal) and oggi >= dal)
        out[mid] = {**m, "attivo": att.get(mid, di_file)}
    return out


def attiva_manuale(mid: str, attivo: bool) -> None:
    f = _attivazioni_file()
    try:
        att = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        att = {}
    att[mid] = attivo
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(att, indent=1), encoding="utf-8")


def load_cta_models() -> dict:
    """CTA modello scritte da Gabriele, per manuale: {id_manuale: {"parola": ..., "modelli": [...]}}."""
    p = config.BRAND_FILE.with_name(config.BRAND_FILE.stem + "_cta.yaml")
    try:
        mods = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    # Gabriele 17/12: un manuale non ancora uscito (in arrivo nel catalogo) non ha CTA, né in testo né in immagine
    spenti = {mid for mid, m in catalogo_manuali().items() if not m.get("attivo")}
    return {k: v for k, v in mods.items() if k not in spenti}


def manuale_uscito(mid: str) -> bool:
    """False per i manuali del catalogo comune non ancora attivati su questa pagina (es. perche-lei-ti-ha-lasciato)."""
    m = catalogo_manuali().get(mid)
    return True if m is None else bool(m.get("attivo"))


def _cta_study_block(style: dict) -> str:
    st = style.get("cta_studio") or {}
    if not st.get("lezioni"):
        return ""
    schemi = "\n".join(f"- {x}" for x in st.get("schemi_aggancio") or [])
    return ("COME LE PAGINE MIGLIORI COLLEGANO LA CTA AL POST (studio di " + ", ".join("@" + p for p in st.get("pagine") or [])
            + "): usalo per scrivere l'aggancio tra il post e la CTA, così che sembri la naturale continuazione.\n"
            + st["lezioni"] + ("\nSchemi di transizione:\n" + schemi if schemi else "") + "\n")


def _cta_models_block() -> str:
    mods = load_cta_models()
    if not mods:
        return ""
    out = ["MODELLI CTA SCRITTI DA GABRIELE (la slide CTA finale per un manuale parte SEMPRE da uno di questi):"]
    for mid, m in mods.items():
        out.append(f"- manuale {mid} · " + (f"parola da commentare: \"{m['parola']}\"" if m.get("parola")
                                              else "niente parola da commentare: solo link in bio"))
        for i, t in enumerate(m.get("modelli") or [], 1):
            out.append(f"  {mid}#{i}: " + " / ".join(x.strip() for x in t.strip().splitlines() if x.strip()))
    return "\n".join(out) + "\n"


def load_style() -> dict:
    """Guida di stile ed esempi ricavati da /analizza (vuoto finché non la lanci)."""
    p = config.DATA_DIR / "stile.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _image_block(data: bytes, max_side: int = 1280) -> dict:
    img = Image.open(io.BytesIO(data)).convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.b64encode(buf.getvalue()).decode()}}


def plain(t: str) -> str:
    """Testo senza i segni di colore [[ ]] e grassetto {{ }}."""
    from .textslide import graffe_doppie
    return graffe_doppie(t).replace("[[", "").replace("]]", "").replace("{{", "").replace("}}", "")


_CENSURA_DEFAULT = ["sesso", "cazzo", "cazzi", "cazzate", "cazzata", "incazzato", "incazzata", "fottuto", "fottuta",
                    "fottere", "fottiti", "merda", "puttana", "puttane", "stronzo", "stronza", "stronzate",
                    "coglione", "coglioni", "troia", "troie", "figa", "scopare", "scopata"]


def _censura_parola(w: str) -> str:
    """Solo la penultima lettera diventa asterisco: sesso -> ses*o, cazzo -> caz*o."""
    return w[:-2] + "*" + w[-1] if len(w) >= 3 else w


def censor(text: str, brand: dict | None = None) -> str:
    """Parolacce censurate con gli asterischi (elenco in brand: parole_censurate)."""
    words = (brand or {}).get("parole_censurate") if brand else None
    words = words or _CENSURA_DEFAULT
    if not text:
        return text
    # Gabriele 26/12: "hoe"/"h*e" lasciato in inglese diventa sempre "tr*e" (maiuscolo se lo era)
    text = re.sub(r"\b(?:h\*e|hoe)s?\b|\bh\*es\b",
                  lambda m: "TR*E" if m.group(0)[:1].isupper() and m.group(0)[-1:].isupper() else
                  ("Tr*e" if m.group(0)[:1].isupper() else "tr*e"), text, flags=re.IGNORECASE)
    pat = re.compile(r"\b(" + "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True)) + r")\b",
                     re.IGNORECASE)
    text = pat.sub(lambda m: _censura_parola(m.group(0)), text)
    return _un_solo_asterisco(text, words)


def _un_solo_asterisco(text: str, words: list) -> str:
    """Parole già censurate dal modello (stron*a*e, ca**o): se si riconosce la parola dell'elenco, si rifà la
    censura giusta con UN solo asterisco sulla penultima lettera (stronza*e, caz*o). Regola di Gabriele."""
    def fix(m):
        w = m.group(0)
        if w.count("*") == 1 and len(w) >= 3 and w[-2] == "*":
            return w                                      # già giusta
        forma = re.compile("".join(r"[^\W\d_]{0,3}" if c == "*" else re.escape(c) for c in re.sub(r"\*+", "*", w)),
                           re.IGNORECASE)
        cand = [p for p in words if len(p) == len(w) and forma.fullmatch(p)] or \
               [p for p in words if forma.fullmatch(p)]
        if len(cand) != 1:            # parola non in elenco: almeno un asterisco solo (bul**hit -> bul*hit)
            return re.sub(r"\*+", "*", w) if len(re.findall(r"\*+", w)) == 1 else w
        giusta = _censura_parola(cand[0])
        # stesse maiuscole dell'originale (lettere visibili), il resto minuscolo
        if w.isupper() or w.replace("*", "").isupper():
            return giusta.upper()
        return (giusta[0].upper() + giusta[1:]) if w[0].isupper() else giusta
    # solo asterischi DENTRO la parola (lettere prima e dopo): il **grassetto** non si tocca
    return re.sub(r"[^\W\d_]+(?:\*+[^\W\d_]+)+", fix, text)


def clean_text(s: str) -> str:
    # via gli asterischi del grassetto markdown, ma restano quelli DENTRO una parola (censura: caz*o)
    def _ast(m):
        a, b = m.start(), m.end()
        inside = a > 0 and b < len(s) and s[a - 1].isalpha() and s[b].isalpha()
        return m.group(0) if inside else ""
    s = re.sub(r"\*+", _ast, s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    try:
        s = censor(s, load_brand())
    except Exception:
        s = censor(s)
    s = re.sub(r"\s*[—–]\s*", ", ", s)
    return s.strip()


def _strict_schema(schema):
    """Per gli strumenti 'strict' ogni oggetto deve dichiarare additionalProperties: false."""
    if isinstance(schema, dict):
        out = {k: _strict_schema(v) for k, v in schema.items()}
        if out.get("type") == "object":
            out.setdefault("additionalProperties", False)
        return out
    if isinstance(schema, list):
        return [_strict_schema(x) for x in schema]
    return schema


def modello_testo(claude_model: str) -> str:
    """Traduzione, rilettura e descrizione: modello OpenAI economico se TESTO_MOTORE=openai, altrimenti Claude."""
    return config.OPENAI_TEXT_MODEL if config.TESTO_MOTORE == "openai" and config.OPENAI_API_KEY else claude_model


_oa_client = None


def _openai_content(content: list) -> list:
    out = []
    for b in content:
        t = b.get("type")
        if t == "text":
            out.append({"type": "text", "text": b["text"]})
        elif t == "image":
            src = b.get("source") or {}
            url = src.get("url") or f"data:{src.get('media_type', 'image/jpeg')};base64,{src.get('data', '')}"
            out.append({"type": "image_url", "image_url": {"url": url, "detail": "high"}})
    return out


class _UsoOpenAI:
    def __init__(self, u):
        cached = int(getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", 0) or 0)
        self.input_tokens = int(getattr(u, "prompt_tokens", 0) or 0) - cached
        self.cache_read_input_tokens = cached
        self.cache_creation_input_tokens = 0
        self.output_tokens = int(getattr(u, "completion_tokens", 0) or 0)


# modelli OpenAI che vogliono reasoning_effort='none' per usare gli strumenti (si impara alla prima chiamata)
_SENZA_RAGIONAMENTO = {"gpt-6.1-terra"}


def _tool_call_openai(system: str, content: list, tool: dict, model: str, max_tokens: int) -> dict:
    """Stessa chiamata di _tool_call, ma su un modello OpenAI (funzione obbligatoria, risposta in JSON)."""
    global _oa_client
    from openai import OpenAI, BadRequestError, NotFoundError, PermissionDeniedError
    from bot import costi
    if _oa_client is None:
        _oa_client = OpenAI(api_key=config.OPENAI_API_KEY, timeout=300, max_retries=2)
    fn = {"type": "function", "function": {"name": tool["name"], "description": tool.get("description", ""),
                                           "parameters": tool["input_schema"]}}
    msgs = ([{"role": "system", "content": system}] if system else []) + \
        [{"role": "user", "content": _openai_content(content)}]
    # 14/12: gpt-5.4-mini rifiuta reasoning_effort insieme agli strumenti (/v1/chat/completions): non si manda più,
    # così non c'è una chiamata a vuoto prima di ogni risposta
    extra = {"reasoning_effort": "none"} if model in _SENZA_RAGIONAMENTO else {}
    max_out = max(max_tokens, 16000)
    for attempt in range(4):
        try:
            resp = _oa_client.chat.completions.create(
                model=model, messages=msgs, tools=[fn], max_completion_tokens=max_out,
                tool_choice={"type": "function", "function": {"name": tool["name"]}}, **extra)
        except BadRequestError as e:
            # 18/12: gpt-6.1-terra ragiona di default e rifiuta gli strumenti se non si dice reasoning_effort='none'
            # (finora ogni chiamata ripiegava su gpt-5.4-mini). Si riprova sullo stesso modello con 'none'.
            if "reasoning_effort" in str(e) and extra.get("reasoning_effort") != "none":
                log.info("OpenAI %s: uso reasoning_effort='none' per poter usare gli strumenti", model)
                extra = {"reasoning_effort": "none"}
                _SENZA_RAGIONAMENTO.add(model)
                continue
            if extra:   # modello senza ragionamento regolabile: riprova senza
                log.warning("OpenAI %s: riprovo senza reasoning_effort (%s)", model, e)
                extra = {}
                continue
            if model != config.OPENAI_TEXT_FALLBACK:      # 17/12: modello nuovo che rifiuta la richiesta
                log.warning("OpenAI %s rifiuta la richiesta, uso %s: %s", model, config.OPENAI_TEXT_FALLBACK, e)
                model, extra = config.OPENAI_TEXT_FALLBACK, {}
                continue
            raise
        except (NotFoundError, PermissionDeniedError) as e:
            if model != config.OPENAI_TEXT_FALLBACK:
                log.warning("Modello OpenAI %s non disponibile, uso %s: %s", model, config.OPENAI_TEXT_FALLBACK, e)
                model, extra = config.OPENAI_TEXT_FALLBACK, {}
                continue
            raise
        costi.registra(tool["name"], model, _UsoOpenAI(resp.usage))
        ch = resp.choices[0]
        calls = getattr(ch.message, "tool_calls", None) or []
        if ch.finish_reason == "length" and not calls:
            if max_out < 64000:
                max_out = min(64000, max_out * 2)
                continue
            raise RuntimeError("Risposta di OpenAI troncata: post troppo lungo.")
        for c in calls:
            try:
                return json.loads(c.function.arguments)
            except Exception as e:
                log.warning("OpenAI: JSON non valido (%s), riprovo", e)
                break
        else:
            log.warning("OpenAI ha risposto senza usare %s (tentativo %s)", tool["name"], attempt + 1)
    raise RuntimeError("OpenAI non ha restituito il risultato.")


def _tool_call(system: str, content: list, tool: dict, model: str | None = None, max_tokens: int = 8000,
               cache_ora: bool = False) -> dict:
    """Chiede a Claude di rispondere usando lo strumento indicato.
    I modelli 5.5 non accettano tool_choice forzato: si usa 'auto' con lo strumento 'strict'
    e l'istruzione esplicita di usarlo. Se il modello risponde a parole, si riprova una volta."""
    instruction = {"type": "text", "text": f"Rispondi esclusivamente chiamando lo strumento {tool['name']}."}
    strict_tool = {**tool, "input_schema": _strict_schema(tool["input_schema"]), "strict": True}
    use_strict = True
    from bot import costi
    costi.controlla(tool["name"])
    if (model or "").startswith("gpt"):
        return _tool_call_openai(system, content, tool, model, max_tokens)
    for attempt in range(4):
        try:
            resp = client().messages.create(
                model=model or config.CLAUDE_MODEL,
                max_tokens=max_tokens,
                # cache: istruzioni e strumento uguali da una chiamata all'altra costano un decimo dalla seconda in poi
                # cache_ora: istruzioni usate a ogni post (descrizione, correzioni) restano in cache un'ora, non 5 minuti
                system=[{"type": "text", "text": system,
                         "cache_control": {"type": "ephemeral", "ttl": "1h"} if (cache_ora and config.CACHE_ORA)
                         else {"type": "ephemeral"}}]
                if system else [],
                tools=[strict_tool if use_strict else tool],
                tool_choice={"type": "auto"},
                messages=[{"role": "user", "content": list(content) + [instruction]}],
            )
        except anthropic.BadRequestError as e:
            if use_strict:   # schema non accettato in modalità strict: riprova con lo strumento normale
                log.warning("Strumento strict non accettato, riprovo senza: %s", e)
                use_strict = False
                continue
            raise
        costi.registra(tool["name"], model or config.CLAUDE_MODEL, getattr(resp, "usage", None))
        if resp.stop_reason == "max_tokens":
            # 07/12: un carosello molto lungo superava lo spazio di risposta e il post falliva. Si riprova con il
            # doppio dello spazio (fino a 48.000), poi ci si arrende.
            if max_tokens < 48000:
                log.warning("Risposta di Claude troncata (%s token): riprovo con più spazio", max_tokens)
                max_tokens = min(48000, max_tokens * 2)
                continue
            raise RuntimeError("Risposta di Claude troncata: post troppo lungo.")
        for block in resp.content:
            if block.type == "tool_use":
                return dict(block.input)
        log.warning("Claude ha risposto senza usare %s (tentativo %s)", tool["name"], attempt + 1)
    raise RuntimeError("Claude non ha restituito il risultato.")


IG_MAX = 2200          # limite di Instagram per la descrizione


def descrizione_instagram(desc: str, brand: dict | None = None) -> str:
    """Gabriele 01/12: la descrizione deve stare SEMPRE nei 2200 caratteri di Instagram e finire SEMPRE con gli
    hashtag, su tutte le pagine. Se mancano si prendono dal bacino della pagina (i più vicini al testo); se è troppo
    lunga si accorcia la spiegazione in mezzo, mai l'aggancio iniziale, la CTA o "Sei d'accordo con il post?"."""
    import re as _re
    brand = brand if brand is not None else load_brand()
    testo = (desc or "").strip()
    testo = _re.sub(r"(?m)^\s*-{3,}\s*$\n?", "", testo)   # il segno del taglio in 2 slide non va nella descrizione
    righe = testo.split("\n")
    tags: list[str] = []
    def _solo_tag(r: str) -> bool:
        tok = r.replace(",", " ").split()
        return bool(tok) and all(t.startswith("#") for t in tok)
    while righe and (not righe[-1].strip() or _solo_tag(righe[-1])):
        tags = ["#" + _re.sub(r"[^\wÀ-ÿ]", "", t[1:]) for t in righe[-1].replace(",", " ").split()
                if _re.sub(r"[^\wÀ-ÿ]", "", t[1:])] + tags
        righe.pop()
    corpo = "\n".join(righe).strip()
    tags = list(dict.fromkeys(t.lower() for t in tags))
    if len(tags) < 3:
        bacino = _re.findall(r"#[\wÀ-ÿ]+", str(brand.get("hashtag") or ""))
        low = corpo.lower()
        vicini = sorted(bacino, key=lambda h: -sum(1 for w in _re.findall(r"[a-zà-ÿ]{4,}", h[1:].lower()) if w in low
                                                    or h[1:].lower()[:6] in low))
        for h in vicini:
            if len(tags) >= 5:
                break
            if h.lower() not in tags:
                tags.append(h.lower())
    # Gabriele 08/12: su AttraiSeduci tra gli hashtag ci sono SEMPRE #seduzione e #attrazione (hashtag_fissi)
    fissi = [("#" + str(h).lstrip("#")).lower() for h in (brand.get("hashtag_fissi") or [])]
    if fissi:
        tags = fissi + [t for t in tags if t not in fissi]
    tags = tags[:5]
    coda = " ".join(tags)
    spazio = IG_MAX - (len(coda) + 2 if coda else 0)
    if len(corpo) > spazio:
        par = [x for x in corpo.split("\n\n") if x.strip()]
        protetti = {0, len(par) - 1}
        for i, x in enumerate(par):        # CTA e domanda finale non si toccano
            if _re.search(r"commenta|link in bio|sei d.accordo|segui", x, _re.I):
                protetti.add(i)
        while len("\n\n".join(par)) > spazio:
            liberi = [i for i in range(len(par)) if i not in protetti]
            if not liberi:
                break
            i = max(liberi, key=lambda j: len(par[j]))
            frasi = _re.split(r"(?<=[.!?])\s+", par[i])
            if len(frasi) > 1:
                par[i] = " ".join(frasi[:-1])          # si toglie l'ultima frase del paragrafo più lungo
            else:
                par.pop(i)
                protetti = {j - (1 if j > i else 0) for j in protetti}
        corpo = "\n\n".join(par)
        if len(corpo) > spazio:                        # caso estremo: si taglia a una frase intera
            cut = corpo[:spazio]
            corpo = cut[: max(cut.rfind(". ") + 1, cut.rfind("\n"), spazio - 200)].strip()
    return (corpo + ("\n\n" + coda if coda else "")).strip()


def _finalize(post: dict) -> dict:
    post["descrizione"] = clean_text(post.get("descrizione", ""))
    if len(post["descrizione"]) > IG_MAX:
        try:
            post["descrizione"] = descrizione_instagram(post["descrizione"])
        except Exception:
            cut = post["descrizione"][:IG_MAX]
            post["descrizione"] = cut[: max(cut.rfind("\n"), cut.rfind(". ") + 1, 1800)].strip()
    for s in post.get("slides", []):
        s["testo"] = clean_text(s.get("testo", ""))
    post.setdefault("slide_da_rifare", [])
    return post


def _rules_block(rules: list[dict]) -> str:
    return "\n".join(f"- {r['text']}" for r in rules) or "- (nessuna)"


# ---------------------------------------------------------------- 1. slide

REGOLA_BATTUTE = (
    "- BATTUTE DI DIALOGHI E FUMETTI (Gabriele 17/12: la ragazza diceva 'Ero davvero così tossico?'): ogni battuta "
    "si accorda con CHI LA DICE, che vedi nell'immagine (la nuvoletta parte da lui o da lei). Se parla una DONNA "
    "aggettivi e participi su di lei sono al femminile ('Ero davvero così tossica?', 'Sono stanca', 'Me ne sono "
    "andata'); se parla un UOMO al maschile. Allo stesso modo chi riceve la battuta ('Sei stata tu' detto a lei). "
    "La regola sul lettore uomo NON cambia il genere dei personaggi che parlano.\n")


def regola_genere(brand: dict) -> str:
    """Gabriele 15/12 (post 288 "Il tuo ex non è un amico"): su una pagina per UOMINI il post era uscito rivolto a una
    donna. Chi legge è un uomo, quindi l'altra persona è una donna, anche quando l'inglese è neutro."""
    pub = str(brand.get("pubblico") or "").lower()
    if not pub.startswith("uomin"):
        return ""
    return ("- GENERE (regola fissa): chi legge è un UOMO; la persona di cui si parla (ex, partner, crush, "
            "\"someone\", \"they\", \"them\", \"your person\") è una DONNA. In italiano quindi SEMPRE: \"la tua "
            "ex\", \"lei\", \"le scrivi\", \"è tornata\", \"la ragazza che ti piace\"; MAI \"il tuo ex\", \"lui\", "
            "\"gli scrivi\" riferiti al partner, e mai aggettivi al femminile per chi legge (\"sei pronta\"). Se il "
            "post originale era scritto per una donna, ribaltalo verso l'uomo tenendo lo stesso senso. Questo vale "
            "per il testo rivolto al lettore, NON per le battute dei personaggi nei dialoghi (vedi sotto).\n")


def _slides_system(brand: dict, rules: list[dict]) -> str:
    modo = (brand.get("traduzione_slide") or "fedele").lower()
    return f"""Sei il traduttore delle slide per la pagina Instagram italiana {brand['nome']} (@{brand['handle']}).
Ricevi le slide di un post di una pagina collaboratrice che ci ha autorizzato a ripubblicare i suoi contenuti.
Il post può essere in inglese, in spagnolo o in un'altra lingua: tutto va in italiano, con le stesse regole.

- SPAGNOLO (Gabriele 25/12): lo spagnolo somiglia all'italiano, quindi è facile lasciare parole spagnole o
  tradurre i falsi amici alla lettera. Nessuna parola spagnola deve restare. Falsi amici: "embarazada" = incinta;
  "burro" = asino; "salir con alguien" = frequentarsi, uscire con lei; "ligar" = provarci, rimorchiare; "largo" =
  lungo; "rato" = un po'; "contestar" = rispondere; "enojado/enfadado" = arrabbiato; "novia" = la tua ragazza;
  "esposa" = moglie; "pareja" = partner, la coppia; "te quiero" = ti amo / ti voglio bene secondo il contesto;
  "ilusionado" = preso, ci speri; "acostarse con" = andarci a letto; "olvidar" = dimenticare; "exquisita" =
  bellissima/da urlo, non "squisita". Le frasi fatte spagnole si rendono con quelle italiane, come per l'inglese.

- Leggi con attenzione tutto il testo di ogni slide e trascrivilo in testo_originale.
- {TRADUZIONE.get(modo, TRADUZIONE['fedele'])}
{regola_genere(brand)}{REGOLA_BATTUTE}- ITALIANO VERO, MAI CALCHI (Gabriele 16/12: "6 trucchi di tocco che la fonderanno" non ha senso in italiano).
  Ogni frase deve essere una frase che un ragazzo italiano direbbe o leggerebbe su Instagram. Le espressioni
  inglesi si rendono col loro equivalente italiano, non parola per parola: "touching hacks that will melt her" ->
  "modi di toccarla che la eccitano"; "she'll melt" -> "si scioglie"; "game changer" -> "cambia tutto"; "red flag"
  -> "campanello d'allarme"; "If you need convincing, go explore other options" -> "Se ti devo convincere, vai
  pure a cercare altrove" (NON "Se devi essere convinto, va' a cercarti altre opzioni"); "I'm not running a
  campaign for myself" -> "Non sono in campagna elettorale" (NON "non sto facendo campagna vendita per me").
  Se una parola italiana suona strana o inventata ("fonderanno", "tocco hack", "campagna vendita"), cambiala.
  Punteggiatura: mai doppia (".!", "!.", "?.").
- DAL PORTOGHESE/SPAGNOLO SI TRADUCE IL SENSO, NON LE PAROLE (Gabriele 02/01: "Sono single perché una donna finta,
  da locale e viziata è anche una perdita di tempo" non significa niente). "também" / "también" spesso non è
  "anche": rafforza ("è solo", "è comunque"); "de balada" = "da discoteca"; "falsa" (persona) = "falsa", non
  "finta"; "mimada" = "viziata"; "perda de tempo" = "tempo perso". Rileggi la frase come la direbbe un ragazzo
  italiano: "Sono single perché le donne false, da discoteca e viziate sono solo tempo perso." Ogni "anche"
  deve avere qualcosa a cui riferirsi nella slide, altrimenti si toglie.
- PUNTEGGIATURA NEI TITOLI (Gabriele 02/01): l'a capo non sostituisce la punteggiatura. "UOMINI SINGLE / LA
  RAGAZZA GIUSTA CERCA AMORE / LE ALTRE CERCANO SOLO AIUTO" -> "UOMINI SINGLE: / LA RAGAZZA GIUSTA CERCA AMORE, /
  LE ALTRE CERCANO SOLO AIUTO." Due punti dopo chi si chiama in causa, virgole tra le frasi, punto in fondo.
- SENSO LETTERALE NEGLI ELENCHI (Gabriele 31/12): con un soggetto in testa ("Prima che ti lasci, lei:") ogni
  punto letto attaccato al soggetto deve reggere da solo, con chi fa cosa a chi esplicito: "stops sleeping with
  you" -> "smette di venire a letto con te" (NON "smette di andarci a letto"). Niente "ci", "lo", "ne" che
  rimandano a cose non dette.
- CHI PARLA A CHI (Gabriele 18/12): se l'originale si rivolge a qualcuno ("Dear married men,", "To the guy
  who...", "Ladies,"), l'italiano deve far capire SUBITO che è un messaggio diretto a lui: "Caro uomo sposato,"
  / "A te che sei sposato:" / "A te che...", NON un'etichetta sospesa come "Uomini sposati,". E la frase deve
  scorrere come in inglese: "the lady u think is better than ur wife is just good because she's not living
  with you" -> "quella che ti sembra migliore di tua moglie lo è solo perché non vive con te" (NON "la donna che
  credi migliore di tua moglie è solo tale perché...").
- PRIMA il senso, POI l'impaginazione. Scrivi ogni frase come la direbbe a voce un italiano, poi sistemala nelle
  righe. Gli a capo dell'originale sono un'indicazione, non un vincolo: se per suonare naturale serve una riga
  in più o in meno, va bene (il testo si ridistribuisce da solo nello stesso spazio). Una frase rigida che
  rispetta le righe è un errore; una frase naturale con un a capo diverso no.
  Negli elenchi: un elemento per riga, sempre. Titoli e copertine: corti e d'impatto come l'originale.
- Battute di vignette/fumetti: lo spazio nella nuvoletta è limitato, quindi l'italiano non deve essere molto più
  lungo dell'inglese (massimo +15% di caratteri). Si ottiene con la frase più parlata e asciutta, non con
  quella letterale: "I ran into my ex tonight." -> "Stasera ho visto il mio ex."; "You moved on that fast?" ->
  "Hai già voltato pagina?"; "I just stopped begging" -> "Ho solo smesso di elemosinare".
- Stesso numero di slide e stesso ordine.
- MAI AGGIUNGERE FRASI (Gabriele 17/12: una frase di 10 parole era diventata un testo di 60). Il testo di una
  slide è SOLO quello scritto sulla slide: niente frasi prese dalla descrizione del post, niente spiegazioni,
  niente seconde e terze frasi "di rinforzo". Una frase secca resta una frase secca. Conta le parole: l'italiano
  ha al massimo le parole dell'originale più un quinto (10 parole -> massimo 12-13).
- Unica eccezione alla fedeltà: se una slide contiene una CTA o un riferimento alla pagina di origine
  (segui @..., link in bio, nome della pagina), sostituiscilo con il nostro equivalente per {brand['nome']}.
  Ma UNA SOLA CTA PER POST (Gabriele 29/11): la CTA è solo l'ultima slide, che aggiungiamo noi. Un invito a
  metà carosello o in fondo a una slide di contenuto (segui, salva, condividi, link in bio, commenta) si TOGLIE
  invece di tradurlo; una slide che è solo una CTA va segnata e_cta. Lo stesso per la pubblicità del PRODOTTO
  della pagina di origine dentro le slide ("The complete male frame -> in my book, link in bio", "full guide in my
  ebook", "my course"): quel libro non è nostro e non esiste per noi, quindi quella riga si TOGLIE (testo vuoto
  nel suo blocco), mai tradotta (Gabriele 16/12: "il nostro libro non si chiama il frame completo").
- Niente asterischi (salvo la censura), niente trattini lunghi, niente emoji nel testo delle slide.
- Niente volgarità gratuite o parole che suonano basse ('cesso', 'sfigato', 'sbruffone' come insulto facile):
  usa parole forti ma pulite ('uno qualunque', 'il primo che passa', 'uno che si vende meglio di te').
  Una parolaccia si tiene solo se nell'originale c'è e dà forza alla frase: verrà censurata da sola, con un solo asterisco (caz*o).
- In blocchi descrivi ogni blocco di testo separato: testo italiano e riquadro che occupa il testo ORIGINALE
  (in millesimi, stretto attorno alle lettere), colore, allineamento, spessore, maiuscolo. Il testo verrà
  riscritto esattamente lì sopra l'immagine ripulita, quindi le misure devono essere accurate.
  OGNI scritta della slide deve stare in un blocco (titoletti colorati, sottotitoli piccoli, numeri, frasi
  finali): se una scritta resta fuori dai blocchi rimane nella lingua originale sulla slide. Se titoletto e testo hanno
  colori diversi, o se c'è un sottotitolo separato, sono blocchi separati.
  Non includere nei blocchi il watermark o l'handle della pagina. Ogni slide con testo da tradurre deve
  avere i suoi blocchi: un blocco per ogni gruppo di righe separato da uno spazio vuoto.
  PAROLE EVIDENZIATE: guarda con attenzione ogni slide. Se alcune parole hanno un colore diverso dal resto
  (es. rosse in un testo bianco) mettile tra [[ ]] e scrivi il loro colore in colore_evidenziato; se alcune
  parole sono in grassetto in mezzo a testo normale mettile tra {{ }}. Nella traduzione evidenzia le parole
  italiane che hanno lo stesso ruolo. Non perdere mai un'evidenziazione dell'originale.
  colore_evidenziato vuoto solo se non ci sono parole di un altro colore.
- Segnala in watermark_originale handle, nome o logo di un'altra pagina e dove si trova (anche una firma piccola
  in basso tra trattini, come '-@pagina-', è il watermark: va segnalata con il suo riquadro). Se è il nostro (@{brand['handle']}, {brand['nome']}) o non c'è, lascialo vuoto.
- da_modificare = false per le slide già in italiano e senza riferimenti ad altre pagine (comprese le slide con la nostra CTA o il nostro profilo): restano identiche all'originale e i blocchi riportano il testo originale.

Regole fisse date da Gabriele (valgono anche qui se riguardano le slide):
{_rules_block(rules)}
"""


AGGANCI_CTA = {   # Gabriele 20/11: "non possiamo usare sempre gli stessi stili di call to action"
    "riconoscimento": "riconoscimento: si aggancia a ciò che il lettore ha appena letto ('Se anche uno solo di questi "
                      "segnali ti riguarda…', 'Se questa frase ti ha colpito…'), nel formato del post",
    "domanda": "domanda provocatoria: 'Adesso lascia che ti faccia una domanda.' e poi UNA domanda scomoda e precisa sul "
               "post, che lo mette davanti a sé stesso; poi il collegamento",
    "verita": "verità scomoda: apre con la cosa che nessuno gli ha mai detto in faccia su questo tema, secca, poi il "
              "collegamento",
    "costo": "costo dell'attesa: cosa succede se resta com'è (la prossima volta che…, tra sei mesi…), concreto e "
             "brutale, poi il collegamento",
    "ribaltamento": "ribaltamento: 'Il problema non è lei. È…' / 'Non ti manca X, ti manca Y': rovescia la convinzione "
                    "del lettore sul post, poi il collegamento",
    "sfida": "sfida diretta: lo provoca su un comportamento preciso che ha quasi sicuramente ('Scommetto che anche "
             "stasera…', 'Dimmi la verità:…'), poi il collegamento",
    "meccanismo": "il perché: 'C'è un motivo preciso per cui…' e in una riga il meccanismo psicologico dietro il post, "
                  "poi il collegamento",
}


ESEMPI_CTA = {   # Gabriele 06/12: "le CTA per ogni pagina vanno fatte da dio"; il manuale si presenta con curiosità
    "attraiseduci": [
        "Il suo no dura cinque secondi. / Il rimpianto di non averci provato ti segue per anni. // Nel manuale "
        "\"Diventa l'uomo a cui nessuna donna sa resistere\" scoprirai cosa accende davvero il desiderio nella mente "
        "di una donna. E quando inizi a vederlo, non puoi più tornare indietro. // Commenta ATTRAZIONE.",
        "Ogni volta che rimandi, quella donna la conquista un altro. / Uno che non è migliore di te: sa solo una cosa "
        "che tu ancora non sai. // È la prima cosa che ti svelo in \"Diventa l'uomo a cui nessuna donna sa resistere\". "
        "// Commenta ATTRAZIONE.",
    ],
    "poteresociale": [
        "Ti interrompono perché sanno che non reagirai. / Non è educazione: è il posto che ti hanno dato. // In "
        "\"Potere Sociale\" ti mostro le regole non scritte che decidono chi viene ascoltato in una stanza. Una volta "
        "che le vedi, le noti ovunque. // Commenta POTERE.",
        "In ogni gruppo c'è chi decide e chi si adatta. / E chi decide non è quasi mai il più bravo. // Perché? Te lo "
        "spiego in \"Potere Sociale\", ed è la cosa che nessuno ti ha mai detto. // Commenta POTERE.",
    ],
    "amoreinfedele": [
        "Non sei tu che non riesci a staccarti. / È lui che sa esattamente quando tornare. // In \"Nella mente del "
        "partner narcisista\" scoprirai cosa succede davvero nella sua testa ogni volta che torna. E dopo, le sue "
        "promesse non suoneranno più allo stesso modo. // Commenta NARCISISTA.",
        "Ti ha fatto credere di essere troppo sensibile. / Eri solo l'unica a vedere cosa stava succedendo. // In "
        "\"Nella mente del partner narcisista\" ti mostro il copione che ripete con tutte. Quando lo riconosci, "
        "smette di funzionare. // Commenta LIBERTÀ.",
        "Se ti sei ritrovata in queste parole, non sei sola. / E non sei pazza. // Segui @amoreinfedele: qui trovi "
        "quello che nessuno ti ha mai spiegato.",
    ],
    "resetrelazionale": [
        "Continui a controllare se ha guardato le tue storie. / Non è nostalgia: è che non hai ancora ricostruito chi "
        "eri prima di lei. // Segui @resetrelazionale: qui si riparte da te, non da lei.",
    ],
    "ilpensatore": [
        "Ci sono frasi che leggi una volta e poi ti accorgi che parlavano di te. / Questa era una di quelle. // Segui "
        "@ilpensatore se vuoi continuare a guardarti dentro senza filtri.",
    ],
    "ascesamentale": [
        "Domani non diventi un altro. / Diventi quello che ripeti oggi. // In \"Abitudini\" scoprirai perché la forza "
        "di volontà non basta mai, e cosa usano invece quelli che non mollano. // Lo trovi nel link in bio.",
    ],
}


def cta_che_vende() -> str:
    """Regola fissa per la slide CTA finale (e la CTA della descrizione), con tono ed esempi della pagina.
    Gabriele 06/12: dove ci sono le SUE CTA modello (AttraiSeduci, Potere Sociale, Reset) si parte da quelle e si
    cambia solo l'aggancio: "quelle che ti avevo mandato funzionavano bene, poi hai iniziato a cambiarle. Male." """
    if any((v or {}).get("modelli") for v in load_cta_models().values() if isinstance(v, dict)):
        return ("SLIDE CTA FINALE CON IL MANUALE: parti SEMPRE da uno dei MODELLI CTA SCRITTI DA GABRIELE per quel "
                "manuale, il più vicino al post, e copialo IDENTICO dalla prima all'ultima parola, compresa la prima "
                "riga. Non cambiare l'aggancio, non accorciarlo, non 'migliorarlo', non riformularlo, non "
                "adattarlo al post (Gabriele 16/12: le CTA sono già pronte, non si adatta niente).")
    from . import pagine
    brand = load_brand()
    slug = pagine.corrente()
    donne = "donn" in str(brand.get("pubblico") or "").lower() and "uomin" not in str(brand.get("pubblico") or "").lower()
    tono = ("Tono della pagina: parla a una DONNA, al femminile, lucida e dalla sua parte, mai melensa, mai contro gli "
            "uomini in generale." if donne else
            "Tono della pagina: maschile, crudo, diretto, mai romantico, mai motivazionale da poster.")
    es = ESEMPI_CTA.get(slug) or ESEMPI_CTA["attraiseduci"]
    return (
        "COME SCRIVERE LA SLIDE CTA FINALE (testo_slide_finale), regola fissa (Gabriele 06/12: \"le CTA per ogni "
        "pagina vanno fatte da dio\"; le ultime \"non arrivavano come dolore forte e non erano persuasive\"):\n"
        "1. DOLORE, prima riga: colpisci chi legge in seconda persona con il dolore preciso che il post ha appena "
        "toccato, concreto e scomodo (una situazione vissuta, un costo che paga, una cosa che si racconta per non "
        "vederla). Mai frasi generiche senza un dolore vero dietro.\n"
        "2. FALSA CREDENZA DISTRUTTA: una frase che rovescia quello che crede (non ti manca X, ti manca Y; non è colpa "
        "tua, è…).\n"
        "3. CURIOSITÀ, non promessa piatta: il manuale si presenta stimolando chi legge, come un segreto che sta per "
        "scoprire e da cui non si torna indietro ('scoprirai cosa accende davvero il desiderio nella mente femminile, "
        "e quando inizi a vederlo non puoi più tornare indietro'; 'ti mostro le regole non scritte che…'; 'perché? "
        "te lo spiego in…'). Titolo tra virgolette. MAI frasi da indice o da corso tipo 'nel libro impari a farti "
        "rispettare', 'impari a gestire…', 'capisci cosa accende l'attrazione', 'ti aiuta a…'. Se è 'segui la "
        "pagina', cosa trova qui che non trova altrove, con la stessa tensione.\n"
        "4. CHIUSURA secca: la parola da commentare, o 'segui @pagina', o 'link in bio' dove la pagina non ha parole "
        "attive; niente giri tipo 'Dai un'occhiata al link in bio o…'.\n"
        "Massimo 40 parole, 3 paragrafi brevi, ogni parola deve pesare. Niente emoji, niente numeri o testimonianze "
        "inventati. Anche la slide 'segui la pagina' va scritta con la stessa forza, mai vuota.\n"
        + tono + "\n"
        "ESEMPI DEL LIVELLO GIUSTO PER QUESTA PAGINA (non copiarli: prendi tono e forza; '/' = a capo, '//' = "
        "paragrafo):\n- " + "\n- ".join(es) + "\n"
        "ESEMPI DA NON FARE: 'Il problema non è il suo no. È non averci provato. Nel mio manuale … capisci cosa "
        "accende l'attrazione. Dai un'occhiata al link in bio o commenta …' (piatto, nessun dolore, descrive il libro, "
        "chiusura molle); 'Nel libro impari a farti rispettare.' (promessa da indice, non incuriosisce)."
    )


def scegli_aggancio_cta() -> tuple[str, str]:
    """Ruota gli stili di aggancio della CTA: mai uno usato negli ultimi 4 post della pagina."""
    import random
    f = config.DATA_DIR / "agganci_cta.json"
    try:
        storia = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        storia = []
    liberi = [k for k in AGGANCI_CTA if k not in storia[-4:]] or list(AGGANCI_CTA)
    k = random.choice(liberi)
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps((storia + [k])[-20:]), encoding="utf-8")
    except Exception:
        pass
    return k, AGGANCI_CTA[k]


def _lezioni_scarti() -> str:
    """31/12: cosa Gabriele ha scartato dall'archivio e perché (va nel messaggio, non nelle istruzioni)."""
    try:
        from . import archivio, pagine
        t = archivio.lezioni_scarti(pagine.corrente())
        return ("\n\n" + t + "\n") if t else ""
    except Exception:
        return ""


def translate_slides(caption: str, owner: str, images: list[bytes], brand: dict, rules: list[dict]) -> dict:
    content: list = []
    for i, data in enumerate(images, 1):
        content.append({"type": "text", "text": f"Slide {i}:"})
        content.append(_image_block(data, 1024))
    content.append({"type": "text", "text": (
        f"Pagina di origine: @{owner}. Numero di slide: {len(images)}.\n"
        f"Descrizione originale, solo per capire il contesto:\n<<<\n{(caption or '(vuota)')[:2000]}\n>>>\n\n"
        f"STILE DI AGGANCIO della slide CTA finale per QUESTO post: {scegli_aggancio_cta()[1]}.\n\n"
        + cta_che_vende() + _lezioni_scarti()
    )})
    out = _tool_call(_slides_system(brand, rules), content, SLIDES_TOOL, model=modello_testo(config.SLIDES_MODEL), max_tokens=16000)
    try:
        out = polish_slides(out)
    except Exception as e:
        log.warning("Rilettura delle slide non riuscita, tengo la prima versione: %s", e)
    out["slides"] = out.get("slides", [])[:len(images)]
    av = out.get("avatar_su") if isinstance(out.get("avatar_su"), dict) else {}
    if (av.get("chi") or "").strip():           # l'avatar sempre sulla stessa persona in tutto il carosello
        dove = {int(n) for n in av.get("presente_in") or [] if str(n).isdigit() or isinstance(n, int)}
        _cp = out.get("chi_parla") if isinstance(out.get("chi_parla"), dict) else {}
        for s in out["slides"]:
            s["_avatar_chi"] = av["chi"].strip()
            if _cp.get("voce") == "dialogo":
                s["_avatar_sicuro"] = True      # 02/01: dialogo tra due persone, si sa chi è il nostro
            if dove:
                s["_avatar_qui"] = s.get("numero") in dove
    try:
        riporta_lunghezza(out["slides"], brand)
    except Exception as e:
        log.warning("Controllo lunghezza slide non riuscito: %s", e)
    togli_ripetizioni(out["slides"])                       # 23/12: controlli fissi, non affidati all'AI
    restano = ritraduci_inglese(out["slides"], brand)
    togli_ripetizioni(out["slides"])
    togli_cta_interne(out["slides"])
    sistema_segni(out["slides"])
    if restano:
        out["_in_inglese"] = restano
        log.warning("Slide ancora in lingua straniera dopo la ritraduzione: %s", restano)
    from . import ortografia                               # 23/12: niente errori di ortografia (doppie, accenti)
    ortografia.correggi_slides(out["slides"])
    ours = {brand["handle"].lower(), brand["nome"].lower().replace(" ", "")}
    own_post = (owner or "").lower() in ours
    for s in out["slides"]:
        for b in s.get("blocchi") or []:
            b["testo"] = clean_text(b.get("testo", ""))
        s["testo"] = plain(clean_text(s.get("testo") or "\n\n".join(b["testo"] for b in s.get("blocchi") or [])))
        wm = (s.get("watermark_originale") or "").lower().replace(" ", "").replace("@", "")
        if own_post or any(o in wm for o in ours):
            s["watermark_originale"] = ""      # il nostro marchio non va mai sostituito
            s["_nostra"] = True                # niente ricerca automatica della firma (images.trova_firme)
        if own_post:
            s["da_modificare"] = False         # post della nostra pagina: le slide restano com'erano
        s.setdefault("da_modificare", True)
    return out


def _parole(t: str) -> int:
    return len(re.findall(r"\w+", (t or "").replace("[[", "").replace("]]", "").replace("{{", "").replace("}}", "")))


def _frasi(t: str) -> int:
    """Numero di frasi (punto, punto esclamativo o interrogativo seguiti da testo o a fine testo)."""
    t = re.sub(r"\[\[|\]\]|\{\{|\}\}", "", t or "")
    t = re.sub(r"(\.\.\.|…)", ",", t)
    return len([f for f in re.split(r"[.!?]+", t) if _parole(f) >= 2])


def slide_gonfiate(slides: list[dict]) -> list[int]:
    """Indici delle slide il cui italiano è molto più lungo dell'originale (frasi aggiunte)."""
    out = []
    for i, sl in enumerate(slides):
        orig = _parole(sl.get("testo_originale", ""))
        if not orig or sl.get("e_cta"):
            continue
        testi = [b.get("testo", "") for b in sl.get("blocchi") or []] or [sl.get("testo", "")]
        it = sum(_parole(t) for t in testi)
        # Gabriele 18/12: "Dear married men, ..." (22 parole, 1 frase) era diventato 30 parole con una seconda
        # frase inventata ("Da lontano tutto sembra più bello..."). Soglia più stretta e controllo sulle frasi.
        if it > orig * 1.2 + 2 or (it > orig * 1.1 and _frasi(" ".join(testi)) > _frasi(sl.get("testo_originale", ""))):
            out.append(i)
    return out


ACCORCIA_TOOL = {
    "name": "slide_riportata",
    "description": "La traduzione italiana riportata alla lunghezza dell'originale.",
    "input_schema": {
        "type": "object",
        "properties": {
            "blocchi": {"type": "array", "items": {"type": "string"},
                        "description": "Il testo italiano di ogni blocco, stesso numero e ordine dei blocchi ricevuti, "
                                       "con gli stessi [[ ]] e {{ }} sulle parole che hanno lo stesso ruolo."},
        },
        "required": ["blocchi"],
    },
}


def riporta_lunghezza(slides: list[dict], brand: dict) -> None:
    """Gabriele 17/12: 'se il testo ha 10 parole tu non me lo mandi di 50'. Ogni slide gonfiata viene ritradotta
    tenendo SOLO quello che c'è scritto sull'originale, con al massimo un quinto di parole in più."""
    for i in slide_gonfiate(slides):
        sl = slides[i]
        orig = (sl.get("testo_originale") or "").strip()
        blocchi = sl.get("blocchi") or []
        testi = [b.get("testo", "") for b in blocchi] or [sl.get("testo", "")]
        limite = int(_parole(orig) * 1.2) + 2
        log.info("Slide %d gonfiata (%d parole su %d originali): la riporto alla lunghezza giusta",
                 i + 1, sum(_parole(t) for t in testi), _parole(orig))
        system = ("Sei il traduttore di " + brand["nome"] + ". Ti do il testo ORIGINALE di una slide e una traduzione "
                  "italiana sbagliata perché ha aggiunto frasi che sull'originale non ci sono. Riscrivi la traduzione "
                  "dicendo SOLO quello che dice l'originale, in italiano parlato e naturale, tono maschile, crudo e "
                  f"diretto. Al massimo {limite} parole in tutto. Niente frasi aggiunte, niente spiegazioni. "
                  f"Restituisci {len(testi)} blocchi, uno per ogni blocco ricevuto, nello stesso ordine "
                  "(un titoletto come 'Man to man:' resta un titoletto corto). Un blocco che contiene solo frasi "
                  "aggiunte, che sull'originale non ci sono, va restituito vuoto: \"\".")
        content = [{"type": "text", "text": "ORIGINALE:\n<<<\n" + orig + "\n>>>\n\nTRADUZIONE DA RIPORTARE ALLA "
                    "LUNGHEZZA GIUSTA (blocchi):\n" + "\n".join(f"{k + 1}. {t}" for k, t in enumerate(testi))}]
        out = _tool_call(system, content, ACCORCIA_TOOL, model=modello_testo(config.CHECK_MODEL), max_tokens=1500)
        nuovi = [clean_text(t) for t in out.get("blocchi") or []]
        if len(nuovi) != len(testi) or sum(_parole(t) for t in nuovi) > limite + 3:
            log.warning("Slide %d: la versione corta non torna, tengo la prima", i + 1)
            continue
        if blocchi:
            for b, t in zip(blocchi, nuovi):
                b["testo"] = t
        else:
            sl["testo"] = nuovi[0]


# ---------------------------------------------------------------- controlli fissi dopo la traduzione
# Gabriele 23/12: "Riguarda Titanic da uomo adulto. Ti si ribalta la testa." + "TI SI RIBALTA LA TESTA." (frase
# ripetuta in due blocchi) e "I'll never let go, Jack." / "Moments later..." rimasti in inglese. Questi controlli
# li fa il codice, non l'AI: un blocco che ripete un altro si toglie, un blocco in inglese si ritraduce.

_SEGNI = re.compile(r"\[\[|\]\]|\{\{|\}\}")
# parole che in italiano non esistono (niente prestiti usati in italiano: friendzone, ghosting, red flag, love...)
_INGLESE = set("""the and you your you're i'm i'll i've i'd he's she's it's that's there's what's don't doesn't didn't
can't won't wouldn't shouldn't couldn't isn't aren't wasn't weren't never always later moments moment just
when what where which who whom whose why how this that these those with without from about into over under
again only also very really because while after before then than though although she her hers he him his
they them their we our us my mine me myself yourself himself herself is are was were been being be have has had
do does did will would should could might must shall can let go goes going gone get gets got getting make makes
made know knows knew think thinks thought want wants wanted need needs feel feels felt says said tell tells told
see sees saw look looks looked come comes came give gives gave take takes took if or but not no yes of to at by
on for an a it in""".split())
_ITALIANO_ANCHE = {"a", "in", "no", "come", "me", "e", "con", "non"}      # parole che esistono anche in italiano
# Gabriele 25/12: "mi devi tradurre anche i post spagnoli". Parole che in italiano non esistono (o quasi mai)
_SPAGNOLO = set("""que qué pero los las el él ella ellas ellos nosotros usted ustedes muy mujer mujeres hombre hombres
cuando cuándo porque porqué está están estás estoy eres soy somos tú tienes tiene tengo tenemos hacer hace haces
hice puede puedes puedo siempre nunca nada algo alguien todo todos toda todas también aunque mientras después
antes hasta desde sin sobre y es fue ser estar quiero quieres quiere vida cosas mismo misma mejor peor mucho
mucha muchos ahora hoy ayer mañana cómo dónde quién hay ya así nos les sus mis tus novia novio esposa esposo
pareja ojos corazón alguna ninguna nadie vez veces sólo había habías eso esto esta este ese esa
principios ven meses horas años días semanas minutos segundos tóxico tóxica toxico toxica pendejo pendeja sacrificios
errores olvidado olvidada amplificado vilano según historia hola gracias adiós amigo amiga amigos amigas
dinero trabajo cariño querido querida guapa guapo bonita bonito feliz infeliz celos celoso celosa engaño engañar
infiel mentira mentiras perdón desamor relación relaciones ruptura llorar llora lloré beso besos noche
mañanas tarde siempre jamás ningún ningun cuál cual cuáles quién quienes dónde donde aquí allí ahí nuevo nueva
viejo vieja chica chico chicas chicos hijo hija hijos hijas hermano hermana bueno buena malo mala
nunca tampoco además entonces luego pues claro verdad mentir olvidar recuerdo recuerdos extraño extrañar
necesito necesitas necesita sabes sabe saber crees piensas pienso siento sientes ojalá""".split())
_SEGNI_SPAGNOLO = re.compile(r"[ñÑ¿¡áíúÁÍÚ]")


def spagnolo_rimasto(t: str) -> bool:
    if _SEGNI_SPAGNOLO.search(_SEGNI.sub("", t or "")):
        return True
    ws = _parole_norm(t)
    if not ws:
        return False
    es = [w for w in ws if w in _SPAGNOLO]
    return len(es) >= 2 or (len(ws) <= 4 and len(es) >= 1 and len(es) / len(ws) >= 0.25)


def _parole_norm(t: str) -> list[str]:
    return re.findall(r"[\wàèéìòóùÀÈÉÌÒÓÙ']+", _SEGNI.sub("", t or "").lower())


def inglese_rimasto(t: str) -> bool:
    ws = _parole_norm(t)
    if not ws:
        return False
    en = [w for w in ws if w in _INGLESE and w not in _ITALIANO_ANCHE]
    return len(en) >= 2 or (len(ws) <= 4 and len(en) >= 1 and len(en) / len(ws) >= 0.25)


# 02/01: anche il portoghese ("Você é um homem escolhendo uma parceira" rimasto su una slide)
_PORTOGHESE = set("""você voce vocês voces não nao uma umas um uns homem homens mulher mulheres alguém alguem também
tambem está estão estao então entao muito muita muitos muitas quando porque mas isso essa esse este esta aquilo
nunca sempre fazer faz fez pode podem quer querem sua seu suas seus dela dele delas deles nós nos mesmo agora
depois antes ainda já ja coisa coisas vida amor parceira parceiro escolhendo tentando corrigir destroem paz
melhor pior sozinho sozinha namorada namorado obrigado obrigada""".split())
_ITALIANO_PT = {"sua", "sempre", "esse", "nos", "paz", "vida", "ja", "faz", "esta", "este"}   # esistono anche in italiano
_SEGNI_PORTOGHESE = re.compile(r"[ãõçÃÕÇ]|\b(você|não|também|então|homens?|mulher(es)?|alguém)\b", re.IGNORECASE)


def portoghese_rimasto(t: str) -> bool:
    if _SEGNI_PORTOGHESE.search(_SEGNI.sub("", t or "")):
        return True
    ws = _parole_norm(t)
    pt = [w for w in ws if w in _PORTOGHESE and w not in _ITALIANO_PT]
    return len(pt) >= 3 or (0 < len(ws) <= 5 and len(pt) >= 2)


# 02/01 (Gabriele: "aggiungici tutto il vocabolario"): oltre alle liste, il vocabolario INTERO di inglese, spagnolo e
# portoghese (wordfreq: frequenza di ogni parola in ogni lingua). Una parola è straniera se in italiano quasi non si
# usa e in una di quelle lingue sì. I nomi propri (con la maiuscola) e i prestiti comuni (target, pancake) passano.
_PRESTITI = set("""reel reels post story stories follower followers like hook ghosting friendzone red flag flags
crush dating date match single gym mindset coach coaching alpha beta sigma simp ex partner feeling vibe vibes cringe
hater haters glow outfit selfie bio link dm direct""".split())


def parole_straniere(t: str) -> list[str]:
    try:
        from wordfreq import zipf_frequency as z
    except Exception:
        return []
    fuori = []
    for m in re.finditer(r"[A-Za-zÀ-ÿ']+", _SEGNI.sub("", t or "")):
        w = m.group(0).strip("'")
        if len(w) < 3 or (w[0].isupper() and not w.isupper()):
            continue
        lw = w.lower().replace("’", "'")
        if lw in _PRESTITI or z(lw, "it") >= 2.5:
            continue
        if max(z(lw, "en"), z(lw, "es"), z(lw, "pt")) >= 3.3:
            fuori.append(lw)
    return fuori


def straniero_rimasto(t: str) -> bool:
    """Testo rimasto (anche in parte) nella lingua del post di origine: inglese, spagnolo o portoghese."""
    if inglese_rimasto(t) or spagnolo_rimasto(t) or portoghese_rimasto(t):
        return True
    ws = _parole_norm(t)
    f = parole_straniere(t)
    return len(f) >= 2 or (0 < len(ws) <= 4 and len(f) >= 1)


def _togli_frase(testo: str, frase: str) -> str:
    """Toglie da testo la frase (stesse parole, maiuscole e segni [[ ]] {{ }} ignorati)."""
    ws = _parole_norm(frase)
    if not ws:
        return testo
    pat = r"(?:\[\[|\{\{)*" + r"(?:\W|\]\]|\}\}|\[\[|\{\{)+".join(re.escape(w) for w in ws) + r"[\W\]\}]*"
    nuovo = re.sub(pat, " ", testo, count=1, flags=re.IGNORECASE)
    nuovo = re.sub(r"[ \t]+", " ", nuovo)
    nuovo = "\n".join(r.strip() for r in nuovo.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", nuovo).strip()


def togli_ripetizioni(slides: list[dict]) -> int:
    """Se il testo di un blocco è già dentro un altro blocco della stessa slide, lo si toglie da quell'altro
    (resta nel blocco suo, con il suo stile). Due blocchi identici: il secondo si svuota. Restituisce quante
    ripetizioni ha tolto."""
    tolte = 0
    for sl in slides:
        bl = [b for b in sl.get("blocchi") or [] if (b.get("testo") or "").strip()]
        for b in bl:
            nb = " ".join(_parole_norm(b["testo"]))
            if len(nb.split()) < 2:
                continue
            for a in bl:
                if a is b or not (a.get("testo") or "").strip():
                    continue
                na = " ".join(_parole_norm(a["testo"]))
                if na == nb:
                    if bl.index(a) > bl.index(b):
                        a["testo"] = ""
                        tolte += 1
                elif f" {nb} " in f" {na} ":
                    a["testo"] = _togli_frase(a["testo"], b["testo"])
                    tolte += 1
        if tolte and sl.get("blocchi"):
            sl["testo"] = "\n\n".join(b["testo"] for b in sl["blocchi"] if (b.get("testo") or "").strip())
    if tolte:
        log.info("Tolte %d frasi ripetute tra blocchi della stessa slide", tolte)
    return tolte


# 02/01 (Gabriele: "non ci devono mai essere altre call to action oltre a quella che mettiamo noi"). La regola
# c'era solo nelle istruzioni all'AI; ora la fa anche il codice: ogni frase che invita a seguire, salvare,
# condividere, commentare, taggare, andare al link o "al prossimo post" si toglie dalle slide di contenuto
# (in italiano e nelle lingue d'origine). Una slide che resta vuota è una CTA dell'altra pagina: e_cta.
_CTA_INTERNA = re.compile(
    r"[^.!?\n]*(?:\bseguimi\b|\bseguici\b|\bsegui(?:\s+la\s+pagina|\s+il\s+profilo|\s+@|\s+per\s+(?:altr|non\s+perder|più))"
    r"|\bsalva(?:lo|telo|\s+(?:questo|il)\s+(?:post|carosello|contenuto)|\s+per\s+dopo)"
    r"|\bcondividi(?:lo)?\s+(?:con|questo|il\s+post|a\s+chi)|\bmanda(?:lo)?\s+(?:questo\s+(?:post|carosello)\s+|il\s+post\s+)?a\s+(?:un|chi|quell)|\binvialo\b|\btagga"
    r"|link\s+(?:in|nella|della|nel|del)\s+(?:mia\s+|la\s+|mio\s+)?(?:bio|profilo)|\bclicca\b|\bclick\b|nella\s+(?:mia\s+)?bio\b"
    r"|prima\s+che\s+(?:la|lo|li)\s+censurino|link\s+in\s+bio"
    r"|arrivat[oaie]\s+fin(?:o)?\s+qui|sfida\s+speciale|mollato\s+alla\s+seconda\s+slide|se\s+sei\s+arrivat[oa]\s+(?:fin\s+)?qui"
    r"|made\s+it\s+this\s+far"
    r"|(?-i:\b[A-ZÀ-Ý]{3,}(?:\s+[A-ZÀ-Ý]{3,})+)\s+(?:ti\s+(?:insegna|spiega|mostra|aiuta|svela)|è\s+il\s+(?:mio\s+)?(?:libro|manuale|corso|ebook))|\bcommenta\s+(?:[\x22\u201c\u00ab']|qui\b|sotto\b|con\s|la\s+parola|se\s|(?-i:[A-ZÀ-Ý]{2,}\b))|\bscrivi(?:mi)?\s+nei\s+commenti|\biscriviti\b|attiva\s+le\s+notifiche"
    r"|nel\s+prossimo\s+(?:post|carosello|video)|alla\s+prossima|\bti\s+aspetto\s+nel"
    r"|\bfollow\b|\bsave\s+(?:this|for)|\bshare\s+(?:this|with)|\bcomment\s+(?:[\x22\u201c\u00ab']|below\b|if\s|(?-i:[A-Z]{2,}\b))|\blink\s+in\s+(?:my\s+)?bio"
    r"|\bsíguenos\b|\bsígueme\b|\bguarda\s+este|\bcomparte\b|\bcomenta\s+(?:[\x22\u201c\u00ab']|(?-i:[A-ZÁ-Ú]{2,}\b))|\bsegue\s+(?:a\s+p|o\s+p)|\bsalve\s+esse)"
    r"[^.!?\n]*[.!?]*", re.I)


def _segni(t: str) -> str:
    """02/01: la freccia → non esiste nel font dei titoli (Anton): usciva un quadratino, il controllo scartava la
    copertina e il post arrivava senza prima slide. Diventa ». E "Cosa fa?, Ti insulta?," -> "Cosa fa? Ti insulta?"."""
    t = re.sub(r"\s*(?:→|➡️?|➜|➔|⟶|->)\s*", " » ", t or "").replace(" »\n", " »\n")
    t = re.sub(r"([?!])\s*,", r"\1", t)
    return re.sub(r"[ \t]{2,}", " ", t).strip() if t.strip() else t


def sistema_segni(slides: list[dict]) -> None:
    for sl in slides:
        for b in sl.get("blocchi") or []:
            if b.get("testo"):
                b["testo"] = _segni(b["testo"])
        if sl.get("testo"):
            sl["testo"] = _segni(sl["testo"])


def togli_cta_interne(slides: list[dict]) -> list[int]:
    tolte = []
    contenuto = [sl for sl in slides if not sl.get("e_cta") and not sl.get("_cta_nostra")]
    ultime = {id(sl) for sl in contenuto[-2:]}
    for sl in slides:
        if sl.get("e_cta") or sl.get("_cta_nostra"):
            continue
        # 02/01 sera ("VERITÀ CRUDA… clicca sul LINK della mia BIO"): una delle ultime 2 slide che contiene un
        # invito dell'altra pagina è la LORO slide promozionale (col loro prodotto): via tutta
        if id(sl) in ultime and _CTA_INTERNA.search(sl.get("testo") or ""):
            sl["e_cta"] = True
            tolte.append(sl.get("numero"))
            continue
        cambiata = False
        for b in sl.get("blocchi") or []:
            t = b.get("testo") or ""
            n = _CTA_INTERNA.sub("", t)
            if n != t:
                b["testo"] = re.sub(r"[ \t]{2,}", " ", n).strip()
                cambiata = True
        t = sl.get("testo") or ""
        n = _CTA_INTERNA.sub("", t)
        if n != t:
            sl["testo"] = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]{2,}", " ", n)).strip()
            cambiata = True
        if cambiata:
            if sl.get("blocchi"):
                sl["testo"] = "\n\n".join(b["testo"] for b in sl["blocchi"] if (b.get("testo") or "").strip())
            tolte.append(sl.get("numero"))
            if not _parole_norm(sl.get("testo") or ""):
                sl["e_cta"] = True                    # era solo una CTA dell'altra pagina
    if tolte:
        log.info("CTA dell'altra pagina tolte dalle slide %s", tolte)
    return tolte


def ritraduci_inglese(slides: list[dict], brand: dict) -> list[int]:
    """I blocchi rimasti (anche in parte) in inglese si ritraducono; restituisce i numeri delle slide che
    restano in inglese anche dopo (da segnalare, mai mandate come buone)."""
    restano = []
    for sl in slides:
        blocchi = sl.get("blocchi") or []
        # 02/01 (Gabriele: "mi ha lasciato anche la parte in inglese"): una slide senza blocchi ha il testo solo in
        # sl["testo"] e prima non veniva controllata: la si tratta come un blocco unico
        if not [b for b in blocchi if (b.get("testo") or "").strip()]:
            blocchi = [{"testo": sl.get("testo") or ""}]
            sl["_blocco_finto"] = True
        testi = [b.get("testo", "") for b in blocchi]
        if not any(straniero_rimasto(t) for t in testi):
            sl.pop("_blocco_finto", None)
            continue
        log.info("Slide %s: testo rimasto in lingua straniera, la ritraduco", sl.get("numero"))
        system = ("Sei il traduttore di " + brand["nome"] + ". Alcuni blocchi di questa slide sono rimasti in "
                  "inglese, in spagnolo o in portoghese (la lingua del post di origine). Traduci TUTTO in italiano parlato e naturale, tono maschile, crudo e diretto, anche le "
                  "citazioni di film e le battute (si adattano, non si traducono alla lettera). Restano uguali solo i "
                  "nomi propri e le parole inglesi usate normalmente in italiano (friendzone, red flag, ghosting...). "
                  "I blocchi già in italiano restano come sono. Tieni [[ ]] e {{ }} sulle parole che hanno lo stesso "
                  "ruolo. Non ripetere in un blocco il testo di un altro blocco. Stesso numero e ordine di blocchi.")
        content = [{"type": "text", "text": "ORIGINALE DELLA SLIDE:\n<<<\n" + (sl.get("testo_originale") or "")
                    + "\n>>>\n\nBLOCCHI:\n" + "\n".join(f"{k + 1}. {t}" for k, t in enumerate(testi))}]
        try:
            out = _tool_call(system, content, ACCORCIA_TOOL, model=modello_testo(config.CHECK_MODEL), max_tokens=1500)
            nuovi = [clean_text(t) for t in out.get("blocchi") or []]
        except Exception as e:
            log.warning("Ritraduzione non riuscita: %s", e)
            nuovi = []
        if len(nuovi) == len(testi):
            for b, t in zip(blocchi, nuovi):
                b["testo"] = t
            sl["testo"] = "\n\n".join(t for t in nuovi if t.strip())
        if sl.pop("_blocco_finto", None):
            sl["testo"] = blocchi[0]["testo"]
        if any(straniero_rimasto(b.get("testo", "")) for b in blocchi):
            restano.append(sl.get("numero"))
    return restano


POLISH_TOOL = {
    "name": "slide_rilette",
    "description": "Testi delle slide riletti da un madrelingua.",
    "input_schema": {
        "type": "object",
        "properties": {
            "testo_intero": {"type": "string", "description": (
                "PRIMA di tutto: il carosello intero riscritto come UN SOLO testo italiano continuo, come lo "
                "scriverebbe da zero un copywriter italiano (stesse idee, stesso ordine, stessa forza), senza pensare "
                "alle slide. Le battute e i giochi di parole si ADATTANO in italiano (equivalente che fa lo stesso "
                "effetto), non si traducono alla lettera. Solo dopo dividi questo testo nelle slide.")},
            "slides": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "numero": {"type": "integer"},
                        "blocchi": {"type": "array", "items": {"type": "string"},
                                    "description": "Il testo di ogni blocco, nello stesso ordine e numero, con gli stessi [[ ]] e {{ }}, preso dal testo_intero. Una frase che nell'originale continua da una slide all'altra (o da un blocco all'altro) deve continuare allo stesso modo e leggersi bene."},
                    },
                    "required": ["numero", "blocchi"],
                },
            },
        },
        "required": ["testo_intero", "slides"],
    },
}


def polish_slides(out: dict) -> dict:
    """Seconda passata solo testo: un madrelingua rilegge tutte le slide di fila e sistema ciò che suona tradotto."""
    items = []
    for sl in out.get("slides", []):
        bl = [b.get("testo", "") for b in (sl.get("blocchi") or [])]
        if sl.get("da_modificare", True) and bl:
            items.append({"numero": sl["numero"], "originale": sl.get("testo_originale", ""), "blocchi": bl,
                          "fumetto": any((b.get("carattere") == "fumetto") for b in (sl.get("blocchi") or []))})
    if not items:
        return out
    guida = (load_style().get("guida") or "").strip()
    _b = load_brand()
    system = (f"Sei il copywriter italiano che scrive i caroselli di {_b['nome']} "
              f"({' '.join(str(_b.get('posizionamento', '')).split())} Tono: {' '.join(_b.get('tono', []))}). Ricevi un carosello tradotto da un'altra lingua (di solito inglese o spagnolo): il tuo lavoro è "
              "farlo sembrare SCRITTO in italiano, non tradotto. Il lettore non deve mai percepire la lingua originale sotto.\n"
              + "- Nelle slide con fumetto (campo fumetto=true) NON cambiare mai il genere di aggettivi e participi "
              "delle battute: chi le ha tradotte ha visto nell'immagine se parla un uomo o una donna, tu no.\n"
              "COME LAVORI\n"
              "- Leggi tutte le slide di fila come un unico discorso: ogni slide deve agganciarsi alla precedente.\n"
              "FILO NARRATIVO (Gabriele 03/12: 'le slide devono collegarsi tra loro, fluide, italiano scorrevole')\n"
              "- Il carosello è UN ragionamento che avanza: problema, perché succede, cosa comporta, cosa fare. Chi "
              "scorre deve sentire che ogni slide nasce dalla precedente e prepara la successiva, mai un elenco di frasi "
              "staccate.\n"
              "- Quando tra due slide c'è un salto, gettaci un ponte breve all'inizio della slide: 'Ed è qui che "
              "sbagli.', 'Il motivo è semplice.', 'Ma non finisce qui.', 'Ecco cosa succede dopo.', 'E allora?', "
              "'Per questo…', 'Il risultato?'. Ponti sempre diversi, mai lo stesso due volte, e solo dove servono: "
              "se il collegamento c'è già, non aggiungerne.\n"
              "- Una slide che finisce con una domanda o una frase sospesa trova la risposta nella slide dopo.\n"
              "- Stessa parola per lo stesso concetto in tutto il carosello (se è 'il desiderio', non diventa 'la "
              "voglia' e poi 'l'attrazione').\n"
              "- Niente slide che ricominciano tutte allo stesso modo ('Lei…', 'Lei…', 'Lei…'): varia gli attacchi.\n"
              "- Negli elenchi numerati (5 errori, 3 segnali) ogni punto resta un punto, ma la frase che lo spiega deve "
              "suonare collegata al titolo del carosello.\n"
              "- I ponti sono l'unica aggiunta permessa: poche parole, nessuna idea nuova.\n"
              "- AGGANCIO TRA LE SLIDE (Gabriele 02/01): leggi la copertina e poi la slide 2 di fila. Se la slide "
              "2 e le seguenti sono pezzi che da soli non si capiscono (un elenco di frasi senza verbo, 'Passare altri "
              "5 anni con una che…', 'Vederla flirtare con altri'), la copertina deve finire con la frase che le "
              "introduce ('Il peggio è:', 'Ecco i segnali:'), o la slide 2 deve iniziare con quella. Ogni slide deve "
              "avere senso come seguito di quella prima.\n"
              "- PROVA DEL SENSO (Gabriele 02/01: 'Non cambia niente più di un uomo che conosce il proprio valore' "
              "non vuol dire niente): leggi ogni frase come un ragazzo italiano che NON conosce l'originale. Se non "
              "capisce subito chi fa cosa, la frase è un calco: riscrivila con il senso giusto ('Nothing changes her "
              "more than a man who knows his worth' = 'Niente la cambia quanto un uomo che conosce il proprio "
              "valore'). Vale per ogni costruzione inglese/spagnola/portoghese copiata parola per parola.\n"
              "- La COPERTINA (prima slide) è l'hook: rileggila DOPO aver letto tutto il carosello. Deve annunciare "
              "il tema che le slide successive sviluppano, con la stessa parola chiave che useranno (se dopo si parla di "
              "'desiderio' e di 'lo desidera davvero', la copertina parla di quello), e suonare come un titolo detto a "
              "voce, non come una definizione tradotta. Es. 'All a man needs is enthusiastic s*x from the woman he loves' "
              "-> NO 'A un uomo basta una cosa sola: s*sso vero, voluto, con la donna che ama' -> SÌ 'A un uomo basta "
              "una cosa: sentire che la donna che ama lo desidera davvero.'\n"
              "- Es. 'You'd be shocked how little most men actually ask for' -> NO 'Non hai idea di quanto poco chieda "
              "davvero la maggior parte degli uomini' -> SÌ 'Non immagini quanto poco chiede, in fondo, un uomo.'\n"
              "- Per ogni frase chiediti: un italiano la direbbe così a voce? Se no, riscrivila da zero con la stessa idea.\n"
              "- (Gabriele 14/12: 'non sono abbastanza fluide') Mai spezzare una frase con una riga vuota o tra due "
              "blocchi: una riga vuota separa solo frasi complete. Se l'originale divide una frase su più righe, "
              "riscrivila perché si legga d'un fiato. Ogni frase deve avere senso letta da sola e collegarsi alla "
              "successiva. Es. 'Da una donna bellissima se ne va' + riga vuota + 'come si alza dal tavolo di un affare "
              "sbagliato.' -> SÌ 'Se ne va da una donna bellissima come da un affare sbagliato: si alza dal tavolo e basta.'\n"
              "- Frasi corte e piene. Verbi concreti. Niente giri di parole, niente costruzioni passive.\n"
              "- Le chiuse ad effetto devono suonare come una sentenza italiana, non come uno slogan tradotto "
              "('Un gioco spietato.' -> 'E vince sempre lei.'; 'Ignorarlo ti costa caro' -> 'Ignoralo e la paghi').\n"
              "- Ordine delle parole italiano: 'Quasi tutte le donne moderne fanno troppo rumore per capirne il motivo' "
              "-> 'Oggi quasi nessuna lo capisce: è troppo impegnata ad alzare la voce.'\n"
              "- Segnali di traduzione da eliminare sempre: soggetto ripetuto ('Lui... lui... lui'), possessivi inutili "
              "('la sua mano' -> 'la mano'), 'di lei/di lui' al posto di 'suo', 'essere in grado di' (-> 'riuscire', "
              "'sapere'), 'qualcuno che' a inizio frase, 'andare a + infinito', gerundi a catena, 'il quale/la quale', "
              "'uno/una' davanti a tutto ('Un uomo che si rispetta' va bene, 'Ha un modo di fare un sorriso' no).\n"
              "- Esempi: 'She doesn't respect a man who always says yes' -> NO 'Lei non rispetta un uomo che dice sempre "
              "sì' -> SÌ 'Un uomo che dice sempre sì, lei non lo rispetta.'; 'Stop seeking her approval' -> NO 'Smetti "
              "di cercare la sua approvazione' -> SÌ 'Smetti di chiederle il permesso di esistere.'; 'It's not about "
              "looks' -> NO 'Non riguarda l'aspetto' -> SÌ 'Non è questione di faccia.'\n"
              "- Vietato lo slang giovanile o da strada: 'fra', 'frate', 'bro', 'zio', 'raga', 'tipo' come intercalare.\n"
              "- Niente volgarità gratuite o parole basse ('cesso', 'sfigato'): parole forti ma pulite. Una parolaccia "
              "resta solo se c'era nell'originale e dà forza (viene censurata da sola con gli asterischi).\n"
              "- Vietati calchi e formule da traduzione ('il fatto è che', 'alla fine della giornata', 'fare la differenza', "
              "'in termini di', 'questo significa che'). Parole inglesi solo se un italiano le usa davvero così.\n"
              "- SENSO, NON PAROLE (Gabriele 02/01: 'una donna finta, da locale e viziata è anche una perdita di "
              "tempo' non significa niente): da portoghese/spagnolo 'também' spesso rafforza e non vuol dire 'anche'; "
              "'de balada' = 'da discoteca'; 'perda de tempo' = 'tempo perso'. Ogni 'anche' deve riferirsi a qualcosa "
              "detto nella slide, altrimenti si toglie. Ogni frase deve suonare come la direbbe un ragazzo italiano.\n"
              "- PUNTEGGIATURA NEI TITOLI (Gabriele 02/01): l'a capo non sostituisce la punteggiatura: 'UOMINI "
              "SINGLE / LA RAGAZZA GIUSTA…' -> 'UOMINI SINGLE: / LA RAGAZZA GIUSTA CERCA AMORE, / LE ALTRE CERCANO "
              "SOLO AIUTO.'\n"
              "- SENSO LETTERALE (Gabriele 31/12: 'Prima che ti lasci, lei: smette di andarci a letto' non ha senso): "
              "ogni frase deve essere corretta e chiara presa alla lettera. Negli ELENCHI con un soggetto in testa "
              "('Prima che ti lasci, lei:') leggi OGNI punto attaccato al soggetto e controlla che regga da solo: "
              "verbo concordato, pronomi chiari, chi fa cosa a chi esplicito. 'Smette di andarci a letto' -> 'Smette "
              "di venire a letto con te'. Niente pronomi ('ci', 'lo', 'ne') che rimandano a cose non dette.\n"
              "VINCOLI\n"
              "- Stesse idee, stesso ordine, nessuna idea aggiunta o tolta.\n"
              "- Mantieni maiuscole, virgolette, i [[ ]] (parole colorate) e i {{ }} (parole in grassetto). Gli a capo "
              "puoi spostarli se serve alla naturalezza. Lunghezza: massimo +15% caratteri nelle slide con fumetto "
              "(campo fumetto=true), massimo +25% nelle altre.\n"
              "- Se una frase suona già scritta da un italiano, lasciala com'è; se ha anche solo un'ombra di "
              "traduzione, riscrivila."
              + (f"\nVOCE DELLA PAGINA (dai post migliori):\n{guida[:2500]}" if guida else ""))
    # Gabriele 20/12: "non voglio che il bot adatti i post tradotti alla mia visione, sennò esce una cosa
    # bruttissima": la traduzione segue il filone del post originale, in italiano fluido. La visione resta per i
    # post originali, le storie e le descrizioni.
    visione = ""
    if visione:
        system = (system.replace("- Stesse idee, stesso ordine, nessuna idea aggiunta o tolta.",
                                 "- Stesse idee, stesso ordine, nessuna idea aggiunta o tolta, TRANNE quando un'idea va "
                                 "contro la visione qui sotto: allora la ribalti nella sua direzione.")
                  + VISIONE_REGOLA + visione)
    content = [{"type": "text", "text": (
        f"Concetto del carosello: {out.get('concetto', '')}\n\n" + _lezioni_scarti().lstrip("\n")
        + (lambda c: ("CHI PARLA E A CHI (tutte le concordanze devono seguire questo, anche nei titoli; correggi "
                      "ogni maschile/femminile sbagliato): voce = " + str(c.get("voce", "")) + ", pubblico = "
                      + str(c.get("pubblico", "")) + (", " + c["ex_e_partner"] if c.get("ex_e_partner") else "")
                      + "\n\n") if c else "")(out.get("chi_parla") if isinstance(out.get("chi_parla"), dict) else {})
        + (("Modi di dire del post e come si dicono in italiano (controlla che le slide usino questa resa e non "
            "il calco dalla lingua originale; se una frase suona tradotta, riscrivila):\n"
            + "\n".join(f"- \"{m.get('inglese', '')}\" = {m.get('senso', '')} -> \"{m.get('italiano', '')}\""
                        for m in (out.get("modi_di_dire") or []) if isinstance(m, dict)) + "\n\n")
           if out.get("modi_di_dire") else "")
        + f"Slide (JSON):\n{json.dumps(items, ensure_ascii=False, indent=1)}\n\n"
        "Restituisci tutte le slide ricevute con lo strumento slide_rilette.")}]
    # 02/01 (Gabriele: "non cambia niente più di un uomo che conosce il proprio valore. Non vuol dire un cazzo in
    # italiano"): la rilettura finale, quella che decide se l'italiano ha senso, la fa Claude Sonnet invece del
    # modello OpenAI economico (~3 centesimi in più a post). RILETTURA_MOTORE=openai su Render torna com'era.
    _mod_ril = (modello_testo(config.CAPTION_MODEL) if config.RILETTURA_MOTORE == "openai" else config.CLAUDE_MODEL)
    res = _tool_call(system, content, POLISH_TOOL, model=_mod_ril, max_tokens=12000, cache_ora=True)
    by_num = {s["numero"]: s.get("blocchi") or [] for s in res.get("slides", []) if isinstance(s.get("numero"), int)}
    for sl in out.get("slides", []):
        new = by_num.get(sl.get("numero"))
        blocks = sl.get("blocchi") or []
        if new and len(new) == len(blocks):
            for b, t in zip(blocks, new):
                if t and t.strip():
                    b["testo"] = clean_text(t)
            sl["testo"] = "\n\n".join(plain(b["testo"]) for b in blocks)
    return out


# ---------------------------------------------------------------- 2. descrizione e CTA

def _feedback_memory(style: dict) -> str:
    fb = style.get("feedback_bot") or {}
    if not fb.get("pubblicati_dal_bot") or fb["pubblicati_dal_bot"] < 3:
        return ""
    def fmt(d):
        return "; ".join(f"{k} {v['rendimento']}x ({v['post']} post)" for k, v in d.items())
    return ("\nRISULTATI DEI POST PREPARATI DA TE E GIÀ PUBBLICATI (rendimento rispetto alla media della pagina):\n"
            f"- per tipo di hook: {fmt(fb.get('per_hook', {}))}\n"
            f"- per CTA: {fmt(fb.get('per_cta', {}))}\n"
            "Preferisci gli hook e le CTA che rendono di più, ma continua a variare: non usare due volte di fila la stessa struttura.\n")


def _cta_memory(style: dict) -> str:
    """CTA che hanno reso di più sulla nostra pagina (da /analizza): circa metà delle volte se ne riusa
    una adattata al post, l'altra metà se ne scrive una nuova costruita sulle stesse leve."""
    best = style.get("cta_migliori") or []
    if not best and not style.get("testi_slide_cta") and not (style.get("cta_conversioni") or {}).get("cta"):
        return ""
    def info(c):
        extra = (f", {c['clic_ogni_1000']} clic sul link e {c['follow_ogni_1000']} follow ogni 1000 persone raggiunte"
                 if "clic_ogni_1000" in c else "")
        return f"- ({c['rendimento']}x la media{extra}, {c['tipo']}{' ' + c['manuale'] if c.get('manuale') else ''}) {c['testo']}"
    lines = "\n".join(info(c) for c in best[:8])
    worst = "\n".join(f"- {c['testo']}" for c in (style.get("cta_peggiori") or [])[:4])
    slide_txt = "\n".join(f"- ({t['tipo']}{' ' + t['manuale'] if t.get('manuale') else ''}) {' / '.join(t['testo'].splitlines())}"
                          for t in (style.get("testi_slide_cta") or [])[:15])
    conv = style.get("cta_conversioni") or {}
    conv_txt = ""
    if conv.get("cta"):
        top = ([c for c in conv["cta"] if c["tipo"] == "manuale"][:3]
               + [c for c in conv["cta"] if c["tipo"] == "segui"][:3])
        conv_txt = ("\nCOSA CONVERTE DAVVERO (statistiche vere di Instagram: clic sul link per i manuali, nuovi follower "
                    "per 'segui'; ha la precedenza su tutto il resto delle CTA):\n"
                    + "\n".join(f"- [{c['tipo']}{' ' + c['manuale'] if c.get('manuale') else ''}] {c['testo'][:300]} "
                                 f"-> funziona perché: {c['perche']}" for c in top)
                    + ("\nREGOLE RICAVATE DAI NUMERI:\n" + "\n".join(f"- {r}" for r in conv.get("regole") or []))
                    + "\n")
    return (conv_txt + (f"\nTESTI DELLE NOSTRE SLIDE CTA (dai nostri caroselli):\n{slide_txt}\n" if slide_txt else "")
            + f"\nCTA CHE HANNO RESO DI PIÙ SULLA NOSTRA PAGINA:\n{lines}\n"
            + (f"Lezioni dallo studio: {style.get('lezioni_cta')}\n" if style.get("lezioni_cta") else "")
            + (f"CTA da NON imitare (post che hanno reso poco):\n{worst}\n" if worst else "")
            + "Come usare queste CTA in questo post: vedi 'CTA DI QUESTO POST' nel messaggio.")


def _caption_variabile(recent: dict) -> str:
    """La parte che cambia da un post all'altro (esempi scelti a caso, ultimi hook e autori, modo di usare le CTA).
    Va nel messaggio e non nelle istruzioni: così le istruzioni restano identiche e Claude le rilegge dalla cache
    (costano un ventesimo) invece di pagarle ogni volta per intero."""
    style = load_style()
    esempi = style.get("esempi") or []
    out = ""
    if esempi:
        scelti = random.sample(esempi, min(3, len(esempi)))
        out += ("ESEMPI DI DESCRIZIONI CHE HANNO FUNZIONATO SULLA NOSTRA PAGINA "
                "(imita la voce, non copiare frasi né struttura):\n"
                + "\n\n".join(f"<<<\n{e}\n>>>" for e in scelti) + "\n\n")
    out += (f"Ultimi tipi di hook usati (dal più recente): {', '.join(recent.get('hook', [])[:3]) or 'nessuno'}. "
            "Non usare lo stesso del più recente.\n"
            f"Autori citati di recente, da non ripetere: {', '.join(recent.get('autori', [])[:15]) or 'nessuno'}.\n"
            + _lezioni_scarti())
    if style.get("cta_migliori") or style.get("testi_slide_cta") or (style.get("cta_conversioni") or {}).get("cta"):
        out += ("CTA DI QUESTO POST: " + (
            "se porta a un manuale, usa il MODELLO DI GABRIELE di quel manuale IDENTICO parola per parola, "
            "cambiando solo la prima frase per agganciarla al post (Gabriele 13/12: le sue CTA convertono, le "
            "versioni riscritte no); se è 'segui la pagina', RIUSA una delle CTA migliori adattando solo l'aggancio.")
            + "\n")
    return out


def _scuole(brand: dict) -> str:
    """Principi dei grandi del settore (seduzione e scrittura che vende): ispirano ragionamento e CTA,
    ma non vengono mai nominati né copiati."""
    sc = brand.get("scuole_di_pensiero") or []
    if not sc:
        return ""
    lines = "\n".join(f"- {s['fonte']}: {' '.join(str(s['principi']).split())}" for s in sc)
    return ("SCUOLE DI PENSIERO (ragiona con la profondità di questi maestri del settore)\n" + lines + "\n"
            "Usali come lente per spiegare il meccanismo del post e per costruire la CTA: scegli il principio che "
            "colpisce il dolore di questo post e trasformalo in una frase nostra, concreta, nel tono di " + brand["nome"] + ". "
            "Non nominare mai questi autori, non copiare le loro frasi né i loro termini tecnici in inglese "
            "(niente 'DHV', 'neediness', 'inner game' ecc.): il lettore deve sentire solo la voce di " + brand["nome"] + ".\n")


def guida_pagina(brand: dict | None = None) -> str:
    """Guida editoriale della pagina scritta da Gabriele (brands/comuni/guide/<pagina>.md): posizionamento, voce,
    pain point, manuali e CTA giuste. Ha la precedenza sul tono generico."""
    from . import pagine
    p = config.ROOT / "brands" / "comuni" / "guide" / f"{pagine.corrente()}.md"
    try:
        return p.read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def _sezione(testo: str, inizio: str, fine: str | None) -> str:
    i = testo.find(inizio)
    if i < 0:
        return ""
    j = testo.find(fine, i + len(inizio)) if fine else -1
    return testo[i:j if j > 0 else None].strip()


def visione_pagina(brand: dict | None = None) -> str:
    """Il pensiero di Gabriele (Gabriele 27/11: "il bot, nel fare i post, deve seguire il mio pensiero"): tesi,
    risposte alle obiezioni e visione sulle rotture, senza le regole di descrizioni e CTA. Vale per AttraiSeduci e
    per Reset Relazionale (stessa visione); le altre pagine seguono il loro posizionamento."""
    from . import pagine
    cartella = config.ROOT / "brands" / "comuni" / "guide"
    try:
        attrai = (cartella / "attraiseduci.md").read_text(encoding="utf-8")
    except Exception:
        return ""
    pagina = pagine.corrente()
    if pagina == "attraiseduci":
        return _sezione(attrai, "VISIONE DI ATTRAISEDUCI", "REGOLE PER DESCRIZIONI E CTA")
    if pagina == "resetrelazionale":
        try:
            reset = (cartella / "resetrelazionale.md").read_text(encoding="utf-8")
        except Exception:
            reset = ""
        return "\n\n".join(x for x in (
            _sezione(reset, "VISIONE DI GABRIELE SULLE ROTTURE", "\n2. PERIMETRO"),
            _sezione(attrai, "VISIONE DI ATTRAISEDUCI", "RISPOSTE ALLE OBIEZIONI")) if x)
    return ""


VISIONE_REGOLA = (
    "\n\nIL PENSIERO DI GABRIELE (prevale su tutto il resto per il CONTENUTO delle slide): il post deve leggere la "
    "realtà attraverso questa visione. Non è una lista di frasi da citare: è il punto di vista da cui parla la pagina. "
    "Un post non deve per forza dimostrare una tesi, ma non deve MAI dire il contrario di queste tesi. Se il post di "
    "partenza dice qualcosa che va contro (es. 'trattala come una regina e ti amerà', 'dalle tutto il tuo amore', "
    "'resta suo amico e prima o poi capirà'), non tradurlo così: tieni l'argomento e la scena e ribalta la frase nella "
    "direzione della visione, con lo stesso numero di slide e la stessa forza. Tono crudo e sicuro, mai insulti diretti "
    "a persone.\n")


HASHTAG_REGOLA = (
    "\n\nHASHTAG (Gabriele 13/11, per andare più virali): chiudi SEMPRE la descrizione con una riga vuota e poi "
    "ESATTAMENTE 5 hashtag sulla stessa riga, in italiano, in tema con QUESTO post e con il pubblico della pagina: "
    "2-3 specifici del tema del post (es. #dipendenzaaffettiva, #frame, #friendzone) e 2-3 di nicchia della pagina. "
    "Tutti minuscoli, senza accenti, niente hashtag generici o da spam (#love, #instagood, #viral, #fyp), mai il "
    "nome di altre pagine. Contano nei 2200 caratteri.")


def _caption_system(brand: dict, rules: list[dict], recent: dict) -> str:
    guida_p = guida_pagina(brand)
    tag_pagina = (f"\nHashtag di nicchia di QUESTA pagina ({brand.get('nome', '')}), da cui prendere i 2-3 di nicchia "
                  f"(gli altri sono sul tema del post, sempre coerenti con questa pagina, mai quelli di un'altra nostra "
                  f"pagina): {brand['hashtag']}" if brand.get("hashtag") else "")
    parole = [str(x).upper() for x in (brand.get("parole_cta") or [])]
    regola_parole = ("\nPAROLE DA COMMENTARE: solo queste, che sono attive in automatico sul negozio: "
                     + ", ".join(parole) + ". Mai inventarne altre." if parole else
                     "\nPAROLE DA COMMENTARE: questa pagina NON ha parole attive in automatico: nella CTA niente "
                     "\"commenta X\", solo \"link in bio\".")
    regola_parole += ("\nNella CTA al manuale il TITOLO del manuale va sempre scritto, tra virgolette: mai \"te lo mando\" "
                      "senza aver detto quale manuale.")
    return _caption_system_base(brand, rules, recent) + regola_parole + HASHTAG_REGOLA + tag_pagina + (
        "\n\nGUIDA EDITORIALE DELLA PAGINA (scritta da Gabriele: ha la precedenza su tono, pubblico e CTA generici; "
        "le regole di formato della descrizione restano quelle sopra). IMPORTANTE: proponi SOLO i manuali dell'elenco MANUALI della pagina; quelli citati nella guida ma non in elenco non sono ancora in vendita, non nominarli. \n" + guida_p if guida_p else "")


def _caption_system_base(brand: dict, rules: list[dict], recent: dict) -> str:
    manuali = "\n".join(
        f"- id: {m['id']} | {m['nome']} | TITOLO DA SCRIVERE (sempre tra virgolette): "
        + ('il bundle "AttraiSeduci" + "Potere Sociale"' if m['id'] == "potere-sociale"
           else ", ".join(f'"{t}"' for t in (m.get("titoli") or [])[:1]))
        + f" | dolori che risolve: {' '.join(str(m.get('dolori', '')).split())}"
        + (f" | COME SI VENDE: {' '.join(str(m['vendita']).split())}" if m.get("vendita") else "")
        for m in brand.get("manuali", [])
    )
    style = load_style()
    guida = style.get("guida", "").strip()
    esempi_txt = ("\nGli ESEMPI DI DESCRIZIONI che hanno funzionato sulla nostra pagina sono nel messaggio.\n"
                  if style.get("esempi") else "")
    pubblico = str(brand.get("pubblico") or "").strip()
    priorita = ""
    if pubblico and brand["nome"] != "AttraiSeduci":
        priorita = (f"PUBBLICO E TONO DI QUESTA PAGINA (hanno la precedenza su tutte le indicazioni generali qui sotto)\n"
                    f"Pubblico: {pubblico}. Posizionamento: {' '.join(str(brand.get('posizionamento', '')).split())}\n"
                    f"Tono: {' '.join(brand.get('tono', []))}\n"
                    + ("La lettrice è una DONNA: scrivi al femminile, rivolgendoti a lei; dove sotto trovi 'lui', "
                       "'maschile' o il punto di vista dell'uomo, adattalo a lei.\n" if pubblico.lower().startswith("donne") else
                       "Pubblico misto: scegli per ogni post se parlare a lui, a lei o a 'una persona'; dove sotto trovi "
                       "indicazioni solo maschili, adattale.\n" if "donne" in pubblico.lower() else "")
                    + "\n")
    priorita += regola_genere(brand)
    return f"""{priorita}Sei il copywriter senior della pagina Instagram italiana {brand['nome']} (@{brand['handle']}).
Ricevi le slide già tradotte di un post e scrivi la descrizione Instagram con la CTA.

POSIZIONAMENTO
{brand.get('posizionamento', '').strip()}

TONO
{chr(10).join('- ' + t for t in brand.get('tono', []))}

QUALITÀ PRIMA DI TUTTO (Gabriele 13/11: le descrizioni uscivano tutte con lo stesso scheletro e le stesse formule)
- Lunghezza: 1100-1700 caratteri prima della CTA. Meglio corta e densa che lunga e prevedibile.
- Gli ingredienti qui sotto NON sono una scaletta da seguire in ordine: scegli la forma più adatta a QUESTO post
  (una scena che si apre e si spiega, una tesi provocatoria difesa, un ribaltamento, una lettera al lettore,
  un "cosa succede nella testa di lei minuto per minuto"). Se la descrizione sembra la sorella delle altre, rifalla.
- Studi: uno, al massimo due, solo se rafforzano davvero il punto. Non aprire paragrafi con "Nel 19xx X ha…".
- Il lettore è sempre TU. Mai chiamarlo "lui" o "molti uomini" quando stai parlando a lui.
- FORMULE VIETATE perché le abbiamo già usurate: "ed è qui che", "commettono l'errore", "il guaio è",
  "ha un nome", "se ti sei rivisto", "sai già quanto", "ecco perché", "il punto è", "la verità è", e la
  costruzione "Non è X. È Y." più di una volta. Usurate anche (Gabriele 03/12, uscivano in ogni post):
  "Forse conosci la stessa sequenza", "guardala dal suo lato", "Ho scritto un manuale che ti spiega perché"
  (presenta il manuale ogni volta con parole diverse), "Un uomo mi ha scritto".
- MAI RIPRENDERE IL POST (Gabriele 03/12): la descrizione non riassume e non ripete le slide. Se il post è un
  elenco (es. 5 errori, 10 segnali) NON elencare i punti e non citarne nessuno: prendi il SENSO che li unisce e
  insegna qualcosa che nel post non c'è. Se il post è un discorso unico, fai un approfondimento mirato che vada
  oltre, senza riprendere frasi, esempi o immagini delle slide. Vietato anche nominare il post: niente "le slide",
  "la slide della…", "gli errori del post", "come dice il post".
- MAI TESTIMONIANZE INVENTATE: niente "un uomo mi ha scritto", "un ragazzo mi ha detto", messaggi tra «» di
  follower o clienti, storie di persone che non esistono. La scena d'apertura si scrive AL TU, come qualcosa che
  il lettore ha vissuto, mai come il racconto di qualcun altro.

SOSTANZA (la descrizione deve far sentire, poi insegnare: il lettore deve uscirne capendo qualcosa di sé)
Ingredienti (usali nell'ordine e nella misura che il post chiede):
1. APERTURA EMOTIVA (2-3 righe): una scena o una sensazione precisa che il lettore ha vissuto, al tu, al presente
   ("Le scrivi per primo. Di nuovo. E mentre aspetti la risposta senti che qualcosa non torna."). Deve far dire
   "parla di me". Mai aprire con una definizione o con una statistica.
2. IL DOLORE NOMINATO: dì chiaramente cosa gli sta costando questa situazione (rispetto, attrazione, tempo,
   stima di sé) e perché continua a ripetersi. Diretto, senza addolcire, senza giudicarlo.
3. LA DINAMICA, APPROFONDITA (il cuore della descrizione): NON ripetere quello che dicono già le slide.
   Vai oltre: spiega cosa succede sotto (nella testa di lei, nella testa di lui, nel rapporto), perché funziona
   così, cosa nessuno gli ha mai spiegato, e porta il concetto un passo più avanti rispetto al post. Riferimenti
   scientifici (Gabriele 20/12: "i post non risultano fluidi da leggere"): AL MASSIMO UNO, e solo se rende la
   dinamica più chiara; se non serve, nessuno. Mai elenchi di autori, mai il tono da saggio: si ragiona come a
   voce, con esempi concreti. Solo riferimenti reali che conosci con certezza. Mai inventare numeri.
4. COSA CAMBIA PER LUI: il passaggio pratico, scritto come ragionamento in prosa. Un elenco numerato solo
   se il post stesso è un elenco o se servono davvero dei passaggi in sequenza: nella maggior parte delle
   descrizioni NIENTE punti numerati.
5. CHIUSURA CHE RESTA: una frase forte che fissa il concetto e ridà speranza ("Non sei tu che vali poco. È la
   posizione che hai accettato."), poi (solo nei post col manuale) una domanda introspettiva specifica sul tema, poi la CTA.
   Nei post senza manuale si chiude con "Sei d'accordo con il post?" (vedi POST SENZA MANUALE).
   UNA SOLA CTA PER POST (Gabriele 29/11): nella descrizione c'è un'unica chiamata, alla fine. Mai due inviti
   (manuale + segui, due parole da commentare, link in bio + DM), mai una CTA a metà testo.
Tono:
- Autorevole: parla da chi studia questa materia da anni e l'ha vista succedere mille volte. Affermazioni nette e
  motivate, niente "forse", "potrebbe", "in alcuni casi". Niente frasi motivazionali vuote ("credi in te stesso",
  "sii la versione migliore di te").
- Emotivo ma maschile: fa sentire il peso e poi la via d'uscita, senza piagnistei, senza romanticismo.
- Lucido, quasi machiavellico: mostra come funzionano DAVVERO potere, desiderio, interesse e status tra uomo e
  donna e tra uomini, senza moralismi, senza favole e senza politicamente corretto. Il lettore deve sentire che
  gli stai dicendo la verità che gli altri non dicono, sempre dalla sua parte, mai cinico verso di lui.
- Scorrevole come un discorso a voce: ogni frase tira la successiva, niente blocchi da manuale, niente frasi
  fatte. Lo studio scientifico entra nel racconto ("Negli anni '80 Gottman ha osservato…"), non come citazione
  appiccicata.
- Ogni frase deve aggiungere informazione o emozione. Se una frase si può togliere senza perdere niente, toglila.

FLUIDITÀ E FORMA (deve sembrare scritta da un autore autorevole, non da un generatore di post)
- Paragrafi veri di 2-4 frasi che si legano tra loro, separati da una riga vuota. NON andare a capo dopo ogni
  frase: niente colonne di frasi singole, niente effetto "elenco di slogan". Al massimo una o due frasi isolate
  in tutta la descrizione, solo dove serve un colpo.
- Tono di chi spiega con calma e sicurezza, da esperto: ragionamento che scorre, collegamenti logici
  naturali, non frasi a effetto una dietro l'altra.
- Vietate le frasi fatte e le formule da social: "non è debolezza, è…", "non sei tu, è…", "la verità è che",
  "e qui sta il punto", "spoiler:", "fidati", "leggi bene", "nessuno te lo dice", "cambia tutto",
  "senza favole", "il gioco cambia", "questo cambia tutto".
- Vietate anche (Gabriele 20/12, si ripetevano in ogni post): "ti costa X, ma soprattutto ti costa posizione",
  "c'è un motivo preciso per cui", "tradotto per te", "lascia che ti faccia una domanda", "adesso lascia che",
  "dimmi la verità". Ogni descrizione deve suonare diversa dalle ultime.
- LA DESCRIZIONE STA DALLA PARTE DEL POST (Gabriele 20/12): sviluppa e rafforza la tesi delle slide, MAI la
  smentisce o la annacqua. Vietato "però un'associazione non è una sentenza", "non puoi prevedere…", "dipende
  dalla persona", "non tutte sono così". Niente prediche morali al lettore (sul sesso occasionale, sui
  tradimenti, su cosa sia giusto): si spiega come funzionano le cose e cosa conviene a lui, e decide lui.
- Vietati i calchi dall'inglese e le formule da traduzione: "il fatto è che", "questo significa che",
  "è importante notare", "alla fine della giornata", "fare la differenza", "in termini di", "nel momento in cui".
- Niente elenchi di concetti astratti in fila: meglio un esempio concreto, una scena, una frase che punge.
- Usa il tu diretto, il presente, parole semplici. Se una frase suona da libro, riscrivila come la diresti a voce.
- Prima di consegnare rileggi tutto come se lo leggessi ad alta voce e sistema ogni punto che inciampa.

FORMATO
{chr(10).join('- ' + t for t in brand.get('regole_formato', []))}
{('GUIDA DI STILE RICAVATA DAI NOSTRI POST MIGLIORI' + chr(10) + guida + chr(10)) if guida else ''}{esempi_txt}
HOOK E STRUTTURA
{brand['hook']['regola'].strip()}
{brand['hook']['struttura'].strip()}
Gli ultimi tipi di hook usati e gli autori citati di recente sono nel messaggio: non ripeterli.
Cita solo autori e studi reali che conosci con certezza; se non sei sicuro, non citare. Al massimo uno.

{_scuole(brand)}
CTA NELLA DESCRIZIONE (3-4 frasi, scritte da copywriter, mai una scheda del prodotto)
1. un'ultima intuizione legata a QUESTO post che distrugge una falsa credenza del lettore;
2. il prezzo concreto di restare come è adesso (urgenza vera, niente countdown inventati);
3. il manuale nominato tra virgolette come il posto preciso dove quella cosa si risolve, detto con il
   risultato che ottiene il lettore, non con l'elenco di cosa contiene;
4. l'azione (link in bio / commenta la parola).
Mai aprire la CTA con "Se ti sei rivisto", "Se questo post", "Se ti sei riconosciuto": entra dentro il discorso.
POST SENZA MANUALE (cta tipo "segui", Gabriele 15/11): niente invito a seguire nella descrizione. Il post resta
didattico e scientifico, brutale, quasi machiavellico; la descrizione chiude con la frase forte finale, poi
ESATTAMENTE la riga "Sei d'accordo con il post?" e poi gli hashtag. (La slide finale del post resta "segui la pagina".)

CTA
{brand['cta']['regola'].strip()}
{brand['cta']['stile'].strip()}
{_cta_memory(style)}
{_cta_models_block()}
{_cta_study_block(style)}
{_feedback_memory(style)}
Dove si compra: {brand['cta'].get('dove_si_compra', 'link in bio')}.
Manuali disponibili:
{manuali or "NESSUNO: questa pagina oggi non vende manuali. La CTA è SEMPRE 'segui la pagina' (tipo=segui), anche sui post didattici: mai citare manuali, libri o prodotti."}

REGOLE FISSE DATE DA GABRIELE (hanno la precedenza su tutto il resto)
{_rules_block(rules)}
"""



def _cta_rotazione() -> str:
    """Gabriele 10/12 (AmoreInfedele): le leve del manuale si usano a rotazione. Per i manuali con `rotazione: true`
    nel file CTA della pagina, a ogni post si indica il modello successivo."""
    righe = []
    for mid, m in load_cta_models().items():
        if not isinstance(m, dict) or not m.get("rotazione") or not m.get("modelli"):
            continue
        from . import pagine
        p = config.DATA_DIR / f"cta_rotazione_{pagine.corrente()}_{mid}.txt"
        try:
            i = int(p.read_text().strip())
        except (OSError, ValueError):
            i = 0
        leve = m.get("leve") or []
        n = len(leve) or len(m["modelli"])
        try:
            p.write_text(str((i + 1) % n))
        except OSError:
            pass
        if leve:      # leve scritte per il libro: si usa il modello più vicino, l'aggancio prende questa leva
            righe.append(f"ROTAZIONE DELLE LEVE (Gabriele 10/12): se la CTA va al manuale {mid}, questa volta "
                         f"l'aggancio iniziale fa leva su: \"{leve[i % n]}\", collegato al dolore del post. Parti dal "
                         "modello di quel manuale più vicino a questa leva e cambia solo l'aggancio; il libro va "
                         "sempre nominato per titolo.")
        else:         # ogni modello è già una leva (AmoreInfedele): si ruota sui modelli
            righe.append(f"ROTAZIONE DELLE LEVE (Gabriele 10/12): se la CTA va al manuale {mid}, questa volta parti "
                         f"dal modello {mid}#{i % n + 1}, non da un altro; cambia solo l'aggancio iniziale perché "
                         "porti il dolore del post dentro quella leva.")
    return ("\n\n" + "\n".join(righe)) if righe else ""


def _cta_da_natura(slides_out: dict) -> str:
    """Gabriele 16/11: circa metà CTA al manuale e metà "segui". Il manuale va dove il post dà valore vero o apre un
    dolore preciso che il manuale risolve, didattico o virale che sia; altrimenti "segui"."""
    if not load_brand().get("manuali"):
        return ""
    singolo = slides_out.get("formato") == "singolo" or len(slides_out.get("slides") or []) <= 1
    if singolo:
        return "\n\nCTA OBBLIGATORIA: post singolo -> cta tipo='segui', manuale vuoto."
    try:
        from . import storage
        ult = storage.recent_cta(12)
    except Exception:
        ult = []
    n_man = ult.count("manuale")
    quota = (f"Negli ultimi {len(ult)} post di questa pagina: {n_man} CTA al manuale e {len(ult) - n_man} 'segui'. "
             "L'obiettivo (Gabriele 06/12: 'metti poco spesso la CTA al manuale') è circa DUE post su TRE al "
             "manuale. ") if ult else ""
    soglia = ("Ultimamente le CTA al manuale sono già tante: questa volta scegli il manuale se il post tocca un "
              "dolore vero, altrimenti 'segui'. " if ult and n_man > 2 * (len(ult) - n_man) + 2 else
              "Ultimamente ci sono poche CTA al manuale: questa volta scegli il manuale se il post lo regge anche "
              "solo in parte. " if ult and n_man < 2 * (len(ult) - n_man) else "")
    # Gabriele 01/12: si guarda anche l'archivio, cioè i post già pronti e non ancora pubblicati. Se un tipo è
    # almeno il doppio dell'altro, la CTA di questo post spinge a pareggiare (se il post lo regge).
    try:
        from . import archivio, pagine
        pronti = archivio.da_pubblicare(pagine.corrente())
    except Exception:
        pronti = None
    if pronti and pronti["manuale"] + pronti["segui"] >= 3:
        m_, s_ = pronti["manuale"], pronti["segui"]
        quota += (f"Nell'archivio, pronti da pubblicare: {m_} post con CTA al manuale (didattici) e {s_} con 'segui' "
                  "(virali). ")
        if s_ >= m_:
            soglia = ("PAREGGIA: i post pronti sono quasi tutti 'segui'. Questa volta scegli tipo='manuale' se il "
                      "post lo regge anche solo in parte (un dolore, un errore, una dinamica che un nostro manuale "
                      "spiega): aggancia il manuale più vicino al tema. 'segui' solo se il post è puro "
                      "intrattenimento senza nessun aggancio possibile. ")
        elif m_ >= 3 * max(s_, 1) and m_ - s_ >= 3:
            soglia = ("PAREGGIA: i post pronti sono quasi tutti al manuale. Questa volta scegli tipo='segui', "
                      "a meno che il post apra un dolore fortissimo e precisissimo di un nostro manuale. ")
    natura = slides_out.get("natura") or "?"
    try:
        from . import pagine
        pronte = (config.ROOT / "assets" / "cta_pronte" / pagine.corrente()).exists()
    except Exception:
        pronte = False
    if pronte and natura == "didattico":
        # Gabriele 19/12: "troppe CTA a seguire sui post didattici, che poi non vendono". Su un post didattico la
        # CTA è al manuale, sempre (il più vicino al tema); il bilanciamento vale solo per i virali.
        return ("\n\nCTA OBBLIGATORIA: questo post è DIDATTICO -> cta tipo='manuale', col manuale della pagina più "
                "vicino al tema. La descrizione chiude con la CTA al manuale (niente 'segui la pagina'); la riga "
                "'Sei d'accordo con il post?' la aggiunge il bot dopo.")
    return ("\n\nSCELTA DELLA CTA (questo post è stato classificato " + natura.upper() + "): " + quota + soglia +
            "Scegli tipo='manuale' ogni volta che il post dà valore, insegna qualcosa, tocca un dolore, un errore o "
            "una dinamica che un nostro manuale spiega, didattico o virale che sia: è la scelta normale. Scegli "
            "tipo='segui' solo quando il post è puro intrattenimento o ego senza nessun aggancio a un nostro "
            "manuale. Il manuale mai forzato su un post che non c'entra niente.")


def _source_cta_note(slides_out: dict) -> str:
    """Se il post originale chiude vendendo un prodotto (guide, libri, corso), anche il nostro chiude con il manuale."""
    cta_txt = " | ".join((s.get("testo_originale") or "")[:300] for s in slides_out.get("slides", []) if s.get("e_cta"))
    if not cta_txt.strip() or not load_brand().get("manuali"):
        return ""
    return ("\n\nIL POST ORIGINALE CHIUDE CON QUESTA CTA: " + cta_txt + "\n"
            "Se quella CTA vende o regala un prodotto (guida, libro, ebook, corso, 'commenta X e te lo mando'), "
            "la nostra CTA DEVE essere al manuale più adatto al dolore del post (tipo=manuale), mai 'segui la pagina'.")


def _cta_slides_request(slides_out: dict) -> str:
    cta = [s for s in slides_out.get("slides", []) if s.get("e_cta") and s.get("da_modificare", True)
           and any((b.get("testo") or "").strip() for b in (s.get("blocchi") or []))]
    if not cta:
        return "\nNel post non ci sono slide CTA della pagina di origine: slide_cta = []."
    parts = []
    for s in cta:
        bl = [b for b in s["blocchi"] if (b.get("testo") or "").strip()]
        parts.append(f"Slide {s['numero']}:\n" + "\n".join(
            f"  blocco {i}: ({len(b['testo'])} caratteri) {b['testo']}" for i, b in enumerate(bl, 1)))
    return ("\n\nSLIDE CTA DELLA PAGINA DI ORIGINE DA RISCRIVERE (in slide_cta): sono la pubblicità della pagina di "
            "origine o di un suo prodotto. Riscrivi ogni blocco come la NOSTRA CTA, coerente con la CTA scelta "
            "(segui la pagina oppure il manuale giusto, chiamato col suo nome esatto), con lunghezza simile "
            "(massimo +15% caratteri) e stesso ruolo del blocco (titolo, testo, chiusura). Mai nomi, prodotti o "
            "promesse della pagina di origine. Usa [[parola]] per le parole colorate e {{parola}} per quelle in grassetto se nel blocco originale "
            "c'erano.\n" + "\n".join(parts))

def write_caption(slides_out: dict, caption: str, brand: dict, rules: list[dict], recent: dict) -> dict:
    testo_slide = "\n\n".join(f"Slide {s['numero']}:\n{s['testo']}" for s in slides_out["slides"] if s.get("testo"))
    content = [{"type": "text", "text": (
        f"Formato: {slides_out.get('formato')} | Natura: {slides_out.get('natura')}\n"
        f"Di cosa parla: {slides_out.get('senso')}\n\n"
        f"Testo delle slide in italiano:\n{testo_slide or '(nessun testo)'}\n\n"
        f"Descrizione originale, solo come contesto, da NON tradurre:\n<<<\n{(caption or '(vuota)')[:2000]}\n>>>\n\n"
        "Scrivi la nostra descrizione con lo strumento descrizione_pronta, seguendo le nostre regole, "
        "e sostituisci la CTA originale con la nostra."
        + _cta_slides_request(slides_out)
        + _source_cta_note(slides_out)
        + _cta_da_natura(slides_out)
        + (_cta_rotazione() if len(slides_out.get("slides") or []) > 1 else "")
        + "\n\n" + _caption_variabile(recent)
        + f"\n\nSTILE DI AGGANCIO della CTA nella descrizione (diverso dalla formula 'Se ti sei…'): "
          f"{scegli_aggancio_cta()[1]}."
        + "\n\n" + cta_che_vende()
    )}]
    system = _caption_system(brand, rules, recent)
    # Descrizione: Opus sulle pagine che vendono manuali (la CTA deve vendere), Sonnet (metà prezzo) su quelle che
    # chiedono solo "segui la pagina". Nella scheda della pagina modello_descrizione: alto | medio lo forza.
    liv = str(brand.get("modello_descrizione") or config.DESCRIZIONE_LIVELLO or "medio").lower()
    modello = modello_testo(config.CLAUDE_MODEL if liv == "medio" else config.CAPTION_MODEL)
    try:
        res = _tool_call(system, content, CAPTION_TOOL, model=modello, max_tokens=6000, cache_ora=True)
        if (res.get("cta") or {}).get("tipo") != "manuale":
            res["descrizione"] = chiudi_con_domanda(res.get("descrizione", ""))
        trovate = formule_usurate(res.get("descrizione", ""))
        if trovate:
            log.info("Descrizione con formule usurate %s: ritocco", trovate)
            res["descrizione"] = ritocca_descrizione(res["descrizione"], trovate)
        return res
    except (anthropic.NotFoundError, anthropic.PermissionDeniedError) as e:
        log.warning("Modello %s non disponibile, uso %s: %s", config.CAPTION_MODEL, config.CLAUDE_MODEL, e)
        return _tool_call(system, content, CAPTION_TOOL, max_tokens=6000)


FORMULE_USURATE = [r"\bed è qui che\b", r"commett\w* l'errore", r"\bil guaio è\b", r"\bha un nome\b",
                   r"\bse ti sei rivisto\b", r"\bsai già quanto\b", r"\becco perché\b", r"\bil punto è\b",
                   r"\bla verità è\b"]

RITOCCO_TOOL = {
    "name": "descrizione_ritoccata",
    "description": "Restituisce la descrizione con le sole frasi indicate riscritte.",
    "input_schema": {"type": "object", "properties": {"descrizione": {"type": "string"}}, "required": ["descrizione"]},
}


_DOMANDA_RE = re.compile(r"\s*Sei d['’]accordo co(?:n il|l) post\?\s*", re.I)
_SEGUI_RE = re.compile(r"[^.!?\n]*(?:\bsegui(?:ci)? (?:la pagina|su @|@)|\bseguici\b|qui (?:ogni giorno )?parliamo)[^.!?\n]*[.!?]?", re.I)
_VENDI_RE = re.compile(r"[^.!?\n]*(?:link in bio|commenta [\"“«]|te lo (?:mando|invio) in (?:dm|privato)|ho scritto (?:un|il) (?:manuale|libro))[^.!?\n]*[.!?]?", re.I)


def pulisci_cta_descrizione(desc: str, cta: dict | None) -> str:
    """Gabriele 19/12: la descrizione chiude con la sua CTA e POI con "Sei d'accordo con il post?".
    manuale -> la CTA al manuale (niente 'segui la pagina') + "Sei d'accordo con il post?";
    segui   -> "segui la pagina" (niente vendita) + "Sei d'accordo con il post?".
    La domanda una volta sola, gli hashtag una volta sola, in fondo. Nelle slide la CTA resta quella a vendere."""
    if not desc:
        return desc
    tipo = (cta or {}).get("tipo")
    righe = desc.rstrip().split("\n")
    tag = []
    while righe and (not righe[-1].strip() or righe[-1].strip().startswith("#")):
        if righe[-1].strip():
            tag.insert(0, righe[-1].strip())
        righe.pop()
    corpo = "\n".join(r for r in righe if not r.strip().startswith("#"))      # hashtag in mezzo: via
    corpo = _DOMANDA_RE.sub("\n", corpo)
    if tipo == "manuale":
        corpo = _SEGUI_RE.sub("", corpo)
        if not _VENDI_RE.search(corpo) and str((cta or {}).get("frase") or "").strip():
            corpo = corpo.rstrip() + "\n\n" + str(cta["frase"]).strip()   # CTA al manuale mancante
    else:
        corpo = _VENDI_RE.sub("", corpo)
        if not _SEGUI_RE.search(corpo):
            try:
                h = (load_brand().get("handle") or "").lstrip("@")
            except Exception:
                h = ""
            corpo = corpo.rstrip() + "\n\n" + (f"Segui @{h} per altri contenuti come questo." if h
                                                 else "Segui la pagina per altri contenuti come questo.")
    corpo = re.sub(r"[ \t]+\n", "\n", corpo)
    corpo = re.sub(r"\n{3,}", "\n\n", corpo).strip()
    corpo += "\n\nSei d'accordo con il post?"
    coda = " ".join(dict.fromkeys(" ".join(tag).split())) if tag else ""
    return corpo + (("\n\n" + coda) if coda else "")


def chiudi_con_domanda(desc: str) -> str:
    """Post senza manuale: l'ultima riga prima degli hashtag è "Sei d'accordo con il post?" (Gabriele 15/11)."""
    DOM = "Sei d'accordo con il post?"
    if not desc or DOM.lower() in desc.lower():
        return desc
    righe = desc.rstrip().split("\n")
    tag = []
    while righe and (not righe[-1].strip() or righe[-1].strip().startswith("#")):
        tag.insert(0, righe.pop())
    corpo = "\n".join(righe).rstrip()
    coda = "\n".join(tag).strip()
    return corpo + "\n\n" + DOM + (("\n\n" + coda) if coda else "")


def formule_usurate(testo: str) -> list[str]:
    t = (testo or "").lower()
    trovate = [m.group(0) for pat in FORMULE_USURATE for m in [re.search(pat, t)] if m]
    if len(re.findall(r"\bnon è [^.]{1,60}\. è\b", t)) > 1:
        trovate.append("Non è X. È Y. ripetuto")
    return trovate


def ritocca_descrizione(desc: str, trovate: list[str]) -> str:
    """Riscrive solo le frasi con formule usurate (Sonnet, pochi centesimi); il resto resta identico."""
    try:
        out = _tool_call(
            "Sei l'editor della pagina. Riscrivi SOLO le frasi che contengono le formule indicate, con parole "
            "naturali e più precise, stesso senso, stessa persona (il lettore è sempre 'tu'). Tutto il resto "
            "della descrizione resta identico, compresi CTA, titoli tra virgolette e hashtag finali.",
            [{"type": "text", "text": "Formule da eliminare: " + "; ".join(trovate) + "\n\nDescrizione:\n" + desc}],
            RITOCCO_TOOL, model=config.CLAUDE_MODEL, max_tokens=3000)
        nuova = (out.get("descrizione") or "").strip()
        return nuova if len(nuova) > 0.7 * len(desc) else desc
    except Exception as e:
        log.warning("Ritocco descrizione non riuscito: %s", e)
        return desc


def apply_cta_texts(slides_out: dict, new: list[dict]) -> None:
    """Mette nelle slide CTA della pagina di origine i testi della nostra CTA."""
    by_num = {s.get("numero"): s for s in slides_out.get("slides", [])}
    for item in new:
        s = by_num.get(item.get("numero"))
        if not s:
            continue
        bl = [b for b in (s.get("blocchi") or []) if (b.get("testo") or "").strip()]
        texts = [clean_text(t) for t in item.get("blocchi") or []]
        if len(texts) != len(bl):
            continue
        for b, t in zip(bl, texts):
            b["testo"] = t
        s["testo"] = "\n\n".join(plain(t) for t in texts)
        s["_cta_riscritta"] = True


def quote_titles(text: str, brand: dict | None = None) -> str:
    """Mette tra virgolette i titoli dei manuali quando non lo sono già."""
    if not text:
        return text
    brand = brand or load_brand()
    titles = sorted({t for m in brand.get("manuali", []) for t in (m.get("titoli") or [])}, key=len, reverse=True)
    for t in titles:
        pat = re.compile(r'(?<!["“«@\w])(' + re.escape(t) + r')(?!["”»\w])', re.IGNORECASE)
        # niente virgolette se il titolo è già dentro un titolo più lungo tra virgolette
        def rep(m):
            before = text[:m.start()]
            if before.count('"') % 2 == 1 or before.count("“") > before.count("”"):
                return m.group(1)
            return f'"{m.group(1)}"'
        text = pat.sub(rep, text)
    return text


def _cta_identica(proposed: str, modelli: list[str]) -> str:
    """Gabriele 13/12: "ti ho dato delle CTA che convertivano e tu le cambi sempre". Ora è il codice a garantirlo:
    si prende il SUO modello più vicino a quello che ha proposto Claude e lo si copia parola per parola; cambia
    solo la PRIMA riga (l'aggancio al post), e solo se quella proposta è corta. Tutto il resto è il suo testo."""
    import difflib
    norm = lambda x: " ".join((x or "").lower().replace("’", "'").split())
    righe = lambda t: [r for r in (t or "").strip().splitlines()]
    def corpo(t):
        r = [x for x in righe(t) if x.strip()]
        return "\n".join(r[1:])
    p = norm(corpo(proposed)) or norm(proposed)
    modello = max(modelli, key=lambda m: difflib.SequenceMatcher(None, p, norm(corpo(m))).ratio())
    piene = [x for x in righe(proposed) if x.strip()]
    gancio = piene[0].strip() if piene else ""
    mod_righe = righe(modello)
    i0 = next((i for i, x in enumerate(mod_righe) if x.strip()), 0)
    # 14/12 (Gabriele: "Prima di ringraziarla, rispondi a questo: Per questo in tanti..." non ha senso): la prima
    # riga NON si cambia più. Le CTA approvate reggono solo intere: il resto del testo si appoggia alla prima frase.
    return "\n".join(mod_righe).strip()


def pick_cta_slide_text(proposed: str, cta: dict) -> str:
    """Il testo della slide CTA finale viene dalle NOSTRE slide CTA (lette dallo studio della pagina).
    Claude sceglie quella più coerente col post e cambia solo le parole fuori tema: se il suo testo deriva
    davvero da una delle nostre, si tiene; altrimenti si usa la nostra più simile a quello che ha proposto
    (mai una a caso). Senza nostre slide CTA si usa il testo proposto."""
    import difflib
    texts = load_style().get("testi_slide_cta") or []
    if not texts and not load_cta_models():
        return proposed
    if cta.get("tipo") == "manuale":
        mods = (load_cta_models().get(cta.get("manuale")) or {}).get("modelli") or []
        pool = ([{"tipo": "manuale", "manuale": cta.get("manuale"), "testo": m.strip()} for m in mods]
                or [t for t in texts if t["tipo"] == "manuale" and t.get("manuale") == cta.get("manuale")])
    else:
        pool = []
    pool = pool or [t for t in texts if t["tipo"] == "segui"]
    if not pool:
        return proposed
    norm = lambda x: " ".join((x or "").lower().replace("’", "'").split())
    p = norm(proposed)
    scored = sorted(((difflib.SequenceMatcher(None, p, norm(t["testo"])).ratio(), t["testo"]) for t in pool),
                    reverse=True)
    if cta.get("tipo") == "manuale" and mods:
        return _cta_identica(proposed, [m.strip() for m in mods])
    if cta.get("tipo") == "manuale":
        # Gabriele 07/12: "lo trovi nel link in bio… senza neanche aver mai nominato il manuale?". Una CTA al
        # manuale che non dice il titolo non vende: se il titolo manca si usa il modello più simile, intero.
        import re as _re
        titoli = {norm(k) for t in pool for k in _re.findall(r'["“”«»]([^"“”«»]{12,90})["“”«»]', t["testo"])}
        # Gabriele 07/12: non serve per forza il titolo, basta che dica cos'è ("ho scritto un libro che…")
        dice = lambda x: any(k in x for k in titoli) or _re.search(r"\b(libr[oi]|manual[ei]|guida)\b", x)
        try:                                    # anche i titoli del catalogo, per ogni pagina (Gabriele 08/12)
            titoli |= {norm(t) for m in catalogo_manuali().values() for t in (m.get("titoli") or [m.get("nome", "")]) if t}
        except Exception:
            pass
        if not dice(p):
            con_titolo = [t for _, t in scored if dice(norm(t))]
            return con_titolo[0] if con_titolo else scored[0][1]
    # Gabriele 16/12: "abbiamo già le call to action pronte, non dobbiamo adattare niente", su tutte le pagine.
    # Si usa SEMPRE una delle nostre CTA parola per parola (la più vicina a quella proposta), mai una riscritta.
    return scored[0][1] if p else pool[0]["testo"]


def align_description_cta(desc: str, slide_text: str) -> str:
    """La CTA della descrizione chiede la stessa cosa della slide finale: se la slide dice di commentare una
    parola (es. "POTERE"), anche la descrizione chiude con quella parola."""
    m = (re.search(r'comment\w*[^"“”«»\n]{0,40}["“«]([^"“”«»]{2,30})["”»]', slide_text or "", re.IGNORECASE)
         or re.search(r'scriv\w*\s+["“«]([^"“”«»]{2,30})["”»]', slide_text or "", re.IGNORECASE))
    if not m or not desc:
        return desc
    kw = m.group(1).strip()
    if kw.lower() in desc.lower():
        return desc
    line = f'Commenta "{kw}" e te lo mando in privato, oppure lo trovi nel link in bio.'
    parts = desc.rstrip().split("\n")
    if parts and "link in bio" in parts[-1].lower():
        parts[-1] = line
        return "\n".join(parts)
    return desc.rstrip() + "\n\n" + line


_PUNT_DOPPIA = re.compile(r"\.\s*([!?])|([!?])\s*\.(?!\.)")


_PROMO_ORIGINE = re.compile(
    r"(link\s+(in|nella)\s+bio|nel\s+mio\s+(libro|ebook|e-book|corso|manuale|programma)|nella\s+mia\s+guida|"
    r"\bmy\s+(book|ebook|course|guide)\b|link\s+in\s+bio|in\s+bio\b)", re.IGNORECASE)


def togli_firma_origine(slides: list[dict], owner: str) -> None:
    """17/12 (post Manly Pinnacle): nome e @handle della pagina di origine erano finiti come testo in ogni slide.
    Righe con l'handle o col nome della pagina (da sole o quasi) si tolgono dal testo e dai blocchi."""
    o = (owner or "").strip().lstrip("@").lower()
    if not o:
        return
    nomi = {o, o.replace("_", " "), o.replace("_", ""), o.replace(".", " ")}
    def _firma(r: str) -> bool:
        x = r.strip().lower().lstrip("@")
        if not x:
            return False
        if any(n and n in x.replace("_", " ") or n in x for n in nomi) and len(x.split()) <= 4:
            return True
        return False
    for s_ in slides:
        t = s_.get("testo") or ""
        righe = [r for r in t.split("\n") if not _firma(r)]
        if len(righe) != len(t.split("\n")) and any(r.strip() for r in righe):
            s_["testo"] = "\n".join(righe).strip()
        for b in s_.get("blocchi") or []:
            bt = b.get("testo") or ""
            rb = [r for r in bt.split("\n") if not _firma(r)]
            if len(rb) != len(bt.split("\n")):
                b["testo"] = "\n".join(rb).strip()


def togli_promo_origine(slides: list[dict]) -> None:
    """Le righe che pubblicizzano il prodotto della pagina di origine dentro le slide di contenuto (non la CTA
    finale) si tolgono dal testo e dai blocchi (il blocco resta vuoto: il testo originale viene cancellato)."""
    for s_ in slides:
        if s_.get("e_cta"):
            continue
        t = s_.get("testo") or ""
        righe = [r for r in t.split("\n") if not _PROMO_ORIGINE.search(r)]
        if len(righe) != len(t.split("\n")) and any(r.strip() for r in righe):
            log.info("Slide %s: tolta la pubblicità della pagina di origine", s_.get("numero"))
            s_["testo"] = "\n".join(righe).strip()
        for b in s_.get("blocchi") or []:
            if _PROMO_ORIGINE.search(b.get("testo") or "") and len((b.get("testo") or "").split()) <= 18:
                b["testo"] = ""


def pulisci_punteggiatura(t: str) -> str:
    """".!" -> "!", "!." -> "!", "?." -> "?" (non tocca i puntini di sospensione)."""
    return _PUNT_DOPPIA.sub(lambda m: m.group(1) or m.group(2), t or "")


def create_post(caption: str, owner: str, images: list[bytes], brand: dict,
                rules: list[dict], recent: dict) -> dict:
    slides_out = translate_slides(caption, owner, images, brand, rules)
    for _s in slides_out.get("slides") or []:
        if _s.get("testo"):
            _s["testo"] = pulisci_punteggiatura(_s["testo"])
    togli_promo_origine(slides_out.get("slides") or [])
    togli_firma_origine(slides_out.get("slides") or [], owner)
    cap = write_caption(slides_out, caption, brand, rules, recent)
    if not brand.get("manuali") and isinstance(cap.get("cta"), dict):   # pagina senza manuali: sempre "segui"
        cap["cta"] = {**cap["cta"], "tipo": "segui", "manuale": ""}
    singolo = slides_out.get("formato") == "singolo" or len(slides_out.get("slides") or []) <= 1
    if isinstance(cap.get("cta"), dict) and singolo:
        if cap["cta"].get("tipo") == "manuale":                        # post singolo: mai il manuale
            log.info("CTA al manuale su post singolo: corretta in segui")
            cap["cta"] = {**cap["cta"], "tipo": "segui", "manuale": ""}
    if cap.get("descrizione"):
        cap["descrizione"] = pulisci_cta_descrizione(cap["descrizione"], cap.get("cta"))
    apply_cta_texts(slides_out, cap.pop("slide_cta", None) or [])
    slides_out["_formato_post"] = cap.pop("formato_post", "")
    slides_out["_testo_cta_finale"] = quote_titles(pick_cta_slide_text(clean_text(cap.pop("testo_slide_finale", "") or ""),
                                                                       cap.get("cta") or {}), brand)
    if cap.get("descrizione"):
        cap["descrizione"] = align_description_cta(cap["descrizione"], slides_out["_testo_cta_finale"])
    if cap.get("descrizione"):
        cap["descrizione"] = quote_titles(cap["descrizione"], brand)
    from . import ortografia                               # 23/12: descrizione e CTA senza errori
    corr = ortografia.correggi([cap.get("descrizione") or "", slides_out.get("_testo_cta_finale") or ""])
    if cap.get("descrizione"):
        cap["descrizione"] = corr[0]
    if slides_out.get("_testo_cta_finale"):
        slides_out["_testo_cta_finale"] = corr[1]
    post = _finalize({**slides_out, **cap})
    post["slide_da_rifare"] = []
    return post


# ---------------------------------------------------------------- 3. controllo slide

def check_slide(image_jpeg: bytes, expected_text: str, old_watermark: str,
                original_jpeg: bytes | None = None, nota: str = "") -> tuple[bool, str]:
    """Controlla una slide generata (confrontandola con l'originale). Restituisce (ok, problemi)."""
    attese = (f'Testo atteso sulla slide, esattamente:\n"""\n{expected_text}\n"""' if expected_text.strip()
              else "Sulla slide non deve esserci nessun testo, a parte eventualmente il nostro logo " + load_brand()["nome"] + ".")
    content = []
    if original_jpeg:
        content += [{"type": "text", "text": "Slide ORIGINALE:"}, _image_block(original_jpeg, 1024)]
        try:   # Gabriele 25/12: l'ombra del testo vecchio passava il controllo; il codice indica dove guardare
            from . import ombre
            fasce = ombre.fasce_sospette(original_jpeg, image_jpeg)
        except Exception:
            fasce = []
        if fasce:
            dove = ", ".join(f"tra il {a}% e il {b}% dell'altezza" for a, b in fasce)
            log.info("Possibili ombre del testo vecchio: %s", dove)
            nota = (nota + "\n" if nota else "") + (
                f"ATTENZIONE: il confronto dei pixel con l'originale segnala possibile testo vecchio rimasto sbiadito "
                f"{dove}. Guarda bene quella zona: se vedi lettere o parole fantasma, anche chiarissime o "
                f"semitrasparenti, è un errore grave (testo_corretto=false). Se lì c'è solo il testo nuovo o lo sfondo "
                f"pulito, ignora questa segnalazione.")
    content += [
        {"type": "text", "text": "Slide NUOVA da controllare:"},
        _image_block(image_jpeg, 1024),
        {"type": "text", "text": (
            f"{attese}\n\nVecchio watermark da eliminare: {old_watermark or 'nessuno'}.\n"
            + ("NON sono errori (non bocciare per questi): fascia scura dietro il testo un po' più alta o più scura, "
               "sfumatura leggermente diversa, testo un po' più grande o più piccolo, righe andate a capo in modo diverso, "
               "piccole differenze di luminosità. Sono errori: lettere sbagliate o mancanti, residui di testo vecchio, "
               "testo sopra volti/personaggi/elementi importanti, testo tagliato o fuori dalla slide, elementi grafici "
               "spariti o deformati (es. badge col numero).\n"
               "Confronta con l'originale: illustrazioni, sfondo e posizione dei blocchi di testo devono essere gli stessi. "
               "Se il testo ora copre un'illustrazione o un elemento che nell'originale era libero, oppure manca o è "
               "deformato un elemento grafico, metti testo_corretto=false e descrivilo in problemi.\n" if original_jpeg else "")
            +
            "Sono errori gravi anche i RESIDUI SBIADITI della scritta originale: lettere o parole fantasma, chiare o "
            "semitrasparenti, visibili dietro o intorno al testo nuovo; righe che barrano o sottolineano parole, "
            "gocce, macchie o segni che facevano parte della vecchia scritta e ora sono rimasti da soli.\n"
            "Guarda con attenzione ogni riga: parole scritte una sopra l'altra, pezzi di lettere rimasti (es. 'ıl.', "
            "'about.'), testo che esce dalla slide o tocca il bordo sono errori gravi, come anche una lettera che arriva a meno del 6% della larghezza dal bordo SINISTRO o DESTRO (nell'anteprima del profilo Instagram i lati vengono tagliati e la parola non si legge più), come anche un testo poco leggibile per poco contrasto (es. arancione chiaro, giallo o beige su sfondo bianco o chiaro), come anche una parola che esce dalla "
            "nuvoletta di un fumetto o ne tocca il contorno. Anche gli ACCENTI delle maiuscole "
            "(È, À, Ù...) che toccano o entrano nella riga di sopra sono un errore grave.\n"
            "Il logo circolare con la scritta " + load_brand()["nome"] + ", se presente, è corretto e non è un residuo.\n"
            + (nota + "\n" if nota else "") +
            "Firme, handle, nomi o watermark di ALTRE pagine (es. una firma piccola in basso come 'be.poets') vanno "
            "tolti apposta: se nella slide nuova mancano NON è un errore, non bocciare la slide per questo. "
            "Lo stesso vale per un piccolo logo, simbolo, icona o disegnino in un angolo o sul bordo (es. in basso a "
            "destra): è il marchio della pagina di origine, toglierlo è voluto e NON è un 'elemento grafico sparito'.\n"
            "Controlla ANCHE il testo stesso, non solo che corrisponda a quello atteso: errori di ortografia "
            "(doppie, accenti, apostrofi), di grammatica, frasi rimaste in inglese o in spagnolo, la stessa frase scritta due volte, "
            "una parola sola su una riga o un articolo/preposizione lasciato in fondo a una riga: elencali in "
            "errori_italiano.\n"
            "Controlla la slide con lo strumento esito_controllo. Ignora le differenze di maiuscole e di a capo "
            "rispetto al testo atteso (ma non gli a capo brutti descritti sopra)."
        )},
    ]
    try:
        out = _tool_call("Sei un correttore di bozze pignolo per slide Instagram in italiano.", content,
                         CHECK_TOOL, model=config.CHECK_MODEL, max_tokens=2000)
    except Exception as e:  # se il controllo non riesce, la slide NON si considera verificata
        log.warning("Controllo slide non riuscito: %s", e)
        # il controllo non ha dato un giudizio (errore di rete o crediti): non si scarta la slide per questo
        return True, f"controllo non eseguito ({str(e)[:120]})"
    errori = [e for e in out.get("errori_italiano") or [] if str(e).strip()]
    ok = bool(out.get("testo_corretto")) and not out.get("residui") and not errori
    problemi = out.get("problemi", "")
    if errori:                                  # 23/12: un errore di italiano non passa mai come slide buona
        log.warning("Errori di italiano sulla slide: %s", errori)
        problemi = (problemi + " " if problemi else "") + "Italiano da correggere: " + "; ".join(errori[:5])
    return ok, problemi


# ---------------------------------------------------------------- modifiche

MODIFICA_TOOL = {
    "name": "modifica_post",
    "description": "Restituisce SOLO quello che la modifica cambia nel post.",
    "input_schema": {
        "type": "object",
        "properties": {
            "slide_cambiate": {
                "type": "array", "items": _SLIDE_ITEM,
                "description": "SOLO le slide che la modifica cambia, ognuna completa di tutti i campi (identici "
                               "all'attuale tranne quello che cambia). Lista vuota se nessuna slide cambia.",
            },
            "descrizione": {"type": "string", "description": "La descrizione nuova completa SOLO se la modifica la "
                                                              "cambia. Stringa vuota se resta uguale."},
            "cta": _CTA,
            "slide_da_rifare": {
                "type": "array", "items": {"type": "integer"},
                "description": "Numeri delle slide da rigenerare anche se il testo non cambia (es. richiesta grafica). Altrimenti lista vuota.",
            },
        },
        "required": ["slide_cambiate", "descrizione", "cta", "slide_da_rifare"],
    },
}


def _senza_interni(x):
    """Toglie i campi interni (che iniziano con _) a ogni livello: non servono a Claude e costano token."""
    if isinstance(x, dict):
        return {k: _senza_interni(v) for k, v in x.items() if not str(k).startswith("_")}
    if isinstance(x, list):
        return [_senza_interni(v) for v in x]
    return x


LIVELLI = {"alto": "CAPTION_MODEL", "medio": "CLAUDE_MODEL"}
_LIVELLO_RE = re.compile(r"\blivello\s+(alto|medio|massimo|base)\b\s*[:,.-]?\s*", re.IGNORECASE)


def livello_correzione(instruction: str) -> tuple[str, str, str]:
    """Le correzioni partono dal modello più economico. Scrivendo 'livello medio' o 'livello alto' (anche
    'livello massimo') nel messaggio si sale. Restituisce (modello, nome del livello, istruzione senza la parola)."""
    m = _LIVELLO_RE.search(instruction or "")
    liv = (m.group(1).lower() if m else "base").replace("massimo", "alto")
    pulita = _LIVELLO_RE.sub("", instruction).strip() if m else instruction
    modello = getattr(config, LIVELLI[liv]) if liv in LIVELLI else config.REVISE_MODEL
    return modello, liv, pulita or instruction


def revise_post(post: dict, instruction: str, brand: dict, rules: list[dict], recent: dict) -> dict:
    modello, _liv, instruction = livello_correzione(instruction)
    current = _senza_interni(post)
    system = (_caption_system(brand, rules, recent)
              + "\nTRADUZIONE DELLE SLIDE\n" + TRADUZIONE.get((brand.get("traduzione_slide") or "fedele").lower(), TRADUZIONE["fedele"]))
    content = [{"type": "text", "text": (
        "Questo è il post attuale in JSON:\n"
        f"{json.dumps(current, ensure_ascii=False, separators=(',', ':'))}\n\n"
        f"Richiesta di modifica di Gabriele:\n<<<\n{instruction}\n>>>\n\n"
        "Applica SOLO la modifica richiesta con lo strumento modifica_post. Restituisci soltanto le slide che "
        "cambiano (complete, con tutti i campi) e la descrizione solo se cambia (altrimenti stringa vuota); "
        "la cta va sempre restituita (uguale all'attuale se non cambia). Tutto il resto resta identico. "
        "Se la richiesta riguarda la grafica di slide specifiche senza cambiare il testo, mettile in slide_da_rifare.\n\n"
        + _caption_variabile(recent)
    )}]
    try:
        out = _tool_call(system, content, MODIFICA_TOOL, model=modello, max_tokens=12000, cache_ora=True)
    except RuntimeError as e:
        if "troncata" not in str(e) or modello == config.CLAUDE_MODEL:
            raise
        # il modello economico a volte riscrive tutto il post e la risposta si tronca: un secondo tentativo
        # col modello di livello medio e più spazio, invece di lasciare Gabriele con un errore (6/11)
        log.warning("Correzione troncata con %s: riprovo con %s", modello, config.CLAUDE_MODEL)
        out = _tool_call(system, content, MODIFICA_TOOL, model=config.CLAUDE_MODEL, max_tokens=24000, cache_ora=True)
    new = json.loads(json.dumps(current))            # copia: si parte dal post attuale e si applicano i cambi
    by_num = {sl.get("numero"): i for i, sl in enumerate(new.get("slides") or [])}
    for sl in out.get("slide_cambiate") or []:
        i = by_num.get(sl.get("numero"))
        if i is None:
            new.setdefault("slides", []).append(sl)
        else:
            new["slides"][i] = sl
    if (out.get("descrizione") or "").strip():
        new["descrizione"] = out["descrizione"]
    if isinstance(out.get("cta"), dict) and out["cta"].get("tipo"):
        new["cta"] = out["cta"]
    new["slide_da_rifare"] = [n for n in out.get("slide_da_rifare") or [] if isinstance(n, int)]
    return _finalize(new)


CTA_BREVE_TOOL = {
    "name": "cta_breve",
    "description": "La stessa CTA, accorciata per stare sopra un'immagine.",
    "input_schema": {"type": "object", "properties": {
        "testo": {"type": "string", "description": "Entro il limite di parole indicato, 2-3 paragrafi brevi separati da una riga vuota."}},
        "required": ["testo"], "additionalProperties": False}}


def cta_breve(testo: str, cta: dict | None = None, parole: int = 28) -> str:
    """Gabriele 10/12: "se c'è l'immagine dello scheletro non va coperto il volto, quindi la CTA deve essere più
    breve". Versione corta della stessa CTA: stesso aggancio sul dolore, titolo del manuale (o 'il mio libro')
    e la stessa chiusura (parola da commentare / link in bio). Modello economico, una chiamata sola."""
    try:
        out = _tool_call(
            f"Accorci CTA di post Instagram in italiano senza cambiarne il senso. Regole: massimo {parole} parole; un "
            "aggancio di una frase sul dolore; il libro nominato per titolo tra virgolette se c'è; la stessa "
            "chiusura dell'originale (stessa parola tra virgolette da commentare, oppure link in bio). Niente "
            "parole inventate, italiano corretto con accenti e apostrofi. Il libro si presenta con curiosità "
            "(\"scoprirai cosa…\"), mai come una lezione (\"nel libro impari a farti rispettare\").",
            [{"type": "text", "text": "CTA originale:\n" + testo}], CTA_BREVE_TOOL,
            model=config.CHECK_MODEL, max_tokens=600)
        breve = (out.get("testo") or "").strip()
    except Exception:
        return testo
    return breve if breve and len(breve.split()) <= parole + 6 else testo


# ---------------------------------------------------------------- 30/12: hook migliorato sui post riadattati

HOOK_TOOL = {
    "name": "hook_migliorato",
    "description": "Tre versioni più forti della prima slide e la scelta della migliore",
    "input_schema": {"type": "object", "properties": {
        "varianti": {"type": "array", "minItems": 3, "maxItems": 3, "items": {
            "type": "array", "items": {"type": "string"},
            "description": "i pezzi di testo della prima slide, STESSO numero e stesso ordine dei pezzi dati"}},
        "scelta": {"type": "integer", "description": "indice (0-2) della variante più forte"},
        "perche": {"type": "string"}},
        "required": ["varianti", "scelta", "perche"], "additionalProperties": False},
}


def migliora_hook(post: dict, brand: dict) -> None:
    """Gabriele 30/12: sui post riadattati l'hook della prima slide va MIGLIORATO, non solo tradotto. Stesso
    significato e stessa lunghezza (deve stare nello stesso spazio della slide), ma più forte."""
    slides = post.get("slides") or []
    if not slides or slides[0].get("e_cta"):
        return
    s = slides[0]
    blocchi = [b for b in (s.get("blocchi") or []) if (b.get("testo") or "").strip()]
    pezzi = [b["testo"] for b in blocchi] if blocchi else [s.get("testo") or ""]
    if not "".join(pezzi).strip():
        return
    resto = "\n".join(f"- {x.get('testo', '')[:200]}" for x in slides[1:6])
    system = (
        f"Sei il copywriter della pagina Instagram {brand.get('nome', '')}. Migliora l'HOOK della prima slide di "
        "un carosello: è la cosa che decide se la gente si ferma a leggere. Scrivi 3 versioni più forti e scegli la "
        "migliore.\nUn hook forte: tocca un dolore preciso del lettore o una sua convinzione, apre una domanda a cui "
        "il carosello risponde, divide, è concreto (non generico), si capisce in un secondo, in italiano parlato.\n"
        "VINCOLI: stesso significato e stessa promessa del post (non inventare cose che il carosello non dice); "
        "stesso NUMERO di pezzi, nello stesso ordine; ogni pezzo con una lunghezza simile all'originale (massimo "
        "+20% di caratteri, perché deve stare nello stesso spazio); tieni i segni [[ ]] e {{ }} sulle parole da "
        "evidenziare (puoi spostarli sulle parole nuove più forti) e gli a capo; niente emoji, niente trattini "
        "lunghi.\nAGGANCIO (Gabriele 02/01: 'ci deve essere l'aggancio tra la prima slide e le altre'): la "
        "copertina deve PORTARE alla slide 2. Se le slide dopo sono frasi che completano un discorso (un elenco di "
        "cose 'peggiori', di segnali, di errori…), l'ultima frase della copertina deve introdurle in modo esplicito "
        "(es. 'Credi che vederla andare avanti sia il peggio? Ti sbagli. Il peggio è:'), così chi scorre capisce "
        "subito che cosa sono le slide dopo.\n\nMODO DI PENSARE DELLA PAGINA:\n" + guida_pagina(brand)[:4000])
    req = ("PEZZI DI TESTO DELLA PRIMA SLIDE (in ordine):\n" + json.dumps(pezzi, ensure_ascii=False)
           + "\n\nDI COSA PARLA IL RESTO DEL CAROSELLO:\n" + resto)
    try:
        r = _tool_call(system, [{"type": "text", "text": req}], HOOK_TOOL, model=config.CAPTION_MODEL,
                       max_tokens=1500)
    except Exception:
        log.exception("Hook non migliorato")
        return
    var = r.get("varianti") or []
    k = r.get("scelta") if isinstance(r.get("scelta"), int) else 0
    if not (0 <= k < len(var)):
        return
    nuovi = [clean_text(x) for x in var[k]]
    if len(nuovi) != len(pezzi) or any(len(n) > len(o) * 1.3 + 22 for n, o in zip(nuovi, pezzi)):
        log.info("Hook migliorato scartato (pezzi o lunghezze diverse): %s", nuovi)
        return
    nuovi = [censor(n, brand) for n in nuovi]
    s["_hook_originale"] = "\n".join(pezzi)
    if blocchi:
        for b, n in zip(blocchi, nuovi):
            b["testo"] = n
        s["testo"] = plain("\n\n".join(nuovi))
    else:
        s["testo"] = plain(nuovi[0])
    s["da_modificare"] = True
    log.info("Hook migliorato: %r -> %r (%s)", s["_hook_originale"][:80], s["testo"][:80], r.get("perche", "")[:100])


PONTE_TOOL = {
    "name": "ponte_e_cta",
    "description": "Slide ponte e slide CTA finali del carosello, scritte su misura per questo post",
    "input_schema": {"type": "object", "properties": {
        "dolore": {"type": "string", "description": "il dolore preciso del lettore che questo post tocca, in una riga"},
        "frase_chiave": {"type": "string", "description": "la frase/idea più forte del post da riprendere in chiusura"},
        "ponte": {"type": "object", "properties": {
            "titolo": {"type": "string"}, "testo": {"type": "string"}, "chiusura": {"type": "string"}},
            "required": ["titolo", "testo", "chiusura"]},
        "cta": {"type": "object", "properties": {
            "titolo": {"type": "string"}, "risultato": {"type": "string"}, "dove": {"type": "string"},
            "chiusura": {"type": "string"}},
            "required": ["titolo", "risultato", "dove", "chiusura"]},
    }, "required": ["dolore", "frase_chiave", "ponte", "cta"]},
}


def ponte_e_cta(post: dict, brand: dict, manuale_id: str, cta_approvata: str = "") -> list[str] | None:
    """Gabriele 02/01 (post di Convincimi): la CTA non va attaccata in fondo, il post deve PORTARE al libro.
    Due slide scritte per ogni post: PONTE (gira il discorso sul lettore: 'e se quello sei tu?' + il dolore in
    concreto + 'ci sono passato anch'io') e CTA ('per questo ho scritto…' + risultato legato al dolore del post +
    digitale e anonimo + dove + chiusura che riprende la frase chiave del post). Restituisce i testi delle 2 slide."""
    man = next((m for m in brand.get("manuali") or [] if str(m.get("id")) == str(manuale_id)), None)
    if not man:
        return None
    titolo = (man.get("titoli") or [man.get("nome") or ""])[0]
    corpo = "\n".join(f"{i}. {x.get('testo', '')[:300]}" for i, x in enumerate(post.get("slides") or [], 1)
                      if not x.get("e_cta") and (x.get("testo") or "").strip())
    system = (
        f"Sei il copywriter della pagina Instagram {brand.get('nome', '')}. Scrivi le ULTIME DUE slide di un "
        "carosello, quelle che trasformano chi ha letto in chi compra il manuale. Non sono pubblicità attaccate in "
        "fondo: sono la continuazione naturale del post.\n\n"
        "SLIDE PONTE: gira il discorso sul lettore. Il post ha parlato in generale (le donne di oggi, le coppie, "
        "gli errori degli uomini): ora la domanda diventa personale.\n"
        "- titolo: una domanda corta che mette il lettore dentro il problema del post (es. 'E se il bravo ragazzo "
        "rimasto solo sei tu?'), massimo 9 parole;\n"
        "- testo: il dolore in concreto, con azioni che lui fa davvero e il risultato che subisce (es. 'Le paghi la "
        "cena, le scrivi per primo, ci sei sempre. Lei prende tutto e poi sceglie uno che non le offre niente.'), "
        "massimo 30 parole;\n"
        "- chiusura: l'autore della pagina si mette dalla sua parte, in prima persona (es. 'Ci sono passato anch'io. "
        "Davo tutto e pensavo bastasse. Per lei ero solo quello comodo.'), massimo 22 parole. Adatta il genere al "
        "pubblico della pagina.\n\n"
        "SLIDE CTA:\n"
        "- titolo: la risposta alla slide ponte (es. 'Per questo ho scritto un manuale.'), massimo 7 parole;\n"
        f"- risultato: il titolo esatto del manuale ('{titolo}') e la TRASFORMAZIONE che dà, detta con le parole del "
        "dolore di QUESTO post (es. 'mi ha fatto smettere di comprare le sue attenzioni e iniziare a essere scelto'); "
        "mai descrivere il manuale (capitoli, pagine, contenuti), massimo 32 parole;\n"
        "- dove: che è digitale e anonimo, e dove si prende. Usa ESATTAMENTE il posto e la parola chiave della CTA "
        "approvata qui sotto (link in bio, parola da scrivere nei commenti o in DM…), massimo 22 parole;\n"
        "- chiusura: una frase di scelta a contrasto che riprende la frase chiave del post (es. post su 'pretendi "
        "rispetto' -> 'Prendilo se vuoi una donna che ti rispetta, non una che ti usa.'), massimo 16 parole.\n\n"
        "REGOLE: italiano parlato, crudo, diretto, maschile (o femminile se la pagina è per donne); frasi corte; "
        "niente numeri, prezzi, sconti, testimonianze o urgenze inventate; niente emoji, niente trattini lunghi; "
        "metti [[ ]] su 2-4 parole da evidenziare in rosso per slide (nel titolo le ultime parole forti). Il titolo "
        "in MAIUSCOLO.\n\nMODO DI PENSARE DELLA PAGINA:\n" + guida_pagina(brand)[:3500]
        + "\n\nMANUALE: " + str(man.get("nome") or "") + "\nA chi serve: " + str(man.get("dolori") or "")[:900]
        + ("\nCome si vende: " + str(man.get("vendita"))[:600] if man.get("vendita") else ""))
    req = ("TESTO DEL CAROSELLO (slide per slide):\n" + corpo[:6000]
           + "\n\nCTA APPROVATA DI QUESTO MANUALE (prendi da qui SOLO dove si compra e la parola chiave):\n"
           + (cta_approvata or "(nessuna: scrivi 'lo trovi al link in bio')")[:1500])
    try:
        r = _tool_call(system, [{"type": "text", "text": req}], PONTE_TOOL, model=config.CLAUDE_MODEL,
                       max_tokens=1500)
    except Exception:
        log.exception("Ponte e CTA non scritti")
        return None
    p, c = r.get("ponte") or {}, r.get("cta") or {}
    def _t(x):
        return censor(clean_text(str(x or "")).strip(), brand)
    def _su(x):                               # titolo in maiuscolo, i [[ ]] restano
        return _t(x).upper()
    ponte = "\n\n".join(y for y in (_su(p.get("titolo")), _t(p.get("testo")), _t(p.get("chiusura"))) if y)
    cta = "\n\n".join(y for y in (_su(c.get("titolo")), _t(c.get("risultato")), _t(c.get("dove")),
                                  _t(c.get("chiusura"))) if y)
    if len(ponte.split()) < 12 or len(cta.split()) < 15 or len(ponte.split()) > 80 or len(cta.split()) > 95:
        log.info("Ponte/CTA scartati (lunghezze): %r / %r", ponte[:80], cta[:80])
        return None
    log.info("Ponte e CTA su misura (%s): dolore %r", manuale_id, str(r.get("dolore"))[:100])
    return [ponte, cta]
