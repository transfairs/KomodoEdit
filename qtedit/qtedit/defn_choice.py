"""ciDefinitionChoice.xul: "Multiple Possible Definitions", the
codeintel definitions Go to Definition found, to pick one from
(src/chrome/komodo/content/codeintel/ciDefinitionChoice.{xul,js})."""
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QTreeWidget, QTreeWidgetItem, QVBoxLayout)


class DefinitionChoiceDialog(QDialog):
    """A Name / Type / Path tree (flex 1:1:4), OK and Cancel; a
    double-click picks the row."""

    def __init__(self, defns, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Multiple Possible Definitions")
        self.resize(560, 300)
        self._defns = list(defns)
        layout = QVBoxLayout(self)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Name", "Type", "Path"])
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setMinimumHeight(50)
        for defn in self._defns:
            QTreeWidgetItem(self.tree, [defn.get("name") or "", defn.get("ilk") or "",
                                        defn.get("path") or ""])
        self.tree.setColumnWidth(0, 90)
        self.tree.setColumnWidth(1, 90)
        self.tree.itemDoubleClicked.connect(lambda *_: self.accept())
        layout.addWidget(self.tree)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected(self):
        """ciDefinitionChoice_onUnload: the current row's definition."""
        row = self.tree.indexOfTopLevelItem(self.tree.currentItem()) if self.tree.currentItem() else -1
        return self._defns[row] if row >= 0 else None
