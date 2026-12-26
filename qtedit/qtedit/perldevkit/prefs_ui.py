"""Preferences > Languages > Perl > PDK (perldevkit prefs.xul, prefs.js,
prefsOverlay.xul): the Deployment/Pro installation (pdkLocation) and the
Productivity one (pdkGuiLocation), each "Find on Path" (the pref empty),
one of the installations found, the pref's, or one browsed for (its bin
directory is taken as its parent). OK requires the Deployment
installation to have PAI.
"""
import os

from PySide6.QtCore import QObject
from PySide6.QtWidgets import (QFileDialog, QGroupBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget)

from qtedit.perldevkit import info as pdk_info
from qtedit.skin.menulist import Menulist

PANEL_URL = "chrome://perldevkit/content/prefs.xul"
PANEL_ENTRY = {"label": "PDK", "id": "PDKSettings", "url": PANEL_URL}
PARENT_IDS = ("perlItem",)
BOX_ID = "pdk-prefs-vbox"
FIND_ON_PATH = "Find on Path"
NOT_FOUND = "The PDK was not found on your system."
PREFS = (pdk_info.LOCATION_PREF, pdk_info.GUI_LOCATION_PREF)
LABELS = {pdk_info.LOCATION_PREF: "PDK Deployment or Pro location",
          pdk_info.GUI_LOCATION_PREF: "PDK Productivity Location"}


def panel_node():
    return {"tag": "window", "attrs": {"id": "pdk-prefs-window", "orient": "vertical"}, "children": [
        {"tag": "vbox", "attrs": {"id": BOX_ID, "flex": "1", "class": "autoscroll"}}]}


class PDKPrefsWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        group = QGroupBox("PDK Install Locations")
        box = QVBoxLayout(group)
        self.not_found = QWidget()
        self.not_found.setObjectName("no-avail-interps-message")
        message = QVBoxLayout(self.not_found)
        label = QLabel(NOT_FOUND)
        label.setStyleSheet("font-weight: bold;")
        message.addWidget(label)
        self.link = QPushButton(pdk_info_url())
        self.link.setObjectName("pdk_download_link")
        self.link.setFlat(True)
        self.link.setStyleSheet("QPushButton { color: #3f8aff; text-decoration: underline; border: 0; }")
        message.addWidget(self.link)
        self.not_found.hide()
        box.addWidget(self.not_found)
        self.menus = {}
        self.browse_buttons = {}
        for pref in PREFS:
            box.addWidget(QLabel(LABELS[pref]))
            row = QHBoxLayout()
            menu = Menulist()
            menu.setObjectName(pref)
            row.addWidget(menu, 1)
            browse = QPushButton("Browse...")
            browse.setObjectName(pref + "Browse")
            row.addWidget(browse)
            box.addLayout(row)
            self.menus[pref] = menu
            self.browse_buttons[pref] = browse
        layout.addWidget(group)
        layout.addStretch(1)


def pdk_info_url():
    from qtedit import perldevkit
    return perldevkit.URL


class PDKPrefsScript(QObject):
    """prefs.js."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.widget = PDKPrefsWidget()
        box = panel.elements.get(BOX_ID)
        target = box.layout() if box is not None and box.layout() is not None else panel.layout()
        while box is not None and target.count():
            target.takeAt(0)
        target.addWidget(self.widget, 1)
        self.pick_folder = lambda start: QFileDialog.getExistingDirectory(self.widget, "PDK Install Directory",
                                                                          start)
        self.alert = self._alert
        for pref, button in self.widget.browse_buttons.items():
            button.clicked.connect(lambda _c=False, p=pref: self.locate(p))
        self.widget.link.clicked.connect(self.open_download_page)

    @property
    def info(self):
        return pdk_info.info()

    def _alert(self, text):
        from qtedit import dialogs
        from qtedit.prefs import get_global_prefs
        dialogs.alert(get_global_prefs(), text, parent=self.widget)

    def loaded(self):
        """PrefPDK_OnLoad: each list filled with what is found now."""
        prefs = self.panel.prefs
        found = self.info.installation_paths(refresh=True)
        self.widget.not_found.setVisible(not found)
        for pref, menu in self.widget.menus.items():
            current = (prefs.get(pref, "") if prefs is not None else "") or ""
            menu.clear()
            menu.addItem(FIND_ON_PATH, "")
            for path in found:
                menu.addItem(path, path)
            if current and current not in found:
                menu.addItem(current, current)
            menu.setCurrentIndex(max(menu.findData(current), 0))

    def value(self, pref):
        return self.widget.menus[pref].currentData() or ""

    def add_location(self, pref, path):
        menu = self.widget.menus[pref]
        index = menu.findData(path)
        if index < 0:
            menu.addItem(path, path)
            index = menu.count() - 1
        menu.setCurrentIndex(index)

    def locate(self, pref):
        """locatePDK: a directory with PAI (or the bin directory of one)."""
        start = self.value(pref) or os.path.expanduser("~")
        directory = self.pick_folder(start)
        if not directory:
            return None
        directory = os.path.normpath(directory)
        if not self.info.exists(directory):
            parent = os.path.dirname(directory)
            if os.path.basename(directory) == "bin" and self.info.exists(parent):
                directory = parent
            else:
                self.alert(f"Komodo could not find PAI in [{directory}].")
                return None
        self.add_location(pref, directory)
        return directory

    def open_download_page(self):
        from qtedit import help_menu
        help_menu.open_url(pdk_info_url())

    def ok(self):
        """OnPreferencePageOK: the Deployment installation must have PAI."""
        location = self.value(pdk_info.LOCATION_PREF)
        if location and not self.info.exists(location):
            self.alert(f"No PDK installation could be found at '{self.info.pai_path(location)}'. You must make "
                       "another selection for the default PDK installation.\n")
            self.widget.menus[pdk_info.LOCATION_PREF].setFocus()
            return False
        return True

    def changes(self, prefs):
        result = {}
        for pref in PREFS:
            value = self.value(pref)
            if (prefs.get(pref, "") or "") != value:
                result[pref] = value
        return result


def register_panel():
    from qtedit import prefs_panels
    prefs_panels.register_child_panel(dict(PANEL_ENTRY), panel_node(), PARENT_IDS)
    prefs_panels.PANEL_SCRIPTS[PANEL_URL] = PDKPrefsScript
    prefs_panels.SUPPORTED_PREFS.update(PREFS)
