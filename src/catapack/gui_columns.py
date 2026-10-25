"""One post-import role editor embedded in the Catalogs tab."""
from dataclasses import asdict
import tkinter as tk
from tkinter import ttk
from .catalog import SkyColumns
from .gui_roles import ColumnRoles
from .gui_help import hint, field_help


def apply_roles(app,mappings):
    """Validate every catalog atomically before clearing stale analysis."""
    catalogs={"left":app.left,"right":app.right,**{"extra:"+a:c for a,c in app.combinations.extra_catalogs.items()}}
    def operation():
        updated={}
        for key,cat in catalogs.items():
            mapping=dict(mappings[key]); roles=mapping.pop("roles",None)
            new=cat.with_columns(**mapping)
            if roles is None:
                roles=asdict(ColumnRoles.from_catalog(new))
                if roles["spatial"]=="Sky" and new.sky is None:
                    roles["spatial"]="XY" if roles["x"] and roles["y"] else "None"
            updated[key]=ColumnRoles(**roles).apply(new)
        return updated
    def accept(updated):
        app._accept_catalogs([updated["left"],updated["right"]])
        app.combinations.extra_catalogs={k[6:]:c for k,c in updated.items() if k.startswith("extra:")}
        app.combinations.update_references();app.column_editor.refresh()
        app.status.set("Column roles applied to matching, automatic/manual alignment and photometry. Previous results cleared.")
    app._start("Applying column roles…",operation,accept)


class ColumnRoleEditor:
    def __init__(self,app,parent):
        self.app=app;self.frame=ttk.Frame(parent);self.frame.pack(fill="both",expand=True)
        self.fields={};self.widgets=[]
        intro=ttk.Label(self.frame,text="Load catalogs first. Assign their columns here once for every analysis tab.",wraplength=280)
        intro.pack(anchor="w",pady=(5,8))
        hint(intro,"Import preserves tables without requiring IDs or coordinates. After loading, assign roles from the columns actually read. Applying changes clears previous results.",app)
        self.notebook=ttk.Notebook(self.frame);self.notebook.pack(fill="x")
        self.error=tk.StringVar()
        ttk.Label(self.frame,textvariable=self.error,wraplength=280).pack(fill="x",pady=5)
        self.apply_button=app._button(self.frame,"Apply column roles",self.apply,style="Accent.TButton")
        self.apply_button.pack(fill="x",pady=5)
        self.refresh()

    def refresh(self):
        self._busy_state=None
        for child in self.notebook.winfo_children():child.destroy()
        self.fields={};self.widgets=[]
        catalogs=[("left","Reference",self.app.left),("right","Comparison",self.app.right)]
        if hasattr(self.app,"combinations"):
            catalogs += [("extra:"+a,a,c) for a,c in self.app.combinations.extra_catalogs.items()]
        self.signature=self.current_signature()
        available=all(c is not None for _,_,c in catalogs)
        self.apply_button.state(["!disabled"] if available and not self.app.busy else ["disabled"])
        for key,title,cat in catalogs:
            page=ttk.Frame(self.notebook,padding=5);self.notebook.add(page,text=title)
            if cat is None:
                ttk.Label(page,text="Available after loading.").pack(anchor="w");continue
            roles=ColumnRoles.from_catalog(cat)
            values={**asdict(roles),"id_column":"" if cat.metadata.get("generated_id") else cat.id_column,
                    "ra":cat.sky.ra if cat.sky else "","dec":cat.sky.dec if cat.sky else "",
                    "ra_unit":cat.sky.ra_unit if cat.sky else "deg","dec_unit":cat.sky.dec_unit if cat.sky else "deg",
                    "epoch":(cat.sky.epoch or "") if cat.sky else ""}
            names=[c for c in cat.table if c!=cat.metadata.get("generated_id_column")]
            self.fields[key]={name:tk.StringVar(value=v) for name,v in values.items()}
            groups=[("Identity",[("External ID (blank: row index)","id_column")]),
                    ("Spatial reference",[("Use for alignment","spatial"),("Right ascension","ra"),("Declination","dec"),
                       ("RA unit","ra_unit"),("Dec unit","dec_unit"),("Position epoch","epoch"),
                       ("Native X column","x"),("Native Y column","y"),("Native plane unit","unit")]),
                    ("Photometry",[("Magnitude","magnitude"),("Uncertainty (optional)","error"),("Sampling priority (optional)","priority"),("Ignore priority values","priority_exclude")])]
            for title,items in groups:
                box=ttk.LabelFrame(page,text=title,padding=5);box.pack(fill="x",pady=3)
                hint(box,{"Identity":"Choose an exact external identifier, or keep the generated local row index. IDs can repeat; rows remain independently identifiable.",
                          "Spatial reference":"Declare sky and/or native coordinate columns here. The active Sky/XY reference drives fitting; sky matching may still use declared RA/Dec independently. Units describe stored values and are not inferred from names.",
                          "Photometry":"Choose primary measurements and optional uncertainties. Sampling priority ranks initialization stars separately from photometry; Ignore priority values excludes explicit sentinels only from that initial sample."}[title],self.app)
                for label,name in items:
                    row=ttk.Frame(box);row.pack(fill="x",pady=2);row.columnconfigure(1,weight=1)
                    caption=ttk.Label(row,text=label,wraplength=115,width=17);caption.grid(row=0,column=0,sticky="w",padx=(0,4))
                    choices=(["None","Sky","XY"] if name=="spatial" else
                             list(dict.fromkeys([values[name],"deg","hourangle","rad","arcsec"])) if name.endswith("_unit") else ["",*names])
                    widget=(ttk.Entry(row,textvariable=self.fields[key][name],width=1) if name in ("epoch","unit","priority_exclude") else
                            ttk.Combobox(row,textvariable=self.fields[key][name],values=choices,state="readonly",width=1))
                    widget.grid(row=0,column=1,sticky="ew");self.widgets.append(widget)
                    description=field_help({"id_column":"id","magnitude":"mag"}.get(name,name))
                    hint(widget,description,self.app);hint(caption,description,self.app)
        self.error.set("")
        for fields in self.fields.values():
            for var in fields.values():var.trace_add("write",lambda *_:self.error.set("Unapplied changes — click Apply column roles."))
        self.set_busy(self.app.busy)
        self.app.catalog_layout.inspector.install_bindings()

    def set_busy(self,busy):
        loaded=self.app.left is not None and self.app.right is not None
        state=(busy,loaded)
        if getattr(self,"_busy_state",None)==state:return
        self._busy_state=state
        self.apply_button.state(["disabled"] if busy or not loaded else ["!disabled"])
        for widget in self.widgets:
            widget.configure(state="disabled" if busy else "readonly" if isinstance(widget,ttk.Combobox) else "normal")

    def current_signature(self):
        cats=[self.app.left,self.app.right]
        if hasattr(self.app,"combinations"):cats+=list(self.app.combinations.extra_catalogs.values())
        return tuple((id(c),repr(c.sky),c.id_column,repr(c.metadata.get("gui_column_roles"))) if c is not None else None for c in cats)

    def apply(self):
        if self.app.busy:return
        mappings={}
        try:
            for key,fields in self.fields.items():
                values={k:v.get().strip() for k,v in fields.items()}
                if bool(values["ra"])!=bool(values["dec"]):raise ValueError("Select both RA and Dec, or leave both blank.")
                if values["ra"] and values["ra"]==values["dec"]:raise ValueError("RA and Dec must be distinct columns.")
                sky=SkyColumns(values["ra"],values["dec"],"icrs",ra_unit=values["ra_unit"],dec_unit=values["dec_unit"],epoch=values["epoch"] or None) if values["ra"] else None
                mappings[key]={"id_column":values["id_column"] or None,"sky":sky,
                               "roles":{k:values[k] for k in ColumnRoles.__dataclass_fields__}}
        except ValueError as exc:self.error.set(str(exc));return
        apply_roles(self.app,mappings)


def choose_columns(app):
    """Navigation shortcut for callers; never a second editor."""
    if app.column_editor.signature!=app.column_editor.current_signature():app.column_editor.refresh()
    app.tabs.select(app.catalog_tab)
    app.catalog_setup.select(app.roles_page)
    app.catalog_layout.inspector.canvas.yview_moveto(0)
    return app.column_editor.frame
