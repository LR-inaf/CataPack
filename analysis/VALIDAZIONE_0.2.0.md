# Validazione CataPack Python 0.2.0

Data: 25 ottobre 2026. Estensione della prima versione: GUI desktop,
adattatori binari, allineamento tramite triangoli e combinazione fotometrica.
I sorgenti legacy e i due cataloghi originali rimangono intatti.

## Funzioni consegnate

| Area | API e comportamento |
|---|---|
| Interfaccia desktop | Quattro schede: cataloghi, associazioni, allineamento, fotometria. Worker separato, annullamento cooperativo, anteprime limitate e salvataggi espliciti. |
| I/O | FITS anche compresso, Parquet e HDF5; selezione HDU/dataset, colonne e blocchi. Metadati incorporati, identità delle righe e maschere preservate. |
| Triangoli | Campione spaziale o per priorità, descrittori invarianti alla similitudine, ipotesi limitate, scala/rotazione/riflessione, raffinamento uno-a-uno. |
| Modelli | Affine e polinomi indipendenti di grado 1–5, normalizzazione, rango, condizionamento, clipping simmetrico, pesi opzionali. Salvataggio/caricamento JSON con centro TAN opzionale. |
| Fotometria | Medie di magnitudini o flussi relativi, pesi da errori positivi, scarto simmetrico, minimo dopo clipping, diagnostica e maschera delle misure usate. |
| Accesso | API, notebook e comandi `match`, `gui`, `convert`, `align`, `combine`. Launcher Windows senza console. |

## Verifiche automatizzate

50 test superati nell'ambiente del progetto. Inclusi:

- tutti i controlli della versione precedente e la coppia sintetica da 100.000
  sorgenti per lato;
- conversioni complete con tipi nullable, interi esatti oltre 2^53, stringhe
  vuote distinte da mancanti, Unicode dove il formato lo supporta e cataloghi vuoti;
- FITS esterno con più HDU e maschere intere; HDF5 esterno strutturato e per colonne;
- rifiuto esplicito di layout incompatibili e protezione degli output esistenti
  anche quando una conversione fallisce;
- triangoli con ordine ignoto, scala, rotazione, riflessione, rumore, stelle
  assenti e outlier; geometrie degeneri e annullamento;
- fit polinomiale con outlier e verifica su punti esclusi dal fit;
- serializzazione del modello e del centro TAN, trasformazione cielo riutilizzabile;
- medie pesate confrontate con risultati analitici, errori mancanti/non positivi,
  clipping su scarti positivi e negativi, minimo successivo allo scarto, dominio flusso;
- comandi CLI di conversione, allineamento e combinazione;
- controller della GUI con widget reali: matching, fotometria e triangoli eseguiti
  tramite worker, con risultati confrontati con valori noti.

La finestra desktop è stata anche aperta e ispezionata con Computer Use, ed è
stato attivato il caricamento dei cataloghi. La UI è stata poi aggiornata per
mantenere visibile la barra di stato e aggiungere le priorità di campionamento.
Le modifiche richiedono di riaprire una finestra già avviata.

Il notebook aggiornato è stato eseguito da Jupyter: 12 celle di codice completate
senza errori. La copia con output è in `analysis/47tuc_crossmatch.executed.ipynb`;
il notebook pubblico in `examples` rimane pulito e rieseguibile.

## Catalogo HUGS intero: conservazione dei dati

Lo script `examples/full_workflow.py` ha salvato e riletto tutte le 204.038 righe
e 37 colonne. `pandas.testing.assert_frame_equal` conferma l'uguaglianza delle
tabelle; è verificata anche l'identità delle righe originali.

| Formato | Dimensione prodotta |
|---|---:|
| FITS | 64.301.760 byte |
| Parquet | circa 18,69 MB |
| HDF5 | circa 70,97 MB |

Le dimensioni comprendono i metadati di questa esecuzione; non sono un confronto
controllato fra tutti i livelli di compressione possibili.

I campi numerici vuoti nel CSV vengono ora riconosciuti come mancanti senza
trasformare l'ID letterale `NA` in un nullo. La prova alla cieca ha evidenziato
questa distinzione perché usa la colonna delle magnitudini anche per campionare.

## Allineamento sui dati reali

### Verifica con coppie geometriche già disponibili

Matching sul cielo a 0,3 arcsec, politica `unique`: 3.494 coppie. Il fit usa
2.620 coppie candidate di training, mantenendone 2.349 dopo clipping. Le 874
coppie rimanenti sono escluse dalla stima e usate come verifica fuori campione.

- Modello di grado 2: rango 6, condizionamento circa 4,81.
- RMS sul training accettato: X 0,00702 arcsec, Y 0,00729 arcsec.
- RMS su tutte le coppie fuori campione: X 0,01811 arcsec, Y 0,02406 arcsec.

Un secondo controllo dei triangoli usa 90 stelle comuni senza fornire ID o
associazioni e riordina deliberatamente il riferimento: 84 coppie recuperate,
con convergenza e RMS circa 0,00836 / 0,00693 arcsec.

### Ricerca sui cataloghi interi senza coppie note

Input: tutte le X/Y HUGS e tutte le RA/Dec CSV proiettate TAN. Priorità di
campionamento esplicite: F606W e Gaia G, usate solo per ordinare le stelle, senza
richiedere che siano la stessa banda o imponendo un offset fotometrico.

- 80 stelle campione, fino a 3.000 ipotesi triangolari.
- Tolleranza nel piano del riferimento: 0,2 arcsec.
- Raffinamento polinomiale di grado 2.
- 5.009 coppie geometriche, convergenza raggiunta.
- RMS sulle coppie finali: X 0,00752 arcsec, Y 0,00778 arcsec.

Queste coppie non sono confrontabili come conteggio con i 3.494 match `unique`:
qui cambiano coordinate trasformate, tolleranza e politica di associazione.
Un numero maggiore non dimostra una maggiore correttezza astrofisica.

## Fotometria

I due cataloghi non contengono osservazioni ripetute nella medesima banda.
Il flusso dimostrativo combina quindi 1.000 coppie di osservazioni F606W
**simulate**, con incertezze note di 0,01 e 0,02 magnitudini, a partire da valori
validi HUGS. Non è stata eseguita una media fra Gaia G e un filtro HST.

Le definizioni statistiche sono dichiarate nel README. Le nuove routine
correggono consapevolmente l'asimmetria del clipping legacy e non attribuiscono
un peso elevato a errori mancanti. Non promettono risultati identici a CataComb.

## Limiti scientifici e operativi

- Nessuna propagazione dei moti propri/epoche. L'epoca delle posizioni CSV resta
  da confermare; le astrometrie HUGS e Gaia non sono indipendenti.
- I residui fuori campione controllano il fit, non certificano completezza o
  contaminazione delle associazioni fisiche.
- I triangoli richiedono sovrapposizione e campioni compatibili, con geometria
  approssimativamente simile prima del raffinamento. Il budget limita il lavoro,
  non garantisce la soluzione per ogni campo.
- Il matching e i candidati rimangono in memoria. FITS serializzati con maschere
  vengono ricostruiti da Astropy prima del batching; HDF5 richiede un layout
  tabellare supportato. Non è un motore distribuito o completamente fuori memoria.
- Restano fuori da questa consegna il mosaico globale, il linguaggio completo
  di espressioni CataComb, l'inversione polinomiale generale e la riproduzione
  letterale dei modelli SAO storici degeneri.

Gli artefatti reali, i modelli e il report numerico sono in `outputs/v02/`.
