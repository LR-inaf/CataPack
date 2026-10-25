# Piano di evoluzione di CataPack

Proposta del 25 ottobre 2026, successiva al confronto con l'utente sulla versione
0.3.0. Aggiornamento: la versione 0.4 realizza il primo incremento su
associazioni, ricette, motore di combinazione, GUI, API/CLI e lavoro per blocchi.
Il perimetro verificato è in [VALIDAZIONE_0.4.0.md](VALIDAZIONE_0.4.0.md) e
[COMPATIBILITA_CATACOMB.md](COMPATIBILITA_CATACOMB.md). Matching su disco,
propagazione delle epoche e misura dei moti propri rimangono sviluppi futuri.
I paragrafi seguenti conservano il piano e le motivazioni, non descrivono
come già disponibile ogni funzione proposta.

## 1. Astrometria: ambito e decisione proposta

Distinguere tre operazioni nell'API e nella GUI:

- propagare posizioni usando moti propri già misurati;
- registrare cataloghi e diagnosticare differenze di posizione;
- stimare nuovi moti propri con un modello astrometrico e un riferimento dichiarati.

La prima non costituisce una nuova misura di moto proprio. La seconda è già
parte di CataPack, ma i suoi residui non sono automaticamente moti propri.

### Che cosa insegna GaiaHub

Il lavoro di del Pino et al. descrive una catena che parte dalle immagini HST:
misure PSF con HST1PASS e correzioni di distorsione precedono il collegamento
astrometrico a Gaia. Il riferimento impiega trasformazioni lineari a sei
parametri; selezione delle stelle e iterazioni hanno un ruolo scientifico.
Il lavoro discute anche effetti sistematici e correlazioni dovute al riuso
delle stesse posizioni Gaia in più misure.

Fonti primarie consultate:

- [GaiaHub, articolo completo](https://arxiv.org/pdf/2205.08009), sezioni 2 e 4.
- [GaiaHub, repository ufficiale](https://github.com/AndresdPM/GaiaHub).
- [BP3M](https://arxiv.org/abs/2310.20099), sviluppo con inferenza bayesiana
  congiunta di astrometria e trasformazioni, rilevante per valutare alternative.

La valutazione qui riguarda il metodo pubblicato e la documentazione primaria;
non è un audit completo né un'esecuzione del codice GaiaHub.

### Conseguenze per CataPack

In un modello locale schematico, prima di stimare una registrazione dai dati:

    differenza di posizione = moto × intervallo temporale
                            + distorsione differenziale
                            + differenza degli errori di misura
                            + altri termini astrometrici pertinenti

Dopo il fit sopravvive soltanto la parte non assorbita dalla trasformazione.
Traslazione e termini affini possono assorbire moto collettivo e gradienti;
polinomi più flessibili possono assorbire ulteriori segnali spaziali. Un RMS
minore sul campione di fit non dimostra una misura cinematica migliore.

Con due cataloghi arbitrari e distorsioni sconosciute il problema non è in
generale identificabile. Un riferimento relativo va distinto da uno assoluto;
più epoche aiutano, ma non eliminano da sole le degenerazioni.

Proposta: predisporre CataPack per interoperare con strumenti specialistici e
per una futura stima da cataloghi astrometricamente calibrati. Rimandare la
riduzione delle immagini e le calibrazioni specifiche degli strumenti.
Un adattatore GaiaHub partirebbe dall'importazione dei risultati e della loro
provenienza, dopo aver verificato i formati effettivi; non presuppone una API stabile.

### Lavoro utile fin da ora

1. Metadati espliciti: epoca delle posizioni, scala temporale, sistema, unità,
   strumento/filtro, coordinate detector disponibili, correzioni già applicate,
   errori/covarianze e origine delle coordinate. Cataloghi compositi possono
   richiedere epoche effettive diverse per sorgente; equinozio ed epoca non coincidono.
2. Conservare coordinate originali, trasformazioni e selezione delle stelle di
   riferimento. Distinguere stelle usate per il fit da stelle di verifica.
3. Diagnostica dei residui per posizione, magnitudine, colore, chip ed esposizione
   quando le informazioni sono disponibili. Mostrare statistiche per celle con
   numerosità e incertezza; una struttura osservata non prova da sola una distorsione.
4. Confrontare modelli su stelle escluse dal fit e sulla stabilità dei segnali.
   Conservare anche oggetti scartati e motivazioni: un alto moto proprio non è
   automaticamente una cattiva misura.
5. Propagare moti noti solo dopo aver verificato epoche e convenzioni per sorgente;
   le colonne `target_pm_*` non sono automaticamente moti delle singole stelle.

### Condizioni per avviare un modulo cinematico

Definire un dataset di validazione con epoche accertate, correzioni geometriche
documentate, errori posizionali, riferimento relativo/assoluto e un confronto
esterno. Partire da cataloghi calibrati, con un modello di posizione in funzione
del tempo; parallasse e altri termini vanno inclusi o esclusi con motivazione.

Validare con simulazioni: iniettare moti collettivi, dispersione, rotazione,
distorsione e rumore. Misurare bias, recupero dei segnali e copertura degli
intervalli di incertezza. Considerare covarianze di trasformazione, correlazioni
fra epoche e dipendenza fra stelle di riferimento e oggetti misurati. Verificare
selezione, clipping e contaminazione. Solo dopo questi confronti decidere il
perimetro scientifico del modulo. I due file attuali non bastano a certificare
una misura di moto proprio senza chiarirne la storia astrometrica.

## 2. Combinazione moderna e compatibilità CataComb

### A. Modello delle associazioni

Separare il legame tra righe dalla combinazione dei loro valori. Ogni misura
conserva identità del catalogo e riga originale, ID esterno, qualità, unità e
provenienza. Gli ID astronomici duplicati non devono fondere oggetti.

Per due cataloghi riusare le coppie accettate da MatchResult e AlignmentResult.
Per N cataloghi definire un gruppo di oggetti con una politica dichiarata:
inizialmente collegamenti a un catalogo di riferimento, senza unire
automaticamente tutte le componenti connesse. Una catena A-B-C non risolve da
sola conflitti o ambiguità. Conservare candidati e decisioni di associazione.
L'unione per ID resta una modalità esplicita, con controllo dei duplicati.

### B. Ricetta dichiarativa, unico motore

Una ricetta JSON versionata descrive sorgenti, associazioni, selezione degli
oggetti, colonne di uscita, formule, unità e regole per i mancanti. API Python,
CLI e GUI devono produrre/eseguire lo stesso piano. Nomi delle nuove API da
definire durante l'implementazione, senza presentare esempi come già eseguibili.

Operazioni iniziali: estrazione di colonne, primo valore valido, aritmetica e
colori, statistiche semplici e pesate, filtri di presenza/qualità. Distinguere
output con soli oggetti comuni, ancorato al riferimento o con tutte le sorgenti.
Definire l'identità degli oggetti presenti soltanto nei cataloghi secondari.

Mediare misure confrontabili della stessa banda; una differenza fra bande è
un colore. Specificare media in magnitudine o flusso, sistema fotometrico,
zero point, clipping, numero minimo dopo clipping e trattamento degli errori.
Non inferire conversioni fra bande. Per medie pesate distinguere incertezza
formale, dispersione e contributi sistematici/correlati; la formula per misure
indipendenti non vale automaticamente per qualunque insieme di cataloghi.

Il risultato comprende quantità, conteggi prima/dopo selezione, scarti,
dispersione, incertezza dove definita, flag e provenienza. Un'associazione
ambigua non diventa una misura indipendente aggiuntiva senza scelta esplicita.

### C. Traduttore del linguaggio storico

Inventariare e verificare `parser.c`, `expand.c`, `logic.c`, `vector_arith.c` e
`catacomb.c`, oltre ai manuali. Coprire `Ci_j`, etichette, intervalli, liste,
operatori, `AVE`, `WAVE`, `STDEV`, `STERR`, `WSTDEV`, `WSTERR`, funzioni
matematiche e filtri di presenza. Conservare la diversa semantica fra lista di
ripiego e lista di misure. Non limitarsi a riconoscere i nomi delle funzioni.

Il parser dedicato, senza `eval`, traduce nel medesimo piano delle ricette.
Errori con posizione e colonna coinvolta; nessuna sintassi ignorata. La
compatibilità va descritta da una matrice pubblica delle funzioni supportate.

Compatibilità sintattica e comportamento numerico sono contratti distinti.
Clipping asimmetrico ed eccessivo peso degli errori mancanti, già rilevati nel C,
non diventano default del nuovo motore. Documentare differenze e opzioni;
valutare una modalità numerica storica solo con requisiti espliciti e prove.
La semantica di ogni statistica deve essere verificata, non dedotta dal nome.

### D. Flusso GUI

Selezionare associazioni, scegliere gli oggetti da conservare, costruire le
colonne, controllare un'anteprima e salvare ricetta/risultato. Offrire colonne
trascinate o selezionate, operazioni nominate chiaramente, errori accanto alla
formula, conteggi degli oggetti esclusi e diagnostica delle misure scartate.
Un editor avanzato importa le espressioni CataComb nello stesso flusso.
La ricetta salvata deve poter essere riaperta e usata in script/notebook.

### Verifica

Casi piccoli con risultati calcolati indipendentemente; regressioni sui casi
storici disponibili; stessi risultati da GUI/API/CLI; ricette serializzate e
riaperte; N cataloghi con righe riordinate, ID duplicati, oggetti mancanti,
ambiguità, errori invalidi, unità incompatibili e bande differenti.
I test numerici devono verificare il significato delle operazioni, non soltanto
la parità fra interfacce che condividono lo stesso motore.

## 3. Memoria e cataloghi grandi

Impostare da subito le ricette per caricare soltanto le colonne necessarie e
lavorare per blocchi di oggetti. Questo non rende automaticamente il matching
esistente capace di lavorare oltre la RAM.

1. Misurare il picco di memoria, includendo copie, indice e candidati; introdurre
   budget RAM, limite disco, stime e messaggi prima di iniziare. Non promettere
   un limite rigido basandosi soltanto sul numero delle righe.
2. Archivio temporaneo colonnare e lettura selettiva; cache con manifesti,
   validazione delle sorgenti e gestione esplicita dei file temporanei.
3. Matching partizionato sul cielo o sul piano con sovrapposizioni sufficienti,
   deduplicazione e politiche globali identiche a quelle in memoria: conteggi
   globali per `unique`, ordinamento esterno per `greedy` e stato su disco quando
   necessario. Anche il numero di coppie candidate può essere enorme.
4. Esportazione progressiva, cancellazione e ripresa; GUI con query per riquadro
   e densità aggregate, mantenendo l'identità delle stelle selezionate.
5. Test forzando budget piccoli su casi noti e aumentando dimensione e densità;
   verificare bordi, poli, RA 0/360, parità e risultati indipendenti dalle
   partizioni. Confrontare statistiche entro tolleranze numeriche dichiarate.

FITS/HDF5 richiedono strategie specifiche per layout e maschere: dove non si
garantisce la lettura limitata in memoria, dichiararlo e proporre una
preparazione in archivio di lavoro. Il rendering campionato non va presentato
come elaborazione dei dati su disco.

## Ordine di realizzazione proposto

1. Contratti per associazioni N cataloghi, ricette e risultati con provenienza.
2. Motore di combinazione e parser storico, prima su casi piccoli verificabili;
   esecuzione per blocchi, colonne selettive e misure della memoria già in questa fase.
3. GUI di combinazione con anteprima e ricette riutilizzabili, più API/CLI.
4. Matching oltre la RAM e navigazione dei grandi cataloghi nella GUI.
5. Preparazione astrometrica: metadati e diagnostica; decisione su un prototipo
   cinematico soltanto dopo aver selezionato un dataset idoneo.

I metadati scientifici necessari vanno previsti nel punto 1. La misura di nuovi
moti propri rimane una linea di ricerca distinta, con criteri di validazione,
anziché una conversione automatica dei residui attuali.
