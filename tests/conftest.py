"""Use one Tcl interpreter per test session, as in the real desktop app."""
import pytest


@pytest.fixture(scope="session")
def tk_root():
    import tkinter as tk
    try:
        root = tk.Tk()
        root.withdraw()
    except tk.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    yield root
    root.destroy()
