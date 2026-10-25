# CataComb nella versione Python 0.4.0

Implementazione indipendente del linguaggio a partire dal comportamento
descritto dai sorgenti storici. Parser dedicato, nessun `eval`, import dinamico,
accesso a oggetti Python, indicizzazione o esecuzione di comandi dalle formule.
Le ricette sono dati JSON; i loro percorsi servono a leggere cataloghi locali.

## Matrice del supporto

| Elemento | Supporto e significato |
|---|---|
| `;` | Separazione delle colonne con `from_catacomb`; nomi di uscita separati |
| `Ci_j` | Colonna fisica i (1-based) del catalogo j, nell'ordine degli alias |
| `Ci` | Stessa colonna fisica in tutti i cataloghi; errore se fuori schema |
| `MAG_2`, `MAG_[1,3-5]` | Etichetta in un catalogo o intervallo/lista di cataloghi |
| `MAG` | Colonne con quel nome presenti nei cataloghi, nell'ordine degli alias |
| `C2_1,C2_2` e liste espanse | Primo valore valido, non media |
| `AVE`, `STDEV`, `STERR` | Media aritmetica, deviazione campionaria, errore della media |
| `WAVE`, `WSTDEV`, `WSTERR` | Media pesata, dispersione pesata, errore formale della media |
| `WAVE(valori:errori)` | Liste parallele, con verifica delle lunghezze |
| `WAVE(valori)` | Convenzione storica: colonna fisica successiva come errore; raccomandato usare la forma esplicita |
| `LOG`, `LOG2`, `LOG10`, `EXP`, `SQRT`, `ABS`, `C_SIGN` | Funzioni unarie con parentesi |
| `+ - * / ^` | Aritmetica; potenza associativa a sinistra come nel parser C |
| `l`, `e` | Logaritmo con base ed elevamento a potenza infissi; separarli con spazi (`8 l 2`, `2 e 3`) |
| `ID` | ID della riga di associazione, rappresentato come stringa; non l'ID astronomico di una delle sorgenti |
| `NS` | Maschera dei cataloghi presenti; fino a 64 bit intero, oltre 64 stringa decimale esatta per esportabilità |
| `IN2`, `IN2_[1-4]` | Presenza in almeno due cataloghi del gruppo dichiarato |
| `1 && 2`, `1 || 2` | Nei filtri, interi isolati indicano presenza nel catalogo numerato |
| `!=(2)` | NOT con grafia storica; ammessa anche `!(2)` |
| `< > <= >= == !=` | Estensione: confronti su colonne; qui `!=` infisso è disuguaglianza |
| `a.mag`, `b.mag` | Estensione: riferimenti espliciti mediante alias |
| backtick | Estensione: nome completo con spazi, per esempio `` `a.magnitude V` `` |
| `N_PRESENT`, `COUNT`, `MEDIAN` | Estensioni: conteggio cataloghi, conteggio valori validi, mediana |

Le funzioni sono insensibili a maiuscole/minuscole; nomi fisici delle colonne
e alias sono sensibili al caso. Se un nome fisico coincide con una grafia
storica suffissata, il nome fisico completo ha precedenza. Usare `alias.nome`
per eliminare ambiguità. Le etichette assenti vengono saltate soltanto nella
ricerca di un nome nudo su tutti i cataloghi; selezioni esplicite assenti sono errori.
Nelle espressioni moderne, selezionare `a.colonna` evita espansioni implicite.

## Contratto numerico moderno

- Nessun clipping per default nelle ricette. È attivabile esplicitamente.
- Clipping simmetrico; minimo di misure applicato dopo il clipping.
- Errori nulli, negativi o mancanti esclusi dai pesi, oppure errore esplicito
  tramite `invalid_errors="error"`. Nessuna sostituzione con un errore minuscolo.
- `STDEV`: deviazione campionaria (`ddof=1`), indefinita con una sola misura.
- `STERR`: deviazione campionaria divisa per radice del numero di misure.
- `WSTDEV`: dispersione con denominatore `sum(w)-sum(w²)/sum(w)`;
  non è la formula storica di `WeightAverageVector`.
- `WSTERR`: `sqrt(1/sum(1/error²))`, errore formale per misure indipendenti;
  non la dispersione pesata divisa per radice di n del C.
- Domini non validi, divisioni per zero e overflow generano valori mancanti
  nelle righe interessate; errori di sintassi/tipo/unità interrompono il calcolo.
- `AVE` e `WAVE` operano sui numeri forniti. La media in flusso richiede una
  specifica `photometry` con banda, sistema e confrontabilità dichiarati.
- Unità note incompatibili sono errori; la combinazione fra unità note e
  sconosciute richiede di completare i metadati. Se tutte le unità sono ignote
  il calcolo è numerico: non viene certificata la confrontabilità scientifica.
- Costanti numeriche additive sono interpretate nell'unità dell'altra quantità
  (compatibilità con gli offset del linguaggio storico). Logaritmi/esponenziali
  richiedono input senza unità; per potenze di quantità con unità si richiede
  un esponente letterale. Non si applicano conversioni di sistema fotometrico.
- ID testuali non diventano float. Estrazioni di interi a 64 bit rimangono
  esatte anche con righe assenti. L'aritmetica scientifica usa float64.
- Le liste di ripiego hanno un tipo stabile fra blocchi, anche quando un
  blocco è completamente mancante. Conversioni di unità promuovono i numeri
  interi a float quando necessario. Liste miste di interi con segno e senza
  segno richiedono uno schema normalizzato esplicitamente.
- Flag booleani mancanti non passano un filtro diretto; la negazione di un
  flag mancante rimane mancante. I confronti su valori mancanti danno falso.

Le colonne diagnostiche contengono anche la maschera delle misure usate,
compresi i casi sotto la soglia minima: `valid` dichiara se il risultato finale
è utilizzabile. Non è fornita una propagazione simbolica delle incertezze
delle espressioni aritmetiche o delle covarianze fra cataloghi.

## Perimetro non incluso

Non sono implementati il formato completo dei vecchi file di coincidenze,
l'intero insieme delle opzioni del vecchio eseguibile (formati printf, grafici
XGobi, input in notazione polacca inversa) o una modalità che riproduca tutti
i difetti numerici storici. Gli operatori unari richiedono parentesi esplicite.
Il riferimento `ID` numerico/aritmetico del vecchio programma non viene
replicato: `object_id` e ID esterni sono identificatori esatti, non misure.

Le verifiche indipendenti di media, dispersione e incertezza sono nei test.
Non è stata eseguita una nuova campagna completa di confronti con un eseguibile
CataComb storico; non si dichiara equivalenza numerica integrale.
