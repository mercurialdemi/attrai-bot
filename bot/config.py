"""Impostazioni del bot, lette dalle variabili d'ambiente (su Render: scheda Environment)."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


# --- Chiavi obbligatorie ---
TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")
ANTHROPIC_API_KEY = _env("ANTHROPIC_API_KEY")
GEMINI_API_KEY = _env("GEMINI_API_KEY")
APIFY_TOKEN = _env("APIFY_TOKEN")

# --- Chi può usare il bot (ID Telegram separati da virgola: tu e il tuo socio) ---
ALLOWED_USER_IDS = {
    int(x) for x in (_env("ALLOWED_USER_IDS") + "," + _env("SOCI_IDS")).replace(" ", "").split(",") if x.isdigit()
}
# SOCI_IDS: ID Telegram dei soci aggiunti dopo (stesso accesso, ricevono anche il report)
_SOCI = {int(x) for x in _env("SOCI_IDS").replace(" ", "").split(",") if x.isdigit()}

# --- Chi riceve il report (se vuoto: tutti gli ALLOWED_USER_IDS) ---
REPORT_CHAT_IDS = {
    int(x) for x in _env("REPORT_CHAT_IDS").replace(" ", "").split(",") if x.lstrip("-").isdigit()
}
if REPORT_CHAT_IDS:
    REPORT_CHAT_IDS |= _SOCI

# --- Modelli (cambiabili senza toccare il codice) ---
CLAUDE_MODEL = _env("CLAUDE_MODEL", "claude-sonnet-5-5")
# La descrizione è il testo che vende: la scrive il modello più forte nella scrittura (una chiamata per post)
CAPTION_MODEL = _env("CAPTION_MODEL", "claude-opus-5-5")
# Gabriele 13/12: la descrizione la proviamo con Sonnet per un po' (costava 0,28 € a post con Opus). "alto" = Opus.
DESCRIZIONE_LIVELLO = _env("DESCRIZIONE_LIVELLO", "medio")
# lettura e prima traduzione delle slide (posizioni, colori, blocchi): il testo poi lo riscrive la rilettura
# 26/11: Sonnet (metà prezzo di Opus): questo passaggio legge la slide e fa una prima traduzione, ma il testo
# italiano finale lo riscrive la rilettura con CAPTION_MODEL, quindi la qualità del testo resta la stessa
# 09/12 (Gabriele: "spende troppo"): sul server la vecchia variabile SLIDES_MODEL la portava su Opus; ora si legge
# SLIDES_MODEL_LETTURA, e di base è Sonnet (metà prezzo, il testo finale lo riscrive comunque la rilettura con Opus)
SLIDES_MODEL = _env("SLIDES_MODEL_LETTURA", "claude-sonnet-5-5")
# cache delle istruzioni: 5 minuti (scrittura 1,25x) invece di 1 ora (scrittura 2x). I post arrivano a gruppi e da
# pagine diverse (istruzioni diverse): con la cache di un'ora quasi ogni post pagava la scrittura al doppio
CACHE_ORA = _env("CACHE_ORA", "off").lower() in ("on", "1", "si", "sì", "true")
# correzioni: di base il modello più economico; "livello medio" / "livello alto" nel messaggio le fanno salire
REVISE_MODEL = _env("REVISE_MODEL", "claude-haiku-5-5")
GEMINI_IMAGE_MODEL = _env("GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image")
OPENAI_API_KEY = _env("OPENAI_API_KEY")
# 13/12 (Gabriele: "far tradurre le slide a ChatGPT e la descrizione, che costa poco"): traduzione, rilettura e
# descrizione passano a un modello OpenAI economico. TESTO_MOTORE=claude su Render riporta tutto su Claude.
TESTO_MOTORE = (_env("TESTO_MOTORE", "") or ("openai" if OPENAI_API_KEY else "claude")).lower()
# Gabriele 17/12 ("il testo deve essere più fluido", "altri modelli di ChatGPT che costano poco di più ma meno di
# Claude"): GPT-6.1 Terra, 1 $/5 $ per milione di token contro 0,75/4,50 di gpt-5.4-mini, molto più bravo a
# scrivere. Variabile nuova (OPENAI_MODELLO_TESTO) così la vecchia impostata su Render non lo blocca; se il
# modello non è disponibile sull'account si torna da solo a gpt-5.4-mini.
# 18/12 sera, Gabriele: "la versione che costa di più mi fa i post peggio di prima". Terra con gli strumenti va
# usato senza ragionamento (reasoning_effort='none') e così scrive peggio; i prompt erano tarati su gpt-5.4-mini.
# Si torna al mini.
OPENAI_TEXT_MODEL = _env("OPENAI_MODELLO_TESTO", "gpt-5.4-mini")
OPENAI_TEXT_FALLBACK = _env("OPENAI_MODELLO_RISERVA", "gpt-5.4-mini")
RILETTURA_MOTORE = _env("RILETTURA_MOTORE", "claude").lower()   # 02/01: rilettura finale dell'italiano con Sonnet
OPENAI_TEXT_EFFORT = _env("OPENAI_TEXT_EFFORT", "low")   # ragionamento: low | medium | high
OPENAI_IMAGE_MODEL = _env("OPENAI_IMAGE_MODEL", "gpt-image-2.5-sunburst")   # il migliore nelle modifiche e nel testo piccolo
OPENAI_IMAGE_QUALITY = _env("OPENAI_IMAGE_QUALITY", "high")
# Motore per le immagini che il codice non sa fare (uno solo, per non pagare due volte):
#   openai (predefinito se c'è la sua chiave) = OpenAI riscrive direttamente il testo italiano sulla slide
#   gemini            = solo Gemini
#   gemini-poi-openai = prima Gemini, OpenAI solo se Gemini fallisce
MOTORE_IMMAGINI = (_env("MOTORE_IMMAGINI", "") or ("openai" if OPENAI_API_KEY else "gemini")).lower()
APIFY_ACTOR = _env("APIFY_ACTOR", "apify/instagram-scraper")
# Per i post con limite d'età: cookie di un account Instagram secondario ("sessionid=...; csrftoken=...")
# e l'attore Apify che li accetta. Si usano solo quando la lettura normale viene bloccata.
INSTAGRAM_COOKIES = _env("INSTAGRAM_COOKIES")
# API ufficiale di Instagram per le statistiche vere della nostra pagina (copertura, salvataggi, clic sul link...)
INSTAGRAM_TOKEN = _env("INSTAGRAM_TOKEN")
IG_API_VERSION = _env("IG_API_VERSION", "v23.0")
# Rapporto notturno su GitHub (ramo "diagnostica") per il miglioramento automatico del codice
GITHUB_TOKEN = _env("GITHUB_TOKEN")
GITHUB_REPO = _env("GITHUB_REPO", "mercurialdemi/attrai-bot")
DIAG_BRANCH = _env("DIAG_BRANCH", "diagnostica")
PROXY_PAESE = _env("PROXY_PAESE", "IT")   # paese da cui si legge Instagram con i cookie (lo stesso dell'account)
APIFY_LOGIN_ACTOR = _env("APIFY_LOGIN_ACTOR", "fmchisti/instagram-posts-scraper")
# Modello economico che controlla ogni slide prodotta da Gemini (testo giusto, niente residui)
CHECK_MODEL = _env("CHECK_MODEL", "claude-haiku-5-5")
# storie: scrittura e revisione da editor (la qualità del testo è tutto, costa pochi centesimi a serie)
STORIE_MODEL = _env("STORIE_MODEL", "claude-opus-5-5")
# analisi del perché dei post (report e studio): Sonnet basta e costa molto meno di Opus
ANALYSIS_MODEL = _env("ANALYSIS_MODEL", "claude-sonnet-5-5")
SLIDE_CHECK = _env("SLIDE_CHECK", "on").lower() not in ("off", "0", "no", "false")
SLIDE_ATTEMPTS = int(_env("SLIDE_ATTEMPTS", "2"))   # tentativi Gemini per slide prima di segnalarla

# "codice"  = (consigliato) Gemini cancella solo il testo, il testo italiano di Claude lo scrive il codice.
# "gemini"  = Gemini riscrive il testo in italiano direttamente sulla slide originale (stesso stile).
# "overlay" = Gemini pulisce la slide da testi e watermark, il testo italiano lo scrive il codice.
SLIDE_TEXT_MODE = _env("SLIDE_TEXT_MODE", "codice").lower()

# --- File e cartelle ---
# DATA_DIR, BRAND_FILE e LOGO_PATH dipendono dalla pagina su cui si sta lavorando (vedi pagine.py):
# si leggono come sempre (config.DATA_DIR...), ma puntano da soli alla cartella, alla scheda e al logo della
# pagina corrente. Per AttraiSeduci sono gli stessi di sempre.
FONT_PATH = Path(_env("FONT_PATH", str(ROOT / "assets" / "font.ttf")))

MAX_PARALLEL_IMAGES = int(_env("MAX_PARALLEL_IMAGES", "2"))
SLIDE_SIZE = (1080, 1350)  # formato verticale 4:5 di Instagram


def missing_keys() -> list[str]:
    required = {
        "TELEGRAM_BOT_TOKEN": TELEGRAM_BOT_TOKEN,
        "ANTHROPIC_API_KEY": ANTHROPIC_API_KEY,
        "GEMINI_API_KEY o OPENAI_API_KEY": GEMINI_API_KEY or OPENAI_API_KEY,
        "APIFY_TOKEN": APIFY_TOKEN,
    }
    return [k for k, v in required.items() if not v]

# Slide disegnate (fumetti, illustrazioni): si ricostruiscono da zero senza scritte e il testo lo scrive il codice.
#   gemini (ora) | off (vecchio metodo: si cancellano solo le lettere)
FUMETTI_OPENAI = _env("FUMETTI_OPENAI", "subito").lower()   # "subito" = disegni e fumetti a OpenAI; "se-serve" = prima il codice
RICOSTRUISCI_DISEGNI = _env("RICOSTRUISCI_DISEGNI", "off").lower()   # prova del 23/10: Gemini sposta fumetti e personaggi


# ---------------------------------------------------------------- percorsi della pagina corrente
import sys as _sys
import types as _types


class _Config(_types.ModuleType):
    @property
    def DATA_DIR(self) -> Path:
        from . import pagine
        return pagine.data_dir()

    @property
    def BRAND_FILE(self) -> Path:
        from . import pagine
        return pagine.brand_file()

    @property
    def LOGO_PATH(self) -> Path:
        from . import pagine
        return pagine.logo_path()


_sys.modules[__name__].__class__ = _Config
