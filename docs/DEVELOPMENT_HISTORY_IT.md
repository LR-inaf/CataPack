# Archived development notes (Italian)

Historical development notes; some instructions describe earlier versions or local-only catalogs. Use the root README and offline manual for the current beta.

# CataPack Python — 0.12.0

Prima versione del nuovo motore Python per cataloghi astronomici. Libreria, CLI
e notebook usano la stessa API. Il C originale rimane in `CataPack-2.2.0`, intatto.

## Manuale offline (0.12.0)

Apri **Documentation** nella GUI oppure esegui `catapack docs`. **F1** apre la guida
della scheda o finestra corrente. `catapack docs --list` elenca gli argomenti;
`catapack docs alignment --path` mostra il file HTML senza aprire un browser.
Il manuale inglese è incluso nell'installazione, con ricerca e risorse locali:
non richiede connessione o Sphinx per essere letto. Contiene guida pratica, metodi,
riferimento API/CLI ed esempi sintetici scaricabili Python/Jupyter.

I sorgenti sono in [docs/manual](manual/index.md). Per rigenerare il manuale,
usare Python 3.11+, installare `.[docs]` e avviare `python tools/build_manual.py`;
`--check` verifica che la copia distribuita corrisponda ai sorgenti e alla versione.
Questa versione prepara la documentazione per la valutazione della release 1.0;
non pubblica il pacchetto su PyPI.

## Aiuto contestuale (0.11.1)

Gli hover spiegano le scelte e i prerequisiti del workflow anche sulle etichette
dei campi e sulle schede. In Import, **Profile** descrive quando usare `auto` o
`hugs`; **HDU / dataset** distingue estensioni FITS, percorsi HDF5 e formati per
cui lasciare il campo vuoto. Le etichette con aiuto mostrano il cursore a punto
interrogativo. Nella finestra per grandi cataloghi le spiegazioni sono specifiche
delle operazioni su disco. Un solo tooltip per finestra evita sovrapposizioni
tra contenitori e controlli.

## Matching sul piano comune (0.11.0)

Dopo l'allineamento, **Matching → Auto** usa le coordinate registrate nel piano
spaziale del riferimento: funziona anche pixel→pixel e pixel→cielo senza RA/Dec
nel confronto. Il raggio mostra l'unità reale (pixel, arcsec TAN o altra unità
nativa). **Original sky** resta disponibile per confrontare le posizioni originali;
**Native plane** richiede coordinate già nello stesso sistema. Matching ricalcola
candidati e assegnazioni, non copia soltanto le coppie del fit.

Le nuove API `crossmatch_planar` e `crossmatch_planar_to_disk` conservano identità
e righe originali e sono utilizzabili da script/notebook. La CLI accetta
`match ... --plane --radius 1 --unit pixel` con colonne native o già trasformate,
anche con `--disk`. Residui, highlight, fotometria e Combination usano gli stessi
risultati. Gli hover coprono anche etichette, gruppi e schede Import/Column roles.

## Inizializzazione e valori sentinella (0.10.2)

Per cataloghi con magnitudini mancanti codificate numericamente, **Catalogs →
Column roles → Ignore priority values** permette di escludere esplicitamente tali
valori dal solo campione di inizializzazione. Non modifica dati, righe o fotometria;
lo zero resta valido per default. Le priorità non finite non vengono reinserite
quando il campione contiene poche stelle valide. Gli errori mostrano suggerimenti
sulle priorità e compaiono anche nella scheda Alignment.

Caso verificato NGC6749: priorità `gmag` sul riferimento e `m6061c(6)` sul confronto,
con `0` ignorato per il confronto. Con tolleranza 0.3 arcsec, grado 5, 80 stelle,
triangles/clip: 1.653 coppie, RMS del fit circa 0.0024 arcsec per asse.
Vedi [validazione](../analysis/VALIDAZIONE_0.10.2.md).

## Column roles e aiuto contestuale (0.10.1)

Dopo l'importazione, nella scheda **Catalogs → Column roles**, si assegnano una
sola volta ID opzionale, RA/Dec e unità, X/Y e unità native, riferimento spaziale
per il fit, magnitudine, incertezza e priorità. **Apply column roles** aggiorna
matching, allineamento automatico/manuale e fotometria, invalidando i risultati
precedenti. Le altre schede mostrano un riepilogo delle colonne applicate.
La scelta della proiezione nei grafici non modifica i ruoli. Gli hover spiegano
algoritmi, rejection e il contenuto dei diversi salvataggi/esportazioni.

## Backend 0.10

WCS TAN/SIP con origine pixel esplicita e validazione su stelle escluse dal fit,
registrazione condivisa GUI/CLI/API, triangoli locali con RANSAC e ICP da modello
iniziale. Matching sferico su disco con assegnazioni globali, cache Parquet per righe
selezionate, registrazione con fit QR per blocchi e combinazione CataComb su disco.
La GUI aggiunge **Solve / export WCS…** e **Large catalogs / disk workflow…**.

Vedi [guida ed esempi](BACKEND_0.10.md). I benchmark e i limiti di verifica
sono nel rapporto `analysis/VALIDAZIONE_0.10.0.md`; la matrice Linux/macOS/Windows
è predisposta, ma non costituisce una verifica già eseguita sui sistemi remoti.

## Stato effettivo

Implementati: API Python, GUI desktop, lettura/scrittura CSV, TSV, FITS,
Parquet e HDF5, profilo HUGS, lettura per colonne e blocchi, matching sferico,
allineamento mediante triangoli, modelli di lastra polinomiali, proiezione TAN,
combinazione fotometrica, risultati strutturati ed esportazione. La GUI include
mappe interattive, coppie manuali, diagnostica grafica dei residui e temi chiaro/scuro.
La versione 0.5 porta la GUI in inglese, con anteprime distinte dei due input,
un campo sovrapposto a livelli, navigazione diretta del mouse, aspect dei residui
e descrizioni contestuali. Le preferenze italiane precedenti sono migrate alla lettura.
La 0.5.1 sposta le impostazioni di Catalogs e Fields & pairs in colonne laterali
scorrevoli, lasciando circa il 70% della larghezza iniziale a tabelle e grafico.
La 0.9 aggiunge l'ispezione condivisa delle coppie da Matching e Alignment,
con highlight nei campi e nei quattro grafici dei residui, riepiloghi compatti
e grafici centrati anche in aspect equal. I valori mostrati hanno risoluzione
di un microarcsec (o migliore nelle unita angolari native) e un millipixel.
La 0.8 inizializza gli allineamenti su colonne celesti dichiarate da coppie
sferiche univoche, corregge la visualizzazione dell'output celeste non TAN
e mostra un solo grafico dei residui per volta, selezionabile in alto.
La 0.7 riconosce separatori e intestazioni dal contenuto del testo, offre
**Import setup / preview...**, conserva le colonne con nomi duplicati
rinominandole e aggiunge **Aspect: equal/auto** in Fields & pairs.
La 0.6 separa l'importazione dai ruoli delle colonne: ID e coordinate si
scelgono sui dati caricati, con indici locali automatici quando manca un ID.
La versione 0.4 aggiunge combinazione di N cataloghi, ricette JSON verificabili,
costruttore grafico delle colonne, espressioni CataComb e calcolo/esportazione
per blocchi. La stessa ricetta funziona in GUI, CLI, script e notebook.

Non ancora implementati: propagazione delle epoche/moti propri, aggiustamento
globale dei mosaici, tutti i modelli SAO del legacy. Il matching su disco è disponibile con API esplicita;
la calibrazione WCS standard usa un insieme di stelle di calibrazione residente.
Il linguaggio standard di CataComb è ora supportato nel perimetro indicato in
[COMPATIBILITA_CATACOMB.md](../analysis/COMPATIBILITA_CATACOMB.md); non viene promessa
una replica numerica dei difetti storici o di ogni opzione del vecchio eseguibile.
I triangoli assumono un allineamento iniziale approssimabile
con una similitudine; il fit affine/polinomiale lo raffina.

## Combinazione di cataloghi e ricette (0.4)

Nella scheda **Combination** (GUI in inglese):

1. Caricare i cataloghi ed eseguire matching o allineamento; `a` indica il
   riferimento e `b` il confronto. In alternativa scegliere **Explicit IDs**,
   soltanto quando gli ID hanno lo stesso significato e sono univoci nei file.
2. Scegliere `reference` (tutte le righe di a), `common` (presenti in tutti) o
   `outer` (include anche le sorgenti non collegate). **Add catalog…**
   permette di estendere la combinazione ad altri file, collegandoli ad a.
   Il collegamento celeste usa raggio/politica della scheda Associazioni.
   Coppie molti-a-molti devono essere risolte prima della combinazione.
3. Costruire colonne nominate: copia, primo valore valido, medie, dispersioni,
   colori o fotometria. Le colonne si indicano come `a.nome`, `b.nome`, ecc.
   La scheda **CataComb** importa espressioni separate da `;`.
   **Output columns** permette di selezionare/modificare/rimuovere le definizioni.
   Il modulo di costruzione scorre verticalmente sui monitor meno alti.
4. Aggiungere eventualmente un filtro, per esempio `IN2` oppure
   `b.F606W_mag < 20`. Il filtro opera sulle colonne di ingresso, non sugli
   alias delle colonne appena calcolate.
5. **Preview** esamina soltanto i primi 500 oggetti; **Calculate all** crea il
   risultato completo. La tabella mostra fino a 150 righe. Un'anteprima non è
   esportabile come risultato completo.
6. **Save recipe…** registra definizioni, associazioni e impronte delle sorgenti.
   **Open recipe…** riapre i file e verifica che dati, ordine, unità ed epoche
   corrispondano. Le scelte di associazione di una ricetta caricata sono bloccate:
   **Use current catalogs** consente di costruirne di nuove.
7. **Export blocks…** calcola e scrive parti Parquet in una nuova cartella
   con manifesto, senza raccogliere tutto l'output in RAM. La cartella appare
   soltanto dopo il completamento; gli output esistenti sono protetti.

Le medie fotometriche richiedono dichiarazione di banda/sistema confrontabili;
non si inferiscono conversioni fra Gaia G e bande HST. Errori formali pesati
presuppongono misure indipendenti. Non viene stimata una covarianza fra cataloghi.

### API Python e notebook

```python
from catapack import AssociationSet, CombinationRecipe

# match è il MatchResult già calcolato tra gaia e hugs.
objects = AssociationSet.from_links(
    {"a": gaia, "b": hugs}, {"b": match}, reference="a", join="common"
)
recipe = CombinationRecipe([
    {"name": "G", "expression": "a.phot_g_mean_mag", "unit": "mag"},
    {"name": "F606W", "expression": "b.F606W_mag", "unit": "mag"},
    {"name": "F814W", "expression": "b.F814W_mag", "unit": "mag"},
    {"name": "colore_HST", "expression": "b.F606W_mag-b.F814W_mag", "unit": "mag"},
])
result = recipe.execute(objects, batch_size=1000, working_memory_mb=32)
display(result.table.head())  # in Jupyter; usare print(...) in uno script
result.write("combinato.parquet")

# Esporta senza raccogliere l'intero risultato (directory nuova).
recipe.write_dataset(objects, "combinato_a_blocchi", batch_size=1000)
```

Per N cataloghi `from_links` accetta un collegamento riferimento/secondario
per ciascun alias; `from_ids` è disponibile per unioni esplicite tramite ID
univoci. Nel join geometrico `outer`, sorgenti secondarie non collegate ad a
rimangono oggetti separati: non si suppone che siano la stessa stella.
L'ID di uscita `object_id` identifica una riga di associazione; gli ID e le righe
originali sono sempre conservati in `a.__id`, `a.__row`, ecc.

`CombinationRecipe.from_catacomb("ID; AVE(mag_[1-3]); WAVE(mag:err)")`
usa lo stesso motore. Le statistiche possono produrre colonne diagnostiche:
misure iniziali/usate/scartate, errori invalidi, dispersione, errore e maschera
delle singole misure usate. Non si propaga automaticamente l'errore di una
formula generica, per esempio di un colore.

Esempio completo con ricette riapribili e sorgenti dichiarate:
[examples/combination_recipes.py](examples/combination_recipes.py).
Per Jupyter: [examples/combination_recipes.ipynb](examples/combination_recipes.ipynb).
Eseguire dalla radice `python examples/combination_recipes.py --real` usando
una cartella di output nuova se `outputs/v04` esiste già.

### CLI delle ricette

```powershell
.\.venv\Scripts\python.exe -m catapack run-recipe outputs/v04/47tuc_recipe.json --inspect
.\.venv\Scripts\python.exe -m catapack run-recipe outputs/v04/47tuc_recipe.json combinato.parquet --batch-size 1000
.\.venv\Scripts\python.exe -m catapack run-recipe outputs/v04/47tuc_recipe.json nuovi_blocchi --stream --working-memory-mb 32
```

`--expression`, `--names` e `--selection` permettono di cambiare le formule
senza ricostruire i collegamenti. I percorsi relativi delle sorgenti si risolvono
rispetto al file della ricetta. Ricette con sole definizioni o dati creati in
memoria possono essere riutilizzate passando esplicitamente i cataloghi all'API.

### Memoria: perimetro effettivo

`iter_batches` e `write_dataset` limitano gli array temporanei e permettono di
non accumulare il risultato. **Cataloghi e indice delle associazioni restano
in RAM**, e il caricamento di una ricetta completa rilegge i cataloghi.
`working_memory_mb` è un obiettivo stimato per il lavoro numerico, non un limite
rigido del processo: stringhe, librerie, allocatore e dati residenti sono distinti.
`execute` raccoglie l'intero risultato in memoria. Il piano `inspect` elenca
colonne necessarie e stima dei dati residenti; non introduce ancora un lettore
selettivo per la riapertura delle ricette o un matching su disco.

## Installazione

Python >= 3.10. In un ambiente virtuale:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[binary,dev]"
```

Per gli esempi Jupyter selezionare il Python dell'ambiente `.venv` come kernel.
L'ambiente locale preparato durante lo sviluppo è già installato.

## API per script e notebook

```python
from pathlib import Path
from astropy import units as u
import catapack as cp

root = Path(".")  # Cartella che contiene i due cataloghi.
gaia = cp.read_catalog(
    root / "47Tuc_200.csv",
    id_column="source_id",
    sky=cp.SkyColumns("ra", "dec", frame="icrs"),
)
hugs = cp.read_catalog(
    root / "hugs_cat.txt",
    profile="hugs",
    sky=cp.SkyColumns("ra", "dec", frame="icrs", epoch="J2015.0"),
)

result = cp.crossmatch(gaia, hugs, radius=0.3 * u.arcsec)
result.summary()
result.matches                 # Solo le associazioni accettate.
result.candidates              # Tutti i candidati e la decisione.
result.unmatched_left          # Righe senza associazione accettata e motivo.
combined = result.joined()     # Colonne originali, unite per riga e non per ID.
result.write("outputs/47tuc")  # Scrittura esplicita; protegge file già presenti.
```

**Interpretazione scientifica:** in questo esempio ICRS è una dichiarazione
esplicita del chiamante. La provenienza/epoca delle posizioni CSV deve essere
confermata; `epoch=2000` e i moti propri del target non vengono applicati alle
sorgenti. Le coordinate sono confrontate come fornite, senza correzione d'epoca.
Il raggio 0,3 arcsec è esplorativo. L'elenco di match non è una verità validata.
Non è applicato alcun confronto fotometrico tra Gaia G e filtri HST differenti.

### Politiche di associazione

- `unique` (default): accetta una coppia soltanto se entrambi gli oggetti hanno
  esattamente un candidato nel raggio. Le alternative ambigue restano visibili.
- `greedy`: ordina per separazione e assegna ciascuna riga al massimo una volta.
  Le parità usano le righe originali per un risultato deterministico. Non trova
  necessariamente l'assegnazione globale migliore.
- `all`: accetta tutti i candidati; può produrre relazioni molti-a-molti.

Le separazioni sono distanze di cerchio massimo sulla sfera: il passaggio RA
360°/0° e le regioni polari sono gestiti senza una proiezione piana locale.

### Cataloghi, metadati e I/O

`Catalog.from_dataframe(df, id_column=..., sky=...)` consente di partire da dati
già disponibili nello script. Gli ID esterni sono stringhe esatte e possono
ripetersi. La chiave di una riga è `(source_id, source_rows[i])`, dove la seconda
parte è la riga dati originale a base zero, escluse le intestazioni. Usare
`catalog.take(indices)` per filtrare o riordinare preservando questa identità.

Dalla 0.6 l'import non richiede ID o coordinate. Nella GUI usare **Load catalogs**,
ispezionare le anteprime, poi **Choose columns...** per assegnare ID e RA/Dec
anche ai cataloghi aggiuntivi della combinazione. Lasciare l'ID vuoto per usare
un indice locale a base zero; lasciare entrambe le coordinate vuote per dati
senza astrometria celeste. Cambiare ruoli azzera i risultati precedenti.

Anche da Python si possono assegnare i ruoli dopo l'import:

```python
catalog = cp.read_catalog("stars.csv")
catalog = catalog.with_columns(sky=cp.SkyColumns("ra", "dec", "icrs"))
# Facoltativo, solo se esiste un identificativo astronomico adatto:
catalog = catalog.with_columns(id_column="source_id")
```

Gli indici locali sono rappresentati da `source_rows` interi e da una colonna ID
interna esatta; non consentono unioni tra cataloghi tramite **Explicit IDs**.
Restano disponibili matching spaziale e associazioni esplicite di righe.
I CSV/TSV caricati senza ID conservano il testo originale delle colonne,
per non perdere zeri iniziali o arrotondare ID grandi scelti successivamente.
Le operazioni numeriche convertono le colonne di misura su richiesta; per
notebook si puo usare anche `pd.to_numeric`. Le letture con ID esplicito
mantengono l'inferenza dei tipi precedente (`preserve_text=True` la disabilita).
I campi vuoti diventano mancanti, mentre identificativi letterali come `NA`
restano stringhe esatte. Il testo viene riconosciuto dal contenuto anche con
estensioni non standard: virgola, tab, punto e virgola, pipe e whitespace.
**Import setup / preview...** mostra un campione e permette di correggere
separatore e presenza dell'intestazione prima di caricare tutto.
Il riconoscimento dell'intestazione e euristico: verificare soprattutto file
senza header con prime righe tutte testuali. Senza intestazione vengono creati
nomi `column_1`, `column_2`, ecc. In Python usare `header=False`, oppure
`names=[...]` per uno schema esplicito; `header=True` forza la prima riga come
nomi e `delimiter=";"` forza un separatore. `preview_catalog(path, limit=10)`
restituisce metadati e un DataFrame `preview` limitato al campione.

I nomi duplicati ricevono suffissi univoci, ad esempio `SOURCE_ID__2`, senza
sovrascrivere nomi gia presenti o eliminare dati. Nomi vuoti e duplicati sono
registrati in `metadata["column_name_mapping"]` con posizione, nome originale
e nome finale; la GUI mostra avvisi e rinomine nell'anteprima. Le ricette
conservano le impostazioni di parsing.

Il profilo `hugs`
conserva l'intestazione e maschera per colonna le sentinelle delle magnitudini,
degli RMS e della probabilità di appartenenza. Non elimina duplicati o sorgenti
sature. Gli RMS zero rimangono zero, senza attribuire loro un peso infinito.

```python
source = cp.open_catalog("47Tuc_200.csv", id_column="source_id")
source.inspect()             # Schema e provenienza, senza scansione completa.
source.inspect(scan=True)    # Conta anche righe e ID ripetuti.
for batch in source.iter_batches(batch_size=20_000, columns=["source_id", "ra", "dec"]):
    process(batch)           # Una funzione definita dal chiamante.
```

`read_catalog(..., columns=[...])` carica solo le colonne richieste, che devono
includere l'ID e le coordinate se dichiarate. `read()` carica la selezione in
memoria. Le colonne numeriche delle coordinate devono essere numeri decimali;
le unità sono dichiarabili separatamente tramite `ra_unit` e `dec_unit`.
Le stringhe sessagesimali richiedono una conversione esplicita prima del matching.

`write_catalog(catalog, "file.csv")` o `.tsv` produce una tabella e un sidecar
`file.csv.catapack.json` per metadati, valori mancanti e identità. Usare
`read_export("file.csv")` per ricostruire il catalogo. Conservare insieme i due
file; la sola tabella testuale non preserva tutti i metadati scientifici.

FITS, Parquet e HDF5 salvano i metadati **dentro lo stesso file**, senza sidecar.
`read_export` ricostruisce anche ID, maschere, unità e righe originali.

```python
cp.write_catalog(hugs, "hugs.parquet")
restored = cp.read_export("hugs.parquet")
source = cp.open_catalog("hugs.parquet")
for batch in source.iter_batches(batch_size=20_000, columns=["id", "ra", "dec"]):
    pass
```

FITS esterni: `read_catalog("stars.fits", id_column="ID", hdu="STARS")`.
Quando esistono più tabelle, l'HDU deve essere esplicita. Sono supportate
colonne scalari e file `.fits.gz`; le colonne vettoriali richiedono una
conversione/scelta esplicita. Le stringhe FITS sono ASCII: per Unicode usare
Parquet o HDF5. Le maschere dei nostri FITS usano la serializzazione Astropy
`data_mask`, che aggiunge colonne di supporto: lettori diversi devono conoscerla.
La lettura dei nostri FITS con maschere ricostruisce la tabella con Astropy prima
di dividerla in blocchi; non garantisce memoria costante. I FITS standard
non serializzati vengono invece suddivisi prima della conversione in DataFrame.

HDF5 esterni: `read_catalog("stars.h5", id_column="id", dataset="/stars")`.
Il percorso è obbligatorio salvo per i file esportati da CataPack. Sono
supportati dataset strutturati 1D, gruppi di colonne scalari di uguale lunghezza
e matrici 2D con `names=[...]`. Gli ID devono avere un tipo esatto; una matrice
interamente float non viene accettata come origine di ID potenzialmente arrotondati.
I contenitori pandas/PyTables e strutture arbitrarie annidate non sono decodificati
automaticamente. Parquet supporta attualmente singoli file, non directory dataset.

### Allineamento e modelli di lastra

```python
reference_xy, plane = cp.project_sky(gaia)  # TAN in arcsec; centro esplicito opzionale.
alignment = cp.align(
    hugs.table[["x", "y"]].to_numpy(float), reference_xy,
    tolerance=0.2, degree=2, unit="arcsec", max_stars=80, max_trials=3000,
    moving_priority=hugs.table.F606W_mag.to_numpy(float, na_value=float("nan")),
    reference_priority=gaia.table.phot_g_mean_mag.to_numpy(float, na_value=float("nan")),
)
alignment.summary()
alignment.pairs
alignment.model.reference_plane = plane  # Conserva il centro TAN nel modello.
alignment.model.save("plate.json")
model = cp.PlateTransform.load("plate.json")
transformed = cp.transform(hugs, model)  # Aggiunge x_aligned/y_aligned; non altera hugs.
ra_dec = model.apply_sky(hugs.table[["x", "y"]].to_numpy(float))
```

I triangoli descrivono rapporti dei lati, selezionano ipotesi entro un budget
e supportano scala, rotazione e riflessione. Il campione viene scelto per
priorità esplicita (valori minori prima) o con selezione spaziale deterministica.
Priorità di luminosità in bande diverse sono solo un criterio di campionamento:
non impongono uguaglianza o un offset tra le magnitudini.

Il raffinamento associa per vicinanza uno-a-uno e calcola un modello affine o
polinomiale di grado 1–5. `fit_transform(moving_pairs, reference_pairs, ...)`
permette invece di partire da coppie note, con errori isotropi opzionali.
Coordinate normalizzate e controllo del rango evitano basi degeneri; i risultati
includono residui, maschera inlier e condizionamento. La convergenza non è
garantita su campi non sovrapposti, molto deformati o con campioni incompatibili.
L'unità dichiarata riguarda il piano di riferimento; non viene inferita dai numeri.
Il modello JSON è nel formato CataPack, non una dichiarazione FITS SIP.

### Allineamento da stelle riconosciute dall'utente

```python
controls = cp.ControlPairs()
moving_xy = hugs.table[["x", "y"]].to_numpy(float)
# Ogni coppia è (indice posizionale nel riferimento, indice nel confronto).
controls.add(12, 450)
controls.add(91, 37)
controls.add(208, 1002)

manual = cp.align_from_pairs(moving_xy, reference_xy, controls, unit="arcsec")
manual.summary()
# Opzionale: aggiungi altre stelle vicine dopo il fit iniziale.
refined = cp.align_from_pairs(moving_xy, reference_xy, controls,
                             refine=True, tolerance=0.2, unit="arcsec")
```

Questi indici sono esempi: le stelle corrispondenti devono essere scelte per i
cataloghi effettivi. Tre coppie non collineari determinano una trasformazione
affine, ma non lasciano gradi di libertà per verificarla. Preferire più stelle
ben distribuite e controllare i residui su altre sorgenti. Gradi superiori
richiedono più coppie indipendenti (6 per grado 2, 10 per grado 3).

Il raffinamento non riassegna le coppie confermate e non le scarta in silenzio:
se una risulta incompatibile con il fit robusto, richiede di rivedere i controlli.
`controls.save(path, reference_catalog, moving_catalog)` salva le identità delle
righe originali; `ControlPairs.load(...)` verifica sorgenti, modifiche del file,
righe e ID. Funziona anche con ID ripetuti e cataloghi riordinati tramite `take`.

### Combinazione fotometrica

```python
photometry = cp.combine_photometry(
    [[15.00, 15.04, 14.98], [16.1, float("nan"), 16.0]],
    errors=[[0.02, 0.03, 0.02], [0.04, 0.04, 0.05]],
    space="flux", sigma=3, min_count=2,
)
photometry.table
photometry.used_mask
```

Le righe sono oggetti, le colonne sono misure ripetute confrontabili. La media
può avvenire direttamente in magnitudine o passando al flusso relativo. Il
risultato distingue valore, errore della media, dispersione, chi-quadro, misure
usate/scartate e validità. Gli errori forniti devono essere positivi e finiti;
quelli mancanti, nulli o negativi vengono esclusi, oppure generano un errore
esplicito con `invalid_errors="error"`. Non si usa una soglia artificiale che
attribuisca un peso enorme a una misura priva di errore.

Clipping simmetrico: prima centratura sulla mediana, poi sulla media corrente;
senza errori si usa MAD inizialmente e deviazione standard nelle iterazioni
successive; con errori la soglia usa le incertezze individuali. `sigma=None`
disabilita lo scarto. Il minimo viene controllato dopo il clipping. L'errore
pesato è propagato dai pesi e non viene riscalato automaticamente per chi-quadro;
per la media in flusso la conversione di errore e dispersione è al primo ordine.
Non vengono inferite calibrazioni di banda, colore o estinzione.

`combine_matched_photometry(result, left_column=..., right_column=...,
left_error=..., right_error=..., ...)` combina le coppie accettate senza unioni
per ID. Non usare Gaia G e F606W come se fossero la stessa banda. L'esempio
completo dimostra la combinazione con osservazioni ripetute **simulate**, perché
i due cataloghi forniti non contengono misure ripetute nella medesima banda.

### Memoria, avanzamento ed errori

Il motore usa un indice spaziale 3D e interroga il catalogo sinistro a blocchi.
Non alloca la matrice di tutte le distanze. Cataloghi, indice e candidati restano
in memoria: questa versione non è un elaboratore fuori memoria.

`max_candidates` (default un milione) limita preventivamente le coppie da
materializzare; un raggio troppo ampio produce `CandidateLimitError`.
Coordinate non valide causano un errore, oppure vengono riportate tra gli
esclusi con `invalid="exclude"`.

`progress(completed, total)` e `cancel()` sono callback opzionali. La libreria
non stampa, non apre finestre e non termina l'interprete. Gli errori previsti
derivano da `CataPackError`; un annullamento produce `CancelledError`.

## Esempio completo e CLI

La GUI si avvia con un doppio clic su `Lancia_CataPack.pyw`, oppure:

```powershell
.\.venv\Scripts\python.exe -m catapack gui --demo
```

Le sette schede consentono caricamento/conversione, visualizzazione e coppie manuali,
associazione sul cielo, allineamento, residui e combinazione fotometrica. I calcoli avvengono su un worker per
mantenere la finestra utilizzabile. Il matching e l'allineamento verificano
l'annullamento durante il lavoro; la lettura file si interrompe tra i cataloghi.
Le anteprime mostrano al massimo 150 righe, le esportazioni tutti i risultati.
La fotometria richiede di dichiarare che le colonne siano confrontabili.
La GUI interpreta RA/Dec in gradi ICRS; per altre unità usare l'API esplicita.
Richiede Tkinter/Tcl/Tk, già disponibile nell'ambiente Windows di questo progetto.
Una finestra già aperta va riavviata per usare una nuova versione.

**Catalogs:** due anteprime etichettate mostrano separatamente i primi 150
record di riferimento e confronto, impilate nell'area principale a destra e
con scorrimento indipendente. Importazione ed esportazione sono nella colonna
laterale sinistra; `Load catalogs` resta sempre visibile in fondo. La vecchia
tabella non etichettata mostrava soltanto il riferimento. Le anteprime non
modificano o filtrano i dati usati nei calcoli.

**Fields & pairs:** un unico grafico mostra il riferimento con cerchi pieni e
il confronto con triangoli vuoti. Impostazioni di visualizzazione, input del fit,
coppie e parametri manuali sono impilati nella colonna sinistra scorrevole;
`Align from pairs` resta visibile in fondo. Il grafico usa l'altezza disponibile
senza righe di impostazioni sovrapposte. Il divisore verticale permette di
regolare la larghezza della colonna; rotella e focus da tastiera aiutano a
raggiungere i controlli senza modificare lo zoom del grafico.
`Reference`, `Comparison` e `Pairs` controllano
livelli indipendenti. `Pairs from` sceglie controlli manuali, matching accettato
o coppie del fit. Le coppie compaiono come collegamenti e piccoli segni sul
riferimento; al massimo 3.000 collegamenti nella regione visibile, senza
modificare le associazioni. `Apply alignment` usa le coordinate trasformate
quando il modello è compatibile con il piano del riferimento visualizzato.

`Display` sceglie il piano comune: RA/Dec, TAN o colonne native. I due gruppi
`fit inputs` configurano invece le coordinate del fit. Così è possibile vedere
entrambi i cataloghi in RA/Dec ma fittare pixel→TAN. RA viene resa continua
attorno allo stesso centro e la direzione verso sinistra è facoltativa.
Coordinate incompatibili non vengono sovrapposte: prima dell'allineamento un
confronto senza coordinate nel piano comune resta nascosto con una spiegazione.
Le posizioni native non registrate sono dichiarate come tali.

Navigazione in **Fields & pairs** e **Residuals**, senza barra di navigazione:
trascinamento sinistro per zoom rettangolare; rotella per zoom centrato sul
cursore; trascinamento destro per pan; doppio clic per ripristinare il pannello,
oppure Home per ripristinare tutte le viste. Il limite di punti riguarda solo
il disegno; lo zoom recupera le sorgenti dai cataloghi completi. La GUI mantiene
comunque i dati in RAM.

Per allineare manualmente:

1. Caricare entrambi i cataloghi e aprire **Fields & pairs**.
2. Scegliere i piani. Per HUGS→cielo: riferimento RA/Dec o TAN, confronto Colonne
   X/Y (`Columns`). Scegliere separatamente il piano comune in `Display`.
3. Attivare **Enable manual selection**, scegliere il catalogo attivo e fare
   clic breve sulla stella. Il catalogo attivo passa automaticamente al partner.
   Un trascinamento continua a fare zoom. Solo sorgenti disegnate di livelli
   visibili sono selezionabili. Se manca un piano comune, **Add by ID…** consente
   di confermare una coppia nota mediante ID esatto o `row:N`, riga originale
   dei dati a base uno; ID ripetuti richiedono la riga. `id:` forza un ID letterale.
4. Scegliere il grado ed eventualmente **Refine with other stars**, indicando
   la tolleranza nelle unità del riferimento. Premere **Align from pairs**.
5. Controllare sovrapposizione e **Residuals**; usare la scheda Alignment per
   salvare modello e catalogo trasformato. Salvare anche le coppie per riprenderle.

Le coppie vengono mantenute passando fra i piani dello stesso catalogo, ma
azzerate caricando nuovi cataloghi. Le righe mostrate all'utente sono numerate
da 1; quelle dell'API e dei file di provenienza restano a base zero. Le viste e
i parametri di fit accompagnano le coppie salvate dalla GUI.

**Residuals:** scegliere tra modello(confronto)−riferimento dopo l'allineamento,
oppure confronto−riferimento nel matching sul cielo senza fit. Il selettore
**Plot** mostra uno dei quattro grafici a tutta area: **Residual vectors**,
**Residual distribution**, **Histograms**, **Residuals across the field**.
Il fattore delle frecce è esplicito e non altera statistiche o valori esportati.
Statistiche e istogrammi usano tutte le coppie finite; il disegno dei vettori è
limitato a 2.000 e gli scatter a 50.000. Si può esportare la figura in PNG/PDF/SVG.
`Aspect` si applica al grafico attivo: `auto` riempie lo spazio, `equal` usa
la stessa spaziatura per un'unita X e Y. Per istogrammi e trend con assi di
unita diverse, auto e generalmente piu leggibile. Il fattore delle frecce si
applica solo alla vista vettoriale. Selettore del grafico e aspect vengono
salvati nelle preferenze; l'esportazione contiene il grafico visibile.

Anche **Fields & pairs** offre `Aspect: equal/auto`. La scelta conserva lo zoom
e i dati: equal usa unita numeriche degli assi con la stessa spaziatura,
auto riempie l'area del grafico. In RA/Dec equal confronta gradi RA e gradi Dec;
per la geometria sul piano tangente scegliere TAN.

**Appearance:** il selettore in alto passa fra Dark e Light, includendo grafici
e tabelle. I campi di input mostrano una breve spiegazione dopo una pausa del
puntatore; le descrizioni scompaiono uscendo dal controllo o iniziando un clic.
Limite dei punti, dimensione dei simboli, aspect di Fields & pairs e dei residui,
orientazione RA e tema vengono salvati nel file locale `.catapack-ui.json`
quando cambia il tema o si chiude la finestra. Le preferenze non modificano i
cataloghi o i parametri scientifici. I dialoghi nativi del sistema operativo
mantengono il proprio aspetto.

```powershell
.\.venv\Scripts\python.exe examples/match_47tuc.py --output outputs/47tuc
```

Il notebook è `examples/47tuc_crossmatch.ipynb`; usa soltanto API già implementate.

```powershell
.\.venv\Scripts\python.exe -m catapack match 47Tuc_200.csv hugs_cat.txt --left-id source_id --right-id id --right-profile hugs --right-epoch J2015.0 --frame icrs --radius-arcsec 0.3 --output outputs/cli
```

I risultati esportati comprendono candidati, match, righe non associate su
entrambi i lati e un manifesto JSON con parametri, unità e provenienza.

Altri comandi:

```powershell
python -m catapack convert hugs_cat.txt hugs.parquet --profile hugs
python -m catapack align hugs.parquet 47Tuc_200.csv --reference-id source_id --reference-x ra --reference-y dec --reference-sky --moving-priority F606W_mag --reference-priority phot_g_mean_mag --tolerance 0.2 --degree 2 --output aligned.parquet --model plate.json --pairs plate-pairs.csv
python -m catapack combine repeats.parquet combined.fits --columns mag1 mag2 mag3 --errors err1 err2 err3 --space flux --min-count 2
```

Flusso riproducibile sui cataloghi interi, con conversioni, triangoli e verifica
del fit fuori campione: `python examples/full_workflow.py`. Scrive in `outputs/v02`.

## Verifica

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Le prove sintetiche confrontano le distanze con Astropy, verificano wrap di RA,
poli, ambiguità, parità, ID ripetuti, input vuoti, limiti di memoria, unità e
conservazione dei dati. Il test `integration` usa tutti i record dei due file
forniti e viene saltato quando questi file non sono disponibili. I cataloghi
scientifici non sono inclusi nel pacchetto distribuibile.

### Inizializzazione dell'allineamento celeste (0.8)

Nella scheda Alignment, **Align catalogs** usa coppie sferiche univoche quando
le colonne di confronto selezionate sono RA/Dec dichiarate e il riferimento
e TAN oppure le proprie RA/Dec dichiarate. Il raggio iniziale e quello della
scheda Matching, espresso in arcsec. Servono almeno sei coppie; le priorita
fotometriche non intervengono in questo percorso. Non si applicano correzioni
di epoca. In mancanza di coppie sufficienti, verificare ruoli/unita/epoche e
raggio; i dati nativi X/Y continuano a usare i triangoli.

La tolleranza del raffinamento e in arcsec con TAN; altrimenti e nelle unita
delle colonne del riferimento (gradi per RA/Dec in gradi, non pixel).
Il metodo di inizializzazione compare nel risultato. Per API/script,
`align(..., initial_pairs=...)` accetta coppie intere `(moving_index, reference_index)`
univoche a base zero: inizializzano un modello affine robusto, poi il normale
raffinamento. Non sono controlli manuali obbligatori.

I valori zero o altre sentinelle di una colonna priorita non sono mascherati
automaticamente: zero puo essere un valore valido. Nel percorso a triangoli
la priorita crescente puo selezionare un campione concentrato e inadatto;
controllare campione, copertura e significato dei valori. `converged` indica
stabilita dell'iterazione, non validazione astrometrica. Per polinomi di grado
superiore a uno la GUI conta le stelle fuori dall'inviluppo convesso delle
coppie: i residui del fit non ne validano l'extrapolazione. Preferire un modello
di ordine minimo adeguato. Il percorso automatico su RA grezza che attraversa
0/360 gradi richiede le viste di fit TAN in Fields & pairs.

### Ispezione condivisa delle coppie (0.9)

Selezionare una riga in **Matching** o **Alignment**: Fields & pairs evidenzia
le due stelle con contorni distinti e un collegamento; Residuals evidenzia il
vettore, il punto nella dispersione, le due posizioni sull'istogramma o il punto
nel trend radiale. Un riquadro riporta ID e separazione/residui con il contesto
esplicito. Gli highlight non dipendono dai limiti di campionamento del disegno.
La selezione usa indici di riga posizionali, quindi supporta ID duplicati,
cataloghi filtrati e riordinati. Se necessario il grafico porta la selezione
in vista conservando lo zoom dove possibile; switching e temi la mantengono.

La tabella Matching mostra anche candidati non accettati. Si possono ispezionare,
ma sono etichettati ed esclusi dalle statistiche. Anche senza coppie accettate
si puo vedere il candidato: N=0, nessun RMS inventato; il trend radiale segnala
che manca un centro delle coppie accettate. Se una coppia non appartiene a un
allineamento scelto successivamente, il riquadro lo indica senza generare un
residuo del modello. **Clear highlight** elimina la selezione; ricaricamento,
nuovi risultati e cambio dei ruoli delle colonne la azzerano.

I riepiloghi e i riquadri arrotondano solo la presentazione: 0.000001 arcsec,
0.001 pixel, risoluzione equivalente o migliore in gradi/radianti/hourangle.
Gli ID restano testo esatto (riquadri con abbreviazione per ID molto lunghi),
mentre dati, calcoli ed esportazioni tabulari mantengono la precisione originale.
Le spiegazioni dei riepiloghi sono disponibili passando il mouse. Gli export
dei grafici includono l'eventuale highlight visibile.
