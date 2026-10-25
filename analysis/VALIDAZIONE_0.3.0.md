# CataPack 0.3.0: mappe, residui, coppie manuali e temi

Data: 25 ottobre 2026. Nessun catalogo originale o sorgente legacy modificato.

## Funzioni aggiunte

- Due campi affiancati, con coordinate indipendenti: pixel/colonne, RA/Dec o TAN.
- Continuità di RA attorno al centro, orientazione facoltativa verso sinistra,
  zoom, pan, cronologia delle viste ed esportazione grafica.
- Disegno limitato e aggiornato dopo lo zoom dai dati completi; i limiti non
  modificano le sorgenti usate nell'analisi. Anche l'overlay viene ricampionato
  rispetto alla regione visibile.
- Selezione di stelle effettivamente disegnate tramite distanza sullo schermo,
  identificazione della riga originale e coppie uno-a-uno. Rimozione, azzeramento,
  salvataggio e caricamento verificato delle coppie.
- API `ControlPairs` e `align_from_pairs`, con fit diretto e raffinamento
  opzionale che preserva i controlli confermati.
- Sovrapposizione del catalogo trasformato quando il piano corrisponde a quello
  del fit; nessun overlay implicito fra sistemi incompatibili.
- Residui vettoriali con amplificazione dichiarata, dispersione ΔX/ΔY,
  istogrammi e modulo lungo il campo. Matching senza fit e residui del modello
  sono distinti esplicitamente.
- Temi chiaro/scuro estesi ai grafici e controlli di navigazione, con preferenze
  locali. Le mappe usano colori diversi per riferimento e confronto.

## Verifiche

La suite comprende 56 test, inclusi quelli della versione precedente.
I test grafici condividono un solo interprete Tcl/Tk, come l'applicazione reale,
e aprono finestre di prova separate in quell'interprete.

Le nuove prove controllano fit da tre stelle e predizioni su punti indipendenti,
raffinamento con controlli protetti, ID ripetuti, riordino dei cataloghi,
salvataggio delle coppie e rifiuto di sorgenti cambiate.

I test della GUI usano widget reali con worker: selezione tramite coordinate
schermo, fit manuale, overlay, residui, esportazione della figura, cambio dei
temi, preferenze e zoom che recupera una stella non presente nel campione
inizialmente disegnato. Le prove storiche restano nella suite.

La GUI è stata anche aperta sul desktop e controllata con Computer Use sui due
cataloghi, verificando il caricamento e le mappe RA/Dec. Il controllo visivo ha
portato a riservare spazio esplicito a navigazione e pulsanti manuali, evitando
che venissero nascosti dal grafico sui monitor meno alti.

## Prova controllata sui cataloghi completi

`analysis/validate_v03.py` esegue i controller senza inviare input al desktop.
Carica 14.552 e 204.038 sorgenti, sceglie otto coppie da un precedente matching
geometrico e verifica il percorso manuale X/Y HUGS→TAN del riferimento. Il test
non equivale a otto identificazioni confermate indipendentemente da un astronomo.

Per questo campione e il modello affine: rango 3, condizionamento circa 3,97,
RMS X/Y circa 0,050 / 0,086 arcsec. Il risultato è una verifica operativa del
flusso, non una certificazione di accuratezza o una scelta ottimale di stelle.
Il fit polinomiale e la verifica fuori campione della versione precedente
rimangono prove distinte.

Le mappe mantengono tutte le sorgenti per il calcolo, ma disegnano nel campo
completo 14.552 punti di riferimento e 30.000 del confronto. Gli artefatti sono
in `outputs/v03`: coppie JSON, mappe nei due temi, residui e rapporto numerico.

## Limiti da interpretare correttamente

- Con tre coppie affini, un residuo quasi nullo è atteso per costruzione: servono
  altre stelle per valutare la bontà dell'identificazione e della trasformazione.
- Le coordinate celesti vengono fittate su TAN, non con un polinomio diretto in
  RA/Dec. Le sorgenti fuori dall'emisfero proiettabile non possono essere usate
  per quel fit, anche se la vista RA/Dec può mostrarle.
- Un fit salvato usa le coordinate del piano di ingresso. Per l'ingresso celeste
  va ricreata la proiezione indicata nelle viste salvate; il catalogo esportato
  conserva tale provenienza. Il centro TAN di riferimento è nel modello.
- Il picking nei campi affollati richiede zoom: identifica il punto disegnato più
  vicino, non determina l'identità astrofisica.
- La densità di disegno limitata non costituisce elaborazione fuori memoria.
  Epoche, moti propri e linguaggio CataComb completo restano sviluppi futuri,
  descritti in `analysis/PROSSIMI_PASSI.md`.
