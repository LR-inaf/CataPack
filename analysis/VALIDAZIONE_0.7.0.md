# CataPack 0.7.0 — importazione flessibile e aspect del campo

25 ottobre 2026.

## Comportamento

- Separatore rilevato dal contenuto, indipendentemente dall'estensione:
  virgola, tab, punto e virgola, pipe e whitespace misto spazi/tab.
- Intestazione automatica o esplicita tramite `header=True/False`; senza header
  si generano nomi `column_1`, ecc. Lo schema `names` conserva il comportamento
  storico senza intestazione, a meno che venga specificato `header=True`.
- Rinomina univoca di nomi vuoti/duplicati senza eliminare colonne e senza
  sovrascrivere nomi fisici esistenti. Metadati con posizione originale,
  etichetta originale e nome assegnato: `column_name_mapping`.
- Ogni input principale offre **Import setup / preview...**, con anteprima,
  scelta del separatore e presenza dell'intestazione, avvisi e rinomine.
  Le impostazioni vengono applicate solo dopo una preview valida e associate
  al percorso del file. Il caricamento diretto continua a usare Auto.
- Nuova API `preview_catalog(path, limit=10)`; opzioni di parsing conservate
  dalle ricette. Il campione dello schema usa le stesse regole pandas del
  lettore: quoting, commenti whitespace, righe vuote, schemi espliciti.
- **Fields & pairs / Display & layers / Aspect**: equal o auto, senza cambiare
  dati, coppie, input del fit o limiti dello zoom. Preferenza salvata.
  Equal usa unita degli assi con uguale spaziatura, anche in RA/Dec; la vista
  TAN rimane disponibile per la geometria sul piano tangente.

L'inferenza dell'intestazione e euristica: verificare nell'anteprima i file
senza header che iniziano con soli campi testuali. Sono disponibili override
espliciti; nessuna inferenza assegna automaticamente ruoli astronomici.

## Verifiche

- Suite completa: **141 test passati in 49,49 secondi** in `.tmp/import/full-final`.
- Nuovi test su separatori con estensione non standard; CSV quotati e multilinea;
  intestazioni whitespace; nomi duplicati/vuoti e collisioni di suffissi;
  override dell'header e prima riga conservata; ricette con ID esatti e nomi
  duplicati; preview limitata; commenti inline e quoting whitespace; righe
  CSV contenenti soli spazi; schemi espliciti con campi finali mancanti nella
  prima riga; GUI preview/caricamento e aspect con zoom/dati invariati.
- Revisione indipendente conclusa dopo due cicli di correzione: nessun
  difetto materiale aperto. Risolte le differenze lessicali tra campione e
  lettore e preservata la compatibilita degli schemi espliciti incompleti.
- Lettura integrale a blocchi dei nuovi file senza modificare gli originali:
  `NGC6749.CAT.v1`, 181.412 righe, 54 colonne fisiche, 2,40 s;
  `NGC6749_GAIAHUB_REWIND_CORR.csv`, 2.789 righe, 177 colonne fisiche, 0,11 s.
  Entrambi riconosciuti con header. CSV: prima e terza colonna mantenute come
  SOURCE_ID e SOURCE_ID__2, identiche in tutte le righe. Verificata continuita
  degli indici originali tra blocchi.
- Prova finale delle anteprime sui due file: formato/header corretti e campione
  limitato alle tre righe richieste.
- Creato `dist/catapack-0.7.0-py3-none-any.whl`.

## Ambiente

Per utilizzare i sorgenti aggiornati riaprire la GUI dal launcher abituale.
Nessuna finestra dell'utente chiusa; nessuna reinstallazione dei launcher in uso.
Rimane la limitazione dei metadati editable documentata nelle validazioni 0.5.1
e 0.6.0: gli import puntano ai sorgenti aggiornati, anche se il vecchio metadata
installato puo indicare una versione precedente. Il wheel e disponibile.

MegaMemory non disponibile; contesto verificato sui sorgenti di questo workspace.
Decisione documentata in `docs/decisions/text-import-detection.md`.
