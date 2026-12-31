"""Banco di prova con slide VERE dei post: prima di ogni modifica si rifanno tutte e si confrontano con la volta
precedente. Nessuna chiamata a servizi esterni (Claude e Gemini sono spenti: blocchi fissi qui sotto).

Uso:  python3 tests/banco.py CARTELLA_USCITA
Crea un foglio di confronto (originale | risultato) e segnala le slide non riuscite o cambiate rispetto
al riferimento salvato in tests/banco/riferimento/ (crearlo con --salva)."""
from __future__ import annotations

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import yaml
from PIL import Image

from bot import config, images, writer

config.SLIDE_CHECK = False
images._gemini_edit = lambda *a, **k: None          # niente Gemini: deve funzionare tutto col codice
_check_vero = writer.check_slide
B = Path(__file__).parent / "banco"
NONE = {"x": 0, "y": 0, "w": 0, "h": 0}

T, F, S = "titolo", "fumetto", "normale"
CASI = {
    "nero_lista.jpg": ("tinta_unita", "THAT'S WHY MORE MEN\nARE CHOOSING:\nTHE GYM.\nTHEIR BUSINESS.\nTHEIR MISSION.\nTHEIR PEACE.", [
        dict(testo="PER QUESTO SEMPRE PIÙ UOMINI\nSCELGONO:", x=100, y=260, w=700, h=110, colore="#E5605A", allineamento="left", maiuscolo=True, carattere=T),
        dict(testo="LA PALESTRA.\nIL LORO BUSINESS.\nLA LORO MISSIONE.\nLA LORO PACE.", x=100, y=370, w=480, h=250, colore="#FFFFFF", allineamento="left", maiuscolo=True, carattere=T)]),
    "nero_titolo.jpg": ("tinta_unita", "THE MODERN BOYFRIEND EXPERIENCE:\nMAXIMUM INVESTMENT.\nUNLIMITED RESPONSIBILITY.\nZERO AUTHORITY.\nREPLACEABLE AT ANY MOMENT.", [
        dict(testo="L'ESPERIENZA DEL FIDANZATO MODERNO:", x=70, y=350, w=830, h=45, colore="#E5605A", allineamento="left", maiuscolo=True, carattere=T),
        dict(testo="INVESTIMENTO MASSIMO.\nRESPONSABILITÀ ILLIMITATA.\nZERO AUTORITÀ.\nSOSTITUIBILE IN QUALSIASI MOMENTO.", x=70, y=400, w=700, h=230, colore="#FFFFFF", allineamento="left", maiuscolo=True, carattere=T)]),
    "nero_elenco.jpg": ("tinta_unita", "YOU STAY LOYAL.\nSHE KEEPS:\n3 EXES.\n7 ORBITERS.\n2 SITUATIONSHIPS.\nA GUY BEST FRIEND.", [
        dict(testo="TU RESTI FEDELE.", x=110, y=225, w=500, h=70, colore="#E5605A", allineamento="left", maiuscolo=True, carattere=T),
        dict(testo="LEI SI TIENE:\n3 EX.\n7 SPASIMANTI.\n2 STORIE A METÀ.\nUN MIGLIORE AMICO.", x=110, y=300, w=620, h=470, colore="#FFFFFF", allineamento="left", maiuscolo=True, carattere=T)]),
    "foto_badge.jpg": ("foto", "A MAN WILL ONLY BE\nFRIENDS WITH A\nWOMAN IF HE LIKES HER.", [
        dict(testo="UN UOMO RESTA AMICO\n[[DI UNA DONNA]]\n[[SOLO SE]] LEI GLI PIACE.", x=40, y=715, w=920, h=235, colore="#FFFFFF", colore_evidenziato="#E5605A", allineamento="center", maiuscolo=True, carattere=T)]),
    "cov2_o.jpg": ("foto", "BEING THE BOYFRIEND\nIN 2026 IS A\nHUMILIATION RITUAL.\nyou stay loyal while she keeps...", [
        dict(testo="FARE [[IL FIDANZATO\nNEL 2026]] È\nUN'UMILIAZIONE.", x=55, y=600, w=890, h=330, colore="#FFFFFF", colore_evidenziato="#E5605A", allineamento="center", maiuscolo=True, carattere=T),
        dict(testo="tu resti fedele, lei intanto si tiene...", x=250, y=905, w=500, h=40, colore="#FFFFFF", allineamento="center", maiuscolo=False, carattere=S, peso="regular")]),
    "cov_o.jpg": ("foto", "MOST PLAYBOYS END UP\nHAPPILY MARRIED.", [
        dict(testo="A SPOSARSI FELICI SONO\nQUASI SEMPRE I PLAYBOY.", x=30, y=665, w=820, h=205, colore="#FFFFFF", allineamento="left", maiuscolo=True, carattere=S, peso="bold")]),
    "wed_o.jpg": ("foto", "NEVER MARRY ANY\nWOMAN UNTIL SHE\nPASSES THESE 5\nGOLDEN TESTS:", [
        dict(testo="[[NON SPOSARE MAI]] UNA DONNA\nPRIMA CHE SUPERI [[QUESTE 5\nPROVE DECISIVE:]]", x=70, y=500, w=870, h=330, colore="#111111", colore_evidenziato="#C0302B", allineamento="center", maiuscolo=True, carattere=S, peso="bold")]),
    "com_o.jpg": ("disegno", "THAT'S IT?\nYOU'RE NOT GOING\nTO ASK WHAT HAPPENED?\nIF NOTHING HAPPENED,\nTHERE'S NOTHING TO ASK.", [
        dict(testo="TUTTO QUI?\nNON MI CHIEDI\nCOS'È SUCCESSO?", x=40, y=45, w=560, h=135, colore="#111111", allineamento="left", maiuscolo=True, carattere=F),
        dict(testo="SE NON È SUCCESSO NIENTE,\nNON C'È NIENTE DA CHIEDERE.", x=585, y=120, w=400, h=70, colore="#111111", allineamento="center", maiuscolo=True, carattere=F)]),
    "fumetto_porta.jpg": ("disegno", "x", [
        dict(testo="QUINDI\nCOSA STAI DICENDO?", x=95, y=70, w=330, h=90, colore="#111111", allineamento="center", maiuscolo=True, carattere=F),
        dict(testo="NON GAREGGIO CON UN UOMO DEL TUO PASSATO\nPER UN POSTO NELLA MIA RELAZIONE.", x=465, y=20, w=500, h=150, colore="#111111", allineamento="center", maiuscolo=True, carattere=F)]),
    "fumetto_cucina.jpg": ("disegno", "x", [
        dict(testo="STASERA HO VISTO\nIL MIO EX.", x=145, y=40, w=420, h=95, colore="#111111", allineamento="center", maiuscolo=True, carattere=F),
        dict(testo="OK.", x=770, y=60, w=150, h=55, colore="#111111", allineamento="center", maiuscolo=True, carattere=F)]),
    "fumetto_palestra.jpg": ("disegno", "YOU MOVED ON\nTHAT FAST?\nNO.\nI JUST STOPPED\nBEGGING TO STAY\nWHERE I WAS\nALREADY REPLACED.", [
        dict(testo="HAI GIÀ\nVOLTATO PAGINA?", x=333, y=31, w=333, h=102, colore="#111111", allineamento="center", maiuscolo=True, carattere=F),
        dict(testo="NO.", x=755, y=602, w=130, h=50, colore="#111111", allineamento="center", maiuscolo=True, carattere=F),
        dict(testo="HO SOLO SMESSO\nDI ELEMOSINARE\nUN POSTO DOVE\nMI AVEVI GIÀ\nSOSTITUITO.", x=667, y=719, w=318, h=180, colore="#111111", allineamento="center", maiuscolo=True, carattere=F)]),
    "lista_poppins.jpg": ("tinta_unita", "1. The contract carries real risk.\n\nA man can love deeply and still sign\nterms he never studied. Marriage can\nbe sacred while ignorance remains\nexpensive. Know the laws before\nmaking the promise.", [
        dict(testo="1. Quel contratto ha rischi veri.", x=60, y=195, w=380, h=25, colore="#DF5D60", allineamento="left", carattere=S, peso="bold"),
        dict(testo="Puoi amarla alla follia e firmare comunque clausole mai lette. Il matrimonio può essere sacro, ma l'ignoranza si paga cara. Studia le leggi prima di fare quella promessa.", x=60, y=240, w=420, h=90, colore="#DBDBDB", allineamento="left", carattere=S, peso="regular")]),
    "cover_parabola.jpg": ("foto", "MODERN WOMEN TIMELINE:\nFROM H*E TO WIFE.", [
        dict(testo="LA PARABOLA DELLA\nDONNA MODERNA:\nDA FACILE A MOGLIE.", x=41, y=777, w=908, h=98, colore="#FFFFFF", allineamento="left", maiuscolo=True, carattere=S, peso="bold")]),
    # post del 27/10 (stile tweet, avatar e nome di un'altra pagina in alto): segnalato "posizione non ben centrata"
    "tweet_02.jpg": ("tinta_unita", 'Not duty s*x.\n\nNot "fine, hurry up"\n\nNot once every three weeks after he practically files an application.\n\nHe wants to feel like.\n\nHIS WOMAN ACTUALLY WANTS HIM.', [
        dict(testo='Non s*sso per dovere.', x=134, y=320, w=254, h=36, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular"),
        dict(testo='Non "va bene, ma sbrigati".', x=134, y=422, w=400, h=40, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular"),
        dict(testo='Non una volta ogni tre settimane, dopo\nuna richiesta quasi in carta bollata.', x=134, y=523, w=714, h=90, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular"),
        dict(testo='Vuole sentire che', x=134, y=676, w=410, h=40, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular"),
        dict(testo='LA SUA DONNA LO DESIDERA\nDAVVERO.', x=134, y=781, w=665, h=82, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular")], "Manly Pinnacle @manly_pinnacle"),
    # post del 27/10 (stile tweet, avatar e nome di un'altra pagina in alto): segnalato "posizione non ben centrata"
    "tweet_03.jpg": ("tinta_unita", "Men can survive stress.\n\nLong hours.\nBills.\nPressure.\nA brutal week.\n\nBut coming home to a woman who looks at him like she still can't keep her hands off him?\n\nDifferent man.", [
        dict(testo='Un uomo regge lo stress.', x=134, y=270, w=459, h=36, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular"),
        dict(testo="Giornate infinite.\nBollette.\nPressione.\nUna settimana d'inferno.", x=134, y=371, w=300, h=188, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular"),
        dict(testo="Ma tornare a casa da una donna che\nlo guarda come se non vedesse l'ora\ndi mettergli le mani addosso?", x=134, y=629, w=698, h=133, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular"),
        dict(testo='È un altro uomo.', x=134, y=832, w=290, h=36, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular")], "Manly Pinnacle @manly_pinnacle"),
    # post del 27/10 (stile tweet, avatar e nome di un'altra pagina in alto): segnalato "posizione non ben centrata"
    "tweet_05.jpg": ("tinta_unita", "You'd be shocked how little most men actually ask for.\n\nPeace. Respect. Loyalty.\n\nAnd a woman who doesn't make him feel like wanting his own wife is an inconvenience.", [
        dict(testo='Non hai idea di quanto poco chieda\ndavvero la maggior parte degli uomini.', x=134, y=395, w=742, h=86, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular"),
        dict(testo='Pace. Rispetto. Lealtà.', x=134, y=547, w=380, h=38, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular"),
        dict(testo='E una moglie che non lo faccia\nsentire un disturbo solo\nperché la desidera.', x=134, y=652, w=730, h=137, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular")], "Manly Pinnacle @manly_pinnacle"),
    # post del 28/10 (post 45): Gabriele ha mandato le SCHERMATE del telefono (barra, intestazione, icone di
    # Instagram attorno al post). Segnalato: "quando c'è il punto devi andare a capo, guarda com'è disposto il testo"
    "schermata_fasi.jpg": ("tinta_unita", "23–25:\nTHE EXPERIMENTAL PHASE.\n“I'm finding myself.”\nNew d*ck. New heartbreak.\nNew healing era.\nSame f*cking decisions.", [
        dict(testo="23-25:", x=35, y=187, w=200, h=28, colore="#8C8C8C", allineamento="left", carattere=S),
        dict(testo="LA FASE DEGLI\nESPERIMENTI.", x=35, y=230, w=655, h=53, colore="#FFFFFF", allineamento="left", carattere=S),
        dict(testo="“Sto cercando me stessa.”\nNuovo letto. Nuovo cuore spezzato.\nNuova rinascita.", x=35, y=297, w=700, h=64, colore="#8C8C8C", allineamento="left", carattere=S),
        dict(testo="E sempre le stesse ca**o di scelte.", x=35, y=397, w=735, h=30, colore="#FFFFFF", allineamento="left", carattere=S)], "@thementalpower in basso"),
    "schermata_marito.jpg": ("tinta_unita", "29–31:\nTHE HUSBAND HUNT.\n“I know my worth.”\nSix feet. Six figures.\nEmotionally available.\nMust accept everything.", [
        dict(testo="29-31:", x=35, y=209, w=195, h=27, colore="#8C8C8C", allineamento="left", carattere=S),
        dict(testo="LA CACCIA AL MARITO.", x=35, y=250, w=690, h=27, colore="#FFFFFF", allineamento="left", carattere=S),
        dict(testo="“So quanto valgo.”\nAlto almeno 1,80. Ricco.\nEmotivamente disponibile.\nE deve accettare tutto.", x=35, y=293, w=727, h=113, colore="#8C8C8C", allineamento="left", carattere=S)], "@thementalpower in basso"),
    "schermata_titolo.jpg": ("tinta_unita", "FUNNY HOW PATRIARCHY BECOMES ATTRACTIVE WHEN THE BILLS SHOW UP.", [
        dict(testo="CURIOSO:\nIL PATRIARCATO\nDIVENTA\nATTRAENTE\nAPPENA ARRIVANO\nLE BOLLETTE.", x=35, y=223, w=765, h=211, colore="#FFFFFF", allineamento="left", carattere=S)], "@thementalpower in basso"),
    # post del 31/10 (post 50): Claude ha misurato l'altezza su 1250 invece che su 1000 (y+h oltre il bordo):
    # le prime due righe restavano in inglese
    "cover_amiche.jpg": ("foto", "MOST WOMEN LOSE A\nGOOD MAN\nBY LISTENING TO THEIR\nLONELY, BITTER, H*E\nFRIENDS.", [
        dict(testo="TANTE [[DONNE]] PERDONO\n[[UN BRAV'UOMO]]\nPER DARE RETTA ALLE AMICHE\nSOLE, ACIDE E [[FACILI.]]", x=80, y=760, w=865, h=455, colore="#FFFFFF", colore_evidenziato="#F5C518", allineamento="center", maiuscolo=True, carattere=S)]),
    # post 105 (11/11): stessa copertina, riquadro misurato stretto sulla prima riga: restavano le punte di
    # "MOST WOMEN LOSE A" sopra la fascia nera, poi OpenAI rifiutava la foto (slide non fatta)
    "cover_amiche_105.jpg": ("foto", "MOST WOMEN LOSE A GOOD MAN BY LISTENING TO THEIR LONELY, BITTER, H*E FRIENDS.", [
        dict(testo="TANTE DONNE PERDONO UN BRAV'UOMO\nPER DARE RETTA ALLE AMICHE SOLE,\nACIDE E FACILI.", x=104, y=674, w=845, h=250, colore="#FFFFFF", colore_evidenziato="#F05454", allineamento="center", carattere=T)]),
    # post del 6/11 (post 80, @dominatemanhood_): segnalato "completamente sbagliata" (titolo dorato, font diverso,
    # testo salito dove stavano avatar e nome dell'altra pagina)
    "tweet_cover_dominate.jpg": ("tinta_unita", "Before You Catch Feelings,\nAsk Her This First", [
        dict(testo="Prima di perdere la testa per lei,\nfalle queste domande", x=138, y=405, w=615, h=100, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular")], "in alto: avatar e nome Dominatemanhood_"),
    # post del 7/11 (post 85-86, @themasculinecreed): avatar + filetti + @handle al centro sopra il titolo;
    # restava l'ombra del marchio e OpenAI rifiutava la foto: slide non fatta
    "cover_simp_marchio.jpg": ("foto", "40 SIMP BEHAVIORS\nTHAT MAKE YOU LESS\nATTRACTIVE TO WOMEN", [
        dict(testo="[[40 COMPORTAMENTI DA ZERBINO]]\nCHE AGLI OCCHI DI UNA DONNA\nTI RENDONO MENO ATTRAENTE", x=67, y=688, w=867, h=278, colore="#FFFFFF", colore_evidenziato="#1EA7DD", allineamento="center", maiuscolo=True, carattere=T)],
        "al centro: avatar rotondo con due linee e @themasculinecreed sotto", {"x": 430, "y": 556, "w": 137, "h": 111}),
    # post dell'8/11 (post 87): testo scuro su carta con grana; segnalato "rimangono le sfumature dietro lo sfondo"
    "carta_porta.jpg": ("foto", 'Same number. Completely different road.\n\nFor him,\n\naccess usually required attraction, confidence, timing, and opportunity.\n\nFor her,\n\nthe gate was hers to open.\n\nSave for later', [
        dict(testo='Stesso numero. Strada tutta diversa.', x=101, y=293, w=796, h=32, colore="#1A1A1A", allineamento="left", carattere=S),
        dict(testo='Per lui,', x=101, y=383, w=160, h=30, colore="#1A1A1A", allineamento="left", carattere=S),
        dict(testo="di solito servivano attrazione, sicurezza,\ntempismo e l'occasione giusta.", x=101, y=464, w=753, h=75, colore="#1A1A1A", allineamento="left", carattere=S),
        dict(testo='Per lei,', x=101, y=593, w=160, h=32, colore="#1A1A1A", allineamento="left", carattere=S),
        dict(testo='la porta la apriva lei.', x=101, y=682, w=487, h=30, colore="#1A1A1A", allineamento="left", carattere=S),
        dict(testo='Salva per dopo', x=393, y=937, w=205, h=25, colore="#1A1A1A", allineamento="center", carattere=S),
    ]),
    "carta_chiavi.jpg": ("foto", 'Men usually have to create the opportunity.\n\nWomen more often decide which opportunity gets accepted.\n\nOne knocks. One opens.\n\nCounting doors without asking who had the keys misses the entire argument.\n\nSave for later', [
        dict(testo="Di solito l'occasione l'uomo\ndeve crearsela.", x=101, y=291, w=576, h=72, colore="#1A1A1A", allineamento="left", carattere=S),
        dict(testo='La donna, più spesso, sceglie\nquale accettare.', x=101, y=420, w=638, h=75, colore="#1A1A1A", allineamento="left", carattere=S),
        dict(testo="Uno bussa. L'altra apre.", x=101, y=551, w=456, h=32, colore="#1A1A1A", allineamento="left", carattere=S),
        dict(testo='Chi conta le porte senza chiedersi chi aveva\nle chiavi non ha capito niente.', x=101, y=634, w=760, h=72, colore="#1A1A1A", allineamento="left", carattere=S),
        dict(testo='Salva per dopo', x=393, y=937, w=205, h=25, colore="#1A1A1A", allineamento="center", carattere=S),
    ]),
    # post del 10/11 (post 102 @thementalpower e post 100 @stefdating): interlinea serratissima, le righe si toccano;
    # segnalato "testo molto più piccolo/grande delle altre slide, font diversi"
    "nero_umore.jpg": ("tinta_unita", "Her mood can change. She can be playful one moment and frustrated the next.\n\nYour job isn't to react to every emotion. It's to stay grounded through it.", [
        dict(testo="L'umore le cambia in fretta. Un attimo prima scherza, quello dopo è nervosa.", x=156, y=395, w=686, h=80, colore="#FFFFFF", allineamento="left", carattere=S),
        dict(testo="Il tuo compito non è reagire a ogni emozione. È restare saldo finché passa.", x=156, y=480, w=686, h=62, colore="#FFFFFF", allineamento="left", carattere=S),
    ], "in basso: logo SDA e @stefdating", {"x": 403, "y": 857, "w": 190, "h": 80}),
    "nero_frame.jpg": ("tinta_unita", "She needs a man who can handle her emotions without losing his frame.\n\nIf she's upset, stay calm.\nIf she disagrees, don't get defensive.\nIf she pushes back, don't immediately give in.\n\nDon't let the storm shake the mountain.", [
        dict(testo="Le serve un uomo che regga le sue emozioni senza perdere il proprio frame.", x=156, y=317, w=680, h=88, colore="#FFFFFF", allineamento="left", carattere=S),
        dict(testo="Se è arrabbiata, resta calmo.\nSe non è d'accordo, non metterti sulla difensiva.\nSe si oppone, non cedere subito.", x=156, y=422, w=690, h=120, colore="#FFFFFF", allineamento="left", carattere=S),
        dict(testo="Una montagna non trema per una tempesta.", x=156, y=586, w=680, h=64, colore="#FFFFFF", allineamento="left", carattere=S),
    ], "in basso: logo SDA e @stefdating", {"x": 403, "y": 857, "w": 190, "h": 80}),
    "nero_serrato_3.jpg": ("tinta_unita", "3. Stop giving a fuck about being liked. Let them hate you. Let them talk shit. Let them call you arrogant. Approval is a drug for men with no fucking backbone.", [
        dict(testo="3. Sbattitene\ndi piacere a tutti.", x=35, y=249, w=620, h=88, colore="#FFFFFF", allineamento="left", carattere=S),
        dict(testo="Lascia che ti odino.\nChe sparlino.\nChe ti diano dell'arrogante.", x=35, y=356, w=810, h=137, colore="#8A8A8A", allineamento="left", carattere=S),
        dict(testo="L'approvazione è la droga degli uomini\nsenza un caz*o di spina dorsale.", x=35, y=513, w=805, h=127, colore="#FFFFFF", allineamento="left", carattere=S),
    ], "@thementalpower in basso", {"x": 372, "y": 921, "w": 255, "h": 38}),
    "nero_serrato_7.jpg": ("tinta_unita", "7. Become dangerously unavailable. Stop answering every call. Stop entertaining every idiot. Stop being everybody's free fucking therapist.", [
        dict(testo="7. Diventa pericolosamente\nirraggiungibile.", x=35, y=337, w=725, h=83, colore="#FFFFFF", allineamento="left", carattere=S),
        dict(testo="Smetti di rispondere a ogni chiamata.\nSmetti di dare corda\na ogni idiota.", x=35, y=439, w=800, h=132, colore="#8A8A8A", allineamento="left", carattere=S),
        dict(testo="Smetti di fare il caz*o\ndi psicologo gratis di tutti.", x=35, y=581, w=720, h=83, colore="#FFFFFF", allineamento="left", carattere=S),
    ], "@thementalpower in basso", {"x": 372, "y": 921, "w": 255, "h": 38}),
    # post 148 (19/11): segnalato "mancano le emoji del post originale" (croce rossa e spunta verde a inizio riga)
    "emoji_croce_spunta.jpg": ("tinta_unita", '❌ "Good morning, beautiful."\n\n✅ "Morning. Try not to be too distracting today."', [
        dict(testo='"Buongiorno, bellissima."', x=128, y=386, w=600, h=44, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular"),
        dict(testo='"Buongiorno. Oggi vedi di non\ndistrarmi troppo."', x=128, y=557, w=810, h=99, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular")]),
    # post 197 (28/11): segnalato "ancora non mette le emoji": nell'originale letto da Claude le righe con ❌ e ✅
    # erano separate da un solo a capo, la traduzione da una riga vuota, e le emoji non si rimettevano
    "emoji_righe_singole.jpg": ("tinta_unita", "❌ Good morning, beautiful.\n✅ You played a surprising role in my dream last night.", [
        dict(testo="Buongiorno, bellissima.", x=294, y=433, w=470, h=40, colore="#FFFFFF", allineamento="center", carattere=S),
        dict(testo="Stanotte ti ho sognata.\nE hai fatto una parte che non mi aspettavo.", x=220, y=503, w=610, h=75, colore="#FFFFFF", allineamento="center", carattere=S)]),
    # post 149 (19/11): segnalato "la prima riga in alto termina precisa con lo sfondo nero dietro: un pelino di spazio in più"
    "cover_bloodline.jpg": ("foto", "FOR THE SAKE OF YOUR BLOODLINE, AVOID THESE 8 TYPES OF WOMEN AT ALL COSTS", [
        dict(testo="PER IL [[BENE]] DELLA TUA\n[[DISCENDENZA,]] STAI LONTANO\nDA QUESTI [[8 TIPI]] DI\n[[DONNE.]] A [[OGNI COSTO.]]", x=35, y=580, w=930, h=400, colore="#FFFFFF", colore_evidenziato="#F5C518", allineamento="center", maiuscolo=True, carattere=S, peso="bold")]),
    # post 70 (20/11, Potere Sociale): segnalato "mettere il nostro watermark". Claude non aveva segnalato la firma
    # '-@astoicsmind-' in basso: restava e il nostro logo mancava. Ora la trova il codice (images.trova_firme)
    # post 73 (22/11): segnalato "questa slide ha solo la scritta (con font sbagliato) e non c'è niente delle
    # raffigurazioni del post originale": il disegno (ragazzo col corvo) toccava il bordo in basso e il codice
    # lo prendeva per sfondo uniforme da cancellare
    "carta_corvo.jpg": ("disegno", "Control Yourself, Not Others\nMaster Your Emotions, Not Their\nOpinions. You Power Lies Within, Not\nOutside.", [
        dict(testo="Controlla te stesso, non gli altri", x=132, y=210, w=725, h=40, colore="#111111", allineamento="left", carattere=S),
        dict(testo="Governa le tue emozioni, non le opinioni\naltrui. La tua forza sta dentro,\nnon fuori.", x=132, y=278, w=686, h=112, colore="#111111", allineamento="left", carattere=S)],
        "in alto a destra: @philosophyflirt", {"x": 760, "y": 20, "w": 215, "h": 35}),
    "stoico_firma_basso.jpg": ("foto", '"An enemy will agree, but a friend will argue." — Russian Proverb', [
        dict(testo='"Il nemico ti dà ragione,\nl\'amico ti contraddice."', x=91, y=98, w=818, h=132, colore="#111111", allineamento="center", carattere=S),
        dict(testo="Proverbio russo", x=299, y=259, w=402, h=34, colore="#111111", allineamento="center", carattere=S)]),
    # post 179 (25/11): segnalato "perché hai messo le parentesi?" (Claude ha scritto {1.} con una graffa sola
    # invece di {{1.}}: uscivano le graffe e il numero non era in grassetto) e "colore troppo chiaro"
    "lista_numero_graffe.jpg": ("tinta_unita", '1. "I\'m not hard to love. I\'m just done accepting the bare minimum."', [
        dict(testo='{1.} "Non sono difficile da amare. Ho solo smesso di accontentarmi del minimo."', x=162, y=562, w=720, h=105, colore="#FFFFFF", allineamento="left", carattere=S)]),
    # post 179 (25/11): foto con avatar e filetti al centro; OpenAI l'ha rifiutata, segnalato "la foto è sfocata"
    "cover_ego_marchio.jpg": ("foto", "SENTENCES THAT WILL BREAK HER EGO", [
        dict(testo="[[FRASI]] CHE LE\nSMONTANO\n[[L'EGO]]", x=50, y=685, w=900, h=290, colore="#FFFFFF", colore_evidenziato="#F5C518", allineamento="center", maiuscolo=True, carattere=S)],
        "al centro: avatar rotondo con due filetti", {"x": 230, "y": 575, "w": 540, "h": 75}),
    # post 218 (1/12): segnalato "metti solo un *": il modello aveva già censurato "stron*a*e" (due asterischi).
    # Ora la censura riconosce la parola e mette un solo asterisco sulla penultima lettera (stronza*e)
    "tweet_ryan_censura.jpg": ("tinta_unita", "Many relationships only exist because the man is silently tolerating a whole bunch of bullshit.\n\nTell me I'm wrong.", [
        dict(testo=writer.clean_text("Tante relazioni stanno in piedi solo perché lui ingoia in silenzio un mucchio di stron*a*e."), x=90, y=437, w=791, h=139, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular"),
        dict(testo="Dimmi che sbaglio.", x=90, y=635, w=374, h=51, colore="#FFFFFF", allineamento="left", carattere=S, peso="regular")],
        "in alto: avatar e nome Ryan Unhinged @ryan_unhinged"),
    # post 320 (21/12): copertina con foto; Claude ha misurato solo la prima riga ("13 SIGNS SHE'S"), restavano
    # "HORNY" e @theconfidentmove sotto. OpenAI rifiuta la foto: la fascia scura saliva verso il viso (foto
    # tagliata sotto il mento) invece di scendere sui residui, e la slide usciva non riuscita
    "cover_horny_320.jpg": ("foto", "13 SIGNS SHE\u2019S\nHORNY\n@theconfidentmove", [
        dict(testo="13 segnali che lei è arrapata", x=234, y=631, w=428, h=96, colore="#F4EAD2", allineamento="center", carattere=T)],
        "@theconfidentmove in basso al centro"),
    # post 331 (23/12): copertina con foto; Claude ha dato a TUTTE le slide un unico blocco grande quanto la slide
    # (0,0,1000,1000). Il codice cancellava tutta la foto; OpenAI la rifiutava e usciva una slide marrone piena
    # di testo, senza foto (slide non riuscita)
    "cover_toxic_331.jpg": ("foto", "10 TOXIC BEHAVIORS\nEVERY MAN SHOULD\nF*CKING MASTER.\n\n\U0001F608 She'll call it toxic. Then chase the man who has it.", [
        dict(testo="10 comportamenti tossici che ogni uomo dovrebbe imparare sul serio.\n\n\U0001F608 Lei li chiamerà tossici. Poi correrà dietro a chi li ha.", x=0, y=0, w=1000, h=1000, colore="#F4EAD2", colore_evidenziato="#DE0014", allineamento="center", maiuscolo=True, carattere=T)]),
    # 25/12 post 339: stessa copertina, blocco già stretto sul testo (y=610) e sottotitolo attaccato con un solo a capo
    "cover_toxic_339.jpg": ("foto", "10 TOXIC BEHAVIORS\nEVERY MAN SHOULD\nF*CKING MASTER.\n\U0001F608 She'll call it toxic. Then chase the man who has it.", [
        dict(testo="10 COMPORTAMENTI DA UOMO CHE DEVE DOMINARE.\n\U0001F608 Lei li chiama tossici. Poi va dietro all’uomini che li ha.", x=7, y=610, w=983, h=360, colore="#F4EAD2", colore_evidenziato="", allineamento="center", carattere=T)]),
    # 27/12 post 355: testo nero su bianco sotto una foto, manina "scorri" in basso a destra. Claude aveva misurato
    # solo le prime due righe: il codice scambiava il bordo della foto sopra per "testo che continua" e rinunciava;
    # OpenAI rifiutava la foto e restavano residui inglesi e "you become a monster." (slide non riuscita)
    "foto_bianco_355.jpg": ("foto", "After that\nONE heartbreak,\nyou become a monster.", [
        dict(testo="Dopo un solo cuore spezzato, diventi un altro uomo.", x=38, y=636, w=510, h=196, colore="#000000", allineamento="left", carattere=S)]),
    # 31/12 post 380: copertina con foto (donna che fuma) rifiutata da OpenAI; "GOOD GIRL" in alto e titolo in basso.
    # Per coprire i residui la fascia scura univa TUTTI i blocchi in un'unica fascia dall'alto al basso: la foto
    # spariva (slide marrone piatta) e il sottotitolo finiva sopra "A OGNI COSTO." (slide non riuscita).
    # Colori dell'originale (bianco e rosso): il rapporto li riporta già cambiati in quelli del brand
    "cover_goodgirl_380.jpg": ("foto", "\u201cGOOD GIRL\u201d\nWARNING: AVOID THESE\n12 TYPES OF WOMEN\nAT ALL COSTS.\n\U0001F6A8 Number 12 fools every good man.", [
        dict(testo="\u201cRAGAZZA PERBENE\u201d", x=279, y=126, w=442, h=79, colore="#FFFFFF", allineamento="center", carattere=T),
        dict(testo="ATTENZIONE: EVITA QUESTI\n[[12 TIPI DI DONNA]]\nA OGNI COSTO.", x=5, y=715, w=986, h=211, colore="#FFFFFF", colore_evidenziato="#FF5A5F", allineamento="left", carattere=T),
        dict(testo="\U0001F6A8 Il numero 12 frega ogni bravo uomo.", x=180, y=934, w=645, h=45, colore="#FFFFFF", allineamento="center", carattere=S)]),
}

# Slide che OpenAI rifiuta (foto sensuale): niente immagine dal modello e un controllo finto al posto di Claude,
# che boccia la slide se nelle zone del vecchio testo (per mille) restano lettere bianche o grigie, anche sbiadite
RIFIUTATE = {
    "cover_horny_320.jpg": [(370, 743, 640, 787), (361, 817, 639, 838)],
    "cover_toxic_331.jpg": [],
    "cover_goodgirl_380.jpg": [(380, 265, 620, 310), (30, 630, 970, 665)],
}

# Slide col testo italiano sbagliato (dal rapporto): un controllo finto boccia la slide finché il testo atteso
# contiene l'errore, come fa Claude; il bot deve correggere il testo e rifare la slide col codice
ITALIANO = {
    "cover_toxic_339.jpg": ("all’uomini", "Italiano da correggere: all’uomini -> all’uomo"),
}


def _controllo_italiano(errore, problema):
    def check(jpeg, testo, *a, **k):
        return (False, problema) if errore.lower() in (testo or "").lower() else (True, "")
    return check


def _controllo_residui(zone):
    def check(jpeg, *a, **k):
        im = np.asarray(Image.open(io.BytesIO(jpeg)).convert("RGB")).astype(int)
        H, W = im.shape[:2]
        for x0, y0, x1, y1 in zone:
            z = im[int(y0 / 1000 * H):int(y1 / 1000 * H), int(x0 / 1000 * W):int(x1 / 1000 * W)]
            chiaro = (z.min(axis=2) > 100) & (z.max(axis=2) - z.min(axis=2) < 60)   # bianco/grigio, non il giallo
            if chiaro.mean() > 0.01:
                return False, f"residui del testo originale in {(x0, y0, x1, y1)}"
        return True, ""
    return check


def _rifiuta(*a, **k):
    raise RuntimeError("moderation: immagine rifiutata (finto)")


def main(out_dir: str, salva: bool = False):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    ref = B / "riferimento"
    brand = yaml.safe_load(open(Path(__file__).resolve().parents[1] / "brands" / "attraiseduci.yaml"))
    tiles, report = [], []
    for name, (sfondo, orig_txt, blocks, *marchio) in CASI.items():
        o = images.ritaglia_schermata(Image.open(B / name)).convert("RGB")   # schermate: solo il post
        b = io.BytesIO(); o.save(b, "JPEG", quality=95)
        sl = {"numero": 2, "testo": "\n\n".join(x["testo"] for x in blocks), "testo_originale": orig_txt,
              "sfondo": sfondo, "watermark_originale": (marchio or [""])[0], "da_modificare": True, "altri_marchi": [],
              "watermark_riquadro": (marchio[1:] or [NONE])[0], "blocchi": [dict(x) for x in blocks]}
        if not marchio and images.trova_firme([sl], [b.getvalue()]):
            sl["_metti_logo"] = True      # firma di un'altra pagina trovata dal codice: va il nostro logo
        rif = name in RIFIUTATE
        config.SLIDE_CHECK = rif or name in ITALIANO
        writer.check_slide = (_controllo_residui(RIFIUTATE[name]) if rif else
                              _controllo_italiano(*ITALIANO[name]) if name in ITALIANO else _check_vero)
        images._gemini_edit = _rifiuta if rif else (lambda *a, **k: None)
        try:
            img, ok, pr = images.render_slide(b.getvalue(), sl, brand, "codice")
        except Exception as e:
            report.append(f"ERRORE {name}: {e}")
            continue
        finally:
            config.SLIDE_CHECK = False
            writer.check_slide = _check_vero
            images._gemini_edit = lambda *a, **k: None
        img.save(out / name)
        stato = "ok" if ok else f"NON RIUSCITA ({pr[:80]})"
        if ref.exists() and (ref / name).exists():
            a = np.asarray(Image.open(ref / name).convert("RGB").resize((270, 338))).astype(int)
            c = np.asarray(img.resize((270, 338))).astype(int)
            diff = float(np.abs(a - c).mean())
            stato += f" · differenza dal riferimento {diff:.1f}" + ("  <-- CAMBIATA" if diff > 4 else "")
        report.append(f"{name}: {sl.get('_via')} · {stato}")
        tiles += [o, img]
        if salva:
            ref.mkdir(exist_ok=True)
            img.save(ref / name)
    W = 360
    sheet = Image.new("RGB", (W * 2, int(W * 1.25) * ((len(tiles) + 1) // 2)), "black")
    for i, t in enumerate(tiles):
        sheet.paste(t.resize((W, int(W * 1.25))), ((i % 2) * W, (i // 2) * int(W * 1.25)))
    sheet.save(out / "confronto.jpg", quality=88)
    print("\n".join(report))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/banco", "--salva" in sys.argv)
