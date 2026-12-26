"""Preferences > Languages > TDK (tcldevkit prefs.xul, prefs.js,
prefsOverlay.xul): the Tcl Dev Kit installation (tdkLocation), "Find on
Path" (the pref empty), one of the installations found, the pref's, or
one browsed for. OK requires it to have TclApp.

Komodo puts the page below Languages > Tcl, which Komodo Edit (and so
qtedit) has no page for; it goes below Tcl when there is one, else
below Languages after Ruby, where Tcl would be.
"""
import os

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QFileDialog, QGroupBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from qtedit.skin.menulist import Menulist
from qtedit.tcldevkit import info as tdk_info

PANEL_URL = "chrome://tcldevkit/content/prefs.xul"
PANEL_ENTRY = {"label": "TDK", "id": "TDKSettings", "url": PANEL_URL}
PARENT_IDS = ("tclItem", "languagesItem")
AFTER = "rubyItem"
BOX_ID = "tdk-prefs-vbox"
FIND_ON_PATH = "Find on Path"
NOT_FOUND = "The TDK was not found on your system."


def panel_node():
    return {"tag": "window", "attrs": {"id": "tdk-prefs-window", "orient": "vertical"}, "children": [
        {"tag": "vbox", "attrs": {"id": BOX_ID, "flex": "1", "class": "autoscroll"}}]}


class TDKPrefsWidget(QWidget):
    def __init__(self, url, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        group = QGroupBox("TDK Install Locations")
        box = QVBoxLayout(group)
        self.not_found = QWidget()
        self.not_found.setObjectName("no-avail-interps-message")
        message = QVBoxLayout(self.not_found)
        label = QLabel(NOT_FOUND)
        label.setStyleSheet("font-weight: bold;")
        message.addWidget(label)
        self.link = QPushButton(url)
        self.link.setObjectName("tdk_download_link")
        self.link.setFlat(True)
        self.link.setStyleSheet("QPushButton { color: #3f8aff; text-decoration: underline; border: 0; }")
        message.addWidget(self.link)
        self.not_found.hide()
        box.addWidget(self.not_found)
        box.addWidget(QLabel("TDK location"))
        row = QHBoxLayout()
        self.menu = Menulist()
        self.menu.setObjectName(tdk_info.LOCATION_PREF)
        row.addWidget(self.menu, 1)
        self.browse_button = QPushButton("Browse...")
        self.browse_button.setObjectName("tdkLocationBrowse")
        row.addWidget(self.browse_button)
        box.addLayout(row)
        layout.addWidget(group)
        layout.addStretch(1)


class TDKPrefsScript(QObject):
    """prefs.js."""

    def __init__(self, panel):
        super().__init__(panel)
        from qtedit import tcldevkit
        self.panel = panel
        self.url = tcldevkit.URL
        self.widget = TDKPrefsWidget(self.url)
        box = panel.elements.get(BOX_ID)
        target = box.layout() if box is not None and box.layout() is not None else panel.layout()
        while box is not None and target.count():
            target.takeAt(0)
        target.addWidget(self.widget, 1)
        self.pick_folder = lambda start: QFileDialog.getExistingDirectory(self.widget, "TDK Install Directory",
                                                                          start)
        self.alert = self._alert
        self.widget.browse_button.clicked.connect(self.locate)
        self.widget.link.clicked.connect(self.open_download_page)

    @property
    def info(self):
        return tdk_info.info()

    def _alert(self, text):
        from qtedit import dialogs
        from qtedit.prefs import get_global_prefs
        dialogs.alert(get_global_prefs(), text, parent=self.widget)

    def loaded(self):
        """PrefTDK_OnLoad."""
        prefs = self.panel.prefs
        found = self.info.installation_paths(refresh=True)
        self.widget.not_found.setVisible(not found)
        current = (prefs.get(tdk_info.LOCATION_PREF, "") if prefs is not None else "") or ""
        menu = self.widget.menu
        menu.clear()
        menu.addItem(FIND_ON_PATH, "")
        for path in found:
            menu.addItem(path, path)
        if current and current not in found:
            menu.addItem(current, current)
        menu.setCurrentIndex(max(menu.findData(current), 0))

    def value(self):
        return self.widget.menu.currentData() or ""

    def locate(self):
        """locateTDK: a directory with TclApp."""
        start = self.value() or os.path.expanduser("~")
        directory = self.pick_folder(start)
        if not directory:
            return None
        directory = os.path.normpath(directory)
        if not self.info.exists(directory):
            self.alert(f"Komodo could not find tclapp in [{directory}].")
            return None
        menu = self.widget.menu
        index = menu.findData(directory)
        if index < 0:
            menu.addItem(directory, directory)
            index = menu.count() - 1
        menu.setCurrentIndex(index)
        return directory

    def open_download_page(self):
        from qtedit import help_menu
        help_menu.open_url(self.url)

    def ok(self):
        """OnPreferencePageOK: the installation must have TclApp."""
        location = self.value()
        if location and not self.info.exists(location):
            self.alert(f"No TDK installation could be found at '{self.info.app_path(location, 'tclapp')}'. You "
                       "must make another selection for the default TDK installation.\n")
            self.widget.menu.setFocus()
            return False
        return True

    def changes(self, prefs):
        value = self.value()
        if (prefs.get(tdk_info.LOCATION_PREF, "") or "") != value:
            return {tdk_info.LOCATION_PREF: value}
        return {}


def register_panel():
    from qtedit import prefs_panels
    prefs_panels.register_child_panel(dict(PANEL_ENTRY), panel_node(), PARENT_IDS, after=AFTER)
    prefs_panels.PANEL_SCRIPTS[PANEL_URL] = TDKPrefsScript
    prefs_panels.SUPPORTED_PREFS.add(tdk_info.LOCATION_PREF)
