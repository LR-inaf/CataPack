"""Explicit disk workflow: source previews, block processing and pair inspection."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import numpy as np
from astropy import units as u
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from . import open_catalog, DiskCatalog, crossmatch_to_disk, register_sources
from .alignment import TangentPlane
from .gui_navigation import MouseNavigation
from .gui_help import hint,field_help,help_tree,COMMON_HELP
from .parameters import field_text


class LargeCatalogDialog:
    def __init__(self, app):
        self.app=app; self.root=tk.Toplevel(app.root); self.root.title("Large catalogs · disk workflow")
        self.root.geometry("1150x760"); self.sources={}; self.vars={}; self.stores={}; self.result=None; self.points=None
        controls=ttk.Frame(self.root,padding=8); controls.pack(side="left",fill="y")
        main=ttk.Frame(self.root,padding=8); main.pack(side="left",fill="both",expand=True)
        self.info=tk.StringVar(value="Preview reads at most 150 records. Full catalogs remain on disk.")
        ttk.Label(main,textvariable=self.info,wraplength=750).pack(fill="x")
        self.previews=ttk.Notebook(main); self.previews.pack(fill="both",expand=True)
        self.tables={}
        for side,label in (("left","Reference"),("right","Comparison")):
            box=ttk.LabelFrame(controls,text=label,padding=6); box.pack(fill="x",pady=5)
            path=tk.StringVar(value=app.fields[side+"_path"].get()); self.vars[side+"_path"]=path
            entry=ttk.Entry(box,textvariable=path,width=32);entry.pack(fill="x")
            hint(entry,field_help("path")+" Preview file reads a small sample and enables the column selectors below. Import settings are reused from the main window only for the same file path.",app)
            ttk.Button(box,text="Preview file",command=lambda s=side:self.preview(s)).pack(fill="x")
            for key,default in (("id",""),("x","x"),("y","y"),("ra","ra"),("dec","dec")):
                row=ttk.Frame(box); row.pack(fill="x",pady=1)
                caption=ttk.Label(row,text=key.upper(),width=5);caption.pack(side="left")
                var=tk.StringVar(value=default); self.vars[side+"_"+key]=var
                widget=ttk.Combobox(row,textvariable=var,width=23,state="disabled"); widget.pack(side="right")
                description={
                    "ra":"Right-ascension column in ICRS DEGREES (0 to 360). This disk dialog does not offer angular-unit conversion: convert hours/radians first or use the main workflow. Required in both catalogs for Sky match, and in the reference only for Pixel → sky. Unused for Pixel → pixel.",
                    "dec":"Declination column in ICRS DEGREES (-90 to +90). Assign it together with RA. This disk dialog has no unit selector or automatic epoch correction. Required in both catalogs for Sky match, and in the reference only for Pixel → sky. Unused for Pixel → pixel.",
                    "x":"Horizontal detector coordinate in pixels. Required in both catalogs for Pixel → pixel, and in the comparison only for Pixel → sky. Unused for Sky match. The comparison is transformed into the reference system.",
                    "y":"Vertical detector coordinate in pixels, in the same convention and unit as X. Required in both catalogs for Pixel → pixel, and in the comparison only for Pixel → sky. Unused for Sky match.",
                }.get(key,field_help(key))
                hint(widget,description+" Preview this file before assigning its roles. These settings belong to this disk workflow.",app)
                hint(caption,widget.tooltip.text,app)
                self.vars[side+"_"+key+"_widget"]=widget
            panel=ttk.Frame(self.previews); self.previews.add(panel,text=label+" preview")
            self.tables[side]=app._table(panel)
        self.mode=tk.StringVar(value="Sky match"); self.radius=tk.StringVar(value=field_text("match.radius_arcsec"))
        self.memory=app.working_memory  # shared with Combination and View → Working memory
        self.policy=tk.StringVar(value=field_text("match.policy"))
        for label,var,choices,description in (("Operation",self.mode,["Sky match","Pixel → pixel","Pixel → sky"],"Sky match searches the original RA/Dec in both catalogs, in ICRS degrees, without fitting. Pixel → pixel registers comparison X/Y into reference X/Y. Pixel → sky registers comparison X/Y into the reference celestial tangent plane in arcseconds. Registration uses local triangles and an affine model; it does not export a standard WCS. Preview both files and assign the columns required by your chosen operation first."),
                                  ("Assignment",self.policy,["unique","greedy","all"],field_help("policy")+" This choice applies to Sky match only. Registration uses unique pairs.")):
            caption=ttk.Label(controls,text=label);caption.pack(anchor="w");hint(caption,description,app)
            widget=ttk.Combobox(controls,textvariable=var,values=choices,state="readonly");widget.pack(fill="x");hint(widget,description,app)
        for label,var,description in (("Radius / tolerance [arcsec or pixel]",self.radius,"Maximum allowed separation: arcseconds for Sky match or Pixel → sky, reference pixels for Pixel → pixel. For registration this controls fitting/refinement; for Sky match it is the search radius. A larger value admits more distant and potentially ambiguous neighbors."),("Working memory [MiB]",self.memory,"Target budget in mebibytes for temporary numeric processing buffers; blank for automatic (one eighth of the RAM, at least 256 MiB). The same value as View → Working memory and Combination. Catalog caches and results are stored on disk. This is not a hard limit on total process RAM; indices and other bookkeeping also need memory. Allow disk space for caches and output.")):
            caption=ttk.Label(controls,text=label);caption.pack(anchor="w");hint(caption,description,app)
            widget=ttk.Entry(controls,textvariable=var);widget.pack(fill="x");hint(widget,description,app)
        ttk.Button(controls,text="Run to new folder…",command=self.run).pack(fill="x",pady=10)
        ttk.Label(controls,text="Sky inputs: ICRS degrees.\nOther units: use the main workflow.\nRegistration uses unique pairs,\nlocal triangles and affine refinement.",wraplength=250).pack(anchor="w")
        plots=ttk.Frame(self.previews); self.previews.add(plots,text="Fields / residuals")
        row=ttk.Frame(plots); row.pack(fill="x")
        self.plot_kind=tk.StringVar(value="Fields")
        combo=ttk.Combobox(row,textvariable=self.plot_kind,values=["Fields","Residual vectors","Residual distribution"],state="readonly")
        combo.pack(side="left"); combo.bind("<<ComboboxSelected>>",lambda _:self.draw())
        hint(combo,"Choose a diagnostic of the disk result: Fields overlays sampled positions, Residual vectors shows offsets at their field locations, Residual distribution compares the two offset components. Only a bounded sample is drawn. Select a pair in the table below to inspect it; this does not change its assignment.",app)
        self.figure=Figure(figsize=(7,4),layout="constrained"); self.ax=self.figure.add_subplot()
        self.canvas=FigureCanvasTkAgg(self.figure,master=plots); self.canvas.get_tk_widget().pack(fill="both",expand=True)
        self.navigation=MouseNavigation(self.canvas,[self.ax])
        self.pair_table=app._table(plots); self.pair_table.configure(height=5)
        self.pair_table.bind("<<TreeviewSelect>>",lambda _:self.draw())
        help_tree(self.root,app,COMMON_HELP)
        from .documentation import bind_documentation
        bind_documentation(self.root,"large-catalogs",app)

    def source(self,side,sky=False):
        from .catalog import SkyColumns
        path=self.vars[side+"_path"].get()
        options=self.app.catalog_import_options(side) if path == self.app.fields[side+"_path"].get() else {}
        options.pop("id_column",None); options.pop("sky",None)
        if Path(path).name == "hugs_cat.txt": options["profile"]="hugs"
        return open_catalog(path,id_column=self.vars[side+"_id"].get() or None,
                    sky=SkyColumns(self.vars[side+"_ra"].get(),self.vars[side+"_dec"].get(),"icrs") if sky else None,**options)

    def preview(self,side):
        try:
            source=self.source(side)
            batch=next(source.iter_batches(batch_size=150),None)
            columns=list(batch.table) if batch is not None else source.inspect()["columns"]
            for key in ("id","x","y","ra","dec"):
                self.vars[side+"_"+key+"_widget"].configure(values=["",*columns])
                self.vars[side+"_"+key+"_widget"].configure(state="readonly")
            if batch is not None:self.app._show(self.tables[side],batch.table)
            self.sources[side]=source; self.previews.select(0 if side == "left" else 1)
        except Exception as exc:messagebox.showerror("Catalog preview",str(exc),parent=self.root)

    def run(self):
        if self.app.busy:return
        if any(s not in self.sources or str(self.sources[s].path)!=str(Path(self.vars[s+"_path"].get()).resolve()) for s in ("left","right")):
            messagebox.showerror("Catalog preview","Preview both input files before assigning their roles and running the disk workflow.",parent=self.root);return
        try:
            mode=self.mode.get(); tolerance=float(self.radius.get()); memory=self.app.apply_working_memory(); policy=self.policy.get()
            sources={s:self.source(s,sky=mode == "Sky match" or (mode == "Pixel → sky" and s == "left")) for s in ("left","right")}
            columns={s:(self.vars[s+"_x"].get(),self.vars[s+"_y"].get()) for s in sources}
        except Exception as exc:messagebox.showerror("Disk settings",str(exc),parent=self.root);return
        target=filedialog.asksaveasfilename(parent=self.root,title="New disk result folder",initialfile="large-results")
        if not target:return
        target=Path(target)
        if target.exists():messagebox.showerror("Output exists","Choose a new folder.",parent=self.root);return
        def work():
            # Cache only inside the user-selected workspace; no complete read().
            if mode == "Sky match":
                import tempfile, shutil
                from .disk import publish, DiskMatchResult
                stage=Path(tempfile.mkdtemp(prefix=".large-",dir=target.parent))
                try:
                    stores={s:DiskCatalog.create(src,stage/s,cancel=self.app.cancel_event.is_set) for s,src in sources.items()}
                    crossmatch_to_disk(stores["left"],stores["right"],stage/"matches",radius=tolerance*u.arcsec,
                        policy=policy,working_memory_mb=memory,cancel=self.app.cancel_event.is_set)
                    publish(stage,target)
                except BaseException:
                    shutil.rmtree(stage,ignore_errors=True);raise
                result=DiskMatchResult(target/"matches")
                stores={s:DiskCatalog(target/s) for s in sources}
                return result,stores,next(result.iter_batches(batch_size=150))
            result=register_sources(sources["right"],sources["left"],target,
                moving_columns=columns["right"],reference_columns=columns["left"],reference_sky=mode == "Pixel → sky",
                tolerance=tolerance,working_memory_mb=memory,cancel=self.app.cancel_event.is_set)
            return result,{"left":result.reference,"right":result.moving},next(result.matches.iter_batches(batch_size=150))
        def accept(value):
            self.result,self.stores,self.frame=value; self.operation=mode; self.columns=columns
            self.app._show(self.pair_table,self.frame)
            self.info.set(f"Disk result: {target} · first {len(self.frame)} pairs shown; click a row to highlight. Full results remain on disk.")
            self.prepare_points();self.previews.select(2);self.draw()
        self.app._start("Processing catalogs on disk…",work,accept)

    def prepare_points(self):
        if self.frame.empty:self.points=None;return
        lp=self.frame.right_index.to_numpy() if self.operation != "Sky match" else self.frame.left_index.to_numpy()
        rp=self.frame.left_index.to_numpy() if self.operation != "Sky match" else self.frame.right_index.to_numpy()
        lu,li=np.unique(lp,return_inverse=True);ru,ri=np.unique(rp,return_inverse=True)
        left=self.stores["left"].get_rows(lu);right=self.stores["right"].get_rows(ru)
        if self.operation != "Pixel → pixel":
            ra,dec=left.coordinates_deg();ra,dec=ra[li],dec[li]
            plane=TangentPlane(float(np.rad2deg(np.arctan2(np.sin(np.deg2rad(ra)).mean(),np.cos(np.deg2rad(ra)).mean()))),float(np.median(dec)))
            ref=plane.project(ra,dec)
            if self.operation == "Sky match":mov=plane.project(*np.column_stack(right.coordinates_deg())[ri].T)
            else:mov=plane.project(*self.result.model.apply_sky(right.table[list(self.columns["right"])].to_numpy(float)[ri]).T)
            unit="arcsec"
        else:
            ref=left.table[list(self.columns["left"])].to_numpy(float)[li]
            mov=self.result.model.apply(right.table[list(self.columns["right"])].to_numpy(float)[ri]);unit="pixel"
        self.points=ref,mov,unit

    def draw(self):
        self.ax.clear()
        if self.points is None:self.canvas.draw_idle();return
        ref,mov,unit=self.points; delta=mov-ref; kind=self.plot_kind.get()
        if kind == "Fields":
            self.ax.scatter(*ref.T,s=12,label="Reference");self.ax.scatter(*mov.T,s=22,marker="+",label="Comparison aligned")
        elif kind == "Residual vectors":
            self.ax.scatter(*ref.T,s=4,alpha=.3);self.ax.quiver(*ref.T,*delta.T,angles="xy",scale_units="xy",scale=1)
        else:self.ax.scatter(*delta.T,s=12)
        selection=self.pair_table.selection()
        if selection:
            i=self.pair_table.index(selection[0]); xy=delta[i] if kind == "Residual distribution" else ref[i]
            self.ax.scatter(*xy,s=150,facecolors="none",edgecolors="crimson",linewidths=2)
            row=self.frame.iloc[i]
            self.ax.annotate(f"{row.left_id} / {row.right_id}\nΔ=({delta[i,0]:.6f}, {delta[i,1]:.6f}) {unit}",xy,xytext=(10,12),textcoords="offset points",bbox=dict(boxstyle="round",fc="white",alpha=.9))
        self.ax.set_aspect("equal",adjustable="box"); self.ax.set_anchor("C")
        self.ax.set_xlabel(f"X [{unit}]");self.ax.set_ylabel(f"Y [{unit}]")
        self.ax.set_title(kind+" · first 150 accepted pairs")
        if kind == "Fields":self.ax.legend()
        self.navigation.rebuild();self.canvas.draw_idle()
