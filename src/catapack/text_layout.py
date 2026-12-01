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


def _strip_comment(line, comment):
    text = line.strip()
    if comment and text.startswith(comment):
        text = text[len(comment):].strip()
    return text


def _split(text, format, delimiter):
    if format == "whitespace":
        return text.split()
    return [value.strip() for value in next(csv.reader([text], delimiter=delimiter), [])]


def _count(value, name, minimum):
    if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < minimum):
        raise CatalogError(f"{name} must be an integer of at least {minimum}.")


def inspect_text(path, *, format=None, delimiter=None, header="auto", names=None, comment="#",
                 header_line=None, skip_lines=None, skip_footer=0):
    """Inspect at most 32 records; callers can override separator/header guesses.

    Header inference is a convenience, not a scientific interpretation. Explicit
    names preserve the historical headerless-schema behavior unless header=True.

    comment is the comment character: lines starting with it (and blank lines)
    before the data are skipped, as are inline comments of whitespace tables;
    None or "" disables it. header_line (1-based physical line) holds the column
    names; a leading comment character there is removed. With header="auto" and a
    numeric first record, the last non-empty comment line before the data gives
    the names when it has exactly one distinct, non-numeric label per column
    (e.g. "# id ra dec mag"). skip_lines physical lines at the start and the last
    skip_footer non-blank lines are never read as data.
    """
    path = Path(path)
    if header not in ("auto", True, False):
        raise CatalogError("header must be 'auto', True or False.")
    if delimiter is not None and (not isinstance(delimiter, str) or len(delimiter) != 1 or delimiter in "\r\n"):
        raise CatalogError("delimiter must be one character (or use format='whitespace').")
    if format not in (None, "csv", "tsv", "whitespace"):
        raise CatalogError("Supported text formats: csv, tsv, whitespace.")
    comment = comment or None
    if comment is not None and (not isinstance(comment, str) or len(comment) != 1 or comment.isspace() or
                                comment == delimiter or comment == '"'):
        raise CatalogError("The comment character must be one visible character, other than the separator or a quote.")
    _count(header_line, "The column-names line", 1)
    _count(skip_lines, "Lines to skip at the start", 0)
    _count(skip_footer, "Lines to skip at the end", 0)
    if header_line is not None and names is not None:
        raise CatalogError("Give either explicit names or a column-names line, not both.")
    before = max(skip_lines or 0, header_line or 0)
    prefix = []
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            while True:
                line = stream.readline()
                if not line:
                    raise CatalogError("No data records after the skipped lines." if before else
                                       "The catalog is empty or contains only comments.")
                if len(prefix) < before or not line.strip() or (comment and line.lstrip().startswith(comment)):
                    prefix.append(line.rstrip("\r\n"))
                else:
                    break
            sample = line + stream.read(65536)
        skip = len(prefix)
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
        inline = comment if format == "whitespace" else None
        nrows = None
        if skip_footer:
            # Records among the last skip_footer non-blank lines are excluded through nrows.
            records, tail = 0, []
            with path.open(encoding="utf-8-sig", newline="") as stream:
                for number, text in enumerate(stream):
                    if number < skip or not text.strip():
                        continue
                    record = not (inline and text.lstrip().startswith(inline))
                    records += record
                    tail.append(record)
                    if len(tail) > skip_footer:
                        tail.pop(0)
            nrows = records-sum(tail)
            if nrows < 1:
                raise CatalogError("No data records remain after skipping the last lines.")
        # Share lexical rules with the real reader: quoting, inline whitespace
        # comments and blank records must have exactly the same interpretation.
        with warnings.catch_warnings():
            warnings.simplefilter("error", pd.errors.ParserWarning)
            frame = pd.read_csv(path, sep=r"\s+" if format == "whitespace" else delimiter, comment=inline,
                                header=None, names=list(range(len(names))) if names is not None else None,
                                skiprows=skip, nrows=32 if nrows is None else min(32, nrows), dtype="string",
                                index_col=False, keep_default_na=False, encoding="utf-8-sig", on_bad_lines="error")
        records = frame.fillna("").to_numpy().tolist()
    except (OSError, UnicodeError, csv.Error, pd.errors.ParserError, pd.errors.EmptyDataError, pd.errors.ParserWarning) as exc:
        raise CatalogError(f"Cannot inspect text catalog: {exc}") from exc
    if not records:
        raise CatalogError("No table records found.")
    notices, names_line = [], None
    width = len(records[0])
    if header_line is not None:
        original = _split(_strip_comment(prefix[header_line-1], comment), format, delimiter)
        if len(original) != width:
            raise CatalogError(f"Line {header_line} has {len(original)} names, but the data have {width} columns.")
        has_header, names_line = False, header_line
        notices.append(f"Column names read from line {header_line}.")
    else:
        has_header = (names is None and not any(numeric(v) for v in records[0])) if header == "auto" else header
        original = list(names) if names is not None else (records[0] if has_header else [f"column_{i+1}" for i in range(width)])
        if header == "auto" and names is None and not has_header and comment:
            # The last non-empty comment line before the data, as in "# id ra dec mag".
            number = next((i for i in range(skip-1, -1, -1) if _strip_comment(prefix[i], comment)), None)
            if number is not None and prefix[number].lstrip().startswith(comment):
                labels = _split(_strip_comment(prefix[number], comment), format, delimiter)
                if len(labels) == width and len(set(labels)) == width and not any(numeric(v) or not v for v in labels):
                    original, names_line = labels, number+1
                    notices.append(f"Column names read from the comment on line {number+1}.")
    canonical, mapping = unique_names(original)
    data = records[1:] if has_header else records
    for row in data:
        if len(row) != len(canonical):
            raise CatalogError(f"Inconsistent field count in preview: expected {len(canonical)}, found {len(row)}. Check separator and header settings.")
    renamed = [m for m in mapping if m["original"] != m["name"]]
    if renamed:
        notices.append(f"{len(renamed)} column name(s) renamed; every column is retained.")
    if header == "auto" and names is None and header_line is None:
        notices.append("Header inferred from the sample; verify it in the preview.")
    return {"format": format, "delimiter": delimiter, "header": bool(has_header), "skiprows": skip,
            "comments": [line for line in prefix if not line.strip() or (comment and line.lstrip().startswith(comment))],
            "columns": canonical, "column_name_mapping": mapping, "preview": data[:10], "warnings": notices,
            "comment": comment, "header_line": names_line, "nrows": nrows}
