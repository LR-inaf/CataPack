# Analisi di CataPack 2.2.0

Data: 24 ottobre 2026. Sorgente analizzato: `CataPack-2.2.0`.

## Perimetro e grado di verifica

Nel workspace non esiste una cartella chiamata `Legacy`: è presente soltanto `CataPack-2.2.0`. Questa relazione riguarda tale distribuzione. Nessun sorgente originale è stato modificato.

Ho esaminato il flusso dei due programmi principali, le strutture dati, la lettura/scrittura dei cataloghi, l'allineamento per triangoli e traslazioni, la ricerca delle coppie, i modelli di lastra, i due risolutori numerici, le trasformazioni delle coordinate, il linguaggio di espressioni, le statistiche e i filtri. Per l'interfaccia ho seguito soprattutto l'orchestrazione e i punti di collegamento al motore, oltre ai file di build. Non è una verifica riga per riga di tutti i widget o di WCSLIB.

Inventario, contando anche commenti e righe vuote:

| Area | File `.c` | Righe |
|---|---:|---:|
| `src` | 19 | 14.189 |
| `gtk_modules` | 34 | 20.664 |
| WCSLIB inclusa | 7 | 7.006 |

Il README è vuoto. I manuali sono parzialmente obsoleti e contengono sezioni lasciate come segnaposto. Le date interne sono principalmente 2000–2003, con intestazioni di copyright fino al 2006: non bastano per ricostruire l'ultima modifica effettiva.

La verifica dell'intero eseguibile non è stata completata. Una compilazione preliminare con il GCC disponibile su Windows si arresta per l'assenza di `regex.h` POSIX (`build-check.txt`). Il progetto richiede inoltre una vecchia infrastruttura Autotools e dipendenze GTK/GSL. Non ho installato dipendenze né alterato la configurazione storica. Non sono presenti cataloghi di prova o risultati di riferimento con cui certificare l'intera catena.

Sono invece stati compilati ed eseguiti esperimenti isolati sulle funzioni C originali `AverageVector`, `WeightAverageVector`, `SAOPlateFunc` e `SearchPairs`, con piccoli adattatori di ingresso/uscita. Lo script `run-probes.ps1` estrae le funzioni dal sorgente ogni volta; non contiene una loro riscrittura. Sono prove del comportamento di quelle funzioni con gli ingressi indicati, non dell'intero programma.

## 1. Che problema risolve

CataPack lavora soprattutto su **cataloghi di sorgenti già misurate**. Non estrae le stelle dai pixel di un'immagine e non esegue direttamente fotometria PSF.

Il problema è questo: immagini diverse dello stesso campo producono liste con identificativi differenti, sistemi di coordinate differenti, stelle mancanti, distorsioni e magnitudini non perfettamente confrontabili. Occorre prima capire quali record rappresentano lo stesso oggetto fisico e poi combinare le sue misure.

I componenti sono:

| Componente | Compito e stato osservato |
|---|---|
| **CataXcorr** | Allinea cataloghi, stima trasformazioni, identifica corrispondenze, costruisce una tabella cumulativa. Motore principale. |
| **CataComb** | Usa le corrispondenze o gli ID comuni per estrarre colonne, calcolare espressioni/statistiche e selezionare oggetti. |
| **CataCal** | Script shell/AWK per applicare una correzione polinomiale a una colonna. |
| **gsc2** | Script che invoca `scat`/`imcat` di WCSTools e riformatta un catalogo GSC2. La funzionalità remota attuale non è stata verificata. |
| **CataCalc** | Applicazione GTK aggiuntiva. Diversi collegamenti e azioni risultano disattivati o incompleti: non la considero equivalente ai due motori principali per maturità. |

Esempio concettuale: l'oggetto `17` nel catalogo A e `409` nel catalogo B possono essere la stessa stella. La tabella di coincidenze registra questa relazione. CataComb può quindi calcolare la magnitudine media di quell'oggetto o un colore fra bande, senza richiedere che i due ID coincidano.

## 2. Dati e responsabilità dei moduli

| Moduli | Responsabilità |
|---|---|
| `fileinfo.c`, `expand.c` | Ispezione dei file, riconoscimento colonne, espansione di nomi e liste. |
| `starlist.c` | Lettura stelle, selezione, crowding, maschere, stack e scrittura cataloghi/tabella. |
| `cataxcorr.c` | Sequenza complessiva: inizializzazione, allineamento, registrazione, fit, associazione finale. |
| `findmatch.c` | Allineamento iniziale mediante triangoli. |
| `findshift.c` | Ricerca per traslazione e modalità mosaico. |
| `findxcorr.c` | Ricerca delle coppie stellari una volta approssimativamente allineate. |
| `coordinates.c` | Proiezione TAN, applicazione e inversione numerica della trasformazione. |
| `platemodel.c`, `fitplate.c`, `gslfit.c`, `qrfit.c` | Basi delle trasformazioni, costruzione dei problemi ai minimi quadrati e soluzione. |
| `model.c` | Salvataggio del modello e dei metadati. |
| `coinc_rw.c` | Lettura della tabella di coincidenze, associazione agli ID dei cataloghi, costruzione per ID comuni. |
| `parser.c`, `logic.c`, `vector_arith.c` | Linguaggio di calcolo di CataComb, maschere logiche, operazioni su vettori e statistiche. |
| `gtk_modules/cxc_data.c`, `cxc_auto_exec.c` | Orchestrazione interattiva e automatica tramite segnali GTK. |

La struttura `Star` conserva contemporaneamente tre rappresentazioni della posizione:

- `xpix, ypix`: coordinate originali. Il nome è storico: possono anche essere RA/Dec.
- `xprj, yprj`: coordinate centrate o proiettate sul piano tangente.
- `xrot, yrot`: coordinate trasformate sul piano del riferimento. Il nome non indica una semplice rotazione: può includere un intero modello di distorsione.

Conserva inoltre magnitudine originale `mag`, magnitudine relativa calibrata `mcal`, ID, indice di riga, flag temporaneo e un puntatore alla corrispondenza cumulativa. Il campo `flag` cambia significato durante le diverse fasi: selezione, indice, stato di occupazione. È efficiente ma rende fragile il ragionamento sullo stato.

`PlateMod` contiene il tipo e l'ordine del modello, due vettori di coefficienti fino a 72 elementi ciascuno, maschere dei termini, dispersioni, chi-quadro, offset fotometrico, origini, matrice lineare, scale e coppie correnti.

`StackTab` conserva una riga per oggetto cumulativo e un puntatore per ciascun catalogo in cui compare. Due maschere `unsigned int` codificano la presenza nei primi 32 e nei successivi 32 file. Il limite architetturale storico è quindi 64 cataloghi; non è un limite intrinseco dell'algoritmo astronomico.

## 3. CataXcorr, passo per passo

### 3.1 Lettura e riconoscimento

Il lettore si aspetta tabelle testuali con campi separati da spazi e commenti/intestazioni. Riconosce etichette `#N`, intestazioni di tipo SExtractor e alcune intestazioni generiche. Le colonne possono essere indicate anche con `Ci_j`, cioè colonna i del file j; le liste supportano intervalli e nomi di colonne.

Tipi e formati sono dedotti in buona parte dalla prima riga dati. Le coordinate sessagesimali vengono interpretate come stringhe; per la prima coordinata il valore orario viene moltiplicato per 15. Etichette RA/Dec attivano il trattamento sferico. Questo riconoscimento automatico è comodo, ma non sostituisce metadati espliciti su unità, sistema ed epoca.

I valori nulli sono sentinelle numeriche. Per CataXcorr l'inizializzatore contiene `99.999`, `-99.999`, `99.90` e `0.000`: anche una magnitudine numericamente zero può quindi essere interpretata come mancante. CataComb ha una configurazione propria. Un porting deve esplicitare queste differenze.

### 3.2 Portare il cielo su un piano

Per coordinate cartesiane si sottrae un'origine. Per RA/Dec viene usata la proiezione gnomonica **TAN** di WCSLIB, centrata sul riferimento scelto. Il confronto geometrico avviene così sul piano tangente anziché trattare ascensione retta e declinazione come coordinate euclidee.

L'origine automatica è ricavata dal punto medio fra minimo e massimo delle coordinate. Per RA vicina al passaggio 360°/0° questa scelta è da verificare: il punto medio aritmetico può cadere lontano dal campo. Le chiamate WCS non propagano esplicitamente i codici di errore.

Nel motore esaminato non compare una propagazione delle posizioni per moto proprio/parallasse/epoca né una conversione astronomica completa fra sistemi di riferimento. Un nome di colonna `RA1950` riconosciuto non dimostra che il programma trasformi coordinate B1950 in J2000.

### 3.3 Selezione delle stelle affidabili

Per l'allineamento si usano sottoinsiemi: sorgenti non mascherate, con magnitudine disponibile quando richiesta, e con vicini meno problematici.

Il crowding non è implementato come un semplice raggio circolare. Le routine sfruttano l'ordinamento per Y e confronti su X/Y; nel controllo di vicinanza viene usata una finestra rettangolare. La routine iniziale penalizza un vicino più debole di oltre 0,5 magnitudini; quella sulle coordinate trasformate usa oltre 1 magnitudine. Questi valori influenzano quali stelle entrano nel fit.

Le esclusioni servono soprattutto a rendere stabile l'allineamento e il fit. Non equivalgono a eliminare permanentemente queste sorgenti dal catalogo finale: la ricerca finale usa le liste complete.

### 3.4 Allineamento iniziale MATCH

`findmatch.c` cita esplicitamente Groth, 1986, AJ 91, 1244. Il codice costruisce triangoli su stelle ordinate per luminosità, con vincoli sulla differenza di magnitudine, lunghezza dei lati e forma. Esclude triangoli troppo simmetrici o sfavorevoli secondo soglie interne.

Per ogni triangolo conserva:

- rapporto fra lato maggiore e minore;
- una quantità angolare espressa mediante coseno;
- logaritmo del perimetro;
- orientazione;
- tolleranze derivate dalla precisione delle posizioni.

Rapporti dei lati e angoli permettono di confrontare forme senza conoscere traslazione o scala. La differenza fra logaritmi dei perimetri porta informazione sulla scala relativa. Orientazione e trasformazioni candidate permettono di gestire anche inversioni degli assi.

Il programma ordina i descrittori, cerca compatibilità entro tolleranze, elimina accoppiamenti incoerenti e cerca gruppi coerenti per scala e rotazione. Il percorso ordinario include voto sulle associazioni dei vertici e rimozione di conflitti; il percorso `pedantic` prova le trasformazioni di triangoli candidati su molte stelle e sceglie quella con più riscontri. In tale ripiego le coppie restituite per iniziare il fit possono essere soltanto i tre vertici del triangolo migliore.

Non vengono confrontate indiscriminatamente tutte le combinazioni possibili. Ci sono generazione a blocchi, limiti locali (`npmax = 12`) e arresti anticipati; le prime richieste sono di 40.000 e 10.000 triangoli. La costante `N_MAX_TR = 70000` è definita ma non usata come limite effettivo di questa procedura: non va presentata come garanzia.

Questo è uno dei nuclei di maggior valore del progetto. È anche un candidato a costo elevato se tradotto in cicli Python senza ripensare rappresentazione e ricerca.

### 3.5 SHIFT, MOSAIC e NONE

SHIFT prova traslazioni ricavate da coppie candidate e valuta quante altre stelle sono coerenti con ciascuna ipotesi, usando anche differenze relative di magnitudine. Non è una cross-correlazione FFT di immagini.

MOSAIC usa il medesimo motore con selezione dei bordi opposti dei campi; il flusso batch può iniziare l'allineamento rispetto al catalogo precedente anziché sempre al primo. È pensato per una sequenza con sovrapposizione parziale. Non è un aggiustamento globale simultaneo di tutti i campi.

NONE evita la ricerca di un allineamento iniziale sconosciuto. Occorre distinguere l'opzione `-find NONE` dall'opzione `-fit NONE`: il parser mappa quest'ultima su `LIN`, il cui valore numerico coincide con il macro `NONE`. Questa sovrapposizione rende il controllo del flusso poco trasparente e richiede prove dedicate prima di promettere compatibilità delle opzioni.

### 3.6 Registrazione e fit

Una volta trovate corrispondenze iniziali, si stima una trasformazione affine:

\[
X=a_0+a_1x+a_2y,\qquad Y=b_0+b_1x+b_2y.
\]

La registrazione alterna **ricerca delle coppie → fit → trasformazione → nuova ricerca**. L'ordine polinomiale può aumentare; la variazione assoluta di chi-quadro viene confrontata con 0,001 e la convergenza deve essere riscontrata due volte consecutive. Sono presenti un limite di iterazioni e soglie sul numero minimo di stelle: ad esempio 30 per ordine 2 e 48 per ordine 3.

La registrazione usa internamente POLY; il fit successivo adotta la famiglia richiesta. Il fit completo visibile in `model_fit` esegue la ricerca del sottoinsieme, un fit lineare, il ricentraggio e il fit della famiglia scelta. Non è corretto descrivere ogni passaggio come un'unica ottimizzazione non lineare globale.

La trasformazione effettiva ha la forma:

\[
(x,y)=\mathrm{proiezione}(\mathrm{posizione};\mathrm{CRPIX}),\quad
(u,v)=PC\,(x,y),\quad
X=CDELT_1\sum_j a_j\phi_j(u,v),\quad
Y=CDELT_2\sum_j b_j\phi_j(u,v).
\]

Poi, quando necessario, si torna dal piano al cielo intorno a CRVAL. L'ordine di queste operazioni deve essere conservato: una base polinomiale applicata prima o dopo PC non produce in generale gli stessi coefficienti.

Le famiglie disponibili nel codice sono LIN, SAO, POLY, POLYRAD e LEGENDRE. POLY include tutti i monomi fino al grado richiesto; con GSL arriva fino a grado 10. Il fit è lineare nei coefficienti anche se descrive una trasformazione non lineare delle coordinate.

GSL costruisce una matrice dei termini e usa `gsl_multifit_wlinear`, con pesi `1/sigma²`; il percorso alternativo MesChach usa fattorizzazione QR (`QRfactor`, `QRsolve`), non SVD come afferma un commento. Nella routine attiva i sigma sono uguali per tutte le stelle su ciascun asse, ricavati dalle dispersioni correnti: non sono errori astrometrici individuali forniti per ogni sorgente.

Il ricentraggio può richiedere l'inversione numerica del modello: `coord_rot2prj` usa il risolutore multiradice ibrido GSL, parte da `(1,1)`, richiede residui inferiori a `1e-12` e permette fino a 1.000 iterazioni. Il risultato viene restituito anche senza comunicare al chiamante se la convergenza è fallita.

### 3.7 Come sceglie le coppie

La `SearchPairs` di `findxcorr.c` è distinta dall'omonima funzione statica sui triangoli. Ordina le stelle per Y e scorre finestre compatibili. Un candidato deve soddisfare:

\[
d^2=(\Delta x/t_x)^2+(\Delta y/t_y)^2<1
\]

e una tolleranza sulla differenza di magnitudine calibrata. Conserva fino a dieci candidati per sorgente ma trasferisce nella lista globale al massimo otto. Ordina tutte le coppie per distanza normalizzata e accetta prima le migliori, impedendo che una stella sia assegnata due volte.

È quindi una selezione **greedy uno-a-uno**, non una soluzione di assegnazione globale e non un'associazione probabilistica. Una scelta locale può condizionare le successive in un campo affollato. Un indice spaziale moderno può accelerare la ricerca dei candidati, ma non decide automaticamente quale politica di associazione usare.

Il clipping posizionale usa il quantile 0,83 delle distanze quadratiche normalizzate, con limiti minimi dipendenti dai parametri. Non coincide con una comune funzione generica di sigma-clipping su residui gaussiani. Il codice stesso contiene un FIXME sulla normalizzazione. Non va sostituito senza un confronto controllato.

L'offset di magnitudine serve al confronto fra cataloghi. Nella calibrazione attiva è ottenuto dalla media delle differenze valide; non è una soluzione fotometrica completa con termini di colore o estinzione atmosferica.

### 3.8 Costruzione dello stack e risultati

Dopo l'allineamento iniziale, il flusso batch raffina contro il riferimento cumulativo dello stack. Gli oggetti riconosciuti ricevono un nuovo collegamento al catalogo corrente; gli oggetti non riconosciuti diventano nuove righe cumulative.

Le posizioni del riferimento cumulativo non vengono ricalcolate come media di tutte le osservazioni: per gli oggetti già presenti si mantiene la posizione del rappresentante esistente, mentre i nuovi oggetti entrano con la loro posizione trasformata. Per questo ordine dei cataloghi e scelta del riferimento possono influire sui risultati. Non è una soluzione astrometrica globale simmetrica.

Gli output principali sono:

- `coinc.tab`: ID cumulativo, ID di ciascun catalogo o `0` per assenza, maschere NS;
- `.rot`: cataloghi con coordinate trasformate, sostituite o aggiunte secondo il percorso; le altre misure sono conservate;
- `.plm`: modello in testo con parole chiave simili a FITS, termini della trasformazione, offset e indicatori di qualità.

Il `.plm` non è un file FITS completo e i suoi coefficienti custom non vanno presunti immediatamente interoperabili con qualsiasi lettore WCS. In particolare non si può assumere che corrispondano alla convenzione SIP.

## 4. CataComb: un piccolo linguaggio per cataloghi

CataComb non ricalcola la geometria. Legge le corrispondenze e costruisce una matrice che collega ogni oggetto alle righe dei file. In alternativa unisce i file per ID testuale nella prima colonna; il lettore controlla i duplicati durante questa indicizzazione.

La stringa `-f` definisce una colonna di output per ogni espressione separata da `;`. `expand.c` risolve nomi/intervalli, `parser.c` tokenizza e converte l'espressione in una rappresentazione polacca inversa basata su stack, e `vector_arith.c` esegue i calcoli su vettori con maschere di validità.

Esempi concettuali:

```text
ID; AVE(MAG_V_[1-3]); AVE(MAG_I_[4-6])
ID; WAVE(MAG_V:ERR_V)-WAVE(MAG_I:ERR_I)
```

Una lista di vettori senza operatore statistico ha semantica di ripiego: per ogni oggetto si prende il primo valore valido della lista. Con `AVE` gli stessi vettori sono invece misure da mediare. Questa distinzione è parte dell'interfaccia scientifica da conservare.

Sono disponibili operatori aritmetici, logaritmi, esponenziale, radice, valore assoluto, medie, deviazioni standard ed errori della media, anche pesati. I filtri in `logic.c` selezionano la presenza/assenza nei cataloghi con AND, OR, NOT e operatori come `IN2_[1-4]`.

La media di magnitudini è una media dei numeri forniti: non diventa automaticamente una media dei flussi. La scelta scientifica fra le due appartiene al flusso di analisi, non al linguaggio di programmazione.

Le colonne vengono rilette dai file per i caricamenti dei vettori; espressioni ripetute possono quindi comportare I/O e allocazioni ripetuti. Il riuso in memoria è un'area di miglioramento plausibile, ancora da misurare.

## 5. Risultati verificati e criticità

### 5.1 Esperimenti eseguiti sul C originale

Parametri e adattatori sono visibili in `run-probes.ps1`. Esito conservato in `probe-results.txt`:

| Esperimento | Risultato osservato |
|---|---|
| Media di `[0,0,0,0,10]`, soglia 1,5 sigma, un passaggio | Media 0, quattro misure conservate. |
| Media di `[0,0,0,0,-10]`, stessi parametri | Media -2, tutte e cinque le misure conservate. |
| Media di `[0,10]`, `n_min=2`, soglia 0,5 sigma | Media 0, una misura ancora valida dopo lo scarto. |
| Media pesata di `[0,10]`, errori `[mancante,1]`, un decimale, nessun clipping | Media 0,0249376558603, entrambe le misure considerate. |
| Relazioni fra i tredici termini SAO, venti punti di prova | Le tre dipendenze hanno residuo esattamente zero. |
| Associazione fra A=`[0,0.9]` e B=`[0.4,-0.5]`, tutte le Y uguali, tolleranza 1 | Una coppia restituita; due sarebbero geometricamente ammissibili con un'assegnazione globale. |
| Stesso caso con B=`[0.01,0.91]` | Due coppie restituite, come atteso. |

**Associazione locale.** Il primo caso geometrico sceglie A0–B0, distanza 0,4; resta A1–B1, distanza 1,4, fuori tolleranza. L'assegnazione alternativa A0–B1 e A1–B0 avrebbe due distanze pari a 0,5. La prova conferma la politica greedy osservata nel codice. Non dimostra che una massimizzazione del numero di coppie sia sempre la scelta scientifica migliore: chiarisce quale scelta il programma compie.

**Clipping asimmetrico.** In entrambe le routine di media il residuo standardizzato non passa per un valore assoluto. Si seleziona il maggiore scarto positivo. Non equivale al clipping simmetrico normalmente atteso. La correzione cambierebbe alcuni risultati scientifici e deve essere dichiarata e verificata.

**Numero minimo.** La soglia `n_min` è controllata al primo passaggio. È coerente con il manuale che la descrive come soglia preliminare indipendente dal clipping, ma sorprende chi si aspetta un minimo garantito nel risultato finale. Occorre decidere quale contratto offrire nel nuovo strumento.

**Errore mancante.** In `WeightAverageVector` un errore non valido viene trasformato in zero e poi limitato a una piccola quantità dipendente dai decimali. Nell'esempio questo genera un peso 400 contro 1: la misura priva di errore domina il risultato. È un comportamento da riesaminare, non una politica automaticamente adatta a dati moderni.

**SAO non identificabile a 13 termini.** L'implementazione aggiunge alla base cubica:

\[
r^2=x^2+y^2,\quad xr^2=x^3+xy^2,\quad yr^2=x^2y+y^3.
\]

I termini a destra sono già nella base. Quindi i tredici coefficienti non sono indipendenti: il rango non può superare 10 e lo spazio delle funzioni resta quello cubico. Questo è un fatto algebrico, non soltanto un sospetto di cattivo condizionamento. Un risolutore può ancora produrre predizioni, ma i coefficienti non sono univoci e cambiare solver può cambiarli molto senza cambiare la trasformazione. L'osservazione riguarda specificamente questa implementazione con 13 termini; non invalida automaticamente i fit SAO agli ordini inferiori.

### 5.2 Riscontri statici di implementazione

| Punto | Evidenza e conseguenza |
|---|---|
| Dipendenze datate | `configure.in` richiede GTK 1.2.8 e rifiuta versioni maggiori di 1.2. WCSLIB 2.9 è inclusa nel repository. |
| Percorso senza GSL incompleto | `coordinates.c` e `cataxcorr.c` includono e chiamano GSL anche fuori dai blocchi condizionali; il fallback pubblicizzato non copre più tutto il programma. |
| Accoppiamento con GTK | Anche nel motore compare `gboolean`; aggiornamenti GUI e stato di annullamento attraversano i calcoli. |
| Memoria persa | In `star_list_align` e `model_fit_once`, `if (model->match) free(match)` libera la variabile locale inizialmente NULL anziché l'allocazione precedente del modello. |
| Uscita su errore fragile | L'array `list` nel main viene allocato con `malloc` senza inizializzare tutti i puntatori, ma la pulizia li visita tutti anche dopo errori anticipati. |
| Stringhe e limiti | Buffer fissi e costruzioni `sprintf(buf,"%s...",buf,...)` sono diffuse; queste ultime hanno sovrapposizione sorgente/destinazione non definita dal C. |
| Ordinamenti | Diversi comparatori restituiscono -1 o +1 anche per chiavi uguali, violando il contratto di confronto; i casi di parità richiedono attenzione. |
| Duplicati | Il controllo unicità in `star_list_read` è commentato; CataComb li verifica in un percorso successivo. |
| Legendre | La normalizzazione usa globali `xx0,xx1,yy0,yy1`; non ho trovato assegnazioni di questi estremi nei sorgenti. La disponibilità dell'opzione non ne prova il funzionamento. |
| Errori numerici | Esiti WCS, fit e inversione non sono propagati sistematicamente al chiamante. |
| Qualità riportata | `model_get_rms` calcola quantità locali ma non aggiorna `model->dxdev/dydev`. Dispersione centrata, RMS e riscalamenti usati in output vanno riconciliati prima di certificare le unità dei report. |

I problemi di memoria e portabilità non dimostrano che i risultati storicamente ottenuti siano errati. Identificano condizioni che meritano prove e rendono sconsigliabile usare ogni output del legacy come verità assoluta.

### 5.3 Manuale e default divergono

Il manuale indica SAO e ordine 3 come default. L'inizializzatore effettivo usa POLY e ordine massimo 1; inoltre specificare `-find` modifica l'ordine massimo a 5, tranne MOSAIC che lo riporta a 1. I parametri possono poi essere sovrascritti da altre opzioni. CataComb parte con `n_min=1`, mentre il manuale indica 2. La GUI ha ulteriori percorsi di inizializzazione da includere nella futura caratterizzazione.

Per la compatibilità bisogna quindi archiviare i parametri **effettivi dopo il parsing**, non soltanto una riga di comando o una pagina del manuale.

## 6. Dove potrebbe servire velocità

Senza cataloghi reali e un eseguibile completo non sono disponibili benchmark. Le valutazioni seguenti riguardano la struttura del codice, non tempi misurati.

- MATCH contiene generazione combinatoria e ricerca di triangoli, mitigate da selezioni e arresti. È un probabile nucleo da profilare.
- SHIFT valuta numerose ipotesi e le verifica sulle liste; il costo può crescere molto su campi densi o ipotesi poco vincolate.
- SearchPairs ordina per Y e restringe i candidati. Il costo dipende dalla densità entro le finestre, non soltanto dal numero totale di stelle.
- I fit hanno relativamente pochi coefficienti rispetto al numero di stelle: librerie numeriche compilate sono adatte a questa parte.
- CataComb può spendere tempo in letture ripetute, parsing e allocazioni, oltre che in aritmetica.

Un passaggio a Python non deve trasformare questi cicli direttamente in cicli su oggetti Python. Meglio array numerici compatti, operazioni per blocchi e ricerca spaziale; si conserva in codice compilato soltanto ciò che i profili dimostrano necessario. Va evitata anche una matrice completa di tutte le distanze o di tutti i triangoli, che può consumare memoria eccessiva.

## 7. Le alternative, prima di decidere

Questa è una valutazione progettuale preliminare basata sul codice osservato. Il linguaggio non risolve da solo definizioni statistiche, degenerazioni o politiche di associazione.

| Strada | Quando ha senso per questo progetto | Costo o limite principale |
|---|---|---|
| C modernizzato | Continuità con l'implementazione e necessità di un motore compilato autonomo. | Bisogna comunque rifare separazione dalla GUI, gestione errori, memoria e build. |
| Python con NumPy/SciPy/Astropy | Libreria utilizzabile in analisi astronomiche, automazioni e notebook, con calcoli numerici delegati a librerie appropriate. | I cicli dei triangoli e alcune ricerche richiedono progetto e misure, non traduzione letterale. |
| Python con nucleo C | Migrazione progressiva, mantenendo inizialmente un algoritmo oneroso già noto. | Due linguaggi e distribuzione di componenti compilati; il C richiede prima un'interfaccia pulita. |
| Julia | Gruppo che intende sviluppare algoritmi numerici e mantenere anche gli strumenti in Julia. | Va verificata la convenienza per utenti, manutentori e integrazioni richieste. |
| Rust, anche richiamato da Python | Nuovo nucleo con gestione esplicita dello stato e della memoria, se ci sono requisiti e competenze che giustificano la riscrittura. | Perdita della continuità implementativa e lavoro aggiuntivo sul motore scientifico; non corregge automaticamente gli errori matematici. |

Le primitive moderne esistono, ma non sostituiscono l'intero algoritmo:

- [Astropy WCS](https://docs.astropy.org/en/stable/wcs/) offre trasformazioni WCS e usa WCSLIB; può dare continuità al trattamento della proiezione. Il polinomio custom va comunque rappresentato e verificato separatamente.
- [SciPy KDTree.query_ball_point](https://docs.scipy.org/doc/scipy/reference/generated/scipy.spatial.KDTree.query_ball_point.html) ricerca punti entro una distanza: utile per candidati, non per stabilire il contratto di assegnazione uno-a-uno.
- [NumPy.linalg.lstsq](https://numpy.org/doc/stable/reference/generated/numpy.linalg.lstsq.html) espone rango e valori singolari oltre alla soluzione: utili per rilevare degenerazioni. Il confronto richiede soglie e normalizzazione deliberate.
- [Julia: chiamate a C e Fortran](https://docs.julialang.org/en/v1/manual/calling-c-and-fortran-code/) consente di richiamare una libreria C condivisa, quindi Julia non obbliga a riscrivere tutto insieme.
- [PyO3](https://github.com/PyO3/PyO3) consente moduli nativi Rust richiamabili da Python: Rust può essere una scelta locale per un nucleo, non necessariamente per tutto il prodotto.

L'ipotesi che al momento trovo più promettente è **un'interfaccia e un modello dati Python con motore numerico ben separato**, lasciando aperto quanto conservare in C. È un'ipotesi da verificare con casi reali, non una decisione già presa o una promessa di prestazioni.

## 8. Come decidere con evidenze

1. **Congelare una baseline.** Conservare sorgente, compilatore, librerie e opzioni; rendere eseguibile un percorso batch riproducibile prima di cambiare algoritmi. L'ambiente storico recuperato non deve diventare l'unico futuro ambiente di lavoro.
2. **Selezionare casi reali.** Campo poco affollato, campo denso, forte differenza di scala/rotazione, inversione, sovrapposizione ridotta, coordinate sferiche. Servono anche casi piccoli con verità nota.
3. **Definire cosa deve coincidere.** Associazioni degli oggetti, stelle accettate/scartate, predizioni delle trasformazioni in tutto il campo, statistiche e unità. Il confronto dei soli coefficienti è insufficiente, soprattutto con basi degeneri.
4. **Separare compatibilità e correzioni.** Riprodurre consapevolmente un comportamento storico e introdurre una correzione scientifica sono obiettivi diversi. Ogni differenza deve essere classificata e spiegata.
5. **Prototipare un percorso verticale.** Due cataloghi → allineamento → fit → associazioni → un output leggibile da confrontare. Nessuna riscrittura completa della GUI in questa fase.
6. **Misurare il caso rappresentativo più costoso.** Tempo, memoria, tasso di associazioni corrette, falsi accoppiamenti e stabilità al variare dell'ordine dei cataloghi.
7. **Scegliere la parte compilata solo dopo.** Se gli array e gli indici spaziali bastano, il costo di un altro linguaggio può non servire. Se resta un nucleo dominante, confrontare mantenimento in C e una riscrittura mirata.

I casi di controllo dovrebbero includere cataloghi vuoti, pochi punti, triangoli degeneri, posizioni identiche, ID duplicati/zero, magnitudini mancanti, errori mancanti o negativi, RA sullo zero, scarsa sovrapposizione e modelli non invertibili. Per l'astrometria serve anche una verifica su stelle non usate nel fit: un buon residuo sulle stelle di calibrazione non garantisce un buon modello fuori campione.

Le informazioni che restano decisive per la scelta sono: dimensioni e numero tipico dei cataloghi, frequenza d'uso di MATCH rispetto a SHIFT, importanza dell'interfaccia interattiva, sistemi operativi, precisione richiesta e necessità di eseguire vecchi comandi senza cambiamenti.

## 9. Punti del sorgente da leggere per seguire il ragionamento

| Percorso | Punto di ingresso |
|---|---|
| `src/cataxcorr.c:173` | Main batch. |
| `src/cataxcorr.c:478` | Allineamento iniziale. |
| `src/cataxcorr.c:651` | Registrazione iterativa. |
| `src/cataxcorr.c:889` | Fit finale del modello. |
| `src/findmatch.c:333` | MATCH. |
| `src/findmatch.c:606` | Descrittore del triangolo. |
| `src/findmatch.c:1352` | Ripiego `pedantic`. |
| `src/findshift.c:131` | SHIFT/MOSAIC. |
| `src/findxcorr.c:161` | Associazione e clipping posizionale. |
| `src/coordinates.c:205` | Applicazione del modello. |
| `src/coordinates.c:282` | Inversione numerica. |
| `src/platemodel.c:105` | Base SAO e dipendenze. |
| `src/fitplate.c:296` | Problema di fit effettivamente usato. |
| `src/starlist.c:769` | Aggiornamento cumulativo. |
| `src/starlist.c:932` | Scrittura della tabella. |
| `src/catacomb.c:153` | Main di CataComb. |
| `src/parser.c:269` | Interpretazione delle espressioni. |
| `src/vector_arith.c:1125` | Medie e clipping. |
| `src/vector_arith.c:1282` | Medie pesate. |
| `src/cxc_decode.c:94` | Default effettivi di CataXcorr. |
| `gtk_modules/cxc_data.c:436` | Collegamento tra interfaccia e allineamento. |

## Materiale di verifica

- `run-probes.ps1`: estrazione e compilazione degli esperimenti.
- `legacy-probes.generated.c`: funzioni originali estratte e adattatori sintetici.
- `probe-results.txt`: esiti degli esperimenti.
- `build-check.txt`: arresto della compilazione preliminare sull'ambiente attuale.

I risultati di questa analisi giustificano una modernizzazione, ma non impongono ancora una riscrittura integrale. La parte scientifica da tutelare è la sequenza di decisioni che porta alle associazioni; la parte da riprogettare è il modo in cui tale sequenza viene rappresentata, verificata, resa accessibile e mantenuta.
