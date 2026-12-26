"""Post-frase con il personaggio (post 348, 26/12: "lo scheletro non si vede è troppo in basso").
Scena finta: cielo scuro in alto, testa del personaggio al 40% (bianca), corpo sotto (verde fino in fondo)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATA_DIR"] = sys.argv[1]
import numpy as np
from PIL import Image, ImageDraw
from bot import frasi, storie, writer
writer._tool_call = lambda *a, **k: {}      # niente Claude: si usa la frase così com'è

sc = Image.new("RGB", (1088, 1360), (60, 40, 50))          # cielo non abbastanza scuro: la scena va sotto il cartiglio
d = ImageDraw.Draw(sc)
d.rectangle((420, 544, 660, 700), fill=(255, 255, 255))     # testa (cappello compreso) dal 40%
d.rectangle((380, 700, 700, 1360), fill=(0, 200, 0))       # corpo fino in fondo
testo = "Le ragazze si accendono con gli uomini\nche hanno il coraggio di dirle\ncose rischiose, anche [[offensive.]]"
img = frasi.impagina_cartiglio(sc, testo, testa=0.40)
a = np.asarray(img).astype(int)
bianco = np.where((a[:, 540, 0] > 230) & (a[:, 540, 1] > 230) & (a[:, 540, 2] > 230))[0]
verde = np.where((a[:, 540, 1] > 150) & (a[:, 540, 0] < 80))[0]
assert len(bianco) > 100, "la testa non si vede"
alto_cartiglio = frasi._misura_cartiglio(frasi.prepara_citazione(testo)[0], 1080, 64) + int(1440 * 0.06)
assert bianco.min() > 600, f"testa coperta dal cartiglio ({bianco.min()})"
assert bianco.min() < 1440 * 0.62, f"personaggio troppo in basso (testa a {bianco.min()})"
assert len(verde) > 300, f"si vede troppo poco del corpo ({len(verde)} px)"
# niente parola da sola su una riga: gli a capo della frase originale diventano spazi se una riga non ci sta
dr = ImageDraw.Draw(Image.new("RGB", (10, 10)))
f = storie._font(storie.FONT_BOLD, 64)
t2 = frasi._unisci_righe(dr, "Le ragazze si accendono con gli uomini\nche hanno il coraggio di dirle\ncose rischiose.", f, int(1080 * 0.78))
righe = storie._righe(dr, t2, f, int(1080 * 0.78))
assert all(sum(len(p) for p in r) > 1 for r in righe), t2
t3 = frasi._unisci_righe(dr, "Le ragazze si accendono con gli uomini\nche hanno il coraggio di dirle\ncose rischiose, anche **offensive.**", f, int(1080 * 0.78))
assert all(sum(len(p) for p in r) > 1 for r in storie._righe(dr, t3, f, int(1080 * 0.78))), t3
# gli a capo voluti (dopo il punto, righe vuote) restano se tutto ci sta
assert frasi._unisci_righe(dr, "Breve.\nAnche questa.", f, int(1080 * 0.78)) == "Breve.\nAnche questa."
img.convert("RGB").resize((540, 720)).save(os.path.join(sys.argv[1], "frase.jpg"))
print("frase con personaggio ok: testa a", bianco.min(), "corpo visibile", len(verde), "px")
