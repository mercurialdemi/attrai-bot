"""Bot dell'oro (Gabriele 26/12 e 31/12).

Ogni giro:
1. legge con Apify le aste Catawiki di oro e orologi che chiudono presto;
2. stima il valore: oro = grammi x titolo x quotazione; orologi = prezzo mediano dei VENDUTI su eBay;
3. calcola l'offerta massima perché il costo totale (offerta + commissione Catawiki + spedizione) resti almeno
   il 25% sotto il valore, e manda su Telegram solo i lotti dove l'offerta attuale è ancora sotto quel massimo;
4. il lunedì manda anche il rapporto "cosa vende su eBay" (volumi e prezzi dei venduti degli ultimi 30 giorni).

Le offerte le fa sempre Gabriele: il bot avvisa e basta.
Variabili su Render: ORO_TELEGRAM_TOKEN, APIFY_TOKEN, ORO_CHAT_ID (facoltativa: se manca, il bot la trova da
solo dal primo messaggio che gli scrivi e te la dice)."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import statistics
import sys
import time

import httpx

TOKEN_TG = os.getenv("ORO_TELEGRAM_TOKEN", "")
APIFY = os.getenv("APIFY_TOKEN", "")
CHAT_ID = os.getenv("ORO_CHAT_ID", "")

SCONTO = float(os.getenv("ORO_SCONTO", "0.25"))          # almeno 25% sotto il valore
FEE_PCT = float(os.getenv("ORO_FEE_PCT", "0.09"))        # commissione acquirente Catawiki
FEE_FISSA = float(os.getenv("ORO_FEE_FISSA", "3"))
SPEDIZIONE = float(os.getenv("ORO_SPEDIZIONE", "20"))
ORE_CHIUSURA = float(os.getenv("ORO_ORE", "36"))         # solo aste che chiudono entro queste ore
PER_RICERCA = int(os.getenv("ORO_PER_RICERCA", "30"))

RICERCHE_ORO = ["oro 750", "oro 18 kt", "oro 14 kt", "oro 585", "sterlina oro", "lingotto oro"]
RICERCHE_OROLOGI = ["longines", "tissot", "hamilton", "omega", "tag heuer", "rado", "frederique constant",
                    "oris", "seiko", "maurice lacroix"]
MERCATO = ["longines", "tissot", "hamilton", "omega", "tag heuer", "seiko presage", "rado", "oris",
           "collana oro 18kt", "bracciale oro 18kt", "anello oro 18kt", "sterlina oro", "orecchini oro 18kt",
           "catena oro 750"]

NUOVO = re.compile(r"\b(nuov[oa]|new|unworn|mai indossat[oa]|never worn|con etichett[ae]|nos|full set|"
                   r"neuf|neu)\b", re.I)
NON_ORO = re.compile(r"placcat|plated|vermeil|laminat|gold filled|riempit|argento|silver|bronz|ottone|"
                     r"acciaio dorat|doublé|double|gold tone", re.I)

AKV = "https://api.apify.com/v2/key-value-stores/bot-oro/records/"


def log(*a):
    print("ORO", *a, flush=True)


# ---------------------------------------------------------------- Apify
def apify_run(actor: str, inp: dict, timeout: int = 280) -> list[dict]:
    url = f"https://api.apify.com/v2/acts/{actor.replace('/', '~')}/run-sync-get-dataset-items"
    try:
        r = httpx.post(url, params={"token": APIFY, "timeout": timeout}, json=inp, timeout=timeout + 30)
        if r.status_code >= 300:
            log("apify", actor, r.status_code, r.text[:300])
            return []
        d = r.json()
        return d if isinstance(d, list) else []
    except Exception as e:
        log("apify", actor, "errore", repr(e))
        return []


def kv_get(key: str, default):
    try:
        r = httpx.get(AKV + key, params={"token": APIFY}, timeout=30)
        return r.json() if r.status_code == 200 else default
    except Exception:
        return default


def kv_put(key: str, val) -> None:
    try:
        # la prima volta il negozio "bot-oro" va creato
        httpx.post("https://api.apify.com/v2/key-value-stores", params={"token": APIFY, "name": "bot-oro"},
                   timeout=30)
        httpx.put(AKV + key, params={"token": APIFY}, json=val, timeout=30)
    except Exception as e:
        log("kv", key, repr(e))


# ---------------------------------------------------------------- Telegram
def tg(testo: str) -> None:
    for pezzo in [testo[i:i + 3900] for i in range(0, len(testo), 3900)] or [""]:
        try:
            httpx.post(f"https://api.telegram.org/bot{TOKEN_TG}/sendMessage",
                       json={"chat_id": CHAT_ID, "text": pezzo, "parse_mode": "HTML",
                             "disable_web_page_preview": True}, timeout=30)
        except Exception as e:
            log("telegram", repr(e))


def trova_chat() -> str:
    try:
        r = httpx.get(f"https://api.telegram.org/bot{TOKEN_TG}/getUpdates", timeout=30).json()
        for u in reversed(r.get("result", [])):
            m = u.get("message") or {}
            if (m.get("chat") or {}).get("type") == "private":
                return str(m["chat"]["id"])
    except Exception as e:
        log("getUpdates", repr(e))
    return ""


# ---------------------------------------------------------------- numeri
def num(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, dict):
        for k in ("EUR", "eur", "value", "amount"):
            if k in v:
                return num(v[k])
        return None
    s = re.sub(r"[^\d,.\-]", "", str(v))
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def campo(d: dict, *nomi):
    for n in nomi:
        if d.get(n) not in (None, ""):
            return d[n]
    return None


def oro_euro_grammo() -> float | None:
    """Quotazione dell'oro puro in €/g: prova più fonti, la prima che risponde vince."""
    eur_usd = None
    try:
        eur_usd = httpx.get("https://api.frankfurter.app/latest?from=USD&to=EUR", timeout=20).json()["rates"]["EUR"]
    except Exception:
        pass
    fonti = [
        ("https://stooq.com/q/l/?s=xaueur&f=sd2t2ohlc&h&e=csv", "csv_eur"),
        ("https://stooq.com/q/l/?s=xauusd&f=sd2t2ohlc&h&e=csv", "csv_usd"),
        ("https://api.gold-api.com/price/XAU", "json_usd"),
        ("https://data-asg.goldprice.org/dbXRates/EUR", "goldprice"),
    ]
    for url, tipo in fonti:
        try:
            r = httpx.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code != 200:
                continue
            if tipo.startswith("csv"):
                righe = r.text.strip().splitlines()
                oz = float(righe[1].split(",")[6])
                if tipo == "csv_usd":
                    if not eur_usd:
                        continue
                    oz *= eur_usd
            elif tipo == "json_usd":
                if not eur_usd:
                    continue
                oz = float(r.json()["price"]) * eur_usd
            else:
                oz = float(r.json()["items"][0]["xauPrice"])
            g = oz / 31.1035
            if 30 < g < 400:
                log("quotazione oro", tipo, round(g, 2), "€/g")
                return g
        except Exception as e:
            log("quotazione", tipo, repr(e))
    return None


TITOLI = [
    (r"\b(999|24\s?k(?:t|arat)?|24\s?carati)\b", 0.999),
    (r"\b(916|22\s?k(?:t|arat)?|22\s?carati)\b", 0.916),
    (r"\b(750|18\s?k(?:t|arat)?|18\s?carati|18kt)\b", 0.75),
    (r"\b(585|14\s?k(?:t|arat)?|14\s?carati|14kt)\b", 0.585),
    (r"\b(375|9\s?k(?:t|arat)?|9\s?carati|9kt)\b", 0.375),
]


def stima_oro(testo: str, prezzo_g: float):
    if NON_ORO.search(testo):
        return None
    titolo = next((t for pat, t in TITOLI if re.search(pat, testo, re.I)), None)
    if not titolo:
        return None
    grammi = [num(g) for g in re.findall(r"(\d{1,4}(?:[.,]\d{1,2})?)\s*(?:g|gr|grammi|gram|grams)\b", testo, re.I)]
    grammi = [g for g in grammi if g and 0.3 <= g <= 2000]
    if not grammi:
        return None
    g = max(grammi)
    return {"valore": g * titolo * prezzo_g, "nota": f"{g:g} g × {titolo * 1000:.0f}‰ × {prezzo_g:.2f} €/g"}


# ---------------------------------------------------------------- eBay venduti
def ebay_venduti(query: str, quanti: int = 40, giorni: int = 60) -> list[dict]:
    out = []
    for sito in ("ebay.it", "ebay.de"):
        items = apify_run("parsebird/ebay-sold-listings-scraper",
                          {"keywords": [query], "count": quanti, "daysToScrape": giorni, "ebaySite": sito,
                           "sortOrder": "endedRecently"}, timeout=200)
        if items:
            if not kv_get("chiavi_ebay_viste", None):
                log("campi eBay", sorted(items[0].keys()))
                kv_put("chiavi_ebay_viste", True)
            for it in items:
                p = num(campo(it, "soldPrice", "price", "totalPrice", "sold_price", "priceValue", "salePrice"))
                if p and p > 0:
                    out.append({"titolo": campo(it, "title", "name") or "", "prezzo": p,
                                "url": campo(it, "url", "itemUrl", "link") or ""})
            if out:
                return out
    return out


def mediana_pulita(prezzi: list[float]) -> float | None:
    if len(prezzi) < 3:
        return None
    m = statistics.median(prezzi)
    buoni = [p for p in prezzi if 0.4 * m <= p <= 2.5 * m]  # via cinturini, scatole e prezzi assurdi
    return statistics.median(buoni) if len(buoni) >= 3 else None


def chiave_orologio(titolo: str) -> str:
    """"Longines - Flagship - L4.874.4.12.6 - Uomo" -> "longines L4.874.4.12.6" (marca + referenza)."""
    parti = [p.strip() for p in re.split(r"\s+-\s+", titolo) if p.strip()]
    marca = parti[0] if parti else titolo
    ref = re.search(r"\b[A-Z]{0,4}\d[\w.\-/]{3,}\b", titolo)
    if ref:
        return f"{marca} {ref.group(0)}"
    modello = parti[1] if len(parti) > 1 else ""
    return f"{marca} {modello}".strip()


# ---------------------------------------------------------------- Catawiki
def lotti(query: str) -> list[dict]:
    items = apify_run("aurenic/catawiki-scraper", {"searchQuery": query, "maxItems": PER_RICERCA,
                                                    "maxSearchPages": 2})
    fonte = "aurenic"
    if not items:
        items = apify_run("solidcode/catawiki-scraper", {"searchQueries": [query], "sortBy": "ending_soonest",
                                                          "maxResults": PER_RICERCA, "language": "it"})
        fonte = "solidcode"
    if items and not kv_get(f"chiavi_{fonte}", None):
        log("campi", fonte, sorted(items[0].keys()))
        kv_put(f"chiavi_{fonte}", True)
    out = []
    for it in items:
        fine = campo(it, "biddingEndTime", "closingTime", "endTime", "endsAt", "closeTime")
        try:
            fine_dt = dt.datetime.fromisoformat(str(fine).replace("Z", "+00:00")) if fine else None
        except ValueError:
            fine_dt = None
        out.append({
            "id": str(campo(it, "id", "lotId") or campo(it, "url") or ""),
            "titolo": str(campo(it, "title", "name") or ""),
            "testo": " ".join(str(campo(it, k) or "") for k in ("title", "subtitle", "description",
                                                                  "translatedDescription")),
            "offerta": num(campo(it, "currentBidValue", "currentBid", "bid", "price")) or 0.0,
            "stima": num(campo(it, "estimateLow", "estimate_low", "expertEstimateMin")),
            "fine": fine_dt,
            "url": str(campo(it, "url", "lotUrl") or ""),
        })
    return out


def offerta_massima(valore: float) -> float:
    return (valore * (1 - SCONTO) - FEE_FISSA - SPEDIZIONE) / (1 + FEE_PCT)


def giro() -> None:
    ora = dt.datetime.now(dt.timezone.utc)
    visti: dict = kv_get("visti", {})
    visti = {k: v for k, v in visti.items() if v > time.time() - 14 * 86400}
    cache_ebay: dict = kv_get("cache_ebay", {})
    cache_ebay = {k: v for k, v in cache_ebay.items() if v.get("t", 0) > time.time() - 7 * 86400}
    prezzo_g = oro_euro_grammo()
    affari = []

    ricerche = [(q, "oro") for q in RICERCHE_ORO] + [(q, "orologio") for q in RICERCHE_OROLOGI]
    controllati = 0
    for q, tipo in ricerche:
        for l in lotti(q):
            if not l["id"] or l["id"] in visti:
                continue
            if l["fine"] and (l["fine"] - ora).total_seconds() > ORE_CHIUSURA * 3600:
                continue
            controllati += 1
            if tipo == "oro":
                if not prezzo_g:
                    continue
                s = stima_oro(l["testo"], prezzo_g)
                if not s:
                    continue
                valore, nota = s["valore"], s["nota"]
            else:
                if not NUOVO.search(l["testo"]):
                    continue
                # si chiede a eBay solo se l'offerta è già sotto la stima bassa dell'esperto (o se non c'è stima)
                if l["stima"] and l["offerta"] > l["stima"] * (1 - SCONTO):
                    continue
                k = chiave_orologio(l["titolo"]).lower()
                if k not in cache_ebay:
                    vend = ebay_venduti(k + " nuovo")
                    cache_ebay[k] = {"t": time.time(), "med": mediana_pulita([v["prezzo"] for v in vend]),
                                     "n": len(vend)}
                med = cache_ebay[k]["med"]
                if not med:
                    continue
                valore, nota = med, f"mediana di {cache_ebay[k]['n']} venduti eBay per «{k}»"
            mx = offerta_massima(valore)
            if mx > 0 and l["offerta"] <= mx:
                visti[l["id"]] = time.time()
                affari.append((valore - (l["offerta"] * (1 + FEE_PCT) + FEE_FISSA + SPEDIZIONE), l, valore, mx,
                               nota, tipo))
    log("lotti controllati", controllati, "affari", len(affari))

    affari.sort(key=lambda a: -a[0])
    for margine, l, valore, mx, nota, tipo in affari[:15]:
        chiude = l["fine"].astimezone(dt.timezone(dt.timedelta(hours=1))).strftime("%d/%m %H:%M") if l["fine"] else "?"
        tg(f"{'🥇' if tipo == 'oro' else '⌚'} <b>{l['titolo'][:120]}</b>\n"
           f"Offerta ora: <b>{l['offerta']:.0f} €</b> · chiude {chiude}\n"
           f"Valore stimato: {valore:.0f} € ({nota})\n"
           f"Offri al massimo: <b>{mx:.0f} €</b> (così resti {SCONTO * 100:.0f}% sotto, commissione e "
           f"spedizione comprese)\n{l['url']}")

    kv_put("visti", visti)
    kv_put("cache_ebay", cache_ebay)

    # lunedì mattina: rapporto di mercato
    oggi = dt.datetime.now(dt.timezone(dt.timedelta(hours=1)))
    if (oggi.weekday() == 0 and oggi.hour < 13) or "--mercato" in sys.argv or not kv_get("mercato_fatto", None):
        mercato()
        kv_put("mercato_fatto", True)


def mercato() -> None:
    righe = []
    for q in MERCATO:
        vend = ebay_venduti(q, quanti=120, giorni=30)
        med = mediana_pulita([v["prezzo"] for v in vend])
        if vend and med:
            righe.append((len(vend) * med, q, len(vend), med))
    if not righe:
        log("mercato: nessun dato")
        return
    righe.sort(reverse=True)
    testo = ["📊 <b>Cosa vende su eBay (ultimi 30 giorni)</b>",
             "Ordinati per soldi che girano (vendite × prezzo tipico). Le vendite contate arrivano al massimo a 120.", ""]
    for _, q, n, med in righe:
        testo.append(f"• <b>{q}</b>: {n}{'+' if n >= 120 else ''} venduti · prezzo tipico {med:.0f} €")
    tg("\n".join(testo))


def main() -> None:
    global CHAT_ID
    if not TOKEN_TG or not APIFY:
        log("mancano ORO_TELEGRAM_TOKEN o APIFY_TOKEN nelle variabili di Render")
        return
    if not CHAT_ID:
        CHAT_ID = trova_chat()
        if not CHAT_ID:
            log("scrivi /start al bot dell'oro su Telegram, poi rilancia")
            return
        tg(f"Ciao, sono il bot dell'oro. Il tuo codice chat è <code>{CHAT_ID}</code>: se vuoi mettilo su Render "
           f"come ORO_CHAT_ID. Da ora ti avviso quando trovo un affare.")
    giro()


if __name__ == "__main__":
    main()
