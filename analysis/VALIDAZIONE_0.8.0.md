# CataPack 0.8.0 — allineamento celeste e residui singoli

25 ottobre 2026.

## Diagnosi riprodotta

Con riferimento NGC6749_GAIAHUB_REWIND_CORR.csv e confronto NGC6749.CAT.v1,
input ra(1)/dec(2), priorita m6061c(6)/gmag, TAN, tolleranza 1 arcsec,
grado 5 e campione 100, riprodotto esattamente lo screenshot:
129 coppie, RMS 0,38201997 / 0,39987664 arcsec.

m6061c(6) contiene 25.350 zeri. La priorita crescente selezionava 100 stelle
in una zona piccola: RA 286,248715..286,253361 e Dec 1,947699..1,949706 gradi.
L'inizializzazione a triangoli trovava una corrispondenza falsa. Il polinomio
locale extrapolato al catalogo intero arrivava a coordinate TAN dell'ordine di
1e9 arcsec, producendo la deformazione nel grafico celeste. La stabilita delle
coppie nell'iterazione non validava il risultato astrometrico.

Un secondo problema nella visualizzazione nascondeva l'effetto dell'allineamento
celeste senza TAN: la vista poteva usare le posizioni originali. Ora l'output
celeste trasformato viene dichiarato e visualizzato correttamente, con unita
native e coordinate RA/Dec canoniche; la RA visualizzata e normalizzata.

## Modifiche

- La GUI inizializza da match sferici univoci quando i campi selezionati sono
  le coordinate celesti dichiarate e il riferimento e TAN o RA/Dec dichiarato.
  Usa il raggio della scheda Matching; servono almeno sei coppie. Le priorita
  fotometriche sono escluse da questo percorso, senza riclassificare globalmente
  gli zeri come valori mancanti. I dati nativi mantengono i triangoli.
- API `align(..., initial_pairs=...)`: semi univoci moving/reference a base zero,
  inizializzazione affine robusta e raffinamento completo gia esistente.
  Il risultato registra l'inizializzazione; controlli manuali restano distinti.
- RMS e convergenza sono accompagnati da spiegazione del metodo. Per polinomi
  di ordine >1 viene segnalato quante righe sono fuori dal convesso delle coppie
  del fit. Il conteggio usa coordinate normalizzate; le righe sono conservate.
- Nessuna propagazione delle epoche. L'epoca informativa dell'output automatico
  mantiene quella del confronto, se nota. Guardie per colonne output esistenti
  e discontinuita RA nei fit nativi; TAN supporta il riferimento che attraversa
  RA zero. Moving RA grezza discontinua richiede gli input TAN di Fields & pairs.
- Residuals: selettore Plot e una sola diagnostica a tutta area. Vettori,
  dispersione, istogrammi e trend mantengono gli stessi dati/statistiche;
  colorbar solo nei vettori, scala frecce disponibile solo li. Aspect, mouse
  e export agiscono sul grafico visibile. Rimossa la scelta multi-pannello.

## Verifiche

- Suite completa: **144 test passati in 47,80 secondi** in `.tmp/import/tan-final`.
- Revisione indipendente: 24 test mirati passati, una correzione del caso limite
  con riferimento a cavallo di RA zero, nessun difetto materiale aperto.
- Nuovi test: semi API e indici invalidi; percorso GUI TAN con priorita non
  utilizzabili; output celeste nativo realmente sovrapposto e unita in gradi;
  diagnostiche singole, colorbar, statistiche, navigazione ed export; caso RA
  wrap con rifiuto chiaro nativo e fit TAN con tutte le righe visibili.
- Prova con controller GUI e dati reali, stessi parametri dello screenshot:
  1.594 semi a 0,3 arcsec, 1.653 coppie finali, RMS del fit
  **0,002400807 / 0,002432999 arcsec**. Overlay trasformato attivo, RA nel campo
  286,221788..286,350041 gradi. 27.150 righe fuori dall'inviluppo delle coppie:
  i residui del fit non ne validano l'extrapolazione.
- Esportazione dei quattro grafici su dati sintetici e ispezione visiva della
  vista vettoriale a tutta area. I risultati sintetici non sono misure astronomiche.
- Creato `dist/catapack-0.8.0-py3-none-any.whl`.

Riavviare la GUI dal launcher abituale per usare i sorgenti 0.8.0. Nessuna
finestra dell'utente chiusa, nessun catalogo originale modificato. Non e stata
tentata la reinstallazione dei launcher in uso; permane la differenza tra
metadati editable storici e sorgenti descritta nelle validazioni precedenti.
MegaMemory non disponibile: contesto verificato sui sorgenti del workspace,
decisione in `docs/decisions/sky-alignment-initialization.md`.
