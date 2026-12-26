"""Sonda per il bot dell'oro (Gabriele 26/12): prova quali indirizzi di Catawiki e delle quotazioni rispondono
da Render, e scrive nei log cosa tornano. Serve solo a costruire il bot."""
import json
import re
import httpx

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0 Safari/537.36", "Accept-Language": "it-IT,it;q=0.9,en;q=0.8"}
URLS = [
    "https://api.gold-api.com/price/XAU",
    "https://api.frankfurter.app/latest?from=USD&to=EUR",
    "https://www.catawiki.com/it/s?q=collana%20oro%20750",
    "https://www.catawiki.com/buyer/api/v1/search?q=collana%20oro%20750",
    "https://www.catawiki.com/buyer/api/v2/search?q=collana%20oro%20750",
    "https://www.catawiki.com/buyer/api/v3/search?q=collana%20oro%20750",
    "https://www.catawiki.com/it/c/313-gioielli",
    "https://www.catawiki.com/it/s?q=longines",
]
with httpx.Client(headers=UA, timeout=30, follow_redirects=True) as c:
    for u in URLS:
        try:
            r = c.get(u)
            t = r.text
            info = {"url": u, "status": r.status_code, "tipo": r.headers.get("content-type"), "len": len(t),
                    "next_data": "__NEXT_DATA__" in t, "link_lotti": len(set(re.findall(r"/l/(\d{6,})", t))),
                    "api_viste": sorted(set(re.findall(r"/buyer/api/v\d/[a-z_/]+", t)))[:15],
                    "inizio": t[:300].replace("\n", " ")}
            print("SONDA", json.dumps(info, ensure_ascii=False), flush=True)
            m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', t, re.S)
            if m:
                s = m.group(1)[:400000]
                k = s.find('urrentBid')
                if k < 0:
                    k = s.find('bid')
                print("SONDA_NEXT", u, s[max(0, k - 1500):k + 1500], flush=True)
        except Exception as e:
            print("SONDA", u, "ERRORE", repr(e), flush=True)
