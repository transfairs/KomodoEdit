"""The window's tutorial (tutorials.js's `active`, onInvoke, start,
toggleDocked, toggleOrientation, close, onWindowOpen): one at a time per
window, in a docked or floating panel."""
import logging

from PySide6.QtCore import QTimer

from qtedit.tutorials import meta
from qtedit.tutorials.host import TutorialHost
from qtedit.tutorials.panel import (Dock, FloatingWindow, TutorialPanel, WindowOpenWatcher, floating_geometry,
                                    is_counted_window, window_open_warning)
from qtedit.tutorials.runtime import Tutorial

log = logging.getLogger("qtedit.tutorials")

START_FAILED = "Tutorial could not start, check your error log for more info"
ALREADY_RUNNING = ("You are trying to start a new tutorial while already running another, would you like to "
                   "close {active} and start {new}?")
_ATTRIBUTE = "_qtedit_tutorials"


def controller(window):
    """The window's TutorialController."""
    found = getattr(window, _ATTRIBUTE, None)
    if found is None:
        found = TutorialController(window)
        setattr(window, _ATTRIBUTE, found)
    return found


class TutorialController:
    def __init__(self, window, host=None):
        self.window = window
        self.host = host or TutorialHost(window)
        self.tutorial = None
        self.panel = None
        self.floating = None
        self.dock = None
        self._watcher = None
        self.warning = None

    # -- starting -----------------------------------------------------------------

    def start_item(self, item):
        """onInvoke: a tutorial tool (a ToolboxItem)."""
        try:
            options = meta.parse(item.value, item.name, item.data.get("logic") or "")
        except meta.MetaError:
            log.exception("Tutorial %s could not start", item.name)
            self.host.notify(START_FAILED, priority="error", interact=True)
            return None
        return self.start(options)

    def start(self, options):
        """start: asks to close a running tutorial first."""
        if self.tutorial is not None:
            if not self.host.confirm(ALREADY_RUNNING.format(active=self.tutorial.title, new=options["title"])):
                return None
            if not self.close():
                return None
        self.tutorial = Tutorial(options, self.host, view=self)
        self.panel = TutorialPanel()
        self.panel.link_activated.connect(self.link)
        self.panel.prev_clicked.connect(lambda: self.tutorial and self.tutorial.prev_step())
        self.panel.next_clicked.connect(lambda: self.tutorial and self.tutorial.next_step())
        self.panel.continue_clicked.connect(lambda: self.tutorial and self.tutorial.next_step(force=True))
        self.panel.close_clicked.connect(self.close)
        self.panel.dock_clicked.connect(self.toggle_docked)
        self.panel.orientation_clicked.connect(self.toggle_orientation)
        self._place()
        self._watcher = WindowOpenWatcher(self)
        self.tutorial.start()
        return self.tutorial

    # -- the panel's place ------------------------------------------------------------

    def _place(self):
        tutorial = self.tutorial
        self.panel.set_placement(tutorial.placement, tutorial.orientation)
        if tutorial.placement == "floating":
            self.floating = FloatingWindow(self.window, tutorial.title)
            self.floating.close_requested.connect(self.close)
            self.floating.set_panel(self.panel)
            self.floating.setGeometry(self._float_rect())
            self.floating.show()
        else:
            self.dock = Dock(self.window, self.panel, tutorial.orientation)
            if not self.dock.attach():
                # No splitters to dock in (not a main window): float.
                self.dock = None
                tutorial.opts["placement"] = "floating"
                self._place()

    def _unplace(self):
        if self.floating is not None:
            self.floating.take_panel(self.panel)
            self.floating.close_for_good()
            self.floating.deleteLater()
            self.floating = None
        if self.dock is not None:
            self.dock.detach()
            self.dock = None

    def _float_rect(self):
        from PySide6.QtCore import QPoint, QRect
        from PySide6.QtWidgets import QWidget
        anchor = self.window.findChild(QWidget, "editorviewbox") or self.window
        top_left = anchor.mapToGlobal(QPoint(0, 0))
        opts = self.tutorial.opts["placementOptions"]
        return floating_geometry(QRect(top_left, anchor.size()), self.tutorial.orientation,
                                 size=_int(opts.get("size"), 300), margin=_int(opts.get("margin"), 20),
                                 width=_int(opts.get("width"), None), height=_int(opts.get("height"), None),
                                 position=opts.get("position", "end"))

    def toggle_docked(self):
        """toggleDocked: the panel moves; the tutorial stays where it is."""
        if self.tutorial is None:
            return
        opts = self.tutorial.opts
        opts["placement"] = "floating" if opts.get("placement") == "docked" else "docked"
        self._replace()

    def toggle_orientation(self):
        """toggleOrientation."""
        if self.tutorial is None:
            return
        place = self.tutorial.opts["placementOptions"]
        place["orientation"] = "vertical" if place.get("orientation") == "horizontal" else "horizontal"
        self._replace()

    def _replace(self):
        self.host.close_callout()
        self._unplace()
        self._place()
        self.tutorial.show()
        self.panel.show_validation(self.tutorial.validation)

    # -- the runtime's view -------------------------------------------------------------

    def show_page(self, page):
        if self.panel is not None:
            self.panel.show_page(page)

    def show_validation(self, message):
        if self.panel is not None:
            self.panel.show_validation(message)

    def tutorial_closed(self, tutorial):
        if tutorial is not self.tutorial:
            return
        self._unplace()
        if self._watcher is not None:
            self._watcher.stop()
            self._watcher = None
        if self.panel is not None:
            self.panel.deleteLater()
        self.panel = None
        self.tutorial = None

    def close(self):
        """close: True if no tutorial runs any more."""
        if self.tutorial is None:
            return True
        return self.tutorial.close()

    # -- links ----------------------------------------------------------------------

    def link(self, url):
        tutorial = self.tutorial
        if tutorial is None or not url:
            return
        scheme, _sep, rest = url.partition(":")
        if scheme == "tutorial-callback":
            tutorial.logic_callback(rest)
        elif scheme == "tutorial-callout":
            tutorial.logic_callout(rest)
        elif url == "tutorial:tip":
            tutorial.next_tip()
        elif url == "tutorial:continue":
            tutorial.next_step(force=True)
        elif scheme in ("http", "https", "mailto", "ftp"):
            self.host.open_url(url)
        elif scheme == "file" or url.startswith("/"):
            self.host.open_uri(url)
        # Anything else (an empty "[label]()" link) does nothing.

    # -- onWindowOpen ---------------------------------------------------------------------

    def window_opened(self, widget):
        tutorial = self.tutorial
        if tutorial is None or tutorial.placement != "docked" or not tutorial.opts.get("warnOnWindowOpen", True):
            return
        if not is_counted_window(widget, self.window) or widget is self.warning:
            return
        tutorial.opts["warnOnWindowOpen"] = False
        import shiboken6

        def warn():
            if shiboken6.isValid(widget) and widget.isVisible():
                self.warning = window_open_warning(widget)
        QTimer.singleShot(500, warn)


def _int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
