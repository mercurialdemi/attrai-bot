"""Gabriele 23/12: "me li devi impaginare bene, non devi mai fare errori". Impagina tanti testi a molte
larghezze con tutte le funzioni di a capo del bot e controlla che non ci siano parole sole, articoli o
preposizioni in fondo alla riga, righe più larghe dello spazio."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image, ImageDraw
from bot import textslide as ts, images, cta_illustrata as ci

TESTI = [
    # post del corteggiamento (23/12): voce lunga dell'elenco, a capo dopo il punto e rientrata
    "Devi:\n\n• Scriverle sempre tu per primo. Superare i suoi \"test\".\n• Aspettare 12 ore una risposta.\nAccettare il suo passato.\n• Chiudere un occhio sui campanelli d'allarme. Pagarle il taxi.",
    "Le donne sono abituate a essere\nquelle che scelgono e rifiutano.\nUn rifiuto strategico e con i piedi per terra "
    "ribalta del tutto i ruoli, facendo scattare in lei il\ndesiderio naturale di capirti meglio e conquistare proprio "
    "l'uomo che non si è piegato e non è caduto sotto il suo fascino.",
    "Se vuoi davvero capire perché all'inizio ti desidera e poi perde interesse senza che tu faccia errori evidenti, "
    "devi smettere di guardare ciò che dice e iniziare a leggere ciò che succede sotto.",
    "Il suo interesse non sparisce per caso. Si spegne in un momento preciso, per qualcosa che fai tu, quasi sempre "
    "senza accorgertene.",
    "Una donna non ti lascia per una cosa sola: ti lascia per tutte le volte in cui hai scelto la sua approvazione "
    "invece della tua direzione.",
    "Quando smetti di cercarla, è lei a tornare a cercarti. Ma solo se nel frattempo hai fatto le cose giuste.",
]
d = ImageDraw.Draw(Image.new("RGB", (1080, 1350)))
errori = []
for size in (38, 46, 54, 62):
    font = ts._font("regular", size)
    wo = lambda ws: d.textlength(" ".join(w if isinstance(w, str) else w[0] for w in ws), font=font)
    for max_w in (520, 640, 760, 880, 930):
        if max_w < size * 12:            # colonna da 2-3 parole: il bot rimpicciolisce prima il carattere
            continue
        for t in TESTI:
            casi = {
                "layout": [" ".join(w for w, _ in r) for r in ts._layout(d, ts._tokens(t), font, max_w) if r],
                "wrap": [r.lstrip(ts.RIENTRO) for r in ts._wrap(d, t, font, max_w) if r],
                "wrap_morbido": [r.lstrip(ts.RIENTRO) for r in ts._wrap(d, t, font, max_w, soft=True) if r],
                "immagini": [r for r in images._wrap(d, t.replace("\n", " "), font, max_w) if r],
                "cta": [r for r in ci._wrap(d, t.replace("\n", " "), font, max_w) if r],
            }
            for nome, righe in casi.items():
                for p in ts.problemi_a_capo(righe, max_w, lambda ws: d.textlength(" ".join(ws), font=font)):
                    errori.append(f"{nome} {size}px largo {max_w}: {p}")
for e in errori[:40]:
    print(e)
print(f"{len(errori)} problemi")
assert not errori
print("a capo ok")
