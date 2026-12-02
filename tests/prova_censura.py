"""Censura: sempre UN solo asterisco sulla penultima lettera, anche quando il modello ha già censurato a modo suo
(segnalazione post 218: "metti solo un *", era uscito stron*a*e)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bot import writer

CASI = {
    "un mucchio di stron*a*e.": "un mucchio di stronza*e.",
    "stronzate": "stronza*e",
    "STRON*A*E": "STRONZA*E",
    "le stesse ca**o di scelte": "le stesse caz*o di scelte",
    "Ca**o": "Caz*o",
    "caz*o": "caz*o",
    "stron*ate": "stronza*e",
    "s*sso per dovere": "ses*o per dovere",
    "bul**hit": "bul*hit",
}
for prima, attesa in CASI.items():
    uscita = writer.clean_text(prima)
    assert uscita == attesa, (prima, uscita, attesa)
    assert uscita.count("*") <= 1, uscita
# il **grassetto** delle storie non si tocca
assert writer.censor("**forte** e stron*ate") == "**forte** e stronza*e", writer.censor("**forte** e stron*ate")
print("censura: ok,", len(CASI), "casi con un solo asterisco")
