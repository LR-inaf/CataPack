# Validazione CataPack 0.10.1 — ruoli GUI e hover

## Risultato

186 test passati in 65,86 secondi su Windows 11 / Python 3.12.3. Restano i sei
avvisi Astropy già documentati nella 0.10.0 per header WCS autonomi senza immagine.
Revisione indipendente completata con un ciclo correttivo e senza finding materiali
residui nei percorsi revisionati.

## Comportamento verificato

- Catalogs distingue Import e Column roles. Il pannello dei ruoli è disattivato
  prima del caricamento, poi mostra i nomi effettivamente letti e diventa attivo.
- Un solo editor assegna ID opzionale, RA/Dec/unità/epoca, X/Y/unità native,
  riferimento per il fit Sky/XY/None, magnitudine, incertezza e priorità.
- Alignment, Fields & pairs e Photometry riusano i ruoli applicati senza altri
  selettori delle colonne. I riepiloghi includono scorciatoie al pannello centrale.
- La proiezione del grafico resta una scelta visiva e non cambia le colonne del fit.
- Applicazione atomica: un ruolo non valido conserva cataloghi e risultati precedenti;
  un'applicazione valida invalida risultati, WCS e controlli precedenti e richiede
  una nuova conferma della comparabilità fotometrica.
- ID testuali con zeri iniziali e righe originali restano esatti. I ruoli ausiliari
  sono salvati nei metadati del catalogo esportato; round-trip Parquet verificato.
- WCS usa le colonne native assegnate anche quando Sky è il riferimento attivo.
  Test reale dei controller genera wcs.fits/report/pairs/calibrated.parquet.
- I file di controlli manuali nuovi salvano la firma spaziale, incluse le unità
  celesti. Una firma incompatibile viene rifiutata prima di cambiare controlli o
  impostazioni. I file legacy compatibili restano caricabili.
- None blocca allineamento automatico e manuale, conservando visualizzazione e
  matching celeste indipendenti. Caso rilevato dalla revisione e coperto da test.
- Gli hover vengono riattivati dal movimento dopo la chiusura dei menu, mostrano
  la scelta corrente sui combobox readonly e usano finestre transient/topmost.
  Test effettivo Tk verifica la comparsa, il contenuto e la copertura di tutti i
  pulsanti Save/Export principali. Aggiunte descrizioni distinte per modelli,
  coppie, ricette, cataloghi trasformati, matching, fotometria, WCS e grafici.
- Nella GUI su disco i selettori di ruoli sono disabilitati fino alla preview e
  l'esecuzione richiede una preview valida di entrambi i file.

Nuovi test in tests/test_shared_gui_roles.py, insieme alla suite precedente.
Non sono cambiati gli algoritmi numerici del backend; i benchmark della 0.10.0
rimangono i riferimenti per le prestazioni, non sono stati ripetuti per questo refactor.

## Distribuzione

Wheel e sdist costruiti; twine check passato. Wheel catapack-0.10.1-py3-none-any.whl, SHA256 70c1b0d222f63467abc6e2d3c6badd8fc66ffd1e1cfc8f1da41662d491b97265.
Installazione del wheel nell'ambiente isolato .tmp/clean010 verificata separatamente
senza reinstallare i launcher della GUI dell'utente. Verifiche effettuate su Windows;
la matrice CI per gli altri sistemi resta predisposta come nella 0.10.0.
