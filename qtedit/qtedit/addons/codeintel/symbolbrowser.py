"""The Symbol Browser, Komodo IDE's codeintel/feature/symbolbrowser.js:
a right pane tab listing the symbols of the current file as an
indented list, with a filter box and a cog menu (Locate Current Scope,
Show All Symbols, Sort Alphabetically, Sort by File Order). Clicking a
symbol goes to its line. A deck shows instead of the list while
loading, for an unsupported language, a file above the size limit, an
error, or no symbols."""
import os
import weakref

from PySide6.QtCore import QRect, QSize, Qt, QTimer
from PySide6.QtGui import QActionGroup, QColor, QIcon, QPalette, QPen
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QStackedWidget, QStyle,
                               QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget)

from qtedit import icons, symbols

WIDGET_ID = "symbolbrowser-widget"
LABEL = "Symbol Browser"
COMMAND_LABEL = "User Interface: Show/Hide Symbol Browser Tab"
FILTER_PLACEHOLDER = "Filter Symbols .."
LOCATE_SCOPE = "Locate Current Scope"
SHOW_ALL = "Show All Symbols"
SORT_ALPHA = "Sort Alphabetically"
SORT_FILE_ORDER = "Sort by File Order"
LIMIT_MESSAGE = "The current file is too large to be processed efficiently"
OVERRIDE_LIMIT = "Load Anyway"
NOT_SUPPORTED = "To use the Symbol Browser please open a buffer with a supported language"
ERROR_LOADING = "Could not load due to an error, if the issue persists please file a bug"
RETRY = "Try Again"
EMPTY = "No symbols found"

DECK_LIST = 0
DECK_LIMIT_REACHED = 1
DECK_NOT_SUPPORTED = 2
DECK_LOADING = 3
DECK_ERROR = 4
DECK_EMPTY = 5

IMAGES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                          "skin", "codeintel")

LINE_ROLE = Qt.ItemDataRole.UserRole
NAME_ROLE = Qt.ItemDataRole.UserRole + 1
TYPE_ROLE = Qt.ItemDataRole.UserRole + 2
LABEL_ROLE = Qt.ItemDataRole.UserRole + 3
LEVEL_ROLE = Qt.ItemDataRole.UserRole + 4

INDENT = 16  # px per level
ICON = 14

_icons = {}
_browsers = weakref.WeakValueDictionary()  # id(window) -> SymbolBrowser


def symbol_icon(symbol_type):
    """chrome://codeintel/skin/images/<type>.svg."""
    if symbol_type not in _icons:
        path = os.path.join(IMAGES_DIR, f"{symbol_type}.svg")
        _icons[symbol_type] = QIcon(path) if os.path.isfile(path) else QIcon()
    return _icons[symbol_type]


class SymbolDelegate(QStyledItemDelegate):
    """A richlistitem of the Symbol Browser: the indentation (with its
    dotted guides), the symbol's image, its name and, greyed on the
    right, what kind of symbol it is."""

    def sizeHint(self, option, index):
        height = max(ICON, option.fontMetrics.height()) + 5
        return QSize(100, height)

    def paint(self, painter, option, index):
        self.initStyleOption(option, index)
        option.text = ""
        option.icon = QIcon()
        widget = option.widget
        style = widget.style() if widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, widget)
        rect = option.rect
        level = index.data(LEVEL_ROLE) or 0
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.save()
        left = rect.left() + 8
        if level and not selected:
            # fade(@contrast-widget, 70%), dotted.
            guide = QColor(option.palette.color(QPalette.ColorRole.Text))
            guide.setAlphaF(0.3)
            pen = QPen(guide, 1, Qt.PenStyle.DotLine)
            painter.setPen(pen)
            for k in range(level):
                x = left + k * INDENT + 6
                painter.drawLine(x, rect.top(), x, rect.bottom())
        x = left + level * INDENT
        icon = symbol_icon(index.data(TYPE_ROLE))
        if not icon.isNull():
            icon.paint(painter, QRect(x, rect.top() + (rect.height() - ICON) // 2, ICON, ICON))
        x += ICON + 2
        role = QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text
        painter.setPen(option.palette.color(role))
        metrics = option.fontMetrics
        kind = index.data(LABEL_ROLE) or ""
        kind_width = metrics.horizontalAdvance(kind)
        right = rect.right() - 24
        name_rect = QRect(x, rect.top(), max(0, right - kind_width - 8 - x), rect.height())
        name = metrics.elidedText(index.data(NAME_ROLE) or "", Qt.TextElideMode.ElideRight, name_rect.width())
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name)
        dim = option.palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
        painter.setPen(option.palette.color(role) if selected else dim)
        painter.drawText(QRect(right - kind_width, rect.top(), kind_width, rect.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, kind)
        painter.restore()


def _centered(*widgets):
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.addStretch(1)
    for widget in widgets:
        layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
    layout.addStretch(1)
    return page


def _description(text):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label


class SymbolBrowser(QWidget):
    def __init__(self, window, prefs):
        super().__init__()
        self.setObjectName("symbolbrowser")
        self.main_window = window
        self.prefs = prefs
        self.editor = None
        self._editor_handles = []
        self._symbols = []
        self._request = 0
        self._dirty = True
        self._filters = weakref.WeakKeyDictionary()  # editor -> filter text (view._symbolBrowserFilter)
        self._bypass = weakref.WeakSet()  # view._symbolbrowserByPassLimits

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        toolbar = QWidget()
        toolbar.setObjectName("statusToolbar")
        row = QHBoxLayout(toolbar)
        row.setContentsMargins(2, 2, 2, 2)
        self.textbox = QLineEdit()
        self.textbox.setPlaceholderText(FILTER_PLACEHOLDER)
        self.textbox.setClearButtonEnabled(True)
        self.textbox.textEdited.connect(self._on_filter)
        self.textbox.returnPressed.connect(self._select_current)
        self.textbox.installEventFilter(self)
        row.addWidget(self.textbox, 1)
        self.cog = QToolButton()
        self.cog.setIcon(icons.icon("cog"))
        self.cog.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.cog.setAutoRaise(True)
        self.menu = QMenu(self.cog)
        self.locate_action = self.menu.addAction(LOCATE_SCOPE)
        self.locate_action.setCheckable(True)
        self.locate_action.setChecked(bool(prefs.get("codeintel.symbolbrowser.locate_scope", True)))
        self.locate_action.toggled.connect(self._on_locate_scope)
        self.show_all_action = self.menu.addAction(SHOW_ALL)
        self.show_all_action.setCheckable(True)
        self.show_all_action.setChecked(bool(prefs.get("codeintel.symbolbrowser.showall", False)))
        self.show_all_action.toggled.connect(self._on_show_all)
        self.menu.addSeparator()
        group = QActionGroup(self.menu)
        sort = prefs.get("codeintel.symbolbrowser.sort", "organic")
        self.sort_alpha_action = self.menu.addAction(SORT_ALPHA)
        self.sort_file_action = self.menu.addAction(SORT_FILE_ORDER)
        for action, value in ((self.sort_alpha_action, "alpha"), (self.sort_file_action, "organic")):
            action.setCheckable(True)
            action.setChecked(sort == value)
            action.setActionGroup(group)
            action.triggered.connect(lambda _checked=False, v=value: self.set_sort(v))
        self.cog.setMenu(self.menu)
        row.addWidget(self.cog)
        layout.addWidget(toolbar)

        self.deck = QStackedWidget()
        self.listbox = QListWidget()
        self.listbox.setItemDelegate(SymbolDelegate(self.listbox))
        self.listbox.setUniformItemSizes(True)
        self.listbox.itemClicked.connect(self._on_select_symbol)
        self.listbox.itemActivated.connect(self._on_select_symbol)
        self.deck.addWidget(self.listbox)
        override = QPushButton(OVERRIDE_LIMIT)
        override.clicked.connect(self._override_limit)
        self.deck.addWidget(_centered(_description(LIMIT_MESSAGE), override))
        self.deck.addWidget(_centered(_description(NOT_SUPPORTED)))
        self.deck.addWidget(_centered(_description("Loading ..")))
        retry = QPushButton(RETRY)
        retry.clicked.connect(self._override_limit)
        self.deck.addWidget(_centered(_description(ERROR_LOADING), retry))
        self.deck.addWidget(_centered(_description(EMPTY)))
        layout.addWidget(self.deck, 1)

        self._update_timer = self._timer("codeintel.symbolbrowser.debounce_delay", 200, self._update)
        self._code_timer = self._timer("codeintel.symbolbrowser.code_update_delay", 2000, self.refresh)
        self._scope_timer = self._timer("codeintel.symbolbrowser.scope_update_delay", 500,
                                        self.update_active_scope)
        self.update_deck(DECK_NOT_SUPPORTED)

    def _timer(self, pref, default, slot):
        timer = QTimer(self)
        timer.setSingleShot(True)
        try:
            timer.setInterval(int(self.prefs.get(pref, default)))
        except (TypeError, ValueError):
            timer.setInterval(default)
        timer.timeout.connect(slot)
        return timer

    # -- the current view -----------------------------------------------------------

    def set_editor(self, editor, force=False):
        """onViewChange: another view (or, force, the same one changed:
        its language, its document) loads."""
        if editor is not None and not hasattr(editor, "language_name"):
            editor = None
        if editor is self.editor and not force:
            self.textbox.setText(self._filters.get(editor, "") if editor is not None else "")
            self.filter(self.textbox.text())
            return
        for signal, slot in self._editor_handles:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._editor_handles = []
        self.editor = editor
        self._symbols = []
        self.listbox.clear()
        self.textbox.setText(self._filters.get(editor, "") if editor is not None else "")
        if editor is None:
            self.update_deck(DECK_NOT_SUPPORTED)
            return
        for signal, slot in ((editor.modified, self._on_char_modified),
                             (editor.updateUi, self._on_pos_change)):
            signal.connect(slot)
            self._editor_handles.append((signal, slot))
        self.update_deck(DECK_LOADING)
        self.refresh()

    def _on_char_modified(self, *args):
        # buffer_char_modified: text inserted or deleted.
        try:
            mod_type = int(args[0]) if args else 0x3
        except (TypeError, ValueError):
            mod_type = 0x3
        if mod_type & 0x3:
            self._code_timer.start()

    def _on_pos_change(self, *_args):
        self._scope_timer.start()

    def _on_filter(self, text):
        if self.editor is not None:
            self._filters[self.editor] = text
        self.filter(text)

    def eventFilter(self, obj, event):
        if obj is self.textbox and event.type() == event.Type.KeyPress \
                and event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            self._move_selection(1 if event.key() == Qt.Key.Key_Down else -1)
            return True
        return super().eventFilter(obj, event)

    def _move_selection(self, step):
        rows = [i for i in range(self.listbox.count()) if not self.listbox.item(i).isHidden()]
        if not rows:
            return
        current = self.listbox.currentRow()
        later = [r for r in rows if (r > current if step > 0 else r < current)]
        row = (later[0] if step > 0 else later[-1]) if later else current
        if row in rows:
            self.listbox.setCurrentRow(row)

    def _select_current(self):
        item = self.listbox.currentItem()
        if item is not None and not item.isHidden():
            self._on_select_symbol(item)

    def update_deck(self, index):
        self.deck.setCurrentIndex(index)

    def showEvent(self, event):
        super().showEvent(event)
        if self._dirty:
            self.refresh()

    # -- updating ---------------------------------------------------------------------

    def refresh(self):
        """this.update: (debounced) a fresh list for the current view."""
        if self.deck.currentIndex() != DECK_LIST:
            self.update_deck(DECK_LOADING)
        self._update_timer.start()

    def _update(self):
        if not self.isVisible():
            # Skipping, widget is not visible: done when it shows.
            self._dirty = True
            return
        self._dirty = False
        editor = self.editor
        if editor is None or not symbols.supported(editor.language_name()):
            self.listbox.clear()
            self.update_deck(DECK_NOT_SUPPORTED)
            return
        try:
            max_size = int(self.prefs.get("codeintel.symbolbrowser.max_filesize", 100000))
        except (TypeError, ValueError):
            max_size = 100000
        if editor not in self._bypass and editor.length() > max_size:
            self.update_deck(DECK_LIMIT_REACHED)
            return
        self._request += 1
        request = self._request

        def on_symbols(result, error):
            if request != self._request or editor is not self.editor:
                return  # an older answer: a race
            if error:
                self.update_deck(DECK_ERROR)
                return
            if result is None:
                self.listbox.clear()
                self.update_deck(DECK_NOT_SUPPORTED)
                return
            self.render_symbols(result)

        symbols.fetch(getattr(self.main_window, "codeintel", None), editor, on_symbols, self.sort_type())

    def sort_type(self):
        return self.prefs.get("codeintel.symbolbrowser.sort", "organic")

    def set_sort(self, value):
        self.prefs.set("codeintel.symbolbrowser.sort", value)
        self.sort_alpha_action.setChecked(value == "alpha")
        self.sort_file_action.setChecked(value != "alpha")
        self.refresh()

    def _on_show_all(self, checked):
        self.prefs.set("codeintel.symbolbrowser.showall", bool(checked))
        self.refresh()

    def _on_locate_scope(self, checked):
        self.prefs.set("codeintel.symbolbrowser.locate_scope", bool(checked))
        self.update_active_scope()

    def _override_limit(self):
        if self.editor is not None:
            self._bypass.add(self.editor)
        self.listbox.clear()
        self.refresh()

    def render_symbols(self, result):
        """The symbols as list items, nested by indentation; what
        Show All Symbols leaves out (variables, imports, empty objects)
        skipped."""
        self._symbols = result
        show_all = bool(self.prefs.get("codeintel.symbolbrowser.showall", False))
        items = []
        active = None

        def add(members, level):
            nonlocal active
            for symbol in members:
                if not show_all and not symbol["isScope"]:
                    continue
                if not show_all and symbol["type"] == "STRU" and not symbol["members"]:
                    continue
                if not symbol.get("line") and not symbol["members"]:
                    continue  # empty language namespaces
                items.append((symbol, level))
                if symbol.get("active"):
                    active = symbol
                add(symbol["members"], level + 1)

        add(result or [], 0)
        if not items:
            self.listbox.clear()
            self.update_deck(DECK_EMPTY)
            return
        self.listbox.setUpdatesEnabled(False)
        self.listbox.clear()
        for symbol, level in items:
            item = QListWidgetItem()
            item.setData(LINE_ROLE, symbol.get("line") or -1)
            item.setData(NAME_ROLE, symbol["name"])
            item.setData(TYPE_ROLE, symbol["type"])
            item.setData(LABEL_ROLE, symbols.label(symbol["type"]))
            item.setData(LEVEL_ROLE, level)
            item.setToolTip(symbol.get("typehint") or symbol["name"])
            self.listbox.addItem(item)
        self.listbox.setUpdatesEnabled(True)
        self.update_deck(DECK_LIST)
        self.select_symbol(active)
        self.filter(self.textbox.text())

    def filter(self, text):
        """this.filter: every word must be in the name or the symbol's
        kind; the shortest name matching (one starting with the filter
        first) is selected."""
        text = text.strip().lower()
        words = text.split()
        shortest = -1
        shortest_matches_start = False
        shortest_item = None
        for row in range(self.listbox.count()):
            item = self.listbox.item(row)
            label = (item.data(NAME_ROLE) or "").lower()
            value = label + (item.data(LABEL_ROLE) or "").lower()
            if any(word not in value for word in words):
                item.setHidden(True)
                continue
            matches_start = label.startswith(text)
            if (shortest == -1 or (len(label) < shortest and matches_start == shortest_matches_start)
                    or (matches_start and not shortest_matches_start)):
                shortest = len(label)
                shortest_item = item
                shortest_matches_start = matches_start
            item.setHidden(False)
        if shortest_item is not None and text:
            self.listbox.setCurrentItem(shortest_item)

    def update_active_scope(self):
        """this.updateActiveScope: the caret's scope selected."""
        if not self.prefs.get("codeintel.symbolbrowser.locate_scope", True):
            return
        if not self.isVisible() or self.editor is None or not self._symbols:
            return
        line = self.editor.lineFromPosition(self.editor.currentPos()) + 1
        self.select_symbol(symbols.caret_scope(self._symbols, line))

    def select_symbol(self, symbol):
        """this.selectSymbol: the item of the symbol selected, with some
        rows (codeintel.symbolbrowser.buffer) visible around it."""
        self.listbox.clearSelection()
        if not symbol:
            return
        for row in range(self.listbox.count()):
            item = self.listbox.item(row)
            if item.data(NAME_ROLE) == symbol["name"] and item.data(LINE_ROLE) == symbol.get("line"):
                self.listbox.setCurrentItem(item)
                try:
                    buffer = int(self.prefs.get("codeintel.symbolbrowser.buffer", 4))
                except (TypeError, ValueError):
                    buffer = 5
                for near in (max(0, row - buffer), min(self.listbox.count() - 1, row + buffer), row):
                    self.listbox.scrollToItem(self.listbox.item(near))
                return

    def _on_select_symbol(self, item):
        """onSelectSymbol: to the symbol's line, the focus back to the
        editor (deferred, not to fight the list's own handling)."""
        editor = self.editor
        line = item.data(LINE_ROLE) if item is not None else -1
        if editor is None or line is None or line < 1:
            return
        editor.gotoLine(line - 1)
        QTimer.singleShot(0, lambda: QWidget.setFocus(editor))


# -- registration --------------------------------------------------------------------

def browser_for(window):
    return _browsers.get(id(window))


def _factory(addon):
    def make(window):
        browser = SymbolBrowser(window, addon.prefs)
        _browsers[id(window)] = browser
        editor = window._editor() if hasattr(window, "_editor") else None
        browser.set_editor(editor)
        return browser
    return make


def _toggle():
    window = _addon_ref.window() if _addon_ref is not None else None
    if window is not None:
        window.toggle_tab(WIDGET_ID)


_addon_ref = None


def start(addon):
    global _addon_ref
    _addon_ref = addon
    addon.register_command("viewSymbolBrowser", _toggle, label=COMMAND_LABEL)
    addon.register_widget(WIDGET_ID, LABEL, _factory(addon), pane="right", icon="code2")
    addon.on("current_view_changed", _on_view_changed)
    addon.on("current_view_language_changed", _on_view_updated)
    addon.on("file_saved", lambda window, editor, path: _on_view_updated(window, editor))


def stop(addon):
    global _addon_ref
    _addon_ref = None


def _on_view_changed(window, editor):
    browser = browser_for(window)
    if browser is not None:
        browser.set_editor(editor)


def _on_view_updated(window, editor):
    browser = browser_for(window)
    if browser is not None and editor is window._editor():
        browser.set_editor(editor, force=True)
