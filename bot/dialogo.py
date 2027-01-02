"""Caroselli a DIALOGO (Gabriele 27/12, sul modello dei post di @convincimii che vendono di più).

Una sola scena per tutto il carosello: il personaggio della pagina (AttraiSeduci: lo scheletro) e un interlocutore
che crede a un mito comune. Ogni slide e' una battuta: l'inquadratura si stringe su chi parla, la battuta breve
dell'altro sta in alto a destra, quella principale in basso. Il personaggio smonta il mito a domande, l'altro
obietta come obietterebbe il lettore, e alla fine chiede "e come si fa?": li' arriva la CTA pronta del manuale.

La struttura e' fissa (e' un formato), l'AI scrive solo dentro il formato."""
from __future__ import annotations

import json
import re
import logging
import random
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import config, pagine, writer

log = logging.getLogger(__name__)

W, H = 1080, 1350
FONT_B = config.ROOT / "assets" / "poppins_semibold.ttf"
FONT_BB = config.ROOT / "assets" / "poppins_bold.ttf"
# 31/12: il carattere dei dialoghi di Gabriele (geometrico, "a" tonda)
FONT_DLG = config.ROOT / "assets" / "fonts" / "famiglie" / "league-spartan_bold.ttf"
MARGINE = 90                       # dentro l'anteprima del profilo (taglio 3:4) e lontano dai bordi

# 28/12 Gabriele: "non puoi considerarla l'unica struttura". Le strutture sono una LIBRERIA che cresce: ogni post
# virale che Gabriele spiega AGGIUNGE una struttura (mai sostituisce). Ognuna ha il PERCHÉ vende: il bot deve
# applicare quel meccanismo al tema nuovo, non ricopiare la forma. La rotazione la fa il codice.
STRUTTURE = [
    {
        "nome": "Scuse che si approfondiscono",
        "perche": (
            "Il lettore riconosce scuse vere, dette con le parole della vita reale, e si schiera subito. Ogni "
            "risposta del personaggio chiude un'uscita, quindi la tensione sale a ogni slide e si scorre per vedere "
            "se l'altro trova ancora una scusa. A metà arriva una distinzione che il lettore applica a SÉ (chi si "
            "dà valore da solo e chi lo cerca fuori): è il valore, il motivo per salvarlo. Il colpo finale usa "
            "contro la scusa lo stesso bisogno che la scusa metteva avanti (lo specchio): è il momento 'cazzo, è "
            "vero' che fa condividere. Divide: chi difende la scusa commenta, chi l'ha subita lo manda."),
        "passi": [
            "scusa comoda («L'ho tradito perché mi faceva mancare attenzioni»)",
            "il personaggio rifiuta la storia e dice dove nasce davvero il problema",
            "scusa più profonda: un bisogno che fa simpatia",
            "concessione cruda del bisogno + distinzione che dà valore",
            "scusa che dà la colpa all'altro",
            "responsabilità riportata su chi parla, secca",
            "specchio: anche l'altro ha lo stesso bisogno, e non è un motivo"],
        "esempio": """1. Lei: «L'ho tradito perché mi faceva mancare attenzioni.»
2. Scheletro: «Ma davvero ti vuoi raccontare questa storia? Il tradimento nasce quando inizi a lasciare la porta aperta a un altro uomo.»
3. Lei: «Io avevo solo bisogno di sentirmi desiderata. Apprezzata.»
4. Scheletro: «Grazie al cazzo. Tutti vogliamo sentirci apprezzati. Solo che c'è chi quell'apprezzamento riesce a darselo da solo, e chi ha bisogno di cercarlo negli sconosciuti.»
5. Lei: «Se lui fosse stato più presente, più fedele, non sarebbe mai successo.»
6. Scheletro: «No. Non è vero. Il limite l'hai superato tu. Sei tu che hai dato ad altri uomini l'occasione di avvicinarsi. Nessuno gliel'ha data, se non te.»
7. Scheletro: «Anche il tuo uomo vuole sentirsi apprezzato. Magari da te non si sente apprezzato sempre. Non è un buon motivo per tradire.»""",
        "fonte": "post virale di Gabriele (AttraiSeduci)",
    },
    {
        "nome": "Mito smontato a domande",
        "perche": (
            "Parte da una frase che metà dei lettori pensa e l'altra metà odia: commenti assicurati. Il personaggio "
            "non contraddice, fa domande, e il lettore arriva da solo alla conclusione, che quindi sente sua. Le "
            "obiezioni dell'interlocutore sono quelle che il lettore ha in testa, e ognuna viene risolta."),
        "passi": [
            "l'interlocutore dice il mito, deciso; il personaggio lo aggancia («Dimmi una cosa...»)",
            "il personaggio chiede cosa intende davvero",
            "obiezione tipica del lettore",
            "esempio concreto o dato che rovescia il punto di vista",
            "obiezioni sempre più deboli, ognuna smontata",
            "il meccanismo vero che il lettore non vedeva"],
        "esempio": """1. Lei: «Il patriarcato è la rovina della società.» (attacco di lui: «Dimmi una cosa...»)
2. Lui: «Cosa intendi per patriarcato? Spesso questa parola viene usata per qualsiasi cosa non ti piaccia.»
3. Lei: «Non giustifico nessuna oppressione.» (attacco di lui: «Nemmeno io.»)
4. Lui: «Nessuno la sta giustificando. Ma chiamarla oppressione è guardare la storia con gli occhi del 2026.»
...
15. Lui: «Uomini e donne sono diversi e cercano cose diverse.»""",
        "fonte": "@convincimii (solo studio)",
    },
]

STRUTTURE.append({
    "nome": "Trappola sulle sue parole",
    "perche": (
        "Chi parla dice una frase che si sente dire ovunque e sembra innocua («sono fedele, vado solo a ballare»). "
        "Il personaggio non la contraddice: gliela fa confermare, la ripete con tutto quello che non dice, e poi "
        "le gira contro la sua stessa logica (scambio dei ruoli, «tutte chi?»). Il lettore vede la contraddizione "
        "da solo e gode quando chi parla resta senza uscita. Divide fortissimo: chi si sente toccato commenta per "
        "difendersi, chi la pensa come il personaggio lo manda. Alla fine una distinzione che resta."),
    "passi": [
        "frase innocua e sicura di sé di chi parla",
        "il personaggio la ripete con tutto quello che non dice, e chiede conferma",
        "chi parla conferma, sicura («Sì, cosa ci sarebbe di male?»)",
        "scambio dei ruoli o trappola logica: «se lo facesse lui…»",
        "«Non è la stessa cosa.» → «In che senso?» e il personaggio usa le sue parole di prima",
        "ultima scusa («lo fanno tutte») → «Tutte chi?» → ribaltamento",
        "verità finale + distinzione che si salva"],
    "esempio": """1. Lei: «Io sono fedele. Vado a ballare, ma sono fedele.»
2. Scheletro: «Aspetta. Quindi vai a ballare in mezzo a uomini che non conosci, ubriachi, mentre bevi anche tu e sei vestita per farti guardare. E ti consideri fedele, giusto?»
3. Lei: «Sì, assolutamente. Cosa ci sarebbe di male? Non posso divertirmi?»
4. Scheletro: «Assolutamente niente. Immagino quindi che se il tuo ragazzo andasse in uno strip club una volta a settimana, per te non ci sarebbero problemi.»
5. Lei: «Ma non è assolutamente la stessa cosa.»
6. Scheletro: «In che senso? Lì le donne ballano vestite come in discoteca. E anche il tuo ragazzo ha il diritto di divertirsi, come dicevi tu. O sbaglio?»
7. Lei: «Ma lo fanno tutte.»
8. Scheletro: «Tutte chi? Le tue amiche che a trent'anni sono ancora single o cambiano ragazzo ogni sei mesi?»
9. Scheletro: «Se intorno a te ballare ogni sabato è la normalità, il problema non lo vedrai mai. Perché a quel punto il problema non è il locale. Sei tu.»
10. Scheletro: «La fedeltà non è solo non tradire. È non metterti ogni sabato nel posto dove tradire diventa facile.»""",
    "fonte": "idea di Gabriele (AttraiSeduci)",
})

STRUTTURE.append({
    "nome": "Il ritratto che pesa",
    "perche": (
        "La seconda slide è un RITRATTO: il personaggio descrive con dettagli precisi la persona o la situazione "
        "(«quell'amico che sa tutto di te, i tuoi segreti…») e si ferma a metà, così il lettore deve aprire la "
        "terza, che aggiunge il dettaglio più pesante («quello a cui scrivi quando stai male»). Ogni dettaglio è "
        "una cosa che il lettore riconosce nella sua vita. Poi il personaggio DÀ RAGIONE («esatto, ti capisce») e "
        "proprio da lì tira la conseguenza che fa male. Quando chi parla chiede «stai dicendo che…?», il "
        "personaggio non accusa: rigira la domanda («non lo so io, lo sai tu»). Prima il pathos, poi la "
        "spiegazione razionale del perché lo fa. La chiusura è introspettiva: una domanda o una verità che il "
        "lettore si porta via."),
    "passi": [
        "frase che difende la situazione («è solo un amico»)",
        "ritratto con dettagli precisi, lasciato a metà",
        "il dettaglio più pesante",
        "chi parla conferma, orgogliosa",
        "il personaggio dà ragione e tira la conseguenza che fa male",
        "«stai dicendo che…?» → «non lo so io, lo sai tu»",
        "la spiegazione razionale del perché lo fa (il bisogno nascosto)",
        "chiusura introspettiva, retorica"],
    "esempio": """1. Lei: «Lui è solo un amico. Il mio ragazzo deve fidarsi.»
2. Scheletro: «Certo. Quell'amico che sa tutto di te. Che conosce i tuoi segreti, le tue paure, le cose che non dici nemmeno al tuo ragazzo…»
3. Scheletro: «Quello a cui scrivi quando hai bisogno. Ma soprattutto quando col tuo ragazzo le cose iniziano ad andare male.»
4. Lei: «Perché lui mi capisce. Mi vuole bene.»
5. Scheletro: «Ok. Facciamo un ragionamento. Quando litighi con il tuo ragazzo, cosa ti serve in quel momento?»
6. Lei: «Qualcuno che mi ascolti. Che mi faccia sentire capita.»
7. Scheletro: «Esatto. E in una coppia, chi dovrebbe darti quella sensazione?»
8. Lei: «…Lui. Il mio ragazzo.»
9. Scheletro: «E invece te la dà un altro uomo. Quindi ogni volta che litigate, il problema non lo risolvi con lui: lo porti fuori. E più lo porti fuori, meno lo risolvi dentro.»
10. Scheletro: «E sai cosa succede a una coppia che non risolve mai niente dentro? Che un giorno smette di provarci. E a quel punto l'amico è già lì.»
11. Lei: «Ma io non lo farei mai.»
12. Scheletro: «Nessuno lo fa "mai". Si comincia con un messaggio quando si sta male. Quasi ogni tradimento inizia così: non con un bacio, ma con qualcuno che ti capisce meglio del tuo partner.»
13. Scheletro: «Te lo tieni vicino perché quando col tuo ragazzo le cose non vanno, non riesci a stare da sola. Hai bisogno di qualcuno su cui appoggiarti.»
14. Scheletro: «E non perché lui sia speciale. Perché sei insicura di te stessa. E finché lo sarai, avrai sempre bisogno di qualcuno che ti sostenga.»""",
    "fonte": "post di Gabriele (AttraiSeduci)",
})

ESEMPIO = ""   # compatibilità

# 28/12: le MOSSE con cui il personaggio risponde alle obiezioni. Sono mattoni che valgono in TUTTE le strutture.
# Le prime tre sono di Gabriele; le altre sono aggiunte di Claude. Si aggiungono, non si sostituiscono.
MOSSE = [
    ("Ribaltamento", "l'obiezione emotiva è sbagliata: il personaggio mostra che in realtà dice il contrario, o che "
     "il problema sta in chi parla. «Non esistono più gli uomini di una volta.» → «Sbagliato. Sei tu che cerchi "
     "sempre gli stessi uomini.»", "Gabriele"),
    ("Concessione e limite", "il personaggio dà ragione al bisogno, che è umano e universale, e poi mette il limite: "
     "il bisogno non giustifica il comportamento. «Avevo bisogno di attenzioni.» → «Fighissimo. Avevi bisogno di "
     "attenzioni e di sentirti speciale, come qualsiasi essere umano. Ma questo non ti autorizza a tradire il tuo "
     "partner.»", "Gabriele"),
    ("Specchio", "il personaggio usa contro la scusa lo stesso bisogno che la scusa metteva avanti: anche l'altro ha "
     "quel bisogno, e non per questo fa lo stesso. «Anche il tuo uomo vuole sentirsi apprezzato. Non è un buon "
     "motivo per tradire.»", "Gabriele"),
    ("Trappola logica", "come un politico: il personaggio ripete le parole dell'altro per fargliele confermare "
     "(«Quindi stai dicendo che un uomo vero si prende le sue responsabilità?» «Esatto.»), poi ne tira la "
     "conseguenza logica che va contro le opinioni di chi parla («Allora per logica anche…»). Usa le frasi "
     "dell'altro per smontarle.", "Gabriele"),
    ("Scambio dei ruoli", "il personaggio rovescia la situazione: se lo facesse l'altro, a te andrebbe bene? Chi "
     "parla dice che non è la stessa cosa, il personaggio chiede «in che senso?» e mostra che è la stessa cosa, "
     "usando le parole che chi parla aveva detto prima. «Immagino che se il tuo ragazzo andasse in uno strip club "
     "una volta a settimana non ci sarebbero problemi.» → «Non è la stessa cosa.» → «In che senso? Anche lui ha "
     "il diritto di divertirsi, come dicevi tu.»", "Gabriele"),
    ("Paragone che chiude", "chiusura secca e pulita con un paragone di vita quotidiana che nessuno può "
     "contestare, detto come una domanda. «Allora spiegami perché tua madre non ha un migliore amico maschio.»",
     "Gabriele"),
    ("La domanda che smaschera", "invece di rispondere, il personaggio fa una domanda breve a cui l'altro non può "
     "rispondere senza contraddirsi. «E quando eri tu a non dargli attenzioni, lui cosa ha fatto?»", "Claude"),
    ("La conseguenza", "il personaggio mostra dove porta quel modo di pensare, tra un anno o tra cinque, con una "
     "scena concreta. «Continua così e a 35 anni dirai la stessa frase a un altro uomo.»", "Claude"),
]

DIALOGO_TOOL = {
    "name": "dialogo",
    "description": "Carosello a dialogo tra il personaggio della pagina e un interlocutore",
    "input_schema": {
        "type": "object",
        "properties": {
            "tema": {"type": "string", "description": "la scusa da smontare, in poche parole"},
            "dolore": {"type": "string", "description": "il dolore del lettore che c'è sotto"},
            "manuale": {"type": "string", "description": "id del manuale che risolve quel dolore, o vuoto"},
            "interlocutore": {"type": "string", "enum": ["uomo", "donna"],
                              "description": "chi racconta la scusa: donna o uomo, quello che rende la scena più vera"},
            "aspetto_interlocutore": {"type": "string",
                                      "description": "in inglese, una riga: età, aspetto, espressione (es. 'a 25 year "
                                                     "old man, short dark hair, frustrated and defensive look')"},
            "slides": {
                "type": "array",
                "items": {"type": "object", "properties": {
                    "chi": {"type": "string", "enum": ["interlocutore", "personaggio"],
                            "description": "chi dice la battuta principale di questa slide"},
                    "attacco": {"type": "string",
                                "description": "DOMANDA brevissima dell'ALTRO a cui la battuta principale RISPONDE (max 6 "
                                               "parole, finisce con '?'), o vuoto. Mai un'affermazione, mai la "
                                               "risposta a una domanda della slide prima. Usala in circa una slide "
                                               "su tre."},
                    "testo": {"type": "string", "description": "la battuta principale, max 35 parole"}},
                    "required": ["chi", "attacco", "testo"], "additionalProperties": False}},
        },
        "required": ["tema", "dolore", "manuale", "interlocutore", "aspetto_interlocutore", "slides"],
        "additionalProperties": False,
    },
}


# 28/12 Gabriele: "dobbiamo vendere un prodotto". Prima del testo il bot PROGETTA il post partendo dal manuale,
# poi lo scrive, poi lo GIUDICA con i criteri di chi fa crescere una pagina e vende, e lo riscrive se è debole.
PIANO_TOOL = {
    "name": "piano",
    "description": "Progetto del post prima di scriverlo",
    "input_schema": {"type": "object", "properties": {
        "manuale": {"type": "string", "description": "id del manuale da vendere (quello dato)"},
        "target": {"type": "string", "description": "chi deve comprare: la persona precisa e la sua situazione "
                                                    "(es. 'uomo che ha dato tutto ed è stato lasciato e non capisce "
                                                    "perché')"},
        "dolore": {"type": "string", "description": "il dolore preciso che quel manuale risolve, detto come lo "
                                                    "direbbe il lettore"},
        "scena": {"type": "string", "description": "la situazione concreta in cui il lettore si rivede (dove, "
                                                   "chi, cosa ha detto o fatto)"},
        "divide": {"type": "string", "description": "la posizione che divide: chi sarà d'accordo, chi no, e cosa "
                                                    "scriveranno nei commenti"},
        "valore": {"type": "string", "description": "la cosa che il lettore sa alla fine e non sapeva prima, in "
                                                    "una frase che si può salvare"},
        "ponte": {"type": "string", "description": "perché chi ha letto vorrà il manuale: cosa resta aperto "
                                                   "(il come), senza descrivere il manuale"}},
        "required": ["manuale", "target", "dolore", "scena", "divide", "valore", "ponte"], "additionalProperties": False},
}

GIUDIZIO_TOOL = {
    "name": "giudizio",
    "description": "Giudizio del dialogo con i criteri di crescita e vendita",
    "input_schema": {"type": "object", "properties": {
        "rivedersi": {"type": "integer", "description": "1-10: la prima slide è il target che dice il suo dolore, "
                                                       "e chi legge pensa 'sono io'?"},
        "ragionamento": {"type": "integer", "description": "1-10: il lettore segue un ragionamento passo dopo "
                                                          "passo (didattico, introspettivo), non solo battute?"},
        "coerenza": {"type": "integer", "description": "1-10: ogni battuta risponde esattamente a quella prima, "
                                                      "senza salti di discorso?"},
        "chiarezza": {"type": "integer", "description": "1-10: ogni frase si capisce alla prima lettura in italiano "
                                                       "parlato, senza frasi contorte o vuote? Frasi COMPLETE, col "
                                                       "verbo: 'Tu silenzio, lui ottima idea' (stile telegrafico) "
                                                       "vale al massimo 5."},
        "divide": {"type": "integer", "description": "1-10: fa venire voglia di dire la propria nei commenti?"},
        "tensione": {"type": "integer", "description": "1-10: ogni slide risponde alla domanda aperta prima e ne "
                                                       "apre un'altra (loop), così si scorre fino alla fine?"},
        "valore": {"type": "integer", "description": "1-10: alla fine il lettore ha qualcosa in più di prima?"},
        "condivisione": {"type": "integer", "description": "1-10: c'è una frase che si manda a qualcuno?"},
        "ponte": {"type": "integer", "description": "1-10: dopo l'ultima slide il manuale è la conseguenza "
                                                     "naturale?"},
        "correzioni": {"type": "string", "description": "cosa cambiare, slide per slide, per portare a 8+ ogni "
                                                        "voto sotto 8"}},
        "required": ["rivedersi", "ragionamento", "coerenza", "chiarezza", "divide", "tensione", "valore", "condivisione", "ponte",
                     "correzioni"],
        "additionalProperties": False},
}
CRITERI = ("rivedersi", "ragionamento", "coerenza", "chiarezza", "divide", "tensione", "valore", "condivisione", "ponte")


def _manuali_attivi(brand: dict) -> dict:
    voci = {str(m.get("id")): m for m in (brand.get("manuali") or []) if isinstance(m, dict) and m.get("id")}
    voci.update({k: v for k, v in (writer.catalogo_manuali() or {}).items() if k not in voci})
    return {k: v for k, v in voci.items() if writer.manuale_uscito(k)}


def _prossimo_manuale(brand: dict, fatti: list[dict]) -> str:
    """Il codice fa girare i manuali: ognuno ha i suoi dialoghi, nessuno resta senza contenuti."""
    att = list(_manuali_attivi(brand))
    if not att:
        return ""
    usati = [f.get("manuale") for f in fatti]
    return sorted(att, key=lambda m: (usati.count(m), usati[-1:] == [m]))[0]


def _storia_file() -> Path:
    return pagine._base_data() / "dialoghi_fatti.json"


def _storia() -> list[dict]:
    try:
        return json.loads(_storia_file().read_text(encoding="utf-8"))
    except Exception:
        return []


def _system(brand: dict, rules: list[dict]) -> str:
    voci = {str(m.get("id")): m for m in (brand.get("manuali") or []) if isinstance(m, dict) and m.get("id")}
    voci.update({k: v for k, v in (writer.catalogo_manuali() or {}).items() if k not in voci})
    elenco = "\n".join(f"- {mid}: {str((m or {}).get('dolori') or (m or {}).get('nome') or '')[:500]}"
                       for mid, m in voci.items() if writer.manuale_uscito(mid))
    return (
        f"Scrivi caroselli Instagram per la pagina {brand.get('nome', '')} nel formato DIALOGO.\n\n"
        "IL FORMATO\n"
        "- Due voci: il PERSONAGGIO della pagina e un INTERLOCUTORE (donna o uomo) che ha torto in un modo in cui "
        "il lettore si riconosce.\n"
        "- DARE VALORE: il personaggio non vince la discussione e basta. Ogni sua risposta lascia al lettore una "
        "verità che può applicare a sé. Almeno una frase per post deve essere da salvare e mandare a qualcuno.\n"
        "- Tono del personaggio: crudo, diretto, qualche parolaccia solo dove dà il colpo, mai insulti gratuiti, mai "
        "romantico, mai professore. Frasi brevi, anche di una parola.\n"
        "- Le frasi dell'interlocutore sono quelle che la gente dice davvero.\n"
        "- TARGET E DOLORE: la PRIMA slide è detta dal target (chi deve comprare) e contiene il suo dolore e la sua "
        "domanda implicita («Le ho dato tutto e mi ha lasciato lo stesso» → perché?). Chi legge deve pensare 'sono "
        "io' alla prima riga.\n"
        "- COERENZA: ogni battuta risponde ESATTAMENTE a quella prima. Se il personaggio fa una domanda, la slide "
        "dopo è la risposta a quella domanda. Mai cambiare discorso.\n"
        "- PATHOS E INTROSPEZIONE: non un botta e risposta lineare. Il personaggio fa guardare dentro chi parla "
        "(«E quando stava bene, con chi voleva stare?» → silenzio, ammissione), e il lettore sente il colpo su di "
        "sé. Prendere per il culo con intelligenza, non spiegare.\n"
        "- ITALIANO: ogni frase si capisce alla prima lettura, come la direbbe un ragazzo italiano a voce. Niente "
        "frasi contorte o tradotte, niente frasi che suonano profonde ma non vogliono dire niente.\n"
        "- LA SECONDA SLIDE è la più importante dopo la prima: deve COSTRINGERE ad aprire la terza (dettagli che "
        "il lettore riconosce, lasciati a metà).\n"
        "- RAGIONAMENTO GUIDATO (è ciò che converte di più): il post è DIDATTICO. Il personaggio porta il lettore "
        "dentro un ragionamento, un passo per slide, spesso con domande a cui chi parla risponde da sola («Quando "
        "litighi, cosa ti serve?» «Qualcuno che mi capisca.» «E chi dovrebbe dartelo?» «…Lui.»). Ogni passo è un "
        "anello logico che il lettore segue nella testa: premessa → conseguenza → cosa succede dopo → dove porta → "
        "cosa dice di te. Il colpo secco e la battuta servono, ma il cuore è il ragionamento. Meglio 10-13 slide che "
        "seguono un filo che 7 slide di battute.\n"
        "- IL VALORE PIÙ FORTE collega il comportamento a una mancanza dentro chi parla: comportamento → bisogno "
        "nascosto → cosa non sa darsi da solo («te lo tieni lì perché da sola non riesci a darti il bene che ti "
        "meriti»). Così il lettore non giudica solo l'altro: si guarda dentro.\n"
        "- PRIMA IL PATHOS, POI LA SPIEGAZIONE RAZIONALE: il colpo emotivo apre, ma il post converte quando spiega "
        "il perché, il meccanismo che c'è sotto.\n"
        "- LOOP APERTI: ogni slide risponde alla domanda aperta da quella prima e ne apre un'altra (o un "
        "approfondimento che il lettore vuole vedere). Mai una slide che chiude tutto prima della fine: chi legge "
        "deve sempre avere un motivo per scorrere.\n"
        "- L'interlocutore fa obiezioni EMOTIVE, dette di pancia, come le dice la gente. Il personaggio risponde "
        "con una di queste MOSSE, variandole nel post:\n"
        + "\n".join(f"  · {n}: {d}" for n, d, _ in MOSSE) + "\n"
        "- ACCOMPAGNA IL LETTORE in una comprensione: dall'inizio alla fine capisce una cosa passo dopo passo, "
        "come in una lezione che però sembra una discussione.\n"
        "- MASSIMO 13 SLIDE di dialogo (meglio 9-12): oltre, la gente smette di scorrere.\n"
        "- FRASI COMPLETE, COME SI PARLA (Gabriele 02/01: 'Stessa idea, stessa riunione. Tu silenzio, lui "
        "\"ottima idea\". Se conta il contenuto, cos'è cambiato?' non ha senso): niente stile telegrafico senza "
        "verbi. Si scrive: 'Hai detto la stessa idea nella stessa riunione: quando l'hai detta tu nessuno ha "
        "fiatato, quando l'ha ripetuta lui tutti hanno detto \"ottima idea\". Se conta solo il contenuto, cosa è "
        "cambiato?'\n"
        "- SOLO PAROLE DETTE (Gabriele 02/01: '(…silenzio) Ok. Allora dimmi:' non si capisce): mai didascalie "
        "tra parentesi, mai '(silenzio)', '(ride)', '(pausa)'. Una battuta è UN turno di parola: se serve un "
        "silenzio o una risposta, va in un'altra slide.\n"
        "- ORDINE DI LETTURA NELLA SLIDE (Gabriele 02/01): si legge prima l'attacco in alto e poi la battuta. "
        "L'attacco è SOLO una domanda dell'altro a cui la battuta risponde. Se una battuta risponde alla slide "
        "prima, va in una slide sua.\n"
        "- PARLANO SOLO IN DUE. Mai nomi propri di altre persone («Adesso Davide…») che il lettore non conosce: "
        "se serve un terzo, si dice chi è («il tuo collega che dice sempre no»).\n"
        "- Battute max 35 parole. L'ultima slide è la verità più forte; dopo arriva la slide del manuale.\n\n"
        "IL MODO DI PENSARE DELLA PAGINA (il personaggio ragiona così):\n" + writer.guida_pagina(brand)[:6000]
        + "\n\nMANUALI (scegli quello il cui dolore è il tema; vuoto se nessuno):\n" + (elenco or "(nessuno)")
        + "\n\n" + writer.regola_genere(brand)
        + "\n\nScrivi in italiano naturale e parlato. Niente trattini lunghi, niente asterischi, niente emoji."
        + writer._rules_block(rules))


def scrivi(brand: dict, rules: list[dict], hint: str = "") -> dict:
    fatti = _storia()[-20:]
    gia = "\n".join(f"- {d.get('tema')}" for d in fatti)
    st = _prossima_struttura(fatti)
    system = _system(brand, rules)
    # 1) PROGETTO: dal manuale al dolore, alla scena, a cosa divide, al valore, al ponte
    man = _prossimo_manuale(brand, fatti)
    info = _manuali_attivi(brand).get(man) or {}
    preq = ((f"Tema chiesto da Gabriele: {hint}\nScegli il manuale che corrisponde a questo tema.\n" if hint else
             f"Manuale da vendere con questo post: {man}: {str(info.get('dolori') or info.get('nome') or '')[:600]}\n")
            + "Progetta il post PRIMA di scriverlo, come un professionista che deve far crescere la pagina e "
              "vendere: il lettore deve rivedersi, voler dire la sua, uscire con qualcosa in più, e alla fine "
              "volere il manuale senza che nessuno glielo descriva."
            + ("\nDialoghi già fatti (non ripetere):\n" + gia if gia else ""))
    try:
        piano = writer._tool_call(system, [{"type": "text", "text": preq}], PIANO_TOOL, model=config.CLAUDE_MODEL,
                                  max_tokens=1500, cache_ora=True)
    except Exception:
        log.exception("Piano del dialogo non fatto")
        piano = {"manuale": man}
    # 2) SCRITTURA con la struttura scelta dal codice
    req = ("PROGETTO DEL POST (rispettalo):\n" + "\n".join(f"- {k}: {v}" for k, v in piano.items()) + "\n\n"
           "STRUTTURA DA USARE: " + st["nome"] + "\nPERCHÉ VENDE (è questo meccanismo che devi applicare al tema "
           "nuovo, non la forma da ricopiare; adatta numero di slide e passaggi al tema):\n" + st["perche"]
           + "\nPASSAGGI:\n" + "\n".join(f"- {x}" for x in st["passi"])
           + f"\nESEMPIO ({st['fonte']}, copia il meccanismo, mai il tema né le frasi):\n{st['esempio']}\n")
    content = [{"type": "text", "text": req + writer._lezioni_scarti()}]
    d = writer._tool_call(system, content, DIALOGO_TOOL, model=config.CAPTION_MODEL, max_tokens=6000, cache_ora=True)
    # 3) GIUDIZIO e, se serve, una riscrittura
    try:
        bozza = "\n".join(f"{i}. {x.get('chi')}: {('(' + x['attacco'] + ') ') if x.get('attacco') else ''}"
                          f"{x.get('testo')}" for i, x in enumerate(d.get("slides") or [], 1))
        g = writer._tool_call(
            "Sei il miglior stratega di contenuti Instagram che fanno crescere una pagina e vendere prodotti. "
            "Giudica senza pietà questo carosello a dialogo: un 8 è un post che va virale.",
            [{"type": "text", "text": "PROGETTO:\n" + json.dumps(piano, ensure_ascii=False) + "\n\nDIALOGO:\n"
              + bozza}], GIUDIZIO_TOOL, model=config.CLAUDE_MODEL, max_tokens=2000)
        voti = {k: int(g.get(k) or 0) for k in CRITERI}
        log.info("Dialogo, voti: %s", voti)
        # 02/01 Gabriele ("non possiamo spendere 30 centesimi"): progetto e giudizio con Sonnet, scrittura con
        # Opus una volta sola; si riscrive solo se un voto è davvero basso
        if min(voti.values()) <= 5:
            content.append({"type": "text", "text": "La prima versione aveva questi voti: " + json.dumps(voti)
                            + "\nRiscrivila da capo correggendo così:\n" + g.get("correzioni", "")})
            d = writer._tool_call(system, content, DIALOGO_TOOL, model=config.CAPTION_MODEL, max_tokens=6000,
                                  cache_ora=True)
        d["_voti"] = voti
    except Exception:
        log.exception("Giudizio del dialogo non fatto")
    # 31/12 (Gabriele, dialoghi da 20 e 28 slide: "è tutto sbagliato"): oltre 13 battute si accorcia sempre
    if len(d.get("slides") or []) > 13:
        log.info("Dialogo di %s slide: lo accorcio", len(d["slides"]))
        try:
            bozza = "\n".join(f"{i}. {x.get('chi')}: {('(' + x['attacco'] + ') ') if x.get('attacco') else ''}"
                              f"{x.get('testo')}" for i, x in enumerate(d["slides"], 1))
            corto = writer._tool_call(system, content + [{"type": "text", "text":
                "Questa versione ha " + str(len(d["slides"])) + " slide: troppe, la gente smette di scorrere.\n"
                + bozza + "\n\nRiscrivila in MASSIMO 12 slide: togli i passaggi che ripetono lo stesso concetto, "
                "le domande che non portano avanti e le battute di passaggio. Tieni la prima slide col dolore, il "
                "ragionamento e la verità finale. Ogni battuta deve rispondere a quella prima e avere senso da sola."}],
                DIALOGO_TOOL, model=config.CAPTION_MODEL, max_tokens=6000)
            if 4 <= len(corto.get("slides") or []) <= 13:
                d = {**d, **corto}
        except Exception:
            log.exception("Accorciamento del dialogo non riuscito")
    if piano.get("manuale") and not d.get("manuale"):
        d["manuale"] = piano["manuale"]
    d["_piano"] = piano
    slides = [s for s in d.get("slides") or [] if (s.get("testo") or "").strip()]
    # 02/01: un attacco che non è una domanda (es. la risposta di lui alla slide prima, poi lo scheletro che
    # rilancia) si legge al contrario: diventa una slide a sé, detta dall'altro
    divise = []
    for s in slides:
        att = (s.get("attacco") or "").strip()
        if att and not att.rstrip("»”\"' ").endswith("?"):
            altro = "interlocutore" if s.get("chi") == "personaggio" else "personaggio"
            divise.append({"chi": altro, "attacco": "", "testo": att})
            s = {**s, "attacco": ""}
        divise.append(s)
    slides = divise
    # 02/01: via le didascalie tra parentesi ("(…silenzio)", "(ride)"): nei dialoghi si leggono solo le parole dette
    didascalia = re.compile(r"\s*\((?:\.{2,}|…)?\s*(?:silenzio|pausa|ride|sorride|sospira|tace|[^)]{0,25}\.{3})[^)]{0,30}\)\s*",
                            re.I)
    for s in slides:
        s["testo"] = re.sub(r"\s{2,}", " ", didascalia.sub(" ", s.get("testo") or "")).strip()
        s["attacco"] = re.sub(r"\s{2,}", " ", didascalia.sub(" ", s.get("attacco") or "")).strip()
    slides = [s for s in slides if s["testo"]]
    for s in slides:
        s["testo"] = writer.censor(writer.clean_text(s["testo"]), brand)
        s["attacco"] = writer.censor(writer.clean_text(s.get("attacco") or ""), brand)
    try:
        from . import ortografia
        testi = ortografia.correggi([s["testo"] for s in slides] + [s["attacco"] for s in slides],
                                    "battute di un dialogo")
        n = len(slides)
        for i, s in enumerate(slides):
            s["testo"], s["attacco"] = testi[i], testi[n + i]
    except Exception as e:
        log.warning("Ortografia del dialogo non controllata: %s", e)
    d["slides"] = slides
    d["_struttura"] = st["nome"]
    return d


def _prossima_struttura(fatti: list[dict]) -> dict:
    usate = [f.get("struttura") for f in fatti]
    ultima = usate[-1] if usate else None
    return sorted(STRUTTURE, key=lambda x: (usate.count(x["nome"]), x["nome"] == ultima))[0]


# ------------------------------------------------------------------ immagine

def scena(d: dict, jdir: Path) -> Image.Image | None:
    """Una sola scena per tutto il carosello: l'interlocutore a sinistra, il personaggio a destra, vicini, entrambi
    ben riconoscibili, perché ogni slide stringe l'inquadratura su chi parla."""
    from .cta_illustrata import personaggio_pagina, _descrizione_personaggio
    from .images import _openai_edit
    pers = personaggio_pagina()
    if pers is None:
        return None
    desc, scheletro = _descrizione_personaggio()
    chi = ("an elegant skeleton in a dark pinstripe suit, white shirt, tie, red rose, BLACK hat with a RED band, "
           "confident and slightly mocking" if scheletro else desc)
    altro = d.get("aspetto_interlocutore") or ("a young man" if d.get("interlocutore") == "uomo" else "a young woman")
    prompt = (
        "Create a dark, cinematic, dramatic portrait image, like a moody oil painting or a film still: deep blacks, "
        "warm side light, rich reds. TWO characters close together, both from the chest up, both faces large and "
        f"clearly visible. On the LEFT half: {altro}, looking a bit away, with a strong readable emotion. On the "
        f"RIGHT half, slightly behind and leaning towards them: the character from the reference image: {chi}, "
        "looking at them with a knowing, slightly mocking expression, as if whispering the truth to them. Fill the "
        "whole frame like a classical painting: the two faces are large and sit HIGH in the frame, between 8% and 40% of the image height (nothing of the faces below 40%); "
        "below the faces the frame continues with their necks, shoulders, chests and clothes (no empty band, no "
        "table). Vertical 4:5. No text, no letters, no logo. Everyone fully dressed, nothing "
        "suggestive. The character does not smoke unless it is the skeleton.")
    ref = pers.convert("RGB")
    r = min(1088 / ref.width, 1360 / ref.height)
    ref = ref.resize((int(ref.width * r), int(ref.height * r)), Image.LANCZOS)
    base = Image.new("RGB", (1088, 1360), (14, 10, 8))
    base.paste(ref, ((1088 - ref.width) // 2, (1360 - ref.height) // 2))
    for _ in range(2):
        try:
            img = _openai_edit(base, prompt)
        except Exception:
            log.exception("Scena del dialogo non generata")
            img = None
        if img is not None:
            img = _copri(img.convert("RGB"), (W, H))
            jdir.mkdir(parents=True, exist_ok=True)
            img.save(jdir / "scena_dialogo.jpg", "JPEG", quality=95)
            return img
    return None


def _copri(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    r = max(size[0] / img.width, size[1] / img.height)
    img = img.resize((round(img.width * r), round(img.height * r)), Image.LANCZOS)
    x, y = (img.width - size[0]) // 2, (img.height - size[1]) // 2
    return img.crop((x, y, x + size[0], y + size[1]))


def _inquadra(sc: Image.Image, chi: str, k: int) -> Image.Image:
    """31/12 (come i dialoghi di Gabriele): quando parla il personaggio si vede la scena intera; quando parla
    l'interlocutore l'inquadratura si stringe su di lui/lei (a sinistra), e l'altro resta tagliato a destra."""
    if chi == "personaggio":
        z = 1.0 + 0.03 * (k % 2)
        w, h = round(W / z), round(H / z)
        x = (W - w) // 2
    else:
        z = 1.3 + 0.04 * (k % 2)
        w, h = round(W / z), round(H / z)
        x = round(W * 0.06)
    y = 0
    return sc.crop((x, y, x + w, y + h)).resize((W, H), Image.LANCZOS)


def _font(p: Path, s: int):
    return ImageFont.truetype(str(p), s)


def _a_capo(d: ImageDraw.ImageDraw, t: str, f, larg: int) -> list[str]:
    righe, cur = [], ""
    for w in t.split():
        prova = (cur + " " + w).strip()
        if d.textlength(prova, font=f) <= larg or not cur:
            cur = prova
        else:
            righe.append(cur)
            cur = w
    if cur:
        righe.append(cur)
    return righe


def _scrivi(img: Image.Image, righe: list[str], f, x: int, y: int, a_destra: bool, interl: int) -> int:
    """Testo bianco con ombra morbida scura (come convincimi). Restituisce la y sotto l'ultima riga."""
    ombra = Image.new("L", img.size, 0)
    od = ImageDraw.Draw(ombra)
    d = ImageDraw.Draw(img)
    yy = y
    pos = []
    for r in righe:
        w = d.textlength(r, font=f)
        xx = x - w if a_destra else x
        pos.append((xx, yy, r))
        od.text((xx, yy + 3), r, font=f, fill=255)
        yy += interl
    ombra = ombra.filter(ImageFilter.GaussianBlur(9))
    nero = Image.new("RGB", img.size, (0, 0, 0))
    img.paste(nero, (0, 0), ombra.point(lambda v: min(255, int(v * 1.6))))
    d = ImageDraw.Draw(img)
    for xx, yy_, r in pos:
        d.text((xx, yy_), r, font=f, fill=(255, 255, 255))
    return yy


def _sfuma(img: Image.Image) -> Image.Image:
    """Scurisce il basso (dove va la battuta principale) e un po' l'alto a destra (l'attacco)."""
    g = Image.new("L", (1, H), 0)
    for y in range(H):
        t = y / H
        v = 0 if t < 0.44 else min(1.0, (t - 0.44) / 0.14) * 215
        g.putpixel((0, y), int(v))
    g = g.resize((W, H))
    return Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), img, g)


ROSSO_TAG = (226, 58, 62)
BEIGE_TAG = (217, 195, 160)


def _etichetta(img: Image.Image, nome: str, x: int, y: int, colore, a_destra: bool = False) -> int:
    """Nome di chi parla sopra la battuta (31/12: "non si capisce mai chi parla"): trattino colorato + nome.
    Restituisce la y sotto l'etichetta."""
    d = ImageDraw.Draw(img)
    f = _font(FONT_BB, 36)
    t = nome.upper()
    tw = d.textlength(t, font=f)
    if a_destra:
        d.text((x - tw, y), t, font=f, fill=colore)
        d.rectangle((x - tw - 40, y + 19, x - tw - 12, y + 25), fill=colore)
    else:
        d.rectangle((x, y + 19, x + 28, y + 25), fill=colore)
        d.text((x + 40, y), t, font=f, fill=colore)
    return y + 54


def nomi(d: dict, brand: dict | None = None) -> dict:
    pers = (brand or {}).get("personaggio_nome") or "Lo scheletro"
    return {"personaggio": pers, "interlocutore": "Lui" if d.get("interlocutore") == "uomo" else "Lei"}


def _scurisci(img: Image.Image, a_destra: bool) -> Image.Image:
    """Leggero velo scuro dalla parte del testo (non una fascia nera): il testo bianco resta leggibile."""
    g = Image.new("L", (W, 1), 0)
    for x in range(W):
        t = x / W if a_destra else 1 - x / W
        g.putpixel((x, 0), int(110 * max(0.0, t - 0.25) / 0.75))
    v = Image.new("L", (1, H), 0)
    for y in range(H):
        t = y / H
        v.putpixel((0, y), int(255 * (0 if t < 0.38 else min(1.0, (t - 0.38) / 0.12)) * (1 if t < 0.9 else 0.8)))
    m = Image.composite(g.resize((W, H)), Image.new("L", (W, H), 0), v.resize((W, H)))
    return Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), img, m)


def slide(sc: Image.Image, s: dict, k: int, prima: bool, nomi_: dict | None = None) -> Image.Image:
    """31/12 (Gabriele: "vedi come sono fatti meglio quelli che ti ho mandato"): come i dialoghi di Gabriele.
    La battuta sta dal lato di chi parla: interlocutore a sinistra (allineata a sinistra), personaggio a destra
    (allineata a destra), a metà altezza sopra i corpi, mai sui volti. La risposta breve dell'altro sta sopra,
    dall'altro lato. Niente nomi e niente fascia nera: si capisce chi parla da dove sta la battuta."""
    pers = s["chi"] == "personaggio"
    img = _scurisci(_inquadra(sc, s["chi"], k), pers)
    d = ImageDraw.Draw(img)
    testo = s["testo"].strip()
    larg = round(W * (0.74 if pers else 0.66))
    size = 66 if prima else (62 if len(testo) < 80 else 56 if len(testo) < 160 else 50)
    f = _font(FONT_DLG, size)
    righe = _a_capo(d, testo, f, larg)
    fa = _font(FONT_DLG, 58)
    ra = _a_capo(d, s["attacco"].strip(), fa, round(W * 0.6)) if s.get("attacco") else []
    def alto():
        return (len(ra) * 64 + 40 if ra else 0) + round(size * 1.16) * len(righe)
    while alto() > H * (0.42 if pers else 0.32) and size > 40:
        size -= 3
        f = _font(FONT_DLG, size)
        righe = _a_capo(d, testo, f, larg)
    interl = round(size * 1.16)
    # il blocco parte appena sotto i volti (che nella scena stanno sopra il 40%; con lo zoom scendono al 52%)
    # e non scende sotto l'88%
    inizio = H * (0.45 if pers else 0.56)
    y = round(max(inizio, min(inizio + H * 0.06, H * 0.88 - alto())))
    if ra:
        y = _scrivi(img, ra, fa, MARGINE if pers else W - MARGINE, y, not pers, 64) + 40
    _scrivi(img, righe, f, W - MARGINE if pers else MARGINE, y, pers, interl)
    return img


# ------------------------------------------------------------------ carosello

def make(brand: dict, rules: list[dict], recent: dict, hint: str = "") -> tuple[dict, list[Path]]:
    from . import images as _img
    _img.nuova_posa()                      # 30/12: posa del logo diversa a ogni post
    d = scrivi(brand, rules, hint)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S") + f"_{random.randint(100, 999)}"
    jdir = config.DATA_DIR / "jobs" / f"dialogo_{stamp}"
    jdir.mkdir(parents=True, exist_ok=True)
    sc = scena(d, jdir)
    if sc is None:
        raise RuntimeError("Scena del dialogo non generata (immagini non disponibili).")
    paths, slides = [], []
    for k, s in enumerate(d["slides"], 1):
        p = jdir / f"slide_{k:02d}.jpg"
        im = slide(sc, s, k, k == 1, nomi(d, brand))
        if k == 1:
            from . import images
            try:
                im = images.add_brand_mark(im, brand)
            except Exception:
                log.exception("Marchio non messo sul dialogo")
        im.convert("RGB").save(p, "JPEG", quality=95, subsampling=0)
        paths.append(p)
        voce = "Personaggio" if s["chi"] == "personaggio" else "Lui" if d.get("interlocutore") == "uomo" else "Lei"
        altro = "Lui" if voce == "Personaggio" and d.get("interlocutore") == "uomo" else \
            "Lei" if voce == "Personaggio" else "Personaggio"
        testo = (f"{altro}: {s['attacco']}\n" if s.get("attacco") else "") + f"{voce}: {s['testo']}"
        slides.append({"numero": k, "testo": testo, "testo_originale": "", "da_modificare": False, "e_cta": False,
                       "_via": "dialogo", "_canva": {"tipo": "immagine"}})
    out = {"concetto": d.get("tema", ""), "senso": d.get("tema", ""), "formato": "carosello",
           "natura": "didattico" if d.get("manuale") else "virale", "slides": slides}
    cap = writer.write_caption(out, "", brand, rules, recent)
    for k in ("slide_cta", "formato_post", "testo_slide_finale"):
        cap.pop(k, None)
    post = writer._finalize({**out, **cap})
    post["_originale"] = True
    if d.get("manuale") and writer.manuale_uscito(d["manuale"]):
        post["cta"] = {**(post.get("cta") or {}), "tipo": "manuale", "manuale": d["manuale"]}
    post["_idea"] = {"tema": d.get("tema"), "dolore": d.get("dolore"), "manuale": d.get("manuale"),
                     "formato": "dialogo", "tipo_hook": d.get("_struttura") or "dialogo",
                     "valore": (d.get("_piano") or {}).get("valore"), "voti": d.get("_voti")}
    from .pipeline import _cta_pronte
    try:
        cp = _cta_pronte(post, jdir, (W, H))
    except Exception:
        log.exception("CTA pronta non trovata per il dialogo")
        cp = None
    if cp:
        for t, sl in [x for x in cp if x]:
            sl["numero"] = len(paths) + 1
            paths.append(t)
            post["slides"].append(sl)
    try:
        f = _storia_file()
        f.write_text(json.dumps((_storia() + [{"tema": d.get("tema"), "dolore": d.get("dolore"), "struttura": d.get("_struttura"),
                                               "manuale": d.get("manuale"),
                                               "quando": stamp}])[-60:], ensure_ascii=False))
    except OSError:
        pass
    return post, paths


# ------------------------------------------------------------------ dialogo da un link (02/01)
# Gabriele 02/01: "quando c'è un dialogo semplicemente me lo fai con lo scheletro". Un post a dialogo mandato col
# link non si rifà slide per slide: si tengono le battute (già tradotte), si fa UNA scena con lo scheletro al posto
# del nostro personaggio e l'altra persona, e ogni slide stringe su chi parla, col testo dal suo lato.

E_DIALOGO_TOOL = {
    "name": "battute",
    "description": "Le battute del dialogo, divise per slide, con chi le dice",
    "input_schema": {"type": "object", "properties": {
        "interlocutore": DIALOGO_TOOL["input_schema"]["properties"]["interlocutore"],
        "aspetto_interlocutore": DIALOGO_TOOL["input_schema"]["properties"]["aspetto_interlocutore"],
        "slides": DIALOGO_TOOL["input_schema"]["properties"]["slides"]},
        "required": ["interlocutore", "aspetto_interlocutore", "slides"], "additionalProperties": False},
}


def e_dialogo(post: dict) -> bool:
    cp = post.get("chi_parla") if isinstance(post.get("chi_parla"), dict) else {}
    return cp.get("voce") == "dialogo" and len(post.get("slides") or []) > 1


def da_post(post: dict, originals: list[bytes], brand: dict, jdir: Path) -> list[Path] | None:
    """Rifà un carosello a dialogo nel nostro format: una sola immagine, scheletro al posto del nostro personaggio."""
    contenuto = [s for s in post.get("slides") or [] if not s.get("e_cta")]
    if not contenuto:
        return None
    av = post.get("avatar_su") if isinstance(post.get("avatar_su"), dict) else {}
    testi = "\n".join(f"Slide {s.get('numero')}: {s.get('testo')}" for s in contenuto)
    img = [writer._image_block(originals[int(s.get("numero") or 1) - 1], 512) for s in contenuto
           if 0 < int(s.get("numero") or 0) <= len(originals)][:10]
    req = ("Questo carosello è un dialogo tra due persone. Qui sotto ci sono le slide originali (piccole) e le "
           "battute GIÀ TRADOTTE in italiano. Dividi le battute per slide e per chi le dice.\n"
           f"Il NOSTRO personaggio (chi ha ragione, chi insegna, chi tiene il frame) è: {av.get('chi') or 'quello che dà la lezione'}: "
           "lui è 'personaggio'. L'altra persona è 'interlocutore'.\n"
           "Regole: tieni il SENSO e l'ordine delle battute tradotte, non inventare contenuti nuovi. Sistema solo "
           "l'italiano se serve: frasi complete e naturali, mai stile telegrafico, niente didascalie tra parentesi "
           "(silenzio, ride…), niente nomi. Una battuta principale per slide; se in una slide parlano tutti e due, "
           "la battuta dell'altro va in 'attacco' SOLO se è una domanda a cui la principale risponde, altrimenti "
           "fai due slide. Salta le slide finali che chiedono di seguire, commentare o salvare.\n\nBATTUTE:\n" + testi)
    try:
        d = writer._tool_call("Impagini caroselli a dialogo per la pagina Instagram " + str(brand.get("nome", "")) + ".",
                              img + [{"type": "text", "text": req}], E_DIALOGO_TOOL, model=config.CLAUDE_MODEL,
                              max_tokens=3000)
    except Exception:
        log.exception("Battute del dialogo non divise")
        return None
    slides = [s for s in d.get("slides") or [] if (s.get("testo") or "").strip()]
    for s in slides:
        s["testo"] = re.sub(r"\s+([.,;:!?])", r"\1", re.sub(r"\s*\([^)]*\)\s*", " ", s["testo"])).strip()
    if len(slides) < 2:
        return None
    sc = scena(d, jdir)
    if sc is None:
        return None
    from . import images
    paths, nuove = [], []
    for k, s in enumerate(slides, 1):
        im = slide(sc, s, k, k == 1)
        if k == 1:
            try:
                im = images.add_brand_mark(im, brand)
            except Exception:
                log.exception("Marchio non messo sul dialogo")
        p = jdir / f"dialogo_{k:02d}.jpg"
        im.convert("RGB").save(p, "JPEG", quality=95, subsampling=0)
        paths.append(p)
        voce = "Personaggio" if s["chi"] == "personaggio" else "Lui" if d.get("interlocutore") == "uomo" else "Lei"
        testo = (f"{s['attacco']}\n" if s.get("attacco") else "") + f"{voce}: {s['testo']}"
        nuove.append({"numero": k, "testo": testo, "testo_originale": "", "da_modificare": False, "e_cta": False,
                      "_via": "dialogo", "_sezione": "dialogo", "_canva": {"tipo": "immagine"}})
    post["slides"] = nuove
    log.info("Dialogo da link rifatto nel format: %s slide, una scena", len(nuove))
    return paths
