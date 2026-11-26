"""Project-local appearance preferences; no GUI toolkit state in the core API."""
import json
from pathlib import Path
from tkinter import ttk

PALETTES = {
    "Dark": {"bg": "#0d1523", "panel": "#162237", "surface": "#1e2e46", "fg": "#e4edf8",
              "muted": "#9ab0c9", "accent": "#397dc2", "line": "#33465d", "left": "#60c4ef", "right": "#f5b66a", "selected": "#ee7195"},
    "Light": {"bg": "#eef3f9", "panel": "#ffffff", "surface": "#e2eaf4", "fg": "#172b42",
               "muted": "#526b86", "accent": "#245e96", "line": "#c4d1e0", "left": "#0077a8", "right": "#bb6811", "selected": "#bf315b"},
    # Palette: Blue Slate #59747B, Charcoal Blue #3D4051 / #333F4C, Dusty Grape #5D5E76,
    # Shadow Grey #1F1F2D. Text and plot colours are derived tints (contrast >= 4.5:1).
    "Midnight Sky Blues": {"bg": "#1f1f2d", "panel": "#333f4c", "surface": "#3d4051", "fg": "#e8eaf0",
                           "muted": "#a9b0bf", "accent": "#59747b", "line": "#5d5e76", "left": "#8ec3cc",
                           "right": "#e2c08d", "selected": "#ef9aae"},
}
THEMES = tuple(PALETTES)


def read_preferences(path):
    if path is None:
        return {}
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, ValueError):
        return {}


def write_preferences(path, preferences):
    if path is not None:
        Path(path).write_text(json.dumps(preferences, indent=2), encoding="utf-8")


def normalize_theme(name):
    return {"Scuro": "Dark", "Chiaro": "Light"}.get(name, name)


def apply_theme(root, name, ui=None):
    """Configure ttk styles; ``ui`` (UiScale) converts 96-DPI pixel metrics."""
    name = normalize_theme(name)
    colors = PALETTES.get(name, PALETTES["Dark"])
    px = ui.px if ui is not None else (lambda value: value)
    style = ttk.Style(root)
    style.theme_use("clam")
    root.configure(background=colors["bg"])
    style.configure(".", font="CataPackBody" if ui is not None else ("Segoe UI", 10),
                    background=colors["bg"], foreground=colors["fg"])
    for item in ("TFrame", "TLabel", "TCheckbutton", "TLabelframe", "TLabelframe.Label"):
        style.configure(item, background=colors["bg"], foreground=colors["fg"])
    style.configure("Title.TLabel", font="CataPackTitle" if ui is not None else ("Segoe UI", 23, "bold"))
    style.configure("Heading.TLabel", font="CataPackHeading" if ui is not None else ("Segoe UI", 12, "bold"))
    style.configure("Subtitle.TLabel", foreground=colors["muted"])
    style.configure("TLabelframe", bordercolor=colors["line"], relief="solid")
    style.configure("TButton", padding=(px(11), px(7)), background=colors["surface"], foreground=colors["fg"], borderwidth=0)
    style.map("TButton", background=[("active", colors["line"])], foreground=[("disabled", colors["muted"])])
    style.configure("Accent.TButton", background=colors["accent"], foreground="white")
    style.map("Accent.TButton", background=[("active", colors["accent"]), ("disabled", colors["surface"])])
    style.configure("Toolbutton", background=colors["surface"], foreground=colors["fg"], padding=(px(9), px(5)), borderwidth=0)
    style.map("Toolbutton", background=[("selected", colors["accent"]), ("active", colors["line"])],
              foreground=[("selected", "white")])
    for item in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(item, fieldbackground=colors["panel"], background=colors["surface"], arrowsize=px(12),
                        foreground=colors["fg"], insertcolor=colors["fg"], arrowcolor=colors["fg"], bordercolor=colors["line"])
        style.map(item, fieldbackground=[("readonly", colors["panel"])], foreground=[("readonly", colors["fg"])])
    row = ui.fonts["CataPackBody"].metrics("linespace")+px(9) if ui is not None else 27
    style.configure("Treeview", rowheight=row, background=colors["panel"], fieldbackground=colors["panel"],
                    foreground=colors["fg"], bordercolor=colors["line"])
    style.map("Treeview", background=[("selected", colors["accent"])], foreground=[("selected", "white")])
    style.configure("Treeview.Heading", background=colors["surface"], foreground=colors["fg"], font="CataPackTableHeading" if ui is not None else ("Segoe UI", 9, "bold"))
    style.configure("TNotebook", background=colors["bg"], borderwidth=0)
    style.configure("TNotebook.Tab", padding=(px(15), px(10)), background=colors["surface"], foreground=colors["muted"])
    style.map("TNotebook.Tab", background=[("selected", colors["panel"])], foreground=[("selected", colors["fg"])])
    style.map("TCheckbutton", background=[("active", colors["bg"])])
    style.configure("TCheckbutton", indicatorsize=px(12))
    style.configure("Vertical.TScrollbar", arrowsize=px(14))
    style.configure("Horizontal.TScrollbar", arrowsize=px(14))
    style.configure("TProgressbar", background=colors["accent"], troughcolor=colors["surface"], thickness=px(14))
    # Workflow sidebar: steps replace the visible notebook tab strip.
    side = colors["panel"]
    style.configure("Sidebar.TFrame", background=side)
    style.configure("SidebarBrand.TLabel", background=side, foreground=colors["fg"],
                    font="CataPackBrand" if ui is not None else ("Segoe UI", 18, "bold"))
    style.configure("SidebarMuted.TLabel", background=side, foreground=colors["muted"])
    style.configure("SidebarSection.TLabel", background=side, foreground=colors["muted"],
                    font="CataPackSection" if ui is not None else ("Segoe UI", 9, "bold"))
    step = {"anchor": "w", "padding": (px(12), px(9)), "borderwidth": 0, "relief": "flat"}
    style.configure("Step.TButton", background=side, foreground=colors["muted"],
                    font="CataPackStep" if ui is not None else ("Segoe UI", 11), **step)
    style.map("Step.TButton", background=[("active", colors["surface"])], foreground=[("active", colors["fg"])])
    style.configure("StepActive.TButton", background=colors["surface"], foreground=colors["fg"],
                    font="CataPackStepActive" if ui is not None else ("Segoe UI", 11, "bold"), **step)
    style.map("StepActive.TButton", background=[("active", colors["surface"])], foreground=[("active", colors["fg"])])
    style.configure("StepMarker.TFrame", background=side)
    style.configure("StepMarkerActive.TFrame", background=colors["accent"])
    style.configure("PageTitle.TLabel", font="CataPackPageTitle" if ui is not None else ("Segoe UI", 17, "bold"))
    style.configure("Steps.TNotebook", background=colors["bg"], borderwidth=0, tabmargins=0)
    style.layout("Steps.TNotebook.Tab", [])
    style.configure("Catalogs.Treeview", background=side, fieldbackground=side, foreground=colors["fg"],
                    borderwidth=0, rowheight=row)
    style.map("Catalogs.Treeview", background=[("selected", colors["accent"])], foreground=[("selected", "white")])
    root.option_add("*TCombobox*Listbox.background", colors["panel"])
    root.option_add("*TCombobox*Listbox.foreground", colors["fg"])
    root.option_add("*TCombobox*Listbox.selectBackground", colors["accent"])
    return colors
