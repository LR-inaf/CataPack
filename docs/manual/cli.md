# Command-line reference

Generated from the same parser as `catapack --help`. Use `python -m catapack` if the launcher is not on PATH. Paths containing spaces must be quoted in your shell.

```text
usage: catapack [-h] [-d [FILE]]
                {match,gui,run-recipe,convert,combine,align,solve-wcs,config,run,summary,docs}
                ...

CataPack: sky or common-plane catalog matching (no epoch propagation)

positional arguments:
  {match,gui,run-recipe,convert,combine,align,solve-wcs,config,run,summary,docs}
    match               Associate explicitly declared ICRS coordinates
    gui                 Open the CataPack desktop interface
    run-recipe          Run a saved, source-bound combination recipe
    convert             Convert catalogs, preserving metadata in supported
                        formats
    combine             Combine same-band magnitude columns of a table
    align               Find a planar transform by triangles; right/moving to
                        left/reference
    solve-wcs           Calibrate pixel positions against a supplied ICRS
                        catalog
    config              Check a configuration file (catapack -d writes one)
    run                 Run a job on many catalogs: align, match, wcs and
                        combine
    summary             Show again the report of the last run in a results
                        folder
    docs                Open the versioned offline manual

options:
  -h, --help            show this help message and exit
  -d [FILE], --default-config [FILE]
                        Print the commented default configuration file, or
                        write it to a new FILE
```

## match

```text
usage: catapack match [-h] [--left-id LEFT_ID] [--left-ra LEFT_RA]
                      [--left-dec LEFT_DEC] [--left-ra-unit LEFT_RA_UNIT]
                      [--left-dec-unit LEFT_DEC_UNIT]
                      [--left-epoch LEFT_EPOCH] [--left-profile {hugs}]
                      [--left-format {csv,tsv,whitespace,fits,parquet,hdf5}]
                      [--left-hdu LEFT_HDU] [--left-dataset LEFT_DATASET]
                      [--right-id RIGHT_ID] [--right-ra RIGHT_RA]
                      [--right-dec RIGHT_DEC] [--right-ra-unit RIGHT_RA_UNIT]
                      [--right-dec-unit RIGHT_DEC_UNIT]
                      [--right-epoch RIGHT_EPOCH] [--right-profile {hugs}]
                      [--right-format {csv,tsv,whitespace,fits,parquet,hdf5}]
                      [--right-hdu RIGHT_HDU] [--right-dataset RIGHT_DATASET]
                      [--frame {icrs}] [--radius-arcsec X]
                      [--policy {unique,greedy,all,probabilistic}]
                      [--false-matches X] [--right-mag RIGHT_MAG]
                      [--max-candidates N] --output OUTPUT
                      [--results-format {csv,txt}] [--overwrite] [--disk]
                      [--working-memory-mb X] [--rows-per-block N]
                      [--workers N] [--plane] [--radius X] [--unit TEXT]
                      [--left-x LEFT_X] [--left-y LEFT_Y] [--right-x RIGHT_X]
                      [--right-y RIGHT_Y]
                      left right

positional arguments:
  left
  right

options:
  -h, --help            show this help message and exit
  --left-id LEFT_ID     Optional external ID; otherwise use local row indices
  --left-ra LEFT_RA
  --left-dec LEFT_DEC
  --left-ra-unit LEFT_RA_UNIT
  --left-dec-unit LEFT_DEC_UNIT
  --left-epoch LEFT_EPOCH
                        Informational position epoch; no propagation
  --left-profile {hugs}
  --left-format {csv,tsv,whitespace,fits,parquet,hdf5}
  --left-hdu LEFT_HDU   FITS table name or index
  --left-dataset LEFT_DATASET
                        HDF5 table/group path
  --right-id RIGHT_ID   Optional external ID; otherwise use local row indices
  --right-ra RIGHT_RA
  --right-dec RIGHT_DEC
  --right-ra-unit RIGHT_RA_UNIT
  --right-dec-unit RIGHT_DEC_UNIT
  --right-epoch RIGHT_EPOCH
                        Informational position epoch; no propagation
  --right-profile {hugs}
  --right-format {csv,tsv,whitespace,fits,parquet,hdf5}
  --right-hdu RIGHT_HDU
                        FITS table name or index
  --right-dataset RIGHT_DATASET
                        HDF5 table/group path
  --frame {icrs}        Explicit interpretation of both coordinate systems
  --radius-arcsec X     Sky matching radius [arcsec]
  --policy {unique,greedy,all,probabilistic}
                        Assignment of candidates; probabilistic accepts one-
                        to-one pairs at --false-matches percent (left =
                        reference) and the radius is then the initial search
                        radius (default unique)
  --false-matches X     Probabilistic policy: largest expected false-match
                        fraction [%] (default 1)
  --right-mag RIGHT_MAG
                        Probabilistic policy: comparison magnitude column (σ
                        is fitted per magnitude)
  --max-candidates N    Largest number of candidate pairs kept in memory
                        (default 1000000)
  --output OUTPUT
  --results-format {csv,txt}
                        Result tables as CSV or as space-aligned plain text
                        with a '#' header
  --overwrite
  --disk                Stream sources and results to a new directory
  --working-memory-mb X
                        Working memory for blocks, buffers and caches; empty
                        for automatic: one eighth of the RAM (or of the job's
                        memory limit on a shared server), at least 256 MiB
                        [MiB]
  --rows-per-block N, --batch-size N
                        Rows processed per block; empty to derive it from the
                        working memory
  --workers N           Parallel workers (-1 = all processors) (default 1)
  --plane               Match columns already in a common native/registered
                        plane
  --radius X            Planar matching radius, in --unit
  --unit TEXT           Unit of the planar radius and coordinates (default
                        pixel)
  --left-x LEFT_X
  --left-y LEFT_Y
  --right-x RIGHT_X
  --right-y RIGHT_Y
```

## gui

```text
usage: catapack gui [-h] [--demo] [file]

positional arguments:
  file        Job file (.toml) to open: its catalogs, roles and settings; the
              results are not read

options:
  -h, --help  show this help message and exit
  --demo      Preselect the supplied catalogs in the working directory
```

## run-recipe

```text
usage: catapack run-recipe [-h] [--inspect] [--preview PREVIEW]
                           [--rows-per-block N] [--working-memory-mb X]
                           [--stream]
                           [--part-format {csv,tsv,txt,parquet,fits,hdf5}]
                           [--expression EXPRESSION]
                           [--names NAMES [NAMES ...]] [--selection SELECTION]
                           [--overwrite]
                           recipe [output]

positional arguments:
  recipe
  output                Catalog file, or new directory with --stream

options:
  -h, --help            show this help message and exit
  --inspect             Validate sources and print the execution plan
  --preview PREVIEW     Only examine the first N associated objects
  --rows-per-block N, --batch-size N
                        Rows processed per block; empty to derive it from the
                        working memory
  --working-memory-mb X
                        Working memory for blocks, buffers and caches; empty
                        for automatic: one eighth of the RAM (or of the job's
                        memory limit on a shared server), at least 256 MiB
                        [MiB]
  --stream              Write a dataset of result blocks without collecting
                        the output
  --part-format {csv,tsv,txt,parquet,fits,hdf5}
  --expression EXPRESSION
                        Override output with semicolon-separated CataComb
                        expressions
  --names NAMES [NAMES ...]
                        Output names for --expression
  --selection SELECTION
                        Override presence/quality selection expression
  --overwrite
```

## convert

```text
usage: catapack convert [-h] [--id ID] [--profile {hugs}] [--hdu HDU]
                        [--dataset DATASET] [--overwrite]
                        [--working-memory-mb X] [--rows-per-block N]
                        input output

positional arguments:
  input
  output

options:
  -h, --help            show this help message and exit
  --id ID
  --profile {hugs}
  --hdu HDU
  --dataset DATASET
  --overwrite
  --working-memory-mb X
                        Working memory for blocks, buffers and caches; empty
                        for automatic: one eighth of the RAM (or of the job's
                        memory limit on a shared server), at least 256 MiB
                        [MiB]
  --rows-per-block N, --batch-size N
                        Rows processed per block; empty to derive it from the
                        working memory
```

## combine

```text
usage: catapack combine [-h] [--id ID] [--profile {hugs}] [--hdu HDU]
                        [--dataset DATASET] [--overwrite]
                        [--working-memory-mb X] [--rows-per-block N] --columns
                        COLUMNS [COLUMNS ...] [--errors ERRORS [ERRORS ...]]
                        [--space {magnitude,flux}] [--sigma X] [--min-count N]
                        input output

positional arguments:
  input
  output

options:
  -h, --help            show this help message and exit
  --id ID
  --profile {hugs}
  --hdu HDU
  --dataset DATASET
  --overwrite
  --working-memory-mb X
                        Working memory for blocks, buffers and caches; empty
                        for automatic: one eighth of the RAM (or of the job's
                        memory limit on a shared server), at least 256 MiB
                        [MiB]
  --rows-per-block N, --batch-size N
                        Rows processed per block; empty to derive it from the
                        working memory
  --columns COLUMNS [COLUMNS ...]
                        Comparable magnitude columns
  --errors ERRORS [ERRORS ...]
  --space {magnitude,flux}
                        Average magnitudes directly, or relative fluxes
                        10^(-0.4 m) converted back (default magnitude)
  --sigma X             Symmetric sigma clipping; empty for none
  --min-count N         Fewest valid measurements that give a combined value
                        (default 1)
```

## align

```text
usage: catapack align [-h] [--moving-id MOVING_ID] [--moving-profile {hugs}]
                      [--moving-x MOVING_X] [--moving-y MOVING_Y]
                      [--moving-priority MOVING_PRIORITY]
                      [--reference-id REFERENCE_ID]
                      [--reference-profile {hugs}] [--reference-x REFERENCE_X]
                      [--reference-y REFERENCE_Y]
                      [--reference-priority REFERENCE_PRIORITY]
                      [--reference-sky] --tolerance X [--initial-tolerance X]
                      [--degree 1-9] [--max-stars N] [--max-trials N] --output
                      OUTPUT [--model MODEL] [--pairs PAIRS] [--overwrite]
                      [--strategy {triangles,local,auto,icp}]
                      [--rejection {clip,ransac}] [--workers N] [--disk]
                      [--working-memory-mb X] [--rows-per-block N]
                      [--initial-model INITIAL_MODEL] [--auto]
                      [--max-degree 1-9]
                      moving reference

positional arguments:
  moving
  reference

options:
  -h, --help            show this help message and exit
  --moving-id MOVING_ID
  --moving-profile {hugs}
  --moving-x MOVING_X
  --moving-y MOVING_Y
  --moving-priority MOVING_PRIORITY
                        Optional brightness/priority column; lower first
  --reference-id REFERENCE_ID
  --reference-profile {hugs}
  --reference-x REFERENCE_X
  --reference-y REFERENCE_Y
  --reference-priority REFERENCE_PRIORITY
                        Optional brightness/priority column; lower first
  --reference-sky       Interpret reference X/Y as ICRS degrees, project TAN
                        in arcsec
  --tolerance X         Fit tolerance: largest distance of an accepted pair,
                        in reference-plane units (arcsec with --reference-sky)
  --initial-tolerance X
                        Search tolerance of the first, affine pass; empty to
                        use the fit tolerance
  --degree 1-9          Polynomial degree of the plate model (1 = affine)
                        (default 1)
  --max-stars N         Stars of each catalog sampled to find the initial
                        triangles (default 80)
  --max-trials N        Largest number of triangle hypotheses tested (default
                        3000)
  --output OUTPUT
  --model MODEL
  --pairs PAIRS
  --overwrite
  --strategy {triangles,local,auto,icp}
                        Initialization: triangles, local triangles, automatic,
                        or ICP from --initial-model (default triangles)
  --rejection {clip,ransac}
                        Outlier rejection of the fit (default clip)
  --workers N           Parallel workers (-1 = all processors) (default 1)
  --disk                Refine source catalogs in a new disk result directory
  --working-memory-mb X
                        Working memory for blocks, buffers and caches; empty
                        for automatic: one eighth of the RAM (or of the job's
                        memory limit on a shared server), at least 256 MiB
                        [MiB]
  --rows-per-block N, --batch-size N
                        Rows processed per block; empty to derive it from the
                        working memory
  --initial-model INITIAL_MODEL
                        Saved PlateTransform JSON, required by --strategy icp
  --auto                Two-pass Auto-align: the initial tolerance (or
                        --tolerance) is the initial search radius; degree,
                        tolerance, sample and rejection are chosen from the
                        data (in memory only)
  --max-degree 1-9      Highest degree Auto-align considers (default 7)
```

## solve-wcs

```text
usage: catapack solve-wcs [-h] [--moving-profile {hugs}]
                          [--moving-priority MOVING_PRIORITY]
                          [--reference-priority REFERENCE_PRIORITY]
                          [--max-stars N] [--moving-x MOVING_X]
                          [--moving-y MOVING_Y] [--reference-ra REFERENCE_RA]
                          [--reference-dec REFERENCE_DEC] --pixel-origin {0,1}
                          --tolerance X [--sip-degree 2-5]
                          [--validation-threshold X]
                          [--strategy {triangles,local,auto}]
                          [--working-memory-mb X] [--rows-per-block N]
                          moving reference output

positional arguments:
  moving
  reference
  output

options:
  -h, --help            show this help message and exit
  --moving-profile {hugs}
  --moving-priority MOVING_PRIORITY
  --reference-priority REFERENCE_PRIORITY
  --max-stars N         Stars of each catalog sampled to find the initial
                        triangles (default 100)
  --moving-x MOVING_X
  --moving-y MOVING_Y
  --reference-ra REFERENCE_RA
  --reference-dec REFERENCE_DEC
  --pixel-origin {0,1}  Pixel coordinate of the first pixel centre (0 or 1)
  --tolerance X         Discovery tolerance [arcsec]
  --sip-degree 2-5      TAN-SIP distortion order (independent of the alignment
                        degree, which may reach 9); empty for TAN only
  --validation-threshold X
                        Holdout p95 limit [arcsec]
  --strategy {triangles,local,auto}
                        Initialization (default auto)
  --working-memory-mb X
                        Working memory for blocks, buffers and caches; empty
                        for automatic: one eighth of the RAM (or of the job's
                        memory limit on a shared server), at least 256 MiB
                        [MiB]
  --rows-per-block N, --batch-size N
                        Rows processed per block; empty to derive it from the
                        working memory
```

## config

```text
usage: catapack config [-h] {show} ...

positional arguments:
  {show}
    show      Print every catalog and value after the layers, with where each
              one came from

options:
  -h, --help  show this help message and exit
```

## run

```text
usage: catapack run [-h] [--steps STEP[,STEP...]] [--set SECTION.NAME=VALUE]
                    [--reference REFERENCE] [--comparisons PATH [PATH ...]]
                    [--output OUTPUT] [--overwrite]
                    [-q | -v | --verbosity {0,1,2,3}] [--json]
                    [--working-memory-mb X] [--rows-per-block N]
                    [file]

Run the job of a configuration file (catapack -d writes one), or one given by
--reference and --comparisons. Exit code: 0 all catalogs completed, 1 some
failed, 2 nothing was run.

positional arguments:
  file                  Job file (TOML)

options:
  -h, --help            show this help message and exit
  --steps STEP[,STEP...]
                        Steps to run, in order: align, match, wcs, combine.
                        Later steps use the results in the folder
  --set SECTION.NAME=VALUE
                        Change a parameter for this run, e.g. align.degree=3
                        (repeatable)
  --reference REFERENCE
                        Reference catalog: a file, or a catalog of the job
                        file
  --comparisons PATH [PATH ...]
                        Comparison catalogs, without a job file; wildcards are
                        allowed
  --output OUTPUT       Results folder (default: that of the job file, or
                        results)
  --overwrite           Replace the results of the steps already run
  -q, --quiet           Show only what did not complete and the final outcome
  -v, --verbose         Also show the choices of Auto-align, warnings and
                        whole notes; -vv everything
  --verbosity {0,1,2,3}
                        Level of detail: 0 is -q, 1 the default, 2 is -v, 3 is
                        -vv (default: that of the job file)
  --json                Print the summary as JSON on standard output, and the
                        report on standard error
  --working-memory-mb X
                        Working memory for blocks, buffers and caches; empty
                        for automatic: one eighth of the RAM (or of the job's
                        memory limit on a shared server), at least 256 MiB
                        [MiB]
  --rows-per-block N, --batch-size N
                        Rows processed per block; empty to derive it from the
                        working memory
```

## summary

```text
usage: catapack summary [-h] [-q | -v | --verbosity {0,1,2,3}] [path]

Show again the report of the last run in a results folder, as catapack run
printed it.

positional arguments:
  path                  Results folder, or the job file that names it
                        (default: results)

options:
  -h, --help            show this help message and exit
  -q, --quiet           Show only what did not complete and the final outcome
  -v, --verbose         Also show the choices of Auto-align, warnings and
                        whole notes; -vv everything
  --verbosity {0,1,2,3}
                        Level of detail: 0 is -q, 1 the default, 2 is -v, 3 is
                        -vv (default: that of the job file)
```

## docs

```text
usage: catapack docs [-h] [--list] [--path]
                     [{alignment,api,catalogs,cli,combination,configuration,fields,glossary,index,large-catalogs,matching,methods,photometry,quickstart,residuals,roles,troubleshooting,wcs}]

positional arguments:
  {alignment,api,catalogs,cli,combination,configuration,fields,glossary,index,large-catalogs,matching,methods,photometry,quickstart,residuals,roles,troubleshooting,wcs}

options:
  -h, --help            show this help message and exit
  --list                List available topic identifiers
  --path                Print the HTML path without opening a browser
```
