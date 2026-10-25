# I tre sviluppi successivi: significato e percorso proposto

**Aggiornamento del 25 ottobre 2026:** le decisioni e l'ordine di lavoro rivisti
dopo il confronto su GaiaHub, memoria e CataComb sono descritti in
[PIANO_EVOLUZIONE.md](PIANO_EVOLUZIONE.md). Quel piano aggiorna le proposte e
l'ordine suggerito qui sotto. Nessuna misura di moto proprio è attualmente
implementata nella suite.

Questo documento riguarda attività future, distinte dalle mappe, dai residui e
dall'allineamento manuale introdotti nella versione 0.3. Non descrive funzioni
già implementate.

## 1. Epoche delle posizioni e moti propri

La posizione di una stella cambia nel tempo. Due cataloghi possono misurare
correttamente la stessa stella ma riportare coordinate differenti perché si
riferiscono a date diverse. Un moto proprio di 10 millisecondi d'arco/anno,
su 15 anni, corrisponde a uno spostamento di 0,15 arcsec: confrontabile con i
raggi di associazione che stiamo usando.

Sistema di riferimento, equinozio ed epoca delle posizioni sono informazioni
distinte. La dicitura J2000 non dimostra che le posizioni siano state misurate
o propagate all'anno 2000. Nel file HUGS l'intestazione parla esplicitamente di
epoca 2015.0; il significato della colonna `epoch` nel CSV va ancora confermato.

### Implementazione proposta

1. Estendere lo schema delle coordinate con tempo delle posizioni, unità e
   colonne di moto proprio per singola sorgente. Distinguere `pm_ra_cosdec`
   da un moto in RA senza il fattore cos(Dec). Aggiungere parallasse/distanza e
   velocità radiale solo quando disponibili e con significato accertato.
2. Introdurre una funzione API, per esempio `propagate_positions(catalog,
   target_epoch=...)`, basata su `SkyCoord.apply_space_motion` e `Time` di Astropy.
   Mantenere le coordinate originali e creare colonne derivate con provenienza.
3. Nella GUI offrire un'epoca comune e un'anteprima degli spostamenti. Consentire
   il confronto fra risultati prima/dopo propagazione. Le colonne `target_pm_*`
   del CSV non devono essere applicate automaticamente alle singole stelle.
4. Gestire esplicitamente l'assenza di moti propri: errore, esclusione o confronto
   senza propagazione con flag. Nessuna correzione inventata. Un eventuale moto
   collettivo dell'ammasso sarebbe una modalità separata, dichiarata e limitata.
5. Aggiungere la propagazione delle incertezze/covarianze con una procedura
   verificata, senza assumere che Astropy la esegua automaticamente. Errori di
   misura e incertezza del moto influiscono sul raggio e sull'affidabilità del match.

Le prove includerebbero moto nullo, epoche coincidenti, passaggio RA 360°/0°,
declinazioni alte, diverse unità, metadati assenti e casi noti confrontati con
calcoli indipendenti. Il modello di moto adottato andrebbe documentato: la
propagazione rettilinea non descrive ogni sistema binario o accelerazione.

Fonte primaria: [Astropy — Accounting for Space Motion](https://docs.astropy.org/en/stable/coordinates/apply_space_motion.html).

## 2. Elaborazione oltre la memoria disponibile

Attualmente il lettore può procedere a blocchi, ma `read_catalog` raccoglie il
catalogo in RAM e il matching costruisce un indice in memoria. Anche le mappe
con un numero limitato di punti disegnati mantengono i dati caricati. Questo
funziona sui cataloghi attuali; non equivale a poter elaborare qualsiasi quantità
di dati con una memoria fissa.

Il problema non è scegliere un numero massimo di righe: memoria, numero di
colonne, stringhe, densità del campo e numero di coppie candidate contano insieme.

### Implementazione proposta

1. Aggiungere un budget di memoria e un pianificatore del lavoro. Stimare dati,
   indice e candidati prima dell'esecuzione; scegliere fra modalità in memoria
   ed elaborazione su disco, mostrando la decisione nella GUI.
2. Preparare un archivio di lavoro colonnare Parquet, leggendo solo ID, coordinate
   e proprietà necessarie. Partizionare il cielo in celle sferiche, per esempio
   HEALPix; per pixel usare suddivisioni del piano.
3. Elaborare una cella e le zone confinanti che intersecano il raggio di ricerca.
   Le regioni di sovrapposizione devono coprire tutto il cono di ricerca, non
   soltanto le celle immediatamente adiacenti. Evitare coppie perse ai bordi,
   ai poli o al passaggio RA 360°/0°.
4. Preservare la politica globale delle associazioni. `all` può produrre coppie
   in streaming; `unique` richiede conteggi dei candidati su tutti i frammenti.
   Per riprodurre `greedy` occorre un ordinamento esterno per separazione e
   regole deterministiche sulle identità di riga, con uno stato globale delle
   sorgenti già occupate. Risolvere ogni cella isolatamente può cambiare il risultato.
5. Salvare progressi e provenienza in un manifesto per riprendere il lavoro
   interrotto. Rendere lo spazio disco necessario e i file intermedi visibili.
6. Adattare la GUI per interrogare solo il riquadro visualizzato, usando densità
   aggregate quando il campo è molto affollato e sorgenti individuali allo zoom.
   Una stella selezionata deve essere sempre risolta alla sua identità originale.

I triangoli possono continuare a lavorare su un campione limitato. Fit e
clipping dei cataloghi completi richiederebbero passaggi su disco e statistiche
globali: eventuali approssimazioni dei quantili devono essere dichiarate e
confrontate con la modalità esatta.

La verifica decisiva sarebbe eseguire lo stesso problema nelle due modalità e
confrontare coppie, parità, residui e statistiche; variare poi dimensione delle
celle e budget di memoria. Il risultato scientifico non dovrebbe dipendere da
questi parametri di esecuzione. In questa fase non serve introdurre un cluster:
prima un'implementazione affidabile su una singola macchina.

Fonti primarie: [Arrow — Tabular Datasets](https://arrow.apache.org/docs/python/dataset.html),
[astropy-healpix](https://astropy-healpix.readthedocs.io/en/latest/).

## 3. Compatibilità con il linguaggio CataComb storico

La nuova suite combina misure fotometriche tramite funzioni esplicite, ma il
vecchio CataComb offriva anche un linguaggio per descrivere intere colonne e
filtri. Per esempio: `ID; AVE(MAG_[1-3]); WAVE(V:ERR_V)-WAVE(I:ERR_I)` e filtri
sulla presenza degli oggetti nei diversi cataloghi. Questo è il significato
della compatibilità ancora da completare; non significa che FITS o Parquet
rimangano privi di supporto.

### Implementazione proposta

1. Inventariare sintassi, priorità e comportamenti dal sorgente, oltre che dai
   manuali: questi ultimi non sempre coincidono con il programma effettivo.
2. Implementare un parser con grammatica esplicita, riferimenti alle colonne e
   funzioni consentite. Nessun `eval` di stringhe come codice Python.
3. Risolvere nomi `Ci_j`, etichette, intervalli e liste. Preservare la distinzione
   tra una lista di ripiego (primo valore valido) e la lista di misure da mediare.
   Definire i filtri di presenza senza il limite delle due maschere da 32 bit.
4. Tradurre l'espressione in un piano di operazioni sulle API attuali, con
   controllo di tipi, unità, valori mancanti e colonne necessarie. Il piano
   può poi operare anche a blocchi.
5. Offrire nella GUI un costruttore visuale delle colonne di output e, per gli
   utenti esperti, un editor delle espressioni con anteprima ed errori localizzati.
6. Verificare su piccoli cataloghi noti e, quando sarà disponibile una baseline
   eseguibile del C, su casi di confronto archiviati e riproducibili.

Va separata la compatibilità della sintassi dalla riproduzione di difetti
numerici storici. Raccomando di accettare i vecchi comandi mantenendo come
comportamento normale il clipping simmetrico e la gestione corretta degli errori
mancanti. Ogni differenza va riportata. Un'eventuale modalità numerica storica
deve essere esplicita e motivata da esigenze di riproducibilità; non va introdotta
silenziosamente nella routine scientifica ordinaria.

## Ordine suggerito

Stabilizzare prima il flusso grafico attuale su casi d'uso reali. Poi chiarire le
epoche dei due cataloghi e introdurre la propagazione per sorgente. Sviluppare
successivamente il motore su disco se i volumi effettivi lo richiedono, e la
compatibilità CataComb in base ai vecchi comandi che gli utenti vogliono recuperare.
Le esigenze di migrazione di pipeline esistenti possono anticipare il terzo punto.
