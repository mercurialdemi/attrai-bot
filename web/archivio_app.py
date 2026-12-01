"""Sito dell'archivio dei post (Gabriele 01/12): griglia per pagina, post con slide, descrizione da copiare,
download e spunta "pubblicato". Gira come servizio web gratuito su Render, separato dal bot.

Legge le schede dei post dal ramo "archivio" del repository GitHub (le scrive il bot, bot/archivio.py) e le
immagini da Telegram (file_id dei documenti che il bot ha mandato), senza mai mostrare i token al browser.

Variabili d'ambiente: ARCHIVIO_PASSWORD, TELEGRAM_BOT_TOKEN, GITHUB_TOKEN, GITHUB_REPO (facoltativa), PORT.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import threading
import time
import zipfile
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import httpx
import yaml

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = os.getenv("ARCHIVIO_PASSWORD", "").strip()
TG = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
GH = os.getenv("GITHUB_TOKEN", "").strip()
REPO = os.getenv("GITHUB_REPO", "mercurialdemi/attrai-bot").strip()
RAMO = "archivio"
API = "https://api.github.com"
CACHE = Path(os.getenv("ARCHIVIO_CACHE", "/tmp/archivio_cache"))
CACHE.mkdir(parents=True, exist_ok=True)
http = httpx.Client(timeout=40)
_lock = threading.Lock()
_albero = {"t": 0.0, "voci": []}
_blob: dict[str, dict] = {}

SIGLE = {"attraiseduci": "AS", "amoreinfedele": "AI", "resetrelazionale": "RR", "ilpensatore": "IP",
         "poteresociale": "PS", "ascesamentale": "AM"}
COLORI = {"attraiseduci": "#b8863a", "amoreinfedele": "#c23a3a", "resetrelazionale": "#e07a2c",
          "ilpensatore": "#6b8fd6", "poteresociale": "#9da3ad", "ascesamentale": "#3f8f86"}


def _gh() -> dict:
    return {"Authorization": f"Bearer {GH}", "Accept": "application/vnd.github+json"}


def _chiave() -> str:
    return hmac.new(PASSWORD.encode(), b"archivio-attraiseduci", hashlib.sha256).hexdigest()


def pagine() -> list[dict]:
    out = []
    for p in sorted((ROOT / "brands").glob("*.yaml")):
        if p.stem.endswith("_cta"):
            continue
        try:
            nome = (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("nome") or p.stem
        except Exception:
            nome = p.stem
        out.append({"id": p.stem, "nome": nome, "colore": COLORI.get(p.stem, "#888"),
                    "sigla": SIGLE.get(p.stem) or "".join(w[0] for w in nome.split()[:2]).upper()})
    out.sort(key=lambda x: (x["id"] != "attraiseduci", x["nome"]))
    return out


def schede(forza: bool = False) -> list[dict]:
    with _lock:
        if forza or time.time() - _albero["t"] > 30:
            r = http.get(f"{API}/repos/{REPO}/git/trees/{RAMO}", headers=_gh(), params={"recursive": "1"})
            voci = []
            if r.status_code == 200:
                voci = [(t["path"], t["sha"]) for t in r.json().get("tree", [])
                        if t["path"].startswith("archivio/") and t["path"].endswith(".json")]
            _albero.update(t=time.time(), voci=voci)
        voci = list(_albero["voci"])
    out = []
    for path, sha in voci:
        if sha not in _blob:
            b = http.get(f"{API}/repos/{REPO}/git/blobs/{sha}", headers=_gh())
            if b.status_code != 200:
                continue
            try:
                _blob[sha] = json.loads(base64.b64decode(b.json()["content"]))
            except Exception:
                continue
        out.append({**_blob[sha], "_path": path})
    out.sort(key=lambda s: s.get("data", ""), reverse=True)
    return out


def segna(path: str, pubblicato: bool) -> None:
    url = f"{API}/repos/{REPO}/contents/{path}"
    r = http.get(url, headers=_gh(), params={"ref": RAMO})
    r.raise_for_status()
    dati = json.loads(base64.b64decode(r.json()["content"]))
    dati["pubblicato"] = bool(pubblicato)
    http.put(url, headers=_gh(), json={
        "message": f"Archivio: {path} {'pubblicato' if pubblicato else 'da pubblicare'}", "branch": RAMO,
        "sha": r.json()["sha"],
        "content": base64.b64encode(json.dumps(dati, ensure_ascii=False, indent=1).encode()).decode()}).raise_for_status()
    schede(forza=True)


def _deposito() -> int:
    r = http.get(f"{API}/repos/{REPO}/contents/_config/deposito.json", headers=_gh(), params={"ref": RAMO})
    if r.status_code != 200:
        raise RuntimeError("il bot non ha ancora impostato la chat deposito: riavvialo una volta")
    return int(json.loads(base64.b64decode(r.json()["content"]))["chat"])


def su_telegram(chat: int, nome: str, dati: bytes) -> dict:
    """Appoggia il file su Telegram (come fa il bot), tiene il file_id e cancella subito il messaggio."""
    r = http.post(f"https://api.telegram.org/bot{TG}/sendDocument",
                  data={"chat_id": str(chat), "disable_notification": "true"},
                  files={"document": (nome, dati)}, timeout=120)
    j = r.json()
    if not j.get("ok"):
        raise RuntimeError(f"Telegram: {j.get('description', 'errore')}")
    m = j["result"]
    doc = m["document"]
    try:
        http.post(f"https://api.telegram.org/bot{TG}/deleteMessage", data={"chat_id": str(chat), "message_id": m["message_id"]})
    except Exception:
        pass
    th = doc.get("thumbnail") or doc.get("thumb") or {}
    return {"file": doc["file_id"], "anteprima": th.get("file_id") or doc["file_id"], "nome": nome}


def aggiungi(campi: dict, files: list[tuple[str, str, bytes]]) -> str:
    pagina = campi.get("pagina", "")
    if pagina not in {p["id"] for p in pagine()}:
        raise ValueError("pagina sconosciuta")
    genere = "storie" if campi.get("genere") == "storie" else "post"
    validi = {"post": ("didattici", "virali"), "storie": ("vendita", "didattica")}[genere]
    categoria = campi.get("categoria") if campi.get("categoria") in validi else validi[0]
    slide_f = [f for f in files if f[0] == "slide"]
    if not slide_f:
        raise ValueError("nessuna slide")
    chat = _deposito()
    slide = [su_telegram(chat, nome, dati) for _, nome, dati in slide_f]
    canva = next((su_telegram(chat, nome, dati)["file"] for k, nome, dati in files if k == "canva"), None)
    ora = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
    from datetime import datetime
    from zoneinfo import ZoneInfo
    scheda = {"job": f"m{ora}", "pagina": pagina, "genere": genere, "categoria": categoria,
              "data": datetime.now(ZoneInfo("Europe/Rome")).strftime("%Y-%m-%d %H:%M"),
              "titolo": (campi.get("titolo") or campi.get("descrizione") or "").strip().split("\n")[0][:90],
              "descrizione": campi.get("descrizione", ""), "cta": {"tipo": "", "manuale": "", "frase": ""},
              "slide": slide, "canva": canva, "fonte": "manuale", "pubblicato": False}
    path = f"archivio/{pagina}/m{ora}.json"
    http.put(f"{API}/repos/{REPO}/contents/{path}", headers=_gh(), json={
        "message": f"Archivio: {pagina} {genere} aggiunto a mano", "branch": RAMO,
        "content": base64.b64encode(json.dumps(scheda, ensure_ascii=False, indent=1).encode()).decode()}).raise_for_status()
    schede(forza=True)
    return path


def leggi_form(tipo: str, corpo: bytes) -> tuple[dict, list]:
    import email
    from email import policy
    msg = email.message_from_bytes(b"Content-Type: " + tipo.encode() + b"\r\n\r\n" + corpo, policy=policy.default)
    campi, files = {}, []
    for part in msg.iter_parts():
        nome = part.get_param("name", header="content-disposition")
        fn = part.get_filename()
        if fn:
            files.append((nome, fn, part.get_payload(decode=True) or b""))
        else:
            campi[nome] = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    return campi, files


def file_tg(file_id: str) -> bytes:
    dest = CACHE / hashlib.sha1(file_id.encode()).hexdigest()
    if dest.exists():
        return dest.read_bytes()
    r = http.get(f"https://api.telegram.org/bot{TG}/getFile", params={"file_id": file_id})
    r.raise_for_status()
    path = r.json()["result"]["file_path"]
    data = http.get(f"https://api.telegram.org/file/bot{TG}/{path}").content
    dest.write_bytes(data)
    return data


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _ok(self) -> bool:
        if not PASSWORD:
            return False          # senza password il sito resta chiuso
        c = SimpleCookie(self.headers.get("Cookie", ""))
        return "arch" in c and hmac.compare_digest(c["arch"].value, _chiave())

    def _send(self, code: int, body: bytes, tipo: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8",
                   {"Cache-Control": "no-store"})

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/salute":
            return self._send(200, b"ok", "text/plain")
        # app sulla schermata Home del telefono (Gabriele 01/12): manifest e icone sono pubblici, i dati no
        if u.path == "/manifest.webmanifest":
            return self._send(200, MANIFEST.encode(), "application/manifest+json")
        if u.path in ("/icona-180.png", "/icona-192.png", "/icona-512.png", "/apple-touch-icon.png"):
            nome = "icona-180.png" if u.path == "/apple-touch-icon.png" else u.path[1:]
            return self._send(200, (Path(__file__).parent / nome).read_bytes(), "image/png",
                              {"Cache-Control": "public, max-age=604800"})
        if not PASSWORD:
            return self._send(503, "Archivio chiuso: manca ARCHIVIO_PASSWORD nelle impostazioni di Render.".encode(),
                              "text/plain; charset=utf-8")
        if not self._ok():
            return self._send(200, LOGIN.encode(), "text/html; charset=utf-8")
        try:
            if u.path == "/":
                return self._send(200, PAGINA.encode(), "text/html; charset=utf-8", {"Cache-Control": "no-store"})
            if u.path == "/api/dati":
                return self._json({"pagine": pagine(), "post": schede()})
            if u.path.startswith("/f/"):
                fid = u.path[3:]
                q = parse_qs(u.query)
                extra = {"Cache-Control": "private, max-age=604800"}
                if "nome" in q:
                    extra["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(q['nome'][0])}"
                tipo = "application/octet-stream" if q.get("nome", [""])[0].endswith(".pptx") else "image/jpeg"
                return self._send(200, file_tg(fid), tipo, extra)
            if u.path == "/zip":
                path = parse_qs(u.query).get("p", [""])[0]
                s = next((x for x in schede() if x["_path"] == path), None)
                if not s:
                    return self._send(404, b"Post non trovato", "text/plain")
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
                    for i, sl in enumerate(s.get("slide") or [], 1):
                        z.writestr(f"{i:02d}.jpg", file_tg(sl["file"]))
                    z.writestr("descrizione.txt", s.get("descrizione", ""))
                nome = f"{s.get('pagina', 'post')}_{s.get('job', '')}.zip"
                return self._send(200, buf.getvalue(), "application/zip",
                                  {"Content-Disposition": f"attachment; filename={nome}"})
            return self._send(404, b"Non trovato", "text/plain")
        except Exception as e:
            return self._send(502, f"Errore: {e}".encode()[:300], "text/plain; charset=utf-8")

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        if n > 120_000_000:
            return self._json({"errore": "file troppo grandi (max 120 MB in tutto)"}, 413)
        corpo = self.rfile.read(n) if n else b""
        if u.path == "/login":
            pw = parse_qs(corpo.decode()).get("password", [""])[0]
            if PASSWORD and hmac.compare_digest(pw, PASSWORD):
                self.send_response(303)
                self.send_header("Set-Cookie", f"arch={_chiave()}; Path=/; Max-Age=31536000; HttpOnly; Secure; SameSite=Lax")
                self.send_header("Location", "/")
                self.end_headers()
                return
            return self._send(200, LOGIN.replace("<!--err-->", '<p class="err">Password sbagliata</p>').encode(),
                              "text/html; charset=utf-8")
        if not self._ok():
            return self._json({"errore": "accesso"}, 401)
        if u.path == "/api/carica":
            try:
                campi, files = leggi_form(self.headers.get("Content-Type", ""), corpo)
                return self._json({"ok": True, "path": aggiungi(campi, files)})
            except Exception as e:
                return self._json({"errore": str(e)[:200]}, 400)
        if u.path == "/api/pubblicato":
            try:
                d = json.loads(corpo or b"{}")
                segna(d["path"], d.get("pubblicato", True))
                return self._json({"ok": True})
            except Exception as e:
                return self._json({"errore": str(e)[:200]}, 502)
        return self._send(404, b"Non trovato", "text/plain")


LOGIN = """<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Archivio</title><link rel="manifest" href="/manifest.webmanifest"><link rel="apple-touch-icon" href="/icona-180.png">
<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Archivio"><meta name="theme-color" content="#0e0d0c"><style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0e0d0c;color:#f3efe9;font-family:system-ui,sans-serif}
form{display:grid;gap:10px;width:min(320px,90vw)}h1{font-weight:600;letter-spacing:.5px;text-transform:uppercase;margin:0 0 6px}
input,button{font:inherit;padding:12px;border-radius:10px;border:1px solid #2a2724;background:#181614;color:inherit}
button{background:#f3efe9;color:#0e0d0c;font-weight:600;cursor:pointer}.err{color:#e07a6a;margin:0}</style></head>
<body><form method="post" action="/login"><h1>Archivio</h1><!--err--><input type="password" name="password" placeholder="Password" autofocus required>
<button>Entra</button></form></body></html>"""

MANIFEST = json.dumps({"name": "Archivio", "short_name": "Archivio", "start_url": "/", "scope": "/",
                       "display": "standalone", "background_color": "#0e0d0c", "theme_color": "#0e0d0c",
                       "icons": [{"src": "/icona-192.png", "sizes": "192x192", "type": "image/png"},
                                 {"src": "/icona-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]})

PAGINA = (Path(__file__).parent / "archivio.html").read_text(encoding="utf-8")


def main():
    porta = int(os.getenv("PORT", "10000"))
    print(f"Archivio in ascolto sulla porta {porta}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", porta), H).serve_forever()


if __name__ == "__main__":
    main()
