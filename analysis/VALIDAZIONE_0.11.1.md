# CataPack 0.11.1 — aiuto contestuale

Modifiche limitate alla guida in GUI; nessuna modifica al calcolo scientifico.

- Import: spiegazioni per utenti nuovi di Profile e HDU / dataset, con esempi,
  valori iniziali e distinzione tra selezione FITS automatica e percorso HDF5
  esterno obbligatorio. Verificate contro `binary_io.py`.
- Hover anche sulle etichette adiacenti ai controlli già documentati, sulle
  sezioni Reference/Comparison e sulle schede del workflow. I campi di parsing
  disabilitati spiegano che il formato binario o il profilo HUGS determina il layout.
- Finestra grandi cataloghi: descrizioni specifiche delle operazioni su disco,
  unità/prerequisiti RA/Dec/X/Y, assegnazione e budget di lavoro. Non eredita più
  per Operation la spiegazione delle espressioni CataComb.
- Tooltip: una finestra alla volta per proprietario; posizionamento prima della
  comparsa e verifica che il bersaglio dell'hover sia il controllo stesso, così
  l'aiuto di un contenitore non copre quello di un controllo figlio.

Verifica mirata: 32 test passati su hover, interazioni GUI, ruoli condivisi e
matching planare; ulteriori 3 test hover passati dopo la correzione dei testi
RA/Dec del workflow su disco. I nuovi test esercitano eventi Tk Enter/Leave,
attesa effettiva e apertura della finestra, controllando il bersaglio del mouse
senza spostare il puntatore dell'utente. Non costituiscono una prova manuale su
ogni sistema operativo.

Suite completa: **203 test passati** su Windows/Python 3.12, in 123,48 s.
Restano sei avvisi Astropy già presenti sui WCS autonomi senza immagine (`NAXIS=0`).

Revisione indipendente: corretta la segnalazione sulle unità RA/Dec nella finestra
su disco; nessun altro difetto materiale segnalato nella versione corretta.

Wheel e archivio sorgente 0.11.1 costruiti localmente; `twine check` passato.
L'ambiente di sviluppo importa la versione 0.11.1 da `src/catapack`.
