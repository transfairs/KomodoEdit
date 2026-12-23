"""The Toolbox widget (toolboxPanel.p.xul): #toolbox2-hierarchy-toolbar-a,
a .status-toolbar with the filter box and the gear menu, over the
toolbox tree (several tools can be selected)."""
from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QAbstractItemView, QLineEdit, QMenu, QTreeView, QVBoxLayout, QWidget

from qtedit import icons
from qtedit.skin.css import komodo_stylesheet
from qtedit.toolbox.operations import SORT_ASCENDING, SORT_DESCENDING, SORT_NATURAL, SORT_PREF

FILTER_PLACEHOLDER = "Filter Tools .."  # &findFilter.placeholder;
SORT_LABELS = ((SORT_NATURAL, "Sort Natural"), (SORT_ASCENDING, "Sort Ascending"),
               (SORT_DESCENDING, "Sort Descending"))
FILTER_TIMEOUT = 500  # the textbox's timeout="500"


class ToolboxPanel(QWidget):
    """`changed` asks the owner to rebuild the tree (the filter or the
    sort order changed); `fill_cog_menu(menu)` adds the gear menu's tool
    items after the sort items."""

    changed = Signal()

    def __init__(self, prefs, fill_cog_menu=None, parent=None):
        super().__init__(parent)
        from qtedit.places import ToolbarMenuButton, status_toolbar
        self.setObjectName("toolbox2viewbox")
        self._prefs = prefs
        self._fill_cog_menu = fill_cog_menu
        bar, bar_layout = status_toolbar("toolbox2-hierarchy-toolbar-a")
        self.filter_box = QLineEdit()
        self.filter_box.setObjectName("toolbox2-filter-textbox")
        self.filter_box.setPlaceholderText(FILTER_PLACEHOLDER)
        self.filter_box.setToolTip("Filter Tools")
        self.filter_box.setClearButtonEnabled(True)
        self.filter_box.setMinimumWidth(40)
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(FILTER_TIMEOUT)
        self._filter_timer.timeout.connect(self.changed)
        self.filter_box.textChanged.connect(lambda _t: self._filter_timer.start())
        self.filter_box.returnPressed.connect(self._filter_now)
        self.cog = ToolbarMenuButton(glyph=icons.css_glyph(
            komodo_stylesheet().value("page .cog-icon > .toolbarbutton-text:before", "content", '"\\f013"')))
        self.cog.setObjectName("toolbox2_tools-a")
        self.cog.setToolTip("Tools")
        self.cog_menu = QMenu(self)
        self.cog_menu.aboutToShow.connect(self._fill_cog)
        self.cog.setMenu(self.cog_menu)
        bar_layout.addWidget(self.filter_box, 1)
        bar_layout.addWidget(self.cog)

        self.view = QTreeView()
        self.view.setObjectName("toolbox2-hierarchy-tree")
        self.view.setHeaderHidden(True)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(bar)
        layout.addWidget(self.view, 1)

    def _filter_now(self):
        self._filter_timer.stop()
        self.changed.emit()

    def pattern(self):
        return self.filter_box.text().strip()

    def sort_direction(self):
        value = self._prefs.get(SORT_PREF)
        return value if value in dict(SORT_LABELS) else SORT_NATURAL

    def set_sort_direction(self, direction):
        """sortRows: the toolbox prefs' sortDirection."""
        self._prefs.set(SORT_PREF, direction)
        self.changed.emit()

    def _fill_cog(self):
        menu = self.cog_menu
        menu.clear()
        current = self.sort_direction()
        for direction, label in SORT_LABELS:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(direction == current)
            action.triggered.connect(lambda _c=False, d=direction: self.set_sort_direction(d))
        menu.addSeparator()
        if self._fill_cog_menu is not None:
            self._fill_cog_menu(menu)

    def set_model(self, model):
        self.view.setModel(model)
        if self.pattern():
            self.view.expandAll()  # the matches, with the folders to them
