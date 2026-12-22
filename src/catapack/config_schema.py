"""Keys allowed in a CataPack configuration file, and the checks shared by every part of it.

Processing parameters (``[align]``, ``[match]``, ...) are not listed here: their
names, types and defaults come from the single parameter list (parameters.py).
"""
import difflib

from .errors import CataPackError
from .parameters import ParameterError, parameter, section


class ConfigError(CataPackError, ValueError):
    """A configuration file that cannot be used, with the file and the place named."""


FORMAT = 1
STEPS = ("align", "match", "wcs", "combine")
#: Folder of each step inside the output folder.
STEP_FOLDERS = {"align": "alignment", "match": "matching", "wcs": "wcs", "combine": "combination"}
OUTPUT_FORMATS = ("parquet", "fits", "hdf5", "csv", "txt")
SPATIAL = ("sky", "xy", "none")
#: Sections whose parameters a profile or a catalog may change for its own catalogs.
CATALOG_SECTIONS = ("align", "match", "wcs")

TOP_KEYS = {"format", "catapack_version", "include", "run", "output", "defaults", "profile", "catalog",
            "align", "match", "wcs", "combine", "performance", "view"}
CATALOG_KEYS = {"file", "files", "exclude", "name", "alias", "reference", "profile", "id", "read", "roles",
                *CATALOG_SECTIONS}
PROFILE_KEYS = {"id", "read", "roles", *CATALOG_SECTIONS}
DEFAULTS_KEYS = {"id", "read", "roles"}
RUN_KEYS = {"steps", "verbosity"}
OUTPUT_KEYS = {"directory", "format", "overwrite"}
COMBINE_EXTRA = {"recipe", "outputs", "columns", "selection", "uncertainties", "detail_columns"}

#: How to read a file: options of catapack.open_catalog, with their meaning.
READ_HELP = {
    "format": "csv, tsv, whitespace, fits, parquet or hdf5; empty to recognise it from the file",
    "hdu": "FITS table: name or zero-based index",
    "dataset": "HDF5 table: path inside the file",
    "profile": "hugs for the HUGS catalog schema",
    "header": "true, false or 'auto': whether the first record holds the column names",
    "header_line": "line number (from 1) that holds the column names",
    "skip_lines": "lines skipped at the start of the file",
    "skip_footer": "lines skipped at the end of the file",
    "delimiter": "one separator character, e.g. ','",
    "comment": "comment character ('' for none)",
    "names": "column names, when the file has none",
    "preserve_text": "keep numbers as text, with their exact digits",
    "null_values": "missing-value markers per column, e.g. { mag = [99.999] }",
    "find_null_values": "true or false: look for repeated markers such as 99.999 in the magnitudes (default true)",
}
READ_FORMATS = ("csv", "tsv", "whitespace", "fits", "parquet", "hdf5")
READ_KEYS = set(READ_HELP)

#: Column roles, as in Catalogs > Column roles of the GUI.
ROLE_HELP = {
    "spatial": "positions used for alignment: sky (RA/Dec), xy (native columns) or none",
    "x": "native X column (e.g. pixels)",
    "y": "native Y column",
    "unit": "unit of x and y, e.g. pixel",
    "ra": "right ascension column (ICRS)",
    "dec": "declination column (ICRS)",
    "ra_unit": "unit of ra, e.g. deg or hourangle",
    "dec_unit": "unit of dec, e.g. deg",
    "epoch": "position epoch, informational (e.g. J2016.0)",
    "magnitude": "magnitude column",
    "error": "magnitude uncertainty column",
    "band": "band label: catalogs with the same label are comparable (@band in expressions)",
    "priority": "column that ranks sources for the initial search (default: the magnitude)",
    "priority_exclude": "values of the priority column left out of the initial search",
    "pos_err": "positional uncertainties: { form, a, b, c, unit, percent, ra }",
}
ROLE_KEYS = set(ROLE_HELP)
POS_ERR_KEYS = {"form", "a", "b", "c", "unit", "percent", "ra"}
#: Roles that name a column of the file, checked when the files are inspected.
COLUMN_ROLES = ("x", "y", "ra", "dec", "magnitude", "error", "priority", "pos_err.a", "pos_err.b", "pos_err.c")
#: Roles proposed from the column names when the file does not set them.
PROPOSED_ROLES = ("x", "y", "ra", "dec", "magnitude", "error")


def suggestion(name, allowed):
    """'; did you mean 'x'?' for the closest allowed name, else the list of allowed names."""
    close = difflib.get_close_matches(str(name), sorted(allowed), n=1)
    if close:
        return f"; did you mean {close[0]!r}?"
    return "; expected one of " + ", ".join(sorted(allowed)) + "."


def check_table(value, where):
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a table (key = value lines), not {type(value).__name__}.")
    return value


def check_keys(table, allowed, where):
    """ConfigError naming the first key of table that is not allowed, with the closest allowed one."""
    check_table(table, where)
    for key in table:
        if key not in allowed:
            raise ConfigError(f"{where}: unknown key {key!r}" + suggestion(key, allowed))


def check_settings(table, sections, where):
    """{"align": {"degree": 3}} -> {"align.degree": 3}, every value checked by the parameter list."""
    found = {}
    for name, values in check_table(table, where).items():
        if name not in sections:
            raise ConfigError(f"{where}: unknown section {name!r}" + suggestion(name, sections))
        for key, value in check_table(values, f"{where} {name}").items():
            names = {p.name for p in section(name)}
            if key not in names:
                raise ConfigError(f"{where}: unknown key {key!r} in {name}" + suggestion(key, names))
            found[f"{name}.{key}"] = checked_value(f"{name}.{key}", value, where)
    return found


def checked_value(key, value, where):
    try:
        return parameter(key).validate(value)
    except ParameterError as exc:
        raise ConfigError(f"{where}: {exc}") from None
