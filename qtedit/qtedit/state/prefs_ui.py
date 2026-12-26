"""Preferences > State Tool (modules/state prefs.xul/prefs.js): which
State Tool binary to use, "Find on path" or a file (the ones found on
the system, the pref's, one browsed for), checked to be executable.
"""
import os

from PySide6.QtCore import QObject
from PySide6.QtWidgets import (QFileDialog, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QToolButton, QVBoxLayout,
                               QWidget)

from qtedit.skin.menulist import Menulist
from qtedit.state import tool

PANEL_URL = "chrome://state/content/prefs.xul"
PANEL_ENTRY = {"label": "State Tool", "id": "State_Tool", "url": PANEL_URL,
               "helptag": "http://docs.activestate.com/platform/state/"}
BOX_ID = "state-prefs-vbox"
# state.properties
SET_BINARY = "Path to State Tool"
USE_THIS_BINARY = "Use this binary"
NOT_EXECUTABLE = "The path selected is not an executable file"
ALL_IS_WELL = "All is well with your selection"
FIND_ON_PATH = "Find on path"
OK_STYLE = "color: #2e7d32;"
WARNING_STYLE = "color: #e69500;"
ERROR_BOX_STYLE = "border: 1px solid red;"


def panel_node():
    return {"tag": "window", "attrs": {"id": "state-prefs-window", "orient": "vertical"}, "children": [
        {"tag": "vbox", "attrs": {"id": BOX_ID, "flex": "1", "class": "autoscroll"}}]}


def _same(a, b):
    return a.lower() == b.lower() if tool.WINDOWS else a == b


class StatePrefsWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        group = QGroupBox(SET_BINARY)
        box = QVBoxLayout(group)
        box.addWidget(QLabel(USE_THIS_BINARY))
        row = QHBoxLayout()
        self.binary = Menulist()
        self.binary.setObjectName("state_binary_menu")
        row.addWidget(self.binary, 1)
        self.browse_button = QToolButton()
        self.browse_button.setObjectName("state_browse_button")
        self.browse_button.setText("...")
        row.addWidget(self.browse_button)
        box.addLayout(row)
        self.output = QLineEdit()
        self.output.setObjectName("state-output-field")
        self.output.setReadOnly(True)
        self.output.setEnabled(False)
        box.addWidget(self.output)
        layout.addWidget(group)
        layout.addStretch(1)


class StatePrefsScript(QObject):
    """prefs.js."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.valid = True
        self.widget = StatePrefsWidget()
        box = panel.elements.get(BOX_ID)
        target = box.layout() if box is not None and box.layout() is not None else panel.layout()
        while box is not None and target.count():
            target.takeAt(0)
        target.addWidget(self.widget, 1)
        self.widget.binary.activated.connect(lambda _i: self.validate())
        self.widget.browse_button.clicked.connect(lambda: self.browse())

    @property
    def menu(self):
        return self.widget.binary

    def known_paths(self):
        return tool.known_paths()

    def loaded(self):
        """binaryPathMenu: "Find on path", the pref's binary, the ones
        found."""
        prefs = self.panel.prefs
        paths = [FIND_ON_PATH] + self.known_paths()
        value = FIND_ON_PATH
        current = prefs.get(tool.PREF, "") if prefs is not None else ""
        if current:
            value = current
            if not any(_same(current, p) for p in paths):
                paths.insert(0, current)
        self.menu.clear()
        self.menu.addItems(paths)
        self.menu.setCurrentIndex(max(self.menu.findText(value), 0))
        self.validate()

    def value(self):
        return self.menu.currentText()

    def add_path(self, path):
        if not any(_same(path, self.menu.itemText(i)) for i in range(self.menu.count())):
            self.menu.addItem(path)
        self.menu.setCurrentIndex(self.menu.findText(path))

    def browse(self, ask=None):
        """The "..." button: an executable chosen."""
        current = self.value()
        start = current if current != FIND_ON_PATH else os.path.expanduser("~")
        path = (ask or (lambda s: QFileDialog.getOpenFileName(self.widget, "Browse for Executable", s)[0]))(start)
        if path:
            self.add_path(path)
            self.validate()
        return path

    def validate(self):
        path = self.value()
        if path != FIND_ON_PATH and not tool.is_executable(path):
            self.valid = False
            self.widget.output.setText(NOT_EXECUTABLE)
            self.widget.output.setStyleSheet(WARNING_STYLE)
            self.menu.setStyleSheet(ERROR_BOX_STYLE)
            return False
        self.valid = True
        self.widget.output.setText(ALL_IS_WELL)
        self.widget.output.setStyleSheet(OK_STYLE)
        self.menu.setStyleSheet("")
        return True

    def ok(self):
        """OnPreferencePageOK: no OK while the selection isn't executable."""
        return self.valid

    def changes(self, prefs):
        value = self.value()
        value = "" if value == FIND_ON_PATH else value
        if (prefs.get(tool.PREF, "") or "") == value:
            return {}
        return {tool.PREF: value}

    def applied(self):
        """"Find on path" deletes the pref."""
        prefs = self.panel.prefs
        if prefs is not None and self.value() == FIND_ON_PATH and prefs.has_local(tool.PREF):
            prefs.delete(tool.PREF)


def register_panel():
    """loadStatePrefs: prefs.registerCategory("State Tool", ..,
    "uiSettingsItem")."""
    from qtedit import prefs_panels
    prefs_panels.register_panel(dict(PANEL_ENTRY), panel_node(), after="uiSettingsItem")
    prefs_panels.PANEL_SCRIPTS[os.path.basename(PANEL_URL)] = StatePrefsScript
