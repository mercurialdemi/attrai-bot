"""Lettura dei post Instagram tramite Apify e download delle slide."""
from __future__ import annotations

import os

import logging
import re
import urllib.parse
from dataclasses import dataclass, field

import httpx
from apify_client import ApifyClient

from . import config

log = logging.getLogger(__name__)

# Accetta: instagram.com/p/CODICE, /reel/CODICE, /tv/CODICE, anche con /nomeutente/ davanti
POST_RE = re.compile(
    r"https?://(?:www\.|m\.)?instagram\.com/(?:[A-Za-z0-9._]+/)?(p|reel|reels|tv)/([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)


class InstagramError(Exception):
    """Errore mostrabile all'utente."""


@dataclass
class SourcePost:
    url: str
    owner: str
    caption: str
    kind: str                      # Image | Sidecar | Video
    image_urls: list[str] = field(default_factory=list)
    likes: int | None = None
    comments: int | None = None
    timestamp: str = ""            # ISO, ora di pubblicazione
    score: float = 0.0             # rendimento rispetto alla media della pagina (report)
    score_nicchia: float = 0.0     # rendimento rispetto alla media di tutti i collaboratori (report)
    motivo: str = ""               # perché è stato scelto (report)
    natura: str = ""               # didattico | virale (report)
    pagina: str = ""               # a quale delle nostre pagine va (report)
    musica: str = ""               # brano usato nel post originale ("Artista – Titolo"), se Instagram lo indica
    salvataggi: int | None = None  # se lo scraper li riporta (Instagram li mostra su molti post)
    condivisioni: int | None = None
    figli: int = 0                 # slide che Instagram dichiara nel carosello (childPosts), 0 se non lo dice

    @property
    def is_video(self) -> bool:
        return self.kind.lower() == "video"


SHARE_RE = re.compile(r"https?://(?:www\.|m\.)?instagram\.com/share/(?:(?:p|reel|reels)/)?([A-Za-z0-9_-]+)/?",
                      re.IGNORECASE)


def _risolvi_share(url: str) -> str | None:
    """16/12: i link "Condividi" nuovi (instagram.com/share/XXXX) non contengono il codice del post: Instagram
    reindirizza a /p/CODICE/ o /reel/CODICE/. Si segue il reindirizzamento (senza scaricare la pagina)."""
    import urllib.request
    import urllib.error

    class _Stop(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    op = urllib.request.build_opener(_Stop)
    cur = url
    for _ in range(4):
        req = urllib.request.Request(cur, method="GET", headers={
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
                          "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"})
        try:
            r = op.open(req, timeout=10)
            body = r.read(200_000).decode("utf-8", "ignore")
            m = POST_RE.search(body) or re.search(r'instagram\.com\\?/(p|reel|tv)\\?/([A-Za-z0-9_-]+)', body)
            if m:
                return f"https://www.instagram.com/{m.group(1)}/{m.group(2)}/"
            return None
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location") if e.code in (301, 302, 303, 307, 308) else None
            if not loc:
                return None
            cur = urllib.parse.urljoin(cur, loc)
            if POST_RE.search(cur):
                return cur
        except Exception:
            log.exception("Link di condivisione non risolto: %s", url)
            return None
    return None


def find_post_url(text: str) -> str | None:
    m = POST_RE.search(text or "")
    if not m:
        sh = SHARE_RE.search(text or "")
        if sh:
            vero = _risolvi_share(sh.group(0))
            log.info("Link di condivisione %s -> %s", sh.group(0), vero)
            m = POST_RE.search(vero or "")
    if not m:
        return None
    kind = "reel" if m.group(1).lower() in ("reel", "reels") else m.group(1).lower()
    return f"https://www.instagram.com/{kind}/{m.group(2)}/"


def _dedupe(urls: list[str]) -> list[str]:
    seen, out = set(), []
    for u in urls:
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


def _music(it) -> str:
    """Cerca nei dati del post il brano usato (i nomi dei campi cambiano a seconda di come Instagram li dà)."""
    found = []

    def walk(o, depth=0):
        if depth > 6 or found:
            return
        if isinstance(o, dict):
            keys = {k.lower(): k for k in o}
            artist = next((o[keys[k]] for k in ("artist_name", "artistname", "artist", "display_artist") if k in keys
                           and isinstance(o[keys[k]], str) and o[keys[k]].strip()), "")
            song = next((o[keys[k]] for k in ("song_name", "songname", "title", "song_title", "audio_title") if k in keys
                         and isinstance(o[keys[k]], str) and o[keys[k]].strip()), "")
            if song and (artist or any(m in " ".join(keys) for m in ("music", "audio", "song"))):
                found.append(f"{artist} – {song}" if artist else song)
                return
            for k, v in o.items():
                if any(m in k.lower() for m in ("music", "audio", "song", "clips")) or isinstance(v, (dict, list)):
                    walk(v, depth + 1)
        elif isinstance(o, list):
            for v in o[:20]:
                walk(v, depth + 1)

    for key in it:
        if any(m in key.lower() for m in ("music", "audio", "song", "clips")):
            walk(it[key])
    if not found:
        walk({k: v for k, v in it.items() if k not in ("childPosts", "latestComments")})
    return found[0][:120] if found else ""


_CHIAVI_VISTE: set = set()


def _conteggio(it: dict, parole: tuple) -> int | None:
    """Cerca un numero tra i campi del post il cui nome contiene una delle parole (es. 'save', 'share'): i nomi
    cambiano da uno scraper all'altro (savesCount, saveCount, sharesCount, reshareCount...)."""
    for k, v in it.items():
        kl = k.lower()
        if any(w in kl for w in parole) and isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0:
            return int(v)
    return None


def _parse_item(url: str, it: dict) -> SourcePost:
    numerici = tuple(sorted(k for k, v in it.items() if isinstance(v, (int, float)) and not isinstance(v, bool)))
    if numerici not in _CHIAVI_VISTE:            # una volta: quali numeri dà lo scraper (per vedere se ci sono i salvataggi)
        _CHIAVI_VISTE.add(numerici)
        log.info("Campi numerici dello scraper: %s", ", ".join(numerici))
    images: list[str] = []
    figli = it.get("childPosts") or []
    for child in figli:
        # 14/12: anche una slide video dentro un carosello conta: se ne usa il fotogramma di copertina,
        # altrimenti il carosello arrivava con slide mancanti
        images.append(child.get("displayUrl") or child.get("imageUrl") or child.get("url") or "")
    images = [u for u in images if u]
    if len(images) <= 1 and it.get("images"):
        images = list(it.get("images") or [])
    if not images and it.get("displayUrl"):
        images = [it["displayUrl"]]
    log.info("Post %s: tipo %s, %d slide dichiarate, %d immagini lette", url, it.get("type"), len(figli),
             len(_dedupe(images)))
    return SourcePost(
        url=url,
        owner=(it.get("ownerUsername") or "").lower(),
        caption=it.get("caption") or "",
        kind=it.get("type") or "Image",
        image_urls=_dedupe(images)[:20],
        likes=it.get("likesCount"),
        comments=it.get("commentsCount"),
        timestamp=it.get("timestamp") or "",
        musica=_music(it),
        salvataggi=_conteggio(it, ("save",)),
        condivisioni=_conteggio(it, ("share", "reshare", "repost")),
        figli=len(figli),
    )


def _cookie_header() -> str:
    """12/12: lo scraper con accesso ora accetta i cookie solo come "sessionid=...; csrftoken=..." (o JSON valido) e
    scartava quelli salvati su Render ("cookies JSON is invalid"), leggendo in anonimo e quindi bloccato.
    Qui si convertono nel formato "nome=valore; ..." qualunque sia il formato salvato (array esportato
    dall'estensione, oggetto, o già stringa). Nei log solo il formato e i nomi dei cookie, mai i valori."""
    import json as _json
    raw = (config.INSTAGRAM_COOKIES or "").strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        raw = raw[1:-1].strip()
    coppie: list[tuple[str, str]] = []
    formato = "sconosciuto"
    try:
        dati = _json.loads(raw)
        if isinstance(dati, str):
            dati = _json.loads(dati)
        if isinstance(dati, dict) and isinstance(dati.get("cookies"), list):
            dati = dati["cookies"]
        if isinstance(dati, list):
            formato = "array JSON"
            for c in dati:
                if isinstance(c, dict) and c.get("name") and c.get("value") is not None:
                    coppie.append((str(c["name"]), str(c["value"])))
        elif isinstance(dati, dict):
            formato = "oggetto JSON"
            coppie = [(str(k), str(v)) for k, v in dati.items() if not isinstance(v, (dict, list))]
    except ValueError:
        righe_tab = [r.split("\t") for r in raw.splitlines() if "\t" in r and not r.lstrip().startswith("#")]
        if righe_tab and all(len(r) >= 7 for r in righe_tab):
            formato = "cookies.txt"
            coppie = [(r[5].strip(), r[6].strip()) for r in righe_tab if r[5].strip()]
        elif "=" in raw:
            formato = "stringa"
            for parte in re.split(r";\s*|\n+", raw):
                if "=" in parte:
                    k, v = parte.split("=", 1)
                    if k.strip():
                        coppie.append((k.strip(), v.strip()))
    if not coppie and raw.startswith("["):   # 14/12: JSON tagliato a metà (1024 caratteri): si salvano le coppie intere
        for m in re.finditer(r'\{[^{}]*\}', raw):
            n = re.search(r'"name"\s*:\s*"([^"]+)"', m.group(0))
            v = re.search(r'"value"\s*:\s*"([^"]*)"', m.group(0))
            if n and v:
                coppie.append((n.group(1), v.group(1)))
        if coppie:
            formato = "array JSON tagliato"
    if not coppie and raw:   # solo la forma, mai il contenuto
        log.info("Cookie Instagram non riconosciuti: %d caratteri, %d righe, tab=%s, primo carattere %r",
                 len(raw), raw.count("\n") + 1, "\t" in raw, raw[:1] if not raw[:1].isalnum() else "lettera/numero")
    nomi = [k for k, _ in coppie]
    log.info("Cookie Instagram: formato %s, %d cookie (%s)%s", formato, len(coppie), ", ".join(nomi[:12]),
             "" if "sessionid" in nomi else " — MANCA sessionid")
    return "; ".join(f"{k}={v}" for k, v in coppie) if coppie else raw


def _run_login_actor(targets: list[str], limit: int = 30, newer_than: str | None = None) -> list[dict]:
    """Legge con l'accesso di un account (cookie): serve per pagine e post con limite d'età."""
    client = ApifyClient(config.APIFY_TOKEN)
    run_input = {
        "username": targets,
        "resultsLimit": limit,
        "dataDetailLevel": "detailedData",
        "latestCommentsLimit": 0,
        "cookies": _cookie_header(),
        # 16/12, Gabriele: la sessione è italiana, quindi si legge da connessioni italiane. Prima l'attore usava il
        # suo predefinito (Stati Uniti) e Instagram, vedendo il suo account saltare in America a ogni tentativo,
        # rifiutava i post con limite d'età o sensibili.
        "proxyConfiguration": {"useApifyProxy": True, "apifyProxyGroups": ["RESIDENTIAL"],
                               "apifyProxyCountry": config.PROXY_PAESE},
    }
    if newer_than:
        run_input["onlyPostsNewerThan"] = newer_than
    run = client.actor(config.APIFY_LOGIN_ACTOR).call(run_input=run_input, timeout_secs=900)
    if not run:
        raise InstagramError("Apify non ha risposto (lettura con accesso).")
    return list(client.dataset(run["defaultDatasetId"]).iterate_items())


def fetch_post(url: str) -> SourcePost:
    """Scarica i dati di un singolo post (testo, autore, URL delle slide)."""
    client = ApifyClient(config.APIFY_TOKEN)
    run = client.actor(config.APIFY_ACTOR).call(
        run_input={
            "directUrls": [url],
            "resultsType": "posts",
            "resultsLimit": 1,
            "addParentData": False,
        },
        timeout_secs=240,
    )
    if not run:
        e = InstagramError("Apify non ha risposto. Riprova tra un minuto.")
        e.bloccato = True
        raise e
    all_items = list(client.dataset(run["defaultDatasetId"]).iterate_items())
    items = [i for i in all_items if not i.get("error")]
    if not items and config.INSTAGRAM_COOKIES:
        log.info("Lettura normale bloccata, riprovo con l'accesso: %s", url)
        try:
            all_items = _run_login_actor([url], 1)
            items = [i for i in all_items if not i.get("error") and (i.get("ownerUsername") or i.get("caption") is not None)]
        except Exception as e:
            log.warning("Lettura con accesso fallita: %s", e)
    if not items:
        errs = [i for i in all_items if i.get("error")]
        if any(e.get("error") == "restricted_page" for e in errs):
            raise InstagramError(
                "Instagram non mi fa leggere questo post: la pagina ha un limite d'età e i contenuti si vedono solo "
                "dopo il login." + ("" if config.INSTAGRAM_COOKIES else
                " Per leggerli inserisci su Render la variabile INSTAGRAM_COOKIES (vedi la guida).")
                + "\n\nIntanto puoi mandarmi direttamente le slide come album (meglio come File), "
                "con la descrizione originale nella didascalia.")
        if errs:
            e = InstagramError(f"Instagram ha rifiutato la lettura del post ({errs[0].get('errorDescription') or errs[0].get('error')}).")
            e.bloccato = True      # Instagram blocca la lettura: il link va in coda e si riprova da solo
            raise e
        raise InstagramError("Non riesco a leggere il post: è pubblico e il link è giusto?")
    post = _parse_item(url, items[0])
    # 14/12 (carosello arrivato con 2 slide): se è un carosello ma è arrivata una sola immagine, Instagram ha dato
    # dati a metà. Riprovo con l'accesso; se ancora a metà, non faccio un post monco: va in coda e si riprova.
    if (post.kind or "").lower() == "sidecar" and len(post.image_urls) <= 1:
        log.warning("Carosello %s arrivato con %d immagini su %s: riprovo", url, len(post.image_urls), post.figli or "?")
        if config.INSTAGRAM_COOKIES:
            try:
                altri = [i for i in _run_login_actor([url], 1) if not i.get("error")]
                if altri:
                    p2 = _parse_item(url, altri[0])
                    if len(p2.image_urls) > len(post.image_urls):
                        post = p2
            except Exception as e:
                log.warning("Lettura con accesso fallita: %s", e)
        if len(post.image_urls) <= 1:
            e = InstagramError("Instagram mi ha dato solo la prima slide di questo carosello, non tutte. "
                               "Non faccio un post a metà.")
            e.bloccato = True
            raise e
    if not post.owner:
        raise InstagramError("Non riesco a capire di quale pagina è il post.")
    if not post.image_urls:
        raise InstagramError("Il post non ha immagini leggibili.")
    return post


def download_images(urls: list[str]) -> list[bytes]:
    """Scarica le slide alla massima qualità che Instagram fornisce."""
    out: list[bytes] = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; AttraiBot/1.0)"}
    with httpx.Client(timeout=60, follow_redirects=True, headers=headers) as http:
        for u in urls:
            try:
                r = http.get(u)
                r.raise_for_status()
                out.append(r.content)
            except httpx.HTTPError as e:
                log.warning("Download slide fallito %s: %s", u[:80], e)
    if not out:
        raise InstagramError("Non sono riuscito a scaricare le slide del post.")
    return out


_cache_lock = __import__("threading").Lock()
_cache: dict = {}          # {pagina: (giorno, per_page, giorni, [post])}: una lettura al giorno per pagina


def fetch_profiles_giorno(handles: list[str], per_page: int, giorni: int) -> list[SourcePost]:
    """Come fetch_profiles, ma ogni pagina si legge UNA volta al giorno anche se sta tra i collaboratori di più
    nostre pagine (report di Reset, Amore, Pensatore... alle 8 condividono la stessa lettura): costa molto meno."""
    from datetime import date
    oggi = date.today().isoformat()
    handles = list(dict.fromkeys(h.lower().lstrip("@") for h in handles if h))
    with _cache_lock:
        mancanti = [h for h in handles if not (h in _cache and _cache[h][0] == oggi
                                               and _cache[h][1] >= per_page and _cache[h][2] >= giorni)]
        extra = []
        if mancanti:
            # pagine mai lette (archivio vuoto): la prima volta si legge una settimana intera, poi solo i post nuovi
            nell_archivio = _owner_archivio()
            prime = [h for h in mancanti if h not in nell_archivio]
            altre = [h for h in mancanti if h in nell_archivio]
            nuovi = (fetch_profiles(prime, max(per_page, 8), 7) if prime else []) \
                + (fetch_profiles(altre, per_page, giorni) if altre else [])
            per_h: dict = {h: [] for h in mancanti}
            for p in nuovi:
                o = (p.owner or "").lower()
                if o in per_h:
                    per_h[o].append(p)
                else:
                    extra.append(p)                  # nome della pagina diverso da come l'abbiamo scritto
            for h, ps in per_h.items():
                _cache[h] = (oggi, per_page, giorni, ps)
        out = list(extra)
        for h in handles:
            if h in _cache:
                out += [SourcePost(**{**p.__dict__}) for p in _cache[h][3]]   # copie: ogni pagina scrive i suoi motivi
        return _con_archivio(out, handles)


ARCHIVIO_GIORNI = int(os.getenv("ARCHIVIO_GIORNI", "8"))


def _archivio_file():
    from . import pagine
    return pagine._base_data() / "archivio_post.json"


def _owner_archivio() -> set:
    import json
    try:
        return {(v.get("owner") or "").lower() for v in json.loads(_archivio_file().read_text(encoding="utf-8")).values()}
    except Exception:
        return set()


def _con_archivio(nuovi: list[SourcePost], handles: list[str]) -> list[SourcePost]:
    """Ogni giorno si leggono solo i post nuovi (pochi per pagina, per il tetto di Apify), ma si TENGONO quelli
    letti nei giorni prima: il report confronta così una settimana di post per pagina, gratis (Gabriele 10/11:
    "su 15 pagine trovi solo 3 post"). Like e commenti si aggiornano quando un post viene riletto."""
    import json
    from dataclasses import asdict
    from datetime import datetime, timedelta, timezone
    f = _archivio_file()
    try:
        arch = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        arch = {}
    ora = datetime.now(timezone.utc)
    for p in nuovi:
        arch[p.url] = {**asdict(p), "_letto": ora.isoformat()}
    limite = (ora - timedelta(days=ARCHIVIO_GIORNI)).isoformat()
    arch = {u: v for u, v in arch.items() if (v.get("timestamp") or v.get("_letto", "")) >= limite}
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(arch), encoding="utf-8")
    except OSError as e:
        log.warning("Archivio post non salvato: %s", e)
    campi = set(SourcePost.__dataclass_fields__)
    voluti = set(handles)
    visti = {p.url for p in nuovi}
    out = list(nuovi)
    for u, v in arch.items():
        if u not in visti and (v.get("owner") or "").lower() in voluti:
            out.append(SourcePost(**{k: v[k] for k in campi if k in v}))
    return out


def _contatore_file():
    from . import pagine
    return pagine._base_data() / "apify_mese.json"


def _letture_mese() -> tuple[str, int]:
    import json
    from datetime import date
    mese = date.today().strftime("%Y-%m")
    try:
        d = json.loads(_contatore_file().read_text())
    except Exception:
        d = {}
    return mese, int(d.get(mese, 0))


def _conta_letture(n: int) -> None:
    import json
    mese, tot = _letture_mese()
    try:
        _contatore_file().parent.mkdir(parents=True, exist_ok=True)
        _contatore_file().write_text(json.dumps({mese: tot + n}))
    except OSError:
        pass


def tetto_mese() -> int:
    """Quanti post al mese si possono leggere con Apify (abbonamento da 19: circa 8000 a 2,30 $ ogni 1000)."""
    return int(os.getenv("APIFY_POST_AL_MESE", "7000") or 7000)


def fetch_profiles(handles: list[str], per_page: int = 30, giorni: int | None = None) -> list[SourcePost]:
    """Ultimi post di più pagine in una sola esecuzione Apify (più veloce ed economico).
    giorni: solo i post degli ultimi N giorni (Apify fa pagare ogni post letto)."""
    from datetime import datetime, timedelta, timezone
    client = ApifyClient(config.APIFY_TOKEN)
    run_input = {
        "directUrls": [f"https://www.instagram.com/{h}/" for h in handles],
        "resultsType": "posts",
        "resultsLimit": per_page,
        "addParentData": False,
    }
    if giorni:
        run_input["onlyPostsNewerThan"] = (datetime.now(timezone.utc) - timedelta(days=giorni)).strftime("%Y-%m-%d")
    _, letti = _letture_mese()
    stima = len(handles) * per_page
    if letti + stima > tetto_mese():
        raise InstagramError(f"Tetto mensile di Apify raggiunto ({letti} post letti su {tetto_mese()}): "
                             "per non superare l'abbonamento non leggo altre pagine fino al mese prossimo.")
    run = client.actor(config.APIFY_ACTOR).call(run_input=run_input, timeout_secs=900)
    if not run:
        raise InstagramError("Apify non ha risposto durante il report.")
    out: list[SourcePost] = []
    items = list(client.dataset(run["defaultDatasetId"]).iterate_items())
    _conta_letture(len(items))
    for it in items:
        if it.get("error"):
            continue
        url = find_post_url(it.get("url") or "") or (
            f"https://www.instagram.com/p/{it['shortCode']}/" if it.get("shortCode") else None)
        if not url:
            continue
        out.append(_parse_item(url, it))
    missing = [h for h in handles if h not in {p.owner for p in out}]
    if missing and config.INSTAGRAM_COOKIES:
        log.info("Pagine non lette, riprovo con l'accesso: %s", missing)
        try:
            for it in _run_login_actor([f"https://www.instagram.com/{h}/" for h in missing], per_page):
                if it.get("error"):
                    continue
                url = find_post_url(it.get("url") or "") or (
                    f"https://www.instagram.com/p/{it['shortCode']}/" if it.get("shortCode") else None)
                if url:
                    out.append(_parse_item(url, it))
        except Exception as e:
            log.warning("Lettura con accesso fallita: %s", e)
    return out
