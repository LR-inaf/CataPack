import tkinter as tk
from tkinter import ttk

import pandas as pd

from catapack import Catalog
from catapack.gui_complete import ExpressionCompleter, suggestions


def catalogs():
    return {"a": Catalog.from_dataframe(pd.DataFrame({"id": ["s"], "F606W": [1.], "eF606W": [.1], "flag": [0]}), id_column="id"),
            "b": Catalog.from_dataframe(pd.DataFrame({"id": ["s"], "m606": [1.], "e606": [.1]}), id_column="id")}


def test_suggestions_follow_the_token_under_the_cursor():
    cats = catalogs()
    # After "a." every column of a; the list narrows as the name is typed (prefix, then substring).
    start, typed, found = suggestions("AVE(a.", cats)
    assert (start, typed) == (6, "") and found == ["id", "F606W", "eF606W", "flag"]
    assert suggestions("AVE(a.f", cats)[2] == ["F606W", "flag", "eF606W"]
    assert suggestions("AVE(a.F606W, b.6", cats)[2] == ["m606", "e606"]
    assert suggestions("x.", cats)[2] == []  # unknown alias
    # Bands after "@", names inside "{…}", functions/aliases/bare names elsewhere.
    assert suggestions("WAVE(@f", cats, ["F606W", "F814W", "V (Vega)"])[2] == ["F606W", "F814W"]
    assert suggestions("WAVE(@", cats, ["V (Vega)"])[2] == ["`V (Vega)`"]
    start, typed, found = suggestions("MEDIAN({F606W, m6", cats)
    assert typed == "m6" and found == ["m606"] and start == len("MEDIAN({F606W, ")
    found = suggestions("WA", cats)[2]
    assert found[0] == "WAVE(" and "WSTERR(" not in found
    assert "a." in suggestions("a", cats)[2] and "AVE(" in suggestions("a", cats)[2]
    assert suggestions("a.flag ", cats)[2] == []


def test_completer_inserts_the_highlighted_entry_with_tab(tk_root):
    root = tk.Toplevel(tk_root)
    try:
        app = type("App", (), {"colors": {"panel": "#ffffff", "fg": "#000000", "surface": "#dddddd"}})()
        variable = tk.StringVar()
        entry = ttk.Entry(root, textvariable=variable); entry.pack()
        completer = ExpressionCompleter(app, entry, catalogs, lambda: ["F606W"])
        root.update()
        def typed(text):
            entry.insert("insert", text); completer.update(); root.update()
        typed("AVE(a.")
        assert completer.listbox.get(0, "end") == ("id", "F606W", "eF606W", "flag")
        typed("f")
        assert completer.listbox.get(0, "end") == ("F606W", "flag", "eF606W")
        completer._move(1)  # arrow down: flag
        assert completer.complete() == "break" and variable.get() == "AVE(a.flag" and completer.popup is None
        # Tab on a function inserts its parenthesis; on an alias it opens that catalog's columns.
        variable.set(""); entry.icursor("end")
        typed("WA"); completer.complete(); assert variable.get() == "WAVE("
        typed("b"); completer.complete(); root.update()
        assert variable.get() == "WAVE(b." and completer.listbox.get(0) == "id"
        completer.close()
        # Nothing to complete: Tab is left to move the focus.
        variable.set("1 + 2 "); entry.icursor("end")
        assert completer.complete() is None
    finally:
        root.destroy()
