# Validazione 0.10.2 — NGC6749 pixel → cielo

## Diagnosi verificata

Input originali invariati: NGC6749_GAIAHUB_REWIND_CORR.csv (2.789 sorgenti,
RA/Dec ICRS) e NGC6749.CAT.v1 (181.412 sorgenti, x(3)/y(4)). Configurazione
riferimento TAN, tolleranza 0,3 arcsec, grado 5, 80 stelle, triangles/clip.

La colonna m6061c(6) contiene 25.350 zeri. Tutte queste righe hanno anche
m6061(11)=-0, sm6061(12)=10, f6061(15)=0, g6061(16)=0 e ok6061(50)=0:
sono coerenti con una misura F606W mancante, non con le stelle più brillanti.
La selezione per priorità crescente sceglieva i primi 80 zeri, in una regione
circa 418 × 181 pixel. Nessuna delle stelle selezionate aveva una controparte
entro 0,3 arcsec nel campione di 80 riferimenti gmag. L'inizializzazione falliva.
Anche una prova senza priorità (campionamento geometrico su entrambi) falliva:
i due campioni non contenevano abbastanza sorgenti comuni. Variare il grado
polinomiale non cambia la composizione del campione iniziale.

## Correzione

Nuovo campo GUI Catalogs → Column roles → Ignore priority values. Accetta una
lista di numeri finiti separati da virgole; default vuoto. Si applica solo alla
colonna Sampling priority del relativo catalogo e solo all'inizializzazione.
Nessuna esclusione automatica globale degli zeri. Le priorità vengono copiate,
non riscritte nel catalogo. Fotometria, valori originali e righe disponibili al
raffinamento completo restano invariati. Il riepilogo mostra priorità/esclusioni.

Corretto anche _sample: le priorità non finite non vengono reinserite in coda
quando le stelle valide sono meno del campione richiesto. Se ne restano troppo
poche, fallimento esplicito. In caso di mancata inizializzazione, un campione
interamente a priorità uguale viene segnalato. Gli errori compaiono anche nel
riepilogo Alignment, anziché lasciare il messaggio New catalogs loaded.

## Prova reale tramite controller GUI

- Riferimento: priorità gmag, nessuna esclusione.
- Confronto: priorità m6061c(6), Ignore priority values = 0.
- Stessi parametri dello screenshot: tolleranza 0,3 arcsec, grado 5, campione 80,
  triangles/clip.
- Coppie: 1653; convergenza raggiunta.
- RMS fit X/Y: 0.002400808 / 0.002433001 arcsec.
- Tutte le 181.412 righe e tutte le magnitudini zero originali preservate.
- RA/Dec del confronto e identificativi non usati per inizializzare il fit.
- Controllo successivo sugli nstar dei cataloghi: 1.652/1.653 concordano.
  Una coppia associa nstar 4298 a nstar 83399; distanza residua 0,007721 arcsec,
  differenza dei pixel incorporati 2,266 pixel. Resta da ispezionare: il fit non
  costituisce una certificazione di identità o di accuratezza astrometrica assoluta.

Riproduzione: analysis/validate_ngc6749_pixel_sky.py. Report numerico in
analysis/ngc6749-pixel-sky.json. Il grado 5 è riprodotto per confrontabilità,
non raccomandato universalmente come modello migliore.

## Verifiche

188 test passati in 70,13 s su Windows 11/Python 3.12.3 (sei avvisi Astropy già
noti per header WCS autonomi). Test nuovi: zero valido per default, esclusione
solo su copia, compatibilità delle vecchie dichiarazioni di ruoli, priorità non
finite mai reinserite, fallimento quando insufficienti, raffinamento di tutte
le righe incluse quelle escluse dal campione iniziale. Revisione indipendente:
nessun finding azionabile, 13 test mirati passati con temporanei nel workspace.
Wheel e sdist costruiti; twine check passato. Wheel catapack-0.10.2-py3-none-any.whl, SHA256 8cf5652715744ac08e6dc6a0cd7cb2257bf6dbe147eb31c2aeafd115fdea99ad.
