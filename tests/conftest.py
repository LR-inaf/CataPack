"""Use one Tcl interpreter per test session, as in the real desktop app."""
import sys

import pytest


@pytest.fixture(scope="session")
def tk_root():
    import tkinter as tk
    try:
        root = tk.Tk()
        root.withdraw()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    original = tk.Toplevel.withdraw
    if sys.platform == "darwin":
        # macOS (Aqua): update() blocked in the first test whose CataPack window had been hidden,
        # once that window had to draw. The application never hides its own windows, so tests keep
        # them mapped there; borderless windows (tooltips, suggestion lists) behave as usual.
        def withdraw(self):
            if self.wm_overrideredirect():
                return original(self)
        tk.Toplevel.withdraw = withdraw
    yield root
    tk.Toplevel.withdraw = original
    root.destroy()
