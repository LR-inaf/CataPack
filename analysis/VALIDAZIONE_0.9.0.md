# CataPack 0.9.0 — spazio, precisione e ispezione condivisa

25 ottobre 2026.

## Comportamento

- Riepiloghi di Matching, Alignment e Residuals compatti. Le spiegazioni
  dell'origine dei residui e del significato di convergenza/extrapolazione
  sono disponibili al passaggio del mouse. Footer breve con limite anteprime.
- Presentazione con risoluzione 1 microarcsec (o migliore nelle altre unita
  angolari) e 1 millipixel; zeri finali e segno del meno su zero rimossi.
  Tabelle dei risultati e riquadri usano lo stesso criterio. Nessun arrotondamento
  di ID, dati scientifici, calcoli o esportazioni tabulari.
- Grafico dei residui centrato, con colorbar aderente all'asse effettivamente
  vincolato dall'aspect, senza spostamento a destra dopo render/switch ripetuti.
- Selezione nelle tabelle Matching e Alignment condivisa con Fields & pairs
  e tutti i grafici dei residui. Contorni distinti sulle due stelle, collegamento
  e riquadro con ID/separazione o residui contestualizzati. Negli istogrammi
  due linee indicano Delta X/Y. L'highlight e indipendente dai cap di disegno.
- Indici posizionali, non ID esterni: supporto a ID duplicati e cataloghi
  riordinati/filtrati. Tabelle con selezione mutuamente esclusiva; ricalcolo,
  reload e cambio dei ruoli azzerano lo stato. Clear highlight disponibile
  in Fields & pairs e Residuals, senza alterare dati, fit o statistiche.
- Candidati rifiutati ispezionabili ma esclusi dalle statistiche. N=0 resta
  N=0, senza inventare RMS; il trend radiale segnala centro non definito.
  Coppie assenti da un allineamento successivamente scelto sono segnalate,
  senza inventarne il residuo. Ogni render porta la selezione in vista quando
  necessario, mantenendo lo zoom ove possibile.

## Verifiche

- Suite completa: **154 test passati in 63,75 secondi** in
  `.tmp/import/inspection-full`.
- Nuova suite GUI: 10 test, inclusi precisione, eventi Tk della tabella,
  ID duplicati, source_rows diversi dagli indici posizionali, 4.001 coppie,
  highlight fuori dai cap, dati identici tra viste, temi, reset e allineamento.
- Centratura verificata a 1050x700 e 1400x850, aspect equal/auto e cicli ripetuti
  vettori/dispersione/istogrammi/colorbar. Riepilogo sotto 45 pixel di altezza.
- Regressioni per candidati fuori dal campo delle coppie accettate dopo switch
  e per soli candidati senza coppie accettate, senza RMS/centro radiale fittizi.
- Revisione indipendente: 10 test mirati passati, una correzione dei due casi
  candidati sopra descritti, nessun difetto materiale aperto.
- Prova sui cataloghi NGC6749 con ID SOURCE_ID/nstar(5), raggio 0,3 arcsec:
  N=1.594, RMS visualizzati 0,024814 / 0,047097 arcsec, media
  -0,020291 / -0,044283 arcsec. Selezionata coppia ID 4267679380227942912 / 5229,
  riquadro con Delta X/Y -0,000644 / 0,003027 arcsec.
- Ispezionata visivamente `.tmp/import/inspection-residual-preview.png`:
  figura larga 1400x600, gruppo grafico/colorbar centrato, riquadro compatto,
  highlight riconoscibile e nessun taglio di assi/etichette.
- Creato `dist/catapack-0.9.0-py3-none-any.whl`.

Riavviare dal launcher abituale per caricare i sorgenti 0.9.0. Nessuna finestra
dell'utente chiusa e nessun catalogo originale modificato. Non e stata tentata
la reinstallazione dei launcher attivi; valgono le note sui metadati editable
delle validazioni precedenti. MegaMemory non disponibile: contesto verificato
sui sorgenti; decisione in `docs/decisions/shared-pair-inspection.md`.
