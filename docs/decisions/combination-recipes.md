# Ricette e associazioni per CataPack 0.4

Data: 25 ottobre 2026. Stato: implementato nel perimetro descritto qui.

## Comportamento e criteri di accettazione

La stessa ricetta deve essere utilizzabile da GUI, API Python/notebook e CLI.
Per N cataloghi deve essere esplicita l'identità delle righe associate; ID
duplicati non devono fondere sorgenti. Le formule non eseguono codice Python.
Un'anteprima non è un risultato completo. Calcolo per blocchi ed esecuzione
raccolta devono produrre gli stessi valori e la stessa provenienza, entro le
tolleranze numeriche documentate. Una ricetta riaperta rifiuta dati cambiati.

## Confini e decisione

- `associations.py`: `AssociationSet`, una riga per oggetto, al massimo una
  riga fisica per catalogo. Collegamenti al riferimento o unione esplicita per
  ID univoci. Geometria e scelta dei candidati rimangono nel matching/allineamento.
- `expressions.py`: compilatore di espressioni in nodi immutabili e valutatore
  vettoriale per blocchi. Riferimenti risolti contro gli schemi, unità dove
  dichiarate, statistiche delegate a `combine_photometry`.
- `combination.py`: ricette JSON versionate, esecuzione, diagnostica,
  provenienza, binding mediante impronte dei dati e scrittura di dataset.
- `gui_combination.py`: costruzione visuale, espressioni storiche e anteprima;
  operazioni lunghe affidate al worker esistente. Nessun algoritmo scientifico
  duplicato nel controller. `run-recipe` è un client della stessa API.

Le associazioni geometriche ambigue sono errori: il motore di combinazione
non sceglie una nuova identità. Nel join geometrico `outer` le sorgenti
secondarie non collegate rimangono distinte. Un'unione transitiva generale
richiederebbe una politica scientifica aggiuntiva e viene rimandata.

La matrice dei collegamenti resta in RAM. Blocchi e target del lavoro numerico
limitano il lavoro temporaneo; l'esportazione per parti non raccoglie l'output.
Questo riusa gli attuali `Catalog`, lettori ed esportatori senza introdurre
prematuramente un secondo motore di matching. In cambio non si può ancora
promettere elaborazione oltre la RAM dei cataloghi di ingresso.

Le ricette complete includono collegamenti e impronte delle tabelle ordinate,
schema, righe originali, unità e coordinate/epoca dichiarate. Il caricamento
non ricalcola silenziosamente le associazioni se una sorgente cambia.
I percorsi delle sorgenti vengono dichiarati esplicitamente; file relativi
sono risolti rispetto alla ricetta. Una ricetta senza sorgenti può essere
eseguita con cataloghi passati esplicitamente all'API.

La compatibilità riguarda il linguaggio standard documentato nella matrice
`analysis/COMPATIBILITA_CATACOMB.md`. Le differenze numeriche rispetto al C
sono dichiarate: non si preservano come default errori mancanti con pesi
eccessivi, clipping asimmetrico o statistiche indefinite presentate come zero.

## Verifica e adozione

Test indipendenti per associazioni, formule, statistiche, unità, domini,
ricette cambiate, esportazioni e cancellazione; controller GUI reali e CLI;
tre cataloghi sintetici da 100k righe; esempio reale 47 Tuc con Gaia/HST
conservati separatamente e colore fra bande HST. Adozione senza modificare
cataloghi di ingresso o sorgenti C. Le API e la GUI fotometrica precedenti
restano disponibili.

## Contesto del progetto

Il workspace non è attualmente un repository Git. Il controllo `git rev-parse`
e il dry-run di `project-context/scripts/bind_memory.py` lo confermano; il
helper rifiuta il binding senza una radice Git. Gli strumenti MegaMemory e
Serena non sono esposti in questa sessione. Nessun database di un altro
progetto è stato aperto o riconfigurato. Il contesto è stato verificato nei
sorgenti e nei rapporti di validazione locali; non è stato scritto in memoria MCP.
