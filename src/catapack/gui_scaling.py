"""Per-monitor DPI and text-size scaling for the Tk desktop client.

Tk 8.6 computes its scaling once, from the primary monitor. CataPack declares
per-monitor DPI awareness on Windows and, whenever the window reaches a monitor
with a different DPI (or the text size changes), updates in one place:
``tk scaling``, the named fonts used by every widget, pixel quantities such as
label wrap lengths and side-panel widths, ttk style metrics and the device
pixel ratio of Matplotlib canvases. Code builds widgets with unscaled 96-DPI
pixel values; this module converts them.
"""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import font as tkfont
import weakref

BASE_DPI = 96
TEXT_SIZES = {"100%": 1.0, "115%": 1.15, "130%": 1.3, "150%": 1.5}
DEFAULT_TEXT_SIZE = "115%"
# name: (base points, weight); family resolved per platform.
FONTS = {"CataPackBody": (10, "normal"), "CataPackSmall": (9, "normal"),
         "CataPackHeading": (12, "bold"), "CataPackTitle": (22, "bold"),
         "CataPackTableHeading": (9, "bold"), "CataPackStep": (11, "normal"),
         "CataPackStepActive": (11, "bold"), "CataPackSection": (9, "bold"),
         "CataPackBrand": (18, "bold"), "CataPackPageTitle": (17, "bold")}
TK_FONTS = {"TkDefaultFont": "CataPackBody", "TkTextFont": "CataPackBody", "TkMenuFont": "CataPackBody",
            "TkHeadingFont": "CataPackTableHeading", "TkTooltipFont": "CataPackSmall",
            "TkCaptionFont": "CataPackBody", "TkSmallCaptionFont": "CataPackSmall", "TkIconFont": "CataPackBody"}
_owners = weakref.WeakValueDictionary()
_installed_interpreters = set()


def enable_dpi_awareness():
    """Declare per-monitor DPI awareness before the first Tk window (Windows only).

    Returns the mode obtained: "per-monitor-v2", "per-monitor", "system" or None.
    """
    if sys.platform != "win32":
        return None
    import ctypes
    try:
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return "per-monitor-v2"
    except (AttributeError, OSError):
        pass
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return "per-monitor"
    except (AttributeError, OSError):
        pass
    try:
        if ctypes.windll.user32.SetProcessDPIAware():
            return "system"
    except (AttributeError, OSError):
        pass
    return None


def window_dpi(widget):
    """Return the DPI of the monitor showing widget's toplevel window."""
    if sys.platform == "win32":
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = user32.GetAncestor(widget.winfo_toplevel().winfo_id(), 2) or widget.winfo_id()
            dpi = int(user32.GetDpiForWindow(hwnd))
            if dpi > 0:
                return dpi
        except (AttributeError, OSError, tk.TclError):
            pass
    try:
        return max(48, int(round(widget.winfo_fpixels("1i"))))
    except tk.TclError:
        return BASE_DPI


def monitor_work_area(widget):
    """Return (left, top, right, bottom) of the work area of widget's monitor, or None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
        user32 = ctypes.windll.user32
        user32.MonitorFromWindow.restype = ctypes.c_void_p
        hwnd = user32.GetAncestor(widget.winfo_toplevel().winfo_id(), 2) or widget.winfo_id()
        monitor = user32.MonitorFromWindow(ctypes.c_void_p(hwnd), 2)
        info = MONITORINFO(); info.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(ctypes.c_void_p(monitor), ctypes.byref(info)):
            return None
        work = info.rcWork
        return work.left, work.top, work.right, work.bottom
    except (AttributeError, OSError, tk.TclError):
        return None


def screen_area_at(widget, x, y):
    """Return (left, top, right, bottom) of the work area of the monitor containing (x, y).

    Tk's screen width/height describe only the primary monitor; popups placed
    with them are pushed back onto it from secondary monitors. Falls back to
    the virtual root (all monitors) where the per-monitor query is unavailable.
    """
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class MONITORINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
            user32 = ctypes.windll.user32
            user32.MonitorFromPoint.restype = ctypes.c_void_p
            user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
            monitor = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)
            info = MONITORINFO(); info.cbSize = ctypes.sizeof(MONITORINFO)
            if monitor and user32.GetMonitorInfoW(ctypes.c_void_p(monitor), ctypes.byref(info)):
                work = info.rcWork
                return work.left, work.top, work.right, work.bottom
        except (AttributeError, OSError):
            pass
    try:
        left, top = widget.winfo_vrootx(), widget.winfo_vrooty()
        width, height = widget.winfo_vrootwidth(), widget.winfo_vrootheight()
        return -left, -top, -left+width, -top+height
    except tk.TclError:
        return 0, 0, widget.winfo_screenwidth(), widget.winfo_screenheight()


def place_popup(widget, popup, x, y, *, dx=14, dy=18):
    """Place popup near (x, y) entirely inside the monitor that contains the pointer."""
    left, top, right, bottom = screen_area_at(widget, x, y)
    width, height = popup.winfo_reqwidth(), popup.winfo_reqheight()
    px = x+dx
    if px+width > right-8:
        px = max(left+8, right-width-8)
    py = y+dy
    if py+height > bottom-8:
        py = y-height-10
    # The pointer may lie outside the work area (e.g. over the taskbar).
    py = max(top+8, min(py, bottom-height-8))
    px = max(left+8, min(px, right-width-8))
    return int(px), int(py)


def _family(root):
    if sys.platform == "win32":
        return "Segoe UI"
    return tkfont.nametofont("TkDefaultFont", root=root).actual("family")


class UiScale:
    """Single source of DPI/text-size scaling for one application window."""

    def __init__(self, root, *, text_size=DEFAULT_TEXT_SIZE):
        self.root = root
        self.text_size = text_size if text_size in TEXT_SIZES else DEFAULT_TEXT_SIZE
        self.dpi = window_dpi(root)
        self.listeners = []
        self._pending = False
        self._base = {}
        self._widths = []
        family = _family(root)
        self.fonts = {}
        for name, (size, weight) in FONTS.items():
            try:
                self.fonts[name] = tkfont.Font(root=root, name=name, family=family, size=size, weight=weight, exists=True)
                self.fonts[name].configure(family=family, size=size, weight=weight)
            except tk.TclError:
                self.fonts[name] = tkfont.Font(root=root, name=name, family=family, size=size, weight=weight)
            self.fonts[name].delete_font = False  # shared by every window of this interpreter
        _owners[str(root)] = self
        root._catapack_ui = self
        self._install_class_bindings()
        self._apply_fonts()
        root.tk.call("tk", "scaling", self.dpi/72)
        root.bind("<Configure>", self._maybe_moved, add="+")

    # -- public helpers -------------------------------------------------
    @property
    def text_factor(self):
        return TEXT_SIZES[self.text_size]

    @property
    def factor(self):
        """Pixel factor relative to a 96-DPI layout at 100% text size."""
        return self.dpi/BASE_DPI*self.text_factor

    def px(self, value):
        return int(round(value*self.factor))

    def pt(self, points):
        """Point size for Matplotlib text (DPI is handled by the canvas pixel ratio)."""
        return points*self.text_factor

    def scaled_width(self, widget, base):
        """Keep a fixed-width widget (e.g. a side panel canvas) proportional to the scale."""
        self._widths.append((weakref.ref(widget), base))
        widget.configure(width=self.px(base))

    def on_change(self, callback):
        self.listeners.append(callback)

    def set_text_size(self, label):
        if label not in TEXT_SIZES or label == self.text_size:
            return False
        self.text_size = label
        self.refresh()
        return True

    def refresh(self, dpi=None):
        """Re-apply every scaled quantity, optionally for a new monitor DPI."""
        if dpi is not None:
            self.dpi = int(dpi)
        self.root.tk.call("tk", "scaling", self.dpi/72)
        self._apply_fonts()
        self._walk(self.root)
        for ref, base in list(self._widths):
            widget = ref()
            if widget is not None:
                try:
                    widget.configure(width=self.px(base))
                except tk.TclError:
                    pass
        for callback in list(self.listeners):
            try:
                callback(self)
            except tk.TclError:
                pass

    # -- internals ------------------------------------------------------
    def _apply_fonts(self):
        for name, (size, _) in FONTS.items():
            self.fonts[name].configure(size=int(round(size*self.text_factor)))
        for tk_name, ours in TK_FONTS.items():
            try:
                tkfont.nametofont(tk_name, root=self.root).configure(**self.fonts[ours].actual())
            except tk.TclError:
                pass

    def _maybe_moved(self, event):
        if event.widget is not self.root or self._pending:
            return
        if window_dpi(self.root) != self.dpi:
            # Defer: Windows delivers several Configure events during a move.
            self._pending = True
            self.root.after_idle(self._monitor_changed)

    def _monitor_changed(self):
        self._pending = False
        try:
            dpi = window_dpi(self.root)
            if dpi == self.dpi:
                return
            ratio = dpi/self.dpi
            width, height = self.root.winfo_width(), self.root.winfo_height()
            self.refresh(dpi)
            self._resize_for_monitor(int(width*ratio), int(height*ratio))
        except tk.TclError:
            pass

    def _resize_for_monitor(self, width, height):
        """Keep the same apparent size on the new monitor, within its work area."""
        if self.root.wm_state() != "normal":
            return
        x, y = self.root.winfo_x(), self.root.winfo_y()
        area = monitor_work_area(self.root)
        if area is not None:
            left, top, right, bottom = area
            # Leave room for the window frame and title bar.
            width = min(width, right-left-self.px(16))
            height = min(height, bottom-top-self.px(48))
            x = min(max(x, left), right-width-self.px(8))
            y = min(max(y, top), bottom-height-self.px(40))
        min_w, min_h = self.root.minsize()
        if width < min_w or height < min_h:  # a smaller monitor must still fit the window
            self.root.minsize(min(min_w, width), min(min_h, height))
        self.root.geometry(f"{max(width, 200)}x{max(height, 200)}+{x}+{y}")

    def adopt(self, widget):
        """Scale the wrap length of a label created with an unscaled value."""
        key = str(widget)
        if getattr(widget, "_catapack_dynamic_wrap", False):
            return
        try:
            if key not in self._base:
                base = int(float(str(widget.cget("wraplength")) or 0))
                if base <= 0:
                    return
                self._base[key] = base
            widget.configure(wraplength=self.px(self._base[key]))
        except (tk.TclError, ValueError):
            pass

    def _walk(self, widget):
        if widget.winfo_class() in ("TLabel", "Label"):
            self.adopt(widget)
        for child in widget.winfo_children():
            self._walk(child)

    def _install_class_bindings(self):
        key = id(self.root.tk)
        if key in _installed_interpreters:
            return
        _installed_interpreters.add(key)
        def mapped(event):
            owner = _owner_for(event.widget)
            if owner is not None:
                owner.adopt(event.widget)
        for cls in ("TLabel", "Label"):
            self.root.bind_class(cls, "<Map>", mapped, add="+")


def wrap_to_container(label, margin=24):
    """Make a full-width label wrap at its container's current width."""
    label._catapack_dynamic_wrap = True
    master = label.master
    def resize(event):
        try:
            label.configure(wraplength=max(200, event.width-margin))
        except tk.TclError:
            pass
    master.bind("<Configure>", resize, add="+")
    return label


def _owner_for(widget):
    path = str(widget)
    best = None
    for root_path, owner in list(_owners.items()):
        if root_path == "." or path == root_path or path.startswith(root_path+"."):
            if best is None or len(root_path) > len(best[0]):
                best = (root_path, owner)
    return best[1] if best else None
