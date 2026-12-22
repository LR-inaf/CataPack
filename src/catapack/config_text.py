"""Configuration files as text: the commented default file and the effective configuration.

``default_config_text`` is generated from the parameter list, so it never lags
behind it. ``format_config`` writes a checked configuration with every catalog
spelled out and the origin of each value in a comment; read back, it gives the
same configuration (it is also the record of a run).
"""
import json
import os
import re
import textwrap

from .config_schema import PROPOSED_ROLES, READ_HELP, ROLE_HELP, STEPS
from .parameters import SECTIONS, section

#: First words of a file saved by the desktop client: only those are replaced without asking.
SESSION_START = "# CataPack session"
_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+\Z")
_RESERVED = re.compile(r"[\x00-\x1f\x7f']")
_COLUMN = 44


def toml_value(value):
    """TOML text for a str, bool, int, float, list or dict (inline table)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        if not _RESERVED.search(value):
            return f"'{value}'"
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        if not value:
            return "{}"
        return "{ " + ", ".join(f"{_key(k)} = {toml_value(v)}" for k, v in value.items()) + " }"
    raise TypeError(f"No TOML form for {type(value).__name__}.")


def _key(key):
    return key if _BARE_KEY.match(key) else json.dumps(key, ensure_ascii=False)


def _line(text, comment=""):
    if not comment:
        return text
    return f"{text.ljust(_COLUMN - 2)}  # {comment}" if len(text) < _COLUMN - 2 else f"{text}  # {comment}"


def _comment(text, indent=""):
    return [indent + line for line in textwrap.wrap(text, 86, initial_indent="# ", subsequent_indent="#   ")]


def _parameter_lines(p):
    lines = _comment(p.help + (f" [{p.unit}]" if p.unit else "") + f". Allowed: {p.describe()}.")
    value = p.default if p.default is not None else p.initial
    if p.default is not None:
        lines.append(f"{p.name} = {toml_value(p.default)}")
    elif p.required:
        lines.append(_line(f"# {p.name} = {toml_value(value) if value is not None else ''}".rstrip(),
                           "required by this step"+(", unless auto = true" if p.key == "align.tolerance" else "")))
    else:
        lines.append(f"# {p.name} =")
    return lines


def default_config_text():
    """A complete, commented configuration file with every default (the output of catapack -d)."""
    from . import __version__
    lines = [
        f"# CataPack configuration file, written by CataPack {__version__}.",
        "# Lines starting with # are comments: remove the # to use a value. Values left out",
        "# take the defaults shown here. Paths are relative to this file; on Windows write",
        "# them with forward slashes, or in single quotes ('C:\\data\\a.txt').",
        "# Check what CataPack will use with:  catapack config show <this file>",
        "",
        "format = 1",
        f"catapack_version = {toml_value(__version__)}",
        _line("# include = ['instruments.toml']", "files of [profile.*] tables shared between projects"),
        "",
        "[run]",
        _line("# steps = ['align', 'match', 'combine']", "in order; any of " + ", ".join(STEPS)),
        "#   By default combine runs only when [combine] has outputs or a recipe.",
        _line("verbosity = 1", "text shown: 0 outcome, 1 tables, 2 with choices and warnings, 3 everything"),
        "",
        "[output]",
        _line("directory = 'results'", "results folder, relative to this file"),
        _line("format = 'parquet'", "catalogs written: parquet, fits, hdf5, csv or txt"),
        _line("overwrite = false", "replace results of an earlier run"),
        "",
        "# Every catalog takes, in order: [defaults], then the profiles it names, then its",
        "# own [[catalog]] blocks. Roles inherited from [defaults] or a profile that name a",
        "# column missing from a file are skipped for that file; roles left unset are",
        "# proposed from the column names (see them with catapack config show).",
        "[defaults]",
        _line("# id = 'id'", "ID column; '' for row numbers"),
        "# -- How to read the files --",
    ]
    lines += [_line(f"# read.{key} =", text) for key, text in READ_HELP.items()]
    lines.append("# -- Column roles --")
    lines += [_line(f"# roles.{key} =", text) for key, text in ROLE_HELP.items()]
    lines += [
        "",
        "# [profile.wfc3]                            # reusable settings, e.g. one per instrument",
        "# roles.band = 'F606W'",
        "# wcs.pixel_origin = 1                      # profiles may change [align], [match], [wcs]",
        "",
        "# [[catalog]]",
        "# file = 'data/reference.fits'",
        "# reference = true                          # exactly one catalog is the reference",
        "# roles.ra = 'ra'",
        "# roles.dec = 'dec'",
        "",
        "# [[catalog]]",
        "# files = 'data/*_wfc3_*.txt'               # wildcards; exclude = [...] removes files",
        "# profile = 'wfc3'",
        "",
        "# [[catalog]]                               # exception for one file",
        "# file = 'data/field_wfc3_07.txt'",
        "# read.null_values = { mag = [-99.0] }",
    ]
    for name in SECTIONS:
        lines += ["", f"[{name}]"]
        for p in section(name):
            lines += _parameter_lines(p)
        if name == "combine":
            lines += [
                _line("# outputs = { F606W = 'WAVE(@F606W)' }", "output column = expression"),
                "#   Expressions name catalogs by alias (a.mag) or by band (@F606W), never by position.",
                _line("# selection =", "expression that keeps objects"),
                _line("# recipe = 'recipe.json'", "or a saved recipe, instead of outputs"),
            ]
    # ASCII only: the text is often redirected to a file through a console code page.
    return "\n".join(lines).replace("\u2265", ">=").replace("\u2264", "<=") + "\n"


def _relative(path, base):
    try:
        text = os.path.relpath(path, base)
    except ValueError:  # another drive on Windows
        text = str(path)
    return text.replace("\\", "/")


def format_config(config, *, base=None, record=False, origins=None):
    """The effective configuration as TOML: every catalog spelled out, each value with its origin.

    base is the folder of the text (paths are relative to it; default: that of the
    configuration). With record=True nothing is left to be proposed again: roles that
    were not found are written as '' and the search for missing-value markers is off.
    origins replaces the comment of some parameters of the general sections.
    """
    from . import __version__
    base = config.path.parent if base is None else base
    lines = [f"# Effective configuration of {config.path.name}, CataPack {__version__}.",
             "# Every catalog is listed with its final settings; comments say where each came from."]
    notes = list(config.notes) + [f"{c.name}: {note}" for c in config.catalogs for note in c.notes]
    if notes:
        lines.append("# Notes:")
        lines += [line for note in notes for line in _comment(note, "  ")]
    lines += ["", "format = 1", f"catapack_version = {toml_value(__version__)}", "",
              "[run]", (f"steps = {toml_value(list(config.steps))}" if config.steps_given else
                        _line(f"# steps = {toml_value(list(config.steps))}", "default")),
              *([] if record else [f"verbosity = {config.verbosity}"]), "",
              "[output]", f"directory = {toml_value(_relative(config.output['directory'], base))}",
              f"format = {toml_value(config.output['format'])}",
              f"overwrite = {toml_value(config.output['overwrite'])}"]
    for name in SECTIONS:
        lines += ["", f"[{name}]"]
        for p in section(name):
            origin = "--set" if p.key in config.overrides else "file" if p.key in config.settings else "default"
            origin = (origins or {}).get(p.key, origin)
            value = config.value(p.key)
            if value is None:
                lines.append(_line(f"# {p.name} =", f"{origin}: not set"))
            else:
                lines.append(_line(f"{p.name} = {toml_value(_setting(p.key, value, base))}", origin))
        if name == "combine":
            for key, value in config.combine.items():
                if key == "recipe":
                    value = _relative(value, base)
                lines.append(_line(f"{key} = {toml_value(value)}", "file"))
    for catalog in config.catalogs:
        lines += _catalog_lines(catalog, base, config.overrides, record)
    return "\n".join(lines) + "\n"


def format_session(config, *, view=None, base=None):
    """The session of the desktop client as a job file: every catalog, and only the values that are not the default."""
    from . import __version__
    base = config.path.parent if base is None else base
    lines = [f"{SESSION_START}, saved by CataPack {__version__}. Saving the session again replaces this file:",
             "# to edit it by hand, copy it under another name and remove these lines.",
             "", "format = 1", f"catapack_version = {toml_value(__version__)}", "", "[run]",
             f"steps = {toml_value(list(config.steps))}"]
    if config.verbosity != 1:
        lines.append(f"verbosity = {config.verbosity}")
    output = {"directory": _relative(config.output["directory"], base), "format": config.output["format"],
              "overwrite": config.output["overwrite"]}
    changed = {k: v for k, v in output.items() if v != {"directory": "results", "format": "parquet", "overwrite": False}[k]}
    tables = {"output": changed}
    for name in SECTIONS:
        tables[name] = {p.name: _setting(p.key, config.settings[p.key], base) for p in section(name)
                        if config.settings.get(p.key) is not None and config.settings[p.key] != p.default}
    tables["combine"].update({k: _relative(v, base) if k == "recipe" else v for k, v in config.combine.items()})
    tables["view"] = view or {}
    for name, values in tables.items():
        columns = values.pop("columns", [])
        if values or columns:
            lines += ["", f"[{name}]", *(f"{_key(k)} = {toml_value(v)}" for k, v in values.items())]
        for column in columns:
            lines += ["[[combine.columns]]", *(f"{_key(k)} = {toml_value(v)}" for k, v in column.items())]
    for catalog in config.catalogs:
        lines += _catalog_lines(catalog, base, {}, True)
    return "\n".join(lines)+"\n"


def _setting(key, value, base):
    if value is None:  # an empty text sets an optional parameter to none
        return ""
    if (key == "align.pairs" or key == "wcs.initial" and value not in ("header", "columns")):
        return _relative(value, base)
    return value


def _catalog_lines(catalog, base, overrides, record):
    origins = catalog.origins
    lines = ["", "[[catalog]]", f"file = {toml_value(_relative(catalog.path, base))}",
             f"name = {toml_value(catalog.name)}", f"alias = {toml_value(catalog.alias)}"]
    if catalog.reference:
        lines.append("reference = true")
    if catalog.id_column:
        lines.append(_line(f"id = {toml_value(catalog.id_column)}", origins.get("id", "")))
    for key, value in catalog.read.items():
        if key == "id_column":
            continue
        if key in ("comment", "format") and value is None:
            value = ""
        if key == "null_values":
            origin = ", ".join(dict.fromkeys(origins.get(f"read.null_values.{c}", "") for c in value))
        else:
            origin = origins.get(f"read.{key}", "")
        lines.append(_line(f"read.{key} = {toml_value(value)}", origin))
    if record or "read.find_null_values" in origins:
        value = catalog.find_null_values and not record
        lines.append(_line(f"read.find_null_values = {toml_value(value)}",
                           "markers already found" if record else origins["read.find_null_values"]))
    roles = {**catalog.roles, **{name: "" for name in PROPOSED_ROLES if record and name not in catalog.roles}}
    for key, value in roles.items():
        if key == "pos_err":
            lines += [_line(f"roles.pos_err.{k} = {toml_value(v)}", origins.get(f"roles.pos_err.{k}", ""))
                      for k, v in value.items()]
        else:
            lines.append(_line(f"roles.{key} = {toml_value(value)}", origins.get(f"roles.{key}", "")))
    for key, value in catalog.settings.items():
        if key in overrides:  # the command line wins: its value is in the global section
            continue
        lines.append(_line(f"{key} = {toml_value(_setting(key, value, base))}", origins.get(key, "")))
    return lines
