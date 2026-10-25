# CataPack 0.5.1 — spazio dedicato ai dati

25 ottobre 2026. Aggiornamento di layout, senza modifiche agli algoritmi
scientifici, ai cataloghi originali o ai formati salvati.

- Catalogs: configurazioni di importazione/esportazione nella colonna sinistra
  scorrevole; Load catalogs sempre visibile in fondo. Due anteprime impilate
  verticalmente, ognuna a larghezza piena dell'area principale.
- Fields & pairs: visualizzazione, livelli, input del fit, coppie e parametri
  nella stessa colonna laterale; Align from pairs sempre visibile. Il grafico
  mantiene l'intera altezza disponibile, salvo istruzioni e stato sintetici.
- Ripartizione iniziale circa 28%/72%, con divisore trascinabile. Lo spazio
  aggiuntivo della finestra viene assegnato all'area principale.
- Scorrimento locale alla colonna, senza bind globali e senza sottrarre la
  rotella ai grafici o alla lista delle coppie. Il focus da tastiera rivela
  i controlli fuori vista. Canvas laterali aggiornati nei due temi.

## Verifiche

Suite completa: **107 test passati in 36,87 secondi**. I quattro nuovi test
di layout misurano la geometria reale di Tk a 1050×700 e 1400×850:

- area principale almeno il 60% della larghezza della scheda;
- anteprime a larghezza quasi piena, con spazio verticale utilizzabile;
- canvas del grafico almeno l'80% dell'altezza della scheda;
- controlli raggiungibili tramite scroll e focus, valori conservati, temi;
- scorrimento della colonna senza cambiare limiti/zoom del grafico.

Restano verdi i test di selezione, fit manuale, input pixel/cielo, identità
delle righe, matching, ricette, fotometria e formati I/O.

Revisione indipendente in sola lettura: nessun difetto materiale rilevato;
quattro test geometrici rieseguiti dal revisore, tutti passati. Ispezionate
anche le due schede sul desktop con i cataloghi reali da 14.552 e 204.038 righe
e il matching corrente. Il cambiamento dello spazio non cambia i dati
campionati per il disegno o quelli usati nei calcoli.

## Contesto

Serena attivato e verificato sul workspace corretto; backend linguistico
disponibile C++, quindi consultazione Python mirata con strumenti locali.
MegaMemory non disponibile e cartella priva di una radice Git: nessuna memoria
di altri progetti utilizzata. Decisione di layout aggiunta a
`docs/decisions/gui-interactions.md`.

## Ambiente locale e pacchetto

Creato `dist/catapack-0.5.1-py3-none-any.whl`. Il tentativo di reinstallare
l'editable ha incontrato il lanciatore `catapack.exe` bloccato dalla GUI 0.5.0
ancora in uso. Senza interrompere quella finestra sono stati ripristinati
metadati, collegamento editable e lanciatore GUI originali dal backup locale
di pip. Verificati import della sorgente 0.5.1, CLI e `pip check`, tutti validi.
I metadati dell'installazione editable rimangono 0.5.0; puntano ai sorgenti
aggiornati 0.5.1. La GUI avviata nuovamente dal launcher Python usa già questi
sorgenti; la reinstallazione completa del wheel richiede che il vecchio
lanciatore non sia in esecuzione. Nessuna applicazione dell'utente è stata chiusa.
