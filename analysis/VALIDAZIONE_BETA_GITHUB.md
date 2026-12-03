# Preparazione beta GitHub 0.12.0

> Nota (dicembre 2026): il repository è stato poi trasferito all'account `LR-inaf` e reso
> pubblico come `LR-inaf/CataPack`; questo documento descrive la beta privata della 0.12.0.

Destinazione autorizzata: repository privata `RhoLuke/CataPack`, distinta dalle
repository precedenti. Licenza GPL-2.0-or-later; attribuzione originale Paolo
Montegriffo / INAF Osservatorio Astronomico di Bologna conservata.

## Contenuto e installazione

Distribuzione della suite Python, manuale, test, esempi sintetici e rapporti Markdown.
Esclusi cataloghi personali, archivio C originale, ambienti, credenziali,
configurazioni/db locali, bytecode, binari legacy e risultati grezzi delle analisi.
Controllati elenco Git preparato, pattern di token/chiavi e output dei notebook.

README inglese, istruzioni BETA_TESTING, modulo bug report e pacchetti installabili
preparati. Il launcher Windows non seleziona più cataloghi dimostrativi non inclusi.
Il manuale conserva le licenze integrali degli asset ridistribuiti, rigenerate dai
pacchetti Sphinx/Furo/basic-ng/Pygments/Snowball. Verificate inclusione in wheel e
sdist, licenza SPDX installata, lettura senza Sphinx e round-trip dei cinque formati.

## Verifiche

- Snapshot del contenuto Git esportato in una nuova cartella, senza dati locali:
  **209 test passati, 1 saltato**, Windows/Python 3.12, 138,73 s. Il test saltato
  richiede i cataloghi reali non distribuiti. Sei avvisi Astropy NAXIS=0 preesistenti.
- Corretto un test hover intermittente: bersaglio del puntatore simulato coerente
  tra controlli/antenati e attesa del vero timer Tk fino a due secondi. Nessuna
  modifica al codice di produzione. Dieci test hover/documentazione mirati passati.
- Revisione indipendente completata: licenze degli asset e correzione del test
  verificate; nessuna segnalazione materiale irrisolta.
- Manuale/versione sorgenti coerenti; costruzioni wheel/sdist e twine check passati.

GitHub Actions è configurato per main, pull request e avvio manuale, con matrice
Windows/Linux/macOS e Python 3.10–3.14, più job documentazione. I risultati remoti
vanno consultati su GitHub: questa verifica locale non li anticipa. I push dei tag
non duplicano la matrice del push sul ramo main.

## Artefatti beta

- Wheel SHA256: `b934cdc1f82571840c8c0e313dfedd051a6696022673182c0b9342fa151b829c`
- Sorgenti SHA256: `7f538f5b32af8aadcc286f5b98d1884b1d1c9693e914eeadfbb7ac94aedb1e96`

La beta mantiene versione pacchetto 0.12.0. Non è una release 1.0 e non prevede
pubblicazione su PyPI. I tester accedono alla repository privata tramite invito;
non sono stati aggiunti collaboratori automaticamente.
