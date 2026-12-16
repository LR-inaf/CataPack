"""Review detected import settings and sample data before a full load."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from .binary_io import binary_format
from .errors import CatalogError
from .io import preview_catalog
from .gui_help import hint


SEPARATORS = {"Auto": {}, "Comma": {"format": "csv", "delimiter": ","},
              "Tab": {"format": "tsv", "delimiter": "\t"},
              "Whitespace": {"format": "whitespace"},
              "Semicolon": {"format": "csv", "delimiter": ";"},
              "Pipe": {"format": "csv", "delimiter": "|"}}
HEADERS = {"Auto": "auto", "First record is header": True, "No header": False}
LAYOUT_FIELDS = (
    ("header_line", "Names on line", 6,
     "Number of the file line (see File start) that holds the column names. A leading comment character there "
     "is removed, so a commented names line such as '#  id  ra  dec' works. Blank: Auto finds a names line "
     "commented just above the data when it has one label per column."),
    ("skip_lines", "Skip first lines", 6,
     "Lines at the start of the file that are never data, whatever they contain. Comment and blank lines "
     "just after them are skipped too. Blank: only the leading comment and blank lines."),
    ("skip_footer", "Skip last lines", 6,
     "Non-blank lines at the end of the file that are not data, such as a summary or totals line."),
    ("comment", "Comment character", 4,
     "Lines starting with this character are skipped before the data and, in whitespace tables, the rest "
     "of a line after it is ignored. Leave it empty if the character can occur in the data."))
NAMES_HELP = ("Column names typed by hand, separated by commas (or by spaces when there is no comma), one per data "
              "column from left to right, for example: id, ra, dec, mag. Use it when the file has no names line or "
              "when its names line does not match the data. A names line in the file, if any, is then skipped as a "
              "comment or with Header: First record is header. Blank: names come from the file.")
LINE_NUMBERS = "Line numbers must be whole numbers (the names line starts at 1)."
FILE_START_LINES = 15


def parse_names(text):
    """Column names from a comma-separated (or, without commas, space-separated) list; None when blank."""
    text = text.strip()
    if not text:
        return None
    names = [name.strip() for name in text.split(",")] if "," in text else text.split()
    if any(not name for name in names):
        raise ValueError("Column names: one of the names is empty (check for a doubled or trailing comma).")
    if len(set(names)) != len(names):
        raise ValueError("Column names: every name must be different.")
    return names


def _layout_options(values):
    """Text-layout options from the dialog fields (ValueError with a message for a malformed field)."""
    chosen = {}
    for key in ("header_line", "skip_lines", "skip_footer"):
        text = values[key].strip()
        if text:
            try:
                number = int(text)
            except ValueError:
                raise ValueError(LINE_NUMBERS) from None
            if number < (1 if key == "header_line" else 0):
                raise ValueError(LINE_NUMBERS)
            chosen[key] = number
    names = parse_names(values.get("names", ""))
    if names is not None:
        if "header_line" in chosen:
            raise ValueError("Give either the Names on line or the Column names, not both.")
        chosen["names"] = names
    comment = values["comment"].strip()
    if comment != "#":
        chosen["comment"] = comment or None
    return chosen


def _file_start(path, count=FILE_START_LINES):
    """First lines of a text file, numbered, for choosing the names line and lines to skip."""
    lines = []
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as stream:
            for number, line in enumerate(stream, 1):
                if number > count:
                    break
                lines.append(f"{number:>4}  {line.rstrip()[:240]}")
    except OSError as exc:
        return str(exc)
    return "\n".join(lines)


def configure_import(app, side):
    """Compatibility entry point for the reference/comparison fields (programmatic API)."""
    path = app.fields[side+"_path"].get().strip()
    if not app._guard(bool(path), "Choose a catalog file first.") or app.busy:
        return
    def applied(options):
        app.import_options[side] = options
        app.import_paths[side] = path
        app.status.set("Import settings saved. Load catalogs to read the complete tables.")
    record = {"path": path, "profile": app.fields[side+"_profile"].get(),
              "selector": app.fields[side+"_selector"].get().strip(), "options": app.catalog_import_options(side)}
    return configure_import_record(app, record, applied)


def configure_import_record(app, record, applied, *, parent=None):
    """Preview one file and choose text separator/header; applied(options) receives the result."""
    path, profile, selector = record["path"], record["profile"], record["selector"]
    if app.busy:
        return
    fixed = binary_format(path) in ("fits", "parquet", "hdf5") or profile == "hugs"
    saved = record.get("options") or {}
    separator = tk.StringVar(value=next((k for k, v in SEPARATORS.items() if v and
                            all(saved.get(a) == b for a, b in v.items())), "Auto"))
    header = tk.StringVar(value=next((k for k, v in HEADERS.items() if saved.get("header", "auto") == v), "Auto"))
    layout = {key: tk.StringVar(value="" if saved.get(key) in (None, 0) else str(saved[key]))
              for key in ("header_line", "skip_lines", "skip_footer")}
    layout["comment"] = tk.StringVar(value=saved.get("comment", "#") or "")
    layout["names"] = tk.StringVar(value=", ".join(saved.get("names") or []))
    owner = parent or app.root
    px = app.ui.px if hasattr(app, "ui") else (lambda v: v)
    window = tk.Toplevel(owner); window.title("Import setup / preview")
    window.transient(owner); window.geometry(f"{px(920)}x{px(620)}"); window.minsize(px(650), px(440))
    window.configure(background=app.colors["bg"])
    box = ttk.Frame(window, padding=16); box.pack(fill="both", expand=True)
    ttk.Label(box, text=Path(path).name, style="Heading.TLabel").pack(anchor="w")
    controls = ttk.Frame(box); controls.pack(fill="x", pady=10)
    for label, variable, choices, text in (
        ("Separator", separator, list(SEPARATORS), "Auto detects comma, tab, semicolon, pipe or whitespace from a small sample, regardless of the extension."),
        ("Header", header, list(HEADERS), "Verify whether the first table record contains column names. Choose No header to retain it as data.")):
        caption=ttk.Label(controls, text=label);caption.pack(side="left", padx=(0, 6))
        if fixed:
            text += " This control is disabled because the selected binary format or HUGS profile defines the layout."
        hint(caption,text,app)
        widget = ttk.Combobox(controls, textvariable=variable, values=choices, state="disabled" if fixed else "readonly", width=24)
        widget.pack(side="left", padx=(0, 12)); hint(widget, text, app)
    if not fixed:
        lines = ttk.Frame(box); lines.pack(fill="x", pady=(0, 8))
        for key, label, width, text in LAYOUT_FIELDS:
            caption = ttk.Label(lines, text=label); caption.pack(side="left", padx=(0, 6))
            entry = ttk.Entry(lines, textvariable=layout[key], width=width)
            entry.pack(side="left", padx=(0, 12))
            hint(caption, text, app); hint(entry, text, app)
        named = ttk.Frame(box); named.pack(fill="x", pady=(0, 8))
        caption = ttk.Label(named, text="Column names"); caption.pack(side="left", padx=(0, 6))
        entry = ttk.Entry(named, textvariable=layout["names"]); entry.pack(side="left", fill="x", expand=True)
        hint(caption, NAMES_HELP, app); hint(entry, NAMES_HELP, app)
        ttk.Label(box, text="File start", style="Subtitle.TLabel").pack(anchor="w")
        start = tk.Text(box, height=7, wrap="none", font="TkFixedFont", background=app.colors["panel"],
                        foreground=app.colors["fg"], insertbackground=app.colors["fg"], relief="flat",
                        borderwidth=0, highlightthickness=0)
        start.insert("1.0", _file_start(path)); start.configure(state="disabled")
        start.pack(fill="x", pady=(2, 8))
        hint(start, "The first lines of the file with their numbers, to choose the names line and the lines to skip.", app)
    info = tk.StringVar(value="Inspecting a small sample...")
    ttk.Label(box, textvariable=info, wraplength=850, justify="left").pack(anchor="w", fill="x")
    status = tk.StringVar()
    ttk.Label(box, textvariable=status, wraplength=850).pack(anchor="w", pady=(6, 0))
    footer = ttk.Frame(box); footer.pack(side="bottom", fill="x", pady=(10, 0))
    table = app._table(box)
    state = {"options": None}
    def options():
        if fixed:
            return {}
        return {**SEPARATORS[separator.get()], "header": HEADERS[header.get()],
                **_layout_options({key: variable.get() for key, variable in layout.items()})}
    def refresh():
        if app.busy:
            return
        try:
            chosen = options()
        except ValueError as exc:
            status.set(str(exc)); return
        settings = dict(chosen)
        if profile == "hugs": settings["profile"] = "hugs"
        if selector:
            key = "dataset" if Path(path).suffix.lower() in (".h5", ".hd5", ".hdf5") else "hdu"
            settings[key] = int(selector) if key == "hdu" and selector.isdigit() else selector
        state["options"] = None
        status.set("Reading sample...")
        def operation():
            try:
                return preview_catalog(path, **settings)
            except (CatalogError, ValueError, OSError) as exc:
                return {"error": str(exc)}
        def accept(result):
            if not window.winfo_exists():
                return
            if "error" in result:
                status.set(result["error"]); return
            state["options"] = chosen
            metadata = result["metadata"]
            layout = f"{metadata.get('storage_format', metadata.get('format', 'table'))}"
            if metadata.get("header_line"):
                layout += f" | Names: line {metadata['header_line']}"
            elif "header" in metadata:
                layout += " | Header: "+("yes" if metadata["header"] else "no")
            renamed = [m for m in metadata.get("column_name_mapping", []) if m["original"] != m["name"]]
            details = [f"column {m['position']}: {m['original'] or '(blank)'} -> {m['name']}" for m in renamed]
            info.set(layout+" | "+str(len(result["columns"]))+" loaded columns\n"+
                     "\n".join(metadata.get("import_warnings", []))+ ("\n"+"; ".join(details) if details else ""))
            app._show(table, result["preview"])
            status.set("Sample only. Input files are preserved; IDs and sky roles are assigned after loading.")
        app._start("Inspecting import settings...", operation, accept)
    def apply():
        if app.busy:
            return
        try:
            chosen = options()
        except ValueError as exc:
            status.set(str(exc)); return
        if state["options"] != chosen:
            status.set("Update the preview before using the changed settings."); return
        window.destroy()
        applied(chosen)
        if parent is not None:
            try: parent.grab_set()  # give the modal import window its grab back
            except tk.TclError: pass
    ttk.Button(footer, text="Update preview", command=refresh).pack(side="left")
    ttk.Button(footer, text="Use settings", command=apply, style="Accent.TButton").pack(side="right")
    from .gui_help import help_tree, COMMON_HELP
    help_tree(window,app,COMMON_HELP)
    from .documentation import bind_documentation
    bind_documentation(window,"catalogs",app)
    refresh()
    if parent is not None:
        window.grab_set()
    return window
