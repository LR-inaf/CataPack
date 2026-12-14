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
from typing import NamedTuple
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
DRAG_POLL_MS = 120  # while a mouse button is held, check again after this many milliseconds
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


def pointer_held():
    """True while a mouse button is held (Windows), for example while a window is dragged."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        state = ctypes.windll.user32.GetAsyncKeyState
        return any(state(button) & 0x8000 for button in (0x01, 0x02))
    except (AttributeError, OSError):
        return False


def monitors(widget):
    """Return [((left, top, right, bottom), dpi)]: the work area and DPI of every monitor.

    Elsewhere than Windows, a single entry covers the virtual root and the DPI is None.
    """
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class MONITORINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
            found = []
            def collect(monitor, _dc, _rect, _data):
                info = MONITORINFO(); info.cbSize = ctypes.sizeof(MONITORINFO)
                if ctypes.windll.user32.GetMonitorInfoW(ctypes.c_void_p(monitor), ctypes.byref(info)):
                    dpi_x, dpi_y = ctypes.c_uint(), ctypes.c_uint()
                    try:
                        ok = ctypes.windll.shcore.GetDpiForMonitor(ctypes.c_void_p(monitor), 0, ctypes.byref(dpi_x),
                                                                    ctypes.byref(dpi_y)) == 0
                    except (AttributeError, OSError):
                        ok = False
                    work = info.rcWork
                    found.append(((work.left, work.top, work.right, work.bottom), int(dpi_x.value) if ok else None))
                return 1
            callback = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                                          ctypes.POINTER(wintypes.RECT), ctypes.c_void_p)(collect)
            if ctypes.windll.user32.EnumDisplayMonitors(None, None, callback, 0) and found:
                return found
        except (AttributeError, OSError):
            pass
    try:
        left, top = widget.winfo_vrootx(), widget.winfo_vrooty()
        width, height = widget.winfo_vrootwidth(), widget.winfo_vrootheight()
        return [((-left, -top, -left+width, -top+height), None)]
    except tk.TclError:
        return [((0, 0, widget.winfo_screenwidth(), widget.winfo_screenheight()), None)]


def frame_rect(widget):
    """(x, y, width, height) of widget's window including its frame (Windows), else None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetAncestor(widget.winfo_toplevel().winfo_id(), 2) or widget.winfo_id()
        rect = wintypes.RECT()
        if not user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect)):
            return None
        return rect.left, rect.top, rect.right-rect.left, rect.bottom-rect.top
    except (AttributeError, OSError, tk.TclError):
        return None


def set_frame_rect(widget, x, y, width, height):
    """Move and size widget's window including its frame (Windows); False elsewhere."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetAncestor(widget.winfo_toplevel().winfo_id(), 2) or widget.winfo_id()
        flags = 0x0004 | 0x0010  # SWP_NOZORDER | SWP_NOACTIVATE
        return bool(user32.SetWindowPos(ctypes.c_void_p(hwnd), None, int(x), int(y), int(width), int(height), flags))
    except (AttributeError, OSError, tk.TclError):
        return False


class Placement(NamedTuple):
    """Where a window opens: position, size, the monitor's work area and DPI.

    With ``frame`` the rectangle includes the window frame (Windows); otherwise it is
    Tk's geometry: frame position and client size.
    """
    x: int
    y: int
    width: int
    height: int
    area: tuple
    dpi: int | None
    maximized: bool
    frame: bool = False


def saved_placement(widget, saved):
    """Return the Placement for a saved window position, or None to use the default.

    The window returns to the monitor that showed most of it, resized if that monitor's
    DPI has changed and kept inside its work area. A position on a monitor that is no
    longer connected is ignored, so the window opens on the primary monitor.
    """
    try:
        x, y, width, height = (int(saved[key]) for key in ("x", "y", "width", "height"))
        saved_dpi = int(saved.get("dpi") or 0)
        frame = bool(saved.get("frame"))
    except (TypeError, KeyError, ValueError, AttributeError):
        return None
    if width < 200 or height < 150:
        return None
    best = None
    for area, dpi in monitors(widget):
        left, top, right, bottom = area
        overlap = max(0, min(right, x+width)-max(left, x))*max(0, min(bottom, y+height)-max(top, y))
        if overlap and (best is None or overlap > best[0]):
            best = (overlap, area, dpi)
    if best is None:
        return None
    _, area, dpi = best
    left, top, right, bottom = area
    if dpi and saved_dpi and dpi != saved_dpi:
        width, height = int(width*dpi/saved_dpi), int(height*dpi/saved_dpi)
    scale = (dpi or BASE_DPI)/BASE_DPI
    if frame:
        # Windows counts invisible resize borders in the frame: allow them past the work area.
        slack = int(8*scale)
        width = min(width, right-left+2*slack)
        height = min(height, bottom-top+slack)
        x = min(max(x, left-slack), right+slack-width)
        y = min(max(y, top), bottom+slack-height)
    else:
        # Leave room for the window frame and title bar, as after a monitor change.
        width = min(width, right-left-int(16*scale))
        height = min(height, bottom-top-int(48*scale))
        x = min(max(x, left), right-width-int(8*scale))
        y = min(max(y, top), bottom-height-int(40*scale))
    return Placement(x, y, width, height, area, dpi, bool(saved.get("maximized")), frame)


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

    def __init__(self, root, *, text_size=DEFAULT_TEXT_SIZE, dpi=None):
        """``dpi`` is the DPI of the monitor the window will open on, when already known."""
        self.root = root
        self.text_size = text_size if text_size in TEXT_SIZES else DEFAULT_TEXT_SIZE
        self.dpi = int(dpi) if dpi else window_dpi(root)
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
        # Rescaling resizes and moves the window: while it is still being dragged that
        # fights the drag, so wait until it is dropped.
        if pointer_held():
            try:
                self.root.after(DRAG_POLL_MS, self._monitor_changed)
                return
            except tk.TclError:
                pass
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
