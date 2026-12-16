"""File > New > File from Template (ko.projects.chooseTemplate).

Komodo 12 opens Commando on its "tool-category-template" subscope: a
filter box over the toolbox's templates, each shown with its folder
path. This small dialog does the same: type to filter, Enter or a
double-click opens the template. The templates used last (`recent`,
mruTemplateList) come first, as Komodo's start page listed them.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout)

ITEM_ROLE = Qt.ItemDataRole.UserRole


class TemplateChoiceDialog(QDialog):
    def __init__(self, templates, parent=None, title="New File from Template",
                 placeholder="Search Templates", recent=()):
        """`templates`: toolbox model.templates() pairs (folder names, item);
        `recent`: item paths to list first, in that order."""
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(480, 380)
        layout = QVBoxLayout(self)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(placeholder)
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._apply_filter)
        layout.addWidget(self.filter)
        self.list = QListWidget()
        rank = {path: i for i, path in enumerate(recent)}
        templates = sorted(templates, key=lambda pair: rank.get(pair[1].path, len(rank)))
        for trail, item in templates:
            row = QListWidgetItem(item.name)
            row.setToolTip(" / ".join(trail + [item.name]))
            row.setData(ITEM_ROLE, item)
            row.setData(ITEM_ROLE + 1, " ".join(trail).lower())
            if trail:
                row.setText(f"{item.name}    ({' / '.join(trail)})")
            self.list.addItem(row)
        self.list.itemDoubleClicked.connect(lambda *_: self.accept())
        layout.addWidget(self.list)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.filter.returnPressed.connect(self.accept)
        self._apply_filter("")

    def _apply_filter(self, text):
        words = text.lower().split()
        first = None
        for i in range(self.list.count()):
            row = self.list.item(i)
            haystack = row.data(ITEM_ROLE).name.lower() + " " + row.data(ITEM_ROLE + 1)
            hidden = not all(word in haystack for word in words)
            row.setHidden(hidden)
            if not hidden and first is None:
                first = row
        self.list.setCurrentItem(first)

    def selected(self):
        row = self.list.currentItem()
        return row.data(ITEM_ROLE) if row is not None and not row.isHidden() else None
