# Command-line reference

Generated from the same parser as `catapack --help`. Use `python -m catapack` if the launcher is not on PATH. Paths containing spaces must be quoted in your shell.

```text
usage: catapack [-h]
                {match,gui,run-recipe,convert,combine,align,solve-wcs,docs}
                ...

CataPack: sky or common-plane catalog matching (no epoch propagation)

positional arguments:
  {match,gui,run-recipe,convert,combine,align,solve-wcs,docs}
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
    docs                Open the versioned offline manual

options:
  -h, --help            show this help message and exit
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
                      [--frame {icrs}] [--radius-arcsec RADIUS_ARCSEC]
                      [--policy {unique,greedy,all,probabilistic}]
                      [--false-matches FALSE_MATCHES] [--right-mag RIGHT_MAG]
                      [--max-candidates MAX_CANDIDATES] --output OUTPUT
                      [--results-format {csv,txt}] [--overwrite] [--disk]
                      [--working-memory-mb WORKING_MEMORY_MB]
                      [--workers WORKERS] [--plane] [--radius RADIUS]
                      [--unit UNIT] [--left-x LEFT_X] [--left-y LEFT_Y]
                      [--right-x RIGHT_X] [--right-y RIGHT_Y]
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
  --radius-arcsec RADIUS_ARCSEC
  --policy {unique,greedy,all,probabilistic}
                        probabilistic: accept one-to-one pairs at --false-
                        matches percent (left = reference); the radius is then
                        the initial search radius
  --false-matches FALSE_MATCHES
                        Probabilistic policy: largest expected false-match
                        fraction, in percent (default 1)
  --right-mag RIGHT_MAG
                        Probabilistic policy: comparison magnitude column (σ
                        is fitted per magnitude)
  --max-candidates MAX_CANDIDATES
  --output OUTPUT
  --results-format {csv,txt}
                        Result tables as CSV or as space-aligned plain text
                        with a '#' header
  --overwrite
  --disk                Stream sources and results to a new directory
  --working-memory-mb WORKING_MEMORY_MB
  --workers WORKERS
  --plane               Match columns already in a common native/registered
                        plane
  --radius RADIUS       Planar radius in --unit
  --unit UNIT
  --left-x LEFT_X
  --left-y LEFT_Y
  --right-x RIGHT_X
  --right-y RIGHT_Y
```

## gui

```text
usage: catapack gui [-h] [--demo]

options:
  -h, --help  show this help message and exit
  --demo      Preselect the supplied catalogs in the working directory
```

## run-recipe

```text
usage: catapack run-recipe [-h] [--inspect] [--preview PREVIEW]
                           [--batch-size BATCH_SIZE]
                           [--working-memory-mb WORKING_MEMORY_MB] [--stream]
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
  --batch-size BATCH_SIZE
  --working-memory-mb WORKING_MEMORY_MB
                        Numeric workspace target; inputs still reside in RAM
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
                        input output

positional arguments:
  input
  output

options:
  -h, --help         show this help message and exit
  --id ID
  --profile {hugs}
  --hdu HDU
  --dataset DATASET
  --overwrite
```

## combine

```text
usage: catapack combine [-h] [--id ID] [--profile {hugs}] [--hdu HDU]
                        [--dataset DATASET] [--overwrite] --columns COLUMNS
                        [COLUMNS ...] [--errors ERRORS [ERRORS ...]]
                        [--space {magnitude,flux}] [--sigma SIGMA]
                        [--min-count MIN_COUNT]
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
  --columns COLUMNS [COLUMNS ...]
                        Comparable magnitude columns
  --errors ERRORS [ERRORS ...]
  --space {magnitude,flux}
  --sigma SIGMA         Symmetric clipping; disabled by default
  --min-count MIN_COUNT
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
                      [--reference-sky] --tolerance TOLERANCE [--degree 1-9]
                      [--max-stars MAX_STARS] [--max-trials MAX_TRIALS]
                      --output OUTPUT [--model MODEL] [--pairs PAIRS]
                      [--overwrite] [--strategy {triangles,local,auto,icp}]
                      [--rejection {clip,ransac}] [--workers WORKERS] [--disk]
                      [--working-memory-mb WORKING_MEMORY_MB]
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
  --tolerance TOLERANCE
                        Reference-plane units (arcsec with --reference-sky)
  --degree 1-9          Polynomial degree of the plate model (1 = affine)
  --max-stars MAX_STARS
  --max-trials MAX_TRIALS
  --output OUTPUT
  --model MODEL
  --pairs PAIRS
  --overwrite
  --strategy {triangles,local,auto,icp}
  --rejection {clip,ransac}
  --workers WORKERS
  --disk                Refine source catalogs in a new disk result directory
  --working-memory-mb WORKING_MEMORY_MB
  --initial-model INITIAL_MODEL
                        Saved PlateTransform JSON, required by --strategy icp
  --auto                Two-pass Auto-align: --tolerance is the initial search
                        radius; degree, tolerance, sample and rejection are
                        chosen from the data (in memory only)
  --max-degree 1-9      Highest degree Auto-align considers (default 7)
```

## solve-wcs

```text
usage: catapack solve-wcs [-h] [--moving-profile {hugs}]
                          [--moving-priority MOVING_PRIORITY]
                          [--reference-priority REFERENCE_PRIORITY]
                          [--max-stars MAX_STARS] [--moving-x MOVING_X]
                          [--moving-y MOVING_Y] [--reference-ra REFERENCE_RA]
                          [--reference-dec REFERENCE_DEC] --pixel-origin {0,1}
                          --tolerance TOLERANCE [--sip-degree {2,3,4,5}]
                          [--validation-threshold VALIDATION_THRESHOLD]
                          [--strategy {triangles,local,auto}]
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
  --max-stars MAX_STARS
  --moving-x MOVING_X
  --moving-y MOVING_Y
  --reference-ra REFERENCE_RA
  --reference-dec REFERENCE_DEC
  --pixel-origin {0,1}
  --tolerance TOLERANCE
                        Arcsec discovery tolerance
  --sip-degree {2,3,4,5}
                        TAN-SIP distortion order (independent of the alignment
                        degree, which may reach 9)
  --validation-threshold VALIDATION_THRESHOLD
                        Holdout p95 limit in arcsec
  --strategy {triangles,local,auto}
```

## docs

```text
usage: catapack docs [-h] [--list] [--path]
                     [{alignment,api,catalogs,cli,combination,fields,glossary,index,large-catalogs,matching,methods,photometry,quickstart,residuals,roles,troubleshooting,wcs}]

positional arguments:
  {alignment,api,catalogs,cli,combination,fields,glossary,index,large-catalogs,matching,methods,photometry,quickstart,residuals,roles,troubleshooting,wcs}

options:
  -h, --help            show this help message and exit
  --list                List available topic identifiers
  --path                Print the HTML path without opening a browser
```
