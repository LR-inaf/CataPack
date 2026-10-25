# Validazione CataPack 0.10.0 — 2026-10-25

## Esito

181 test passati in 60,34 secondi su Windows 11 / Python 3.12.3. Sei avvisi Astropy
riguardano il caricamento di un header WCS autonomo privo di immagine (NAXIS=0),
non errori nei test di round-trip. Revisione indipendente completata entro due cicli
correttivi, senza finding materiali residui nel codice revisionato.

Correzioni confermate dalla revisione: rifiuto di associazioni applicate a cataloghi
riordinati; object_id globali nella combinazione a blocchi; chiusura di bitmap e cursori
su annullamento; interruzione delle operazioni SQL globali; modello iniziale ICP da CLI.
Test specifici coprono ciascun caso, oltre ai confini tra partizioni, poli e RA=0.

## Astrometria reale, senza coordinate celesti HUGS nel solver

`analysis/validate_backend_real.py` rimuove fisicamente RA/Dec dal catalogo HUGS prima
della chiamata a solve_wcs. Input: 204.038 sorgenti HUGS x/y e 14.552 sorgenti Gaia.
Le priorità sono F606W_mag e phot_g_mean_mag; TAN senza SIP, tolleranza 0,5 arcsec,
origine pixel dichiarata 1. Nessun accoppiamento per ID o correzione di epoca.

- Coppie individuate: 5,013.
- Holdout spaziale: 1.003 coppie; training: 4.010.
- RMS holdout: 0.010976 arcsec.
- Percentile 95 holdout: 0.020366 arcsec.
- Confronto successivo con RA/Dec HUGS rimosse: mediana 0.005747, p95 0.006672 arcsec.
- Sorgenti con predizione finita: 204.038; extrapolate oltre il campo calibrato: 171.

Il confronto HUGS è una verifica di coerenza, non una misura indipendente dell'accuratezza
assoluta. Distorsioni, errori dei riferimenti, moti stellari e differenze di epoca restano
possibili componenti dei residui. Test sintetici verificano TAN/SIP con distorsione nota,
origini 0/1, geometrie degeneri e separazione effettiva tra training e holdout.

## Scala e prestazioni

Dati sintetici generati a blocchi; entrambi i cataloghi hanno la dimensione indicata.
Il riferimento è una griglia celeste senza ambiguità, con spostamento noto di 0,001
arcsec e raggio 0,01 arcsec. Verificata ogni coppia posizionale, non solo il conteggio.
I report JSON registrano piattaforma, hardware, versioni, fasi e picco RSS campionato.

| Righe per catalogo | Matching + assegnazione | Picco RSS processo | Coppie verificate |
| --- | ---: | ---: | ---: |
| 100.000 | 4,14 s | 174,3 MiB | 100.000 |
| 1.000.000 | 49,49 s | 261,9 MiB | 1.000.000 |
| 10.000.000 | 694.23 s | 0.931 GiB | 10.000.000 |

Il caso da 10 milioni usa 64 partizioni, budget numerico configurato a 128 MiB e un worker.
Indice/riferimento: 61.35 s;
lettura/partizionamento query: 61.13 s;
ricerca/scrittura candidati: 434.69 s;
assegnazione globale: 137.06 s.
Compresa lettura di verifica di tutte le coppie e benchmark trasformazione:
776.56 s. Risultato persistente: 1.696 GiB.
I due indici temporanei occupano complessivamente 800.000.000 byte, ai quali si aggiungono
SQLite, journal e spazio di ordinamento; il picco totale dei temporanei non è stato
strumentato. Il budget non costituisce un limite rigido alla RAM del processo o alla
cache del sistema operativo.

Host: circa 31,7 GiB fisici, 20 CPU logiche. Non è una prova su macchina fisicamente
limitata a 16 GB. Il consumo del processo resta ampiamente sotto l'obiettivo 8 GiB,
sul dataset documentato; non estendere questo numero a cataloghi arbitrariamente larghi
o a ricerche dense molti-a-molti. Le prove dimensionali misurano matching sferico e
trasformazione a blocchi; non certificano un fit WCS o combinazione di dieci milioni
di coppie. Le prime misure 100k/1M precedono le correzioni finali dei fingerprint;
la misura 10M include i fingerprint. Altri controlli erano attivi sullo stesso host:
queste misure sono esplorative, non confronti prestazionali isolati.

Su 100k righe, workers=-1 non migliora il tempo rispetto al worker singolo; resta
predefinito workers=1. Confronto sintetico 80 stelle: triangoli locali ~0,0063 s,
triangoli completi ~0,1643 s, Astroalign 2.6.2 ~0,1466 s; RMS rispettivamente
0,004477 / 0,004477 / 0,004492 pixel. Nessuna generalizzazione a campi reali arbitrari.

## Installazione, esempi e portabilità

- Wheel e sdist costruiti; `twine check` passa per entrambi.
- Wheel: `catapack-0.10.0-py3-none-any.whl`, SHA256 `f48c4d944bd467dad14d9d610505505e9aa75c794d57a6447827b9586e25f4ad`.
- Ambiente `.tmp/clean010` creato senza accesso ai pacchetti della .venv principale;
  installazione del wheel con tutte le dipendenze riuscita, `pip check` pulito.
- Import verificato dalla directory site-packages dell'ambiente pulito, CLI help,
  avvio GUI e esempio scientifico eseguiti.
- CSV/TSV/FITS/Parquet/HDF5 verificati nell'ambiente pulito, con ID oltre 2**62
  conservati esattamente.
- Notebook `examples/backend_registration.ipynb` eseguito tramite kernel locale
  Jupyter; copia eseguita in `analysis/backend_registration.executed.ipynb`.
- Matrice CI predisposta per Windows/Linux/macOS e Python 3.10–3.14, con Xvfb su Linux.
  Non eseguita su runner remoti: compatibilità Linux/macOS e Python diversi da 3.12
  ancora da confermare. Nessun upload degli artefatti e nessuna pubblicazione PyPI.

## Limiti espliciti della prima implementazione

La GUI su disco usa una finestra dedicata con anteprime e prime 150 coppie selezionabili;
non replica ogni controllo delle schede principali. La combinazione su disco è API.
La soluzione WCS standard viene calibrata su Catalog residenti; può essere applicata
per blocchi a sorgenti arbitrarie. La registrazione su disco restituisce il modello
TAN/polinomiale, non converte implicitamente quel modello in SIP. Inizializzazione da
campioni con poco overlap può fallire; usare priorità controllate o modello iniziale.
Nessuna GPU, risoluzione cieca, modifica di immagini o stima dei moti propri.
