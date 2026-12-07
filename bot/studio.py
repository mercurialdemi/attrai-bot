"""Studio Video, la parte che lavora (Gabriele 01/12): gira sul server del bot, a bassa priorità.

Il sito (web/archivio_app.py, pagina /studio) carica clip e voce su Telegram e lascia una scheda
"studio/<id>.json" nel ramo "archivio" con stato "in coda". Qui ogni 30 secondi si guarda se c'è un lavoro:
si scaricano i file, si trascrive la voce per i sottotitoli (OpenAI, meno di 1 centesimo al minuto),
si monta con video/monta.py in un processo a parte (nice 15, il bot ha sempre la precedenza), si rimanda il
video su Telegram e la scheda diventa "pronto". Un lavoro alla volta.
"""
from __future__ import annotations

import base64
import json
import logging
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

from . import archivio, config

log = logging.getLogger(__name__)
API = archivio.API
TG = "https://api.telegram.org"
CARTELLA = Path("/data/studio") if Path("/data").exists() else Path("/tmp/studio")
_avviato = False


def _h() -> dict:
    return archivio._h()


def _lavori(http: httpx.Client) -> list[tuple[str, str]]:
    r = http.get(f"{API}/repos/{config.GITHUB_REPO}/contents/studio", headers=_h(), params={"ref": archivio.RAMO})
    if r.status_code != 200:
        return []
    return [(x["path"], x["sha"]) for x in r.json() if x["name"].endswith(".json")]


def _leggi(http: httpx.Client, path: str) -> tuple[dict, str]:
    r = http.get(f"{API}/repos/{config.GITHUB_REPO}/contents/{path}", headers=_h(), params={"ref": archivio.RAMO})
    r.raise_for_status()
    return json.loads(base64.b64decode(r.json()["content"])), r.json()["sha"]


def _scrivi(http: httpx.Client, path: str, dati: dict, sha: str) -> str:
    r = http.put(f"{API}/repos/{config.GITHUB_REPO}/contents/{path}", headers=_h(), json={
        "message": f"Studio: {path} {dati.get('stato')}", "branch": archivio.RAMO, "sha": sha,
        "content": base64.b64encode(json.dumps(dati, ensure_ascii=False, indent=1).encode()).decode()})
    r.raise_for_status()
    return r.json()["content"]["sha"]


def _scarica(http: httpx.Client, file_id: str, dest: Path) -> Path:
    r = http.get(f"{TG}/bot{config.TELEGRAM_BOT_TOKEN}/getFile", params={"file_id": file_id})
    r.raise_for_status()
    p = r.json()["result"]["file_path"]
    dest.write_bytes(http.get(f"{TG}/file/bot{config.TELEGRAM_BOT_TOKEN}/{p}", timeout=120).content)
    return dest


def _carica(http: httpx.Client, chat: int, path: Path) -> dict:
    with path.open("rb") as f:
        r = http.post(f"{TG}/bot{config.TELEGRAM_BOT_TOKEN}/sendDocument", timeout=300,
                      data={"chat_id": str(chat), "disable_notification": "true",
                            "disable_content_type_detection": "true"},
                      files={"document": (path.name, f, "video/mp4")})
    j = r.json()
    if not j.get("ok"):
        raise RuntimeError(f"Telegram: {j.get('description')}")
    m = j["result"]
    try:
        http.post(f"{TG}/bot{config.TELEGRAM_BOT_TOKEN}/deleteMessage",
                  data={"chat_id": str(chat), "message_id": m["message_id"]})
    except Exception:
        pass
    doc = m.get("document") or m.get("video") or {}
    th = doc.get("thumbnail") or doc.get("thumb") or {}
    return {"file": doc["file_id"], "anteprima": th.get("file_id"), "mb": round(path.stat().st_size / 1e6, 1)}


def _trascrivi(audio: Path, solo_se_parla: bool = False) -> list[dict]:
    if not config.OPENAI_API_KEY:
        return []
    from openai import OpenAI
    with audio.open("rb") as f:
        r = OpenAI(api_key=config.OPENAI_API_KEY).audio.transcriptions.create(
            model="whisper-1", file=f, response_format="verbose_json",
            timestamp_granularities=["word", "segment"] if solo_se_parla else ["word"], language="it")
    if solo_se_parla:
        # Gabriele 03/12: nelle clip "più che parole sono suoni" (fuoco, passi, respiri): niente sottotitoli
        # inventati, si tengono solo i pezzi in cui la trascrizione è sicura che qualcuno stia parlando
        seg = getattr(r, "segments", None) or []
        buoni = [(x.start, x.end) for x in seg
                 if getattr(x, "no_speech_prob", 1) < 0.4 and getattr(x, "avg_logprob", -9) > -0.8]
        if not buoni:
            return []
        r.words = [w for w in (getattr(r, "words", None) or []) if any(a - 0.1 <= w.start <= b for a, b in buoni)]
        r.text = " ".join(w.word for w in r.words)
    try:
        from . import costi
        costi._aggiungi("trascrizione video", float(getattr(r, "duration", 0) or 0) / 60 * 0.006 * costi.EURO_PER_DOLLARO)
    except Exception:
        pass
    parole = [{"word": w.word, "start": w.start, "end": w.end} for w in (getattr(r, "words", None) or [])]
    parole = _punteggiatura(parole, getattr(r, "text", "") or "")
    return _correggi(parole)


CORREGGI_TOOL = {
    "name": "parole_corrette",
    "description": "Le stesse parole, nello stesso numero e ordine, scritte in italiano corretto.",
    "input_schema": {"type": "object", "properties": {"parole": {"type": "array", "items": {"type": "string"}}},
                     "required": ["parole"], "additionalProperties": False}}


def _correggi(parole: list[dict]) -> list[dict]:
    """Gabriele 03/12: "nei sottotitoli italiano corretto": accenti (è, perché, più, città), apostrofi (all', un'),
    maiuscole e punteggiatura. Claude riscrive ogni parola senza cambiarla né spostarla (meno di 1 centesimo)."""
    if not parole:
        return parole
    import re as _re
    try:
        from . import writer
        voce = [p["word"].strip() + (p.get("punt") or "") for p in parole]
        r = writer._tool_call(
            "Correggi l'ortografia di una trascrizione automatica in italiano, parola per parola.",
            [{"type": "text", "text":
              "Ecco le parole di una voce narrante, una per elemento, in ordine:\n" + json.dumps(voce, ensure_ascii=False) +
              "\n\nRestituisci ESATTAMENTE lo stesso numero di elementi, nello stesso ordine. Per ogni elemento correggi solo "
              "la scrittura: accenti (e→è quando è verbo, perche→perché, piu→più, citta→città, po→po'), apostrofi "
              "(All→All' davanti a vocale se la parola dopo è 'alba': l'apostrofo resta attaccato a questo elemento), "
              "maiuscole a inizio frase, punteggiatura in fondo all'elemento (virgola, punto, punto di domanda). "
              "Non cambiare, aggiungere, unire o dividere parole."}],
            CORREGGI_TOOL, model=config.REVISE_MODEL, max_tokens=4000)
        nuove = r.get("parole") or []
        if len(nuove) != len(parole):
            log.warning("Studio: correzione sottotitoli scartata (%s parole invece di %s)", len(nuove), len(parole))
            return parole
        norm = lambda x: _re.sub(r"[^a-zà-ÿ]", "", x.lower().replace("è", "e").replace("é", "e").replace("à", "a")
                                 .replace("ò", "o").replace("ù", "u").replace("ì", "i"))
        for p, n in zip(parole, nuove):
            n = (n or "").strip()
            if not n or norm(n)[:3] != norm(p["word"])[:3]:      # parola cambiata davvero: si tiene l'originale
                continue
            coda = _re.search(r"[.,;:!?…]+$", n)
            p["word"] = n[:coda.start()] if coda else n
            p["punt"] = coda.group(0) if coda else ""
    except Exception as e:
        log.warning("Studio: correzione sottotitoli non riuscita (%s)", e)
    return parole


def _punteggiatura(parole: list[dict], testo: str) -> list[dict]:
    """Le parole di Whisper arrivano senza punteggiatura: la si riprende dal testo completo, così i tagli possono
    cadere a fine frase (punto) o almeno su una virgola (Gabriele 03/12: "non è ben a tempo con il voiceover")."""
    import re as _re
    token = _re.findall(r"[\wÀ-ÿ]+[^\s\wÀ-ÿ]*", testo)   # "nell'inchiostro." -> "nell'", "inchiostro."
    k = 0
    norm = lambda x: _re.sub(r"[^\wÀ-ÿ]", "", x.lower())
    for p in parole:
        w = norm(p["word"])
        for j in range(k, min(k + 4, len(token))):
            if norm(token[j]).startswith(w[:4]) or w.startswith(norm(token[j])[:4]):
                coda = _re.search(r"[.,;:!?…]+$", token[j])
                if coda:
                    p["punt"] = coda.group(0)
                # Gabriele 03/12: "mi servono gli apostrofi". Whisper dà "All" e "alba": la parola si riprende dal
                # testo completo, che ha "All'" (e "nell'", "dall'", "un'").
                pulita = _re.sub(r"[.,;:!?…\"»«]+$", "", token[j])
                if norm(pulita) == w and pulita.endswith(("'", "’")):
                    p["word"] = pulita
                k = j + 1
                break
    return parole


def _fotogramma(path: str) -> str | None:
    """Un fotogramma a metà clip, piccolo, per far capire a Claude cosa si vede in quella scena."""
    try:
        import cv2
        v = cv2.VideoCapture(path)
        v.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(v.get(cv2.CAP_PROP_FRAME_COUNT) / 2)))
        ok, f = v.read()
        if not ok:
            return None
        h, w = f.shape[:2]
        f = cv2.resize(f, (256, int(h * 256 / w)))
        return base64.b64encode(cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 70])[1].tobytes()).decode()
    except Exception:
        return None


EFFETTI_TOOL = {
    "name": "posiziona_effetti",
    "description": "Decide su quali scene va ogni effetto sonoro.",
    "input_schema": {"type": "object", "properties": {"posizioni": {"type": "array", "items": {
        "type": "object", "properties": {
            "effetto": {"type": "string", "description": "nome del file dell'effetto, identico"},
            "scena": {"type": "integer",
                      "description": "indice della UNA scena (0 = prima clip) in cui la cosa che fa quel suono è "
                                     "protagonista e si vede meglio; -1 se nessuna"},
            "tipo": {"type": "string", "enum": ["ambiente", "colpo"],
                     "description": "ambiente = suono continuo (fuoco, pioggia, folla): dura tutta la scena; "
                                    "colpo = suono secco (martello, porta, sparo): una volta a inizio scena"},
            "volume": {"type": "number", "description": "0.3 sottile, 0.6 normale, 0.9 forte"}},
        "required": ["effetto", "scena", "tipo", "volume"], "additionalProperties": False}}},
        "required": ["posizioni"], "additionalProperties": False}}


def _posiziona_effetti(effetti: list[dict], parole: list[dict], clip: list[str]) -> list[dict]:
    """Gabriele 03/12: "se senti il dong di un martello e c'è la scena di un martello, lo metti lì". Claude guarda un
    fotogramma per scena, legge la voce con i tempi e il nome di ogni effetto, e decide dove farlo partire
    (meno di 2 centesimi a video). Se non risponde: effetto sulla parola che somiglia al nome del file, o in ordine
    sulle scene."""
    import re as _re
    nomi = [e["nome"] for e in effetti]
    try:
        from . import writer
        voce = " ".join(f"[{i}]{p['word'].strip()}{p.get('punt', '')}" for i, p in enumerate(parole))[:6000]
        content = [{"type": "text", "text": "Video verticale per Instagram (narrazione cupa e cinematografica). "
                    f"Ecco le {len(clip)} scene in ordine, un fotogramma ciascuna:"}]
        for i, c in enumerate(clip):
            b64 = _fotogramma(c)
            content.append({"type": "text", "text": f"Scena {i}:"})
            if b64:
                content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}})
        content.append({"type": "text", "text":
            "Voce (indice tra parentesi quadre prima di ogni parola):\n" + (voce or "(nessuna voce)") +
            "\n\nEffetti sonori caricati (nomi dei file): " + ", ".join(nomi) +
            "\n\nOgni effetto va su UNA SOLA scena: quella in cui la cosa che fa quel suono è protagonista (Gabriele "
            "03/12: il fuoco solo nella scena del rogo con il libro che brucia, non in quelle prima o dopo, anche se lì "
            "si nomina il fuoco o si vede qualche fiamma). Suona solo per la durata di quella scena. Se un effetto "
            "non c'entra con nessuna scena, scena = -1."})
        r = writer._tool_call("", content, EFFETTI_TOOL, max_tokens=1500)
        per_nome = {e["nome"]: e for e in effetti}
        out = []
        for p in (r.get("posizioni") or [])[:10]:
            e = per_nome.get(p.get("effetto"))
            if not e:
                continue
            k = int(p.get("scena", -1))
            if 0 <= k < len(clip):          # una sola scena, dal primo all'ultimo fotogramma, poi silenzio
                out.append({**e, "parola": -1, "scena": k, "fino_scena": k, "della_clip": True,
                            "continuo": p.get("tipo") == "ambiente",
                            "volume": max(0.2, min(1.0, float(p.get("volume", 0.7))))})
        if out:
            return out
    except Exception as ex:
        log.warning("Studio: posizionamento effetti con Claude non riuscito (%s), uso i nomi dei file", ex)
    norm = lambda x: _re.sub(r"[^a-zà-ÿ]", "", x.lower())
    out = []
    for i, e in enumerate(effetti):
        radice = norm(Path(e["nome"]).stem.split("_")[-1])[:5]
        idx = next((j for j, p in enumerate(parole) if radice and norm(p["word"]).startswith(radice)), -1)
        out.append({**e, "parola": idx, "scena": -1 if idx >= 0 else min(i, len(clip) - 1), "volume": 0.7})
    return out


def _re_ap(t: str) -> str:
    import re as _re
    return _re.sub(r"(\w['’])\s+(?=\w)", r"\1", t)


IMMAGINI = {".jpg", ".jpeg", ".png", ".webp"}


def _immagine_in_clip(img: Path, dest: Path, formato: str, anima: bool = False, verso: int = 1) -> str:
    """Un'immagine diventa una clip ferma di 12 s: intera (mai tagliata, anche se è una slide 4:5 con il testo)
    sopra la stessa immagine sfocata a riempire lo schermo."""
    sys.path.insert(0, str(config.ROOT))
    from video import monta as _m
    W, H = (1080, 1350) if formato == "4:5" else (1080, 1920)
    # Gabriele 07/12: le illustrazioni (stessa forma del video, più o meno) diventano clip animate 2.5D: movimento
    # lento di camera e profondità, zero crediti. Le slide con il testo (forma diversa) restano intere e ferme.
    if anima:
        try:
            import cv2
            im = cv2.imread(str(img))
            r = (im.shape[1] / im.shape[0]) / (W / H) if im is not None else 0
            if 0.75 <= r <= 1.35:
                from video.anima import anima_immagine
                anima_immagine(str(img), str(dest), W, H, durata=8.0, verso=verso)
                return str(dest)
        except Exception as e:
            log.warning("Studio: animazione 2.5D non riuscita (%s), immagine ferma", e)
    vf = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:2,eq=brightness=-0.12[bg];"
          f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p[v]")
    subprocess.run([_m.ffmpeg(), "-v", "error", "-y", "-loop", "1", "-i", str(img), "-t", "12", "-r", "30",
                    "-filter_complex", vf, "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                    "-threads", "2", str(dest)], check=True, capture_output=True, timeout=300)
    return str(dest)


def _accento(pagina: str) -> str:
    try:
        from . import storie
        return (storie.PALETTE_PAGINA.get(pagina) or {}).get("accento") or "#D9B46A"
    except Exception:
        return "#D9B46A"


def _lavora(http: httpx.Client, path: str) -> None:
    job, sha = _leggi(http, path)
    if job.get("stato") != "in coda":
        return
    job["stato"], job["inizio"] = "in lavorazione", time.strftime("%Y-%m-%d %H:%M")
    sha = _scrivi(http, path, job, sha)
    cart = CARTELLA / job["id"]
    shutil.rmtree(cart, ignore_errors=True)
    cart.mkdir(parents=True, exist_ok=True)
    try:
        clip = []
        for i, c in enumerate(job["clip"]):
            est = Path(c.get("nome", "")).suffix.lower()
            if est in IMMAGINI and job.get("modo") == "mix":   # mix: le immagini restano immagini
                clip.append(str(_scarica(http, c["file"], cart / f"img{i:03d}{est}")))
            elif est in IMMAGINI:     # Gabriele 03/12: immagini a rotazione: ogni immagine diventa una clip ferma
                img = _scarica(http, c["file"], cart / f"img{i:02d}{est}")
                clip.append(_immagine_in_clip(img, cart / f"clip{i:02d}.mp4", job.get("formato", "9:16"),
                                              anima=job.get("anima_immagini", True) is not False,
                                              verso=1 if i % 2 == 0 else -1))
            else:
                clip.append(str(_scarica(http, c["file"], cart / f"clip{i:02d}.mp4")))
        audio = _scarica(http, job["audio"]["file"], cart / ("voce" + Path(job["audio"].get("nome", "a.mp3")).suffix)) \
            if job.get("audio") else None
        finito = len(clip) == 1 and not audio and job.get("modo") not in ("parlate", "mix")   # video già montato: solo suoni
        if job.get("modo") == "parlate":           # la voce è dentro le clip: si mette in fila e si trascrive quella
            sys.path.insert(0, str(config.ROOT))
            from video import monta as _m
            audio = Path(_m.audio_da_clip(clip, str(cart / "voce_clip.wav")))
        if finito and job.get("sottotitoli"):    # video già montato: sottotitoli dalla sua voce, se chiesti
            sys.path.insert(0, str(config.ROOT))
            from video import monta as _m
            if _m.ha_audio(clip[0]):
                audio_f = Path(_m.audio_da_clip([clip[0]], str(cart / "voce_finito.wav")))
                parole = _trascrivi(audio_f)
            else:
                parole = []
        else:
            parole = _trascrivi(audio) if audio and not finito else []   # serve anche senza sottotitoli: i tagli vanno a tempo con la voce
        # Gabriele 03/12: clip "con il loro audio" (parlano da sole): la loro voce si trascrive a parte per i sottotitoli
        parole_clip = {}
        con_audio = [int(x) for x in (job.get("clip_con_audio") or []) if 0 <= int(x) < len(clip)]
        if False:   # 03/12: nelle clip ci sono suoni, non battute: niente trascrizione (la voce narrante non aspetta)
            sys.path.insert(0, str(config.ROOT))
            from video import monta as _m
            for i in con_audio:
                try:
                    if _m.ha_audio(clip[i]):
                        wav = _m.audio_da_clip([clip[i]], str(cart / f"clip{i:02d}.wav"))
                        parole_clip[str(i)] = [{"word": w["word"], "start": round(float(w["start"]), 3),
                                                "end": round(float(w["end"]), 3), "punt": w.get("punt", "")}
                                               for w in _trascrivi(Path(wav), solo_se_parla=True)]
                except Exception as e:
                    log.warning("Studio: trascrizione clip %s non riuscita (%s)", i, e)
        musica = str(_scarica(http, job["musica"]["file"], cart / ("musica" + Path(job["musica"].get("nome", "m.mp3")).suffix))) \
            if job.get("musica") else None
        effetti = []
        for i, e in enumerate(job.get("effetti") or []):
            effetti.append({"nome": e.get("nome", f"effetto{i}"),
                            "path": str(_scarica(http, e["file"], cart / f"fx{i:02d}{Path(e.get('nome', 'a.mp3')).suffix}"))})
            if isinstance(e.get("scena"), int):     # effetto attaccato a una clip: si sa già dove va
                effetti[-1].update(scena=e["scena"], parola=-1, della_clip=True,
                                   volume=float(e.get("volume") or 0.8), offset=float(e.get("offset") or 0),
                                   continuo=bool(e.get("continuo")),
                                   **({"fino_scena": e["fino_scena"]} if isinstance(e.get("fino_scena"), int) else {}))
        if effetti and not all(e.get("della_clip") for e in effetti):
            effetti = _posiziona_effetti(effetti, parole, clip)
            job["effetti_posizioni"] = [{k: v for k, v in e.items() if k != "path"} for e in effetti]
        uscita = cart / f"{job.get('pagina', 'video')}_{job['id']}.mp4"
        lavoro = {"clip": clip, "audio": str(audio) if audio else None, "uscita": str(uscita),
                  "accento": _accento(job.get("pagina", "")), "parole": parole,
                  "sottotitoli": job.get("sottotitoli", True), "formato": job.get("formato", "9:16"),
                  "modo": job.get("modo", "voce"), "enfasi": job.get("enfasi") or [], "tagli": job.get("tagli") or [],
                  "musica": musica, "volume_musica": job.get("volume_musica", 15),
                  "abbassa_musica": job.get("abbassa_musica", 30), "effetti": effetti,
                  "taglia": job.get("taglia") or {}, "musica_da_scena": job.get("musica_da_scena"),
                  "clip_con_audio": con_audio, "parole_clip": parole_clip,
                  "volume_clip": job.get("volume_clip") or {},
                  "testi_clip": [c.get("testo", "") for c in job["clip"]],
                  "secondi_immagine": job.get("secondi_immagine")}
        (cart / "lavoro.json").write_text(json.dumps(lavoro, ensure_ascii=False), encoding="utf-8")
        def _limite():   # il montaggio non può prendersi la memoria del bot: oltre 1,1 GB si ferma lui, non il bot
            try:
                import resource
                resource.setrlimit(resource.RLIMIT_DATA, (1400 * 2**20, 1400 * 2**20))
            except Exception:
                pass
        p = subprocess.run(["nice", "-n", "15", sys.executable, "-m", "video.monta", str(cart / "lavoro.json")],
                           preexec_fn=_limite, cwd=str(config.ROOT), capture_output=True, text=True, timeout=1800)
        if p.returncode != 0 or not uscita.exists():
            log.warning("Studio: montaggio fallito, dettagli:\n%s", (p.stderr or "")[-2500:])
            raise RuntimeError((p.stderr or "montaggio non riuscito").strip().splitlines()[-1][:300])
        info = json.loads(p.stdout.strip().splitlines()[-1])
        chat = json.loads(base64.b64decode(http.get(
            f"{API}/repos/{config.GITHUB_REPO}/contents/_config/deposito.json", headers=_h(),
            params={"ref": archivio.RAMO}).json()["content"]))["chat"]
        job["video"] = _carica(http, int(chat), uscita)
        job["parole"] = [{"w": p_["word"], "s": round(p_["start"], 2), "e": round(p_["end"], 2), "p": p_.get("punt", "")}
                         for p_ in parole][:400]          # per controllare i tagli rispetto alla voce
        job.update(stato="pronto", fine=time.strftime("%Y-%m-%d %H:%M"), info=info,
                   sottotitoli_testo=_re_ap(" ".join(w["word"] for w in parole))[:4000])
        log.info("Studio: video %s pronto (%s s)", job["id"], info.get("durata"))
    except Exception as e:
        log.exception("Studio: lavoro %s non riuscito", job.get("id"))
        job.update(stato="errore", errore=str(e)[:300])
    finally:
        shutil.rmtree(cart, ignore_errors=True)
    _, sha = _leggi(http, path)
    _scrivi(http, path, job, sha)


def _giro() -> None:
    try:   # dopo un riavvio del bot: i lavori rimasti a metà tornano in coda
        with httpx.Client(timeout=60) as http:
            for path, _sha in _lavori(http):
                job, sha = _leggi(http, path)
                if job.get("stato") == "in lavorazione":
                    # interrotto da un riavvio: si riprova una volta sola, poi errore (niente giri infiniti)
                    job["tentativi"] = int(job.get("tentativi") or 0) + 1
                    if job["tentativi"] >= 2:
                        job.update(stato="errore", errore="Il montaggio si è interrotto due volte (memoria del "
                                   "server). Riprova con meno clip o clip più corte.")
                    else:
                        job["stato"] = "in coda"
                    _scrivi(http, path, job, sha)
    except Exception as e:
        log.warning("Studio: ripristino coda non riuscito (%s)", e)
    while True:
        try:
            with httpx.Client(timeout=60) as http:
                for path, _sha in sorted(_lavori(http)):
                    try:
                        job, _ = _leggi(http, path)
                    except Exception:
                        continue
                    if job.get("stato") == "in coda":
                        _lavora(http, path)
                        break                      # uno alla volta, poi si ricontrolla
        except Exception as e:
            log.warning("Studio: controllo coda non riuscito (%s)", e)
        time.sleep(30)


def avvia() -> None:
    global _avviato
    if _avviato or not archivio.attivo():
        return
    _avviato = True
    threading.Thread(target=_giro, daemon=True, name="studio-video").start()
    log.info("Studio Video: in ascolto dei lavori")
