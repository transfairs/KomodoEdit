"""The Symbol List, Komodo IDE's codeintel/feature/symbollist.js: a
button in the statusbar's message panel, next to the breadcrumbs,
naming the scope the caret is in (with its symbol image). Clicking it
(or Navigation > Show Symbol List) opens a menu of the file's symbols,
indented, with Show All Symbols and a filter box that has the keys."""
from PySide6.QtCore import QObject, QSize, QTimer
from PySide6.QtWidgets import QLineEdit, QMenu, QPushButton, QSizePolicy, QWidgetAction

from qtedit import symbols

from .symbolbrowser import symbol_icon

EMPTY_SCOPE = "(Select Symbol)"
SHOW_ALL = "Show All Symbols"
COMMAND_LABEL = "CodeIntel: Open Symbol List"
MENU_LABEL = "Show Symbol List"
LOADING = "Loading .."
INDENT = "\u2003"  # 1rem per level (padding-left: calc(6px + <level>rem))

LINE_PROPERTY = "symbolLine"
LABEL_PROPERTY = "symbolLabel"
NAME_PROPERTY = "symbolName"


class SymbolList(QObject):
    """One window's symbol list button, following its current view."""

    def __init__(self, window, prefs):
        super().__init__(window)
        self.window = window
        self.prefs = prefs
        self.editor = None
        self.menu = None
        self._handles = []
        self._request = 0
        # A toolbarbutton whose label (flex, crop right) starts at the left.
        self.button = QPushButton()
        self.button.setObjectName("symbollist")
        self.button.setFlat(True)
        self.button.setStyleSheet("QPushButton#symbollist { text-align: left; border: none; padding: 0 4px; }")
        self.button.setIconSize(QSize(14, 14))
        self.button.setMinimumWidth(100)
        self.button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.button.setText(EMPTY_SCOPE)
        self.button.clicked.connect(self.open_menu)
        self.button.hide()
        status_bar = getattr(window, "status_bar", None)
        if status_bar is not None and hasattr(status_bar, "add_message_widget"):
            status_bar.add_message_widget(self.button)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        try:
            self._timer.setInterval(int(prefs.get("codeintel.symbollist.scope_update_delay", 500)))
        except (TypeError, ValueError):
            self._timer.setInterval(500)
        self._timer.timeout.connect(self.update_label)

    def close(self):
        self._disconnect()
        status_bar = getattr(self.window, "status_bar", None)
        if status_bar is not None and hasattr(status_bar, "remove_message_widget"):
            status_bar.remove_message_widget(self.button)
        self.button.setParent(None)
        self.button.deleteLater()

    def _disconnect(self):
        for signal, slot in self._handles:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._handles = []

    def set_editor(self, editor):
        """loadForView: a symbol list for a view of a supported language;
        none (the button hidden) otherwise."""
        if editor is not None and not hasattr(editor, "language_name"):
            editor = None
        self._disconnect()
        self.editor = editor
        if editor is None or not symbols.supported(editor.language_name()):
            self.button.hide()
            return
        self.button.show()
        signal = editor.updateUi
        signal.connect(self._on_pos_change)
        self._handles.append((signal, self._on_pos_change))
        self.update_label()

    def _on_pos_change(self, *_args):
        self._timer.start()

    def _max_size(self):
        try:
            return int(self.prefs.get("codeintel.symbollist.max_filesize", 100000))
        except (TypeError, ValueError):
            return 100000

    def update_label(self):
        """updateLabel: the caret's scope as the button's label and
        image; (Select Symbol) outside of any."""
        editor = self.editor
        if editor is None:
            return
        if editor.length() > self._max_size():
            self._set_scope(None)
            return
        self._request += 1
        request = self._request

        def on_symbols(result, _error):
            if request != self._request or editor is not self.editor:
                return
            line = editor.lineFromPosition(editor.currentPos()) + 1
            self._set_scope(symbols.caret_scope(result or [], line))

        symbols.fetch(getattr(self.window, "codeintel", None), editor, on_symbols)

    def _set_scope(self, scope):
        if scope is None:
            self.button.setText(EMPTY_SCOPE)
            self.button.setIcon(symbol_icon(""))
            self.button.setProperty("symbol", None)
            return
        self.button.setText(scope["name"])
        self.button.setIcon(symbol_icon(scope["type"]))
        self.button.setProperty("symbol", scope["type"])

    # -- the menu -----------------------------------------------------------------

    def open_menu(self):
        """openMenu: the file's symbols in a menu at the button (above
        it with the classic statusbar), the filter box focused."""
        editor = self.editor
        if editor is None or not symbols.supported(editor.language_name()):
            return
        if self.menu is not None:
            self.menu.close()
        menu = QMenu(self.button)
        menu.setObjectName("symbollist-menupopup")
        menu.addAction(LOADING).setEnabled(False)
        self.menu = menu
        menu.aboutToHide.connect(self._on_hide_menu)
        self._request += 1
        request = self._request

        def on_symbols(result, _error):
            if menu is not self.menu or request != self._request:
                return
            self._fill_menu(menu, result or [])

        symbols.fetch(getattr(self.window, "codeintel", None), editor, on_symbols)
        classic = bool(self.prefs.get("ui.classic.statusbar", True))
        menu.ensurePolished()
        size = menu.sizeHint()
        anchor = self.button.mapToGlobal(self.button.rect().topLeft())
        if classic:
            anchor.setY(anchor.y() - size.height())
        else:
            anchor.setY(anchor.y() + self.button.height())
        menu.popup(anchor)

    def _fill_menu(self, menu, result):
        show_all = bool(self.prefs.get("codeintel.symbollist.showall", False))
        for action in list(menu.actions()):
            menu.removeAction(action)
        entries = []
        for symbol, level in symbols.walk(result):
            if not show_all and not symbol["isScope"]:
                continue
            if not show_all and symbol["type"] == "STRU" and not symbol["members"]:
                continue
            label = symbols.label(symbol["type"])
            action = menu.addAction(symbol_icon(symbol["type"]), f"{INDENT * level}{symbol['name']}\t{label}")
            action.setProperty(LINE_PROPERTY, symbol.get("line") or -1)
            action.setProperty(LABEL_PROPERTY, label)
            action.setProperty(NAME_PROPERTY, symbol["name"])
            action.triggered.connect(lambda _c=False, a=action: self._on_select_symbol(a))
            entries.append(action)
        menu.setProperty("entries", len(entries))
        menu.addSeparator()
        show_all_action = menu.addAction(SHOW_ALL)
        show_all_action.setCheckable(True)
        show_all_action.setChecked(show_all)
        show_all_action.triggered.connect(self._toggle_show_all)
        box = QLineEdit()
        box.setObjectName("symbollistFilter")
        filter_action = QWidgetAction(menu)
        filter_action.setDefaultWidget(box)
        menu.addAction(filter_action)
        box.textChanged.connect(lambda text: self.filter(menu, text))
        box.returnPressed.connect(lambda: self._activate(menu))
        box.setFocus()
        self.filter_box = box
        if menu.isVisible():
            # Grown from the Loading item: still above (below) the button.
            menu.adjustSize()
            anchor = self.button.mapToGlobal(self.button.rect().topLeft())
            if bool(self.prefs.get("ui.classic.statusbar", True)):
                anchor.setY(anchor.y() - menu.height())
            else:
                anchor.setY(anchor.y() + self.button.height())
            menu.move(anchor)
            box.setFocus()

    def _entries(self, menu):
        return menu.actions()[:menu.property("entries") or 0]

    def filter(self, menu, text):
        """this.filter, as the Symbol Browser's: every word in the name
        or the kind; the shortest match (one starting with it first)
        becomes the active item."""
        text = text.strip().lower()
        words = text.split()
        shortest = -1
        shortest_matches_start = False
        best = None
        for action in self._entries(menu):
            label = (action.property(NAME_PROPERTY) or "").lower()
            value = label + (action.property(LABEL_PROPERTY) or "").lower()
            if any(word not in value for word in words):
                action.setVisible(False)
                continue
            matches_start = label.startswith(text)
            if (shortest == -1 or (len(label) < shortest and matches_start == shortest_matches_start)
                    or (matches_start and not shortest_matches_start)):
                shortest = len(label)
                best = action
                shortest_matches_start = matches_start
            action.setVisible(True)
        if best is not None:
            menu.setActiveAction(best)

    def _activate(self, menu):
        action = menu.activeAction()
        if action not in self._entries(menu) or not action.isVisible():
            action = next((a for a in self._entries(menu) if a.isVisible()), None)
        if action is not None:
            menu.close()
            action.trigger()

    def _toggle_show_all(self):
        self.prefs.set("codeintel.symbollist.showall",
                       not bool(self.prefs.get("codeintel.symbollist.showall", False)))
        if self.menu is not None:
            self.menu.close()
        QTimer.singleShot(0, self.open_menu)

    def _on_select_symbol(self, action):
        line = action.property(LINE_PROPERTY)
        if self.menu is not None:
            self.menu.close()
        if self.editor is not None and line and line > 0:
            self.editor.gotoLine(line - 1)

    def _on_hide_menu(self):
        """onHideMenu: the focus back to the editor."""
        self.menu = None
        editor = self.editor
        if editor is not None:
            from PySide6.QtWidgets import QWidget
            QTimer.singleShot(0, lambda: QWidget.setFocus(editor))


# -- registration --------------------------------------------------------------------

_lists = {}  # id(window) -> SymbolList
_addon = None


def list_for(window):
    return _lists.get(id(window))


def _setup(window):
    symbol_list = SymbolList(window, _addon.prefs)
    _lists[id(window)] = symbol_list
    symbol_list.set_editor(window._editor() if hasattr(window, "_editor") else None)

    def cleanup():
        if _lists.get(id(window)) is symbol_list:
            del _lists[id(window)]
        symbol_list.close()
    return cleanup


def _invoke():
    """showSymbolList: the current view's symbol list opened."""
    window = _addon.window() if _addon is not None else None
    symbol_list = list_for(window) if window is not None else None
    if symbol_list is not None:
        symbol_list.open_menu()


def _on_view_changed(window, editor):
    symbol_list = list_for(window)
    if symbol_list is not None:
        symbol_list.set_editor(editor)


def start(addon):
    global _addon
    _addon = addon
    addon.register_command("showSymbolList", _invoke, label=COMMAND_LABEL)
    addon.register_menu(MENU_LABEL, "cmd_showSymbolList", menu="naviation_menupopup",
                        id="menu_showSectionList", after="cmd_jumpToPrevSection")
    addon.on("current_view_changed", _on_view_changed)
    addon.on("current_view_language_changed", _on_view_changed)
    addon.each_window(_setup)


def stop(addon):
    global _addon
    _addon = None
