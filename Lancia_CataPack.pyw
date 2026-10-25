"""Windows double-click launcher using the project's virtual environment."""
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parent
python = root / ".venv" / "Scripts" / "pythonw.exe"
if not python.exists():
    import tkinter as tk
    from tkinter import messagebox
    window = tk.Tk(); window.withdraw()
    messagebox.showerror("CataPack", "Create the .venv environment and install CataPack first; see README.md.")
    window.destroy()
else:
    subprocess.Popen([str(python), "-m", "catapack", "gui"], cwd=root)
