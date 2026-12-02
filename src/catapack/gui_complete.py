"""Autocompletion for expression fields: catalog columns after "alias.", bands after "@",
column names inside "{…}", and functions, aliases and column names elsewhere."""
from __future__ import annotations

import re
import tkinter as tk

from .expressions import FUNCTIONS

SPECIALS = ("ID", "NS", "N_PRESENT")
LIMIT = 60
TOKEN = re.compile(r"(@`?[^\s,()`^*/+\-<>=!&|]*|\{[^{}]*|[A-Za-z_][A-Za-z0-9_.]*)$")


def _rank(candidates, typed):
    """Prefix matches first, then other matches containing the typed text (case-insensitive)."""
    typed = typed.casefold()
    unique = list(dict.fromkeys(candidates))
    first = [c for c in unique if c.casefold().startswith(typed)]
    other = [c for c in unique if typed in c.casefold() and c not in first] if typed else []
    return (first+other)[:LIMIT]


def suggestions(before, catalogs, bands=()):
    """(start, typed, candidates) for the text left of the cursor.

    start is where the replaced text begins; each candidate replaces before[start:].
    Function candidates end with "(" and alias candidates with ".".
    """
    found = TOKEN.search(before)
    if not found or not found.group(1):
        return len(before), "", []
    token, start = found.group(1), found.start(1)
    if token.startswith("@"):
        typed = token[1:].lstrip("`")
        labels = [b if re.fullmatch(r"[A-Za-z0-9.]+(?:_[A-Za-z0-9.]+)*", b) else f"`{b}`" for b in bands]
        return start+1, token[1:], _rank(labels, typed)
    if token.startswith("{"):
        typed = token.rsplit(",", 1)[-1].lstrip("{").strip()
        offset = len(token)-len(typed)
        names = [c for cat in catalogs.values() for c in cat.table.columns if not c.startswith("_catapack")]
        return start+offset, typed, _rank(names, typed)
    if "." in token:
        alias, typed = token.split(".", 1)
        if alias in catalogs:
            columns = [c for c in catalogs[alias].table.columns if not c.startswith("_catapack")]
            return start+len(alias)+1, typed, _rank(columns, typed)
        return len(before), "", []
    names = [c for cat in catalogs.values() for c in cat.table.columns if not c.startswith("_catapack")]
    candidates = [f + "(" for f in sorted(FUNCTIONS)] + [f"{a}." for a in catalogs] + list(SPECIALS) + names
    ranked = _rank(candidates, token)
    if len(ranked) == 1 and ranked[0] == token:
        return start, token, []
    return start, token, ranked


class ExpressionCompleter:
    """Drop-down suggestions under an Entry, narrowed as you type.

    The first suggestion is highlighted: Tab (or Enter, or a click) inserts the highlighted one,
    the arrows choose another, Esc closes the list.
    """

    def __init__(self, app, entry, catalogs, bands=lambda: ()):
        self.app, self.entry, self.catalogs, self.bands = app, entry, catalogs, bands
        self.popup = self.listbox = None
        self.start = 0
        entry.bind("<KeyRelease>", self._typed, add="+")
        entry.bind("<Tab>", self.complete)
        entry.bind("<Down>", lambda e: self._move(1))
        entry.bind("<Up>", lambda e: self._move(-1))
        entry.bind("<Return>", self._accept_key, add="+")
        entry.bind("<Escape>", lambda e: self.close() or "break")
        entry.bind("<FocusOut>", lambda e: entry.after(150, self._focus_lost), add="+")

    # -- model -------------------------------------------------------------
    def candidates(self):
        before = self.entry.get()[:self.entry.index("insert")]
        self.start, typed, found = suggestions(before, self.catalogs(), self.bands())
        return typed, found

    def insert(self, text):
        """Replace the typed part of the token with text."""
        cursor = self.entry.index("insert")
        self.entry.delete(self.start, cursor)
        self.entry.insert(self.start, text)
        self.entry.icursor(self.start+len(text))

    # -- events ------------------------------------------------------------
    def _typed(self, event):
        if event.keysym in ("Tab", "Up", "Down", "Return", "Escape", "Shift_L", "Shift_R", "Control_L", "Control_R"):
            return
        self.update()

    def update(self):
        typed, found = self.candidates()
        if not found:
            self.close(); return
        self._show(found)

    def complete(self, _event=None):
        """Tab: insert the highlighted suggestion (the first one unless the arrows chose another)."""
        typed, found = self.candidates()
        if not found:
            self.close()
            return None  # nothing to complete: Tab keeps moving the focus
        chosen = self._selected()
        if chosen not in found:
            chosen = found[0]
        self.insert(chosen)
        self.close()
        if not chosen.endswith(("(", ".")):
            return "break"
        self.update()  # after "a." show that catalog's columns
        return "break"

    def _accept_key(self, _event=None):
        if self.popup is None:
            return None
        chosen = self._selected()
        if chosen is None:
            self.close(); return None
        self.insert(chosen)
        self.close()
        if chosen.endswith("."):
            self.update()
        return "break"

    def _move(self, step):
        if self.popup is None:
            self.update()
            return "break" if self.popup is not None else None
        size = self.listbox.size()
        current = self.listbox.curselection()
        index = (current[0]+step) % size if current else (0 if step > 0 else size-1)
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(index); self.listbox.see(index)
        return "break"

    def _selected(self):
        if self.popup is None:
            return None
        current = self.listbox.curselection()
        return self.listbox.get(current[0]) if current else None

    def _clicked(self, _event=None):
        chosen = self._selected()
        if chosen is not None:
            self.insert(chosen)
        self.close()
        self.entry.focus_set()
        if chosen and chosen.endswith("."):
            self.update()

    def _focus_lost(self):
        try:
            focus = self.entry.focus_get()
        except (KeyError, tk.TclError):
            focus = None
        if focus is not self.listbox:
            self.close()

    # -- view --------------------------------------------------------------
    def _show(self, items):
        if self.popup is None:
            colors = self.app.colors
            self.popup = tk.Toplevel(self.entry)
            self.popup.wm_overrideredirect(True)
            self.popup.attributes("-topmost", True)
            self.listbox = tk.Listbox(self.popup, height=8, exportselection=False, activestyle="none",
                                      background=colors["panel"], foreground=colors["fg"],
                                      selectbackground=colors.get("accent", colors["surface"]),
                                      highlightthickness=1, borderwidth=0, relief="flat")
            self.listbox.pack(fill="both", expand=True)
            self.listbox.bind("<ButtonRelease-1>", self._clicked)
        previous = self._selected()
        self.listbox.delete(0, "end")
        for item in items:
            self.listbox.insert("end", item)
        self.listbox.selection_set(items.index(previous) if previous in items else 0)
        self.listbox.configure(height=min(8, len(items)), width=max(12, min(40, max(len(i) for i in items)+2)))
        try:
            x = self.entry.bbox(self.start)[0]
        except (tk.TclError, TypeError):
            x = 0
        self.popup.geometry(f"+{self.entry.winfo_rootx()+x}+{self.entry.winfo_rooty()+self.entry.winfo_height()}")
        self.popup.deiconify()

    def close(self):
        if self.popup is not None:
            self.popup.destroy()
            self.popup = self.listbox = None
