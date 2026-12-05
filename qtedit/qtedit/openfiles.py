"""Komodo's Open Files widget (src/modules/openfiles), first cut.

panel.xul: an "Open Files: N" label over a list with one row per view
(file icon, title, "*" when dirty). Clicking a row selects its tab.
Grouping, sorting, the per-row path and close buttons, and the gear
menu are not ported yet.
"""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

LABEL = "Open Files"  # openfiles.dtd openFiles.label


class OpenFilesView(QWidget):
    """Mirrors a QTabWidget's tabs. Call refresh() when tabs change."""

    activated = Signal(int)  # tab index

    def __init__(self, tabs, parent=None):
        super().__init__(parent)
        self._tabs = tabs
        self._label = QLabel()
        self._label.setObjectName("openFilesPaneLabel")
        self._list = QListWidget()
        self._list.setObjectName("openfilesListbox")
        self._list.itemClicked.connect(self._on_item_clicked)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._label)
        layout.addWidget(self._list, 1)
        self.refresh()

    def refresh(self):
        self._list.clear()
        count = self._tabs.count()
        for index in range(count):
            item = QListWidgetItem(self._tabs.tabIcon(index), self._tabs.tabText(index))
            item.setData(Qt.ItemDataRole.UserRole, index)
            item.setToolTip(getattr(self._tabs.widget(index), "filepath", None) or "")
            self._list.addItem(item)
            if index == self._tabs.currentIndex():
                self._list.setCurrentItem(item)
        self._label.setText(f"{LABEL}: {count}")

    def _on_item_clicked(self, item):
        self.activated.emit(item.data(Qt.ItemDataRole.UserRole))
