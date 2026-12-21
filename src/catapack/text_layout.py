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


def _names_marker(line, comment):
    """True for a "#N" names line: the comment character, N, then a space (IRAF/DAOPHOT style)."""
    text = line.lstrip()
    return bool(comment) and text.startswith(comment+"N") and text[len(comment)+1:len(comment)+2] in ("", " ", "\t")


def _strip_comment(line, comment):
    text = line.strip()
    if comment and text.startswith(comment):
        text = text[len(comment)+1 if _names_marker(text, comment) else len(comment):].strip()
    return text


def _marked_names(prefix, comment, format, delimiter):
    """(names, first line number) from "#N" lines, joining "#N ... \\" continuations; None without them."""
    numbers = [i for i, line in enumerate(prefix) if _names_marker(line, comment)]
    if not numbers:
        return None
    labels = []
    for i in numbers:
        text = _strip_comment(prefix[i], comment)
        labels += _split(text[:-1].rstrip() if text.endswith("\\") else text, format, delimiter)
    return [v for v in labels if v], numbers[0]+1


def _split(text, format, delimiter):
    if format == "whitespace":
        return text.split()
    return [value.strip() for value in next(csv.reader([text], delimiter=delimiter), [])]


def _widths(sample, format, delimiter, inline, limit=12):
    """Field counts of the first records of a raw sample, before any padding by the parser."""
    widths = []
    for text in sample.splitlines():
        if inline and inline in text:
            text = text.split(inline, 1)[0]
        if not text.strip():
            continue
        widths.append(len(_split(text.strip(), format, delimiter)))
        if len(widths) == limit:
            break
    return widths


def _mismatch_notice(line, names, columns, commented=False):
    what = "a commented line" if commented else "the first record"
    return (f"Line {line} ({what}) has {names} names for {columns} data columns, so its names would land on the "
            f"wrong columns and are not used. The columns are named column_1, column_2, ... instead: type the "
            f"{columns} names in Column names, or correct line {line} in the file.")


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
    (e.g. "# id ra dec mag"); "#N" lines (IRAF/DAOPHOT style, possibly continued
    with a trailing backslash) take precedence and their N is not a name.
    skip_lines physical lines at the start and the last
    skip_footer non-blank lines are never read as data.

    A names line whose count differs from the data columns is never applied:
    the names would be shifted onto the wrong columns. The columns get generic
    names instead, with a warning and ``names_mismatch`` in the result; explicit
    names must match the data width exactly.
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
        mismatch, named_record = None, None
        widths = _widths(sample, format, delimiter, inline)
        records_text = [text.split(inline, 1)[0] if inline else text for text in sample.splitlines()[:2]]
        if names is not None and header == "auto" and len(widths) > 1 and len(records_text) > 1:
            first, second = (_split(text.strip(), format, delimiter) for text in records_text)
            if not any(numeric(v) for v in first) and any(numeric(v) for v in second):
                # A names line left in the data while the names are given: skip it.
                named_record = skip+1
                prefix.append(line.rstrip("\r\n"))
                skip += 1
                header, widths = False, widths[1:]
        if names is not None and widths:
            # Short rows are allowed (missing trailing values); more values than names are not.
            data_width = max(widths[1:] if header is True and len(widths) > 1 else widths)
            if len(names) < data_width:
                raise CatalogError(f"{len(names)} column names given, but the data have {data_width} columns.")
            if len(names) > data_width:
                mismatch = {"line": None, "names": len(names), "columns": data_width}
        elif header is not False and header_line is None and len(widths) > 1 and len(set(widths[1:])) == 1 \
                and widths[0] != widths[1]:
            text = line.split(inline, 1)[0] if inline else line
            if not any(numeric(v) for v in _split(text.strip(), format, delimiter)):
                # A names record with one name too many (or too few): the parser
                # would pad the short rows and shift every later name. Skip it.
                mismatch = {"line": skip+1, "names": widths[0], "columns": widths[1]}
                prefix.append(line.rstrip("\r\n"))
                skip += 1
                header = False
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
    if named_record:
        notices.append(f"Line {named_record} looks like column names and is skipped: the Column names given are used.")
    if mismatch and mismatch["line"] is None:
        notices.append(f"{mismatch['names']} column names given, but no record in the sample has more than "
                       f"{mismatch['columns']} values: the last columns stay empty. Check that no name is extra.")
    elif mismatch:
        notices.append(_mismatch_notice(mismatch["line"], mismatch["names"], mismatch["columns"]))
    if header_line is not None:
        original = _split(_strip_comment(prefix[header_line-1], comment), format, delimiter)
        has_header = False
        if len(original) == width:
            names_line = header_line
            notices.append(f"Column names read from line {header_line}.")
        else:
            mismatch = {"line": header_line, "names": len(original), "columns": width}
            notices.append(_mismatch_notice(header_line, len(original), width,
                                            bool(comment) and prefix[header_line-1].lstrip().startswith(comment)))
            original = [f"column_{i+1}" for i in range(width)]
    else:
        has_header = (names is None and not any(numeric(v) for v in records[0])) if header == "auto" else header
        original = list(names) if names is not None else (records[0] if has_header else [f"column_{i+1}" for i in range(width)])
        if header == "auto" and names is None and not has_header and comment:
            # "#N" names lines (IRAF/DAOPHOT), else the last non-empty comment line
            # before the data, as in "# id ra dec mag".
            marked = _marked_names(prefix[:skip], comment, format, delimiter)
            number = next((i for i in range(skip-1, -1, -1) if _strip_comment(prefix[i], comment)), None)
            if marked is not None:
                labels, number = marked[0], marked[1]-1
            if number is not None and prefix[number].lstrip().startswith(comment):
                labels = labels if marked is not None else _split(_strip_comment(prefix[number], comment), format, delimiter)
                # A commented names line one or two names off (prose comments are left alone).
                if len(set(labels)) == len(labels) > 1 and not any(numeric(v) or not v for v in labels) \
                        and abs(len(labels)-width) <= 2:
                    if len(labels) == width:
                        original, names_line = labels, number+1
                        notices.append(f"Column names read from the comment on line {number+1}.")
                    else:
                        mismatch = {"line": number+1, "names": len(labels), "columns": width}
                        notices.append(_mismatch_notice(number+1, len(labels), width, commented=True))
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
            "comment": comment, "header_line": names_line, "nrows": nrows, "names_mismatch": mismatch}
