"""Bot Telegram AttraiSeduci: link di un post dei collaboratori -> post italiano pronto, più report mattutino."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from telegram import InputMediaPhoto, Update
from telegram.constants import ChatAction
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, TypeHandler, filters)

from . import analysis, archivio, config, copertina_foto, costi, crea, diagnostica, images, instagram, instagram_api, pagine, pipeline, report, storage, storie, writer

logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("attraibot")

# Elenco unico dei comandi: compare nel menu "/" di Telegram e nella guida /comandi.
# Ogni nuovo comando va aggiunto qui (la prova tests/test_comandi.py lo controlla).
COMMANDS = [
    ("Post", [
        ("comandi", "Guida a tutti i comandi", "questa guida"),
        ("crea", "Carosello originale da zero (es. /crea 2 friendzone)",
         "crea caroselli nuovi nello stile AttraiSeduci: /crea, /crea 3, /crea segnali di disinteresse"),
        ("storie", "Storie: temi proposti o su un tema (es. /storie vendita gelosia)",
         "/storie propone 6 temi; /storie 3 crea il tema 3; /storie <tema> o /storie didattica|vendita|domande <tema>; "
         "struttura a scelta: /storie vendita pas|bab|epifania|mito <tema>, /storie scqa|ciclo <tema> (altrimenti a rotazione); lancio di un manuale: /storie lancio <manuale> <fase> (annuncio, lavori, data, vigilia, uscita), es. /storie lancio narcisista vigilia domani alle 15"),
        ("manuali", "Manuali della pagina: in vendita e in arrivo",
         "/manuali mostra i manuali della pagina; /manuali attiva <id> quando un manuale esce (da lì descrizioni, CTA "
         "e storie lo propongono); /manuali disattiva <id>"),
        ("analizzareel", "Studia i reel più visti di una pagina",
         "/analizzareel diventa_semidio: hook, struttura, ritmo, chiusure e format da provare"),
        ("raccogli", "Scarica gli ultimi caroselli di una pagina per farli studiare a Claude",
         "/raccogli @convincimii 15: slide, descrizioni e numeri finiscono su GitHub (solo studio, niente post)"),
        ("copione", "Da un reel a un nostro copione di 60 secondi",
         "/copione <link del reel> (oppure rispondi con /copione a un video mandato qui): stesso senso "
         "dell'originale, tono AttraiSeduci con lo scheletro. Dopo il link puoi aggiungere una richiesta"),
        ("citazione", "Storia-citazione con il nostro personaggio",
         "/citazione o /citazione 3: scena illustrata con lo scheletro al posto dell'autore e la citazione. /citazione <frase>: con la tua frase (anche in inglese)"),
        ("aggiornacta", "Mette le CTA approvate sui post vecchi dell'archivio",
         "/aggiornacta: mostra quanti post non pubblicati hanno ancora una CTA vecchia (fatti prima del 13/12); "
         "/aggiornacta vai: rifà la loro slide CTA con le CTA approvate del manuale, su 1 o 2 slide"),
        ("schemivideo", "Schemi di copione dai migliori comunicatori",
         "/schemivideo: mette insieme le analisi fatte con /analizzareel (theianchristianson, kallawaymarketing, "
         "marcushullaster, gentlerainman, rick_avenali o altri) in schemi di copione fissi per i video col volto"),
        ("video", "Copione per un video col volto",
         "/video o /video <tema>: copione per un video col volto, con uno schema diverso a ogni video; "
         "/video 3 <tema> usa lo schema numero 3"),
        ("pose", "Pose del personaggio per il logo dei post",
         "/pose: crea 6 pose nuove del personaggio per il logo (una volta sola, circa 20 centesimi); ogni post ne usa "
         "una diversa. /pose elenco le mostra, /pose togli 3 toglie la numero 3"),
        ("dialogo", "Carosello a dialogo (personaggio contro un mito)",
         "/dialogo o /dialogo <tema>: carosello a dialogo come convincimi, il personaggio della pagina smonta un mito a "
         "domande, una sola scena per tutte le slide, alla fine la CTA pronta del manuale giusto"),
        ("frase", "Post-frase con il nostro personaggio dai tuoi testi",
         "/frase seguito dalle tue frasi: ogni frase (separate da una riga vuota) diventa un post 4:5 elegante, la frase "
         "sulla scena con il personaggio della pagina. Le *parole tra asterischi* vengono colorate. Circa 3 centesimi a post"),
        ("fontfrase", "Carattere delle frasi (M, A, B, C, D)",
         "/fontfrase M (cartiglio come le citazioni), A (Playfair), B (Cinzel), C (Bebas Neue), D (Cormorant): il carattere delle frasi con lo scheletro"),
        ("spiega", "Carosello: la frase con lo scheletro + slide che la spiegano",
         "/spiega seguito da una frase: prima slide la frase sulla scena con il personaggio (stile elegante), poi le "
         "slide che la spiegano nello stile dei nostri caroselli, in fondo la CTA approvata con lo scheletro"),
        ("reel", "Reel-frase 9:16 (fascia nera + dipinto) dai tuoi testi",
         "/reel seguito dalle frasi: stesso funzionamento di /frase, ma nel formato dei reel: fascia nera con la frase "
         "bianca in alto e sotto un dipinto scuro con il personaggio della pagina"),
        ("copertina", "Copertina di un manuale in stile AttraiSeduci",
         "/copertina perche-lei-ti-ha-lasciato: 2 proposte con lo scheletro (circa 2 minuti). Per usarne una, rimandamela "
         "con didascalia \"copertina perche-lei-ti-ha-lasciato\": la uso nei post di questa pagina"),
        ("temistorie", "I migliori temi per le storie",
         "/temistorie: 8 temi presi da quello che rende di più sulla pagina; poi /storie 3, o /storie 1 4 6 per più insieme"),
        ("riserva", "Foto di riserva per i post",
         "/riserva e poi manda le foto tutte insieme: le usa al posto dell'immagine quando OpenAI rifiuta una slide"),
        ("sfondi", "Foto di sfondo delle storie di questa pagina",
         "/sfondi (o anche solo \"sfondi\") e poi manda le foto senza didascalia, non vengono lette come post "
         "(/sfondi fine per chiudere); oppure foto con "
         "didascalia \"sfondo\" (categoria scelta dal bot) o \"sfondo distante\" / sicura / elegante / primo piano / complice"),
        ("strutture", "Le 6 strutture delle storie e le ultime serie fatte",
         "/strutture mostra le 6 strutture, quale tocca a rotazione e le ultime serie; /strutture pas il dettaglio di una"),
        ("risposta", "Risposta a un box domanda (o manda la foto con scritto risposta)",
         "/risposta <domanda>, oppure manda lo screenshot della domanda con didascalia \"risposta\""),
        ("report", "Post migliori dei collaboratori, adesso",
         "lancia subito il report del mattino con i post che stanno andando meglio"),
        ("altri", "Altri post dalla classifica", "i post successivi del report, se vuoi sceglierne altri"),
    ]),
    ("Regole", [
        ("regole", "Le regole fisse che hai dato", "elenco numerato delle regole scritte con \"regola: ...\""),
        ("togli", "Togli una regola (es. /togli 3)", "cancella la regola con quel numero"),
    ]),
    ("Studio della pagina", [
        ("analizza", "Rifai subito lo studio (lo fa già da solo ogni notte)",
         "il bot studia da solo ogni notte i tuoi post, le descrizioni e le slide CTA; usalo solo per averlo subito"),
        ("stile", "Cosa ha imparato il bot (anche quali CTA convertono)", "guida di stile, testi CTA e quali CTA portano davvero clic e follow, con il perché"),
        ("studio", "Perché i post sono andati", "post per post: perché sono andati i post di competitor, collaboratori e nostri, più temi, hook e strutture vincenti (lo studio della nicchia arriva da solo ogni settimana)"),
        ("statistiche", "Numeri veri degli ultimi post", "copertura, salvataggi, condivisioni, clic (serve Meta)"),
        ("pagine", "Collaboratori e competitor", "le pagine dei collaboratori (report) e dei competitor (studio)"),
        ("aggiungicollaboratori", "Aggiungi collaboratori (es. /aggiungicollaboratori @pagina1 @pagina2)",
         "pagine autorizzate: entrano nel report del mattino (vale anche /aggiungi)"),
        ("studia", "Aggiungi un competitor da studiare", "solo per imparare temi, hook, strutture e CTA: mai nel report"),
        ("toglicollaboratori", "Togli collaboratori (es. /toglicollaboratori @pagina1 @pagina2)",
         "escono dal report e dallo studio (vale anche /rimuovi)"),
        ("migliori", "Classifica dei collaboratori (es. /migliori 15)",
         "classifica i collaboratori di questa pagina in base ai post già letti; /migliori 15 tiene solo i 15 migliori"),
    ]),
    ("Controllo", [
        ("diagnosi", "Manda subito a Claude gli errori (di solito non serve)",
         "gli errori e le segnalazioni partono già da soli; usalo solo per mandarli di nuovo"),
        ("id", "Il tuo ID Telegram", "serve per dare accesso al bot a un'altra persona"),
        ("collega", "Collega questo gruppo a una pagina (es. /collega reset)",
         "da scrivere dentro il gruppo di una pagina: da lì in poi report, post, logo, tono e CTA sono di quella pagina"),
        ("pagina", "Su quale pagina stai lavorando", "mostra la pagina di questa chat e le pagine disponibili"),
        ("costi", "Quanto sta spendendo il bot (Claude e OpenAI)", "spesa di oggi e di ieri divisa per passaggio, e gli ultimi 7 giorni"),
        ("voti", "Quanti post pubblichi e quanti butti", "dai tasti 👍/👎 sotto i post: scarti per pagina, motivi e costo vero di un post buono (/voti 7 = ultima settimana)"),
        ("tetto", "Tetto di spesa del bot al giorno (es. /tetto 8)",
         "oltre il tetto il bot si ferma fino al giorno dopo; all'80% ti avvisa. /tetto da solo mostra quello attuale"),
    ]),
]

HELP = (
    "GUIDA RAPIDA (quello che ti serve ogni giorno)\n"
    "1. Alle 8 ti arriva il report con i post migliori dei collaboratori: mandami i link che ti piacciono.\n"
    "2. I caroselli da zero li fa solo quando li chiedi con /crea.\n"
    "3. Per correggere qualcosa rispondi al post: \"slide 3 più corta\", \"rifai la CTA con la casella\".\n"
    "   Le correzioni usano il modello più economico. Se il risultato non ti basta, scrivi \"livello medio: ...\"\n"
    "   o \"livello alto: ...\" (es. \"livello alto: riscrivi la descrizione più forte\").\n"
    "4. Se una slide è sbagliata: rispondi alla slide con \"segnala: ...\" e Claude la corregge.\n"
    "Tutto il resto (studio della pagina, trend, correzioni) il bot lo fa da solo di notte.\n\n"
    "PAGINE SEPARATE\n"
    "Ogni pagina ha il suo gruppo Telegram (crealo, aggiungi il bot come amministratore e scrivi lì "
    "/collega reset, /collega pensatore, /collega amore, /collega ascesa, /collega attrai). In quel gruppo report, caroselli, "
    "studio, collaboratori (/aggiungi), logo, tono e CTA sono solo di quella pagina. Nel gruppo il bot "
    "risponde solo ai link, ai comandi e a chi risponde a un suo messaggio. /pagina ti dice dove sei.\n\n"
    "COSA PUOI FARE\n\n"
    "• Mandami il link di un post dei collaboratori: te lo restituisco pronto per AttraiSeduci "
    "(slide in italiano, logo, descrizione e CTA). Puoi mandare più link insieme.\n"
    "• Se Instagram blocca il link, mandami le slide come album (meglio come File) con la descrizione originale.\n"
    "• Per modificare un post rispondi ai suoi messaggi con cosa cambiare, es. \"slide 2 più corta\", "
    "\"cambia l'hook\", \"metti CTA al manuale Potere Sociale\", \"rifai la grafica della slide 4\".\n"
    "• regola: ...  → una regola fissa che il bot segue sempre.\n"
    "• segnala: ...  (rispondendo alla slide sbagliata) → il post parte subito verso Claude, che lo corregge "
    "e lo aggiunge alle prove fisse.\n"
    "• Slide CTA finale tua: mandami l'immagine con didascalia \"cta segui\" (o \"cta friendzone\"...).\n"
    "• Recensioni dei clienti: mandami le foto o gli screenshot con didascalia \"recensione\" (o \"recensione reset\" per un'altra pagina): finiscono nell'archivio, sezione Recensioni.\n\n"
    "COMANDI (toccali per usarli, oppure scrivi / per il menu)\n"
    + "\n".join(f"\n{group.upper()}\n" + "\n".join(f"/{c} – {long}" for c, _short, long in cmds)
                for group, cmds in COMMANDS)
)


# ---------------------------------------------------------------- accesso

async def _authorized(update: Update) -> bool:
    user = update.effective_user
    if user and (user.id in config.ALLOWED_USER_IDS or user.id in _autorizzati()):
        return True
    msg = update.effective_message
    log.info("Messaggio ignorato: utente %s non autorizzato (chat %s)", user.id if user else None,
             update.effective_chat.id if update.effective_chat else None)
    # admin "anonimo" in un gruppo: Telegram nasconde chi scrive e il bot non sa che sei tu (02/12)
    if msg and (getattr(msg, "sender_chat", None) is not None or (user and user.id == 1087968824)):
        try:
            await msg.reply_text("Stai scrivendo come amministratore anonimo, quindi non so chi sei e non posso "
                                 "lavorare. Nelle impostazioni del gruppo → Amministratori → te stesso, togli "
                                 "\"Rimani anonimo\", poi rimanda il link.")
        except Exception:
            pass
        return False
    if update.effective_message and (not update.effective_chat or update.effective_chat.type == "private"):
        await update.effective_message.reply_text(
            f"Questo bot è privato. Il tuo ID Telegram è {user.id if user else '?'}: "
            "aggiungilo alla variabile ALLOWED_USER_IDS su Render per avere accesso."
        )
    return False


# ---------------------------------------------------------------- /autorizza (Gabriele 02/12)
# Chi può usare il bot oltre a ALLOWED_USER_IDS di Render: lo decide SOLO Gabriele, dal bot.
PROPRIETARIO = int(os.getenv("OWNER_ID", "819651958") or 819651958)


def _autorizzati_file() -> Path:
    return pagine._base_data() / "autorizzati.json"


def _autorizzati() -> set[int]:
    try:
        return {int(x) for x in json.loads(_autorizzati_file().read_text(encoding="utf-8"))}
    except Exception:
        return set()


def _salva_autorizzati(ids: set[int]) -> None:
    _autorizzati_file().parent.mkdir(parents=True, exist_ok=True)
    _autorizzati_file().write_text(json.dumps(sorted(ids)), encoding="utf-8")


async def cmd_autorizza(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/autorizza <id> · /togli <id> · /autorizzati — solo il proprietario."""
    msg = update.effective_message
    user = update.effective_user
    if not user or user.id != PROPRIETARIO:
        if user and user.id in config.ALLOWED_USER_IDS:
            await msg.reply_text("Solo Gabriele può decidere chi usa il bot.")
        return
    cmd = (msg.text or "").split()[0].lstrip("/").split("@")[0].lower()
    ids = _autorizzati()
    if cmd == "autorizzati":
        righe = [f"• {i} (da Render)" for i in sorted(config.ALLOWED_USER_IDS)] + [f"• {i}" for i in sorted(ids)]
        await msg.reply_text("Possono usare il bot:\n" + "\n".join(righe))
        return
    nums = [int(a) for a in context.args if a.lstrip("-").isdigit()]
    if not nums:
        await msg.reply_text(f"Scrivi l'ID dopo il comando, es. /{cmd} 5301786668")
        return
    if cmd == "autorizza":
        ids |= set(nums)
        _salva_autorizzati(ids)
        await msg.reply_text("Fatto: " + ", ".join(map(str, nums)) + " ora può usare il bot (link, comandi, gruppi).")
    else:
        da_render = [n for n in nums if n in config.ALLOWED_USER_IDS]
        ids -= set(nums)
        _salva_autorizzati(ids)
        testo = "Fatto: " + ", ".join(map(str, nums)) + " non può più usare il bot."
        if da_render:
            testo += (" Attenzione: " + ", ".join(map(str, da_render)) + " è nella lista di Render, va tolto da lì "
                      "(Environment → ALLOWED_USER_IDS).")
        await msg.reply_text(testo)
    log.info("Autorizzati aggiornati da %s: %s", user.id, sorted(_autorizzati()))


async def _set_page(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Prima di tutto: la pagina su cui si lavora è quella del gruppo (o AttraiSeduci in chat privata)."""
    chat = update.effective_chat
    log.info("Messaggio ricevuto da chat %s", chat.id if chat else None)
    pagine.imposta(pagine.di_chat(chat.id if chat else None))


def _nome(slug: str) -> str:
    try:
        import yaml
        return (yaml.safe_load(pagine.brand_file(slug).read_text(encoding="utf-8")) or {}).get("nome") or slug
    except Exception:
        return slug


async def cmd_collega(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    chat = update.effective_chat
    disponibili = ", ".join(_nome(s_) for s_ in pagine.elenco())
    if chat.type == "private":
        await update.effective_message.reply_text(
            "Questo comando va scritto dentro il gruppo della pagina, non qui. La chat privata resta per "
            f"{_nome(pagine.PRINCIPALE)}.\nPagine disponibili: {disponibili}")
        return
    slug = pagine.trova(" ".join(context.args))
    if not slug:
        await update.effective_message.reply_text(
            f"Quale pagina? Scrivi per esempio /collega reset\nPagine disponibili: {disponibili}")
        return
    pagine.collega(chat.id, slug)
    pagine.imposta(slug)
    b = writer.load_brand()
    await update.effective_message.reply_text(
        f"✅ Questo gruppo ora è {b['nome']}.\nQui arrivano il suo report del mattino, i caroselli da zero e lo "
        f"studio; i link che mandi qui li preparo con logo, tono e CTA di {b['nome']}.\n"
        f"Collaboratori di {b['nome']}: {', '.join('@' + h for h in b.get('pagine_monitorate') or []) or 'nessuno (aggiungili con /aggiungi @pagina)'}\n\n"
        "Importante: perché io legga i link che mandate, rendimi amministratore del gruppo.")


async def cmd_costi(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    from bot import costi, valutazioni
    await update.effective_message.reply_text(costi.riepilogo() + "\n\n" + valutazioni.riepilogo(30))


async def on_voto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Tasti 👍/👎 sotto i post (Gabriele 25/12)."""
    q = update.callback_query
    user = update.effective_user
    if not user or (user.id not in config.ALLOWED_USER_IDS and user.id not in _autorizzati()):
        await q.answer()
        return
    from bot import valutazioni
    try:
        _, job, azione, *resto = (q.data or "").split(":")
        job_id = int(job)
    except Exception:
        await q.answer()
        return
    pagina = pagine.corrente()
    if azione == "su":
        valutazioni.registra(job_id, pagina, "su")
        await q.answer("Segnato: lo pubblichi 👍")
        stato = "su"
    elif azione == "giu":
        await q.answer("Perché lo butti?")
        stato = "giu"
    elif azione == "m" and resto:
        valutazioni.registra(job_id, pagina, "giu", resto[0])
        await q.answer("Segnato, grazie: mi serve per capire cosa correggere.")
        stato = "giu:" + resto[0]
    else:
        await q.answer()
        return
    try:
        await q.edit_message_reply_markup(reply_markup=valutazioni.tastiera(job_id, stato))
    except Exception:
        log.exception("Tasti del voto non aggiornati")


async def cmd_voti(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/voti [giorni]: quanti post pubblichi e quanti butti, perché, e quanto costa davvero un post buono."""
    if not await _authorized(update):
        return
    from bot import valutazioni
    giorni = next((int(a) for a in context.args if a.isdigit()), 30)
    await update.effective_message.reply_text(valutazioni.riepilogo(giorni))


async def cmd_tetto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    from bot import costi
    arg = (context.args[0] if context.args else "").replace("€", "").replace(",", ".")
    if arg:
        try:
            v = float(arg)
            assert 0 < v <= 200
        except Exception:
            await update.effective_message.reply_text("Scrivi un numero in euro, es. /tetto 8")
            return
        costi.imposta_tetto(v)
    await update.effective_message.reply_text(
        f"Tetto di spesa del bot (Claude + OpenAI): {costi.tetto():.2f} € al giorno. Oggi spesi {costi.speso_oggi():.2f} €.\n"
        "All'80% ti avviso, al 100% il bot si ferma fino a domani.")


async def cmd_pagina(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    cur = pagine.corrente()
    righe = [f"Qui stai lavorando su: {_nome(cur)}", "", "Pagine e gruppi:"]
    for s_ in pagine.elenco():
        g = pagine.gruppo_di(s_)
        righe.append(f"• {_nome(s_)}: " + ("gruppo collegato" if g else
                                          ("chat privata" if s_ == pagine.PRINCIPALE else "nessun gruppo (crealo e scrivi /collega)")))
    await update.effective_message.reply_text("\n".join(righe))


# ---------------------------------------------------------------- comandi

async def _manda_lungo(msg, testo: str, limite: int = 3900):
    """Telegram rifiuta i messaggi oltre 4096 caratteri: si spezza ai capoversi (8/11: /comandi non rispondeva più)."""
    pezzi, cur = [], ""
    for riga in testo.split("\n"):
        if len(cur) + len(riga) + 1 > limite and cur:
            pezzi.append(cur)
            cur = ""
        cur += riga + "\n"
    if cur.strip():
        pezzi.append(cur)
    for p in pezzi:
        await msg.reply_text(p.rstrip())


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await _authorized(update):
        await _manda_lungo(update.effective_message, HELP)


async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(f"Il tuo ID Telegram è {update.effective_user.id}")


async def cmd_coda(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/coda: i link bloccati da Instagram in attesa. /coda riprova: li riprova subito. /coda svuota: li toglie."""
    if not await _authorized(update):
        return
    arg = " ".join(context.args or []).strip().lower()
    if arg == "svuota":
        _coda_ig_scrivi([])
        await update.effective_message.reply_text("Coda svuotata.")
        return
    coda = _coda_ig_leggi()
    if not coda:
        await update.effective_message.reply_text("Nessun link in attesa: Instagram non ne ha bloccato nessuno.")
        return
    righe = "\n".join(f"{i}. {c['url']}" for i, c in enumerate(coda, 1))
    if arg == "riprova":
        await update.effective_message.reply_text(f"Riprovo adesso {len(coda)} link:\n{righe}")
        context.application.create_task(_svuota_coda_instagram(context))
        return
    await update.effective_message.reply_text(
        f"Link in attesa perché Instagram ne bloccava la lettura ({len(coda)}):\n{righe}\n\n"
        "Li riprovo da solo ogni 30 minuti e appena il bot riparte. /coda riprova per tentare subito, "
        "/coda svuota per toglierli.")


async def cmd_regole(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    rules = storage.list_rules()
    if not rules:
        await update.effective_message.reply_text("Nessuna regola fissa. Aggiungila scrivendo: regola: ...")
        return
    await update.effective_message.reply_text("\n".join(f"{r['id']}. {r['text']}" for r in rules))


async def cmd_togli(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text("Scrivi il numero della regola, es. /togli 3")
        return
    ok = storage.remove_rule(int(context.args[0]))
    await update.effective_message.reply_text("Regola tolta." if ok else "Non trovo quella regola.")


def _handles(args: list[str]) -> list[str]:
    import re as _re
    out = []
    for a in args:
        m = _re.search(r"(?:instagram\.com/)?@?([A-Za-z0-9._]{2,30})/?$", a.strip().rstrip("/"))
        if m:
            out.append(m.group(1).lower())
    return out


async def cmd_pagine(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    brand = writer.load_brand()
    own = (brand.get("handle") or "").lower()
    pages = [h for h in brand.get("pagine_monitorate") or [] if h and h != own]
    study = [h for h in brand.get("pagine_studio") or [] if h]
    cfg = brand.get("report") or {}
    text = ("COLLABORATORI (report del mattino, post da ripubblicare):\n"
            + ("\n".join(f"@{h}" for h in pages) or "nessuna")
            + "\n\nCOMPETITOR DA STUDIARE (solo per imparare, mai nel report):\n"
            + ("\n".join(f"@{h}" for h in study) or "nessuna")
            + f"\n\nReport ogni giorno alle {cfg.get('ora', '08:00')}, ultime {cfg.get('finestra_ore', 48)} ore."
            + "\n\nPer cambiare: /aggiungi @pagina (collaboratore), /studia @pagina (competitor), /rimuovi @pagina")
    await update.effective_message.reply_text(text)


async def _change_pages(update, context, kind: str):
    if not await _authorized(update):
        return
    hs = _handles(context.args or [])
    if not hs:
        esempio = {"monitorate": "/aggiungicollaboratori @pagina", "studio": "/studia @pagina", "rimosse": "/toglicollaboratori @pagina"}[kind]
        await update.effective_message.reply_text(f"Scrivi il nome della pagina, es. {esempio} (anche più di una).")
        return
    ch = writer.load_page_changes()
    for k in ("monitorate", "studio", "rimosse"):
        ch[k] = [h for h in ch.get(k) or [] if h not in hs]
    if kind != "rimosse":
        ch[kind] = list(dict.fromkeys((ch.get(kind) or []) + hs))
    else:
        ch["rimosse"] = list(dict.fromkeys((ch.get("rimosse") or []) + hs))
    writer.save_page_changes(ch)
    nomi = ", ".join("@" + h for h in hs)
    msg = {"monitorate": f"Aggiunti ai collaboratori: {nomi}. Da domattina sono nel report.",
           "studio": f"Aggiunti ai competitor da studiare: {nomi}. Entrano nel prossimo studio settimanale "
                     "(temi, hook, strutture, CTA); i loro post non finiscono mai nel report.",
           "rimosse": f"Tolti: {nomi}."}[kind]
    await update.effective_message.reply_text(msg)


def _classifica_collaboratori(brand: dict) -> list[tuple[str, float, int]]:
    """Collaboratori della pagina in ordine di forza: rendimento tipico (mediana di like + commenti) dei post già
    letti da tutti i report, di tutte le nostre pagine (un collaboratore in comune conta gli stessi post)."""
    import statistics
    tutti: dict = {}
    cur = pagine.corrente()
    for slug in pagine.elenco():
        pagine.imposta(slug)
        for o, vals in storage.owner_stats().items():
            tutti.setdefault(o, []).extend(vals)
    pagine.imposta(cur)
    own = (brand.get("handle") or "").lower()
    out = []
    for h in brand.get("pagine_monitorate") or []:
        h = h.lower()
        if h == own:
            continue
        vals = tutti.get(h) or []
        out.append((h, statistics.median(vals) if vals else -1.0, len(vals)))
    return sorted(out, key=lambda r: -r[1])


async def cmd_migliori(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/migliori -> classifica dei collaboratori di questa pagina; /migliori 15 -> tiene solo i primi 15."""
    if not await _authorized(update):
        return
    brand = writer.load_brand()
    cl = _classifica_collaboratori(brand)
    n = next((int(a) for a in context.args or [] if a.isdigit()), 0)
    if not cl:
        await update.effective_message.reply_text("Questa pagina non ha collaboratori.")
        return
    if n <= 0:
        righe = [f"{i}. @{h} · " + (f"{med:,.0f} interazioni tipiche ({k} post letti)".replace(",", ".") if k else "nessun dato")
                 for i, (h, med, k) in enumerate(cl, 1)]
        testo = (f"Collaboratori di {brand['nome']} dal più forte ({len(cl)}):\n" + "\n".join(righe)
                 + "\n\nPer tenere solo i migliori scrivi per esempio /migliori 15 (gli altri si tolgono dal report; "
                   "puoi rimetterli con /aggiungi).")
        for k in range(0, len(testo), 3800):
            await update.effective_message.reply_text(testo[k:k + 3800])
        return
    via = [h for h, _, _ in cl[n:]]
    ch = writer.load_page_changes()
    ch["monitorate"] = [h for h in ch.get("monitorate") or [] if h not in via]
    ch["rimosse"] = list(dict.fromkeys((ch.get("rimosse") or []) + via))
    writer.save_page_changes(ch)
    senza = [h for h, _, k in cl[:n] if not k]
    await update.effective_message.reply_text(
        f"Fatto: {brand['nome']} ora tiene i {min(n, len(cl))} collaboratori più forti: "
        + ", ".join("@" + h for h, _, _ in cl[:n]) + f".\nTolti dal report: {len(via)}."
        + (f"\nAttenzione: di {', '.join('@' + h for h in senza)} non ho ancora numeri." if senza else ""))


async def cmd_aggiungi(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _change_pages(update, context, "monitorate")


async def cmd_studia(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _change_pages(update, context, "studio")


async def cmd_rimuovi(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _change_pages(update, context, "rimosse")


async def cmd_analizza(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    msg = update.effective_message
    status = await msg.reply_text("Studio i post di AttraiSeduci: leggo gli ultimi 80 e confronto i migliori con i peggiori…")

    async def go():
        try:
            style = await asyncio.to_thread(analysis.run_analysis, writer.load_brand())
            cta_txt = "\n".join(f"• {c['rendimento']}x · {c['testo'][:140]}" for c in style.get("cta_migliori", [])[:5])
            slides_txt = ", ".join(style.get("slide_cta", {}).keys()) or (
                "nessuna trovata" + (f" ({style['slide_cta_motivo']})" if style.get("slide_cta_motivo") else ""))
            await status.edit_text(
                f"Studio fatto su {style['post_analizzati']} post. Da ora scrivo le descrizioni con questa guida "
                f"e {len(style['esempi'])} esempi tuoi:\n\n{style['guida']}"[:2500]
                + f"\n\nCTA che rendono di più:\n{cta_txt or '(nessuna)'}"
                + f"\n\n{style.get('lezioni_cta', '')}"[:800]
                + f"\n\nSlide CTA prese dai tuoi caroselli: {slides_txt}. Testi CTA letti dalle slide: "
                  f"{len(style.get('testi_slide_cta') or [])} (li vedi con /stile).")
        except instagram.InstagramError as e:
            await status.edit_text(str(e))
        except Exception:
            log.exception("Analisi fallita")
            await status.edit_text("Lo studio della pagina non è riuscito. Riprova tra qualche minuto.")

    context.application.create_task(go())


async def cmd_stile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    style = writer.load_style()
    if not style:
        await update.effective_message.reply_text("Non ho ancora studiato la pagina: lancia /analizza.")
        return
    await update.effective_message.reply_text(
        f"Guida di stile del {style.get('creato', '')[:10]} ({style.get('post_analizzati')} post, "
        f"{len(style.get('esempi', []))} esempi):\n\n{style.get('guida', '')}"[:4000])
    testi = style.get("testi_slide_cta") or []
    righe = "\n\n".join(f"{i}. [{t['tipo']}{' ' + t['manuale'] if t.get('manuale') else ''}]\n{t['testo']}"
                         for i, t in enumerate(testi, 1))
    await update.effective_message.reply_text(
        (f"Testi delle tue slide CTA che uso a fine post ({len(testi)}):\n\n{righe}" if testi else
         "Non ho ancora letto i testi delle tue slide CTA: lancia /analizza.")[:4000])
    st = style.get("cta_studio") or {}
    if st.get("lezioni"):
        schemi = "\n".join(f"• {x}" for x in st.get("schemi_aggancio") or [])
        await update.effective_message.reply_text(
            (f"Come {', '.join('@' + p for p in st.get('pagine') or [])} collegano la CTA al post "
             f"({st.get('post_studiati')} caroselli, {st.get('creato', '')[:10]}):\n\n{st['lezioni']}"
             + (f"\n\nSchemi di aggancio:\n{schemi}" if schemi else ""))[:4000])
    conv_txt = analysis.report_cta(style.get("cta_conversioni") or {})
    await update.effective_message.reply_text(
        conv_txt[:4000] if conv_txt else
        "Conversioni delle CTA: non ho ancora le statistiche vere di Instagram (clic sul link e follow). "
        "Appena /statistiche funziona, al prossimo studio te le mostro qui e nel riepilogo del lunedì.")


async def _send_studio(bot, chat_ids: list[int], sv: dict) -> None:
    """Manda lo studio post per post: perché i post di competitor, collaboratori e nostri sono andati (o no)."""
    parti = analysis.schede_studio(sv)
    if not parti:
        return
    testa = (f"🧠 STUDIO DELLA NICCHIA ({len(sv.get('caroselli') or [])} post analizzati, {str(sv.get('creato', ''))[:10]})\n"
             "Per ogni post: perché è andato, dolore, gancio, struttura, formato e cosa ci portiamo a casa noi.")
    msgs, cur = [], testa
    for p_ in parti:
        if len(cur) + len(p_) + 2 > 3800:
            msgs.append(cur)
            cur = ""
        cur += ("\n\n" if cur else "") + p_
    msgs.append(cur)
    for c in chat_ids:
        for m in msgs:
            try:
                await bot.send_message(c, m, disable_web_page_preview=True)
            except Exception as e:
                log.warning("Invio studio a %s fallito: %s", c, e)


async def cmd_studio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Cosa ha imparato il bot dai caroselli virali: temi, hook, strutture, formati, regole."""
    if not await _authorized(update):
        return
    sv = writer.load_style().get("studio_virali") or {}
    if not sv.get("regole"):
        await update.effective_message.reply_text(
            "Lo studio dei caroselli virali non è ancora pronto: si fa da solo ogni settimana durante la notte.")
        return
    lista = lambda xs: "\n".join(f"• {x}" for x in xs or [])
    parti = [
        f"Studio dei caroselli virali ({len(sv.get('caroselli') or [])} caroselli di "
        f"{', '.join('@' + p for p in sv.get('pagine') or [])}, {sv.get('creato', '')[:10]})",
        "TEMI CHE RENDONO DI PIÙ\n" + lista(sv.get("temi")),
        "HOOK VINCENTI\n" + lista(sv.get("hook")),
        "STRUTTURE VINCENTI\n" + lista(sv.get("strutture")),
        "FORMATI\n" + (sv.get("formati") or ""),
        "REGOLE\n" + (sv.get("regole") or ""),
    ]
    from . import memoria
    t = memoria.trends()
    if t.get("post_in_memoria"):
        lst = lambda xs: "\n".join(f"• {x}" for x in xs) or "• (ancora pochi dati)"
        parti.append(
            f"TREND (memoria di {t['post_in_memoria']} caroselli studiati)\n"
            f"Formati in crescita:\n{lst(t.get('formati_in_crescita'))}\n"
            f"Temi in crescita:\n{lst(t.get('temi_in_crescita'))}\n"
            f"Cosa spinge i virali: {', '.join(t.get('cosa_spinge') or []) or '-'}\n\n"
            f"I NOSTRI POST\nFormati che rendono:\n{lst(t.get('nostri_formati_migliori'))}\n"
            f"Da non riproporre:\n{lst(t.get('nostri_formati_peggiori'))}\n"
            f"Perché no:\n{lst(t.get('perche_no'))}")
    for p_ in parti:
        await update.effective_message.reply_text(p_[:4000])
    await _send_studio(context.bot, [update.effective_chat.id], sv)


async def cmd_statistiche(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    if not instagram_api.enabled():
        await update.effective_message.reply_text("Le statistiche di Instagram non sono collegate: manca INSTAGRAM_TOKEN su Render.")
        return
    msg = await update.effective_message.reply_text("Leggo le statistiche degli ultimi post…")
    try:
        acc = await asyncio.to_thread(instagram_api.account)
        media = await asyncio.to_thread(instagram_api.recent_media, 8)
        righe = [f"@{acc.get('username')} · {acc.get('followers_count')} follower\n"]
        for m in media:
            st = await asyncio.to_thread(instagram_api.media_insights, m["id"])
            cap = " ".join((m.get("caption") or "").split())[:50]
            righe.append(f"{m['timestamp'][:10]} · {cap}…\n  copertura {st.get('reach', '-')} · salvati {st.get('saved', '-')} · "
                         f"condivisi {st.get('shares', '-')} · follow {st.get('follows', '-')} · clic link {st.get('clic_link', '-')}")
        await msg.edit_text("\n".join(righe)[:4000])
    except Exception as e:
        log.exception("Statistiche Instagram")
        await msg.edit_text(f"Non riesco a leggere le statistiche: {str(e)[:300]}")


async def cmd_altri(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    context.application.create_task(report.run_more(context.bot, [update.effective_chat.id]))


async def cmd_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    context.application.create_task(report.run_report(context.bot, [update.effective_chat.id]))


async def _crea_one(bot, chat_id: int, user_id: int, hint: str, label: str = "") -> None:
    status = await bot.send_message(chat_id, f"Creo un carosello da zero{label}…")
    work = storage.start_work(chat_id, "crea " + hint)
    try:
        brand = writer.load_brand()
        post, paths = await asyncio.to_thread(crea.make, brand, storage.list_rules(), storage.recent_style(), hint)
        job_id = storage.save_job(chat_id, user_id, "creato", brand.get("handle", ""), post, paths)
        pipeline.after_save(job_id, "creato", post, paths, [])
        await status.delete()
        idea = post.get("_idea") or {}
        header = (f"CAROSELLO ORIGINALE · {idea.get('tema', '')} · "
                  f"{'📚 didattico' if idea.get('natura') == 'didattico' else '🔥 virale'} · hook: {idea.get('tipo_hook', '')}"
                  f" · stile {(post.get('_look') or {}).get('stile', '')}, sfondo {(post.get('_look') or {}).get('palette', '').replace('_', ' ')}")
        await pipeline.send_post(bot, chat_id, job_id, post, paths, [], header=header)
    except Exception as e:
        log.exception("Carosello da zero non creato")
        await status.edit_text(_causa_errore(e, "il carosello"))
    finally:
        storage.end_work(work)


async def _manda_storie(bot, chat_id: int, paths: list, canva_path, testo: str,
                        titolo: str = "", tipo: str = "") -> None:
    from telegram import InputMediaDocument
    msgs, cmsg = [], None
    for k in range(0, len(paths), 10):
        gruppo = [InputMediaDocument(p.read_bytes(), filename=p.name) for p in paths[k:k + 10]]
        if len(gruppo) == 1:
            msgs.append(await bot.send_document(chat_id, paths[k].read_bytes(), filename=paths[k].name))
        else:
            msgs += await bot.send_media_group(chat_id, gruppo)
    if canva_path and Path(canva_path).exists():
        cmsg = await bot.send_document(chat_id, Path(canva_path).read_bytes(), filename=Path(canva_path).name)
    await bot.send_message(chat_id, testo)
    try:   # anche le storie vanno nell'archivio, nella loro sezione (Gabriele 01/12)
        from bot import archivio
        chiave = "storie_" + (Path(paths[0]).parent.name.split("_", 1)[-1] if paths else datetime.now().strftime("%Y%m%d_%H%M%S"))
        archivio.registra(chiave, {"_titolo": titolo or "Storie", "descrizione": testo,
                                   "cta": {"tipo": tipo}}, msgs, cmsg, genere="storie")
    except Exception:
        log.exception("Storie non salvate nell'archivio")


async def cmd_raccogli(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/raccogli @pagina [n]: ultimi n caroselli di una pagina sul ramo archivio, solo per lo studio (26/12)."""
    if not await _authorized(update):
        return
    msg = update.effective_message
    from bot import raccolta_studio
    testo = (msg.text or "") + " " + ((msg.reply_to_message.text or msg.reply_to_message.caption or "")
                                       if msg.reply_to_message else "")
    links = re.findall(r"https?://(?:www\.)?instagram\.com/(?:p|reel)/[\w-]+", testo)
    if not links and [a.lower() for a in context.args[:1]] == ["dialoghi"]:
        links = list(raccolta_studio.DIALOGHI_GABRIELE)          # 28/12: quelli che Gabriele ha mandato in chat
    if links:                       # 28/12: /raccogli <link> <link>… [nome cartella]: post scelti a mano
        parole = [a for a in context.args if "instagram.com" not in a]
        nome = (parole[0] if parole else "dialoghi").lower().strip("@/")
        links = list(dict.fromkeys(links))

        async def go_link():
            status = await msg.reply_text(f"Scarico {len(links)} post per lo studio (1 minuto a post)…")
            try:
                c, s_ = await asyncio.to_thread(raccolta_studio.raccogli_link, links, nome)
                await status.edit_text(f"Fatto: {c} post su {len(links)} ({s_} slide) sono su GitHub, cartella "
                                       f"studi/{nome}. Ora dillo a Claude in chat e li analizza.")
            except instagram.InstagramError as e:
                await status.edit_text(str(e))
            except Exception:
                log.exception("raccogli link")
                await status.edit_text("Non sono riuscito a scaricare i post. Riprova tra qualche minuto.")
        context.application.create_task(go_link())
        return
    args = [a for a in context.args if not a.isdigit()]
    if not args:
        await msg.reply_text("Scrivi la pagina (/raccogli @convincimii 15) oppure i link (/raccogli link1 link2 …)")
        return
    if args[0].lower() in ("studio", "link"):
        await msg.reply_text("Nel messaggio non vedo i link. Rimandami /raccogli dialoghi seguito dai link, tutto in "
                             "un messaggio, oppure rispondi col comando al messaggio che contiene i link.")
        return
    n = next((int(a) for a in context.args if a.isdigit()), 15)
    n = max(1, min(n, 30))
    handle = args[0].lower().lstrip("@").strip("/").split("/")[-1].split("?")[0]

    async def go():
        status = await msg.reply_text(f"Scarico gli ultimi {n} caroselli di @{handle} per lo studio (2-5 minuti)…")
        try:
            c, s = await asyncio.to_thread(raccolta_studio.raccogli, handle, n)
            await status.edit_text(f"Fatto: {c} caroselli di @{handle} ({s} slide) sono su GitHub, cartella "
                                   f"studi/{handle}. Ora dillo a Claude in chat e li analizza.")
        except instagram.InstagramError as e:
            await status.edit_text(str(e))
        except Exception:
            log.exception("raccogli")
            await status.edit_text("Non sono riuscito a scaricare i caroselli. Riprova tra qualche minuto.")

    context.application.create_task(go())


async def cmd_analizzareel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/analizzareel pagina: pattern strutturali dei reel più visti di una pagina (17/11)."""
    if not await _authorized(update):
        return
    msg = update.effective_message
    from bot import analisi_reel
    args = [a for a in context.args if not a.isdigit()]
    n = next((int(a) for a in context.args if a.isdigit()), 5)       # /analizzareel 5 = solo i 5 più visti
    n = max(1, min(n, 10))
    handle = args[0] if args else "diventa_semidio"   # 17/11: serve per i reel di Diventa Semidio

    async def go():
        status = await msg.reply_text(f"Leggo i reel di @{handle.lstrip('@')} e guardo i più visti (2-4 minuti)…")
        try:
            testo = await asyncio.to_thread(analisi_reel.analizza, handle, 30, n)
        except costi.TettoSpesa:
            await status.edit_text("Tetto di spesa di oggi raggiunto: riprova dopo l'1 di notte.")
            return
        except Exception as e:
            log.exception("analizzareel")
            await status.edit_text("Analisi non riuscita: " + _causa_errore(e, "l'analisi"))
            return
        await status.delete()
        await _manda_lungo(msg, testo)
    context.application.create_task(go())


async def cmd_copione(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/copione <link> o in risposta a un video: copione di ~60s nel nostro tono (19/11)."""
    if not await _authorized(update):
        return
    from bot import copione
    msg = update.effective_message
    args = list(context.args or [])
    link = next((a for a in args if "instagram.com" in a or a.startswith("http")), "")
    note = " ".join(a for a in args if a != link)
    rep = msg.reply_to_message
    vid = None
    if rep:
        vid = rep.video or (rep.document if rep.document and (rep.document.mime_type or "").startswith("video") else None)
        if not link and not vid:
            link = next((w for w in (rep.text or rep.caption or "").split() if "instagram.com" in w), "")
    if not link and msg.video:
        vid = msg.video
    if not link and not vid:
        await msg.reply_text("Mandami /copione seguito dal link del reel, oppure rispondi con /copione a un video.")
        return
    brand = writer.load_brand()

    async def go():
        status = await msg.reply_text("Guardo e ascolto il video, poi lo riscrivo nel nostro tono (1-2 minuti)…")
        try:
            if vid:
                f = await context.bot.get_file(vid.file_id)
                video, descr = bytes(await f.download_as_bytearray()), (rep.caption if rep else "") or ""
            else:
                video, descr = await asyncio.to_thread(copione.video_da_link, link)
            testo = await asyncio.to_thread(copione.crea, video, descr, note, brand)
        except copione.CopioneError as e:
            await status.edit_text(str(e))
            return
        except Exception as e:
            log.exception("copione")
            await status.edit_text(_causa_errore(e, "il copione"))
            return
        await status.delete()
        await _manda_lungo(msg, testo)
    context.application.create_task(go())


async def cmd_citazione(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/citazione [n]: storie-citazione illustrate con il nostro personaggio al posto dell'autore (16/11)."""
    if not await _authorized(update):
        return
    from bot import citazioni
    msg = update.effective_message
    n = int(context.args[0]) if context.args and context.args[0].isdigit() else 1
    n = max(1, min(n, 5))
    # /citazione <testo>: la citazione la sceglie Gabriele (09/12), anche in inglese
    testo = (msg.text or "").split(None, 1)[1].strip() if len((msg.text or "").split(None, 1)) > 1 else ""
    if testo.isdigit():
        testo = ""
    brand = writer.load_brand()

    async def go():
        status = await msg.reply_text("Preparo la storia con la tua citazione (circa un minuto)…" if testo else
                                      f"Preparo {n} storia/e con citazione (circa un minuto ciascuna)…")
        try:
            files = await asyncio.to_thread(citazioni.genera_da_testo, brand, testo) if testo else \
                await asyncio.to_thread(citazioni.genera, brand, n)
        except costi.TettoSpesa:
            await status.edit_text("Tetto di spesa di oggi raggiunto: riprova dopo l'1 di notte.")
            return
        except Exception as e:
            log.exception("citazione")
            await status.edit_text("Non sono riuscito a fare la citazione: " + _causa_errore(e, "la citazione"))
            return
        await status.delete()
        for f in files:
            with open(f, "rb") as fh:
                await msg.reply_document(fh, filename=f.name)
        if not files:
            await msg.reply_text("OpenAI non ha generato l'immagine: riprova.")
    context.application.create_task(go())


async def cmd_aggiornacta(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Gabriele 14/12: post dell'archivio fatti prima delle CTA approvate -> slide CTA rifatta con quelle approvate."""
    if not await _authorized(update):
        return
    from bot import aggiorna_cta
    msg = update.effective_message
    vai = (context.args or [""])[0].lower() in ("vai", "si", "sì", "ok")

    async def go():
        status = await msg.reply_text("Controllo l'archivio…")
        try:
            if not vai:
                rifare, senza = await asyncio.to_thread(aggiorna_cta.piano)
                per = {}
                for _, s_, man in rifare:
                    per[(s_["pagina"], man)] = per.get((s_["pagina"], man), 0) + 1
                righe = [f"Post non pubblicati con la CTA vecchia (fatti prima del 13/12): {len(rifare)}"]
                righe += [f"• {_nome(p)} · {m}: {n}" for (p, m), n in sorted(per.items())]
                if senza:
                    righe.append("\nQuesti hanno un manuale senza CTA approvate, li lascio come sono:")
                    righe += [f"• {_nome(p)} · {m}: {n}" for (p, m), n in sorted(senza.items())]
                righe.append("\nScrivi /aggiornacta vai per rifare la loro slide CTA con le CTA approvate "
                             "(testo identico, su 1 o 2 slide). Il file Canva di quei post resta quello vecchio.")
                await status.edit_text("\n".join(righe))
                return
            chat = min(config.ALLOWED_USER_IDS or [update.effective_chat.id])
            ok, err, senza = await asyncio.to_thread(aggiorna_cta.esegui, chat)
            t = f"Fatto: CTA approvata messa su {ok} post dell'archivio."
            if err:
                t += f" {err} non sono riuscito ad aggiornarli (vedi /diagnosi)."
            if senza:
                t += " Lasciati come sono (manuale senza CTA approvate): " + ", ".join(
                    f"{_nome(p)} · {m} ({n})" for (p, m), n in sorted(senza.items())) + "."
            await status.edit_text(t)
        except Exception as e:
            log.exception("aggiornacta")
            await status.edit_text("Non ci sono riuscito: " + _causa_errore(e, "l'aggiornamento delle CTA"))
    context.application.create_task(go())


async def cmd_frase(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Gabriele 14/12: "ho già le scritte con cui voglio fare i post": /frase + testi -> un post per frase."""
    if not await _authorized(update):
        return
    from bot import archivio, frasi
    import tempfile
    msg = update.effective_message
    grezzo = msg.text or ""
    try:   # parole messe in grassetto su Telegram (che toglie gli asterischi): colorate anche loro
        for ent, t_ in (msg.parse_entities(["bold"]) or {}).items():
            if t_.strip():
                grezzo = grezzo.replace(t_, f"*{t_}*", 1)
    except Exception:
        pass
    testo = grezzo.split(None, 1)
    testo = testo[1] if len(testo) > 1 else ""
    pezzi = [p.strip() for p in re.split(r"\n\s*\n", testo) if p.strip()]
    if not pezzi:
        await msg.reply_text("Scrivi /frase e sotto le tue frasi, una per post, separate da una riga vuota. "
                             "Le *parole tra asterischi* escono colorate.")
        return
    pezzi = pezzi[:20]
    stile = "reel" if grezzo.lstrip().lower().startswith("/reel") else "elegante"
    if stile == "elegante" and pagine.corrente() == "attraiseduci":
        stile = "muro"          # Gabriele 27/12: i post singoli di AttraiSeduci sul muro col faretto

    async def go():
        status = await msg.reply_text(f"Preparo {len(pezzi)} post-frase con il personaggio della pagina…")
        fatti = 0
        for i, p in enumerate(pezzi, 1):
            t = re.sub(r"\*([^*]+)\*", r"[[\1]]", p)
            try:
                with tempfile.TemporaryDirectory() as d:
                    out = await asyncio.to_thread(frasi.crea, t, Path(d), stile)
                    if not out:
                        await msg.reply_text(f"Frase {i}: non sono riuscito a creare la scena, riprova.")
                        continue
                    job = "f" + datetime.now(ZoneInfo("Europe/Rome")).strftime("%Y%m%d%H%M%S") + f"_{i}"
                    with open(out, "rb") as fh:
                        m = await msg.reply_document(fh, filename=f"{pagine.corrente()}_{'reel' if stile == 'reel' else 'frase'}_{i}.jpg",
                                                     caption=p.replace("*", "")[:1000])
                    archivio.registra(job, {"slides": [{"testo": p.replace("*", "")}], "descrizione": "",
                                            "cta": {"tipo": "segui"}}, [m])
                    fatti += 1
            except costi.TettoSpesa:
                await msg.reply_text("Tetto di spesa di oggi raggiunto: le altre frasi domani.")
                break
            except Exception as e:
                log.exception("frase")
                await msg.reply_text(f"Frase {i}: " + _causa_errore(e, "la frase"))
            try:
                await status.edit_text(f"Post-frase: {fatti} di {len(pezzi)} pronti…")
            except Exception:
                pass
        await status.edit_text(f"Fatto: {fatti} post-frase pronti, li trovi anche nell'archivio.")
    context.application.create_task(go())


async def cmd_fontfrase(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    from bot import frasi
    a = (context.args or [""])[0].upper()
    if a not in frasi.FONT_FRASE:
        cur = frasi.font_scelto()
        await update.effective_message.reply_text(
            "Carattere delle frasi: " + ", ".join(f"{k} = {v[3]}" for k, v in frasi.FONT_FRASE.items())
            + f". Adesso: {cur} ({frasi.FONT_FRASE[cur][3]}). Scrivi /fontfrase e la lettera.")
        return
    frasi.imposta_font(a)
    await update.effective_message.reply_text(f"Fatto: le frasi escono con {frasi.FONT_FRASE[a][3]}.")


async def cmd_spiega(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Gabriele 14/12: la frase con lo scheletro come prima slide, poi le slide che la spiegano."""
    if not await _authorized(update):
        return
    from bot import frasi
    msg = update.effective_message
    grezzo = msg.text or ""
    try:
        for ent, t_ in (msg.parse_entities(["bold"]) or {}).items():
            if t_.strip():
                grezzo = grezzo.replace(t_, f"*{t_}*", 1)
    except Exception:
        pass
    parti = grezzo.split(None, 1)
    frase = re.sub(r"\*([^*]+)\*", r"[[\1]]", parti[1].strip()) if len(parti) > 1 else ""
    if not frase:
        await msg.reply_text("Scrivi /spiega e la frase: faccio il carosello con la frase e lo scheletro in prima "
                             "slide e poi le slide che la spiegano.")
        return
    chat_id, user_id = update.effective_chat.id, update.effective_user.id

    async def go():
        status = await msg.reply_text("Creo il carosello: frase con lo scheletro + spiegazione (1-2 minuti)…")
        work = storage.start_work(chat_id, "spiega " + frase[:40])
        try:
            brand = writer.load_brand()
            post, paths = await asyncio.to_thread(frasi.carosello, brand, storage.list_rules(),
                                                  storage.recent_style(), frase)
            job_id = storage.save_job(chat_id, user_id, "creato", brand.get("handle", ""), post, paths)
            pipeline.after_save(job_id, "creato", post, paths, [])
            await status.delete()
            await pipeline.send_post(context.bot, chat_id, job_id, post, paths, [],
                                     header="CAROSELLO DA FRASE · " + frase.replace("[[", "").replace("]]", "")[:80])
        except costi.TettoSpesa as e:
            await status.edit_text(str(e))
        except Exception as e:
            log.exception("Carosello da frase non creato")
            await status.edit_text(_causa_errore(e, "il carosello"))
        finally:
            storage.end_work(work)
    context.application.create_task(go())


async def cmd_copertina(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/copertina <manuale>: proposte di copertina in stile AttraiSeduci con lo scheletro (Gabriele 13/12)."""
    if not await _authorized(update):
        return
    from bot import copertine
    msg = update.effective_message
    slug = pagine.di_chat(update.effective_chat.id)
    tutti = {}
    for s_ in pagine.elenco():
        tutti.update({k: v for k, v in writer.catalogo_manuali(s_).items() if k not in tutti})
    q = " ".join(context.args or []).lower().strip()
    scelto = next((k for k in tutti if q and (q == k or q in k or q in str(tutti[k].get("nome", "")).lower())), None)
    if not scelto:
        await msg.reply_text("Di quale manuale? Scrivi /copertina seguito da uno di questi:\n"
                             + "\n".join(f"• {k} ({v.get('nome', k)})" for k, v in tutti.items()))
        return

    async def go():
        status = await msg.reply_text(f"Preparo 2 copertine in stile AttraiSeduci per \"{tutti[scelto].get('nome')}\" "
                                      "(circa 2 minuti)…")
        try:
            files = await asyncio.to_thread(copertine.genera, scelto, tutti[scelto], slug, 2)
        except costi.TettoSpesa:
            await status.edit_text("Tetto di spesa di oggi raggiunto: riprova dopo l'1 di notte.")
            return
        except Exception as e:
            log.exception("copertina")
            await status.edit_text("Non sono riuscito a fare la copertina: " + _causa_errore(e, "la copertina"))
            return
        await status.delete()
        for f in files:
            with open(f, "rb") as fh:
                await msg.reply_document(fh, filename=f.name.replace("proposta_", "copertina_"))
        await msg.reply_text("OpenAI non ha generato la copertina: riprova." if not files else
                             f"Per usarne una nei post di {_nome(slug)}: rimandamela come File con didascalia "
                             f"\"copertina {scelto}\".")
    context.application.create_task(go())


async def cmd_temi(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/temi: i migliori temi su cui fare storie, da scegliere con /storie <numeri> (12/11)."""
    context.args = []
    await cmd_storie(update, context)


async def cmd_storie(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    msg, chat_id = update.effective_message, update.effective_chat.id
    arg = " ".join(context.args or []).strip()
    brand, slug = writer.load_brand(), pagine.corrente()

    async def go():
        nonlocal brand
        try:
            if not arg:
                status = await msg.reply_text("Cerco i temi migliori per le storie…")
                temi = await asyncio.to_thread(storie.proponi_temi, brand)
                righe = [f"{i}. [{t['tipo']}] {t['tema']}\n   ↳ {t['perche']}" for i, t in enumerate(temi, 1)]
                await status.edit_text(f"Temi per le storie di {brand['nome']}:\n\n" + "\n\n".join(righe)
                                       + "\n\nScegli: /storie 3 per il tema 3, /storie 1 4 6 per più temi insieme, "
                                         "oppure /storie <tuo tema>.")
                return
            numeri = arg.replace(",", " ").split()
            if len(numeri) > 1 and all(n.isdigit() for n in numeri):      # /storie 1 4 6: una serie per tema
                for n in numeri:
                    context.args = [n]
                    await cmd_storie(update, context)
                return
            if arg.isdigit():
                p = storie.proposta(int(arg))
                if not p:
                    await msg.reply_text("Non trovo quel tema: scrivi /temistorie per vedere le proposte.")
                    return
                tipo, tema = p["tipo"], p["tema"]
            else:
                tipo, tema = storie.capisci_richiesta(arg)
                if not tema:
                    await msg.reply_text("Scrivi anche il tema, es. /storie vendita gelosia dopo la rottura")
                    return
            if tipo == "lancio":
                brand = storie._con_in_arrivo(brand)
            if tipo in ("vendita", "lancio") and not brand.get("manuali"):
                await msg.reply_text(f"{brand['nome']} non ha manuali da vendere: faccio una serie didattica.")
                tipo = "didattica"
            status = await msg.reply_text(f"Creo le storie: {tema}…")
            jdir = config.DATA_DIR / "jobs" / f"storie_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            serie, paths, cv = await asyncio.to_thread(storie.crea, brand, slug, tema, tipo, storage.list_rules(), jdir)
            await status.delete()
            await _manda_storie(context.bot, chat_id, paths, cv, storie.istruzioni(serie),
                                titolo=serie.get("tema") or tema, tipo=serie.get("tipo") or tipo or "")
        except Exception as e:
            log.exception("Storie non create")
            await msg.reply_text(_causa_errore(e, "le storie"))
    context.application.create_task(go())


async def _rispondi_domanda(update: Update, context: ContextTypes.DEFAULT_TYPE, foto: bytes | None, domanda: str):
    msg, chat_id = update.effective_message, update.effective_chat.id
    brand, slug = writer.load_brand(), pagine.corrente()

    async def go():
        status = await msg.reply_text("Leggo la domanda e preparo la risposta per le storie…")
        try:
            jdir = config.DATA_DIR / "jobs" / f"risposta_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            low = f" {domanda.lower()} "
            chiusura = "vendita" if " vendita " in low else ("didattica" if " didattica " in low else None)
            testo_domanda = " ".join(w for w in domanda.split() if w.lower() not in ("vendita", "didattica"))
            out, paths, cv = await asyncio.to_thread(storie.rispondi, brand, slug, storage.list_rules(), jdir, foto,
                                                     testo_domanda, chiusura)
            await status.delete()
            await _manda_storie(context.bot, chat_id, paths, cv,
                                f"Risposta a: \"{out.get('domanda', '')}\" · chiusura {out.get('chiusura', '')}\n"
                                "Su Instagram rispondi alla domanda dal box e usa la prima slide come sfondo: la metà alta "
                                "è libera per lo sticker con la domanda. Il file Canva ha i testi modificabili.\n"
                                + ("Ultima slide: metti lo sticker link MANUALE sotto il testo.\n"
                                   if out.get("chiusura") == "vendita" else "")
                                + "Per forzare la chiusura scrivi \"risposta vendita\" o \"risposta didattica\".",
                                titolo="Risposta: " + (out.get("domanda") or "")[:70],
                                tipo="vendita" if out.get("chiusura") == "vendita" else "didattica")
        except Exception as e:
            log.exception("Risposta alla domanda non creata")
            await status.edit_text(_causa_errore(e, "la risposta"))
    context.application.create_task(go())


async def cmd_manuali(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    args = [a.lower() for a in context.args or []]
    cat = writer.catalogo_manuali()
    if len(args) >= 2 and args[0] in ("attiva", "disattiva"):
        if args[1] not in cat:
            await update.effective_message.reply_text(
                f"Non trovo il manuale {args[1]} per questa pagina. Quelli disponibili: {', '.join(cat) or 'nessuno'}.")
            return
        chiave = args[1] if cat[args[1]].get("pagina") == pagine.corrente() else f"{args[1]}@{pagine.corrente()}"
        writer.attiva_manuale(chiave, args[0] == "attiva")
        await update.effective_message.reply_text(
            f"{cat[args[1]]['nome']}: " + ("ATTIVO. Da ora descrizioni, CTA e storie di vendita di questa pagina lo "
                                           "propongono quando il tema è il suo." if args[0] == "attiva" else
                                           "tolto dai manuali in vendita (il bot lo conosce ancora)."))
        return
    b = writer.load_brand()
    righe = [f"Manuali di {b.get('nome')}:"]
    for m in b.get("manuali") or []:
        righe.append(f"✅ in vendita · {m.get('nome')}")
    for mid, m in cat.items():
        if not m.get("attivo"):
            righe.append(f"⏳ in arrivo · {m.get('nome')} (quando esce: /manuali attiva {mid})")
    if len(righe) == 1:
        righe.append("nessuno: storie e descrizioni chiudono senza vendere.")
    await update.effective_message.reply_text("\n".join(righe))


_sfondi_modo: dict[int, float] = {}         # chat -> scadenza della "modalità sfondi" (/sfondi aggiungi)
SFONDI_MODO_MINUTI = 15


_riserva_chat: set[int] = set()            # chat in cui la modalità aperta è /riserva (foto di riserva dei post)


def _apri_sfondi(chat: int, riserva: bool = False) -> None:
    _sfondi_modo[chat] = time.time() + SFONDI_MODO_MINUTI * 60
    (_riserva_chat.add if riserva else _riserva_chat.discard)(chat)


def _conta_riserva() -> int:
    d = images.cartella_riserva()
    return len([p for p in d.glob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")]) if d.exists() else 0


async def cmd_riserva(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/riserva: foto da usare al posto dell'immagine quando OpenAI rifiuta una slide (11/11)."""
    if not await _authorized(update):
        return
    chat = update.effective_chat.id
    nome = writer.load_brand().get("nome", pagine.corrente())
    if context.args and context.args[0].lower() in ("fine", "stop", "basta"):
        _sfondi_modo.pop(chat, None)
        _riserva_chat.discard(chat)
        await update.effective_message.reply_text(f"Fatto. Foto di riserva di {nome}: {_conta_riserva()}.")
        return
    _apri_sfondi(chat, riserva=True)
    await update.effective_message.reply_text(
        f"Ok, mandami le foto di riserva per {nome}, anche tutte insieme in un unico messaggio: le uso al posto "
        f"dell'immagine quando OpenAI rifiuta una slide. Ora ne hai {_conta_riserva()}. Le salvo e chiudo il comando da solo.")


def _testo_modo_sfondi(slug: str) -> str:
    return (f"Ok, mandami le foto che vuoi usare come sfondi delle storie di {writer.load_brand().get('nome', slug)}, "
            "anche tutte insieme in un unico messaggio. Le salvo e chiudo il comando da solo.")


async def cmd_sfondi(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    slug = pagine.corrente()
    chat = update.effective_chat.id
    arg = (context.args[0].lower() if context.args else "")
    if arg in ("", "aggiungi", "aggiungere", "add", "si", "sì", "on"):     # /sfondi da solo apre già la modalità
        _apri_sfondi(chat)
        await update.effective_message.reply_text(_testo_modo_sfondi(slug))
        return
    if arg in ("fine", "stop", "basta", "off"):
        _sfondi_modo.pop(chat, None)
        await update.effective_message.reply_text(
            f"Fatto. Sfondi delle storie di {writer.load_brand().get('nome', slug)}: {storie.conta_sfondi(slug)}.")
        return
    await update.effective_message.reply_text(
        f"Sfondi delle storie di {writer.load_brand().get('nome', slug)}: {storie.conta_sfondi(slug)}.\n"
        "Per aggiungerne: scrivi /sfondi aggiungi e poi manda le foto, anche senza didascalia e tutte insieme; "
        "/sfondi fine quando hai finito.\n"
        "Oppure manda le foto con didascalia \"sfondo\" "
        "(la categoria la sceglie il bot) oppure \"sfondo distante\", \"sfondo sicura\", \"sfondo elegante\", "
        "\"sfondo primo piano\", \"sfondo complice\".")


async def cmd_strutture(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    await update.effective_message.reply_text(storie.riepilogo_strutture(" ".join(context.args or [])))


async def cmd_risposta(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    domanda = " ".join(context.args or []).strip()
    if not domanda:
        await update.effective_message.reply_text(
            "Scrivi la domanda dopo il comando (/risposta come faccio a...), oppure mandami lo screenshot del box "
            "domanda con didascalia \"risposta\".")
        return
    await _rispondi_domanda(update, context, None, domanda)


async def cmd_schemivideo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/schemivideo: schemi di copione dalle analisi dei comunicatori (27/12)."""
    if not await _authorized(update):
        return
    msg = update.effective_message

    async def go():
        from bot import comunicatori
        status = await msg.reply_text("Metto insieme le analisi dei comunicatori (1-2 minuti)…")
        try:
            sc, mancanti = await asyncio.to_thread(comunicatori.sintetizza)
        except Exception as e:
            log.exception("schemivideo")
            await status.edit_text(_causa_errore(e, "gli schemi"))
            return
        await status.delete()
        if not sc:
            await msg.reply_text("Non c'è ancora nessuna analisi salvata. Lancia prima /analizzareel <profilo>.")
            return
        testo = comunicatori.testo_schemi(sc)
        if mancanti:
            testo += "\n\nAncora da analizzare: " + ", ".join("@" + m for m in mancanti)
        testo += "\n\nOra /video [tema] scrive un copione con questi schemi, a turno."
        await _manda_lungo(msg, testo)
    context.application.create_task(go())


async def cmd_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/video [n] [tema]: copione per un video col volto con uno degli schemi (27/12)."""
    if not await _authorized(update):
        return
    msg = update.effective_message
    args = list(context.args or [])
    scelto = int(args.pop(0)) if args and args[0].isdigit() else None
    tema = " ".join(args).strip()

    async def go():
        from bot import comunicatori
        status = await msg.reply_text("Scrivo il copione…")
        try:
            c, s = await asyncio.to_thread(comunicatori.scrivi_copione, writer.load_brand(), storage.list_rules(),
                                           tema, scelto)
        except Exception as e:
            log.exception("video")
            await status.edit_text(str(e) if "schemivideo" in str(e) else _causa_errore(e, "il copione"))
            return
        await status.delete()
        await _manda_lungo(msg, comunicatori.testo_copione(c, s))
    context.application.create_task(go())


async def _dialogo_one(bot, chat_id: int, user_id: int, hint: str = "", nota: str = ""):
    from bot import dialogo
    status = await bot.send_message(chat_id, f"Scrivo il dialogo e creo la scena (3-4 minuti){nota}…")
    work = storage.start_work(chat_id, "dialogo " + hint)
    try:
        brand = writer.load_brand()
        post, paths = await asyncio.to_thread(dialogo.make, brand, storage.list_rules(), storage.recent_style(), hint)
        job_id = storage.save_job(chat_id, user_id, "creato", brand.get("handle", ""), post, paths)
        pipeline.after_save(job_id, "creato", post, paths, [])
        await status.delete()
        idea = post.get("_idea") or {}
        await pipeline.send_post(bot, chat_id, job_id, post, paths, [],
                                 header=f"DIALOGO{nota} · {idea.get('tipo_hook', '')} · {idea.get('tema', '')} · "
                                        f"manuale: {idea.get('manuale') or 'segui'}\nValore: {idea.get('valore') or '-'}"
                                        + (f"\nVoti: {idea['voti']}" if idea.get('voti') else ""))
    except Exception as e:
        log.exception("Dialogo non creato")
        await status.edit_text(_causa_errore(e, "il dialogo"))
    finally:
        storage.end_work(work)


def _schedule_dialoghi(app: Application, slug: str):
    """28/12 Gabriele "me li fai in automatico": ogni mattina N dialoghi (scheda: dialoghi.al_giorno, dialoghi.ora)."""
    brand = _brand_di(slug)
    cfg = (brand.get("dialoghi") or {})
    n = int(cfg.get("al_giorno", 0) or 0)
    if n <= 0 or not cfg.get("ora"):
        return
    at = datetime.strptime(str(cfg["ora"]), "%H:%M").time().replace(tzinfo=ZoneInfo("Europe/Rome"))

    async def job(context: ContextTypes.DEFAULT_TYPE):
        pagine.imposta(slug)
        chat_ids = _destinatari(slug)
        if not chat_ids:
            return
        uid = sorted(config.ALLOWED_USER_IDS)[0] if config.ALLOWED_USER_IDS else chat_ids[0]
        for k in range(n):
            await _dialogo_one(context.bot, chat_ids[0], uid if chat_ids[0] < 0 else chat_ids[0], "",
                               f" ({k + 1} di {n} di oggi)")

    app.job_queue.run_daily(job, time=at, name=f"dialoghi_mattutini_{slug}")
    log.info("%s: dialoghi programmati, %s ogni giorno alle %s", slug, n, cfg["ora"])



async def cmd_rifai_scartati(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """02/01 (Gabriele): rifà con il codice di adesso i post buttati su Telegram (👎), uno alla volta, ognuno nel
    gruppo della sua pagina. /rifai_scartati [giorni] (di base 7). Non rifà quelli buttati per il contenuto."""
    if not await _authorized(update):
        return
    from . import valutazioni
    # 02/01 sera (Gabriele: "mi fai fare solo 2 dei vecchi post, non 50.000 sbagliati tutti insieme"):
    # /rifai_scartati [quanti], di base 2, dagli ultimi 7 giorni
    try:
        quanti = max(1, int((context.args or ["2"])[0]))
    except ValueError:
        quanti = 2
    giorni = 7
    lista = valutazioni.scartati_da_rifare(giorni)[:quanti]
    if not lista:
        await update.effective_message.reply_text(f"Nessun post buttato da rifare negli ultimi {giorni} giorni.")
        return
    await update.effective_message.reply_text(
        f"Rifaccio {len(lista)} post buttati (circa {len(lista) * 0.15:.2f} €), uno "
        "alla volta, ognuno nel gruppo della sua pagina. Quelli buttati per il contenuto non li rifaccio.")

    async def lavoro():
        cur = pagine.corrente()
        fatti = 0
        for jid, slug, motivo in lista:
            try:
                pagine.imposta(slug or cur)
                job = storage.get_job(int(jid))
                if not job or not job.get("source_url"):
                    continue
                log.info("Rifaccio il post scartato %s (%s, %s): %s", jid, slug, motivo, job["source_url"])
                await context.bot.send_message(job["chat_id"], f"♻️ Rifaccio il post che avevi buttato "
                                               f"({valutazioni.MOTIVI.get(motivo, motivo) or 'senza motivo'}), "
                                               "con i format nuovi.")
                await _elabora_link(context.bot, job["chat_id"], job.get("user_id") or update.effective_user.id, 0,
                                    job["source_url"])
                valutazioni.segna_rifatto(jid)
                fatti += 1
            except Exception:
                log.exception("Post scartato %s non rifatto", jid)
        pagine.imposta(cur)
        await context.bot.send_message(update.effective_chat.id, f"Fatto: {fatti} post rifatti su {len(lista)}.")
    context.application.create_task(lavoro())

async def cmd_pose(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/pose [n] | /pose elenco | /pose togli N: pose del personaggio nel logo, una diversa per post (30/12)."""
    if not await _authorized(update):
        return
    msg = update.effective_message
    args = [a.lower() for a in (context.args or [])]

    async def manda_elenco():
        pose = images.pose_disponibili()
        if not pose:
            await msg.reply_text("Nessuna posa ancora. Scrivi /pose per crearle.")
            return
        for i in range(0, len(pose), 10):
            gruppo = pose[i:i + 10]
            await msg.reply_media_group([InputMediaPhoto(p.read_bytes(), caption=f"{i + k + 1}")
                                         for k, p in enumerate(gruppo)])
        await msg.reply_text(f"{len(pose)} pose: ogni post ne usa una diversa. Per toglierne una: /pose togli N")

    if args[:1] == ["elenco"]:
        await manda_elenco()
        return
    if args[:1] == ["togli"] and len(args) > 1 and args[1].isdigit():
        pose = images.pose_disponibili()
        k = int(args[1])
        if 1 <= k <= len(pose):
            pose[k - 1].unlink()
            await msg.reply_text(f"Tolta la posa {k}. Ne restano {len(pose) - 1}.")
        else:
            await msg.reply_text("Numero non valido. /pose elenco per vederle.")
        return
    n = int(args[0]) if args[:1] and args[0].isdigit() else 6

    async def go():
        status = await msg.reply_text(f"Creo {n} pose del personaggio (2-3 minuti)…")
        try:
            fatte = await asyncio.to_thread(images.genera_pose, n)
        except Exception as e:
            log.exception("pose")
            await status.edit_text(_causa_errore(e, "le pose"))
            return
        await status.delete()
        if not fatte:
            await msg.reply_text("Nessuna posa creata (finite le pose in elenco, o il modello immagini non risponde).")
            return
        await manda_elenco()
    context.application.create_task(go())


async def cmd_dialogo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/dialogo [tema]: carosello a dialogo tra il personaggio della pagina e chi crede a un mito (27/12)."""
    if not await _authorized(update):
        return
    hint = " ".join(context.args or []).strip()
    bot, chat_id, user_id = context.bot, update.effective_chat.id, update.effective_user.id

    context.application.create_task(_dialogo_one(bot, chat_id, user_id, hint))


async def cmd_crea(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/crea [quanti] [tema o indicazioni]: caroselli originali da zero, testo su nero, nello stile della pagina."""
    if not await _authorized(update):
        return
    args = list(context.args or [])
    n = 1
    if args and args[0].isdigit():
        n = max(1, min(5, int(args.pop(0))))
    hint = " ".join(args).strip()

    async def go():
        for k in range(n):
            await _crea_one(context.bot, update.effective_chat.id, update.effective_user.id, hint,
                            f" ({k + 1} di {n})" if n > 1 else "")
    context.application.create_task(go())


async def cmd_diagnosi(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Carica subito su GitHub il rapporto degli ultimi 3 giorni (slide fallite e segnalazioni)."""
    if not await _authorized(update):
        return
    try:
        res = await asyncio.to_thread(diagnostica.upload_daily, 72)
    except Exception as e:
        log.exception("Rapporto non caricato")
        res = f"Rapporto non caricato: {str(e)[:200]}"
        res += "\n\n" + await asyncio.to_thread(diagnostica.token_check, e)
    await update.effective_message.reply_text(res)


# ---------------------------------------------------------------- link manuale

async def _da_reel(bot, chat_id: int, user_id: int, url: str, brand: dict, status) -> None:
    """Reel (21/11): parlato -> carosello nostro con gli stessi concetti; frase a schermo -> post singolo."""
    from bot import reel_post, copione as copione_mod
    await status.edit_text("È un reel: lo guardo e ascolto la voce (1-2 minuti)…")
    try:
        info = await asyncio.to_thread(reel_post.leggi, url, brand)
    except copione_mod.CopioneError as e:
        await status.edit_text(str(e))
        return
    if info.get("tipo") == "frase" and (info.get("frase_italiana") or "").strip():
        await status.edit_text("Reel con una frase: ne faccio un post singolo…")
        post, paths = await asyncio.to_thread(reel_post.make_singolo, brand, storage.list_rules(),
                                              storage.recent_style(), info["frase_italiana"])
        header = f"POST SINGOLO DA REEL · frase originale: «{(info.get('frase_originale') or '').strip()[:200]}»"
    else:
        await status.edit_text("Reel parlato: ne faccio un carosello con gli stessi concetti…")
        post, paths = await asyncio.to_thread(crea.make, brand, storage.list_rules(), storage.recent_style(),
                                              reel_post.hint_carosello(info))
        header = f"CAROSELLO DA REEL · {(post.get('_idea') or {}).get('tema', '')}"
    job_id = storage.save_job(chat_id, user_id, url, brand.get("handle", ""), post, paths)
    pipeline.after_save(job_id, url, post, paths, [])
    await status.delete()
    await pipeline.send_post(bot, chat_id, job_id, post, paths, [], header=header)


# 26/11 (Gabriele: "il bot non deve consumare troppo"): niente link doppi e niente post fatti a tetto finito
DOPPIONE_MINUTI = 15
MARGINE_POST = float(os.getenv("MARGINE_POST_EURO", "0.9"))   # quanto costa più o meno un post intero
_link_recenti: dict[str, float] = {}


def _chiave_link(url: str) -> str:
    m = re.search(r"/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)", url or "")
    return m.group(1) if m else (url or "").split("?")[0].rstrip("/")


def _coda_file() -> Path:
    return config.DATA_DIR / "link_in_attesa.json"


def _coda_leggi() -> list:
    try:
        return json.loads(_coda_file().read_text(encoding="utf-8"))
    except Exception:
        return []


def _coda_aggiungi(chat_id: int, user_id: int, msg_id: int, url: str) -> int:
    coda = [c for c in _coda_leggi() if _chiave_link(c["url"]) != _chiave_link(url)]
    coda.append({"chat_id": chat_id, "user_id": user_id, "msg_id": msg_id, "url": url})
    _coda_file().parent.mkdir(parents=True, exist_ok=True)
    _coda_file().write_text(json.dumps(coda, ensure_ascii=False), encoding="utf-8")
    return len(coda)


def _tetto_quasi_finito() -> bool:
    t = costi.tetto()
    return t > 0 and costi.speso_oggi() + MARGINE_POST >= t


async def process_link(update: Update, context: ContextTypes.DEFAULT_TYPE, url: str):
    msg = update.effective_message
    chat_id = update.effective_chat.id
    k = _chiave_link(url)
    quando = _link_recenti.get(k)
    if quando and time.time() - quando < DOPPIONE_MINUTI * 60:
        await msg.reply_text(f"Questo link me l'hai già mandato {max(1, int((time.time() - quando) / 60))} minuti fa: "
                             "lo sto già facendo (o l'ho appena fatto), non lo rifaccio per non pagarlo due volte. "
                             f"Se vuoi davvero rifarlo, rimandalo tra {DOPPIONE_MINUTI} minuti.")
        return
    if _tetto_quasi_finito():
        n = _coda_aggiungi(chat_id, update.effective_user.id, msg.message_id, url)
        await msg.reply_text(
            f"⏸ Oggi il bot ha speso {costi.speso_oggi():.2f} € su {costi.tetto():.2f} €: un post intero non ci sta più "
            f"e verrebbe fatto male (senza controlli e senza immagini). L'ho messo in coda ({n} in attesa): "
            "lo faccio stanotte appena il tetto si azzera. Se lo vuoi adesso, alza il tetto con /tetto e rimandalo.")
        return
    _link_recenti[k] = time.time()
    await _elabora_link(context.bot, chat_id, update.effective_user.id, msg.message_id, url)


async def _elabora_link(bot, chat_id: int, user_id: int, msg_id: int, url: str, da_coda: bool = False):
    # Gabriele 01/12: "se ti mando un reel, non mi devi fare il post". Nessun post e nessuna risposta dai reel.
    if re.search(r"instagram\.com/(?:[^/]+/)?(?:reel|reels|tv)/", url or ""):
        log.info("Reel ricevuto: nessun post, come da regola")
        return
    try:
        status = await bot.send_message(chat_id, "Leggo il post…", reply_to_message_id=msg_id,
                                        allow_sending_without_reply=True)
    except Exception:
        status = await bot.send_message(chat_id, "Leggo il post…")
    try:
        await asyncio.to_thread(_libera_disco)
    except Exception:
        log.exception("Pulizia del disco prima del post non riuscita")
    work = storage.start_work(chat_id, url)
    try:
        brand = writer.load_brand()
        src = await asyncio.to_thread(instagram.fetch_post, url)
        if src.is_video:            # anche un video pubblicato come /p/: niente post (regola del 01/12)
            try:
                await status.delete()
            except Exception:
                pass
            return
        await bot.send_chat_action(chat_id, ChatAction.TYPING)
        post, paths, failed = await pipeline.build_post(src, brand, str(msg_id), on_status=status.edit_text)
        post["_url"] = src.url or ""   # per l'archivio: lo stesso link rifatto sostituisce il vecchio
        job_id = storage.save_job(chat_id, user_id, url, src.owner, post, paths)
        pipeline.after_save(job_id, src.url, post, paths, failed)
        await status.delete()
        await pipeline.send_post(bot, chat_id, job_id, post, paths, failed)
    except instagram.InstagramError as e:
        if getattr(e, "bloccato", False):
            n = _coda_ig_aggiungi(chat_id, user_id, msg_id, url, in_testa=da_coda)
            if da_coda:                    # dalla coda: nessun messaggio a ogni tentativo
                try:
                    await status.delete()
                except Exception:
                    pass
                return "bloccato"
            await status.edit_text(f"{e}\n\nL'ho messo in coda ({n} in attesa): lo rifaccio da solo appena Instagram "
                                   "torna a farsi leggere, per esempio quando rimetti i cookie. /coda per vederli.")
            return "bloccato"
        await status.edit_text(str(e))
    except costi.TettoSpesa as e:
        n = _coda_aggiungi(chat_id, user_id, msg_id, url)
        await status.edit_text(f"{e}\nL'ho messo in coda ({n} in attesa): lo rifaccio stanotte, appena il tetto si azzera.")
    except Exception as e:
        log.exception("Errore elaborando %s", url)
        await status.edit_text(_causa_errore(e, "il post"))
    finally:
        storage.end_work(work)


async def _svuota_coda(context: ContextTypes.DEFAULT_TYPE):
    """Ogni notte, appena il tetto si azzera: i link messi in coda perché il tetto era finito."""
    coda = _coda_leggi()
    if not coda:
        return
    _coda_file().write_text("[]", encoding="utf-8")
    log.info("Coda notturna: %d link in attesa", len(coda))
    rimasti = []
    for i, c in enumerate(coda):
        if _tetto_quasi_finito():
            rimasti = coda[i:]
            break
        pagine.imposta(pagine.di_chat(c["chat_id"]))
        try:
            await _elabora_link(context.bot, c["chat_id"], c["user_id"], c["msg_id"], c["url"])
        except Exception:
            log.exception("Coda notturna: link non fatto %s", c["url"])
    if rimasti:
        for c in rimasti:
            _coda_aggiungi(c["chat_id"], c["user_id"], c["msg_id"], c["url"])
        log.info("Coda notturna: %d link restano per domani (tetto)", len(rimasti))


# ---------------------------------------------------------------- coda dei link bloccati da Instagram
# Gabriele 13/12: "quelli che non erano stati letti, riusciamo a farli andare in coda?" Quando Instagram blocca la
# lettura, il link si salva qui; ogni 30 minuti (e appena il bot riparte, per esempio dopo aver rimesso i cookie)
# si riprova il primo: se passa, si fanno tutti, in ordine.

def _coda_ig_file() -> Path:
    return config.DATA_DIR / "link_bloccati_instagram.json"


def _coda_ig_leggi() -> list:
    try:
        return json.loads(_coda_ig_file().read_text(encoding="utf-8"))
    except Exception:
        return []


def _coda_ig_scrivi(coda: list) -> None:
    _coda_ig_file().parent.mkdir(parents=True, exist_ok=True)
    _coda_ig_file().write_text(json.dumps(coda, ensure_ascii=False), encoding="utf-8")


def _coda_ig_aggiungi(chat_id: int, user_id: int, msg_id: int, url: str, in_testa: bool = False,
                      tentativi: int = 0) -> int:
    coda = [c for c in _coda_ig_leggi() if _chiave_link(c["url"]) != _chiave_link(url)]
    voce = {"chat_id": chat_id, "user_id": user_id, "msg_id": msg_id, "url": url, "tentativi": tentativi}
    coda = [voce] + coda if in_testa else coda + [voce]
    _coda_ig_scrivi(coda)
    return len(coda)


_coda_ig_in_corso = False


async def _svuota_coda_instagram(context: ContextTypes.DEFAULT_TYPE):
    global _coda_ig_in_corso
    if _coda_ig_in_corso or not _coda_ig_leggi():
        return
    _coda_ig_in_corso = True
    fatti = 0
    # 15/12: un post sempre chiuso (es. limite d'età, "This content is not available (MA)") restava primo in coda e
    # bloccava tutti gli altri, riprovato ogni 30 minuti per sempre. Ora a ogni giro si prova OGNI link una volta;
    # quelli ancora bloccati tornano in coda col conteggio, e dopo 6 tentativi (3 ore) si tolgono con un avviso.
    try:
        giro = _coda_ig_leggi()
        _coda_ig_scrivi([])
        ancora = []
        for i, c in enumerate(giro):
            if _tetto_quasi_finito():
                ancora += giro[i:]
                break
            pagine.imposta(pagine.di_chat(c["chat_id"]))
            try:
                esito = await _elabora_link(context.bot, c["chat_id"], c["user_id"], c["msg_id"], c["url"], da_coda=True)
            except Exception:
                log.exception("Coda Instagram: link non fatto %s", c["url"])
                esito = None
            if esito == "bloccato":
                # _elabora_link l'ha rimesso in coda in testa: lo tolgo e lo gestisco qui col conteggio
                _coda_ig_scrivi([x for x in _coda_ig_leggi() if _chiave_link(x["url"]) != _chiave_link(c["url"])])
                t = int(c.get("tentativi") or 0) + 1
                if t >= 6:
                    log.warning("Coda Instagram: tolto dopo %d tentativi %s", t, c["url"])
                    try:
                        await context.bot.send_message(
                            c["chat_id"], "Questo post Instagram non si lascia leggere neanche con l'accesso (di solito "
                            "è un post con limite d'età o segnato come sensibile), quindi l'ho tolto dalla coda:\n"
                            f"{c['url']}\n\nSe ti serve, scarica le slide e mandamele come foto: lo rifaccio da quelle.")
                    except Exception:
                        log.exception("Avviso coda Instagram non mandato")
                else:
                    ancora.append({**c, "tentativi": t})
                continue
            fatti += 1
        _coda_ig_scrivi(_coda_ig_leggi() + [c for c in ancora
                                            if all(_chiave_link(c["url"]) != _chiave_link(x["url"])
                                                   for x in _coda_ig_leggi())])
        if fatti:
            log.info("Coda Instagram: %d link fatti, %d ancora in attesa", fatti, len(_coda_ig_leggi()))
    finally:
        _coda_ig_in_corso = False


# ---------------------------------------------------------------- modifiche

RETRY_RE = re.compile(r"^\s*(riprova|rifai le slide (fallite|mancanti))\s*[.!]?\s*$", re.IGNORECASE)

def _changed_slides(old: dict, new: dict) -> set[int]:
    changed = set(new.get("slide_da_rifare") or [])
    olds = old.get("slides", [])
    for i, s in enumerate(new.get("slides", [])):
        if i >= len(olds) or (s.get("testo") or "").strip() != (olds[i].get("testo") or "").strip():
            changed.add(i + 1)
    return changed


async def _revise_created(update, context, job: dict, instruction: str, status):
    """Modifica di un carosello creato da zero: si rifanno solo le slide cambiate, nello stesso stile."""
    chat_id = update.effective_chat.id
    brand = writer.load_brand()
    old = job["post"]
    jdir = job["slide_paths"][0].parent
    new = await asyncio.to_thread(writer.revise_post, old, instruction, brand, storage.list_rules(),
                                  storage.recent_style())
    new["_originale"] = True
    for k in ("_look", "_idea"):
        if old.get(k):
            new.setdefault(k, old[k])
    n_main = len([s for s in old["slides"] if not s.get("e_cta")])
    cta_new = next((s.get("testo") for s in new["slides"] if s.get("e_cta")), None)
    if cta_new and cta_new.strip() != (old.get("_testo_cta_finale") or "").strip():
        new["_testo_cta_finale"] = cta_new
    changed = _changed_slides(old, new)
    if any(k in instruction.lower() for k in ("cta", "ultima slide")):
        changed.add(n_main + 1)
    paths = await asyncio.to_thread(crea.render_post, new, brand, jdir, changed or set())
    new["slide_da_rifare"] = []
    new["_fallite"] = []
    storage.update_job(job["id"], new, paths)
    await status.delete()
    nums = sorted(n for n in changed if 1 <= n <= len(paths))
    same_desc = (new.get("descrizione") or "").strip() == (old.get("descrizione") or "").strip()
    if nums:
        await pipeline.send_post(context.bot, chat_id, job["id"], new, [paths[n - 1] for n in nums], [],
                                 numbers=nums, con_descrizione=not same_desc)
    elif not same_desc:
        await pipeline.send_post(context.bot, chat_id, job["id"], new, paths, [], only_text=True)


async def _rivedi_frase(update, context, job: dict, instruction: str, status) -> None:
    from bot import frasi
    brand = writer.load_brand()
    old = job["post"]
    s0 = dict(old["slides"][0])
    base = {**old, "slides": [{**s0, "testo": s0.get("_frase") or s0.get("testo") or ""}]}
    new = await asyncio.to_thread(writer.revise_post, base, instruction, brand, storage.list_rules(),
                                  storage.recent_style())
    testo = ((new.get("slides") or [{}])[0].get("testo") or base["slides"][0]["testo"]).strip()
    low = instruction.lower()
    cambia_sfondo = any(k in low for k in ("sfondo", "immagine", "foto", "scena", "scheletro"))
    jdir = job["slide_paths"][0].parent
    await status.edit_text("Rifaccio la frase…")
    out = await asyncio.to_thread(frasi.crea, testo, jdir, "elegante", "" if cambia_sfondo else s0.get("_sfondo", ""))
    if not out:
        await status.edit_text("Non sono riuscito a rifare la frase. Riprova.")
        return
    target = jdir / f"frase_{int(time.time())}.jpg"
    out.replace(target)
    s0.update({"testo": testo, "_frase": testo, "_sfondo": frasi.ULTIMO_SFONDO})
    new["slides"] = [s0]
    new["_fallite"], new["slide_da_rifare"] = [], []
    storage.update_job(job["id"], new, [target])
    await status.delete()
    same_desc = (new.get("descrizione") or "").strip() == (old.get("descrizione") or "").strip()
    await pipeline.send_post(context.bot, update.effective_chat.id, job["id"], new, [target], [],
                             numbers=[1], con_descrizione=not same_desc)


async def process_revision(update: Update, context: ContextTypes.DEFAULT_TYPE, job: dict, instruction: str):
    msg = update.effective_message
    chat_id = update.effective_chat.id
    _m, liv, _i = writer.livello_correzione(instruction)
    status = await msg.reply_text("Applico la modifica…" if liv == "base" else f"Applico la modifica (livello {liv})…")
    if job["post"].get("_originale"):
        try:
            await _revise_created(update, context, job, instruction, status)
        except costi.TettoSpesa as e:
            await status.edit_text(str(e))
        except Exception:
            log.exception("Errore nella modifica del carosello creato %s", job["id"])
            await status.edit_text("Non sono riuscito ad applicare la modifica. Riprova riformulandola.")
        return
    # 14/12, Gabriele: una correzione su un post-frase (scheletro + cartiglio) non deve ripartire dall'immagine
    # originale (era uscito di nuovo Johnny Depp col logo dell'altra pagina): si corregge la FRASE e si rifà la
    # slide con lo stesso sfondo (un altro sfondo solo se lo chiede)
    old0 = (job["post"].get("slides") or [{}])[0]
    if old0.get("_via") == "frase-personaggio":
        try:
            await _rivedi_frase(update, context, job, instruction, status)
        except Exception:
            log.exception("Correzione del post-frase %s", job["id"])
            await status.edit_text("Non sono riuscito a correggere la frase. Riprova riformulando.")
        return
    try:
        brand = writer.load_brand()
        old = job["post"]
        old_failed = set(old.get("_fallite") or [])
        jdir = job["slide_paths"][0].parent
        originals = [p.read_bytes() for p in sorted((jdir / "originali").glob("*.jpg"))]
        n_orig = len(originals)
        # slide aggiunte dopo l'originale (es. la nostra CTA finale): restano com'erano
        extra_slides = old["slides"][n_orig:]
        extra_paths = job["slide_paths"][n_orig:]

        # Gabriele 18/12: "rimandamela con sfondo diverso, sceglilo dalle foto per storie": la slide (la copertina,
        # o quella a cui risponde) si rifà su una foto delle storie della pagina, impaginata come copertina da
        # carosello (foto in alto, avatar e nome, titolo grande). Niente traduzione da rifare, costo zero.
        if copertina_foto.chiede_foto_storie(instruction):
            m_n = re.match(r"Slide (\d+) \(solo questa", instruction)
            n = int(m_n.group(1)) if m_n else 1
            if not 1 <= n <= len(job["slide_paths"]):
                n = 1
            await status.edit_text(f"Rifaccio la slide {n} su una foto delle storie…")
            r = await asyncio.to_thread(copertina_foto.rifai, old["slides"][n - 1], job["slide_paths"][n - 1],
                                        instruction, brand)
            if not r:
                await status.edit_text("Non ci sono foto delle storie per questa pagina: mandamele con didascalia "
                                       "\"sfondo\".")
                return
            nuova, nome_foto = r
            paths = list(job["slide_paths"])
            paths[n - 1] = nuova
            new = dict(old)
            new["slides"] = [dict(x) for x in old["slides"]]
            new["slides"][n - 1]["_foto_storie"] = nome_foto
            storage.update_job(job["id"], new, paths)
            await status.delete()
            await pipeline.send_post(context.bot, chat_id, job["id"], new, [nuova], [], numbers=[n],
                                     con_descrizione=False)
            m = await pipeline.send_canva(context.bot, chat_id, job["id"], new, paths, [])
            if m:
                storage.link_message(chat_id, m.message_id, job["id"])
            return
        rev_full = []
        if RETRY_RE.match(instruction):
            if not old_failed:
                await status.edit_text("Questo post non ha slide da rifare. Per cambiare qualcosa scrivimi cosa.")
                return
            new = dict(old)
            changed = set(old_failed)
        else:
            new = await asyncio.to_thread(writer.revise_post, old, instruction, brand,
                                          storage.list_rules(), storage.recent_style())
            for a, b in zip(old["slides"], new["slides"]):   # l'avatar resta sulla stessa persona anche dopo le correzioni
                for k in ("_avatar_chi", "_avatar_qui"):
                    if k in a and k not in b:
                        b[k] = a[k]
            rev_full = list(new["slides"])          # anche la slide CTA finale, che sta dopo le originali
            new["slides"] = new["slides"][:len(originals)]
            changed = {n for n in _changed_slides(old, new)
                       if n <= n_orig and "(slide CTA" not in (new["slides"][n - 1].get("testo") or "")}
            m_sl = re.match(r"Slide (\d+) \(solo questa", instruction)
            if m_sl:                                # risposta a una slide precisa: si rifà solo quella
                n_sl = int(m_sl.group(1))
                for k in range(len(new["slides"])):
                    if k + 1 != n_sl and k < len(old["slides"]):
                        new["slides"][k] = old["slides"][k]
                changed = {n_sl} if 1 <= n_sl <= n_orig else changed
            for n in changed:                       # una slide che Gabriele vuole cambiare va rifatta anche se era già italiana
                if 1 <= n <= len(new["slides"]):
                    new["slides"][n - 1]["da_modificare"] = True

        paths = job["slide_paths"]
        new_failed: list[int] = []
        # la NOSTRA slide CTA finale non si rifà partendo dall'originale (avrebbe i libri dell'altra pagina):
        # si ricrea con le nostre copertine, nello stile chiesto
        cta_i = next((i for i in range(len(old["slides"]) - 1, -1, -1)
                      if str(old["slides"][i].get("_via") or "").startswith("cta-")), None)
        low = instruction.lower()
        m_sl2 = re.match(r"Slide (\d+) \(solo questa", instruction)
        wants_cta = cta_i is not None and (
            (cta_i + 1) in changed
            or (m_sl2 is not None and int(m_sl2.group(1)) == cta_i + 1)   # risposta proprio alla slide CTA
            or any(k in low for k in ("cta", "ultima slide", "libri", "copertin", "manual", "casella", "alone")))
        if wants_cta:
            changed.discard(cta_i + 1)
            nuova_cta = (rev_full[cta_i].get("testo") or "").strip() if cta_i < len(rev_full) else ""
            # Gabriele 05/12 ("mi ha fatto una CTA che non ha senso"): se la richiesta è solo grafica (caratteri
            # più piccoli, foto, colore, font) il testo della CTA resta esattamente quello di prima; si cambia il
            # testo solo quando la richiesta parla del testo
            sul_testo = any(k in low for k in ("testo", "scriv", "frase", "parol", "corta", "corto", "lung",
                                               "riscriv", "togli", "aggiung", "cambia la cta", "invito", "commenta",
                                               "link", "manuale", "titolo"))
            solo_grafica = any(k in low for k in ("caratter", "font", "piccol", "grand", "foto", "immagin", "colore",
                                                  "sfondo", "grafic", "impagin", "spazio", "margin"))
            if nuova_cta and nuova_cta != (old["slides"][cta_i].get("testo") or "").strip() \
                    and "(slide CTA" not in nuova_cta and (sul_testo or not solo_grafica):
                new["_testo_cta_finale"] = nuova_cta
            else:
                new["_testo_cta_finale"] = old.get("_testo_cta_finale") or new.get("_testo_cta_finale")
            if not new.get("_testo_cta_finale"):
                new["_testo_cta_finale"] = old.get("_testo_cta_finale")
            await status.edit_text("Rifaccio la slide CTA…")
            if any(k in low for k in ("più piccol", "piu piccol", "meno grand", "rimpicciol", "troppo grand")):
                new["_cta_piu_piccola"] = True      # Gabriele 05/12: "caratteri più piccoli"
            if any(k in low for k in ("casella", "alone", "riquadro", "box", "sfondo del post")):
                r = await asyncio.to_thread(pipeline.illustrated_cta, {**new, "slides": old["slides"]}, jdir, "alone")
            else:   # stesse regole del primo invio (personaggio nostro / sfondo pieno / stile del post)
                r = await asyncio.to_thread(pipeline.rifai_cta, {**new, "slides": old["slides"]}, jdir,
                                            job["slide_paths"][0])
            if not r:
                await status.edit_text("Non sono riuscito a rifare la slide CTA. Riprova, magari dicendomi il testo "
                                       "che vuoi.")
                return
            if r:
                target, info = r
                info["numero"] = cta_i + 1
                all_slides = (new["slides"][:n_orig] + extra_slides)
                if cta_i < len(all_slides):
                    all_slides[cta_i] = info
                new["slides"] = all_slides[:n_orig]
                extra_slides = all_slides[n_orig:]
                paths = list(paths)
                paths[cta_i] = target
                if cta_i >= n_orig:
                    extra_paths = paths[n_orig:]
                await pipeline.send_post(context.bot, chat_id, job["id"], new, [target], [],
                                         numbers=[cta_i + 1], con_descrizione=False)
        if changed:
            await status.edit_text(f"Rifaccio le slide {', '.join(map(str, sorted(changed)))}…")
            new["slides"] = new["slides"][:n_orig]
            paths, new_failed = await images.render_all(new, originals, brand, jdir, only=changed,
                                                        existing=list(paths)[:n_orig])
            paths = paths + extra_paths
        new["slides"] = new["slides"][:n_orig] + extra_slides
        failed = sorted((old_failed - changed) | set(new_failed))
        new["slide_da_rifare"] = []
        new["_fallite"] = failed
        if old.get("_avviso") and not new.get("_avviso"):
            new.pop("_avviso", None)
        storage.update_job(job["id"], new, paths)
        await status.delete()
        if changed:
            nums = sorted(changed)
            # se la descrizione non è cambiata, si rimandano solo le slide rifatte
            same_desc = (new.get("descrizione") or "").strip() == (old.get("descrizione") or "").strip()
            await pipeline.send_post(context.bot, chat_id, job["id"], new, [paths[i - 1] for i in nums],
                                     failed, numbers=nums, con_descrizione=not same_desc)
            m = await pipeline.send_canva(context.bot, chat_id, job["id"], new, paths, failed)
            if m:
                storage.link_message(chat_id, m.message_id, job["id"])
        elif not wants_cta or (new.get("descrizione") or "").strip() != (old.get("descrizione") or "").strip():
            await pipeline.send_post(context.bot, chat_id, job["id"], new, paths, failed, only_text=True)
    except costi.TettoSpesa as e:
        await status.edit_text(str(e))
    except Exception:
        log.exception("Errore nella modifica del post %s", job["id"])
        await status.edit_text("Non sono riuscito ad applicare la modifica. Riprova riformulandola.")


# ---------------------------------------------------------------- slide inviate direttamente (album)

_albums: dict[str, dict] = {}
ALBUM_WAIT = 6  # secondi di attesa dopo l'ultima immagine: gli album inviati di seguito diventano un solo post


_sfondi_album: dict[str, str] = {}          # album di foto-sfondo -> categoria scritta nella didascalia
_recensioni_album: dict[str, tuple[str, str]] = {}   # album di recensioni: id album -> (pagina, nota)
_recensioni_risposte: set[str] = set()
_sfondi_esito: dict[str, dict] = {}


async def _salva_sfondo(update: Update, context: ContextTypes.DEFAULT_TYPE, file_id: str, cat: str, gruppo: str):
    """Aggiunge la foto agli sfondi delle storie della pagina del gruppo; un solo messaggio di riepilogo per album."""
    slug = pagine.corrente()
    es = _sfondi_esito.setdefault(gruppo, {"n": {}, "scritte": 0, "task": None, "attese": 0,
                                           "msg": update.effective_message,
                                           "riserva": update.effective_chat.id in _riserva_chat})
    es["attese"] += 1                        # foto ancora in lavorazione: il riepilogo aspetta anche queste
    if es["task"]:
        es["task"].cancel()
        es["task"] = None
    try:
        await _salva_una(context, slug, file_id, cat, es)
    except Exception as e:
        await update.effective_message.reply_text(f"Foto non salvata: {e}")
    finally:
        es["attese"] -= 1
    if es["attese"] > 0:
        return
    _programma_riepilogo(context, slug, gruppo, es)


async def _salva_una(context, slug: str, file_id: str, cat: str, es: dict):
    f = await context.bot.get_file(file_id)
    data = bytes(await f.download_as_bytearray())
    if es.get("riserva"):
        d = images.cartella_riserva()
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{int(time.time() * 1000)}_{file_id[-6:]}.jpg").write_bytes(data)
        es["n"]["riserva"] = es["n"].get("riserva", 0) + 1
        return
    categoria, scritte = await asyncio.to_thread(storie.aggiungi_sfondo, slug, data,
                                                 cat if cat in storie.SFONDI else None)
    es["n"][categoria] = es["n"].get(categoria, 0) + 1
    es["scritte"] += int(scritte)


def _programma_riepilogo(context, slug: str, gruppo: str, es: dict):
    async def riepilogo():
        try:
            await asyncio.sleep(8 if gruppo.startswith("modo-") else 4)
        except asyncio.CancelledError:
            return
        e = _sfondi_esito.pop(gruppo, None)
        _sfondi_album.pop(gruppo, None)
        if not e:
            return
        if not e["n"]:
            return
        chiuso = ""
        if e.get("riserva"):
            _sfondi_modo.pop(int(gruppo[5:]), None) if gruppo.startswith("modo-") else None
            _riserva_chat.discard(e["msg"].chat_id)
            await e["msg"].reply_text(f"Aggiunte {sum(e['n'].values())} foto di riserva per "
                                      f"{writer.load_brand().get('nome', slug)}. Ora ne hai {_conta_riserva()}.\n"
                                      "Comando chiuso: le prossime foto tornano a essere post.")
            return
        if gruppo.startswith("modo-"):          # /sfondi: arrivate le foto, il comando si chiude da solo
            _sfondi_modo.pop(int(gruppo[5:]), None)
            chiuso = "\nComando chiuso: le prossime foto tornano a essere post. Per altri sfondi riscrivi /sfondi."
        tot = sum(e["n"].values())
        parti = ", ".join(f"{n} {c.replace('_', ' ')}" for c, n in e["n"].items())
        testo = (f"Aggiunte {tot} foto agli sfondi delle storie di {writer.load_brand().get('nome', slug)}: {parti}.\n"
                 f"Ora: {storie.conta_sfondi(slug)}.")
        if e["scritte"]:
            testo += (f"\n⚠️ In {e['scritte']} foto ci sono scritte o @ di altre pagine: escono sotto il testo delle "
                      "storie, meglio sostituirle.")
        await e["msg"].reply_text(testo + chiuso)

    es["task"] = context.application.create_task(riepilogo())


async def on_media(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    msg = update.effective_message
    if msg.photo:
        file_id = msg.photo[-1].file_id
    elif msg.document and (msg.document.mime_type or "").startswith("image/"):
        file_id = msg.document.file_id
    else:
        return
    if re.match(r"^\s*(risposta|rispondi|domanda)\b", msg.caption or "", re.IGNORECASE):
        f = await context.bot.get_file(file_id)          # screenshot di un box domanda: risposta per le storie
        extra = re.sub(r"^\s*(risposta|rispondi|domanda)\s*:?\s*", "", msg.caption, flags=re.IGNORECASE)
        await _rispondi_domanda(update, context, bytes(await f.download_as_bytearray()), extra)
        return
    # foto per gli sfondi delle storie: didascalia "sfondo" (o "sfondo distante"); in un album basta sulla prima
    sm = re.match(r"^\s*/?sfond[oi](?:@\w+)?\b\s*:?\s*([\w ]*)$", msg.caption or "", re.IGNORECASE)
    mg = msg.media_group_id
    modo = _sfondi_modo.get(update.effective_chat.id, 0) > time.time() and not (msg.caption or "").strip()
    if sm or (mg and mg in _sfondi_album) or modo:
        if modo and not sm and not (mg and mg in _sfondi_album):
            cat = ""
            _sfondi_modo[update.effective_chat.id] = time.time() + SFONDI_MODO_MINUTI * 60   # ogni foto allunga
        elif sm:
            cat = sm.group(1).strip().lower().replace(" ", "_")
            cat = {"primo": "primo_piano", "primopiano": "primo_piano", "amica": "complice"}.get(cat, cat)
            if mg:
                _sfondi_album[mg] = cat
        else:
            cat = _sfondi_album[mg]
        if modo and not sm and not (mg and mg in _sfondi_album):
            gruppo = f"modo-{update.effective_chat.id}"     # tutte le foto dopo /sfondi = un solo riepilogo
        else:
            gruppo = mg or str(msg.message_id)
        await _salva_sfondo(update, context, file_id, cat, gruppo)
        return
    # recensioni dei clienti per l'archivio (Gabriele 13/12): didascalia "recensione" (+ nome pagina, facoltativo);
    # in un album basta sulla prima foto. Ogni foto diventa una recensione nella sezione Recensioni della pagina.
    rm = re.match(r"^\s*/?recension[ei](?:@\w+)?\b\s*:?\s*(.*)$", msg.caption or "", re.IGNORECASE | re.DOTALL)
    if rm or (mg and mg in _recensioni_album):
        if rm:
            resto = rm.group(1).strip()
            slug = pagine.trova(resto.split("\n")[0]) if resto else None
            nota = resto if not slug else "\n".join(resto.split("\n")[1:]).strip()
            slug = slug or pagine.di_chat(update.effective_chat.id) or pagine.corrente()
            if mg:
                _recensioni_album[mg] = (slug, nota)
        else:
            slug, nota = _recensioni_album[mg]
        anteprima = msg.photo[0].file_id if msg.photo and len(msg.photo) > 1 else file_id
        if not archivio.attivo():
            await msg.reply_text("L'archivio non è attivo (manca il collegamento a GitHub): recensione non salvata.")
            return
        archivio.recensione(slug, file_id, anteprima, nota)
        chiave = mg or str(msg.message_id)
        if chiave not in _recensioni_risposte:
            _recensioni_risposte.add(chiave)
            await msg.reply_text(f"Recensione salvata nell'archivio di {_nome(slug)}, sezione Recensioni."
                                 + (" Salvo anche le altre foto dell'album." if mg else ""))
        return
    cop = re.match(r"^\s*/?copertina\s*:?\s*([\w-]+)\s*$", msg.caption or "", re.IGNORECASE)
    if cop:   # copertina scelta per un manuale su questa pagina (Gabriele 13/12)
        from bot import copertine
        slug = pagine.di_chat(update.effective_chat.id)
        mid = cop.group(1).lower()
        if mid not in writer.catalogo_manuali(slug) and mid not in {m.get("id") for m in writer.load_brand().get("manuali", [])}:
            await msg.reply_text(f"Non conosco il manuale \"{mid}\" su {_nome(slug)}. Scrivi /copertina per l'elenco.")
            return
        f = await context.bot.get_file(file_id)
        data = bytes(await f.download_as_bytearray())
        from PIL import Image as _I
        import io as _io
        _I.open(_io.BytesIO(data)).convert("RGB").save(copertine.dir_copertine() / f"{mid}@{slug}.png", "PNG")
        await msg.reply_text(f"Copertina di \"{mid}\" salvata per {_nome(slug)}: da ora la uso nei post con il libro in mano.")
        return
    cm = re.match(r"^\s*cta\s*:?\s*([\w-]+)\s*$", msg.caption or "", re.IGNORECASE)
    if cm:   # slide CTA di AttraiSeduci da mettere in fondo ai caroselli
        brand = writer.load_brand()
        ids = {"segui"} | {m["id"] for m in brand.get("manuali", [])}
        k = cm.group(1).lower()
        if k not in ids:
            await msg.reply_text(f"Non conosco \"{k}\". Usa uno di questi: {', '.join(sorted(ids))}.")
            return
        f = await context.bot.get_file(file_id)
        pipeline.cta_dir().mkdir(parents=True, exist_ok=True)
        data = bytes(await f.download_as_bytearray())
        from PIL import Image as _I
        import io as _io
        _I.open(_io.BytesIO(data)).convert("RGB").save(pipeline.cta_dir() / f"{k}.jpg", "JPEG", quality=95)
        (pipeline.cta_dir() / f"{k}.manuale").write_text("caricata a mano")
        await msg.reply_text(f"Slide CTA \"{k}\" salvata: la metto in fondo ai caroselli con CTA {k}."
                             + (" Se manca quella di un manuale, uso questa." if k == "segui" else ""))
        return
    key = str(msg.chat_id)   # tutte le immagini inviate di seguito nella chat (anche più album) = un post
    album = _albums.setdefault(key, {"items": [], "caption": "", "first": msg, "task": None})
    album["items"].append((msg.message_id, file_id, bool(msg.photo)))
    if msg.caption:
        album["caption"] = msg.caption
    if album["task"]:
        album["task"].cancel()

    async def later():
        try:
            await asyncio.sleep(ALBUM_WAIT)
        except asyncio.CancelledError:
            return
        data = _albums.pop(key, None)
        if data:
            await process_album(update, context, data)

    album["task"] = context.application.create_task(later())


async def process_album(update: Update, context: ContextTypes.DEFAULT_TYPE, album: dict):
    first = album["first"]
    chat_id = first.chat_id
    items = sorted(album["items"])
    status = await first.reply_text(f"Ricevute {len(items)} slide, le preparo…")
    work = storage.start_work(chat_id, f"le {len(items)} slide che mi hai mandato")
    try:
        originals = []
        for _, file_id, _is_photo in items:
            f = await context.bot.get_file(file_id)
            originals.append(bytes(await f.download_as_bytearray()))
        # schermate del telefono: si tiene solo il post (senza barra, icone e didascalia di Instagram)
        originals = [await asyncio.to_thread(images.ritaglia_schermata_bytes, o) for o in originals]
        if any(is_photo for *_, is_photo in items):
            await first.reply_text("Consiglio: la prossima volta inviale come File (graffetta → File), "
                                   "così Telegram non le comprime e le slide restano in alta qualità.")
        caption = album["caption"].strip()
        url = instagram.find_post_url(caption) if caption else None
        if url:
            caption = caption.replace(url, "").strip()
        if len(originals) > 20:
            await first.reply_text(f"Hai mandato {len(originals)} immagini: Instagram accetta al massimo 20 slide "
                                   "per carosello, preparo le prime 20.")
            originals = originals[:20]
        src = instagram.SourcePost(url=url or f"telegram/{first.message_id}",
                                   owner="inviato", caption=caption, kind="Sidecar" if len(items) > 1 else "Image")
        brand = writer.load_brand()
        post, paths, failed = await pipeline.build_post(src, brand, str(first.message_id),
                                                        on_status=status.edit_text, originals=originals)
        post["_url"] = src.url or ""   # per l'archivio: lo stesso link rifatto sostituisce il vecchio
        job_id = storage.save_job(chat_id, update.effective_user.id, src.url, src.owner, post, paths)
        pipeline.after_save(job_id, src.url, post, paths, failed)
        await status.delete()
        await pipeline.send_post(context.bot, chat_id, job_id, post, paths, failed)
    except Exception as e:
        log.exception("Errore elaborando le slide inviate")
        await status.edit_text(_causa_errore(e, "le slide"))
    finally:
        storage.end_work(work)


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _authorized(update):
        return
    msg = update.effective_message
    text = (msg.text or msg.caption or "").strip()

    if re.match(r"^\s*sfond[oi]( aggiungi)?\s*$", text, re.IGNORECASE):   # "sfondi" scritto senza la barra
        _apri_sfondi(update.effective_chat.id)
        await msg.reply_text(_testo_modo_sfondi(pagine.corrente()))
        return
    if re.match(r"^\s*sfond[oi] fine\s*$", text, re.IGNORECASE):
        _sfondi_modo.pop(update.effective_chat.id, None)
        await msg.reply_text(f"Fatto. Sfondi delle storie: {storie.conta_sfondi(pagine.corrente())}.")
        return

    sm = re.match(r"^\s*(segnala|problema)\s*:?\s*(.+)$", text, re.IGNORECASE | re.DOTALL)
    if sm:
        jid = None
        if msg.reply_to_message:
            jid = storage.job_for_message(update.effective_chat.id, msg.reply_to_message.message_id)
        if not jid:
            last = storage.last_job(update.effective_chat.id)
            jid = last["id"] if last else None
        diagnostica.record_report(jid, sm.group(2).strip(), update.effective_user.id)
        await msg.reply_text("Segnalazione salvata" + (f" sul post {jid}" if jid else "")
                             + ": la mando subito a Claude con le immagini del post. Stanotte la corregge "
                               "e la aggiunge alle prove fisse; domattina ti arriva il riepilogo.")

        async def invia():                     # niente /diagnosi: il post segnalato parte subito
            try:
                res = await asyncio.to_thread(diagnostica.upload_daily, 72)
                log.info("Segnalazione caricata: %s", res)
            except Exception:
                log.exception("Segnalazione non caricata subito (riprovo stanotte)")
        if diagnostica.enabled():
            context.application.create_task(invia())
        return

    m = re.match(r"^\s*regola\s*:\s*(.+)$", text, re.IGNORECASE | re.DOTALL)
    if m:
        rid = storage.add_rule(m.group(1).strip(), update.effective_user.id)
        await msg.reply_text(f"Regola {rid} salvata: la applico da ora a ogni post.")
        return

    urls = list(dict.fromkeys(u for u in (instagram.find_post_url(part) for part in text.split()) if u))
    if "instagram" in text.lower() and not urls:
        log.info("Link Instagram non riconosciuto: %s", text[:200])
        await msg.reply_text("Ho visto un link di Instagram ma non riesco a leggerlo: mandami il link del post "
                             "copiato da \"Condividi → Copia link\".")
        return
    for u in urls:
        log.info("Link ricevuto: %s", u)
    if urls:
        for u in urls:
            context.application.create_task(process_link(update, context, u))
        return

    job = None
    if msg.reply_to_message:
        jid = storage.job_for_message(update.effective_chat.id, msg.reply_to_message.message_id)
        job = storage.get_job(jid) if jid else None
    if update.effective_chat.type != "private":
        # nei gruppi si parla anche tra voi: il bot interviene solo se rispondete a un suo messaggio
        rep = msg.reply_to_message
        if not job and not (rep and rep.from_user and rep.from_user.id == context.bot.id):
            return
    job = job or storage.last_job(update.effective_chat.id)
    if job:
        # 11/11: risposta a una slide precisa ("…_slide_03.jpg"): la correzione vale per QUELLA slide
        n_sl = _slide_del_messaggio(msg.reply_to_message)
        if n_sl and not re.search(r"\bslide\s*\d+|\b\d+[ªa°]?\s*slide", text, re.IGNORECASE):
            text = f"Slide {n_sl} (solo questa, le altre restano com'sono): {text}"
        await process_revision(update, context, job, text)
    else:
        await _manda_lungo(msg, HELP)


def _causa_errore(e: Exception, cosa: str) -> str:
    """Messaggio chiaro con la causa vera, invece di "controlla i log su Render" (Gabriele 12/11)."""
    from bot import costi
    if isinstance(e, costi.TettoSpesa):
        return f"{e} (oggi spesi {costi.speso_oggi():.2f} €)"
    t = f"{type(e).__name__}: {e}".lower()
    if "apify" in t and ("token" in t or "user was not found" in t):
        return ("Non riesco a scaricare il post: Apify rifiuta la chiave (APIFY_TOKEN non valido o account Apify "
                "scaduto). Va rigenerata su console.apify.com → Settings → API & Integrations e incollata su Render "
                "in Environment → APIFY_TOKEN. Finché non si sistema, nessun link funziona.")
    if "apify" in t and ("usage" in t or "limit" in t or "credit" in t or "payment" in t):
        return "Non riesco a scaricare il post: il credito di Apify è finito. Va ricaricato su console.apify.com."
    if "anthropic" in t and ("credit" in t or "billing" in t):
        return "Non riesco a scrivere i testi: il credito di Claude (Anthropic) è finito. Va ricaricato su console.anthropic.com."
    if "openai" in t and ("billing" in t or "quota" in t):
        return "Non riesco a rifare le immagini: il credito di OpenAI è finito. Va ricaricato su platform.openai.com."
    if "troncata" in t:
        return (f"Non sono riuscito a preparare {cosa}: è troppo lungo anche con il doppio dello spazio. "
                "Prova a mandarmelo di nuovo, oppure dimmi quali slide tenere.")
    return f"Qualcosa è andato storto mentre preparavo {cosa} ({type(e).__name__}). Riprova tra un minuto."


def _slide_del_messaggio(rep) -> int | None:
    """Numero della slide del messaggio a cui si risponde: dal nome del file (…_slide_03.jpg) o dalla didascalia."""
    if not rep:
        return None
    nomi = [getattr(rep.document, "file_name", "") or ""] if rep.document else []
    nomi.append(rep.caption or "")
    for t in nomi:
        m = re.search(r"slide[_ ]?0*(\d+)", t, re.IGNORECASE)
        if m:
            return int(m.group(1))
    return None


# ---------------------------------------------------------------- avvio

def _destinatari(slug: str) -> list[int]:
    """Dove arrivano report, caroselli e studio di una pagina: il suo gruppo; per la pagina principale senza
    gruppo, la chat privata come sempre. Si decide al momento, così un gruppo collegato dopo l'avvio vale subito."""
    g = pagine.gruppo_di(slug)
    if g:
        return [g]
    if slug == pagine.PRINCIPALE:
        return sorted(config.REPORT_CHAT_IDS or config.ALLOWED_USER_IDS)
    return []


def _brand_di(slug: str) -> dict:
    pagine.imposta(slug)
    return writer.load_brand()


def _schedule_crea(app: Application, slug: str):
    """Ogni mattina N caroselli originali da zero (scheda della pagina: crea.al_giorno, crea.ora)."""
    brand = _brand_di(slug)
    cfg = (brand.get("crea") or {})
    n = int(cfg.get("al_giorno", 0) or 0)
    if n <= 0 or not cfg.get("ora"):
        return
    tz = ZoneInfo((brand.get("report") or {}).get("fuso", "Europe/Rome"))
    at = datetime.strptime(str(cfg["ora"]), "%H:%M").time().replace(tzinfo=tz)

    async def job(context: ContextTypes.DEFAULT_TYPE):
        pagine.imposta(slug)
        chat_ids = _destinatari(slug)
        if not chat_ids:
            return
        uid = sorted(config.ALLOWED_USER_IDS)[0] if config.ALLOWED_USER_IDS else chat_ids[0]
        for k in range(n):
            await _crea_one(context.bot, chat_ids[0], uid if chat_ids[0] < 0 else chat_ids[0], "",
                            f" ({k + 1} di {n} di oggi)")

    app.job_queue.run_daily(job, time=at, name=f"crea_mattutino_{slug}")
    log.info("%s: caroselli da zero programmati, %s ogni giorno alle %s", slug, n, cfg["ora"])


def _schedule_report(app: Application, slug: str):
    brand = _brand_di(slug)
    cfg = (brand.get("report") or {})
    if not cfg.get("ora"):
        log.info("%s: report mattutino disattivato (report.ora vuoto).", slug)
        return
    tz = ZoneInfo(cfg.get("fuso", "Europe/Rome"))
    at = datetime.strptime(str(cfg["ora"]), "%H:%M").time().replace(tzinfo=tz)

    async def job(context: ContextTypes.DEFAULT_TYPE):
        pagine.imposta(slug)
        chat_ids = _destinatari(slug)
        if chat_ids:
            await report.run_report(context.bot, chat_ids)

    app.job_queue.run_daily(job, time=at, name=f"report_mattutino_{slug}")

    # il perché dei post migliori non si manda più (richiesta di Gabriele, 1/11): solo i link nel report
    log.info("%s: report programmato ogni giorno alle %s (%s) per %s", slug, cfg["ora"], tz, _destinatari(slug))


def _schedule_analysis(app: Application, slug: str):
    """Ogni notte rifà da solo lo studio della pagina (guida di stile, CTA migliori, testi delle slide CTA,
    risultati dei post del bot): /analizza non serve più. Il riepilogo arriva solo il lunedì, gli errori sempre.
    Se lo studio non è mai stato fatto, parte subito all'avvio."""
    brand = _brand_di(slug)
    cfg = (brand.get("studio") or {})
    if cfg.get("attivo", True) is False:
        return
    tz = ZoneInfo((brand.get("report") or {}).get("fuso", "Europe/Rome"))
    at = datetime.strptime(str(cfg.get("ora", "07:30")), "%H:%M").time().replace(tzinfo=tz)

    async def job(context: ContextTypes.DEFAULT_TYPE):
        pagine.imposta(slug)
        chat_ids = _destinatari(slug)
        b = writer.load_brand()
        if slug != pagine.PRINCIPALE and not (b.get("handle") and chat_ids):
            return                                               # pagina non ancora avviata: niente costi
        ogni = float((b.get("studio") or {}).get("ogni_giorni", 3) or 1)
        fresco = False
        try:
            ultimo = datetime.fromisoformat(str(writer.load_style().get("creato")))
            fresco = (not (context.job.data or {}).get("primo")
                      and (datetime.now(ultimo.tzinfo) - ultimo).total_seconds() < (ogni - 0.2) * 86400)
        except (TypeError, ValueError):
            pass
        if fresco:
            # studio della pagina ancora fresco: si rifà solo lo studio della nicchia, se è il suo giorno
            if analysis.nicchia_da_rifare(b):
                try:
                    style = await asyncio.to_thread(analysis.aggiorna_studio_virali, b, writer.load_style())
                    await asyncio.to_thread(analysis.salva_stile, style)
                    pass                                         # lo studio si legge con /studio, niente messaggi lunghi
                except Exception:
                    log.exception("Studio della nicchia di %s fallito", slug)
            return
        try:
            style = await asyncio.to_thread(analysis.run_analysis, b)
        except Exception as e:
            log.exception("Studio della pagina %s fallito", slug)
            for c in chat_ids:
                await context.bot.send_message(c, f"Studio di {b.get('nome')} non riuscito: {str(e)[:300]}")
            return
        # lo studio della nicchia NON si manda da solo (Gabriele: niente messaggi lunghi): si legge con /studio
        # lo studio si fa una volta a settimana: il riepilogo (con l'analisi delle CTA) arriva subito dopo
        fb = style.get("feedback_bot") or {}
        righe = [f"Studio settimanale di {b.get('nome')} aggiornato su {style['post_analizzati']} post."]
        if fb.get("pubblicati_dal_bot"):
            righe.append(f"Post preparati dal bot e pubblicati: {fb['pubblicati_dal_bot']}, "
                         f"rendimento medio {fb.get('rendimento_medio')}x la media della pagina.")
            for nome, chiave in (("Hook", "per_hook"), ("CTA", "per_cta")):
                d = fb.get(chiave) or {}
                if d:
                    righe.append(nome + ": " + "; ".join(f"{k} {v['rendimento']}x" for k, v in list(d.items())[:5]))
        top = style.get("cta_migliori") or []
        if top:
            righe.append("CTA migliore: " + top[0]["testo"][:200])
        if not instagram_api.enabled() or style.get("fonte_numeri") != "statistiche Instagram":
            righe.append("⚠️ Statistiche Instagram non disponibili: le CTA sono valutate solo su like e commenti, "
                         "non sui clic e sui follow veri. Scrivi /statistiche per vedere l'errore.")
        conv_txt = analysis.report_cta(style.get("cta_conversioni") or {})
        for c in chat_ids:
            await context.bot.send_message(c, "\n".join(righe))
            if conv_txt:
                for k in range(0, len(conv_txt), 3800):
                    await context.bot.send_message(c, conv_txt[k:k + 3800], disable_web_page_preview=True)

    app.job_queue.run_daily(job, time=at, name=f"studio_giornaliero_{slug}")
    if slug == pagine.PRINCIPALE and "testi_slide_cta" not in writer.load_style():   # mai fatto
        app.job_queue.run_once(job, when=120, data={"primo": True}, name="primo_studio")

    if slug == pagine.PRINCIPALE:
        async def refresh(context: ContextTypes.DEFAULT_TYPE):   # la chiave Instagram dura 60 giorni: la rinnoviamo ogni settimana
            pagine.imposta(slug)
            if instagram_api.enabled():
                ok = await asyncio.to_thread(instagram_api.refresh_token)
                log.info("Rinnovo chiave Instagram: %s", "ok" if ok else "non riuscito")

        app.job_queue.run_daily(refresh, time=at, days=(3,), name="rinnovo_token_instagram")


def _schedule_diagnostics(app: Application):
    """Ogni notte alle 2:30 carica su GitHub il rapporto con slide fallite e segnalazioni."""
    tz = ZoneInfo((writer.load_brand().get("report") or {}).get("fuso", "Europe/Rome"))
    at = datetime.strptime("02:30", "%H:%M").time().replace(tzinfo=tz)

    async def job(context: ContextTypes.DEFAULT_TYPE):
        pagine.imposta(pagine.PRINCIPALE)
        try:
            res = await asyncio.to_thread(diagnostica.upload_daily)
            log.info(res)
        except Exception:
            log.exception("Rapporto notturno non caricato")

    app.job_queue.run_daily(job, time=at, name="rapporto_notturno")
    # 26/11: i link messi in coda perché il tetto di spesa era finito si fanno appena il tetto si azzera
    # (il conteggio della spesa riparte a mezzanotte UTC, cioè all'1 di notte in Italia)
    from datetime import time as _t
    app.job_queue.run_daily(_svuota_coda, time=_t(1, 10, tzinfo=ZoneInfo("Europe/Rome")), name="coda_tetto")
    app.job_queue.run_repeating(_svuota_coda_instagram, interval=1800, first=90, name="coda_instagram")
    log.info("Studio della pagina programmato ogni settimana alle %s", at)


def _low_memory_restart():
    """Python su Linux tende a tenere la memoria già usata per le immagini: con MALLOC_ARENA_MAX=2
    la restituisce e il server (512 MB) non si riempie. Va impostato prima dell'avvio, quindi si riparte una volta."""
    import os
    import sys
    if os.environ.get("MALLOC_ARENA_MAX") is None:
        os.environ["MALLOC_ARENA_MAX"] = "2"
        os.execv(sys.executable, [sys.executable, "-m", "bot.main"])


def _cleanup_old_jobs(days: int = 10) -> int:
    """Cancella dal disco le cartelle dei post più vecchie di `days` giorni (il disco è da 1 GB)."""
    import shutil
    import time
    root = config.DATA_DIR / "jobs"
    if not root.exists():
        return 0
    limit, n = time.time() - days * 86400, 0
    for d in root.iterdir():
        try:
            if d.is_dir() and d.stat().st_mtime < limit:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
        except OSError:
            pass
    return n


def _libera_disco(max_mb: int = 650, fino_a_mb: int = 450) -> int:
    """Il disco è da 1 GB: se le cartelle dei post di tutte le pagine superano max_mb, si cancellano le più
    vecchie (di qualunque pagina) finché si scende sotto fino_a_mb. Si tengono sempre quelle delle ultime 6 ore,
    così un post appena mandato si può ancora correggere."""
    import shutil
    import time
    cartelle = []
    for slug in pagine.elenco():
        root = pagine.data_dir(slug) / "jobs"
        if not root.exists():
            continue
        for d in root.iterdir():
            try:
                if d.is_dir():
                    size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
                    cartelle.append((d.stat().st_mtime, size, d))
            except OSError:
                pass
    totale = sum(c[1] for c in cartelle)
    if totale <= max_mb * 1024 * 1024:
        return 0
    n, recenti = 0, time.time() - 6 * 3600
    for mtime, size, d in sorted(cartelle):
        if totale <= fino_a_mb * 1024 * 1024 or mtime > recenti:
            break
        shutil.rmtree(d, ignore_errors=True)
        totale -= size
        n += 1
    log.info("Disco: cancellate %s cartelle di post vecchi, ora %.0f MB", n, totale / 1024 / 1024)
    return n


def main():
    _low_memory_restart()
    missing = config.missing_keys()
    if missing:
        raise SystemExit(f"Mancano queste variabili d'ambiente: {', '.join(missing)}")
    if not config.ALLOWED_USER_IDS:
        log.warning("ALLOWED_USER_IDS è vuoto: il bot risponderà a tutti solo con il loro ID.")
    storage._db()
    async def _menu(application: Application):
        """Menu dei comandi che Telegram mostra scrivendo "/" o col pulsante Menu."""
        from telegram import BotCommand
        log.info("Avvio: collegato a Telegram, imposto il menu")
        from bot import costi
        loop = asyncio.get_running_loop()
        destinatari = sorted(config.REPORT_CHAT_IDS or config.ALLOWED_USER_IDS)

        def _avvisa(testo: str):          # chiamata anche dai thread: si passa dal loop del bot
            for cid in destinatari:
                asyncio.run_coroutine_threadsafe(application.bot.send_message(cid, testo), loop)
        costi.avvisa = _avvisa
        try:   # il sito dell'archivio carica le slide aggiunte a mano su questa chat (Gabriele 01/12)
            from bot import archivio
            if destinatari:
                archivio.deposito(min(config.ALLOWED_USER_IDS or destinatari))
        except Exception:
            log.exception("Archivio: deposito non impostato")
        try:   # Studio Video: monta i video caricati dal sito, a bassa priorità (Gabriele 01/12)
            from bot import studio
            studio.avvia()
        except Exception:
            log.exception("Studio Video non avviato")
        try:
            await application.bot.set_my_commands(
                [BotCommand(c, short) for _g, cmds in COMMANDS for c, short, _l in cmds])
        except Exception:
            log.exception("Menu comandi non impostato")

    app = (Application.builder().token(config.TELEGRAM_BOT_TOKEN).concurrent_updates(True)
           .connect_timeout(15).read_timeout(30).write_timeout(60).pool_timeout(15)
           .get_updates_connect_timeout(15).get_updates_read_timeout(40).get_updates_pool_timeout(15)
           .post_init(_menu).build())
    app.add_handler(TypeHandler(Update, _set_page), group=-1)     # la pagina del gruppo, prima di ogni altra cosa
    app.add_handler(CommandHandler(["start", "aiuto", "help", "comandi"], cmd_start))
    app.add_handler(CommandHandler("collega", cmd_collega))
    app.add_handler(CommandHandler("pagina", cmd_pagina))
    app.add_handler(CommandHandler("id", cmd_id))
    app.add_handler(CommandHandler("coda", cmd_coda))
    app.add_handler(CommandHandler("regole", cmd_regole))
    app.add_handler(CommandHandler("togli", cmd_togli))
    app.add_handler(CommandHandler("pagine", cmd_pagine))
    app.add_handler(CommandHandler(["aggiungi", "aggiungicollaboratori", "aggiungicollaboratore"], cmd_aggiungi))
    app.add_handler(CommandHandler("studia", cmd_studia))
    app.add_handler(CommandHandler(["rimuovi", "toglicollaboratori", "toglicollaboratore"], cmd_rimuovi))
    app.add_handler(CommandHandler("migliori", cmd_migliori))
    app.add_handler(CommandHandler("report", cmd_report))
    app.add_handler(CommandHandler("diagnosi", cmd_diagnosi))
    app.add_handler(CommandHandler("altri", cmd_altri))
    app.add_handler(CommandHandler("statistiche", cmd_statistiche))
    app.add_handler(CommandHandler("costi", cmd_costi))
    app.add_handler(CommandHandler("tetto", cmd_tetto))
    app.add_handler(CommandHandler(["voti", "scarti"], cmd_voti))
    app.add_handler(CallbackQueryHandler(on_voto, pattern=r"^v:"))
    app.add_handler(CommandHandler("analizza", cmd_analizza))
    app.add_handler(CommandHandler("stile", cmd_stile))
    app.add_handler(CommandHandler("studio", cmd_studio))
    app.add_handler(CommandHandler("crea", cmd_crea))
    app.add_handler(CommandHandler("dialogo", cmd_dialogo))
    app.add_handler(CommandHandler("pose", cmd_pose))
    app.add_handler(CommandHandler("rifai_scartati", cmd_rifai_scartati))
    app.add_handler(CommandHandler("schemivideo", cmd_schemivideo))
    app.add_handler(CommandHandler("video", cmd_video))
    app.add_handler(CommandHandler(["storie", "storia"], cmd_storie))     # /storia: errore di battitura comune
    app.add_handler(CommandHandler("risposta", cmd_risposta))
    app.add_handler(CommandHandler("strutture", cmd_strutture))
    app.add_handler(CommandHandler(["sfondi", "sfondo"], cmd_sfondi))
    app.add_handler(CommandHandler("riserva", cmd_riserva))
    app.add_handler(CommandHandler(["temistorie", "temi_storie", "temi"], cmd_temi))
    app.add_handler(CommandHandler(["citazione", "citazioni"], cmd_citazione))
    app.add_handler(CommandHandler(["copertina", "copertine"], cmd_copertina))
    app.add_handler(CommandHandler(["frase", "frasi", "reel"], cmd_frase))
    app.add_handler(CommandHandler(["spiega", "frasespiegata"], cmd_spiega))
    app.add_handler(CommandHandler(["fontfrase", "font"], cmd_fontfrase))
    app.add_handler(CommandHandler(["aggiornacta", "aggiorna_cta"], cmd_aggiornacta))
    app.add_handler(CommandHandler(["autorizza", "togli", "autorizzati"], cmd_autorizza))
    app.add_handler(CommandHandler(["analizzareel", "reel"], cmd_analizzareel))
    app.add_handler(CommandHandler("raccogli", cmd_raccogli))
    app.add_handler(CommandHandler(["copione", "script"], cmd_copione))
    app.add_handler(CommandHandler("manuali", cmd_manuali))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, on_media))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    async def notify_restart(context: ContextTypes.DEFAULT_TYPE):
        lavori = []
        for slug in pagine.elenco():
            pagine.imposta(slug)
            lavori += storage.pop_unfinished()
        for w in lavori:
            try:
                await context.bot.send_message(
                    w["chat_id"], f"Il bot si è riavviato (aggiornamento o memoria del server piena) mentre lavorava: "
                                  f"rimandami {w['descrizione']}.")
            except Exception:
                log.warning("Avviso di riavvio non inviato a %s", w["chat_id"])

    app.job_queue.run_once(notify_restart, when=5, name="avviso_riavvio")

    async def cleanup(context: ContextTypes.DEFAULT_TYPE):
        n = 0
        for slug in pagine.elenco():
            pagine.imposta(slug)
            n += await asyncio.to_thread(_cleanup_old_jobs, 5)
        pagine.imposta(pagine.PRINCIPALE)
        n += await asyncio.to_thread(_libera_disco)
        if n:
            log.info("Pulizia disco: cancellate %s cartelle di post vecchi", n)
    # ogni ora (e subito all'avvio): con 20-25 post al giorno il disco da 1 GB si riempiva in pochi giorni
    app.job_queue.run_repeating(cleanup, interval=3600, first=30, name="pulizia_disco")

    async def archivio_cancellati(ctx):
        """Gabriele 11/12: se cancella un post da Telegram l'ha già pubblicato, quindi esce dall'archivio. Telegram non
        avvisa il bot delle cancellazioni: si prova a "ritoccare" i pulsanti delle slide (che non ne hanno). Se il
        messaggio c'è, Telegram risponde "non modificato" e non cambia nulla; se è stato cancellato, "non trovato".
        Il post esce dall'archivio solo se TUTTE le sue slide sono state cancellate."""
        from telegram.error import BadRequest
        from . import archivio
        try:
            schede = await asyncio.to_thread(archivio.schede_su_telegram)
        except Exception as e:
            log.warning("Archivio: controllo cancellati non riuscito (%s)", e)
            return
        for path, sc in schede:
            tg = sc["tg"]
            sparite = 0
            for mid in tg["msg"]:
                try:
                    await ctx.bot.edit_message_reply_markup(tg["chat"], mid, reply_markup=None)
                    break                                   # modificato: il messaggio c'è (non dovrebbe succedere)
                except BadRequest as e:
                    m = str(e).lower()
                    if "not found" in m:
                        sparite += 1
                        continue
                    break                                   # "not modified" o altro: il messaggio c'è
                except Exception:
                    break
                finally:
                    await asyncio.sleep(0.4)
            if sparite == len(tg["msg"]):
                await asyncio.to_thread(archivio.togli, path)
    app.job_queue.run_repeating(archivio_cancellati, interval=1800, first=300, name="archivio_cancellati")
    for slug in pagine.elenco():                      # ogni pagina ha il suo report, i suoi caroselli e il suo studio
        if _brand_di(slug).get("in_pausa"):
            log.info("%s: in pausa, niente report né studio", slug)
            continue
        try:
            _schedule_report(app, slug)
            _schedule_crea(app, slug)
            _schedule_dialoghi(app, slug)
            _schedule_analysis(app, slug)
        except Exception:
            log.exception("Programmazione della pagina %s non riuscita", slug)
    pagine.imposta(pagine.PRINCIPALE)
    _schedule_diagnostics(app)
    log.info("Bot avviato.")

    import os
    import socket
    import threading
    _partito = threading.Event()

    def _rete():                      # diagnosi 20/11: il nome di Telegram si risolve? (blocchi DNS)
        t0 = time.time()
        try:
            ip = socket.getaddrinfo("api.telegram.org", 443)[0][4][0]
            log.info("Avvio: api.telegram.org -> %s in %.1fs", ip, time.time() - t0)
            for host in ("api.telegram.org", "api.anthropic.com", "github.com"):
                t1 = time.time()
                try:
                    socket.create_connection((host, 443), timeout=10).close()
                    log.info("Rete: connessione a %s riuscita in %.1fs", host, time.time() - t1)
                except Exception as e:
                    log.warning("Rete: connessione a %s FALLITA dopo %.1fs (%s)", host, time.time() - t1,
                                type(e).__name__)
            import httpx
            for nome, url in (("pagina Telegram", "https://api.telegram.org/"),
                              ("getMe del bot", f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/getMe")):
                t1 = time.time()
                try:
                    r = httpx.get(url, timeout=20)
                    log.info("Rete: %s -> HTTP %s in %.1fs", nome, r.status_code, time.time() - t1)
                except Exception as e:
                    log.warning("Rete: %s FALLITA dopo %.1fs (%s)", nome, time.time() - t1, type(e).__name__)
        except Exception as e:
            log.warning("Avvio: api.telegram.org non raggiungibile (%s)", e)

    def _guardia():                   # se dopo 3 minuti non legge ancora i messaggi, esce e Render lo riavvia
        if not _partito.wait(180):
            log.error("Avvio bloccato da 3 minuti nel collegamento a Telegram: riavvio")
            os._exit(1)
    import faulthandler
    import sys
    faulthandler.dump_traceback_later(75, repeat=False, file=sys.stderr)   # diagnosi: dove resta fermo l'avvio
    threading.Thread(target=_rete, daemon=True).start()
    threading.Thread(target=_guardia, daemon=True).start()

    async def _battito(context):      # diagnosi 20/11: il bot sta davvero leggendo i messaggi da Telegram?
        _partito.set()
        faulthandler.cancel_dump_traceback_later()
        up = context.application.updater
        try:
            me = await context.bot.get_me()
            log.info("Battito: collegato a Telegram come @%s, lettura messaggi attiva=%s", me.username,
                     bool(up and up.running))
        except Exception as e:
            log.warning("Battito: Telegram non risponde (%s)", type(e).__name__)
    app.job_queue.run_repeating(_battito, interval=120, first=20)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
