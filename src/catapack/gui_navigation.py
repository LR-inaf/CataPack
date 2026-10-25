"""Direct mouse navigation for embedded plots, with no toolbar mode state."""
import numpy as np
from matplotlib.widgets import RectangleSelector


class MouseNavigation:
    def __init__(self, canvas, axes, *, click=None, enabled=lambda: True):
        self.canvas, self.axes = canvas, list(axes)
        self.click, self.enabled = click, enabled
        self.selectors, self.home_limits = [], {}
        self.pressed = self.panning = None
        self.connections = [canvas.mpl_connect(name, callback) for name, callback in (
            ("button_press_event", self.press), ("button_release_event", self.release),
            ("motion_notify_event", self.motion), ("scroll_event", self.scroll),
            ("key_press_event", self.key))]
        self.rebuild()

    def rebuild(self):
        for selector in self.selectors:
            selector.disconnect_events()
            for artist in selector.artists:
                try: artist.remove()
                except (ValueError, NotImplementedError): pass
        limits = {ax: (ax.get_xlim(), ax.get_ylim()) for ax in self.axes}
        self.selectors = [RectangleSelector(ax, self.box, button=[1], minspanx=4, minspany=4,
                          spancoords="pixels", useblit=False, interactive=False,
                          props={"facecolor": "#72b7f2", "edgecolor": "#72b7f2", "alpha": .2}) for ax in self.axes]
        # Selector helper patches are navigation UI, never scientific data.
        # Creating them must not expand small residual ranges to their unit box.
        for ax, (xlim, ylim) in limits.items():
            ax.set_xlim(xlim); ax.set_ylim(ylim)
        self.pressed = self.panning = None
        self.set_home()

    def set_home(self):
        self.home_limits = {ax: (ax.get_xlim(), ax.get_ylim()) for ax in self.axes}

    def home(self, ax=None):
        for target, (xlim, ylim) in self.home_limits.items():
            if ax is None or ax is target:
                target.set_xlim(xlim); target.set_ylim(ylim)
        self.canvas.draw_idle()

    def press(self, event):
        if not self.enabled() or event.inaxes not in self.axes:
            return
        if event.dblclick and event.button == 1:
            self.home(event.inaxes)
            self.pressed = None
            return
        self.pressed = (event.inaxes, event.x, event.y, event.button)
        if event.button == 3:
            ax = event.inaxes
            inverse = ax.transData.frozen().inverted()
            self.panning = (ax, inverse, inverse.transform((event.x, event.y)), ax.get_xlim(), ax.get_ylim())

    def motion(self, event):
        if self.panning is None or not self.enabled() or event.x is None or event.y is None:
            return
        ax, inverse, start, xlim, ylim = self.panning
        delta = inverse.transform((event.x, event.y))-start
        ax.set_xlim(np.array(xlim)-delta[0]); ax.set_ylim(np.array(ylim)-delta[1])
        self.canvas.draw_idle()

    def release(self, event):
        pressed = self.pressed
        self.pressed = self.panning = None
        if not self.enabled() or pressed is None:
            return
        ax, x, y, button = pressed
        if (button == 1 and event.button == 1 and event.inaxes is ax and
                np.hypot(event.x-x, event.y-y) <= 4 and self.click is not None):
            self.click(event)

    def box(self, press, release):
        ax = press.inaxes
        if not self.enabled() or ax not in self.axes or press.dblclick:
            return
        points = np.array([[press.xdata, press.ydata], [release.xdata, release.ydata]], dtype=float)
        if not np.isfinite(points).all() or (np.ptp(points, axis=0) <= 0).any():
            return
        x, y = np.sort(points[:, 0]), np.sort(points[:, 1])
        ax.set_xlim(x[::-1] if ax.xaxis_inverted() else x)
        ax.set_ylim(y[::-1] if ax.yaxis_inverted() else y)
        for selector in self.selectors:
            selector.set_visible(False)
        self.canvas.draw_idle()

    def scroll(self, event):
        if not self.enabled() or event.inaxes not in self.axes or event.xdata is None or event.ydata is None:
            return
        step = getattr(event, "step", 0)
        if not step:
            step = 1 if event.button == "up" else -1 if event.button == "down" else 0
        if not step or not np.isfinite(step):
            return
        factor = 1.25**(-np.clip(step, -12, 12))
        ax = event.inaxes
        x = event.xdata+(np.array(ax.get_xlim())-event.xdata)*factor
        y = event.ydata+(np.array(ax.get_ylim())-event.ydata)*factor
        if np.isfinite([x, y]).all() and np.ptp(x) > 0 and np.ptp(y) > 0:
            ax.set_xlim(x); ax.set_ylim(y)
            self.canvas.draw_idle()

    def key(self, event):
        if event.key in ("home", "r") and self.enabled():
            self.home()

    def close(self):
        for connection in self.connections:
            self.canvas.mpl_disconnect(connection)
        for selector in self.selectors:
            selector.disconnect_events()
        self.connections.clear(); self.selectors.clear()


GESTURES = "Left drag: box zoom · Wheel: zoom at cursor · Right drag: pan · Double-click / Home: reset"
