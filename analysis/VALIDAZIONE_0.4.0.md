# CataPack 0.4.0 — combinazione e ricette

Data: 25 ottobre 2026. Sorgenti C e cataloghi originali invariati.

## Risultato consegnato

- `AssociationSet`: collegamenti uno-a-uno al riferimento per N cataloghi,
  unioni `reference`, `common`, `outer`, unione per ID esplicita con verifica
  dei duplicati, rifiuto delle associazioni geometriche ambigue.
- `CombinationRecipe`: definizioni JSON, binding ai dati, verifica delle
  sorgenti alla riapertura, selezioni, colonne e diagnostica con provenienza.
- Compilatore CataComb indipendente con liste di ripiego, statistiche,
  etichette/intervalli/colonne ordinali, presenza, aritmetica e funzioni.
  Matrice e differenze numeriche in `COMPATIBILITA_CATACOMB.md`.
- Nuova scheda GUI Combinazione: costruzione delle colonne, editor CataComb,
  cataloghi aggiuntivi, anteprima distinta dall'output completo, ricette e
  esportazione. Form scorrevole e collezione delle colonne in una scheda separata.
- `run-recipe` in CLI, API per script e notebook, esecuzione/esportazione per
  blocchi. I risultati derivati hanno identità diverse per esecuzione; parti
  della stessa esecuzione condividono l'identità della sorgente.

## Verifiche finali

Suite completa: **92 test passati in 15,99 secondi** sul Python locale del
progetto. Include i test precedenti e nuove prove numeriche, API/CLI, controller
Tk reali, binding, annullamento e protezione delle esportazioni.

Prova di scala: tre cataloghi da **100.000 righe ciascuno**, uno riordinato;
media pesata e deviazione confrontate con valori noti su tutti gli oggetti,
elaborati per blocchi con un obiettivo di lavoro numerico dichiarato. Questo
non è un benchmark di matching su disco o una garanzia di RAM massima del processo.

Notebook `examples/combination_recipes.ipynb`: **8 celle di codice eseguite**
con successo; copia dei risultati in `analysis/combination_recipes.executed.ipynb`.

L'esempio riproducibile `examples/combination_recipes.py --real` ha generato
ricette, cataloghi sintetici, dati reali combinati e dataset per parti in
`outputs/v04`. `analysis/validate_v04.py` ha verificato:

- riapertura delle ricette e controllo dei dati di origine;
- risultati uguali con blocchi da 700 e 997 oggetti;
- uguaglianza tabellare fra API e risultato CLI sui dati reali;
- rilettura esatta di valori, tipi, righe originali, identità e unità da
  Parquet, FITS, HDF5 e CSV, sia per l'esempio sintetico sia per quello reale.

Sul campo reale: **14.552** sorgenti del CSV e **204.038** del catalogo HUGS,
**3.494** coppie accettate con raggio 0,3 arcsec e politica `unique`.
L'output conserva Gaia G, F606W e F814W separatamente e calcola il colore
F606W−F814W direttamente dalle misure HST. Non viene dichiarata una nuova
calibrazione fotometrica o astrometrica. Gli artefatti finali verificati sono
`outputs/v04/*_verified.*` e il rapporto `validation_final.json`.

## Revisione indipendente

Applicate le skill `project-context`, `software-design` e `ralph-review`
richieste dalle istruzioni del progetto, ricevute durante l'implementazione.
Una revisione indipendente in sola lettura ha individuato problemi nei valori
interi mancanti, nelle unità delle statistiche, nella stabilità dei tipi dei
blocchi e nei flag booleani mancanti. Due cicli di correzione e nuova revisione
hanno risolto i rilievi, incluse le varianti con conversione di unità.
L'ultimo riscontro indipendente non segnala difetti materiali residui nei casi
revisionati; il revisore ha eseguito 10 test mirati.

La verifica finale dell'autore aggiunge anche una regressione sull'identità
dei cataloghi derivati, per impedire che coppie manuali di un'esecuzione
vengano accettate come appartenenti a un'altra. Questa protezione aggiuntiva
è stata verificata automaticamente nella suite finale, senza un terzo ciclo
di revisione indipendente.

## Verifica grafica e limiti

La scheda è stata aperta sul desktop con una ricetta dei cataloghi reali.
Il primo controllo visivo ha evidenziato controlli poco accessibili sui monitor
meno alti: il modulo è stato reso scorrevole, il pulsante di aggiunta ha spazio
riservato e le colonne finali hanno una scheda propria. L'anteprima mette ora
le quantità richieste prima delle colonne di provenienza.
Il controllo desktop è stato interrotto dall'utente con Esc; la verifica
visiva successiva del layout aggiornato non è stata completata. I controller
e i worker sono stati verificati dai test automatici nei due cicli successivi.

L'elaborazione per blocchi limita gli array di lavoro e può esportare senza
accumulare tutto l'output. Cataloghi e collegamenti rimangono in RAM;
riaprire una ricetta rilegge le sorgenti complete. Il budget numerico è una
stima, non una quota rigida del processo. Matching oltre la RAM, viewport su
archivi su disco, propagazione delle epoche e nuovi moti propri non sono
implementati in questo incremento.

Non c'è una replica numerica integrale di CataComb: statistiche e comportamenti
corretti sono espliciti nella matrice di compatibilità. Le medie formali non
modellano correlazioni tra cataloghi; le formule generiche non propagano
automaticamente le incertezze.

MegaMemory/Serena non risultano esposti in questa sessione. Il helper di
binding ha rifiutato il dry-run perché il workspace non è una radice Git:
nessuna memoria di altri progetti è stata usata o alterata. Contesto e decisioni
verificati sono conservati nei sorgenti, in questo rapporto e nell'ADR
`docs/decisions/combination-recipes.md`.
