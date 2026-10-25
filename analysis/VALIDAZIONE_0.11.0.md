# Validazione CataPack 0.11.0 — matching nel piano comune e hover

## Esito

200 test passati in 81,71 secondi su Windows/Python 3.12.3. Sei avvisi Astropy
per header WCS autonomi senza immagine sono già noti dalla 0.10.0. Revisione
indipendente completata con un ciclo correttivo; nessun finding materiale residuo.

## Nuovo flusso verificato

Matching offre Auto, Original sky, Aligned plane e Native plane. Auto sceglie
il piano della registrazione disponibile; in assenza di registrazione usa le
coordinate celesti originali solo quando dichiarate su entrambi gli input.
Native plane è una dichiarazione esplicita di un sistema già condiviso. Non si
assume automaticamente che pixel di due immagini diverse siano confrontabili.

Dopo un allineamento pixel/pixel o pixel/cielo, Find matches usa le coordinate
trasformate senza richiedere nuove RA/Dec o modificare le colonne originali. Il
raggio è espresso nell'unità effettiva del riferimento, con valori ricordati per
unità. Ricalcola candidati e politiche globali unique/greedy/all: non copia il
sottoinsieme di coppie utilizzate dal fit. Original sky resta selezionabile.

MatchResult conserva i Catalog originali per identità/righe, fotometria e
AssociationSet, con snapshot readonly delle coordinate cercate. I risultati
planari hanno distance/residual_x/residual_y e coordinate cercate nella loro
unità, non un falso separation_arcsec. Il manifesto documenta frame/unità e
modello quando disponibile. crossmatch sferico mantiene il formato precedente.

Residui e highlight gestiscono anche candidati planari e pixel, senza costruttori
SkyCoord obbligatori. Combination e fotometria ricevono gli stessi abbinamenti
posizionali. Un nuovo allineamento invalida risultati di matching registrato e
fotometria che usavano il modello precedente, anche nelle tabelle visualizzate.
Le associazioni ad ulteriori input GUI richiedono un riferimento ICRS comune o
link espliciti tramite API; un raggio pixel non viene reinterpretato come angolo.

API: crossmatch_planar, crossmatch_planar_to_disk. CLI: match --plane --radius
--unit e colonne --left-x/--left-y/--right-x/--right-y, anche --disk. La ricerca
su disco riusa partizioni adattive e assegnazione SQLite globale; i campi planari
sono esportati come distance con unità e colonne native nel manifesto.

## Caso reale NGC6749

Input originali invariati, riferimento 2.789 righe e confronto 181.412 righe.
Configurazione di inizializzazione e fit identica alla 0.10.2: priorità gmag,
m6061c(6) con 0 escluso dal solo campione; grado 5, 80 stelle, tolleranza 0,3
arcsec, triangles/clip. Il confronto non dichiara SkyColumns.

- Allineamento: 1653 coppie del fit.
- Matching successivo Auto, raggio 0,05 arcsec nel TAN registrato, unique:
  2667 candidati, 2663 accettati,
  4 candidati ambigui.
- Mediana distanza: 0.004414 arcsec;
  percentile 95: 0.035779 arcsec.
- Input preservati; RA/Dec del confronto non usate per il matching registrato.

Le coppie aggiuntive non sono automaticamente identità certificate; il matcher
applica distanza e politica nel piano scelto. Il controllo posthoc di ID della
0.10.2 riguardava le coppie del fit, non la validazione di tutte le nuove coppie.
Riproduzione in analysis/validate_ngc6749_pixel_sky.py e report JSON associato.

## Hover e regressioni

Hover aggiunti su etichette File/Profile/HDU, intestazione Import, tabs Import/
Column roles e titoli dei gruppi Identity/Spatial reference/Photometry, oltre ai
singoli campi. Il contenuto del tooltip segue il tab sotto il puntatore, con
riattivazione quando la spiegazione cambia. Test Tk verificano binding e finestre.

La revisione ha rilevato un errore di unità nel riavvio di allineamenti sky-seeded:
il nuovo raggio in gradi veniva letto come arcsec. Corretto convertendo le unità
angolari, oppure usando il raggio arcsec memorizzato quando il campo corrente è
in pixel. Test specifico: primo fit RA/Dec, raggio trasformato in gradi, secondo
fit riuscito; conversione e cache pixel controllate. Il raggio per gli input extra
viene catturato prima del worker, senza chiamate Tk fuori dal thread GUI.

Test aggiuntivi: verità nota pixel/pixel e pixel/cielo senza sky nel confronto,
nuova ricerca su tutte le sorgenti, native già comuni senza fit, politiche globali,
ID duplicati, budget/cancel/invalidi, export senza sky, parità disco/memoria,
CLI nativa e disco, residui/highlight, combinazione/fotometria e reset dei dati.

## Distribuzione

Wheel e sdist costruiti, twine check passato. Wheel catapack-0.11.0-py3-none-any.whl, SHA256 21a337e249201555a93a3ab778fcfb1f0da8fe5deaf3fde2164162cd4692fcae.
Smoke test isolato nel precedente ambiente clean010 aggiornato al nuovo wheel,
senza reinstallare i launcher della GUI principale. Nessuna pubblicazione PyPI;
verifiche effettive su Windows, altre piattaforme affidate alla matrice CI predisposta.
