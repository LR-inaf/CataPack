# Revisione indipendente di CataPack 0.12.0

Data: 25 novembre 2026. Commit analizzato: `2c9646d` (main, albero pulito).
Ambiente: Windows 11, Python 3.12.3, numpy 2.5.4, pandas 3.1.0, scipy 1.18.1,
astropy 8.0.2. Gli script di prova usati sono riportati in sintesi nella sezione 6.

## 1. Che cosa fa il progetto

CataPack è la modernizzazione in Python (≈7.000 righe in `src/catapack`, 210 test)
della suite C/GTK CataPack 2.2.0 di P. Montegriffo (INAF-OAS Bologna, 2001–2006).
Lavora su **cataloghi di sorgenti già misurate**, non su immagini. La catena è:

| Fase | Modulo | Cosa fa |
|---|---|---|
| Import | `io.py`, `binary_io.py`, `text_layout.py` | CSV/TSV/testo, FITS, Parquet, HDF5; ruoli colonna espliciti; ID e righe sorgente stabili |
| Allineamento | `alignment.py`, `registration.py` | Triangoli (similitudine), RANSAC, ICP, fit polinomiale normalizzato grado 1–5 con clipping MAD; proiezione TAN |
| Matching | `matching.py`, `disk.py` | Ricerca su sfera (vettori 3D + KD-tree) o su piano comune; politiche `unique`/`greedy`/`all`; versione su disco con SQLite |
| WCS | `astrometry.py` | TAN o TAN-SIP via Astropy, holdout spaziale 20%, flag di estrapolazione |
| Fotometria | `photometry.py` | Medie in magnitudine o flusso, pesate, clipping simmetrico, `min_count` dopo il clipping |
| Combinazione | `associations.py`, `expressions.py`, `combination.py` | Equivalente di CataComb: parser Pratt sicuro, ricette JSON versionate e legate al contenuto delle sorgenti |
| Grandi dati | `storage.py`, `source_registration.py` | Cache Parquet, associazioni e registrazione in streaming (QR incrementale) |
| Interfacce | `gui*.py`, `cli.py` | GUI Tkinter/Matplotlib, CLI, manuale Sphinx offline |

### Rispetto agli obiettivi dichiarati

Gli obiettivi (README, `analysis/ANALISI_LEGACY.md`, `PIANO_EVOLUZIONE.md`) sono
in larga parte **raggiunti**, e in diversi punti il port corregge consapevolmente
difetti documentati del legacy:

- clipping simmetrico (il C era asimmetrico), `min_count` applicato dopo il clipping,
  errori mancanti esclusi invece di diventare pesi enormi;
- base polinomiale a termini indipendenti con controllo di rango (il SAO a 13
  termini era degenere);
- associazioni con politiche esplicite e diagnosi di ambiguità (il legacy era solo greedy);
- RA medio circolare per il centro TAN (il legacy usava min/max aritmetici);
- nessuna sentinella implicita (`0.000`, `99.999`): le esclusioni sono dichiarate;
- limite di 64 cataloghi superato (NS diventa stringa oltre 64).

La comunicazione dei limiti scientifici (niente propagazione d'epoca, niente
blind solving, registrazione relativa al riferimento) è onesta e coerente fra
codice, docstring e manuale. Il round-trip di formati e metadati è solido
(verificato: CSV/TSV/FITS/Parquet/HDF5 con nulli `Int64`, `string`, `boolean`).

Le lacune rispetto agli obiettivi sono nella sezione 3: la verifica multipiattaforma
non è mai avvenuta, e due comportamenti numerici di default possono produrre
risultati sbagliati senza segnalarlo.

## 2. Stato delle verifiche

- **Test locali: 210 passati** in 70 s (Windows, Python 3.12, pandas 3.1). Unici avvisi:
  `FITSFixedWarning` di Astropy su WCS senza immagine, innocui.
- **CI GitHub mai eseguita.** L'unico run (`40246397429`, 25/10/2026) è fallito in
  3–4 s su tutti i 16 job: *"The job was not started because recent account payments
  have failed or your spending limit needs to be increased"*. README e BETA_TESTING
  parlano di matrice Windows/Linux/macOS × 3.10–3.14 "configurata": oggi nessuna
  combinazione diversa da Windows/3.12 è verificata, né il percorso pandas 2.x
  (`constraints/python310.txt`).

## 3. Bug nel nucleo scientifico (verificati)

### B1 — ALTA: `solve_wcs(refit_all=True)`, il default, reinserisce outlier non filtrati
`astrometry.py:218-222`. Il clipping lavora solo sulle coppie di training; poi
`calibration |= holdout` aggiunge **tutte** le coppie di holdout, comprese le
identificazioni errate, e rifà il fit senza alcuna reiezione.
Prova: 300 coppie con il 10% scambiato. Errore vero sulle stelle buone:
`refit_all=False` → 0,00 mas; `refit_all=True` → **1,49" RMS, 3,04" max**
(9 coppie errate rientrate). Il report di validazione resta quello del modello
senza holdout, quindi il WCS esportato è peggiore di quanto dichiarato.
Colpisce GUI e CLI. Correzione: applicare all'holdout la stessa soglia
(mediana + 4·MAD del modello di training) prima del refit, e registrare quante
coppie di holdout sono state escluse.

### B2 — MEDIA (affidabilità): inizializzazione per triangoli senza priorità fragile
`alignment.py:173-189`. Senza priorità si usa il *farthest-point sampling*,
indipendente sui due cataloghi. Questo campionamento sceglie i punti estremi,
cioè proprio bordi e sorgenti spurie, che non sono in comune fra i due cataloghi.
Successi su 12 realizzazioni:

| Caso | Senza priorità | Con magnitudine |
|---|---:|---:|
| Sovrapposizione 100%, nessuna spuria | 12/12 | — |
| Sovrapposizione 100%, 200 spurie | 7/12 | 12/12 |
| Sovrapposizione 60%, 200 spurie | **0/12** | 12/12 |

La GUI usa già la magnitudine come priorità predefinita (`gui_roles.py:25`).
API `align`/`register_catalogs` e CLI `align`/`solve-wcs` invece no.
Correzione: emettere un avviso esplicito quando la priorità manca. Come
alternativa al FPS, usare un campionamento a griglia casuale ma riproducibile.
Documentare nel manuale che la priorità è di fatto necessaria.

### B3 — MEDIA: controllo "RA wrap" applicato alla colonna sbagliata
`registration.py:49-55`. Con `sky_seed_radius`, per il riferimento si controlla
`np.ptp(reference_columns[0])`, che può essere X in pixel, invece di `reference.sky.ra`.
Prova: catalogo mobile in RA/Dec e riferimento con X/Y in pixel (≈1800 px) e
cielo dichiarato. Risultato: *"The reference crosses the RA wrap"* anche se il
campo è a RA≈150°. Correzione: usare sempre `cat.sky.ra`.

### B4 — BASSA: RA fuori da [0, 360) trattata come invalida
`matching.py:152`, `disk.py:87`. RA = −0,0001° o 360,0° genera `MatchError`; con
`invalid="exclude"` la riga resta esclusa, quindi 2 coppie invece di 3. Alcuni
cataloghi usano RA in [−180, 180). Correzione: normalizzare `ra % 360` dopo la
conversione, rifiutando solo i valori non finiti.

### B5 — BASSA: contatore dei tentativi RANSAC sovrastimato di 1
`alignment.py:261`. Con l'arresto anticipato restituisce `trial+1` dopo il `break`:
risultano 2 tentativi invece di 1. Il valore entra solo nella diagnostica.

### B6 — BASSA: `-2^2` vale 4
In `expressions.py` il meno unario ha precedenza 9, maggiore della potenza (8).
La convenzione matematica dà −4. È coerente con il commento sulla potenza "storica"
associativa a sinistra (`2^2^3 = 64`), ma nessuna delle due regole è nel manuale.
Va verificato contro CataComb e poi documentato o corretto.

## 4. Bug nella GUI

La revisione dei moduli `gui*.py` è stata delegata a un agente indipendente. Ho
verificato direttamente nel codice i punti 1 e 4; gli altri sono riportati come
segnalati, con riferimenti puntuali. Il threading è corretto: i worker non toccano Tk.

| # | Gravità | Problema | Dove |
|---|---|---|---|
| G1 | **Alta** | Cambiare scheda può **cancellare le coppie di controllo manuali**. Se `render()` fallisce, ad esempio con display RA/Dec su cataloghi solo pixel, `views` resta vuoto. Tornando su *Fields & pairs*, `_tab_changed` chiama `reset_catalogs()`, che azzera controlli e specifiche di fit. | `gui.py:713`, `gui_plots.py:229-241` |
| G2 | Media | Ogni cambio di scheda rifà il render completo: perde lo zoom e riproietta i cataloghi 4 volte sul thread UI. | `gui.py:714-718`, `gui_plots.py:302-315` |
| G3 | Media | Clic su una riga di Matching (cielo originale): riproiezione completa di entrambi i cataloghi sul thread UI. | `gui_plots.py:756-760, 859` |
| G4 | Media | Errori invisibili: nessun `report_callback_exception`, mentre `catapack-gui` gira con pythonw senza console. `render()` imposta `drawing=True` senza `finally`. `_poll` perde il traceback. | `gui.py:376-380`, `gui_plots.py:297-331` |
| G5 | Media | Chiusura o *Cancel* durante un export: i thread daemon vengono uccisi, il CSV è scritto in place e quindi resta troncato. *Cancel* dopo una scrittura completata riporta "Cancelled". | `gui.py:354-359, 788-795`, `io.py:254` |
| G6 | Bassa-media | Dialoghi WCS, Combination e Large non modali: se l'app è occupata l'azione viene scartata in silenzio, e i ruoli X/Y possono essere quelli vecchi. | `gui.py:602, 633`, `gui_large.py:95` |
| G7 | Bassa-media | Dopo un nuovo match le tabelle di fotometria e combinazione mostrano ancora i risultati vecchi. | `gui.py:525` |
| G8 | Bassa | La finestra Large catalogs, chiusa durante l'esecuzione, produce un errore Tcl; si possono aprire più istanze. | `gui_large.py:127-131` |
| G9 | Bassa | Tema scuro: TRadiobutton in hover, combobox già aperte, sfondo del dialogo WCS. | `gui_theme.py:63-67` |
| G10 | Bassa | I binding della rotellina si accumulano a ogni refresh dei ruoli. | `gui_layout.py:38-50` |
| G11 | Bassa | Messaggio di errore fuorviante per un raggio di seed non valido; Profile editabile, per cui "HUGS" scritto a mano viene ignorato. | `gui.py:555, 212, 400` |

## 5. Miglioramenti consigliati (non bug)

1. **Ripristinare la CI** (billing o repository pubblico) o, in alternativa, eseguire
   localmente almeno Linux/3.10 con i vincoli pandas<3, prima di invitare altri tester.
   Correggere nel frattempo README e BETA_TESTING: oggi la matrice non è verificata.
2. **Prestazioni del matching su disco.** Risultati identici a quelli in memoria, ma
   ~12× più lento (200k×200k: 0,9 s contro 10,6 s; l'83% del tempo è nell'inserimento dei
   candidati). `disk.py:271-286` esegue un `executemany` per **ogni stella**, e ricostruisce
   un KD-tree per ogni coppia (batch, foglia). Vettorizzare per foglia e inserire un
   solo blocco per batch dovrebbe dare un ordine di grandezza.
3. **`DiskAssociations.combine`** (`storage.py:181-192`) rilegge per ogni blocco
   ogni partizione Parquet toccata. Gli indici secondari sono sparsi, quindi l'I/O cresce
   circa come N²/dimensione partizione. Serve un ordinamento dei link o una cache LRU delle parti.
4. **Duplicazione della logica di assegnazione** (`unique`/`greedy`/`all`) in tre punti:
   `crossmatch`, `crossmatch_planar`, `disk`. Estrarre una funzione comune; la parità
   tra le versioni è oggi garantita solo dai test.
5. **Leggibilità.** Alcuni moduli (`matching.crossmatch_planar`, `source_registration`,
   `disk`, `storage`) usano righe compresse con `;` e nomi di una lettera. È un ostacolo
   reale per contributori esterni e per la revisione scientifica.
6. **Manuale del linguaggio di espressioni.** `combination.md` mostra solo pochi
   esempi. Mancano operatori e precedenze, funzioni (`LOG*`, `EXP`, `SQRT`, `C_SIGN`,
   `MEDIAN`, `COUNT`), simboli speciali (`ID`, `NS`, `N_PRESENT`, `INk_[…]`), la semantica
   di ripiego delle liste e l'errore implicito "colonna successiva" di `WAVE`.
7. **Fingerprint delle ricette** (`combination.py:29-37`): include `str(dtype)` e
   `hash_pandas_object`, che cambiano tra pandas 2 e 3. Una ricetta salvata con pandas 2
   potrebbe risultare "stale" con pandas 3. Va verificato e, se serve, normalizzato.
8. **Scrittura atomica** di CSV ed export (file temporaneo + `os.replace`), come già
   avviene per le directory WCS e su disco.
9. **GUI: livello unico di errori e log** su file per utente; un modello di stato con
   versioni e invalidazione mirata (risolve G1–G3 e G7); preferenze in una cartella di
   configurazione per utente invece di `Path.cwd()`.

## 7. Piano d'azione proposto

**Fase 1 — correttezza (prima di distribuire la beta ad altri)**
1. B1: clipping dell'holdout prima del refit + test di regressione con coppie errate.
2. G1: reset solo se cambiano i cataloghi + test che le coppie manuali sopravvivano a
   un errore di render. G4: `try/finally` su `drawing` e `report_callback_exception`.
3. B3, B4, B5: piccole correzioni con test dedicati.
4. G5: export atomico; *Cancel* che non mente sul risultato; conferma alla chiusura se busy.

**Fase 2 — verifica e affidabilità**
5. Ripristinare la CI ed eseguire la matrice completa, incluso il lane pandas 2.x.
   Aggiornare README e BETA_TESTING con lo stato reale.
6. B2: avviso senza priorità in API/CLI; valutare un campionamento alternativo; aggiungere
   alla suite i casi "spurie + sovrapposizione parziale".
7. Fingerprint delle ricette tra pandas 2 e 3 (punto 7).
8. B6: confronto con CataComb su precedenza di unario e potenza; documentare la scelta.

**Fase 3 — prestazioni e manutenibilità**
9. Inserimento vettoriale nel matching su disco; I/O di `DiskAssociations.combine`.
10. G2/G3/G7: modello di stato GUI con cache delle proiezioni e invalidazione.
11. Fattorizzare le politiche di assegnazione; riformattare i moduli compressi.
12. Manuale completo del linguaggio di espressioni; aggiornare
    `docs/decisions/gui-interactions.md`, che descrive ancora i pannelli residui rimossi.

## 6. Prove eseguite in questa revisione

(script in una cartella temporanea, non nel repository)

1. WCS con 300 coppie di cui 10% scambiate, `initial_pairs`, `refit_all` False/True.
2. `align` su campo 800 stelle ruotato 23° e scalato 1,3, con/senza 200 sorgenti spurie,
   sovrapposizione 100%/60%, con/senza priorità di magnitudine, 12 realizzazioni ciascuno.
3. `crossmatch` con RA = −0,0001° e 359,9999°.
4. `ransac_affine` su dati perfetti (conteggio tentativi).
5. Round-trip CSV/TSV/FITS/Parquet/HDF5 con nulli tipizzati e unità.
6. Espressioni: `-2^2`, `A.m^2^3`, `A.m e 2`, `WAVE(m)` con errore implicito.
7. `crossmatch` vs `crossmatch_to_disk` su 50k e 200k sorgenti.

## 8. Stato delle correzioni (25 novembre 2026, non ancora committate)

Fase 1 completata, ogni punto con test di regressione (suite: 218 passati, erano 210):

| Punto | Correzione | Test |
|---|---|---|
| B1 | Holdout filtrato con lo stesso limite del training prima del refit; nuovi campi `holdout_refit_limit_arcsec`, `holdout_rejected_from_refit`, colonna `final_calibration` | `test_refit_all_never_admits_wrong_holdout_pairs` |
| B3 | Controllo RA wrap sulla colonna RA dichiarata | `test_sky_seeds_with_pixel_reference_columns_are_not_an_ra_wrap` |
| B4 | RA normalizzata modulo 360 in memoria, su disco e nella vista GUI | `test_periodic_ra_conventions_match_in_memory_and_on_disk` |
| B5 | Conteggio reale dei tentativi RANSAC | `test_ransac_reports_trials_actually_run` |
| Export | CSV/TSV + sidecar scritti su file temporanei e poi pubblicati (atomico) | `test_interrupted_csv_export_keeps_previous_files` |
| G1 | Reset del workspace solo se cambiano i cataloghi | `test_failed_render_and_tab_switch_keep_manual_controls` (fallisce sul codice precedente) |
| G4 | `render()` con `finally`; nuovo `gui_log.py`: log rotante per utente e dialogo per errori nei callback Tk; traceback dei worker nel log; errore priorità WCS gestito | `test_unexpected_callback_errors_are_logged_and_shown` |
| G5 | Lavoro completato non più riportato come "Cancelled"; conferma alla chiusura durante un'operazione | `test_completed_work_is_not_reported_as_cancelled` |
| CI | README e BETA_TESTING dichiarano che nessun run remoto è stato completato | — |

Manuale WCS aggiornato e manuale offline rigenerato (`build_manual.py --check` pulito).
Restano aperti: ripristino della CI (decisione di account), B2, B6, punti 2–7 e 9b–9c
della sezione 5, G2, G3 e G6–G11.
