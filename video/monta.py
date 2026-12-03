"""Montaggio automatico dei video (Studio Video, Gabriele 01/12).

Dalle clip (5 s circa, fatte con Dzine o altro) prende i pezzi migliori, li taglia sulle pause della voce, alterna
inquadrature larghe e primi piani, mette la voce e i sottotitoli nello stile della pagina ed esporta in 9:16.

Regole di Gabriele:
- ogni pezzo di clip si usa UNA volta sola, mai la stessa clip due volte di fila;
- inquadrature di circa 1,5-3 s, il cambio cade all'inizio di una frase;
- se il girato non basta, si rallenta appena (mai sotto 0,8); se non basta ancora, il video si ferma dove finisce
  il girato e lo si dice (niente ripetizioni nascoste).

Uso: python -m video.monta lavoro.json   (lavoro.json: clip, audio, uscita, accento, parole, formato)
Gira come processo a parte, a bassa priorità, sul server del bot.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
cv2.setNumThreads(1)
FONT = ROOT / "assets" / "montserrat_bold.ttf"
FPS = 30
VEL_MIN = 0.8
SALTA = 0.25          # le clip fatte con l'IA spesso partono ferme


def ffmpeg() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


# ------------------------------------------------------------------ audio

def durata_audio(path: str) -> float:
    out = subprocess.run([ffmpeg(), "-i", path, "-f", "null", "-"], capture_output=True, text=True).stderr
    t = re.findall(r"time=(\d+):(\d+):([\d.]+)", out)
    if not t:
        return 0.0
    h, m, s = t[-1]
    return int(h) * 3600 + int(m) * 60 + float(s)


def pause(path: str) -> list[float]:
    """Inizi delle frasi (fine dei silenzi) nella voce."""
    out = subprocess.run([ffmpeg(), "-i", path, "-af", "silencedetect=noise=-32dB:d=0.25", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return [float(x) for x in re.findall(r"silence_end: ([\d.]+)", out)]


def tagli(path: str, totale: float, minimo: float = 0.8, massimo: float = 2.0) -> list[tuple[float, float]]:
    punti = [0.0] + [p for p in pause(path) if 0 < p < totale - 0.5] + [totale]
    shots, a = [], 0.0
    for p in punti[1:]:
        if p - a < minimo and p != totale:
            continue
        while p - a > massimo:                       # frase lunga: si spezza in parti uguali
            n = int(np.ceil((p - a) / massimo))
            step = (p - a) / n
            shots.append((a, a + step))
            a += step
        if p - a >= 0.4 or not shots:
            shots.append((a, p))
        else:
            shots[-1] = (shots[-1][0], p)
        a = p
    return shots


def segmenti_a_tempo(parole: list[dict], totale: float, lunghezze: list[float], audio: str | None = None,
                     pesi: list[float] | None = None
                     ) -> list[tuple[float, float]]:
    """Gabriele 03/12: le clip vanno A TEMPO con la voce. Con N clip la voce si divide in N pezzi, tagliando nelle
    pause tra le frasi (mai a metà parola), e ogni clip copre il suo pezzo, nell'ordine dei nomi. I pezzi cercano di
    durare quanto le clip, ma il taglio giusto (la pausa) conta di più."""
    n = len(lunghezze)
    if n <= 1:
        return [(0.0, totale)]
    cand = []                                       # (tempo del taglio, quanto è "naturale" tagliare lì)
    for a_, b_ in zip(parole, parole[1:]):
        gap = float(b_["start"]) - float(a_["end"])
        punt = a_.get("punt") or ""
        peso = min(gap, 0.8) + (3.0 if any(c in punt for c in ".!?…") else 1.2 if any(c in punt for c in ",;:") else 0)
        # il taglio cade appena prima che inizi la frase nuova (non a metà della pausa): la scena cambia sulla voce
        cand.append((max(float(a_["end"]), float(b_["start"]) - 0.08), peso))
    if not cand and audio:
        cand = [(t, 0.5) for t in pause(audio)]
    cand = [c for c in cand if 0.6 < c[0] < totale - 0.6]
    if len(cand) < n - 1:                           # troppo poche pause: tagli a intervalli regolari
        return [(totale * i / n, totale * (i + 1) / n) for i in range(n)]
    somma = sum(lunghezze)
    pesi = pesi or [1.0] * n
    somma = sum(L * w for L, w in zip(lunghezze, pesi))
    target = [totale * L * w / somma for L, w in zip(lunghezze, pesi)]   # le clip con enfasi chiedono più tempo
    T = [0.0] + [c[0] for c in cand] + [totale]
    G = [0.0] + [c[1] for c in cand] + [0.0]
    INF = float("inf")
    C = len(T)

    def costo(i, j, k):                              # pezzo dal punto i al punto j per la clip k
        d = T[j] - T[i]
        c = ((d - target[k]) / max(target[k], 0.5)) ** 2
        if d < 1.0:
            c += 4.0
        elif d < 1.8:                                # niente lampi da un secondo e mezzo (03/12: "ogni pagina")
            c += 1.5
        if d > lunghezze[k] / (0.5 if pesi[k] > 1 else 0.7):                  # oltre quello che la clip regge anche rallentata
            c += 2.0
        return 0.6 * c - 2.5 * G[j]                  # conta di più tagliare a fine frase che la durata esatta

    dp = [[INF] * C for _ in range(n + 1)]
    da = [[-1] * C for _ in range(n + 1)]
    dp[0][0] = 0.0
    for k in range(n):
        for j in range(1, C):
            if k == n - 1 and j != C - 1:
                continue
            for i in range(j):
                if dp[k][i] == INF:
                    continue
                v = dp[k][i] + costo(i, j, k)
                if v < dp[k + 1][j]:
                    dp[k + 1][j], da[k + 1][j] = v, i
    j, out = C - 1, []
    for k in range(n, 0, -1):
        i = da[k][j]
        out.append((T[i], T[j]))
        j = i
    return out[::-1]


def audio_da_clip(clip: list[str], uscita: str) -> str:
    """Modalità "clip già parlate": la voce è quella dentro ogni clip, una dopo l'altra (silenzio se una clip è muta).
    Ogni pezzo dura esattamente quanto il video della sua clip, così labiale e voce restano allineati."""
    pezzi = []
    for i, c in enumerate(clip):
        cap = cv2.VideoCapture(c)
        fps = cap.get(cv2.CAP_PROP_FPS) or 25
        n = 0
        while cap.grab():
            n += 1
        cap.release()
        dur = max(0.1, n / fps)
        out = f"{uscita}.{i:02d}.wav"
        r = subprocess.run([ffmpeg(), "-v", "error", "-y", "-i", c, "-vn", "-ac", "2", "-ar", "48000",
                            "-af", f"apad,atrim=0:{dur:.3f}", out], capture_output=True)
        if r.returncode != 0 or not Path(out).exists() or Path(out).stat().st_size < 1000:
            subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                            "-t", f"{dur:.3f}", out], capture_output=True)
        pezzi.append(out)
    lista = uscita + ".txt"
    Path(lista).write_text("".join(f"file '{p}'\n" for p in pezzi), encoding="utf-8")
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lista, "-c", "copy", uscita],
                   check=True, capture_output=True)
    for p in pezzi + [lista]:
        Path(p).unlink(missing_ok=True)
    return uscita


# ------------------------------------------------------------------ clip

class Clip:
    def __init__(self, path: str):
        self.path = path
        cap = cv2.VideoCapture(path)
        self.fps = cap.get(cv2.CAP_PROP_FPS) or 25
        self.n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        piccoli = []
        while True:
            ok, f = cap.read()
            if not ok:
                break
            piccoli.append(cv2.cvtColor(cv2.resize(f, (144, 256)), cv2.COLOR_BGR2GRAY).astype(np.float32))
        cap.release()
        self.n = len(piccoli)
        mov = np.array([0.0] + [np.abs(piccoli[i] - piccoli[i - 1]).mean() for i in range(1, self.n)])
        nit = np.array([cv2.Laplacian(x, cv2.CV_32F).var() for x in piccoli]) if piccoli else np.zeros(0)
        self.punti = mov / (mov.max() + 1e-6) * 0.6 + nit / (nit.max() + 1e-6) * 0.4 if self.n else mov
        self.usato = int(SALTA * self.fps)            # da qui in poi il girato è libero
        self.usata = False

    @property
    def resto(self) -> float:
        return max(0.0, (self.n - self.usato) / self.fps)

    def prendi(self, secondi: float) -> int:
        """Il pezzo migliore tra quelli ancora liberi (in avanti, così nessun pezzo si ripete)."""
        k = int(round(secondi * self.fps))
        ultimo = self.n - k
        if ultimo <= self.usato:
            i0 = self.usato
        else:
            # si cerca il momento migliore solo nel mezzo secondo successivo: il girato saltato è perso
            fine = min(ultimo, self.usato + int(0.5 * self.fps))
            i0 = max(range(self.usato, fine + 1), key=lambda i: self.punti[i:i + k].mean())
        self.usato = min(self.n, i0 + k)
        return i0

    def fotogrammi(self, i0: int, quanti: int, vel: float) -> "Lettore":
        serve = int(np.ceil(quanti / FPS * self.fps * vel)) + 2
        return Lettore(self.path, i0, min(serve, max(0, self.n - i0)))


class Lettore:
    """Fotogrammi letti uno alla volta, quando servono (Gabriele 03/12: tenerli tutti in memoria ha fatto superare
    il limite del server). Gli indici vanno solo in avanti, come durante il montaggio."""

    def __init__(self, path: str, i0: int, n: int):
        self.cap = cv2.VideoCapture(path)
        if i0:
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, i0)
        self.n, self.pos, self.f = n, -1, None

    def __len__(self) -> int:
        return self.n

    def __getitem__(self, i: int) -> np.ndarray:
        i = min(max(i, 0), self.n - 1)
        while self.pos < i:
            ok, f = self.cap.read()
            if not ok:
                self.n = max(1, self.pos + 1)
                break
            self.f, self.pos = f, self.pos + 1
        return self.f

    def __del__(self):
        try:
            self.cap.release()
        except Exception:
            pass


def fuoco(f: np.ndarray) -> tuple[float, float]:
    """Dove stringere il primo piano: il teschio (osso chiaro in alto) o il terzo superiore."""
    b, g, r = [f[..., i].astype(int) for i in range(3)]
    s = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)[..., 1]
    osso = ((r > 140) & (g > 110) & (b > 70) & (r - b < 120) & (s < 140)).astype(np.uint8)
    n, lab, st, cen = cv2.connectedComponentsWithStats(osso)
    h, w = f.shape[:2]
    cand = [i for i in range(1, n) if st[i, 4] > 0.004 * h * w and cen[i][1] < h * 0.5]
    if cand:
        k = max(cand, key=lambda i: st[i, 4])
        x, y, ww, hh = st[k, :4]
        return x + ww / 2, y + hh * 0.45
    return w / 2, h * 0.33


def inquadra(f: np.ndarray, W: int, H: int, zoom: float, t: float, cx: float, cy: float) -> np.ndarray:
    h, w = f.shape[:2]
    sc = max(W / w, H / h) * zoom * (1 + 0.03 * t)
    nw, nh = int(w * sc) + 1, int(h * sc) + 1
    g = cv2.resize(f, (nw, nh), interpolation=cv2.INTER_LANCZOS4)
    x = int(np.clip(cx * sc - W / 2, 0, nw - W))
    y = int(np.clip(cy * sc - H * 0.42, 0, nh - H))
    return g[y:y + H, x:x + W]


# ------------------------------------------------------------------ sottotitoli

def blocchi_sottotitoli(parole: list[dict], max_parole: int = 5, max_dur: float = 1.8) -> list[dict]:
    """Sottotitoli a frase (stile Semidio, Gabriele 01/12): una frase breve alla volta, si va a capo sulla
    punteggiatura o dopo circa 7 parole."""
    out, cur = [], []
    for p in parole:
        w = (p.get("word") or "").strip()
        if not w:
            continue
        if cur and not cur[-1]["word"].endswith(("'", "’")) and (len(cur) >= max_parole or p["end"] - cur[0]["start"] > max_dur or cur[-1]["word"][-1:] in ".?!,;:" or cur[-1].get("punt")):
            out.append({"start": cur[0]["start"], "end": cur[-1]["end"], "parole": [c["word"] for c in cur]})
            cur = []
        # 03/12 italiano corretto: dentro il sottotitolo restano virgole, ? e ! (il punto finale si toglie al disegno)
        cur.append({"word": w + (p.get("punt") or ""), "start": float(p["start"]), "end": float(p["end"]),
                    "punt": p.get("punt", "")})
    if cur:
        out.append({"start": cur[0]["start"], "end": cur[-1]["end"], "parole": [c["word"] for c in cur]})
    for i in range(len(out) - 1):                     # niente buchi brevi tra un sottotitolo e l'altro
        if out[i + 1]["start"] - out[i]["end"] < 0.5:
            out[i]["end"] = out[i + 1]["start"]
    return out


FONT_SUB = ROOT / "assets" / "montserrat_semibold.ttf"


def disegna_sottotitolo(img: np.ndarray, parole: list[str], accento: tuple, W: int, H: int) -> np.ndarray:
    """Leggibili su qualsiasi sfondo (Gabriele 03/12: "non si leggono bene"): grassetto bianco, contorno nero
    sottile e ombra morbida, scritti normali come Semidio, al centro un po' sotto la metà, massimo 2 righe."""
    testo = " ".join(parole).strip()
    testo = re.sub(r"\s+([,.!?;:])", r"\1", testo)
    testo = re.sub(r"(\w['’])\s+(?=\w)", r"\1", testo)   # Gabriele 03/12: apostrofi, "all'alba" e non "all alba"
    testo = testo.rstrip(".,;:")
    if not testo:
        return img
    size = int(W * 0.058)
    font = ImageFont.truetype(str(FONT), size)
    tmp = ImageDraw.Draw(Image.new("L", (1, 1)))
    righe, cur = [], ""
    for w in testo.split():
        prova = (cur + " " + w).strip()
        if cur and tmp.textlength(prova, font=font) > W * 0.80:
            righe.append(cur)
            cur = w
        else:
            cur = prova
    righe.append(cur)
    lh = int(size * 1.2)
    y0 = int(H * 0.58) - (len(righe) * lh) // 2
    sw = max(3, size // 14)
    ombra = Image.new("L", (W, H), 0)
    do = ImageDraw.Draw(ombra)
    for i, r in enumerate(righe):
        x = (W - tmp.textlength(r, font=font)) / 2
        do.text((x, y0 + i * lh + 4), r, font=font, fill=255, stroke_width=sw * 3, stroke_fill=255)
    ombra = ombra.filter(ImageFilter.GaussianBlur(size * 0.25))
    pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    pil.paste((0, 0, 0), (0, 0), ombra.point(lambda v: int(v * 0.7)))
    d = ImageDraw.Draw(pil)
    for i, r in enumerate(righe):
        x = (W - d.textlength(r, font=font)) / 2
        d.text((x, y0 + i * lh), r, font=font, fill=(255, 255, 255), stroke_width=sw, stroke_fill=(0, 0, 0))
    return cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)


def disegna_testo(img: np.ndarray, testo: str, W: int, H: int) -> np.ndarray:
    """Gabriele 03/12: immagini a rotazione con il testo sopra. Testo grande, bianco con contorno e ombra,
    centrato in alto (sopra i sottotitoli), a capo da solo; le righe vuote nel testo restano a capo."""
    testo = (testo or "").strip()
    if not testo:
        return img
    size = int(W * 0.064)
    font = ImageFont.truetype(str(FONT), size)
    tmp = ImageDraw.Draw(Image.new("L", (1, 1)))
    righe = []
    for par in testo.splitlines():
        cur = ""
        for w in par.split():
            prova = (cur + " " + w).strip()
            if cur and tmp.textlength(prova, font=font) > W * 0.84:
                righe.append(cur)
                cur = w
            else:
                cur = prova
        righe.append(cur)
    lh = int(size * 1.22)
    y0 = max(int(H * 0.08), int(H * 0.34) - (len(righe) * lh) // 2)
    sw = max(3, size // 13)
    ombra = Image.new("L", (W, H), 0)
    do = ImageDraw.Draw(ombra)
    for i, r in enumerate(righe):
        x = (W - tmp.textlength(r, font=font)) / 2
        do.text((x, y0 + i * lh + 4), r, font=font, fill=255, stroke_width=sw * 3, stroke_fill=255)
    ombra = ombra.filter(ImageFilter.GaussianBlur(size * 0.25))
    pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    pil.paste((0, 0, 0), (0, 0), ombra.point(lambda v: int(v * 0.7)))
    d = ImageDraw.Draw(pil)
    for i, r in enumerate(righe):
        x = (W - d.textlength(r, font=font)) / 2
        d.text((x, y0 + i * lh), r, font=font, fill=(255, 255, 255), stroke_width=sw, stroke_fill=(0, 0, 0))
    return cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)


def _testo_di(lavoro: dict, c) -> str:
    testi = lavoro.get("testi_clip") or []
    try:
        i = lavoro["clip"].index(c.path)
    except ValueError:
        return ""
    return testi[i] if i < len(testi) else ""


# ------------------------------------------------------------------ montaggio

def monta_parlate(lavoro: dict) -> dict:
    """Clip in cui i personaggi parlano davvero (lip sync fatto su Dzine): ogni clip intera, nell'ordine dei nomi,
    con la sua voce; a metà delle battute lunghe si passa da campo largo a primo piano. Niente tagli che rompono
    il labiale."""
    W, H = (1080, 1350) if lavoro.get("formato") == "4:5" else (1080, 1920)
    audio = lavoro.get("audio") or audio_da_clip(lavoro["clip"], str(Path(lavoro["uscita"]).with_suffix(".voce.wav")))
    accento = tuple(int(lavoro.get("accento", "#D9B46A").lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    subs = blocchi_sottotitoli(lavoro.get("parole") or []) if lavoro.get("sottotitoli", True) else []
    cmd = [ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-", "-i", audio, "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "160k", "-shortest",
           "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "22", "-maxrate", "1500k", "-bufsize", "3000k",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", lavoro["uscita"]]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    scritti, t_fine, scene = 0, 0.0, []
    try:
        for k, path in enumerate(lavoro["clip"]):
            cap = cv2.VideoCapture(path)
            fps = cap.get(cv2.CAP_PROP_FPS) or 25
            nfr = 0
            while cap.grab():
                nfr += 1
            cap.release()
            if not nfr:
                continue
            fr = Lettore(path, 0, nfr)
            dur = len(fr) / fps
            t0, t_fine = t_fine, t_fine + dur
            quanti = int(round(t_fine * FPS)) - scritti          # niente deriva tra voce e video
            largo_prima = k % 2 == 0
            cambio = quanti // 2 if dur >= 4.5 else quanti + 1   # zoom solo se serve: battute molto lunghe
            cx, cy = fuoco(fr[0])
            scene.append({"da": round(t0, 2), "a": round(t_fine, 2), "clip": Path(path).name, "durata": round(dur, 2)})
            for j in range(quanti):
                f = fr[min(len(fr) - 1, int(j / FPS * fps))]
                stretto = (j >= cambio) == largo_prima
                img = inquadra(f, W, H, 1.4 if stretto else 1.0, j / FPS, cx if stretto else f.shape[1] / 2,
                               cy if stretto else f.shape[0] * 0.33)
                t = t0 + j / FPS
                s_ = next((s for s in subs if s["start"] <= t < s["end"]), None)
                if s_:
                    img = disegna_sottotitolo(img, s_["parole"], accento, W, H)
                p.stdin.write(img.tobytes())
            scritti += quanti
    finally:
        p.stdin.close()
        p.wait()
    return {"durata": round(t_fine, 1), "voce": round(t_fine, 1), "velocita": 1.0, "scene": scene, "avvisi": []}


def _punto_di_luce(f: np.ndarray) -> tuple[float, float]:
    """Dove avvicinarsi nelle scene con enfasi: la zona più luminosa (la finestra accesa nella notte, la candela)."""
    g = cv2.GaussianBlur(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (0, 0), f.shape[1] / 25)
    _, _, _, (x, y) = cv2.minMaxLoc(g)
    h, w = f.shape[:2]
    return 0.6 * x + 0.4 * w / 2, 0.6 * y + 0.4 * h * 0.4      # non tutto sul punto: resta una scena leggibile


def _con_pause(audio: str, pezzi: list, parole: list, enfasi: set, pausa: float, uscita: str):
    """Pezzi con enfasi: la voce dice la frase PIÙ PIANO (Gabriele 03/12: "me lo dici piano", al 78% senza cambiare
    il tono) e lascia una breve pausa; rifà la voce, allunga quei pezzi e sposta i sottotitoli."""
    tagli, nuovi, spost, t = [], [], [], 0.0
    pezzi_wav = []
    for k, (a, b) in enumerate(pezzi):
        forte = k in enfasi
        if forte:   # Gabriele 03/12: "rimane una sbavatura nel voiceover" -> niente silenzio in coda alla scena lenta
            fine = [float(w["end"]) for w in parole if a <= float(w["start"]) < b]
            if fine:
                b = min(b, max(fine) + 0.12)
        extra = pausa if (forte and k < len(pezzi) - 1) else 0.0
        lento = 0.78 if forte else 1.0
        lungo = (b - a) / lento
        out = f"{uscita}.p{k:02d}.wav"
        filtro = f"apad,atrim=0:{b - a:.3f}" + (f",atempo={lento}" if lento != 1.0 else "") \
            + (f",apad=pad_dur={extra:.3f}" if extra else "")
        subprocess.run([ffmpeg(), "-v", "error", "-y", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", audio,
                        "-ac", "2", "-ar", "48000", "-af", filtro, out], check=True, capture_output=True)
        pezzi_wav.append(out)
        nuovi.append((t, t + lungo + extra))
        spost.append((a, b, t, lento))
        t += lungo + extra
    lista = uscita + ".pause.txt"
    Path(lista).write_text("".join(f"file '{p}'\n" for p in pezzi_wav), encoding="utf-8")
    voce = uscita + ".voce_pause.wav"
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lista, "-c", "copy", voce],
                   check=True, capture_output=True)
    for p_ in pezzi_wav + [lista]:
        Path(p_).unlink(missing_ok=True)
    par = []
    for w in parole:
        seg = next((x for x in spost if x[0] <= float(w["start"]) < x[1]), None)
        if seg is None:          # parola caduta in un pezzo tagliato a mano: niente sottotitolo
            continue
        a, b, t0, lento = seg
        par.append({**w, "start": t0 + (float(w["start"]) - a) / lento, "end": t0 + (float(w["end"]) - a) / lento})
    return voce, nuovi, par


def monta_a_tempo(lavoro: dict, clips: list, W: int, H: int) -> dict:
    """Una clip per pezzo di voce, in ordine, intera o quasi: si cambia scena quando cambia la frase.
    Gabriele 03/12: le clip segnate "con il loro audio" (fuoco, microfono, passi…) fanno sentire il loro suono
    sotto la voce narrante, che parte comunque dal primo fotogramma: la voce non aspetta mai."""
    con_audio = {int(x) for x in (lavoro.get("clip_con_audio") or []) if 0 <= int(x) < len(clips)}
    audio = lavoro["audio"]
    totale = durata_audio(audio)
    parole = lavoro.get("parole") or []
    lunghezze = [max(0.5, c.resto) for c in clips]
    # Gabriele 03/12: le scene importanti (es. la finestra nella notte) si segnano con la stella
    enfasi = set(int(x) for x in (lavoro.get("enfasi") or []))
    pezzi = segmenti_a_tempo(parole, totale, lunghezze, audio)
    # Gabriele 03/12: "ogni scena ha il suo voice over". Se i tagli sono stati decisi a mano (secondi della voce
    # originale, uno in meno delle clip), valgono quelli: la scena cambia esattamente dove cambia il discorso.
    tagli = sorted(float(t) for t in (lavoro.get("tagli") or []))
    if len(tagli) == len(clips) - 1 and all(0 < t < totale for t in tagli):
        punti = [0.0] + tagli + [totale]
        pezzi = list(zip(punti, punti[1:]))
    PAUSA = 0.0   # 03/12: la pausa lasciava un buco tra finestra e penna; basta la voce più lenta
    tagli_voce = [round(b, 3) for _a, b in pezzi[:-1]]
    testi = [" ".join((w["word"].strip() + (w.get("punt") or "")) for w in parole if a <= float(w["start"]) < b)
             for a, b in pezzi]
    # Gabriele 03/12: "a volte tieni un frame troppo lungo di mezzo secondo": dal pannello Modifica si accorcia la
    # fine di una scena (si toglie quel pezzo di video e di voce, di solito il silenzio prima della frase dopo)
    taglia = {int(k): float(v) for k, v in (lavoro.get("taglia") or {}).items() if str(k).isdigit()}
    if taglia:
        pezzi = [(a, max(a + 0.4, b - max(0.0, taglia.get(k, 0.0)))) for k, (a, b) in enumerate(pezzi)]
    if enfasi or taglia:
        audio, pezzi, parole = _con_pause(audio, pezzi, parole, enfasi, PAUSA, lavoro["uscita"])
        totale = durata_audio(audio)
    accento = tuple(int(lavoro.get("accento", "#D9B46A").lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    subs = blocchi_sottotitoli(parole) if lavoro.get("sottotitoli", True) else []
    cmd = [ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-", "-i", audio, "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "160k", "-shortest",
           "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "22", "-maxrate", "1500k", "-bufsize", "3000k",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", lavoro["uscita"]]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    scritti, scene, avvisi = 0, [], []
    try:
        for k_, (c, (a, b)) in enumerate(zip(clips, pezzi)):
            dur = b - a
            forte = k_ in enfasi
            vel = min(1.0, max(0.5 if forte else 0.6, c.resto / dur))   # pezzo lungo: la clip rallenta
            i0 = c.prendi(min(c.resto, dur * vel))
            quanti = int(round(b * FPS)) - scritti
            fr = c.fotogrammi(i0, quanti, vel)
            if not fr:
                continue
            cx, cy = fr[0].shape[1] / 2, fr[0].shape[0] * 0.33
            if forte:
                cx, cy = _punto_di_luce(fr[0])
            testo_sc = _testo_di(lavoro, c)
            if k_ in con_audio:     # il suono di questa clip va sotto la voce, dal pezzo di clip che si vede
                lavoro.setdefault("_audio_clip", []).append(
                    {"path": c.path, "da": round(a, 3), "a": round(b, 3), "src": round(i0 / c.fps, 3), "indice": k_})
            scene.append({"da": round(a, 2), "a": round(b, 2), "clip": Path(c.path).name, "velocita": round(vel, 2),
                          "testo": testi[k_] if k_ < len(testi) else "",
                          "enfasi": forte})
            for j in range(quanti):
                t = a + j / FPS
                f = fr[min(len(fr) - 1, int(j / FPS * c.fps * vel))]   # se finisce, resta sull'ultimo fotogramma
                # enfasi: avvicinamento lento e continuo verso il centro dell'azione (fino a +12%)
                zoom = 1.0 + (0.22 * (j / max(1, quanti)) ** 1.3 if forte else 0.0)
                # Gabriele 03/12: le clip restano come sono (inquadratura e movimenti loro), niente zoom aggiunti:
                # ingrandire taglia lo scheletro a metà. Solo le scene con la stella si avvicinano piano.
                img = inquadra(f, W, H, zoom, 0.0, cx, cy)
                if testo_sc:
                    img = disegna_testo(img, testo_sc, W, H)
                s_ = next((s for s in subs if s["start"] <= t < s["end"]), None)
                if s_:
                    img = disegna_sottotitolo(img, s_["parole"], accento, W, H)
                p.stdin.write(img.tobytes())
            scritti += quanti
    finally:
        p.stdin.close()
        p.wait()
    lenti = [s_ for s_ in scene if s_["velocita"] < 0.8]
    if lenti:
        avvisi.append(f"{len(lenti)} clip rallentate molto perché la frase è lunga: con una clip in più per quelle "
                      "frasi verrebbe più fluido.")
    return {"durata": round(totale, 1), "voce": round(totale, 1), "velocita": 1.0, "scene": scene, "avvisi": avvisi,
            "_inizi_parole": [round(float(w["start"]), 2) for w in parole], "tagli_voce": tagli_voce}


def _intercala(lavoro: dict, tutte: list, con_audio: set, idx_voce: list, voce: str, pezzi: list, parole: list,
               testi: list):
    """Mette in fila le scene: le clip mute prendono il loro pezzo di voce narrante, le clip con audio restano
    intere col loro suono (la narrazione aspetta). Ricostruisce la traccia audio e i tempi dei sottotitoli."""
    pz_voce = dict(zip(idx_voce, pezzi))
    par_clip = lavoro.get("parole_clip") or {}
    out = lavoro["uscita"] + ".intercalata.wav"
    ins, filtri, n, t = ["-i", voce], [], 0, 0.0
    pezzi_fin, parole_fin, testi_fin = [], [], []
    for i, c in enumerate(tutte):
        if i in con_audio:
            c.usato = 0                                    # dall'inizio, così audio e immagine restano a tempo
            c.col_suo_audio = True
            d = max(0.5, c.n / c.fps)
            k = len(ins) // 2
            ins += ["-i", c.path]
            g = max(0.0, min(2.0, float((lavoro.get("volume_clip") or {}).get(str(i), 100)) / 100))
            if ha_audio(c.path):
                filtri.append(f"[{k}:a]atrim=0:{d:.3f},asetpts=PTS-STARTPTS,aformat=sample_rates=44100:channel_layouts=stereo,"
                              f"volume={g:.2f},apad=whole_dur={d:.3f}[s{n}]")
            else:
                filtri.append(f"anullsrc=r=44100:cl=stereo,atrim=0:{d:.3f}[s{n}]")
            lavoro.setdefault("_senza_voce", []).append((round(t, 3), round(t + d, 3)))
            ws = par_clip.get(str(i)) or []
            for w in ws:
                parole_fin.append({**w, "start": t + float(w["start"]), "end": t + float(w["end"])})
            testi_fin.append(" ".join(w["word"].strip() + (w.get("punt") or "") for w in ws))
        else:
            a, b = pz_voce[i]
            d = b - a
            filtri.append(f"[0:a]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS,"
                          f"aformat=sample_rates=44100:channel_layouts=stereo[s{n}]")
            for w in parole:
                if a <= float(w["start"]) < b:
                    parole_fin.append({**w, "start": t + float(w["start"]) - a, "end": t + float(w["end"]) - a})
            testi_fin.append(testi[idx_voce.index(i)] if idx_voce.index(i) < len(testi) else "")
        pezzi_fin.append((t, t + d))
        t += d
        n += 1
    filtri.append("".join(f"[s{k}]" for k in range(n)) + f"concat=n={n}:v=0:a=1[out]")
    subprocess.run([ffmpeg(), "-v", "error", "-y", *ins, "-filter_complex", ";".join(filtri), "-map", "[out]",
                    "-ar", "44100", out], check=True, capture_output=True)
    return out, pezzi_fin, parole_fin, testi_fin, durata_audio(out)


def mixa_suoni(lavoro: dict, info: dict) -> None:
    """Gabriele 03/12: musica di sottofondo (bassa, si abbassa ancora da sola quando parla la voce) ed effetti sonori
    messi sul momento giusto (una parola della voce o l'inizio di una scena). Si rifà solo l'audio: il video resta."""
    musica = lavoro.get("musica")
    effetti = [e for e in (lavoro.get("effetti") or []) if e.get("path")]
    suoni_clip = [x for x in (lavoro.get("_audio_clip") or []) if ha_audio(x["path"])]
    if not musica and not effetti and not suoni_clip:
        return
    video = lavoro["uscita"]
    durata = float(info.get("durata") or 0) or durata_audio(video)
    inizi = info.get("_inizi_parole") or [float(w["start"]) for w in (lavoro.get("parole") or [])]
    scene = info.get("scene") or []
    con_voce = ha_audio(video)
    ins, filtri, mix = ["-i", video], [], []
    if con_voce:
        filtri.append("[0:a]asplit=2[voce][chiave]")
        mix.append("[voce]")
    k = 1
    if musica:
        # 03/12 "la musica non si sente": 15% sulla barra = musica udibile ma sotto la voce (prima era quasi muta)
        vol = max(0.0, min(1.0, float(lavoro.get("volume_musica", 15)) / 100 * 2.4))
        ins += ["-stream_loop", "-1", "-i", musica]
        fade = max(0.0, durata - 1.5)
        ms_da = 0                        # la musica può partire da una scena scelta nel pannello Modifica
        mds = lavoro.get("musica_da_scena")
        if isinstance(mds, int) and 0 < mds < len(scene):
            ms_da = int(float(scene[mds]["da"]) * 1000)
        filtri.append(f"[{k}:a]aformat=channel_layouts=stereo,atrim=0:{max(0.5, durata - ms_da / 1000):.2f},"
                      f"volume={vol:.3f},afade=t=in:d=0.6,adelay={ms_da}|{ms_da},"
                      f"afade=t=out:st={fade:.2f}:d=1.5[mus]")
        # Gabriele 03/12: quanto scende la musica quando parla la voce lo sceglie lui (0 = non scende, 100 = molto)
        giu = max(0, min(100, int(lavoro.get("abbassa_musica", 30) if lavoro.get("abbassa_musica") is not None else 30)))
        if con_voce and giu > 0:
            ratio = round(1 + (giu / 100) ** 1.5 * 19, 2)          # 30 -> ~4, 50 -> ~7.7, 100 -> 20
            # 03/12: la musica scende solo per la voce narrante, non per i suoni delle clip con il loro audio
            sv = []
            if sv:
                quando = "+".join(f"between(t,{a},{b})" for a, b in sv)
                filtri.append(f"[chiave]volume=0:enable='{quando}'[chiave2]")
                chiave = "[chiave2]"
            else:
                chiave = "[chiave]"
            filtri.append(f"[mus]{chiave}sidechaincompress=threshold=0.03:ratio={ratio}:attack=40:release=600[musd]")
            mix.append("[musd]")
        elif con_voce:
            filtri.append("[chiave]anullsink")
            mix.append("[mus]")
        else:
            mix.append("[mus]")
        k += 1
    elif con_voce:
        filtri.append("[chiave]anullsink")
    for x in suoni_clip:        # suono proprio delle clip segnate 🔊, sotto la voce per la durata della scena
        g = max(0.0, min(2.0, float((lavoro.get("volume_clip") or {}).get(str(x["indice"]), 100)) / 100))
        d = max(0.2, x["a"] - x["da"])
        ms = int(x["da"] * 1000)
        ins += ["-i", x["path"]]
        filtri.append(f"[{k}:a]atrim={x['src']:.3f}:{x['src'] + d:.3f},asetpts=PTS-STARTPTS,"
                      f"aformat=channel_layouts=stereo,volume={g:.2f},afade=t=out:st={max(0.0, d - 0.2):.3f}:d=0.2,"
                      f"adelay={ms}|{ms}[cl{k}]")
        mix.append(f"[cl{k}]")
        k += 1
    messi = []
    for e in effetti[:16]:
        t = None
        if isinstance(e.get("parola"), int) and 0 <= e["parola"] < len(inizi):
            t = inizi[e["parola"]]
        elif isinstance(e.get("scena"), int) and 0 <= e["scena"] < len(scene):
            t = float(scene[e["scena"]]["da"]) + max(0.0, float(e.get("offset") or 0))   # punto preciso nella scena
        if t is None:
            continue
        # effetto della clip: suona una volta da inizio scena e si spegne quando la scena finisce (niente "dong" in loop)
        # 03/12: "il fuoco continuava oltre la clip": ogni effetto si spegne quando finisce la scena in cui parte
        fino = None
        fs = e.get("fino_scena")
        if isinstance(fs, int) and 0 <= fs < len(scene):
            sc = scene[fs]
            fino = float(sc.get("a") or (float(sc["da"]) + float(sc.get("durata") or 0))) - t
        for sc in ([] if fino is not None else scene):
            fine_sc = float(sc.get("a") or (float(sc["da"]) + float(sc.get("durata") or 0)))
            if float(sc["da"]) - 0.01 <= t < fine_sc:
                fino = fine_sc - t
                break
        t = max(0.0, t + float(e.get("anticipo", 0.0)))
        if t >= durata - 0.2:
            continue
        ins += (["-stream_loop", "-1"] if e.get("continuo") and fino else []) + ["-i", e["path"]]
        ms = int(t * 1000)
        taglio = f"atrim=0:{fino:.2f},afade=t=out:st={max(0.0, fino - 0.3):.2f}:d=0.3," if fino and fino > 0.3 else ""
        filtri.append(f"[{k}:a]aformat=channel_layouts=stereo,{taglio}volume={float(e.get('volume', 0.8)):.2f},"
                      f"adelay={ms}|{ms}[fx{k}]")
        mix.append(f"[fx{k}]")
        messi.append({"effetto": Path(e["path"]).name, "da": round(t, 2)})
        k += 1
    if not mix:
        return
    filtri.append("".join(mix) + f"amix=inputs={len(mix)}:normalize=0:duration=longest,"
                  f"atrim=0:{durata:.2f},alimiter=limit=0.95[aout]")
    tmp = video + ".suoni.mp4"
    subprocess.run([ffmpeg(), "-v", "error", "-y", *ins, "-filter_complex", ";".join(filtri), "-map", "0:v",
                    "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", tmp],
                   check=True, capture_output=True)
    os.replace(tmp, video)
    info["effetti"] = messi
    if musica:
        info["musica"] = True


def ha_audio(path: str) -> bool:
    r = subprocess.run([ffmpeg(), "-hide_banner", "-i", path], capture_output=True, text=True)
    return "Audio:" in (r.stderr or "")


def video_finito(lavoro: dict) -> dict:
    """Gabriele 03/12: un video già montato (una sola clip, senza vocale a parte) a cui va solo aggiunta la musica
    o qualche effetto. Il video resta identico, con il suo audio: niente tagli, niente zoom; i sottotitoli solo se
    chiesti."""
    src = lavoro["clip"][0]
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-i", src, "-map", "0:v:0", "-map", "0:a?", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", lavoro["uscita"]],
                   check=True, capture_output=True)
    cap = cv2.VideoCapture(lavoro["uscita"])
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    dur = (cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0) / fps
    W, H = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    parole = lavoro.get("parole") or []
    if parole and lavoro.get("sottotitoli"):
        # Gabriele 03/12: "sistema solo i sottotitoli": il video resta identico, si aggiungono i sottotitoli
        # in italiano corretto (accenti, apostrofi) sopra le immagini, con il suo audio
        subs = blocchi_sottotitoli(parole)
        accento = tuple(int(lavoro.get("accento", "#D9B46A").lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
        tmp = lavoro["uscita"] + ".sub.mp4"
        cmd = [ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", f"{fps:.3f}",
               "-i", "-", "-i", lavoro["uscita"], "-map", "0:v", "-map", "1:a?", "-c:a", "copy",
               "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", tmp]
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        cap = cv2.VideoCapture(lavoro["uscita"])
        try:
            j = 0
            while True:
                ok, f = cap.read()
                if not ok:
                    break
                t = j / fps
                s_ = next((x for x in subs if x["start"] <= t < x["end"]), None)
                if s_:
                    f = disegna_sottotitolo(f, s_["parole"], accento, W, H)
                p.stdin.write(f.tobytes())
                j += 1
        finally:
            cap.release()
            p.stdin.close()
            p.wait()
        os.replace(tmp, lavoro["uscita"])
    return {"durata": round(dur, 1), "voce": round(dur, 1), "velocita": 1.0, "avvisi": [],
            "scene": [{"da": 0.0, "a": round(dur, 2), "clip": Path(src).name}]}


def _componi(path: str, W: int, H: int) -> np.ndarray:
    """Immagine intera (mai tagliata) al centro, sopra la stessa immagine sfocata che riempie lo schermo."""
    im = Image.open(path)
    try:
        from PIL import ImageOps
        im = ImageOps.exif_transpose(im)
    except Exception:
        pass
    im = im.convert("RGB")
    k = max(W / im.width, H / im.height)
    bg = im.resize((int(im.width * k) + 1, int(im.height * k) + 1), Image.LANCZOS)
    bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    bg = bg.filter(ImageFilter.GaussianBlur(40)).point(lambda v: int(v * 0.8))
    k = min(W / im.width, H / im.height)
    fg = im.resize((max(1, int(im.width * k)), max(1, int(im.height * k))), Image.LANCZOS)
    bg.paste(fg, ((W - fg.width) // 2, (H - fg.height) // 2))
    return cv2.cvtColor(np.asarray(bg), cv2.COLOR_RGB2BGR)


def monta_mix(lavoro: dict) -> dict:
    """Gabriele 03/12: "un voice over e dietro tante immagini (anche 50) che si intervallano a tempo".
    Ogni immagine una volta, in ordine; gli stacchi cadono sull'inizio di una parola, distribuiti su tutta la voce."""
    W, H = (1080, 1350) if lavoro.get("formato") == "4:5" else (1080, 1920)
    imgs = lavoro["clip"]
    audio = lavoro.get("audio")
    parole = lavoro.get("parole") or []
    if audio:
        totale = durata_audio(audio)
    else:
        totale = len(imgs) * float(lavoro.get("secondi_immagine") or 2.0)
    n = max(1, len(imgs))
    inizi = sorted({round(float(w["start"]), 3) for w in parole if 0.25 < float(w["start"]) < totale - 0.25})
    punti, usati = [0.0], set()
    for k in range(1, n):
        ideale = totale * k / n
        cand = [t for t in inizi if t not in usati and t > punti[-1] + 0.3]
        t = min(cand, key=lambda x: abs(x - ideale)) if cand and min(abs(x - ideale) for x in cand) < totale / n * 0.6 \
            else max(ideale, punti[-1] + 0.3)
        usati.add(t)
        punti.append(min(t, totale - 0.3))
    punti.append(totale)
    accento = tuple(int(lavoro.get("accento", "#D9B46A").lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    subs = blocchi_sottotitoli(parole) if lavoro.get("sottotitoli", True) else []
    testi = lavoro.get("testi_clip") or []
    cmd = [ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-"]
    if audio:
        cmd += ["-i", audio, "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "160k", "-shortest"]
    cmd += ["-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "22", "-maxrate", "1500k",
            "-bufsize", "3000k", "-pix_fmt", "yuv420p", "-movflags", "+faststart", lavoro["uscita"]]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    scene, scritti = [], 0
    try:
        for k, path in enumerate(imgs):
            a, b = punti[k], punti[k + 1]
            base = _componi(path, W, H)
            testo = testi[k] if k < len(testi) else ""
            if testo:
                base = disegna_testo(base, testo, W, H)
            quanti = int(round(b * FPS)) - scritti
            ultimo, img = None, base
            for j in range(quanti):
                t = a + j / FPS
                s_ = next((x for x in subs if x["start"] <= t < x["end"]), None)
                chiave = id(s_) if s_ else None
                if chiave != ultimo:
                    img = disegna_sottotitolo(base.copy(), s_["parole"], accento, W, H) if s_ else base
                    ultimo = chiave
                p.stdin.write(img.tobytes())
            scritti += quanti
            scene.append({"da": round(a, 2), "a": round(b, 2), "clip": Path(path).name, "testo": testo})
    finally:
        p.stdin.close()
        p.wait()
    return {"durata": round(totale, 1), "voce": round(totale, 1), "velocita": 1.0, "scene": scene, "avvisi": [],
            "_inizi_parole": [round(float(w["start"]), 2) for w in parole]}


def monta(lavoro: dict) -> dict:
    if lavoro.get("modo") == "mix":
        return monta_mix(lavoro)
    if lavoro.get("modo") == "parlate":
        return monta_parlate(lavoro)
    if len(lavoro["clip"]) == 1 and not lavoro.get("audio"):
        return video_finito(lavoro)
    W, H = (1080, 1350) if lavoro.get("formato") == "4:5" else (1080, 1920)
    clips = [Clip(p) for p in lavoro["clip"]]
    clips = [c for c in clips if c.n > 5]
    if not clips:
        raise ValueError("nessuna clip leggibile")
    audio = lavoro.get("audio")
    avvisi = []
    if audio and len(clips) >= 2 and lavoro.get("a_tempo", True):
        return monta_a_tempo(lavoro, clips, W, H)
    if audio:
        totale = durata_audio(audio)
        shots = tagli(audio, totale)
    else:
        shots, a = [], 0.0
        sec = float(lavoro.get("secondi_immagine") or 2.5)
        for c in clips:                              # senza voce: un pezzo da 2,5 s per clip (o i secondi scelti)
            d = min(sec, max(1.0, c.resto))
            shots.append((a, a + d))
            a += d
        totale = a
    girato = sum(c.resto for c in clips)
    vel = 1.0 if girato >= totale else max(VEL_MIN, girato / totale)
    accento = tuple(int(lavoro.get("accento", "#D9B46A").lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    subs = blocchi_sottotitoli(lavoro.get("parole") or []) if lavoro.get("sottotitoli", True) else []

    uscita = lavoro["uscita"]
    cmd = [ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-"]
    if audio:
        cmd += ["-i", audio, "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "160k", "-shortest"]
    # sotto i 20 MB (limite di Telegram per riprenderlo dal sito) anche per 1,5 minuti
    cmd += ["-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "22", "-maxrate", "1500k", "-bufsize", "3000k",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", uscita]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    prec, fine_video, scene = None, 0.0, []
    try:
        coda, n = list(shots), -1
        while coda:
            a, b = coda.pop(0)
            n += 1
            dur = b - a
            bisogno = dur * vel
            liberi = [c for c in clips if c is not prec and c.resto >= bisogno - 0.03]
            if not liberi:
                # nessuna clip ha tutto il pezzo: si usa quella con più girato e il resto della frase va alla prossima
                parziali = [c for c in clips if c is not prec and c.resto / vel >= 0.9]
                if not parziali:
                    avvisi.append(f"Il girato è finito a {a:.0f} s su {totale:.0f} s: servono più clip per coprire "
                                  "tutta la voce (non ripeto pezzi).")
                    break
                c = max(parziali, key=lambda x: x.resto)
                dur = c.resto / vel - 0.02
                if b - (a + dur) >= 0.9 or not coda:
                    coda.insert(0, (a + dur, b))
                else:                                  # avanzo troppo corto: si unisce alla frase dopo, niente flash
                    coda[0] = (a + dur, coda[0][1])
                b = a + dur
                bisogno = dur * vel
            else:
                nuove = [x for x in liberi if not x.usata]
                c = nuove[0] if nuove else max(liberi, key=lambda x: x.resto)   # in ordine: 01, 02, 03…
            riuso = c.usata
            c.usata = True
            prec = c
            i0 = c.prendi(bisogno)
            quanti = int(round(dur * FPS))
            fr = c.fotogrammi(i0, quanti, vel)
            if not fr:
                continue
            # Gabriele 01/12: lo zoom solo se serve, cioè quando si riprende una clip già usata (altrimenti sembra
            # la stessa inquadratura); con clip nuove l'inquadratura resta quella della clip
            zoom = 1.4 if riuso else 1.0
            cx, cy = fuoco(fr[0]) if zoom > 1 else (fr[0].shape[1] / 2, fr[0].shape[0] * 0.33)
            testo_sc = _testo_di(lavoro, c)
            scene.append({"da": round(a, 2), "a": round(b, 2), "clip": Path(c.path).name, "da_sec": round(i0 / c.fps, 2),
                          "zoom": zoom, "testo": testo_sc})
            for j in range(quanti):
                t = a + j / FPS
                f = fr[min(len(fr) - 1, int(j / FPS * c.fps * vel))]
                img = inquadra(f, W, H, zoom, j / FPS, cx, cy)
                if testo_sc:
                    img = disegna_testo(img, testo_sc, W, H)
                s = next((s for s in subs if s["start"] <= t < s["end"]), None)
                if s:
                    img = disegna_sottotitolo(img, s["parole"], accento, W, H)
                p.stdin.write(img.tobytes())
            fine_video = b
    finally:
        p.stdin.close()
        p.wait()
    if vel < 1:
        avvisi.append(f"Clip rallentate a {vel:.2f} per coprire la voce.")
    return {"durata": round(fine_video, 1), "voce": round(totale, 1), "velocita": round(vel, 2),
            "scene": scene, "avvisi": avvisi}


if __name__ == "__main__":
    try:
        os.nice(15)                                   # il bot ha sempre la precedenza
    except Exception:
        pass
    lavoro = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    info = monta(lavoro)
    try:
        mixa_suoni(lavoro, info)
    except subprocess.CalledProcessError as e:
        info.setdefault("avvisi", []).append("Musica/effetti non aggiunti: " + (e.stderr or b"").decode(errors="ignore")[-200:])
    info.pop("_inizi_parole", None)
    print(json.dumps(info, ensure_ascii=False))
