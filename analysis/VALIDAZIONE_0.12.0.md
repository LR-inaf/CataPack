# CataPack 0.12.0 — manuale offline

Implementato il manuale inglese Sphinx/MyST/Furo con guida introduttiva, workflow
GUI, metodi/interpretazione, riferimento API/CLI, troubleshooting e glossario.
Sono inclusi 18 file HTML, 52 risorse nel manifest, 47 esportazioni API e 60
metodi/proprietà pubblici verificati tramite le rispettive ancore HTML. Le tre
schermate della GUI provengono da un'istanza di prova con 100 stelle sintetiche,
nei temi chiaro e scuro. Nessun catalogo personale è necessario ai tutorial.

## Accesso e distribuzione

- Documentation apre l'indice nel browser; F1 risolve la scheda corrente e le
  finestre Import setup, WCS e Large catalogs. I tooltip restano disponibili.
- `catapack docs [topic]`, `--list` e `--path` condividono il risolutore locale.
  Sono verificati topic sconosciuti, percorsi con spazi, manifest danneggiati,
  versioni discordanti e browser indisponibile.
- La wheel e l'archivio sorgente includono HTML, risorse e download. Non richiedono
  Sphinx in esecuzione o durante l'installazione normale dal sorgente precompilato.
- Python 3.11+ è richiesto soltanto per rigenerare con l'extra docs. Il comando
  `tools/build_manual.py --check` rileva modifiche a manuale, codice, script e
  notebook scaricabili, oltre alla versione. API e CLI derivano dal codice reale.

## Verifiche eseguite localmente

- Suite completa: **210 test passati**, 367,10 s, Windows/Python 3.12. Restano i sei
  avvisi Astropy preesistenti sui WCS autonomi senza immagine (`NAXIS=0`).
- Dopo l'ultima correzione autodoc: **7 test documentazione passati**, compresa la
  copertura delle ancore dei 60 metodi/proprietà; nessun metodo pubblico privo di
  docstring nel controllo mirato. Nessun calcolo scientifico è stato modificato.
- Costruzione finale Sphinx con `-W --keep-going`: riuscita senza avvisi irrisolti.
  Verificati collegamenti/ancore/risorse locali e assenza di asset HTML da CDN.
- Chrome headless, profilo temporaneo separato, `file://` ed external DNS bloccato:
  indice, metodi/formule, tutorial/immagini e ricerca funzionanti. La ricerca
  `ransac` restituisce cinque pagine. Evidenza locale in `.tmp/manual-browser`.
  Non sono state modificate impostazioni di rete o profili browser dell'utente.
- Notebook eseguito con kernel Jupyter temporaneo dell'interprete del progetto:
  100 match registrati e 100 coppie su disco. Output locale in
  `.tmp/manual-notebook-executed.ipynb`. Il kernel emette avvisi del proprio runtime
  Windows; l'esecuzione delle celle è completata senza errori.
- Tutorial Python e comandi CLI verificati: matching cielo/cielo, registrazione
  pixel/cielo, pixel/pixel, controlli manuali, WCS/holdout, fotometria, combinazione
  e percorsi su disco. I dati sintetici non misurano accuratezza su campi reali.
- Wheel e sdist installati in due ambienti virtuali nuovi con dipendenze runtime;
  Sphinx assente, manuale/manifest/metodi API presenti, `pip check` pulito.
  Round-trip CSV, TSV, FITS, Parquet e HDF5 passato in entrambi gli ambienti.
  L'intero tutorial e l'avvio GUI sono passati anche nell'ambiente della wheel.
- Wheel/sdist costruiti e `twine check` passato; nessun bytecode Python incluso
  nella wheel. La matrice CI e un job documentazione sono predisposti, non eseguiti
  remotamente da questa sessione. Nessuna nuova prova locale Linux/macOS.

## Revisione indipendente

Prima revisione e due cicli di correzione/revisione eseguiti. Corrette le
segnalazioni: nome `prog=catapack` nell'help generato, fingerprint del notebook,
documentazione dei soli indici unici per DiskCatalog.get_rows e opzioni autodoc
adiacenti alla direttiva. L'ultima correzione è stata verificata con il test di
copertura HTML dei metodi e negli artefatti installati; non è stato avviato un
ulteriore ciclo di revisione indipendente. Non restano segnalazioni note irrisolte.

## Artefatti

- `dist/catapack-0.12.0-py3-none-any.whl`
  SHA256 `07173f0d65db071f1ce3f36c1dabab647c62fdc10b51aa04e55bf8f6209d97c4`
- `dist/catapack-0.12.0.tar.gz`
  SHA256 `4cd59761e537df10e4fa83a9d03704822682eed39e53c9cc1e51c5887f11e89a`

Versione mantenuta pre-1.0. Nessuna pubblicazione PyPI, sito online, traduzione o
manuale PDF effettuati. La valutazione scientifica/della release 1.0 resta distinta.
