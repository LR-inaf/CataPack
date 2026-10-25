# Validazione CataPack Python 0.1.0

Data: 25 ottobre 2026. Prima consegna: API, I/O testuale, matching sferico,
CLI essenziale ed esempio notebook. I sorgenti C originali non sono modificati.

## Verifiche eseguite

- Installazione modificabile del pacchetto nel virtual environment locale.
- Creazione del pacchetto distribuibile `dist/catapack-0.1.0-py3-none-any.whl`.
- 23 test superati, includendo i due cataloghi completi e una coppia sintetica
  da 100.000 sorgenti per lato con corrispondenze note.
- Confronto delle separazioni su dati sintetici con una matrice di distanze
  ottenuta indipendentemente tramite Astropy SkyCoord.
- Verifica di passaggio RA 360°/0°, poli, input vuoti, coordinate non valide,
  unità, identità delle righe dopo riordino, parità e politiche di associazione.
- Verifica degli ID lunghi, duplicati, valori mancanti per colonna, lettura a
  blocchi e conservazione di identità/metadati nell'esportazione CSV/TSV.
- Verifica del limite preventivo sui candidati, annullamento e callback di
  avanzamento, protezione degli output esistenti e assenza di mutazioni degli input.
- Esecuzione Jupyter delle otto celle di codice del notebook, senza errori.
- Confronto API/CLI sui file di output: candidati, associazioni, entrambi gli
  elenchi degli esclusi e manifesto JSON sono identici byte per byte, usando
  la stessa configurazione e l'epoca informativa HUGS J2015.0.
- `pip check`: nessuna dipendenza incompatibile o mancante nell'ambiente finale.

Il primo ambiente basato sui pacchetti ereditati da Conda presentava un conflitto
di librerie native durante l'importazione di Astropy. È stato sostituito con
un ambiente locale isolato, senza modificare i pacchetti dell'installazione Conda.
La verifica del notebook richiede l'avvio di un kernel e connessioni locali;
è stata completata tramite Jupyter, non soltanto controllando la sintassi.

## Confronto sui cataloghi reali

Configurazione: interpretazione ICRS esplicita, raggio 0,3 arcsec, nessuna
propagazione delle epoche, nessun vincolo fotometrico, nessun fit astrometrico.

| Quantità | Risultato |
|---|---:|
| Righe CSV | 14.552 |
| Righe HUGS | 204.038 |
| Coppie candidate | 9.434 |
| Coppie accettate con `unique` | 3.494 |
| Coppie candidate segnalate ambigue | 5.940 |
| Righe CSV senza associazione accettata | 11.058 |
| Righe HUGS senza associazione accettata | 200.544 |
| Separazione mediana dei match `unique` | 0,0105238252 arcsec |
| Percentile 95 della separazione | 0,0406259917 arcsec |
| Coppie accettate con `greedy`, stesso raggio | 5.945 |

In una singola esecuzione locale dell'esempio, lettura completa: circa 2,15 s;
matching: circa 0,28 s. Sono tempi indicativi di quella esecuzione, non un
benchmark controllato né una promessa di prestazioni su altre macchine.

`unique` richiede che entrambi gli estremi abbiano un solo candidato entro il
raggio; un secondo candidato più lontano può quindi rendere ambigua anche una
coppia molto vicina. `greedy` assegna per distanza, senza ottimizzazione globale.
Il maggior numero di coppie non dimostra maggiore accuratezza scientifica.

Questi risultati sono geometrici ed esplorativi. La provenienza/epoca delle
coordinate CSV resta da confermare; il catalogo HUGS è già astrometrizzato su
Gaia DR1. Non sono stati misurati completezza e tasso di false associazioni.

## Artefatti

- `README.md`: installazione e API effettivamente disponibili.
- `examples/match_47tuc.py`: esempio script, con scrittura esplicita opzionale.
- `examples/47tuc_crossmatch.ipynb`: notebook pulito e rieseguibile.
- `analysis/47tuc_crossmatch.executed.ipynb`: notebook con output verificati.
- `outputs/47tuc_unique/`: risultati dell'esempio API.
- `outputs/47tuc_cli/`: risultati equivalenti della CLI.

## Limiti della consegna

L'indice e i candidati sono in memoria, con limite esplicito al loro numero.
La lettura a blocchi non rende il matching interamente fuori memoria.
Sono implementati CSV, TSV e testo con schema/profilo dichiarato; FITS, Parquet
e HDF5 non sono ancora adattatori disponibili. GUI, triangoli, modelli di lastra
e combinazione CataComb sono fasi successive. Le API mancanti non sono simulate
da funzioni segnaposto.
