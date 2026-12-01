# Troubleshooting

| Symptom | Check and next action |
|---|---|
| File not recognized | Inspect Setup / preview in the import window; check content, separator and header rather than only extension |
| FITS has multiple tables | Select a table HDU by name or zero-based index; an image is not a catalog |
| External HDF5 does not load | Specify its internal dataset/column-group path and check the supported table structure |
| Columns look shifted or first star vanished | Verify separator and whether the first record is a header |
| Duplicate header names changed | Use the disambiguated names shown in the preview and role selectors |
| No source ID column | Leave External ID blank; local row indices are generated |
| Alignment roles appear wrong | Apply Catalogs → Column roles; changing display plane does not reconfigure fitting |
| Too few initialization stars | Check non-finite priority values, documented sentinel exclusions, common footprint and ranking |
| Triangles fail | Inspect overlap and geometry; try meaningful priorities or recognized manual controls before increasing degree |
| Both Sky inputs fail to initialize | Check ICRS units, epoch differences and Matching radius used for sky seeds |
| Matching asks for RA/Dec after pixel alignment | Choose Auto or Aligned plane, not Original sky; ensure registration is still current |
| Native matching produces nonsense | Raw X/Y must already share one physical frame; otherwise register first |
| Many candidates, few unique matches | `unique` rejects crowded ambiguous neighborhoods; inspect candidates/radius before changing policy |
| Perfect fit, bad outer field | Check sample coverage, model degree, extrapolation and independent validation |
| WCS off by roughly one pixel | Verify origin 0/1 with the catalog producer; use the same convention when applying the WCS |
| No band averages | Declare magnitude, uncertainty and Band / system label in Column roles, then compute accepted Matching pairs |
| No `_ERR` column | Some measurement in the expression has no uncertainty: add it in Column roles or the Uncertainties field |
| Recipe will not reload | Keep original source files/sidecars unchanged; fingerprints protect association identity |
| Memory use exceeds working budget | Budget is not a hard process limit; avoid collected outputs and inspect candidate volume |
| Output already exists | Choose a new folder or an explicitly supported overwrite option; do not erase inputs to retry |
| GUI will not start | Install the Python distributor's Tkinter/Tcl/Tk components; use CLI/API meanwhile |
| `catapack` command not found | Activate the environment or try `python -m catapack` |
| Documentation browser fails | Use `catapack docs --path` and open that HTML file manually |
| Manual missing or version mismatch | Reinstall the matching wheel; developers rebuild with `python tools/build_manual.py` |

## Reporting a reproducible problem

Record CataPack/Python/OS versions, interface used, file format and selected table,
applied column roles/units, algorithm settings, expected behavior and exact error.
Prefer a small synthetic or anonymized reproducer. Preserve source files and output
manifests; a screenshot alone cannot establish coordinate units or correspondence
identity. Do not share private catalog contents without permission.

## Updating and building the manual

Normal users read prebuilt HTML. Contributors use Python 3.11+ for the documentation
toolchain, install the docs extra (`python -m pip install -e ".[docs]"`), and run:

```console
python tools/build_manual.py
python tools/build_manual.py --check
```

The builder derives API/CLI references from code, builds with warnings treated as
errors and replaces only the generated package manual. `--check` detects source
or version changes since generation. Include source and generated documentation
in release changes. Do not manually edit packaged HTML or expect pip to rebuild it.
