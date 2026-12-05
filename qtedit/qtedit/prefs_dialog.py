"""Komodo's Preferences window (pref/pref.xul, pref.js, koPrefWindow.js).

The category tree and every panel come from Komodo's own XUL (see
prefs_panels.py). As in Komodo, panels edit a copy: OK and Apply write
the changed prefs, Cancel drops them.
"""
import os
import re

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qtedit import icons
from qtedit.prefs import get_global_prefs
from qtedit.prefs_panels import Panel, load_ui, node_text

PREF_WINDOW_LESS = os.path.join(icons.KOMODO_ROOT, "src", "chrome", "komodo", "skin", "prefs",
                                "pref-window.less")
FONTAWESOME_DIR = os.path.join(icons.KOMODO_ROOT, "src", "modules", "fontawesome", "content")
_ICON_RE = re.compile(r"moz-tree-cell\((\w+)\)\s*\{\s*background-image:\s*url\(\"koicon://ko-svg/"
                      r"chrome/fontawesome/skin/([\w-]+)\.svg")
URL_ROLE = Qt.ItemDataRole.UserRole


def category_icons():
    """pref-window.less: tree item id -> FontAwesome icon name."""
    try:
        with open(PREF_WINDOW_LESS, encoding="utf-8") as f:
            return dict(_ICON_RE.findall(f.read()))
    except OSError:
        return {}


def svg_icon(name, size=16, color="#ffffff"):
    """koicon://ko-svg/...?size=16: the SVG in the icon color."""
    path = os.path.join(FONTAWESOME_DIR, f"{name}.svg")
    renderer = QSvgRenderer(path)
    if not renderer.isValid():
        return QIcon()
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(pixmap.rect(), QColor(color))
    painter.end()
    return QIcon(pixmap)


class PreferencesDialog(QDialog):
    def __init__(self, parent=None, prefs=None):
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        self.resize(700, 700)  # pref.xul width/height
        self._prefs = prefs if prefs is not None else get_global_prefs()
        self._panels = {}  # url -> Panel
        ui = load_ui()
        self._texts = {url: node_text(node).lower() for url, node in ui["panels"].items()}

        self.filter = QLineEdit()
        self.filter.setObjectName("pref-filter-textbox")
        self.filter.setPlaceholderText("")
        self.filter.setClearButtonEnabled(True)
        self.filter.setToolTip("Filter the preference categories")
        self.filter.textChanged.connect(self._apply_filter)

        self.tree = QTreeWidget()
        self.tree.setObjectName("prefsTree")
        self.tree.setHeaderHidden(True)
        self.tree.setIconSize(QSize(16, 16))
        icon_names = category_icons()
        self._add_items(self.tree.invisibleRootItem(), ui["tree"], icon_names)
        self.tree.currentItemChanged.connect(self._switch_page)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(1)
        left_layout.addWidget(self.filter)
        left_layout.addWidget(self.tree, 1)

        self.stack = QStackedWidget()
        self.help_button = QPushButton("&Help")
        self.help_button.setEnabled(False)  # Komodo's online help isn't wired
        ok = QPushButton("OK")
        ok.setDefault(True)
        cancel = QPushButton("Cancel")
        apply = QPushButton("Apply")
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        apply.clicked.connect(self.apply)
        buttons = QHBoxLayout()
        buttons.addWidget(self.help_button)
        buttons.addStretch(1)
        for button in (ok, cancel, apply):
            button.setAutoDefault(False)
            buttons.addWidget(button)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(self.stack, 1)
        right_layout.addLayout(buttons)

        splitter = QSplitter()
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([220, 480])
        layout = QHBoxLayout(self)
        layout.addWidget(splitter)

        first = self.tree.topLevelItem(0)
        if first is not None:
            self.tree.setCurrentItem(first)

    def _add_items(self, parent, entries, icon_names):
        for entry in entries:
            if entry.get("hidden"):
                continue
            item = QTreeWidgetItem(parent, [entry["label"]])
            item.setData(0, URL_ROLE, entry.get("url"))
            item.setData(0, Qt.ItemDataRole.UserRole + 1, entry.get("id"))
            name = icon_names.get(entry.get("id") or "")
            if name:
                item.setIcon(0, svg_icon(name))
            self._add_items(item, entry.get("children", []), icon_names)

    def item_for(self, item_id):
        """The tree item with this Komodo id (e.g. "editorItem")."""
        for item in self._items():
            if item.data(0, Qt.ItemDataRole.UserRole + 1) == item_id:
                return item
        return None

    def show_panel(self, item_id):
        """prefs_doGlobalPrefs(panel): open on a given category."""
        item = self.item_for(item_id)
        if item is not None:
            self.tree.setCurrentItem(item)

    def _items(self):
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            item = stack.pop(0)
            yield item
            stack[0:0] = [item.child(i) for i in range(item.childCount())]

    def panel(self, url):
        """The panel for a URL, built and loaded on first use."""
        panel = self._panels.get(url)
        if panel is None:
            panel = Panel(url)
            panel.load(self._prefs)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setWidget(panel)
            self.stack.addWidget(scroll)
            self._panels[url] = panel
        return panel

    def _switch_page(self, item, _previous=None):
        if item is None:
            return
        url = item.data(0, URL_ROLE)
        if url:
            self.stack.setCurrentWidget(self.panel(url).parentWidget().parentWidget())

    def _apply_filter(self, text):
        """koFilteredPrefTree: keep the categories whose panel mentions
        every word typed (and their parents)."""
        words = text.lower().split()
        for item in self._items():
            item.setHidden(False)
        if not words:
            return

        def matches(item):
            haystack = item.text(0).lower() + " " + self._texts.get(item.data(0, URL_ROLE), "")
            return all(w in haystack for w in words)

        def visit(item):
            child_visible = False
            for i in range(item.childCount()):
                child_visible |= visit(item.child(i))
            visible = matches(item) or child_visible
            item.setHidden(not visible)
            if child_visible:
                item.setExpanded(True)
            return visible
        for i in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(i))
        current = self.tree.currentItem()
        if current is None or current.isHidden():
            first = next((i for i in self._items() if not i.isHidden()), None)
            if first is not None:
                self.tree.setCurrentItem(first)

    def changes(self):
        result = {}
        for panel in self._panels.values():
            result.update(panel.changes(self._prefs))
        return result

    def apply(self):
        """doApply: write the changed prefs."""
        for name, value in self.changes().items():
            self._prefs.set(name, value)
        for panel in self._panels.values():
            panel.load(self._prefs)

    def accept(self):
        self.apply()
        super().accept()
