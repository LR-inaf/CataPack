"""Configuration files: one TOML file describes a whole CataPack job.

A file lists the catalogs (one reference and its comparisons, also with
wildcards), how to read them, their column roles, the settings of each step
and where results go. Catalogs take their settings in three layers:
``[defaults]``, then ``[profile.<name>]`` tables, then their ``[[catalog]]``
blocks. ``load_config`` checks everything and returns an immutable
:class:`Config`; nothing is computed and no input file is changed.
"""
import fnmatch
import glob
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .config_schema import (
    CATALOG_KEYS,
    CATALOG_SECTIONS,
    COLUMN_ROLES,
    COMBINE_EXTRA,
    DEFAULTS_KEYS,
    FORMAT,
    OUTPUT_FORMATS,
    OUTPUT_KEYS,
    POS_ERR_KEYS,
    PROFILE_KEYS,
    PROPOSED_ROLES,
    READ_FORMATS,
    READ_KEYS,
    ROLE_KEYS,
    RUN_KEYS,
    SPATIAL,
    STEP_FOLDERS,
    STEPS,
    TOP_KEYS,
    ConfigError,
    check_keys,
    check_settings,
    check_table,
    checked_value,
    suggestion,
)
from .parameters import ParameterError, default, parameter, section

DEFAULT_STEPS = ("align", "match", "combine")
_ALIAS = re.compile(r"[A-Za-z][A-Za-z0-9_]*\Z")
#: Aliases name the result folders: these are not folder names on Windows.
_RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9]|lpt[0-9])\Z", re.IGNORECASE)
_WINDOWS_HINT = (" Backslashes inside double quotes are escapes: write Windows paths in single quotes "
                 "('C:\\data\\a.txt') or with forward slashes.")


@dataclass(frozen=True)
class CatalogEntry:
    """One catalog of a configuration, after the layers are applied."""

    name: str
    alias: str
    path: Path
    reference: bool
    id_column: str | None
    #: Keyword options of catapack.open_catalog (null_values: {column: [values]}).
    read: dict
    #: Role -> column name or value; "pos_err" is a nested table. "" marks a role cleared on purpose.
    roles: dict
    #: Parameters changed for this catalog only, e.g. {"align.degree": 3}.
    settings: dict
    #: Where each value came from: "defaults", "profile acs", "catalog #2" or "proposed".
    origins: dict
    notes: tuple = ()
    #: Look for missing-value markers (99.999 ...) in the photometric columns when the catalog is read.
    find_null_values: bool = True


@dataclass(frozen=True)
class Config:
    """A checked configuration file."""

    path: Path
    steps: tuple
    #: {"directory": Path, "format": str, "overwrite": bool}
    output: dict
    #: Global parameters written in the file, "section.name" -> value.
    settings: dict
    #: Parameters given on the command line (--set), which win over the file.
    overrides: dict
    #: [combine] keys that are not parameters: outputs, columns, selection, uncertainties,
    #: detail_columns, or recipe (a Path).
    combine: dict
    catalogs: tuple
    notes: tuple = field(default=())
    #: False when the steps are the default ones, not written in the file.
    steps_given: bool = True
    #: How much catapack run shows, 0 to 3; it does not change the results.
    verbosity: int = 1

    def value(self, key, catalog=None):
        """Effective value: command line, then the catalog's own layers, then the file, then the default."""
        parameter(key)
        if key in self.overrides:
            return self.overrides[key]
        if catalog is not None and key in catalog.settings:
            return catalog.settings[key]
        if key in self.settings:
            return self.settings[key]
        return default(key)

    @property
    def reference(self):
        return next(c for c in self.catalogs if c.reference)

    @property
    def comparisons(self):
        return tuple(c for c in self.catalogs if not c.reference)


def parse_overrides(items):
    """["align.degree=3", "wcs.sip_degree="] -> {"align.degree": 3, "wcs.sip_degree": None}."""
    found = {}
    for item in items or ():
        key, equals, text = str(item).partition("=")
        if not equals:
            raise ConfigError(f"--set {item!r}: expected section.name=value, e.g. align.degree=3.")
        key = key.strip()
        try:
            found[key] = parameter(key).validate(text.strip())
        except ParameterError as exc:
            raise ConfigError(f"--set {item}: {exc}") from None
    return found


def load_config(path, *, overrides=None, inspect=True, reference=None, output=None):
    """Read and check a configuration file.

    overrides are command-line values ({"align.degree": 3}) that win over the
    file. reference (the name, alias or path of a catalog of the file) replaces
    its reference = true, and output (relative to the current folder) replaces
    the results folder. With inspect=True the column names of every catalog are read (only
    the header): roles that name missing columns are dropped (inherited) or
    refused (written for that catalog), and roles left unset are proposed from
    the column names. Raises ConfigError naming the file and the place.
    """
    path = Path(path).resolve()
    return _build(_read_toml(path), path, overrides, inspect, reference, output)


def config_from_options(reference, comparisons, *, overrides=None, inspect=True, output=None):
    """The configuration of a job given without a file: one reference and its comparisons.

    comparisons are paths or wildcard patterns; every path is relative to the
    current folder. Other values are the defaults, changed by overrides.
    """
    base = Path.cwd()
    if not (base/reference).is_file():
        raise ConfigError(f"Reference catalog not found: {reference} (in {base}).")
    blocks = [{"file": str(reference), "reference": True}]
    for text in map(str, comparisons):
        if (base/text).is_file():
            blocks.append({"file": text})
        elif not glob.has_magic(text):
            raise ConfigError(f"Comparison catalog not found: {text} (in {base}).")
        elif not _expand([text], base, "comparisons"):
            raise ConfigError(f"Comparison catalogs: {text!r} found no file in {base}.")
        else:
            blocks.append({"files": text})
    if len(blocks) == 1:
        raise ConfigError("Give at least one comparison catalog.")
    return _build({"catalog": blocks}, base/"command line", overrides, inspect, None, output)


def _build(raw, path, overrides, inspect, reference, output_directory):
    where = path.name
    check_keys(raw, TOP_KEYS, where)
    _check_format(raw, where)
    notes = []
    version = raw.get("catapack_version")
    if version is not None:
        from . import __version__
        if str(version) != __version__:
            notes.append(f"Written for CataPack {version}; this is CataPack {__version__}.")
    base = path.parent
    profiles = _profiles(raw, path)
    steps = _steps(raw.get("run", {}))
    output = _output(raw.get("output", {}), base)
    if output_directory is not None:
        output["directory"] = _path(Path.cwd(), str(output_directory), "output folder")
    settings = {}
    for name in ("align", "match", "wcs", "performance"):
        if name in raw:
            settings.update(check_settings({name: raw[name]}, (name,), f"[{name}]"))
    settings = _resolve_files(settings, base)
    combine, combine_settings = _combine(raw.get("combine", {}), base)
    settings.update(combine_settings)
    catalogs = _catalogs(raw, profiles, path, inspect, notes, reference, output["directory"])
    checked = {key: checked_value(key, value, "command line") for key, value in (overrides or {}).items()}
    checked = _resolve_files(checked, Path.cwd())
    return Config(path, steps, output, settings, checked, combine, catalogs, tuple(notes),
                  steps_given="steps" in raw.get("run", {}), verbosity=_verbosity(raw.get("run", {})))


# -- file, format and includes ----------------------------------------------------------------

def _read_toml(path):
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ConfigError(f"Cannot read the configuration file {path}: {exc}") from None
    try:
        # Windows PowerShell 5.1 writes redirected output as UTF-16 with a BOM.
        text = data.decode("utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ConfigError(f"{path.name}: not UTF-8 text.") from None
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        found = re.search(r"line (\d+)", str(exc))
        lines = text.splitlines()
        line = lines[int(found.group(1))-1] if found and int(found.group(1)) <= len(lines) else ""
        raise ConfigError(f"{path.name}: {exc}." + (_WINDOWS_HINT if "\\" in line else "")) from None


def _check_format(raw, where):
    version = raw.get("format", FORMAT)
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ConfigError(f"{where}: format must be a positive integer.")
    if version > FORMAT:
        raise ConfigError(f"{where}: written in configuration format {version}; this CataPack reads format "
                          f"{FORMAT}. Install a newer CataPack.")


def _strings(value, where):
    values = [value] if isinstance(value, str) else value
    if not isinstance(values, list) or not values or not all(isinstance(v, str) and v for v in values):
        raise ConfigError(f"{where} must be a text or a list of texts.")
    return values


def _path(base, text, where):
    if any(ord(c) < 32 for c in text):
        raise ConfigError(f"{where}: {text!r} contains a control character." + _WINDOWS_HINT)
    return (base/text).resolve()


def _profiles(raw, path):
    profiles = {}

    def add(table, source, base):
        for name, body in check_table(table, f"{source}: [profile]").items():
            if name in profiles:
                raise ConfigError(f"Profile {name!r} is defined in both {profiles[name]['source']} and {source}.")
            layer = _layer(body, PROFILE_KEYS, f"{source}: [profile.{name}]", base)
            profiles[name] = {**layer, "source": source}

    for text in ([] if "include" not in raw else _strings(raw["include"], f"{path.name}: include")):
        included = _path(path.parent, text, f"{path.name}: include")
        data = _read_toml(included)
        extra = sorted(set(data) - {"format", "profile"})
        if extra:
            raise ConfigError(f"{included.name}: an included file may hold only [profile.*] tables "
                              f"(found {', '.join(extra)}).")
        _check_format(data, included.name)
        add(data.get("profile", {}), included.name, included.parent)
    add(raw.get("profile", {}), path.name, path.parent)
    return profiles


# -- global sections ---------------------------------------------------------------------------

def _steps(table):
    check_keys(table, RUN_KEYS, "[run]")
    if "steps" not in table:
        return DEFAULT_STEPS
    steps = table["steps"]
    if (not isinstance(steps, list) or not steps or not all(isinstance(s, str) and s in STEPS for s in steps)
            or len(set(steps)) != len(steps)):
        unknown = next((s for s in steps if isinstance(s, str) and s not in STEPS), None) if isinstance(steps, list) else None
        raise ConfigError(f"[run] steps must list each of {', '.join(STEPS)} at most once, e.g. "
                          "['align', 'match', 'combine']"
                          + ("." if unknown is None else f"; {unknown!r} is not a step"+suggestion(unknown, STEPS)))
    return tuple(steps)


def output_of(path):
    """(results folder, verbosity) of a job file, without looking at its catalogs."""
    path = Path(path).resolve()
    if not path.is_file():
        raise ConfigError(f"Configuration file not found: {path}.")
    raw = _read_toml(path)
    return _output(raw.get("output", {}), path.parent)["directory"], _verbosity(raw.get("run", {}))


def _verbosity(table):
    value = table.get("verbosity", 1)
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 3:
        raise ConfigError("[run] verbosity must be 0, 1, 2 or 3.")
    return value


def _output(table, base):
    check_keys(table, OUTPUT_KEYS, "[output]")
    directory = table.get("directory", "results")
    fmt = table.get("format", "parquet")
    overwrite = table.get("overwrite", False)
    if not isinstance(directory, str) or not directory:
        raise ConfigError("[output] directory must be a folder name or path.")
    if fmt not in OUTPUT_FORMATS:
        raise ConfigError(f"[output] format = {fmt!r}" + suggestion(fmt, OUTPUT_FORMATS))
    if not isinstance(overwrite, bool):
        raise ConfigError("[output] overwrite must be true or false.")
    return {"directory": _path(base, directory, "[output] directory"), "format": fmt, "overwrite": overwrite}


def _resolve_files(settings, base):
    """wcs.initial and align.pairs may name a file: resolve it against the file that wrote it."""
    pairs = settings.get("align.pairs")
    if pairs is not None:
        file = _path(base, pairs, "align.pairs")
        if not file.is_file():
            raise ConfigError(f"align.pairs: file not found: {pairs} (in {base}).")
        settings = {**settings, "align.pairs": str(file)}
    initial = settings.get("wcs.initial")
    if initial not in (None, "header", "columns"):
        file = _path(base, initial, "wcs.initial")
        if not file.is_file():
            raise ConfigError(f"wcs.initial: {initial} is not header, columns or an existing FITS file (in {base}).")
        settings = {**settings, "wcs.initial": str(file)}
    return settings


def _combine(table, base):
    from .associations import CombinationError
    from .combination import CombinationRecipe
    names = {p.name for p in section("combine")}
    check_keys(table, names | COMBINE_EXTRA, "[combine]")
    settings = check_settings({"combine": {k: v for k, v in table.items() if k in names}}, ("combine",),
                              "[combine]")
    extra = {k: v for k, v in table.items() if k in COMBINE_EXTRA}
    if "recipe" in extra:
        others = sorted(set(extra) - {"recipe"})
        if others:
            raise ConfigError(f"[combine]: recipe replaces {', '.join(others)}; give one or the other.")
        if not isinstance(extra["recipe"], str):
            raise ConfigError("[combine] recipe must be the path of a saved recipe (.json).")
        recipe = _path(base, extra["recipe"], "[combine] recipe")
        try:
            CombinationRecipe.load(recipe)
        except (CombinationError, OSError, ValueError, KeyError, TypeError) as exc:
            raise ConfigError(f"[combine] recipe {extra['recipe']}: {exc}") from None
        return {"recipe": recipe}, settings
    outputs = check_table(extra.get("outputs", {}), "[combine] outputs")
    columns = extra.get("columns", [])
    if not all(isinstance(v, str) for v in outputs.values()):
        raise ConfigError("[combine] outputs map each output column to an expression text.")
    if not isinstance(columns, list) or not all(isinstance(c, dict) for c in columns):
        raise ConfigError("[combine] columns must be a list of tables, as in a saved recipe.")
    if not isinstance(extra.get("selection", ""), str):
        raise ConfigError("[combine] selection must be an expression text.")
    uncertainties = extra.get("uncertainties", {})
    if not isinstance(uncertainties, dict) or not all(
            isinstance(k, str) and isinstance(v, str) and k and v for k, v in uncertainties.items()):
        raise ConfigError("[combine] uncertainties must map output columns to uncertainty columns, e.g. "
                          "{ F606W = 'F606W_unc' }.")
    if not isinstance(extra.get("detail_columns", False), bool):
        raise ConfigError("[combine] detail_columns must be true or false.")
    if outputs or columns:
        value = {**{f"combine.{p.name}": p.default for p in section("combine")}, **settings}.get
        statistics = {"space": value("combine.space"), "sigma": value("combine.sigma"),
                      "min_count": value("combine.min_count")}
        try:
            CombinationRecipe([{"name": n, "expression": e} for n, e in outputs.items()] + list(columns),
                              extra.get("selection"), statistics=statistics,
                              uncertainties=extra.get("uncertainties"),
                              detail_columns=extra.get("detail_columns", False))
        except (CombinationError, TypeError, ValueError) as exc:
            raise ConfigError(f"[combine]: {exc}") from None
    return extra, settings


# -- layers ------------------------------------------------------------------------------------

def _layer(body, allowed, where, base):
    """Check one [defaults], [profile.x] or [[catalog]] table: {"id", "read", "roles", "settings"}."""
    check_table(body, where)
    misplaced = sorted(set(body) & set(CATALOG_SECTIONS) - allowed)
    if misplaced:
        raise ConfigError(f"{where}: set global {misplaced[0]} values in [{misplaced[0]}]; profiles and "
                          "catalogs may change them for their own catalogs.")
    check_keys(body, allowed, where)
    layer = {"read": {}, "roles": {}, "settings": {}}
    if "id" in body:
        if not isinstance(body["id"], str):
            raise ConfigError(f"{where}: id must be a column name, or '' for row numbers.")
        layer["id"] = body["id"]
    if "read" in body:
        layer["read"] = _read_options(body["read"], f"{where} read")
    if "roles" in body:
        layer["roles"] = _roles(body["roles"], f"{where} roles")
    sections = {k: body[k] for k in CATALOG_SECTIONS if k in body}
    layer["settings"] = _resolve_files(check_settings(sections, CATALOG_SECTIONS, where), base)
    return layer


def _read_options(table, where):
    check_keys(table, READ_KEYS, where)
    options = {}
    for key, value in table.items():
        ok = {
            "format": value in READ_FORMATS or value == "",
            "hdu": isinstance(value, str) or (isinstance(value, int) and not isinstance(value, bool) and value >= 0),
            "dataset": isinstance(value, str),
            "profile": value == "hugs",
            "header": value == "auto" or isinstance(value, bool),
            "header_line": _count(value, 1),
            "skip_lines": _count(value, 0),
            "skip_footer": _count(value, 0),
            "delimiter": isinstance(value, str) and len(value) == 1,
            "comment": isinstance(value, str) and len(value) <= 1,
            "names": isinstance(value, list) and bool(value) and all(isinstance(v, str) and v for v in value),
            "preserve_text": isinstance(value, bool),
            "null_values": isinstance(value, dict),
            "find_null_values": isinstance(value, bool),
        }[key]
        if not ok:
            raise ConfigError(f"{where}: {key} = {value!r} is not valid ({_READ_EXPECTED[key]}).")
        if key in ("comment", "format"):
            value = value or None
        if key == "null_values":
            value = {column: _markers(markers, f"{where} null_values.{column}") for column, markers in value.items()}
        options[key] = value
    return options


_READ_EXPECTED = {"format": "one of " + ", ".join(READ_FORMATS), "hdu": "a table name or an index ≥ 0",
                  "dataset": "a path inside the HDF5 file", "profile": "hugs", "header": "true, false or 'auto'",
                  "header_line": "a line number ≥ 1", "skip_lines": "a count ≥ 0", "skip_footer": "a count ≥ 0",
                  "delimiter": "one character", "comment": "one character, or ''",
                  "names": "a list of column names", "preserve_text": "true or false",
                  "null_values": "a table such as { mag = [99.999] }", "find_null_values": "true or false"}


def _count(value, minimum):
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _markers(value, where):
    values = value if isinstance(value, list) else [value]
    if not values or not all(isinstance(v, (int, float, str)) and not isinstance(v, bool) for v in values):
        raise ConfigError(f"{where} must be a value or a list of values, e.g. [99.999, -99].")
    return values


def _roles(table, where):
    check_keys(table, ROLE_KEYS, where)
    roles = {}
    for key, value in table.items():
        if key == "pos_err":
            check_keys(value, POS_ERR_KEYS, f"{where} pos_err")
            if not all(isinstance(v, (str, int, float)) and not isinstance(v, bool) for v in value.values()):
                raise ConfigError(f"{where} pos_err values must be column names, units or numbers.")
            roles["pos_err"] = {k: str(v) for k, v in value.items()}
            continue
        if not isinstance(value, str):
            raise ConfigError(f"{where}: {key} must be a text (a column name or a value).")
        if key == "spatial":
            value = value.lower()
            if value not in SPATIAL:
                raise ConfigError(f"{where}: spatial = {value!r}" + suggestion(value, SPATIAL))
        roles[key] = value
    return roles


def _merge(target, layer, origin, origins):
    """Apply one layer: tables merge key by key, other values replace."""
    if "id" in layer:
        target["id"] = layer["id"]
        origins["id"] = origin
    for key, value in layer["read"].items():
        if key == "null_values":
            for column, markers in value.items():
                target["read"].setdefault("null_values", {})[column] = markers
                origins[f"read.null_values.{column}"] = origin
        else:
            target["read"][key] = value
            origins[f"read.{key}"] = origin
    for key, value in layer["roles"].items():
        if key == "pos_err":
            for item, text in value.items():
                target["roles"].setdefault("pos_err", {})[item] = text
                origins[f"roles.pos_err.{item}"] = origin
        else:
            target["roles"][key] = value
            origins[f"roles.{key}"] = origin
    for key, value in layer["settings"].items():
        target["settings"][key] = value
        origins[key] = origin


# -- catalogs ----------------------------------------------------------------------------------

#: Read options that only text files accept, and those that only binary tables accept.
_TEXT_ONLY = ("header", "header_line", "skip_lines", "skip_footer", "delimiter", "comment", "preserve_text",
              "profile")
_BINARY_ONLY = ("hdu", "dataset")
_TEXT_FORMATS = ("csv", "tsv", "whitespace")
_KINDS = {"fits": "FITS", "parquet": "Parquet", "hdf5": "HDF5"}


def _catalogs(raw, profiles, path, inspect, config_notes, reference, output):
    base = path.parent
    defaults = _layer(raw.get("defaults", {}), DEFAULTS_KEYS, "[defaults]", base)
    blocks = raw.get("catalog", [])
    if not isinstance(blocks, list) or not blocks:
        raise ConfigError(f"{path.name}: no [[catalog]] blocks; list at least the reference catalog.")
    parsed = [_block(block, i, profiles, base, output) for i, block in enumerate(blocks, 1)]
    config_notes += [note for block in parsed for note in block["notes"]]
    order = {}
    for block in parsed:
        for file in block["files"]:
            order.setdefault(os.path.normcase(str(file)), file)
    reference_key = _reference_key(reference, parsed, order, path)
    entries = []
    for key, file in order.items():
        is_reference = key == reference_key
        merged = {"read": {}, "roles": {}, "settings": {}}
        origins, notes, written = {}, [], set()
        _merge(merged, defaults, "defaults", origins)
        name = alias = None
        naming = []
        by_name = any(key in block["keys"] and not block["pattern"] for block in parsed)
        for block in parsed:
            if key not in block["keys"]:
                continue
            if block["pattern"] and is_reference and by_name:
                notes.append(f"{block['where']} (files = ...) does not apply to the reference catalog.")
                continue
            naming.append(block)
        # [defaults], then the profiles of every block naming the file, then the blocks' own values.
        for block in naming:
            for profile in block["profiles"]:
                _merge(merged, profiles[profile], f"profile {profile}", origins)
        for block in naming:
            _merge(merged, block["layer"], block["origin"], origins)
            written |= {f"roles.{k}" for k in block["layer"]["roles"] if k != "pos_err"}
            written |= {f"roles.pos_err.{k}" for k in block["layer"]["roles"].get("pos_err", {})}
            written |= {f"read.null_values.{c}" for c in block["layer"]["read"].get("null_values", {})}
            written |= {f"read.{k}" for k in block["layer"]["read"] if k != "null_values"}
            written |= {"id"} if "id" in block["layer"] else set()
            name, alias = block["name"] or name, block["alias"] or alias
        entry = {"name": name or file.name, "alias": alias or _alias(file.stem), "path": file,
                 "reference": is_reference, **merged, "origins": origins, "notes": notes}
        _file_type_options(entry, written)
        if inspect:
            _inspect(entry, written)
        entries.append(_finish(entry))
    _check_unique(entries, "name")
    _check_unique(entries, "alias")
    return tuple(entries)


def _reference_key(reference, parsed, order, path):
    """Key (in order) of the reference: the catalog named by the caller, else the one marked in the file."""
    if reference is None:
        marked = [b for b in parsed if b["reference"]]
        if len(marked) != 1:
            named = ", ".join(b["files"][0].name for b in marked)
            raise ConfigError(f"{path.name}: mark exactly one catalog with reference = true"
                              + (f" (found {len(marked)}: {named})." if marked else " (none found)."))
        return os.path.normcase(str(marked[0]["files"][0]))
    labels = {}
    for key, file in order.items():
        given = [b for b in parsed if key in b["keys"]]
        name = next((b["name"] for b in reversed(given) if b["name"]), file.name)
        alias = next((b["alias"] for b in reversed(given) if b["alias"]), None) or _alias(file.stem)
        labels.setdefault(name, key)
        labels.setdefault(alias, key)
    paths = [os.path.normcase(str((folder/str(reference)).resolve())) for folder in (Path.cwd(), path.parent)]
    found = labels.get(str(reference)) or next((p for p in paths if p in order), None)
    if found is None:
        raise ConfigError(f"{path.name}: the reference {str(reference)!r} is not the name, alias or path of a "
                          "catalog of this file" + suggestion(reference, labels))
    return found


def _file_type_options(entry, written):
    """Inherited read options for the other kind of file (text or FITS/Parquet/HDF5) are skipped with a note."""
    from .binary_io import binary_format
    read, origins, label = entry["read"], entry["origins"], entry["path"].name
    fmt = read.get("format")
    by_name = binary_format(entry["path"])
    if fmt is not None and "read.format" not in written and (fmt in _TEXT_FORMATS) == (by_name is not None):
        entry["notes"].append(f"read.format = {fmt!r} (from {origins.pop('read.format')}) does not fit "
                              f"{label}: recognised from the file instead.")
        read.pop("format")
    kind = binary_format(entry["path"], read.get("format"))
    binary = kind in _KINDS
    for key in (_TEXT_ONLY if binary else _BINARY_ONLY):
        if key not in read:
            continue
        applies = "text files" if binary else "FITS and HDF5 tables"
        this = f"this {_KINDS[kind]} file" if binary else "a text file"
        if f"read.{key}" in written:
            raise ConfigError(f"{label}: read.{key} applies to {applies}, not to {this}.")
        entry["notes"].append(f"read.{key} (from {origins.pop(f'read.{key}')}) applies to {applies}: "
                              f"not used for {this}.")
        read.pop(key)


def _block(block, index, profiles, base, output):
    where = f"[[catalog]] #{index}"
    check_keys(block, CATALOG_KEYS, where)
    if ("file" in block) == ("files" in block):
        raise ConfigError(f"{where}: give exactly one of file (one catalog) or files (a wildcard pattern).")
    pattern = "files" in block
    single = sorted(set(block) & {"name", "alias", "reference"})
    if pattern and single:
        raise ConfigError(f"{where}: {single[0]} applies to one catalog: use file = ... instead of files.")
    if not pattern and "exclude" in block:
        raise ConfigError(f"{where}: exclude applies to files = ... patterns.")
    notes = []
    if pattern:
        found = _expand(_strings(block["files"], f"{where} files"), base, where)
        files = [p for p in found if not _is_result(p, base, output)]
        if len(files) < len(found):
            skipped = len(found)-len(files)
            notes.append(f"{where}: {skipped} file{'s' if skipped > 1 else ''} in the output folder {output} not used "
                         "as input.")
        for rule in [] if "exclude" not in block else _strings(block["exclude"], f"{where} exclude"):
            kept = [p for p in files if not _excluded(p, rule, base, where)]
            if len(kept) == len(files):
                notes.append(f"{where}: exclude = {rule!r} removed no file.")
            files = kept
        if not files:
            raise ConfigError(f"{where}: files = {block['files']!r} found no file"
                              + (" outside the output folder and exclude." if found else f" in {base}."))
    else:
        if not isinstance(block["file"], str) or not block["file"]:
            raise ConfigError(f"{where}: file must be a path.")
        file = _path(base, block["file"], f"{where} file")
        if not file.is_file():
            raise ConfigError(f"{where}: file not found: {block['file']} (in {base}).")
        files = [file]
    names = [] if "profile" not in block else _strings(block["profile"], f"{where} profile")
    for profile in names:
        if profile not in profiles:
            raise ConfigError(f"{where}: unknown profile {profile!r}" + (
                suggestion(profile, profiles) if profiles else "; no [profile.*] table is defined."))
    for key in ("name", "alias"):
        if key in block and (not isinstance(block[key], str) or not block[key]):
            raise ConfigError(f"{where}: {key} must be a non-empty text.")
    if "alias" in block and not _ALIAS.match(block["alias"]):
        raise ConfigError(f"{where}: alias {block['alias']!r} must start with a letter and contain only "
                          "letters, digits and _.")
    if "alias" in block and _RESERVED.match(block["alias"]):
        raise ConfigError(f"{where}: alias {block['alias']!r} is not a folder name on Windows; choose another one.")
    if not isinstance(block.get("reference", False), bool):
        raise ConfigError(f"{where}: reference must be true or false.")
    layer = _layer({k: v for k, v in block.items() if k in PROFILE_KEYS}, PROFILE_KEYS, where, base)
    return {"where": where, "origin": f"catalog #{index}", "files": files,
            "keys": {os.path.normcase(str(p)) for p in files}, "pattern": pattern, "profiles": names,
            "layer": layer, "reference": block.get("reference", False), "name": block.get("name"),
            "alias": block.get("alias"), "notes": notes}


def _is_result(file, base, output):
    """True for files of the output folder, or only of its step folders when it also holds the job file."""
    if output == base or output in base.parents:
        return any((output/name) in file.parents for name in STEP_FOLDERS.values())
    return output in file.parents


def _excluded(file, rule, base, where):
    """A rule without a folder matches file names (*_07.txt); one with a folder is a pattern like files."""
    if "/" not in rule and "\\" not in rule:
        return fnmatch.fnmatch(os.path.normcase(file.name), os.path.normcase(rule))
    return os.path.normcase(str(file)) in {os.path.normcase(str(p)) for p in _expand([rule], base, where)}


def _expand(patterns, base, where):
    files, seen = [], set()
    for pattern in patterns:
        _path(base, pattern, f"{where} files")
        # root_dir keeps glob characters in the folder name (e.g. proj[1]) out of the pattern.
        matches = (glob.glob(pattern, recursive=True) if Path(pattern).is_absolute() else
                   [str(base/m) for m in glob.glob(pattern, root_dir=base, recursive=True)])
        for text in sorted(matches):
            file = Path(text).resolve()
            key = os.path.normcase(str(file))
            if file.is_file() and key not in seen:
                seen.add(key)
                files.append(file)
    return files


def _alias(stem):
    alias = re.sub(r"[^A-Za-z0-9_]", "_", stem)
    return alias if re.match(r"[A-Za-z]", alias) and not _RESERVED.match(alias) else "c" + alias


def _check_unique(entries, key):
    """Aliases also name folders: they must differ by more than upper and lower case."""
    seen = {}
    for entry in entries:
        value = getattr(entry, key)
        other = seen.setdefault(value.lower() if key == "alias" else value, entry)
        if other is not entry:
            case = "" if getattr(other, key) == value else " (upper and lower case count as the same)"
            raise ConfigError(f"Two catalogs have the {key} {value!r}{case}: {other.path} and {entry.path}; "
                              f"set {key} = ... in a file = ... block.")


def _role(roles, name):
    if name.startswith("pos_err."):
        return roles.get("pos_err", {}).get(name[8:], "")
    return roles.get(name, "")


def _inspect(entry, written):
    """Check the roles against the file's columns and propose the missing ones (decision 2 of the design)."""
    from .errors import CatalogError
    from .io import open_catalog
    options = {k: v for k, v in entry["read"].items() if k != "find_null_values"}
    try:
        columns = [c for c in open_catalog(entry["path"], **options).inspect()["columns"]
                   if not str(c).startswith("_catapack")]
    except TypeError as exc:
        raise ConfigError(f"{entry['name']}: a read option does not apply to this file type ({exc}).") from None
    except (CatalogError, OSError, ValueError, KeyError, IndexError) as exc:
        raise ConfigError(f"{entry['name']}: cannot read the column names: {exc}") from None
    origins, roles = entry["origins"], entry["roles"]

    def missing(label, value, origin_key, drop):
        if origin_key in written:
            close = suggestion(value, columns)
            raise ConfigError(f"{entry['name']}: {label} names {value!r}, which is not a column of "
                              f"{entry['path'].name}{close}")
        entry["notes"].append(f"{label} = {value!r} (from {origins.get(origin_key, 'defaults')}) is not a column "
                              f"of {entry['path'].name}: not used.")
        drop()
        origins.pop(origin_key, None)

    for name in COLUMN_ROLES:
        value = _role(roles, name)
        if value and value not in columns:
            def drop(name=name):
                if name.startswith("pos_err."):
                    roles["pos_err"].pop(name[8:])
                else:
                    roles.pop(name)
            missing(f"roles.{name}", value, f"roles.{name}", drop)
    for column in list(entry["read"].get("null_values", {})):
        if column not in columns:
            missing("read.null_values", column, f"read.null_values.{column}",
                    lambda column=column: entry["read"]["null_values"].pop(column))
    if entry.get("id") and entry["id"] not in columns:
        missing("id", entry["id"], "id", lambda: entry.pop("id"))
    for name, column in proposed_roles(columns, roles).items():
        roles[name] = column
        origins[f"roles.{name}"] = "proposed"


def proposed_roles(columns, roles):
    """{role: column} proposed from the column names for the roles that are not set ('' counts as set)."""
    from .gui_roles import suggest_roles
    proposed = suggest_roles(columns)
    # Roles that go in pairs: no partner for a role cleared with '', no error of another magnitude.
    for first, second in (("x", "y"), ("ra", "dec")):
        if "" in (roles.get(first), roles.get(second)):
            proposed[first] = proposed[second] = ""
    if roles.get("magnitude", proposed["magnitude"]) != proposed["magnitude"]:
        proposed["error"] = ""
    return {name: proposed[name] for name in PROPOSED_ROLES if name not in roles and proposed.get(name)}


def default_spatial(roles):
    """Positions used for alignment when roles.spatial is not set."""
    return ("sky" if roles.get("ra") and roles.get("dec") else "xy" if roles.get("x") and roles.get("y") else "none")


def _finish(entry):
    roles = entry["roles"]
    if "spatial" not in roles:
        roles["spatial"] = default_spatial(roles)
        entry["origins"]["roles.spatial"] = "proposed"
    roles = {k: v for k, v in roles.items() if v != {}}
    read = dict(entry["read"])
    find_null_values = read.pop("find_null_values", True)
    if read.get("null_values") == {}:
        read.pop("null_values")
    id_column = entry.get("id") or None
    if id_column:
        read["id_column"] = id_column
    return CatalogEntry(entry["name"], entry["alias"], entry["path"], entry["reference"], id_column, read, roles,
                        dict(entry["settings"]), dict(entry["origins"]), tuple(entry["notes"]), find_null_values)
