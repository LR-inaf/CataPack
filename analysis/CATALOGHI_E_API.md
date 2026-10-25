# Cataloghi di prova e progetto dell'API Python

Data: 25 ottobre 2026. Questo documento integra l'analisi legacy. Descrive requisiti e un'interfaccia proposta, non un'API già implementata.

Aggiornamento: la prima implementazione 0.1.0 è ora disponibile. Per le funzioni
effettive consultare `README.md` e `analysis/VALIDAZIONE_0.1.0.md`; allineamento,
fit e combinazione descritti qui restano parti del progetto futuro.

## Cataloghi esaminati integralmente

| File | Righe dati | Colonne | Dimensione in byte |
|---|---:|---:|---:|
| `47Tuc_200.csv` | 14.552 | 13 | 2.182.848 |
| `hugs_cat.txt` | 204.038 | 37 | 74.068.923 |

Profilazione riproducibile: `profile_catalogs.py`; dati completi: `catalog-profiles.json`. Nessuno dei due input è stato modificato. I controlli di coordinate riguardano finitezza e intervalli numerici, non l'accuratezza astrometrica.

### CSV

Contiene `source_id`, RA/Dec, `phot_g_mean_mag` e colonne `target_*`, `epoch`, separazione dal target. I nomi sono compatibili con un'esportazione che include sorgenti Gaia e metadati del target, ma il file da solo non identifica con certezza release e provenienza delle posizioni.

Tutti i 14.552 ID sono presenti e distinti. Sono identificativi numerici lunghi, da preservare come stringhe o interi esatti: non devono attraversare una conversione in virgola mobile.

RA: 5,84212947846737–6,2029051487349705 gradi. Dec: -72,13677479708198–-72,02605399402849 gradi. Tutte le righe hanno coordinate finite e in intervalli validi.

`epoch` vale 2000 per tutte le righe. La sua vicinanza a `target_ra`, `target_dec`, `target_pm_ra` e `target_pm_dec` non consente di attribuirla automaticamente alle posizioni di ogni sorgente. Non propagare le coordinate né assegnare moti propri individuali dalle colonne del target senza conferma della provenienza.

### HUGS

L'intestazione identifica NGC0104, descrive 37 colonne e richiede di citare Nardiello et al. (2018) e Piotto et al. (2015) per l'uso in pubblicazioni.

Contiene X/Y del piano strumentale, cinque gruppi fotometrici (F275W, F336W, F435W, F606W, F814W), indicatori di qualità, probabilità di appartenenza, RA/Dec, ID e iterazione di rilevamento. Il testo dell'intestazione menziona anche F438W nella descrizione delle iterazioni: conservare l'intestazione originale senza normalizzare silenziosamente questa differenza.

L'intestazione descrive RA/Dec come J2000, epoca 2015.0, astrometrizzate tramite Gaia DR1. Equinozio/sistema ed epoca delle posizioni sono concetti distinti; questa descrizione non va ridotta al solo numero 2000.

RA: 5,904137–6,139811 gradi. Dec: -72,123016–-72,045391 gradi. Tutte le righe hanno coordinate finite e in intervalli validi. Il rettangolo di copertura è incluso in quello del CSV; ciò non garantisce una copertura osservativa uniforme o la corrispondenza di ogni sorgente.

Ci sono 204.031 ID distinti: sette ID compaiono due volte ciascuno, per 14 righe coinvolte. Le righe sono elencate in `hugs-duplicate-ids.csv`; alcune hanno coordinate celesti identiche alla precisione pubblicata, ma coordinate X/Y leggermente diverse. Non sono state deduplicate: non basta un ID ripetuto per decidere quale osservazione conservare.

Sentinelle osservate:

- F275W: 76.066 magnitudini uguali a -99,9999.
- F606W: 11.660 magnitudini uguali a -99,9999.
- Appartenenza: 91.822 valori uguali a -1, coerenti con l'intestazione che li descrive come non disponibili.
- Il valore 99 nei conteggi di esposizioni indica saturazione, secondo l'intestazione: è un flag, non una generica misura mancante.
- Sono presenti RMS fotometrici uguali a zero: non convertirli automaticamente in peso infinito o in misure perfette.

Queste regole devono essere per colonna/profilo, senza una sentinella globale applicata indiscriminatamente.

## Due percorsi sperimentali sui dati

1. Associazione sul cielo: entrambi i cataloghi hanno RA/Dec. Permette di studiare candidati, separazioni, ambiguità e qualità senza dipendere dall'allineamento mediante triangoli. Un confronto senza correzione d'epoca va etichettato esplicitamente come tale; non è una verità di riferimento.
2. Registrazione X/Y → cielo: HUGS offre anche coordinate strumentali. Possiamo nascondere deliberatamente RA/Dec al risolutore, usarle separatamente per la validazione e verificare trasformazione e generalizzazione su stelle escluse dal fit. L'indipendenza della validazione non è assoluta perché l'astrometria HUGS è già legata a Gaia.

Le bande fotometriche sono differenti: Gaia G e i filtri HST non sono intercambiabili tramite una semplice costante. L'associazione iniziale non deve applicare automaticamente la tolleranza fotometrica legacy fra queste colonne.

## API come fondamento della suite

La libreria Python pubblica è il componente principale. CLI e GUI sono client dell'API, come notebook e script esterni. Non devono invocare processi CLI per accedere al motore né contenere copie della logica scientifica.

Separazione proposta:

```text
Script / notebook       CLI       GUI
          \              |        /
                API pubblica
                     |
       cataloghi / coordinate / risultati
                     |
         allineamento / fit / matching
          combinazione / diagnostica
                     |
              adattatori I/O
```

### Operazioni pubbliche proposte

| Operazione | Contratto |
|---|---|
| `inspect_catalog` | Esamina struttura e metadati; distingue informazioni rapide da scansioni complete esplicitamente richieste. |
| `open_catalog` | Apre una sorgente senza imporre il caricamento completo; espone schema, selezione di colonne e lettura per blocchi dove supportata. |
| `read_catalog` | Carica una selezione esplicita e restituisce un catalogo in memoria. |
| `align` | Trova una trasformazione iniziale, separando modalità geometriche e uso di coordinate celesti già disponibili. |
| `fit_transform` | Stima il modello da corrispondenze note; restituisce rango, convergenza e diagnostica. |
| `transform` | Applica un modello senza modificare implicitamente l'input. |
| `crossmatch` | Genera e risolve candidati secondo una politica esplicita. |
| `combine` | Combina osservazioni collegate con regole dichiarate per nulli, pesi, clipping e numero minimo di misure. |
| `write_catalog` | Esporta una tabella e segnala le informazioni che il formato non può preservare. |

Sono nomi progettuali, da stabilizzare nella prima implementazione. Il flusso completo potrà avere una funzione di convenienza, mantenendo accessibili i singoli passaggi.

### Configurazione e risultati

Parametri espliciti, con oggetti di configurazione distinti per coordinate, allineamento, associazione e combinazione. Nessuno stato globale del tipo `gparam` condiviso fra esecuzioni.

Separazioni e tolleranze devono avere unità esplicite. Un raggio in pixel non può essere accettato silenziosamente per coordinate celesti. Frame, equinozio ed epoca delle coordinate sono distinti; l'assenza di informazioni deve restare rappresentabile.

Un risultato di associazione deve esporre:

- righe delle due sorgenti e ID originali;
- candidati e corrispondenze accettate, distinguibili;
- distanze con unità;
- ambiguità e motivi di esclusione;
- oggetti senza corrispondenza;
- configurazione effettiva e provenienza.

Un modello deve essere riutilizzabile, serializzabile con versione del formato e applicabile ad altri cataloghi. I risultati non devono ridursi a stampe sul terminale o a file laterali obbligatori.

### Identità delle righe

La chiave interna identifica un catalogo e una riga di origine, indipendentemente dal valore dell'ID astronomico. Due righe HUGS con `R0008888` devono restare distinguibili. Letture per blocchi e filtri devono conservare il riferimento alla riga di origine; un eventuale riordino non deve cambiare tale riferimento.

L'ID originale viene preservato. Errori, segnalazione o deduplicazione sono politiche esplicite, non una conseguenza accidentale della struttura dati.

### Uso da notebook e script

L'API deve funzionare senza display, loop grafici o file temporanei obbligatori. Le visualizzazioni sono opzionali e restituiscono oggetti riutilizzabili, senza aprire finestre automaticamente.

Gli errori devono essere eccezioni strutturate, mai `exit()` che chiuda l'interprete. Avanzamento e annullamento passano da callback o oggetti dedicati, non da GTK. Le funzioni non devono stampare o sovrascrivere file implicitamente.

La documentazione deve includere esempi eseguibili e un notebook dimostrativo verificato. Durante lo sviluppo il notebook non deve promettere funzioni non ancora presenti.

## Prima consegna di implementazione proposta

1. Pacchetto Python installabile, oggetto catalogo, schema e metadati.
2. Lettori CSV e testo con profili espliciti per i due input; identità di riga e gestione dei nulli per colonna.
3. Associazione celeste tramite indice spaziale, politica di ambiguità dichiarata e risultati strutturati.
4. Esempio Python e notebook che eseguano lo stesso percorso.
5. Prove sui due file reali e su dati sintetici con associazioni note; nessuna equiparazione dei match reali alla verità fisica senza verifica.

FITS, Parquet e HDF5 devono rientrare nel disegno degli adattatori fin dall'inizio; il supporto effettivo di ciascuno sarà dichiarato soltanto dopo prove di lettura/scrittura e conservazione dei metadati. La GUI e il porting completo di MATCH/CataComb restano parti successive, con il medesimo contratto pubblico.
