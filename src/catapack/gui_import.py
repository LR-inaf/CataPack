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
    info = tk.StringVar(value="Inspecting a small sample...")
    ttk.Label(box, textvariable=info, wraplength=850, justify="left").pack(anchor="w", fill="x")
    status = tk.StringVar()
    ttk.Label(box, textvariable=status, wraplength=850).pack(anchor="w", pady=(6, 0))
    footer = ttk.Frame(box); footer.pack(side="bottom", fill="x", pady=(10, 0))
    table = app._table(box)
    state = {"options": None}
    def options():
        return {} if fixed else {**SEPARATORS[separator.get()], "header": HEADERS[header.get()]}
    def refresh():
        if app.busy:
            return
        chosen = options()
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
            if "header" in metadata:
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
        if state["options"] != options():
            status.set("Update the preview before using the changed settings."); return
        chosen = options()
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
