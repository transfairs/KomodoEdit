"""koPrefWidgets.xml#EnvPrefs: a Name/Value tree of environment
variables (koEnvView.KoEnvironmentView), and editenvironvar.xul.

An editable one gets New.../Edit.../Delete buttons; its value is
"NAME=VALUE\\n" per variable. A read-only one with `uservars` set
(pref-environ.js: the startup environment) copies a double-clicked
variable into that list instead.
"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from qtedit import icons
from qtedit.environ import normalize_name
from qtedit.pref_tree import ROW_HEIGHT, PrefTree


class EnvTree(PrefTree):
    """Columns Name and Value; a header click sorts by that column, again
    reverses (KoEnvironmentView.Sort)."""

    def __init__(self, parent=None):
        super().__init__([("Name", False, True), ("Value", False, True)], parent=parent)
        self.header().setSectionsClickable(True)
        self.header().sectionClicked.connect(self.sort_by)
        self._sorted_by = None

    def variables(self):
        return [(self.topLevelItem(i).text(0), self.topLevelItem(i).text(1))
                for i in range(self.topLevelItemCount())]

    def set_variables(self, pairs):
        self.clear()
        for name, value in pairs:
            self.add_row([name, value])

    def sort_by(self, column):
        pairs = self.variables()
        if self._sorted_by == column:
            pairs.reverse()
        else:
            pairs.sort(key=lambda pair: pair[column])
        self.set_variables(pairs)
        self._sorted_by = column

    def add_variable(self, name, value):
        item = self.add_row([normalize_name(name), value])
        self._sorted_by = None
        self.setCurrentItem(item)
        return item

    def find(self, name):
        """KoEnvironmentView.haveVariable: the row, or -1."""
        name = normalize_name(name)
        return next((i for i, (n, _v) in enumerate(self.variables()) if n == name), -1)

    def remove_row(self, index):
        self.takeTopLevelItem(index)
        if self.topLevelItemCount():
            self.setCurrentItem(self.topLevelItem(max(index - 1, 0)))


class EnvVarDialog(QDialog):
    """editenvironvar.xul."""

    def __init__(self, name="", value="", parent=None):
        super().__init__(parent)
        from qtedit.prefs_panels import PathList  # prefs_panels imports this module
        self.setWindowTitle("Environment Variable")
        self.setMinimumWidth(self.fontMetrics().height() * 35)
        self.resize(640, self.sizeHint().height())
        layout = QVBoxLayout(self)
        heading = QLabel("Add/Edit Environment Variable")
        heading.setContentsMargins(1, 5, 1, 5)
        layout.addWidget(heading)
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        name_label = QLabel("Name:")
        value_label = QLabel("Value:")
        for label in (name_label, value_label):
            label.setMinimumWidth(50)
            label.setContentsMargins(1, 5, 1, 5)
        self.name_edit = QLineEdit(name)
        self.value_edit = QLineEdit(value)
        name_label.setBuddy(self.name_edit)
        value_label.setBuddy(self.value_edit)
        self.paths = PathList()
        self.deck = QStackedWidget()
        self.deck.addWidget(self.value_edit)
        self.deck.addWidget(self.paths)
        self.path_button = QToolButton()
        self.path_button.setToolTip("Edit Paths...")
        self.path_button.setFixedSize(20, 20)
        self.path_button.setIcon(icons.icon("arrow-down2"))
        self.path_button.clicked.connect(self.toggle_paths)
        value_row = QHBoxLayout()
        value_row.addWidget(self.deck, 1)
        value_row.addWidget(self.path_button, 0, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(name_label, 0, 0)
        grid.addWidget(self.name_edit, 0, 1)
        grid.addWidget(value_label, 1, 0, Qt.AlignmentFlag.AlignTop)
        grid.addLayout(value_row, 1, 1)
        layout.addLayout(grid)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        (self.value_edit if name else self.name_edit).selectAll()
        (self.value_edit if name else self.name_edit).setFocus()

    def toggle_paths(self):
        """editenvironvar.js doPathVar."""
        if self.deck.currentIndex() == 0:
            self.paths.set_value(self.value_edit.text())
            self.deck.setCurrentIndex(1)
            self.path_button.setIcon(icons.icon("arrow-up2"))
        else:
            self.value_edit.setText(self.paths.value())
            self.deck.setCurrentIndex(0)
            self.path_button.setIcon(icons.icon("arrow-down2"))

    def name(self):
        return self.name_edit.text()

    def value(self):
        return self.value_edit.text() if self.deck.currentIndex() == 0 else self.paths.value()

    def accept(self):
        if not self.name():
            QMessageBox.warning(self, "Komodo", "You must specify a variable name.")
            self.name_edit.setFocus()
            return
        super().accept()


class EnvPrefs(QWidget):
    changed = Signal()

    # Tests replace this: (name, value, parent) -> (name, value) or None.
    edit_window = None

    def __init__(self, editable, parent=None):
        super().__init__(parent)
        self.editable = editable
        self.uservars = None
        self.dirty = False  # changed since set_value
        self.tree = EnvTree()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.tree, 1)
        layout.addStretch(0)  # what's left below the last whole row
        self.tree.itemDoubleClicked.connect(lambda *_: self.edit_var())
        self.tree.currentItemChanged.connect(lambda *_: self._update_buttons())
        self.new_button = QPushButton("&New...")
        self.edit_button = QPushButton("&Edit...")
        self.delete_button = QPushButton("&Delete")
        if editable:
            layout.addSpacing(2)  # separator class="thin"
            buttons = QHBoxLayout()
            buttons.setContentsMargins(0, 0, 0, 0)
            buttons.addStretch(1)
            for button in (self.new_button, self.edit_button, self.delete_button):
                button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
                buttons.addWidget(button)
            layout.addLayout(buttons)
        self.new_button.clicked.connect(lambda: self.new_var())
        self.edit_button.clicked.connect(lambda: self.edit_var())
        self.delete_button.clicked.connect(self.delete_var)
        self._update_buttons()

    def resizeEvent(self, event):
        """Gecko gives a tree only whole rows: its body's height is cut to a
        multiple of the row height, and the rest stays below it."""
        super().resizeEvent(event)
        below = 0
        if self.editable:
            below = 2 + self.new_button.sizeHint().height()
        chrome = self.tree.header().sizeHint().height() + 2 * self.tree.frameWidth()
        rows = max(0, (self.height() - below - chrome) // ROW_HEIGHT)
        self.tree.setMaximumHeight(chrome + rows * ROW_HEIGHT)

    def _update_buttons(self):
        has_row = self.tree.currentItem() is not None
        self.edit_button.setEnabled(has_row)
        self.delete_button.setEnabled(has_row)

    # KoEnvironmentView.setVariables / getVariables

    def set_value(self, text):
        pairs = [line.split("=", 1) for line in text.split("\n") if line and "=" in line]
        self.tree.set_variables(sorted((name, value) for name, value in pairs))
        self.tree._sorted_by = 0
        self.dirty = False
        self._update_buttons()

    def value(self):
        return "".join(f"{name}={value}\n" for name, value in self.tree.variables())

    def _edit_window(self, name, value):
        if self.edit_window is not None:
            return self.edit_window(name, value, self)
        dialog = EnvVarDialog(name, value, self.window())
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.name(), dialog.value()

    def insert_var(self, name, value):
        if not self.editable:
            return
        index = self.tree.find(name)
        if index >= 0:
            self.tree.remove_row(index)
        self.tree.add_variable(name, value)
        self.dirty = True
        self.changed.emit()

    def new_var(self, name="", value=""):
        if not self.editable:
            return
        self.tree.setCurrentItem(None)
        result = self._edit_window(name, value)
        if result:
            self.insert_var(*result)

    def edit_var(self, name=None, value=None):
        if not self.editable and self.uservars is None:
            return
        item = self.tree.currentItem()
        if name is None or value is None:
            if item is None:
                return
            name, value = item.text(0), item.text(1)
        if not name:
            return
        if self.uservars is not None:
            if self.uservars.tree.find(name) >= 0:
                self.uservars.edit_var(name, value)
            else:
                self.uservars.insert_var(name, value)
            return
        result = self._edit_window(name, value)
        if result:
            self.insert_var(*result)

    def delete_var(self):
        if not self.editable:
            return
        item = self.tree.currentItem()
        if item is not None:
            self.tree.remove_row(self.tree.indexOfTopLevelItem(item))
            self.dirty = True
            self.changed.emit()


def startup_environment_text():
    """koUserEnviron.GetEncodedStartupEnvironment."""
    from qtedit.environ import STARTUP_ENVIRONMENT
    return "\n".join(f"{name}={value}" for name, value in STARTUP_ENVIRONMENT.items())

