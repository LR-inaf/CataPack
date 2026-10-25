# CataPack 0.5.0 — revisione della GUI

25 ottobre 2026. Modifiche alla GUI e alla navigazione: algoritmi scientifici,
cataloghi originali e sorgenti C invariati.

## Sei richieste realizzate

1. `Catalogs`: due anteprime etichettate e indipendenti, fino a 150 record per
   catalogo. La tabella precedente mostrava solo il riferimento.
2. Niente toolbar: zoom rettangolare con trascinamento sinistro, rotella
   centrata sul cursore, pan destro, doppio clic/Home per ripristinare le viste.
3. `Fields & pairs`: un campo comune con cerchi pieni, triangoli vuoti e
   collegamenti distinti; visibilità indipendente dei cataloghi e delle coppie.
   Sorgente delle coppie e catalogo attivo espliciti. Coordinate del fit separate
   dalla visualizzazione; trasformazioni mostrate solo nel piano corretto.
4. `Residuals`: aspect auto/equal sui pannelli XY, estendibile esplicitamente
   con `All panels`. Colorbar esclusa; valori e statistiche invariati.
5. Descrizioni ritardate su tutti gli input iniziali e sui dialoghi aggiuntivi;
   cancellazione su uscita, clic, perdita del fuoco o distruzione. Nei grafici
   istruzioni permanenti evitano popup che coprano le sorgenti.
6. GUI in inglese, inclusi messaggi, dialoghi e temi. I valori salvati
   Scuro/Chiaro e Colonne sono migrati alla lettura.

Per input pixel/cielo non registrati si mostra il riferimento spiegando
l'assenza del confronto. `Add by ID…` consente comunque di introdurre nuove
identificazioni note tramite ID esatto o `row:N`, riga originale a base uno.
ID duplicati richiedono la riga; `id:` forza un ID letterale. Entrambe le
sorgenti e i vincoli sono validati prima di cambiare le coppie. Dopo il fit
il confronto appare nel piano del riferimento.

## Verifiche finali

**103 test passati in 20,74 secondi**. Widget Tk reali e callback Matplotlib
verificano gesti, centri comuni e RA 360°/0°, identità delle righe, livelli
nascosti, predizioni trasformate, aspect, migrazione, temi e tooltip.
Calibrazione manuale pixel→cielo e cielo→pixel verificata attraverso il
percorso per ID, incluse righe riordinate e ID duplicati.

La revisione indipendente ha rilevato una scelta iniziale del piano non valida
per input misti e due descrizioni mancanti in CataComb. Corretti con regressioni.
Il secondo e ultimo ciclo ha verificato anche il percorso per ID: nessun
difetto materiale residuo; 12 test indipendenti superati.

La verifica visiva successiva dell'autore ha ristretto l'aspect predefinito ai
pannelli XY (estensione esplicita a tutti) e protetto i limiti numerici dai
rettangoli ausiliari di navigazione. Aggiustamenti coperti dalla suite finale;
non è stato aperto un terzo ciclo di revisione.

`analysis/validate_v05.py` verifica i controller senza input al desktop:
14.552/204.038 sorgenti, due anteprime da 150 righe, 3.494 coppie accettate a
0,3 arcsec con politica unique. Nel campo completo si disegnano 14.552/30.000
sorgenti e fino a 3.000 coppie. Lo zoom recupera sorgenti dai dati completi;
campionamento e visibilità non modificano analisi o associazioni.

Artefatti in `outputs/v05`: campo nei due temi, residui auto/equal e rapporto
JSON. Ispezionati sul desktop il grafico condiviso e l'interfaccia inglese in
una finestra di prova. Le istanze già aperte conservano i moduli precedenti:
riavviare la GUI per caricare l'ultima versione.

## Contesto

Applicate project-context, software-design e ralph-review; computer-use per
la verifica desktop. Serena attivato sulla radice assoluta corretta.
MegaMemory non disponibile; workspace privo di una radice Git. Nessuna
memoria esterna riutilizzata. ADR: `docs/decisions/gui-interactions.md`.
Documentazione Matplotlib consultata tramite Context7, API verificate anche
sulla versione locale 3.11.2.
