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

    def fotogrammi(self, i0: int, quanti: int, vel: float) -> list[np.ndarray]:
        cap = cv2.VideoCapture(self.path)
        cap.set(cv2.CAP_PROP_POS_FRAMES, i0)
        serve = int(np.ceil(quanti / FPS * self.fps * vel)) + 2
        fr = []
        for _ in range(serve):
            ok, f = cap.read()
            if not ok:
                break
            fr.append(f)
        cap.release()
        return fr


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

def blocchi_sottotitoli(parole: list[dict], max_parole: int = 7, max_dur: float = 2.2) -> list[dict]:
    """Sottotitoli a frase (stile Semidio, Gabriele 01/12): una frase breve alla volta, si va a capo sulla
    punteggiatura o dopo circa 7 parole."""
    out, cur = [], []
    for p in parole:
        w = (p.get("word") or "").strip()
        if not w:
            continue
        if cur and (len(cur) >= max_parole or p["end"] - cur[0]["start"] > max_dur or cur[-1]["word"][-1:] in ".?!,;:"):
            out.append({"start": cur[0]["start"], "end": cur[-1]["end"], "parole": [c["word"] for c in cur]})
            cur = []
        cur.append({"word": w, "start": float(p["start"]), "end": float(p["end"])})
    if cur:
        out.append({"start": cur[0]["start"], "end": cur[-1]["end"], "parole": [c["word"] for c in cur]})
    for i in range(len(out) - 1):                     # niente buchi brevi tra un sottotitolo e l'altro
        if out[i + 1]["start"] - out[i]["end"] < 0.5:
            out[i]["end"] = out[i + 1]["start"]
    return out


FONT_SUB = ROOT / "assets" / "montserrat_semibold.ttf"


def disegna_sottotitolo(img: np.ndarray, parole: list[str], accento: tuple, W: int, H: int) -> np.ndarray:
    """Stile Semidio: piccolo, bianco, minuscolo normale, ombra morbida, centrato a metà schermo, max 2 righe."""
    testo = " ".join(parole).strip()
    testo = re.sub(r"\s+([,.!?;:])", r"\1", testo)
    testo = testo.rstrip(".,;:")                     # il punto finale non si scrive, come nei loro video
    if not testo:
        return img
    size = int(W * 0.046)
    font = ImageFont.truetype(str(FONT_SUB if FONT_SUB.exists() else FONT), size)
    tmp = ImageDraw.Draw(Image.new("L", (1, 1)))
    righe, cur = [], ""
    for w in testo.split():
        prova = (cur + " " + w).strip()
        if cur and tmp.textlength(prova, font=font) > W * 0.72:
            righe.append(cur)
            cur = w
        else:
            cur = prova
    righe.append(cur)
    lh = int(size * 1.22)
    y0 = int(H * 0.47) - (len(righe) * lh) // 2
    ombra = Image.new("L", (W, H), 0)
    do = ImageDraw.Draw(ombra)
    for i, r in enumerate(righe):
        x = (W - tmp.textlength(r, font=font)) / 2
        do.text((x, y0 + i * lh + 2), r, font=font, fill=230, stroke_width=3, stroke_fill=230)
    ombra = ombra.filter(ImageFilter.GaussianBlur(size * 0.18))
    pil = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    pil.paste((0, 0, 0), (0, 0), ombra.point(lambda v: int(v * 0.85)))
    d = ImageDraw.Draw(pil)
    for i, r in enumerate(righe):
        x = (W - d.textlength(r, font=font)) / 2
        d.text((x, y0 + i * lh), r, font=font, fill=(255, 255, 255))
    return cv2.cvtColor(np.asarray(pil), cv2.COLOR_RGB2BGR)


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
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-maxrate", "1500k", "-bufsize", "3000k",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", lavoro["uscita"]]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    scritti, t_fine, scene = 0, 0.0, []
    try:
        for k, path in enumerate(lavoro["clip"]):
            cap = cv2.VideoCapture(path)
            fps = cap.get(cv2.CAP_PROP_FPS) or 25
            fr = []
            while True:
                ok, f = cap.read()
                if not ok:
                    break
                fr.append(f)
            cap.release()
            if not fr:
                continue
            dur = len(fr) / fps
            t0, t_fine = t_fine, t_fine + dur
            quanti = int(round(t_fine * FPS)) - scritti          # niente deriva tra voce e video
            largo_prima = k % 2 == 0
            cambio = quanti // 2 if dur >= 4.5 else quanti + 1   # zoom solo se serve: battute molto lunghe
            cx, cy = fuoco(fr[0])
            scene.append({"da": round(t0, 2), "clip": Path(path).name, "durata": round(dur, 2)})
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


def monta(lavoro: dict) -> dict:
    if lavoro.get("modo") == "parlate":
        return monta_parlate(lavoro)
    W, H = (1080, 1350) if lavoro.get("formato") == "4:5" else (1080, 1920)
    clips = [Clip(p) for p in lavoro["clip"]]
    clips = [c for c in clips if c.n > 5]
    if not clips:
        raise ValueError("nessuna clip leggibile")
    audio = lavoro.get("audio")
    avvisi = []
    if audio:
        totale = durata_audio(audio)
        shots = tagli(audio, totale)
    else:
        shots, a = [], 0.0
        for c in clips:                              # senza voce: un pezzo da 2,5 s per clip
            d = min(2.5, max(1.0, c.resto))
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
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-maxrate", "1500k", "-bufsize", "3000k",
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
            scene.append({"da": round(a, 2), "clip": Path(c.path).name, "da_sec": round(i0 / c.fps, 2), "zoom": zoom})
            for j in range(quanti):
                t = a + j / FPS
                f = fr[min(len(fr) - 1, int(j / FPS * c.fps * vel))]
                img = inquadra(f, W, H, zoom, j / FPS, cx, cy)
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
    print(json.dumps(monta(lavoro), ensure_ascii=False))
