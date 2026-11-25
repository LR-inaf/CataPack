"""Side inspectors leave the main pane free for catalog tables and plots."""
import tkinter as tk
from tkinter import ttk


class ScrollableInspector(ttk.Frame):
    def __init__(self, parent, colors):
        super().__init__(parent, width=300)
        self.columnconfigure(0, weight=1); self.rowconfigure(0, weight=1)
        self.grid_propagate(False)
        self.canvas = tk.Canvas(self, width=280, height=1, highlightthickness=0, background=colors["bg"])
        ui = getattr(parent.winfo_toplevel(), "_catapack_ui", None)
        if ui is not None:
            ui.scaled_width(self, 300); ui.scaled_width(self.canvas, 280)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        bar.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=bar.set)
        self.body = ttk.Frame(self.canvas, padding=(0, 0, 8, 0))
        self.item = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.footer = ttk.Frame(self, padding=(0, 7, 8, 0))
        self.footer.grid(row=1, column=0, columnspan=2, sticky="ew")
        self.wrapped = []
        self.remainder = 0.
        self.body.bind("<Configure>", self._content_changed)
        self.canvas.bind("<Configure>", self._resized)

    def _content_changed(self, _=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _resized(self, event):
        self.canvas.itemconfigure(self.item, width=event.width)
        for label in self.wrapped:
            label.configure(wraplength=max(100, event.width-32))

    def label(self, parent, **kwargs):
        label = ttk.Label(parent, wraplength=240, **kwargs)
        label._catapack_dynamic_wrap = True  # width follows the panel, not the UI scale
        self.wrapped.append(label)
        return label

    def install_bindings(self):
        """Local bindings only: plot wheel zoom and tree wheel scroll stay intact."""
        def walk(widget):
            yield widget
            for child in widget.winfo_children():
                yield from walk(child)
        for widget in walk(self.body):
            # Full-width wrapped labels follow the panel width (fixed wrap lengths overflow narrow
            # panels); narrow field captions keep their own scaled wrap length.
            ui = getattr(self.winfo_toplevel(), "_catapack_ui", None)
            base = ui._base.get(str(widget)) if ui is not None else None
            if base is None and isinstance(widget, ttk.Label):
                base = int(float(str(widget.cget("wraplength")) or 0))
            if (isinstance(widget, ttk.Label) and widget not in self.wrapped and base is not None and base >= 200):
                widget._catapack_dynamic_wrap = True
                self.wrapped.append(widget)
                width = self.canvas.winfo_width()
                if width > 1:
                    widget.configure(wraplength=max(100, width-32))
        for widget in (self.canvas, *walk(self.body)):
            if not isinstance(widget, (ttk.Treeview, ttk.Scrollbar)):
                widget.bind("<MouseWheel>", self._wheel, add="+")
                widget.bind("<Button-4>", lambda _: self._scroll(-3), add="+")
                widget.bind("<Button-5>", lambda _: self._scroll(3), add="+")
            if isinstance(widget, (ttk.Entry, ttk.Combobox, ttk.Button, ttk.Checkbutton, ttk.Radiobutton, ttk.Treeview)):
                widget.bind("<FocusIn>", lambda event: self.reveal(event.widget), add="+")

    def _wheel(self, event):
        self.remainder -= event.delta/120.
        steps = int(self.remainder)
        if steps:
            self.remainder -= steps
            self._scroll(steps*3)
        return "break"

    def _scroll(self, steps):
        if self.body.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(steps, "units")
        return "break"

    def reveal(self, widget):
        if not self.canvas.winfo_viewable() or not widget.winfo_viewable():
            return
        top = widget.winfo_rooty()-self.canvas.winfo_rooty()
        bottom = top+widget.winfo_height()
        height = self.canvas.winfo_height()
        offset = min(top-5, 0) if top < 0 else max(bottom-height+5, 0)
        if offset:
            extent = max(self.body.winfo_height(), 1)
            self.canvas.yview_moveto((self.canvas.canvasy(0)+offset)/extent)

    def theme_changed(self, colors):
        self.canvas.configure(background=colors["bg"])


class InspectorWorkspace(ttk.Panedwindow):
    def __init__(self, parent, colors):
        super().__init__(parent, orient="horizontal")
        self.inspector = ScrollableInspector(self, colors)
        self.main = ttk.Frame(self, padding=(10, 0, 0, 0))
        self.add(self.inspector, weight=0)
        self.add(self.main, weight=1)
        self.initialized = False
        self.ui = getattr(parent.winfo_toplevel(), "_catapack_ui", None)
        self.scale = self.ui.factor if self.ui is not None else 1.
        if self.ui is not None:
            self.ui.on_change(self._rescale)
        self.bind("<Configure>", self._initial_split)

    def _initial_split(self, event):
        f = self.scale
        if not self.initialized and event.width >= 500*f:
            self.sashpos(0, int(min(320*f, max(260*f, event.width*.28))))
            self.initialized = True

    def _rescale(self, ui):
        """Keep the side panel proportional when DPI or text size changes."""
        if not self.winfo_exists():
            return
        if self.initialized:
            self.sashpos(0, int(self.sashpos(0)*ui.factor/self.scale))
        self.scale = ui.factor
