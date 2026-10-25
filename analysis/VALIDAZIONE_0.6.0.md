# CataPack 0.6.0 — importazione e ruoli delle colonne

25 ottobre 2026.

Import GUI limitato a file, profilo e HDU/dataset. Il comando globale
**Choose columns...** configura dopo il caricamento ID esterno, RA/Dec ICRS,
unita angolari ed epoca informativa, anche per gli input aggiuntivi della
combinazione. I menu mostrano le colonne realmente caricate. Cambiare ruoli
invalida risultati, allineamenti, controlli manuali e binding delle ricette;
conserva gli input aggiuntivi. Nessuna propagazione automatica delle epoche.

API: `Catalog.from_dataframe(df)` e `read_catalog(path)` non richiedono ID.
`with_columns(id_column=..., sky=...)` assegna i ruoli successivamente, senza
cambiare identita o ordine delle righe. Gli ID sintetici derivano dalle righe
originali a base zero; non sovrascrivono colonne esistenti e non consentono
unioni di stelle tramite ID tra cataloghi distinti. I vecchi argomenti espliciti
rimangono disponibili; il profilo HUGS conserva il proprio ID documentato.

CSV/TSV senza ID dichiarato conservano il testo esatto per consentire scelte
successive senza perdere zeri iniziali o precisione. Le operazioni numeriche
convertono le misure richieste, mantenendo gli ID esclusi dall'aritmetica.
Flag e confronti testuali non dipendono dalla dimensione dei blocchi.
Le ricette salvano opzioni di import, schema esplicito e ruoli successivi.

## Verifiche

- Suite completa: **128 passati in 39,10 secondi**, con directory temporanea
  locale `.tmp/roles/full-final` (il temp esterno presenta restrizioni di rename).
- Copertura: CSV/TSV/FITS/Parquet/HDF5 privi di ID; collisioni del nome interno;
  ID globali tra blocchi, filtri e proiezioni; tabelle vuote e ID mancanti;
  ID tardivi con zeri iniziali e interi oltre 2^53; matching senza ID esterno;
  protezione delle unioni tramite indici locali; ricette e schemi senza header;
  override degli ID binari esportati; confronti con conversioni di unita;
  flag True/False e 1/0, valori mancanti, interpretazione mista con blocchi
  da 1, 2 e 100 righe; flusso GUI import/ruoli/matching, input aggiuntivi,
  invalidazione dei risultati e conservazione delle unita nel dialogo.
- Revisione indipendente in sola lettura conclusa dopo due cicli di correzione:
  **nessun difetto materiale aperto**, 30 test mirati passati dal revisore.
- Cataloghi forniti: 14.552 e 204.038 righe; caricamento senza ruoli di cielo,
  assegnazione successiva e matching unique a 0,3 arcsec: 9.434 candidati,
  3.494 coppie accettate, mediana 0,010523825 arcsec. Tempo totale 1,64 secondi.
- `pip check` valido; help CLI conferma ID opzionali nel matching.
- Wheel: `dist/catapack-0.6.0-py3-none-any.whl`.

## Ambiente

Sorgenti editable aggiornati; riaprire la GUI per caricare la versione 0.6.0.
Nessuna finestra dell'utente chiusa e nessuna reinstallazione dei launcher in
uso. I metadati dell'installazione editable possono ancora indicare 0.5.0,
come documentato in VALIDAZIONE_0.5.1.md; gli import puntano ai sorgenti 0.6.0.
Il wheel e disponibile per un'installazione separata o successiva.

MegaMemory non disponibile e cartella priva di radice Git: contesto verificato
sui sorgenti, senza usare memorie di altri progetti. Decisione conservata in
`docs/decisions/post-import-column-roles.md`.
