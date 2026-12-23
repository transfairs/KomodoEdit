"""Places' named view filters (places.js viewMgr) and the Manage Views
dialog (manageViewFilters.xul / .js).

Komodo keeps them in the global prefs as places/filters: "Default",
"View All" and "Current Project" are built in, every other name is a
custom view. "Current Project" stands for the current project's own
import_exclude_matches / import_include_matches. qtedit keeps the
filters other than View All and Current Project in FILTERS_PREF as
{name: {"exclude_matches": ..., "include_matches": ...}}.
"""
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QGridLayout, QGroupBox,
                               QLabel, QLineEdit, QPushButton, QVBoxLayout)

from qtedit import dialogs

FILTERS_PREF = "places_filters"

# places.properties
DEFAULT_NAME = "Default"
VIEW_ALL_NAME = "View All"
CURRENT_PROJECT_NAME = "Current Project"
BUILTIN_NAMES = (DEFAULT_NAME, VIEW_ALL_NAME, CURRENT_PROJECT_NAME)

LABELS = {
    "caption": "Specify Files and Directories to Exclude",
    "configuration": "File System Filter Configuration",
    "new": "New...",
    "delete": "Delete",
    "filters": "Filters",
    "include": "Files to include: (empty means 'all')",
    "exclude": "Files and directories to exclude: (empty means 'none')",
    "enterNewName": ("Enter a new filter name. The new filter will be based on the currently "
                     "selected '%s' ' configuration."),
    "nameExists": "There already is a filter named '%s'. Please choose another, or cancel to quit.",
    "saveChanges": ("You've made changes to filter %s. Do you wish to save them before changing "
                    "filters?"),
    "filterName": "Filter Name",
}


def stored_filters(prefs, default_excludes, default_includes=""):
    """FILTERS_PREF, with the Default view filled in (onLoad_aux)."""
    stored = prefs.get(FILTERS_PREF)
    filters = {}
    if isinstance(stored, dict):
        for name, value in stored.items():
            if isinstance(value, dict) and name not in (VIEW_ALL_NAME, CURRENT_PROJECT_NAME):
                filters[name] = {"exclude_matches": str(value.get("exclude_matches") or ""),
                                 "include_matches": str(value.get("include_matches") or "")}
    filters.setdefault(DEFAULT_NAME, {"exclude_matches": default_excludes,
                                      "include_matches": default_includes})
    return filters


def custom_names(prefs):
    """The views that are not built in, for the tools menu
    (updateFilterViewMenu), in the order they were made."""
    stored = prefs.get(FILTERS_PREF)
    if not isinstance(stored, dict):
        return []
    return [name for name, value in stored.items()
            if isinstance(value, dict) and name not in BUILTIN_NAMES]


class ManageViewsDialog(QDialog):
    """manageViewFilters.xul. values: {name: {exclude_matches,
    include_matches, readonly}} in menu order; current: the name to show
    first. After exec(), changed() says which filters to save
    (dirty ones, by name) and which to delete, and current_name the view
    to switch to (g_ResultObj.currentFilterName)."""

    def __init__(self, prefs, values, current=None, parent=None):
        super().__init__(parent)
        self.setObjectName("manageViewFilters")
        self.setWindowTitle(LABELS["caption"])
        self._prefs = prefs
        self._values = {name: dict(value, dirty=False, isNew=False) for name, value in values.items()}
        self._original = {name: (v["exclude_matches"], v["include_matches"]) for name, v in values.items()}
        self.deleted = []
        self._saved = {}

        layout = QVBoxLayout(self)
        config = QGroupBox(LABELS["configuration"])
        grid = QGridLayout(config)
        self.config_menu = QComboBox()
        self.config_menu.setObjectName("filter-configuration")
        self.config_menu.addItems(list(self._values))
        self.new_button = QPushButton(LABELS["new"])
        self.new_button.setObjectName("newButton")
        self.delete_button = QPushButton(LABELS["delete"])
        self.delete_button.setObjectName("deleteButton")
        grid.addWidget(self.config_menu, 0, 0)
        grid.setColumnStretch(0, 1)
        grid.addWidget(self.new_button, 0, 1)
        grid.addWidget(self.delete_button, 0, 2)
        layout.addWidget(config)

        filters = QGroupBox(LABELS["filters"])
        filters.setObjectName("filters")
        box = QVBoxLayout(filters)
        box.addWidget(QLabel(LABELS["include"]))
        self.include_matches = QLineEdit()
        self.include_matches.setObjectName("include_matches")
        box.addWidget(self.include_matches)
        box.addWidget(QLabel(LABELS["exclude"]))
        self.exclude_matches = QLineEdit()
        self.exclude_matches.setObjectName("exclude_matches")
        box.addWidget(self.exclude_matches)
        layout.addWidget(filters)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(520, self.sizeHint().height())

        self.current_name = current if current in self._values else self.config_menu.itemText(0)
        self.config_menu.setCurrentText(self.current_name)
        self._setup_widgets(self._values[self.current_name])
        self.config_menu.activated.connect(lambda _i: self.change_filter(self.config_menu.currentText()))
        self.new_button.clicked.connect(self.new_filter)
        self.delete_button.clicked.connect(self.delete_filter)

    def _setup_widgets(self, value):
        self.exclude_matches.setText(value["exclude_matches"])
        self.include_matches.setText(value["include_matches"])
        readonly = bool(value.get("readonly"))
        self.delete_button.setEnabled(not readonly and self.current_name not in BUILTIN_NAMES)
        self.exclude_matches.setReadOnly(readonly)
        self.include_matches.setReadOnly(readonly)

    def _grab(self, name):
        """grabCurrentWidgetValues."""
        value = self._values[name]
        value["exclude_matches"] = self.exclude_matches.text()
        value["include_matches"] = self.include_matches.text()
        if not value.get("readonly") and not value["isNew"]:
            if (value["exclude_matches"], value["include_matches"]) != self._original[name]:
                value["dirty"] = True
        return value

    def change_filter(self, name):
        """doChangeFilter: a changed filter is saved, kept unsaved, or the
        switch is cancelled."""
        if name == self.current_name or name not in self._values:
            return
        old = self._grab(self.current_name)
        if old["dirty"] and not old["isNew"]:
            answer = dialogs.yes_no_cancel(self._prefs, LABELS["saveChanges"] % self.current_name,
                                           parent=self)
            if answer == "Cancel":
                self.config_menu.setCurrentText(self.current_name)
                return
            if answer == "Yes":
                self._saved[self.current_name] = (old["exclude_matches"], old["include_matches"])
                self._original[self.current_name] = self._saved[self.current_name]
            else:
                old["exclude_matches"], old["include_matches"] = self._original[self.current_name]
            old["dirty"] = False
        self.current_name = name
        self.config_menu.setCurrentText(name)
        self._setup_widgets(self._values[name])

    def new_filter(self):
        """doSaveNewFilter: a copy of the shown filter under a new name."""
        message = LABELS["enterNewName"] % self.current_name
        while True:
            name = dialogs.prompt(message, title=LABELS["filterName"], parent=self)
            if not name:
                return
            if name in self._values or name in self.deleted or name in BUILTIN_NAMES:
                message = LABELS["nameExists"] % name
            else:
                break
        old = self._grab(self.current_name)
        self._values[name] = {"exclude_matches": old["exclude_matches"],
                              "include_matches": old["include_matches"],
                              "readonly": False, "dirty": True, "isNew": True}
        self.current_name = name
        self.config_menu.addItem(name)
        self.config_menu.setCurrentText(name)
        self._setup_widgets(self._values[name])

    def delete_filter(self):
        """doDeleteFilter: the next one is shown, or the one before when
        it was the last."""
        name = self.current_name
        if name in BUILTIN_NAMES:
            return
        if not self._values[name]["isNew"]:
            self.deleted.append(name)
        del self._values[name]
        index = self.config_menu.currentIndex()
        self.config_menu.removeItem(index)
        index = min(index, self.config_menu.count() - 1)
        self.config_menu.setCurrentIndex(index)
        self.current_name = self.config_menu.currentText()
        self._setup_widgets(self._values[self.current_name])

    def accept(self):
        """wrap_OK: the shown filter is saved when it changed."""
        self._grab(self.current_name)
        super().accept()

    def saves(self):
        """{name: (exclude_matches, include_matches)} to store: what was
        saved on switching, the new filters, and the shown one if it
        changed."""
        result = dict(self._saved)
        for name, value in self._values.items():
            if value["isNew"] or (value["dirty"] and name == self.current_name):
                result[name] = (value["exclude_matches"], value["include_matches"])
        return result
