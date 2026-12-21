# CataPack manual

CataPack compares astronomical source catalogs, registers their spatial coordinates,
inspects positional residuals and combines associated measurements. The desktop GUI,
command-line tools and Python API share the scientific backend.

**New to CataPack?** Start with [Getting started](getting-started.md). You do not need
to know the column names before importing a catalog. Load the files, assign their
roles once, then choose the operation you need.

```{toctree}
:maxdepth: 2
:caption: Getting started

getting-started
```

```{toctree}
:maxdepth: 1
:caption: User guide

catalogs
fields
alignment
matching
residuals
wcs
photometry
combination
large-catalogs
configuration
```

```{toctree}
:maxdepth: 1
:caption: Understanding and reference

methods
api
cli
troubleshooting
glossary
```

The manual is bundled with the installed release. Search, figures and navigation
work locally; external reference links require a connection. **Help → Manual**
opens this home page; **F1** opens the topic of the current GUI workflow step. In a terminal use
`catapack docs`, `catapack docs --list` or `catapack docs wcs`.

## What this release does not claim

Catalog registration is relative to the supplied reference. A small fitted RMS
does not establish absolute astrometric accuracy. CataPack does not propagate
epochs, infer proper motions, calibrate different photometric bands, solve fields
blindly against an external sky index or modify astronomical images. GPU execution
is not provided. Read [Methods](methods.md) before interpreting a fitted solution.

## Which interface?

| Interface | Best use | Entry point |
|---|---|---|
| GUI | Interactive inspection, manual controls, parameter exploration | `catapack gui` |
| CLI | Repeatable file-based operations | `catapack --help` |
| Python / Jupyter | Pipelines, custom analysis and block processing | `import catapack` |

The three interfaces share one list of processing parameters, so a setting left at its
default has the same value in the GUI, on the command line and in Python (for example
80 sample stars and 3000 trials for alignment, and the same automatic
[working memory](large-catalogs.md#working-memory)). `catapack
<command> --help` shows each default.

GUI role assignments are a convenience of the desktop client. In scripts explicitly
declare `SkyColumns` and pass native column names to the relevant function. Plot
sampling limits never define how many sources are used by the underlying analysis.

## Third-party notices

The bundled documentation assets retain their
[upstream license notices](_static/third-party-notices.txt), including Sphinx,
Furo and the supporting theme, syntax-highlighting and stemming components.
