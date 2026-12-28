"""What a tutorial needs of the main window (ko.uilayout, ko.views,
ko.commands, ko.browse, notify, ko/dialogs, ko/dom for the elements a
callout, a picture or the logic's $() names, the macro API's host for
the logic's engine), in one place. logic.py maps the JavaScript API the
logic sees to these methods.

Elements are named by Komodo's CSS selectors ("#placesViewbox"); qtedit
gives its widgets Komodo's ids as object names, and ELEMENT_ALIASES maps
the ids whose qtedit widget is named otherwise.
"""
import logging
import os
import re

from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

log = logging.getLogger("qtedit.tutorials")

CATEGORY = "tutorials"
PADDING_PREF = "tutorial-element-ss-padding"
DEFAULT_PADDING = 4
TUTORIAL_PROPERTY = "qteditTutorial"  # set on the tutorial's own windows

# Komodo element id -> the qtedit widget's object name.
ELEMENT_ALIASES = {
    "toolbox_side": "side-top-toolbar",
    "notification-widget": "notification-widget-textbox",
    "notification-widget-default-text": "notification-widget-textbox",
    # The Focus Mode add-on's toolbar button (ko/button's sdk_button_ id).
    "sdk_button_toggleLeftPanetoggleFocusMode": "toggleFocusMode",
}
_ID_RE = re.compile(r"#([\w-]+)")
# validateEnableToolbars' elements.
TOOLBAR_IDS = ("main-toolboxrow-wrapper", "side-top-toolbar", "middle-toolboxrow")


def _scc_button_id():
    try:
        from qtedit.scc_ui import DYNAMIC_BUTTON_ID
        return DYNAMIC_BUTTON_ID
    except ImportError:
        return "scc"


class TutorialHost:
    """The tutorial's view of `window` (a MainWindow)."""

    def __init__(self, window):
        self.window = window
        self._callout = None

    # -- the editor and the window's state -------------------------------------------

    def _editor(self):
        getter = getattr(self.window, "_editor", None)
        return getter() if getter is not None else None

    def editor_text(self):
        """ko/editor getValue: the current editor's text, else ""."""
        editor = self._editor()
        if editor is None:
            return ""
        for name in ("current_text", "text"):
            getter = getattr(editor, name, None)
            if getter is not None:
                try:
                    value = getter()
                except TypeError:
                    continue
                return value if isinstance(value, str) else ""
        return ""

    def file_open(self):
        editor = self._editor()
        return editor is not None and bool(getattr(editor, "filepath", None))

    def current_project(self):
        """koPartService.currentProject: the current project, else None."""
        getter = getattr(self.window, "current_project", None)
        return getter() if getter is not None else None

    def has_project(self):
        return self.current_project() is not None

    def macro_host(self):
        """The macro API's view of the window (macro_api.MacroHost) for
        the logic's engine, else None."""
        getter = getattr(self.window, "_macro_host", None)
        return getter() if getter is not None else None

    def prefs_open(self):
        return any(w.isVisible() and type(w).__name__ == "PreferencesDialog"
                   for w in QApplication.topLevelWidgets())

    def main_window_active(self):
        active = QApplication.activeWindow()
        return active is None or active is self.window.window() or bool(active.property(TUTORIAL_PROPERTY))

    def widget_showing(self, widget_id):
        widget = self.find_element("#" + widget_id)
        return widget is not None and widget.isVisible()

    def toolbars_visible(self):
        for widget_id in TOOLBAR_IDS:
            widget = self.window.findChild(QWidget, widget_id)
            if widget is not None and not widget.isVisible():
                return False
        return True

    def under_vcs(self):
        scc = getattr(self.window, "scc_ui", None)
        if scc is None:
            return False
        try:
            return scc().current_backend() is not None
        except Exception:  # noqa: BLE001 - no repository information is "no"
            log.exception("scc state")
            return False

    # -- elements -----------------------------------------------------------------

    def find_element(self, selector):
        """The widget a Komodo selector names (its first "#id"), else None."""
        match = _ID_RE.search(selector or "")
        if not match:
            return None
        name = match.group(1)
        if name == "dynamicBtnGrp-SourceCodeControl":
            name = _scc_button_id()
        else:
            name = ELEMENT_ALIASES.get(name, name)
        if self.window.objectName() == name:
            return self.window
        pane_with = getattr(self.window, "pane_with", None)
        if pane_with is not None:
            # A pane's widget, by its widget id (ko.widgets).
            try:
                return pane_with(name).widget(name)
            except (KeyError, AttributeError):
                pass
        return self.window.findChild(QWidget, name)

    @staticmethod
    def element_visible(widget):
        return widget.isVisible() and widget.width() > 0 and widget.height() > 0

    @staticmethod
    def element_shown(widget):
        """ko/dom visible(): neither the widget nor one around it is
        hidden (its size doesn't matter, as in Komodo)."""
        return widget.isVisible()

    @staticmethod
    def element_attribute(widget, name):
        """ko/dom attr(name) of a widget: id, hidden / collapsed /
        kohidden ("true" or "false"), label, value, tooltiptext; else
        None."""
        if name == "id":
            return widget.objectName()
        if name in ("hidden", "collapsed", "kohidden"):
            return "true" if widget.isHidden() else "false"
        if name == "tooltiptext":
            return widget.toolTip()
        if name in ("label", "value"):
            for getter in ("text", "currentText", "title", "windowTitle"):
                method = getattr(widget, getter, None)
                if method is not None:
                    try:
                        value = method()
                    except TypeError:
                        continue
                    if isinstance(value, str):
                        return value
        return None

    def set_element_attribute(self, selector, widget, name, value):
        """ko/dom attr(name, value): kohidden "false" shows a toolbar (as
        Komodo's toolbars came back), hidden / collapsed show or hide the
        widget; tooltiptext sets its tooltip. Others are ignored."""
        hide = value is True or str(value).lower() == "true"
        if name == "kohidden":
            if not hide:
                self.show_toolbar(selector)
            elif widget is not None:
                widget.hide()
        elif widget is None:
            return
        elif name in ("hidden", "collapsed"):
            widget.setVisible(not hide)
        elif name == "tooltiptext":
            widget.setToolTip("" if value is None else str(value))

    def grab_element(self, selector):
        """getImageFor: a picture of the element with the padding pref
        around it (drawn by Qt, not taken from the screen), else None."""
        widget = self.find_element(selector.split(",")[0])
        if widget is None or not self.element_visible(widget):
            return None
        padding = self._pref(PADDING_PREF, DEFAULT_PADDING)
        top = widget.window()
        origin = widget.mapTo(top, QPoint(0, 0))
        rect = QRect(origin.x() - padding, origin.y() - padding,
                     widget.width() + 2 * padding, widget.height() + 2 * padding).intersected(top.rect())
        return top.grab(rect)

    @staticmethod
    def icon_image(name):
        from qtedit import icons
        from qtedit.tutorials.markdown import ICON_SIZE
        icon = icons.icon(name, ICON_SIZE)
        return None if icon.isNull() else icon.pixmap(ICON_SIZE, ICON_SIZE)

    def callout(self, widget, message):
        from qtedit.tutorials.panel import CalloutOverlay
        self.close_callout()
        self._callout = CalloutOverlay(widget, message)
        self._callout.show()
        return self._callout

    def close_callout(self):
        """closeHighlight."""
        import shiboken6
        if self._callout is not None and shiboken6.isValid(self._callout):
            self._callout.close()
        self._callout = None

    # -- actions ------------------------------------------------------------------

    def show_widget(self, widget_id):
        """ko.uilayout.ensureTabShown(id, true)."""
        toggle = getattr(self.window, "toggle_tab", None)
        try:
            if toggle is not None:
                toggle(widget_id, collapse_if_focused=False)
            else:
                self.window.pane_with(widget_id).show_widget(widget_id)
        except (KeyError, AttributeError):
            log.warning("No widget %s to show", widget_id)

    @staticmethod
    def settle():
        """The shown widget laid out (its size known) before a callout."""
        QApplication.processEvents()

    def run_command(self, command_id):
        command = getattr(self.window, "_commands", {}).get(command_id)
        if command is None:
            log.warning("No command %s", command_id)
            return False
        command.run()
        return True

    def show_toolbar(self, element_id):
        """ko.uilayout.setToolbarsVisibility(true, id): the toolbars shown."""
        element_id = element_id.lstrip("#")
        if element_id == "toolbox_side":
            element_id = "side-top-toolbar"
        widget = self.window.findChild(QWidget, element_id)
        if widget is not None and not widget.isVisible() and not widget.isHidden():
            # Hidden by its toolbox: show the toolbars.
            self.run_command("cmd_toggleToolbars")

    def hide_toolbar(self, element_id):
        """ko.uilayout.setToolbarsVisibility(false, id): the toolbars hidden."""
        element_id = element_id.lstrip("#")
        if element_id == "toolbox_side":
            element_id = "side-top-toolbar"
        widget = self.window.findChild(QWidget, element_id)
        if widget is not None and widget.isVisible():
            self.run_command("cmd_toggleToolbars")

    def open_url(self, url):
        """ko.browse.openUrlInDefaultBrowser."""
        from qtedit import help_menu
        return help_menu.open_url(url, self._prefs())

    def open_uri(self, uri):
        """ko.open.URI: a file in the editor, a web page in the browser."""
        path = uri[7:] if uri.startswith("file://") else uri
        if os.path.isabs(path) and hasattr(self.window, "open_file"):
            self.window.open_file(path)
        else:
            self.open_url(uri)

    def notify(self, message, priority="info", interact=False):
        notifier = getattr(self.window, "notifier", None)
        if notifier is None:
            log.warning("%s", message)
            return
        if interact:
            notifier.interact(message, CATEGORY, priority=priority)
        else:
            notifier.send(message, CATEGORY, priority=priority)

    def alert(self, text):
        from qtedit import dialogs
        dialogs.alert(self._prefs(), text, parent=self.window)

    def confirm(self, text):
        """ko/dialogs confirm: OK or Cancel."""
        answer = QMessageBox.question(self.window, "Komodo", text,
                                      QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                                      QMessageBox.StandardButton.Ok)
        return answer == QMessageBox.StandardButton.Ok

    # -- prefs --------------------------------------------------------------------

    def _prefs(self):
        from qtedit.prefs import get_global_prefs
        return get_global_prefs()

    def _pref(self, name, default):
        try:
            value = self._prefs().get(name, default)
            return int(value) if value is not None else default
        except (TypeError, ValueError):
            return default
