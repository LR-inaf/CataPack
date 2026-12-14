"""Paged tables: every row of a result, shown one page at a time, sortable and searchable.

TableModel holds the logic (no Tk) so it can be tested directly. Pager attaches it
to a ttk.Treeview with a small bar: Find (column + value), an optional row filter,
and page navigation. Clicking a column heading sorts the whole table, not the page.
Sorting changes only the display: catalogs, results and exports are untouched.
"""
from __future__ import annotations

from tkinter import ttk

import numpy as np
import pandas as pd

from .gui_help import hint

PAGE_SIZE = 200


def _sort_key(values):
    """Numeric strings (IDs read as text) sort as numbers; anything else as given."""
    if values.dtype == object or pd.api.types.is_string_dtype(values):
        present = values.dropna()
        numbers = pd.to_numeric(present.astype(str).str.strip(), errors="coerce")
        if len(present) and numbers.notna().all():
            return pd.to_numeric(values.astype("string").str.strip(), errors="coerce")
    return values


class TableModel:
    """Positions of the rows to show, after an optional filter and sort, split in pages."""

    def __init__(self, page_size=PAGE_SIZE):
        self.page_size = page_size
        self.data = pd.DataFrame()
        self.filters = {}
        self.filter = None
        self.sort_column, self.descending = None, False
        self.order = np.empty(0, dtype=np.int64)
        self.page = 0

    def load(self, data, filters=None):
        """Show new data from page 1; filters maps a name to a boolean mask (None means every row)."""
        self.data = data.reset_index(drop=True)
        self.filters = dict(filters or {})
        if self.filter not in self.filters:
            self.filter = next(iter(self.filters), None)
        if self.sort_column not in self.data.columns:
            self.sort_column, self.descending = None, False
        self._reorder()
        self.page = 0

    def _reorder(self):
        mask = self.filters.get(self.filter)
        positions = (np.arange(len(self.data), dtype=np.int64) if mask is None
                     else np.flatnonzero(np.asarray(mask, dtype=bool)).astype(np.int64))
        if self.sort_column is not None and len(positions):
            values = _sort_key(self.data[self.sort_column].iloc[positions]).set_axis(positions)
            try:
                ordered = values.sort_values(ascending=not self.descending, kind="stable", na_position="last")
            except TypeError:  # mixed types: compare their text
                ordered = values.astype(str).sort_values(ascending=not self.descending, kind="stable")
            positions = ordered.index.to_numpy(dtype=np.int64)
        self.order = positions

    def sort_by(self, column):
        """First click ascending, next click on the same column descending."""
        if column == self.sort_column:
            self.descending = not self.descending
        else:
            self.sort_column, self.descending = column, False
        self._reorder()

    def set_filter(self, name):
        self.filter = name
        self._reorder()
        self.page = 0

    @property
    def rows(self):
        return len(self.order)

    @property
    def pages(self):
        return max(1, -(-self.rows // self.page_size))

    def go(self, page):
        self.page = min(max(int(page), 0), self.pages-1)

    def page_positions(self):
        start = self.page*self.page_size
        return self.order[start:start+self.page_size]

    def describe(self):
        if not self.rows:
            return "No rows"
        start = self.page*self.page_size
        return f"{start+1:,}–{min(start+self.page_size, self.rows):,} of {self.rows:,}"

    def reveal(self, position):
        """Go to the page holding data row position; return its index on that page, or None if filtered out."""
        found = np.flatnonzero(self.order == position)
        if not len(found):
            return None
        self.page = int(found[0])//self.page_size
        return int(found[0]) % self.page_size

    def find(self, column, text, after=None):
        """Data position of the next row (in display order, after `after`) whose column equals text.

        An exact match of the shown text wins, numbers compare by value; failing
        that, the first row containing the text (case ignored). None if absent."""
        text = str(text).strip()
        if not text or column not in self.data.columns or not self.rows:
            return None
        values = self.data[column].iloc[self.order]
        shown = values.astype("string").str.strip()
        hits = (shown == text).fillna(False).to_numpy(dtype=bool)
        number = pd.to_numeric(pd.Series([text]), errors="coerce").iloc[0]
        if pd.notna(number) and pd.api.types.is_numeric_dtype(values):
            hits |= np.isclose(values.to_numpy(dtype=float, na_value=np.nan), float(number), rtol=1e-12, atol=0)
        if not hits.any():
            hits = shown.str.contains(text, case=False, regex=False).fillna(False).to_numpy(dtype=bool)
        found = np.flatnonzero(hits)
        if not len(found):
            return None
        if after is not None:
            current = np.flatnonzero(self.order == after)
            if len(current):
                later = found[found > current[0]]
                found = later if len(later) else found  # wrap around to the first hit
        return int(self.order[found[0]])


def search_column(columns, id_column=None):
    """The column Find starts on: the catalog ID, else the first *id column, else the first."""
    columns = [str(c) for c in columns]
    if id_column is not None and str(id_column) in columns:
        return str(id_column)
    for column in columns:
        if column.lower() == "id" or column.lower().endswith("_id") or column.lower().startswith("id_"):
            return column
    return columns[0] if columns else ""


class _Text:
    """get/set on a widget's own text. Tk variables are avoided here: one collected
    from a worker thread raises in Tcl, and every table would add several."""

    def __init__(self, widget):
        self.widget = widget

    def get(self):
        if isinstance(self.widget, ttk.Label):
            return str(self.widget.cget("text"))
        return self.widget.get()

    def set(self, value):
        if isinstance(self.widget, ttk.Label):
            self.widget.configure(text=value)
        elif isinstance(self.widget, ttk.Combobox):
            self.widget.set(value)
        else:
            self.widget.delete(0, "end"); self.widget.insert(0, value)


class Pager:
    """Paging, sorting and Find for one Treeview; rendering uses the app's _fill function."""

    def __init__(self, table, box, fill, app=None):
        self.table, self.fill, self.app = table, fill, app
        self.model = TableModel()
        self.unit, self.id_column, self.on_render = None, None, None
        self.positions = {}
        bar = ttk.Frame(box)
        bar.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(3, 0))
        self.bar = bar
        # Navigation is packed first so it keeps its room when the panel is narrow; Find gives way.
        navigation = ttk.Frame(bar)
        navigation.pack(side="right")
        bar = ttk.Frame(bar)
        bar.pack(side="left", fill="x", expand=True)
        ttk.Label(bar, text="Find in").pack(side="left")
        self.column_box = ttk.Combobox(bar, state="readonly", width=11)
        self.column = _Text(self.column_box)
        self.column_box.pack(side="left", padx=(6, 4))
        hint(self.column_box, "The column Find searches: the catalog ID by default. Any column of the table can be chosen.", app)
        self.entry = ttk.Entry(bar, width=13)
        self.query = _Text(self.entry)
        self.entry.pack(side="left")
        self.entry.bind("<Return>", lambda _: self.find())
        self.find_button = ttk.Button(bar, text="Find", command=self.find, style="Toolbutton")
        self.find_button.pack(side="left", padx=(4, 8))
        hint(self.entry, "Type a value of the chosen column (an ID, for example) and press Enter: the table jumps to "
                         "that row and selects it. Press Enter again for the next row with the same value. "
                         "An exact match is preferred; otherwise rows containing the text are found.", app)
        self.message = _Text(ttk.Label(bar, text="", style="Subtitle.TLabel"))
        self.message.widget.pack(side="left")
        bar = navigation
        self.last = ttk.Button(bar, text="⏭", width=3, style="Toolbutton", command=lambda: self.go(self.model.pages-1))
        self.next = ttk.Button(bar, text="▶", width=3, style="Toolbutton", command=lambda: self.go(self.model.page+1))
        self.page_label = ttk.Label(bar, text="No rows")
        self.status = _Text(self.page_label)
        self.previous = ttk.Button(bar, text="◀", width=3, style="Toolbutton", command=lambda: self.go(self.model.page-1))
        self.first = ttk.Button(bar, text="⏮", width=3, style="Toolbutton", command=lambda: self.go(0))
        for widget in (self.last, self.next, self.page_label, self.previous, self.first):
            widget.pack(side="right", padx=(2, 2) if widget is not self.page_label else (6, 6))
        hint(self.page_label, "Rows shown on this page, and the total after the filter. Every row is kept in memory; "
                              "the table shows one page at a time so it stays fast with large catalogs.", app)
        self.filter_box = ttk.Combobox(bar, state="readonly", width=13)
        self.filter = _Text(self.filter_box)
        self.filter_box.bind("<<ComboboxSelected>>", lambda _: self.set_filter(self.filter.get()))
        hint(self.filter_box, "Show only some rows of the result. Find and page navigation follow this choice.", app)

    def load(self, data, *, unit=None, filters=None, id_column=None):
        self.unit, self.id_column = unit, id_column
        self.model.load(data, filters)
        columns = [str(c) for c in self.model.data.columns]
        self.column_box.configure(values=columns)
        if self.column.get() not in columns:
            self.column.set(search_column(columns, id_column))
        if self.model.filters:
            self.filter_box.configure(values=list(self.model.filters))
            self.filter.set(self.model.filter)
            self.filter_box.pack(side="right", padx=(0, 8), after=self.first)
        else:
            self.filter_box.pack_forget()
        self.message.set("")
        return self.render(size=True)

    def clear(self):
        return self.load(pd.DataFrame())

    def render(self, *, size=False):
        positions = self.model.page_positions()
        items = self.fill(self.table, self.model.data.iloc[positions], unit=self.unit, size=size)
        self.positions = dict(zip(items, positions.tolist()))
        for column in self.model.data.columns:
            mark = ("  ▼" if self.model.descending else "  ▲") if column == self.model.sort_column else ""
            self.table.heading(str(column), text=f"{column}{mark}", command=lambda c=column: self.sort_by(c))
        self.status.set(self.model.describe())
        at_start, at_end = self.model.page == 0, self.model.page >= self.model.pages-1
        for button, disabled in ((self.first, at_start), (self.previous, at_start), (self.next, at_end), (self.last, at_end)):
            button.state(["disabled"] if disabled else ["!disabled"])
        if self.on_render is not None:
            self.on_render(self, items)
        return items

    def position(self, item):
        """Data row position of a Treeview item on the current page."""
        return self.positions.get(item)

    def selected_position(self):
        selected = self.table.selection()
        return self.position(selected[0]) if selected else None

    def go(self, page):
        self.model.go(page)
        self.render()

    def sort_by(self, column):
        selected = self.selected_position()
        self.model.sort_by(column)
        self.model.page = 0
        if selected is not None:
            self.select(selected)
        else:
            self.render()

    def set_filter(self, name):
        self.filter.set(name)
        selected = self.selected_position()
        self.model.set_filter(name)
        if selected is None or not self.select(selected):
            self.render()

    def select(self, position):
        """Show the page holding data row position and select it; False if it is filtered out."""
        index = self.model.reveal(position)
        items = self.render()
        if index is None or index >= len(items):
            return False
        item = items[index]
        self.table.selection_set(item)
        self.table.focus(item); self.table.see(item)
        return True

    def find(self):
        column, text = self.column.get(), self.query.get()
        position = self.model.find(column, text, after=self.selected_position())
        if position is None:
            self.message.set(f"Not found in {column}." if text.strip() else "")
            return None
        self.message.set("")
        self.select(position)
        return position
