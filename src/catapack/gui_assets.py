"""Packaged logo images for the desktop client (window icon and sidebar mark)."""
from __future__ import annotations

from importlib import resources
import sys
import tkinter as tk

SIZES = (16, 24, 32, 48, 64, 128, 256)


def asset_path(name):
    return resources.files("catapack").joinpath("_assets", name)


def _image(root, size):
    with resources.as_file(asset_path(f"catapack-mark-{size}.png")) as path:
        return tk.PhotoImage(master=root, file=str(path))


def mark_image(root, pixels):
    """Return the closest pre-rendered mark (never upscaled bitmaps) for a target size."""
    size = min(SIZES, key=lambda s: (s < pixels*.85, abs(s-pixels)))
    image = _image(root, size)
    if size > pixels*1.25:  # integer subsample keeps edges crisp
        factor = max(1, round(size/pixels))
        image = image.subsample(factor, factor)
    return image


def window_icons(root):
    """Icons for title bar, taskbar and Alt+Tab, largest first as Tk expects."""
    return [_image(root, size) for size in (256, 64, 48, 32, 16)]


def set_app_id():
    """Give the process its own taskbar identity so Windows shows the CataPack icon
    instead of grouping it under the Python interpreter. No effect elsewhere."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("INAF.CataPack.Desktop")
    except (AttributeError, OSError):
        pass
