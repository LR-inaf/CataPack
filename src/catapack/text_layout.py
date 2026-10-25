"""Bounded text inspection and stable, lossless column-name disambiguation."""
import csv
import warnings
from pathlib import Path

import pandas as pd

from .errors import CatalogError


def unique_names(original):
    reserved = {name for name in original if name}
    used, names, mapping = set(), [], []
    for position, original_name in enumerate(original, 1):
        base = original_name or f"column_{position}"
        name, suffix = base, 2
        while name in used or (not original_name and name in reserved):
            name = f"{base}__{suffix}"; suffix += 1
        if original_name in used:
            while name in reserved or name in used:
                name = f"{base}__{suffix}"; suffix += 1
        names.append(name); used.add(name)
        mapping.append({"position": position, "original": original_name, "name": name})
    return names, mapping


def numeric(value):
    try:
        float(value)
        return True
    except ValueError:
        return False


def inspect_text(path, *, format=None, delimiter=None, header="auto", names=None):
    """Inspect at most 32 records; callers can override separator/header guesses.

    Header inference is a convenience, not a scientific interpretation. Explicit
    names preserve the historical headerless-schema behavior unless header=True.
    """
    path = Path(path)
    if header not in ("auto", True, False):
        raise CatalogError("header must be 'auto', True or False.")
    if delimiter is not None and (not isinstance(delimiter, str) or len(delimiter) != 1 or delimiter in "\r\n"):
        raise CatalogError("delimiter must be one character (or use format='whitespace').")
    if format not in (None, "csv", "tsv", "whitespace"):
        raise CatalogError("Supported text formats: csv, tsv, whitespace.")
    comments, skip = [], 0
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            while True:
                line = stream.readline()
                if not line:
                    raise CatalogError("The catalog is empty or contains only comments.")
                if line.lstrip().startswith("#") or not line.strip():
                    comments.append(line.rstrip("\r\n")); skip += 1
                else:
                    break
            sample = line + stream.read(65536)
        if format is None and delimiter is None:
            # Mixed spaces/tabs often group several numeric columns per tab.
            lines = [line for line in sample.splitlines()[:12] if line.strip()]
            widths = [len(line.split()) for line in lines]
            mixed = (len(lines) > 1 and "\t" in lines[0] and len(set(widths)) == 1 and
                     widths[0] > len(lines[0].split("\t")) and
                     all(numeric(v) for line in lines[1:] for v in line.split()))
            if mixed:
                format = "whitespace"
            else:
                try:
                    delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
                except csv.Error:
                    try:
                        delimiter = csv.Sniffer().sniff(line, delimiters=",;\t|").delimiter
                    except csv.Error:
                        format = "whitespace" if len(line.split()) > 1 else "csv"
        if format == "whitespace":
            if delimiter is not None:
                raise CatalogError("Whitespace format cannot also specify a delimiter.")
        else:
            delimiter = delimiter or ("\t" if format == "tsv" else ",")
            format = "tsv" if delimiter == "\t" else "csv"
        # Share lexical rules with the real reader: quoting, inline whitespace
        # comments and blank records must have exactly the same interpretation.
        with warnings.catch_warnings():
            warnings.simplefilter("error", pd.errors.ParserWarning)
            frame = pd.read_csv(path, sep=r"\s+" if format == "whitespace" else delimiter,
                                comment="#" if format == "whitespace" else None,
                                header=None, names=list(range(len(names))) if names is not None else None,
                                skiprows=skip, nrows=32, dtype="string", index_col=False,
                                keep_default_na=False, encoding="utf-8-sig", on_bad_lines="error")
        records = frame.fillna("").to_numpy().tolist()
    except (OSError, UnicodeError, csv.Error, pd.errors.ParserError, pd.errors.EmptyDataError, pd.errors.ParserWarning) as exc:
        raise CatalogError(f"Cannot inspect text catalog: {exc}") from exc
    if not records:
        raise CatalogError("No table records found.")
    has_header = (names is None and not any(numeric(v) for v in records[0])) if header == "auto" else header
    original = list(names) if names is not None else (records[0] if has_header else [f"column_{i+1}" for i in range(len(records[0]))])
    canonical, mapping = unique_names(original)
    data = records[1:] if has_header else records
    for row in data:
        if len(row) != len(canonical):
            raise CatalogError(f"Inconsistent field count in preview: expected {len(canonical)}, found {len(row)}. Check separator and header settings.")
    notices = []
    renamed = [m for m in mapping if m["original"] != m["name"]]
    if renamed:
        notices.append(f"{len(renamed)} column name(s) renamed; every column is retained.")
    if header == "auto" and names is None:
        notices.append("Header inferred from the sample; verify it in the preview.")
    return {"format": format, "delimiter": delimiter, "header": bool(has_header),
            "skiprows": skip, "comments": comments, "columns": canonical,
            "column_name_mapping": mapping, "preview": data[:10], "warnings": notices}
