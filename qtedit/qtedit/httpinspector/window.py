"""The HTTP Inspector's windows: the inspector (httpInspector.p.xul),
the rule list (httpInspectorRuleset.xul) and the rule dialog
(httpInspectorRuleDialog.xul with httpInspectorBindings.xml's rows).

Komodo bugs not copied:
- Revert on the response put the response's headers into the request's list;
- an image response was shown by loading its URL again (a second request);
  the recorded body is shown;
- the rule dialog's Save didn't close it, and editing a rule changed it
  even when the dialog was cancelled;
- the requirement row had no Client IP although rules can match on it.
"""

import os
import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QComboBox, QDialog, QFormLayout, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu, QMenuBar, QPushButton, QRadioButton,
    QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QToolBar, QToolButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from qtedit import httpinspector as hi
from qtedit.httpinspector import proxy
from qtedit.prefs import get_global_prefs

IMAGES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "images")

GEOMETRY_PREF = "httpInspector_windowGeometry"
SPLITTERS_PREF = "httpInspector_splitterSizes"
COLUMNS_PREF = "httpInspector_columns"
BUTTON_TEXT_PREF = "httpInspector_toolbarButtonText"
RULESET_GEOMETRY_PREF = "httpInspector_rulesetGeometry"
RULE_GEOMETRY_PREF = "httpInspector_ruleGeometry"
MRU_SIZE = 10

# (key, label, hidden by default, can be hidden)
COLUMNS = [
    ("creation_id", "Id", True, True),
    ("flags", "State", False, False),
    ("time", "Time", False, True),
    ("request_ip", "Client address", True, True),
    ("duration", "Duration", False, True),
    ("method", "Method", False, True),
    ("status", "Status", False, True),
    ("size", "Size", False, True),
    ("content_type", "Content", False, True),
    ("url", "URL", False, True),
]
COLUMN_KEYS = [c[0] for c in COLUMNS]

METHODS = ["GET", "POST", "HEAD", "OPTIONS", "PUT", "DELETE", "TRACE", "CONNECT"]
VERSIONS = ["1.0", "1.1"]
REQUEST_HEADER_NAMES = ["Accept", "Accept-charset", "Accept-encoding", "Accept-language", "Authorization",
                        "Connection", "Connection-type", "Connection-length", "Cookie", "Cookie2", "Host",
                        "If-Modified-Since", "Pragma", "Referer", "User-agent"]
# (Komodo's Accept-ranges item added Accept-language, and Content-type was there twice.)
RESPONSE_HEADER_NAMES = ["Accept-ranges", "Allow", "Cache-control", "Connection", "Content-type",
                         "Content-encoding", "Content-language", "Content-length", "Date", "Expires",
                         "Last-modified", "Location", "Refresh", "Server", "Set-cookie", "Set-cookie2",
                         "WWW-Authenticate"]
RESPOND_WITH = [
    ("100...", [100, 101]),
    ("200...", [200, 201, 202, 203, 204, 205, 206, 207]),
    ("300...", [300, 301, 302, 303, 304, 305, 307]),
    ("400...", list(range(400, 418))),
    ("500...", [500, 501, 502, 503, 504, 505, 507, 510]),
]
# (Komodo's labels where Python's phrase differs.)
_STATUS_LABELS = {203: "Non-Authoritative Information", 207: "Multi-Status", 408: "Request Time-out",
                  413: "Request Entity Too Large", 414: "Request-URI Too Long",
                  416: "Requested Range not satisfiable", 504: "Gateway Time-out",
                  505: "HTTP Version not supported", 507: "Insufficient Storage Space"}


def status_label(code):
    return f"{code} - {_STATUS_LABELS.get(code) or hi.status_text(code)}"


def response_language(content_type):
    """The language to show a response body in, "" for none
    (_updateResponseUI: text/... and a few application/... types)."""
    content_type = (content_type or "").lower()
    language = ""
    subtype = None
    if content_type.startswith("text/"):
        language = "Text"
        subtype = content_type[5:]
    elif content_type.startswith("application/"):
        subtype = content_type[12:]
    if subtype:
        if subtype.startswith(("html", "xhtml")):
            language = "HTML"
        elif subtype.startswith(("xml", "rdf+xml")):
            language = "XML"
        elif subtype.startswith("text"):
            language = "Text"
        elif subtype.startswith("css"):
            language = "CSS"
        elif subtype.startswith(("x-javascript", "javascript", "x-json", "json")):
            language = "JavaScript"
    return language


def _icon(name):
    return QIcon(os.path.join(IMAGES, name))


def _mru(prefs, name):
    return [v for v in (prefs.get(name) or []) if isinstance(v, str)]


def _mru_add(prefs, name, value):
    if not value:
        return
    prefs.set(name, ([value] + [v for v in _mru(prefs, name) if v != value])[:MRU_SIZE])


def _skin_color(selector, prop, default):
    try:
        from qtedit.skin.css import komodo_stylesheet
        return komodo_stylesheet().value(selector, prop, default) or default
    except Exception:
        return default


def edit_header(parent, prefs, name, value):
    """ko.dialogs.prompt2 "Modify header value": (name, value) or None.
    Both fields remember what was typed (the name list, and the values
    per header name)."""
    dialog = QDialog(parent)
    dialog.setObjectName("httpInspector_headerDialog")
    dialog.setWindowTitle("Modify header value")
    layout = QVBoxLayout(dialog)
    form = QFormLayout()
    name_box = QComboBox()
    name_box.setEditable(True)
    name_box.addItems(_mru(prefs, "http_inspector_header_name"))
    name_box.setEditText(name)
    value_box = QComboBox()
    value_box.setEditable(True)
    value_box.addItems(_mru(prefs, f"http_inspector_header_{name}"))
    value_box.setEditText(value)
    for box in (name_box, value_box):
        box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        box.setMinimumWidth(320)
    form.addRow("Header name:", name_box)
    form.addRow("Header value:", value_box)
    layout.addLayout(form)
    buttons = QHBoxLayout()
    buttons.addStretch(1)
    ok, cancel = QPushButton("OK"), QPushButton("Cancel")
    ok.setDefault(True)
    ok.clicked.connect(dialog.accept)
    cancel.clicked.connect(dialog.reject)
    buttons.addWidget(ok)
    buttons.addWidget(cancel)
    layout.addLayout(buttons)
    dialog._boxes = (name_box, value_box)  # for tests
    try:
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        new_name, new_value = name_box.currentText(), value_box.currentText()
        _mru_add(prefs, "http_inspector_header_name", new_name)
        _mru_add(prefs, f"http_inspector_header_{new_name}", new_value)
        return new_name, new_value
    finally:
        dialog.deleteLater()


def _data_view(parent=None):
    """A buffer view without margins (setupScintillaBuffers)."""
    from qtedit.editor import CodeEditor
    view = CodeEditor(parent)
    view.set_line_numbers_visible(False)
    for margin in range(5):
        view.setMarginWidthN(margin, 0)
    view.setScrollWidth(1)
    view.setScrollWidthTracking(True)
    view.set_komodo_language("Text")
    return view


def _set_view_text(view, text):
    view.setReadOnly(False)
    view.setText(text or "")
    view.emptyUndoBuffer()
    view.setSavePoint()


class HeadersTree(QTreeWidget):
    """A request's or response's header list (_httpInspectorHeaderTreeView)."""

    def __init__(self, names, parent=None):
        super().__init__(parent)
        self.header_names = names
        self.setColumnCount(2)
        self.setHeaderLabels(["Header Name", "Header Value"])
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setMinimumHeight(50)
        self.header().setStretchLastSection(True)
        self.setColumnWidth(0, 160)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.on_change = None
        self.on_edit = None
        self.on_add = None
        self.has_pair = False
        self.customContextMenuRequested.connect(self._context_menu)
        self.itemDoubleClicked.connect(lambda *_a: self.on_edit and self.on_edit())

    def set_rows(self, rows):
        self.clear()
        for name, value in rows:
            self.addTopLevelItem(QTreeWidgetItem([name, value]))

    def rows(self):
        return [(self.topLevelItem(i).text(0), self.topLevelItem(i).text(1))
                for i in range(self.topLevelItemCount())]

    def current_row(self):
        item = self.currentItem()
        return self.indexOfTopLevelItem(item) if item is not None else -1

    def set_row(self, row, name, value):
        item = self.topLevelItem(row)
        item.setText(0, name)
        item.setText(1, value)

    def add_row(self, name, value):
        self.addTopLevelItem(QTreeWidgetItem([name, value]))

    def remove_current(self):
        row = self.current_row()
        if row >= 0:
            self.takeTopLevelItem(row)
            return True
        return False

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Delete and self.has_pair:
            if self.remove_current() and self.on_change:
                self.on_change()
            event.accept()
            return
        super().keyPressEvent(event)

    def build_menu(self):
        """httpInspector_popupsetFor{Request,Response}Headers."""
        menu = QMenu(self)
        new = menu.addMenu("New...")
        new.addAction("Blank header", lambda: self.on_add and self.on_add(""))
        new.addSeparator()
        for name in self.header_names:
            new.addAction(name, lambda n=name: self.on_add and self.on_add(n))
        menu.addAction("Modify", lambda: self.on_edit and self.on_edit())
        menu.addAction("Delete", self._delete)
        return menu

    def _delete(self):
        if self.remove_current() and self.on_change:
            self.on_change()

    def _context_menu(self, pos):
        if not self.has_pair:
            return
        self.build_menu().exec(self.viewport().mapToGlobal(pos))


class HttpInspectorWindow(QMainWindow):
    """httpInspector.p.xul's window over the one HttpInspector service."""

    def __init__(self, inspector=None, prefs=None, parent=None, open_preferences=None):
        super().__init__(parent)
        self.setObjectName("komodo_httpInspector")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.prefs = prefs if prefs is not None else get_global_prefs()
        self.inspector = inspector if inspector is not None else proxy.service(self.prefs)
        self.open_preferences = open_preferences
        self.current = None
        self.ruleset_dialog = None
        self._items = {}
        self._loading = False
        self._build()
        self._restore_state()
        self.inspector.add_ui_observer()
        self.inspector.rows_changed.connect(self.rebuild)
        self.inspector.pair_changed.connect(self.on_pair_changed)
        self.inspector.break_request.connect(self.on_break_request)
        self.inspector.break_response.connect(self.on_break_response)
        self.inspector.listening_changed.connect(lambda _on: self.do_element_enabling())
        self.rebuild()
        self.select_pair(None)
        self.do_element_enabling()

    # Layout -----------------------------------------------------------------------

    def _build(self):
        if sys.platform == "darwin":
            self._build_menubar()
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.vertical = QSplitter(Qt.Orientation.Vertical)
        self.vertical.setObjectName("httpInspector_topSplitter")
        outer.addWidget(self.vertical)

        top = QWidget()
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(0)
        self.tree = QTreeWidget()
        self.tree.setObjectName("httpInspector_mainTree")
        self.tree.setColumnCount(len(COLUMNS))
        self.tree.setHeaderLabels([c[1] for c in COLUMNS])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.headerItem().setToolTip(COLUMN_KEYS.index("flags"), "Break state")
        header = self.tree.header()
        header.setSectionsMovable(True)
        header.setStretchLastSection(True)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._column_menu)
        self.tree.currentItemChanged.connect(lambda *_a: self.on_select())
        self.tree.installEventFilter(self)
        top_layout.addWidget(self.tree, 1)
        top_layout.addWidget(self._build_toolbar())
        self.vertical.addWidget(top)

        self.columns = QSplitter(Qt.Orientation.Horizontal)
        self.request_split = QSplitter(Qt.Orientation.Vertical)
        self.response_split = QSplitter(Qt.Orientation.Vertical)
        self.request_split.addWidget(self._build_request_box())
        self.response_split.addWidget(self._build_response_box())
        self.request_view = _data_view()
        self.request_view.setObjectName("httpInspector_viewRequestData")
        self.request_view.savePointChanged.connect(lambda _dirty: self._update_request_modify_ui())
        self.request_split.addWidget(self.request_view)
        self.response_stack = QStackedWidget()
        self.response_stack.setObjectName("httpInspector_responseDeck")
        self.response_view = _data_view()
        self.response_view.setObjectName("httpInspector_viewResponseData")
        self.response_view.savePointChanged.connect(lambda _dirty: self._update_response_modify_ui())
        self.response_image = QLabel()
        self.response_image.setObjectName("httpInspector_responseImage")
        self.response_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        image_scroll = QScrollArea()
        image_scroll.setWidget(self.response_image)
        image_scroll.setWidgetResizable(True)
        self.response_stack.addWidget(self.response_view)
        self.response_stack.addWidget(image_scroll)
        self.response_split.addWidget(self.response_stack)
        self.columns.addWidget(self.request_split)
        self.columns.addWidget(self.response_split)
        self.vertical.addWidget(self.columns)
        self.vertical.setStretchFactor(0, 1)
        self.vertical.setStretchFactor(1, 2)
        self.setCentralWidget(central)
        self.resize(640, 600)

    def _build_menubar(self):
        """The Inspector menu (only on the Mac, like Komodo)."""
        bar = QMenuBar(self)
        menu = bar.addMenu("&Inspector")
        self.menu_start = menu.addAction("&Start Proxy", self.start_stop)
        self.menu_stop = menu.addAction("&Stop Proxy", self.start_stop)
        menu.addAction("&Clear history", self.clear_history)
        self.menu_break_request = menu.addAction("Break on re&quest", self.toggle_break_on_request)
        self.menu_break_request.setCheckable(True)
        self.menu_break_response = menu.addAction("Break on res&ponse", self.toggle_break_on_response)
        self.menu_break_response.setCheckable(True)
        menu.addAction("Modify &Rules", self.show_ruleset)
        preferences = menu.addAction("&Preferences...", self._preferences)
        preferences.setMenuRole(QAction.MenuRole.PreferencesRole)
        self.setMenuBar(bar)

    def _preferences(self):
        if self.open_preferences is not None:
            self.open_preferences("httpInspectorItem")

    def _build_toolbar(self):
        self.toolbar = QToolBar()
        self.toolbar.setObjectName("httpInspector_toolbar")
        self.toolbar.setIconSize(QSize(16, 16))
        self.toolbar.setMovable(False)
        self.toolbar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.toolbar.customContextMenuRequested.connect(self._toolbar_menu)
        self.action_start = QAction(_icon("http_inspector_start.png"), "Start Proxy", self)
        self.action_start.setObjectName("httpInspector_toolbar_start_stop")
        self.action_start.triggered.connect(self.start_stop)
        self.action_break_request = QAction(_icon("http_inspector_break_request.png"), "Break on Request", self)
        self.action_break_request.setObjectName("httpInspector_toolbar_break_on_request")
        self.action_break_request.setToolTip("Break on every Request")
        self.action_break_request.setCheckable(True)
        self.action_break_request.triggered.connect(self.toggle_break_on_request)
        self.action_break_response = QAction(_icon("http_inspector_break_response.png"), "Break on Response",
                                             self)
        self.action_break_response.setObjectName("httpInspector_toolbar_break_on_response")
        self.action_break_response.setToolTip("Break on every Response")
        self.action_break_response.setCheckable(True)
        self.action_break_response.triggered.connect(self.toggle_break_on_response)
        self.action_clear = QAction(_icon("http_inspector_clear.png"), "Clear", self)
        self.action_clear.setObjectName("httpInspector_toolbar_clear")
        self.action_clear.setToolTip("Clear history of requests and responses")
        self.action_clear.triggered.connect(self.clear_history)
        self.action_rules = QAction(_icon("http_inspector_ruleset.gif"), "Modify Rules", self)
        self.action_rules.setObjectName("httpInspector_toolbar_ruleset")
        self.action_rules.setToolTip("Show break and modify rules")
        self.action_rules.triggered.connect(self.show_ruleset)
        self.toolbar.addAction(self.action_start)
        self.toolbar.addAction(self.action_break_request)
        self.toolbar.addAction(self.action_break_response)
        spring = QWidget()
        spring.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.toolbar.addWidget(spring)
        self.toolbar.addAction(self.action_clear)
        self.toolbar.addAction(self.action_rules)
        self.start_button = self.toolbar.widgetForAction(self.action_start)
        self.set_button_text(bool(self.prefs.get(BUTTON_TEXT_PREF, True)))
        return self.toolbar

    def set_button_text(self, on):
        """cmd_httpInspector_toggleButtonText: text, or just the pictures."""
        self.button_text = on
        style = Qt.ToolButtonStyle.ToolButtonTextOnly if on else Qt.ToolButtonStyle.ToolButtonIconOnly
        self.toolbar.setToolButtonStyle(style)

    def _toolbar_menu(self, pos):
        menu = QMenu(self)
        action = menu.addAction("Button Text")
        action.setCheckable(True)
        action.setChecked(self.button_text)
        action.toggled.connect(self._toggle_button_text)
        menu.exec(self.toolbar.mapToGlobal(pos))

    def _toggle_button_text(self, on):
        self.set_button_text(on)
        self.prefs.set(BUTTON_TEXT_PREF, on)

    def _side_box(self, title, labels):
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(4, 4, 4, 4)
        heading = QLabel(title)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        layout.addWidget(heading)
        grid = QGridLayout()
        layout.addLayout(grid)
        return box, layout, grid

    def _build_request_box(self):
        box, layout, grid = self._side_box("Request", None)
        self.command_box = QComboBox()
        self.command_box.setObjectName("httpInspector_requestCommandMenulist")
        self.command_box.setEditable(True)
        self.command_box.addItems(METHODS)
        self.command_box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.command_box.lineEdit().textEdited.connect(lambda _t: self.request_changed())
        self.command_box.activated.connect(lambda _i: self.request_changed())
        self.url_box = QLineEdit()
        self.url_box.setObjectName("httpInspector_requestUrlTextbox")
        self.url_box.textEdited.connect(lambda _t: self.request_changed())
        grid.addWidget(QLabel("Command: "), 0, 0)
        command_row = QHBoxLayout()
        command_row.addWidget(self.command_box)
        command_row.addStretch(1)
        grid.addLayout(command_row, 0, 1)
        grid.addWidget(QLabel("URL: "), 1, 0)
        grid.addWidget(self.url_box, 1, 1)
        self.request_headers = HeadersTree(REQUEST_HEADER_NAMES)
        self.request_headers.setObjectName("httpInspector_requestHeadersTree")
        self.request_headers.on_change = self.request_changed
        self.request_headers.on_edit = lambda: self._edit_header(self.request_headers, self.request_changed)
        self.request_headers.on_add = lambda name: self._add_header(self.request_headers, name,
                                                                    self.request_changed)
        layout.addWidget(self.request_headers, 1)
        self.request_buttons = QWidget()
        self.request_buttons.setObjectName("httpInspector_hboxRequestHeaderButtons")
        buttons_layout = QVBoxLayout(self.request_buttons)
        buttons_layout.setContentsMargins(0, 0, 0, 0)
        self.request_status = QLabel("Status: ")
        self.request_status.setObjectName("httpInspector_labelRequestStatus")
        buttons_layout.addWidget(self.request_status)
        row = QHBoxLayout()
        self.request_save = QPushButton("Save")
        self.request_save.setObjectName("httpInspector_buttonRequestSave")
        self.request_save.clicked.connect(self.save_request)
        self.request_revert = QPushButton("Revert")
        self.request_revert.setObjectName("httpInspector_buttonRequestRevert")
        self.request_revert.clicked.connect(self.revert_request)
        self.request_respond = QToolButton()
        self.request_respond.setObjectName("httpInspector_buttonRequestRespondWith")
        self.request_respond.setText("Respond with...")
        self.request_respond.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.request_respond.setMenu(self._respond_menu())
        for widget in (self.request_save, self.request_revert, self.request_respond):
            row.addWidget(widget)
        row.addStretch(1)
        buttons_layout.addLayout(row)
        layout.addWidget(self.request_buttons)
        return box

    def _respond_menu(self):
        """httpInspector_popupsetQuickResponse."""
        menu = QMenu(self)
        menu.setObjectName("httpInspector_popupsetQuickResponse")
        menu.addAction("Timeout", lambda: self.respond_with_status(hi.TIMEOUT))
        for label, codes in RESPOND_WITH:
            sub = menu.addMenu(label)
            for code in codes:
                sub.addAction(status_label(code), lambda c=code: self.respond_with_status(c))
        return menu

    def _build_response_box(self):
        box, layout, grid = self._side_box("Response", None)
        self.version_box = QComboBox()
        self.version_box.setObjectName("httpInspector_responseVersionMenulist")
        self.version_box.setEditable(True)
        self.version_box.addItems(VERSIONS)
        self.version_box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.version_box.lineEdit().textEdited.connect(lambda _t: self.response_changed())
        self.version_box.activated.connect(lambda _i: self.response_changed())
        self.status_box = QLineEdit()
        self.status_box.setObjectName("httpInspector_responseStatusTextbox")
        self.status_box.textEdited.connect(lambda _t: self.response_changed())
        grid.addWidget(QLabel("Version: "), 0, 0)
        version_row = QHBoxLayout()
        version_row.addWidget(self.version_box)
        version_row.addStretch(1)
        grid.addLayout(version_row, 0, 1)
        grid.addWidget(QLabel("Status: "), 1, 0)
        grid.addWidget(self.status_box, 1, 1)
        self.response_headers = HeadersTree(RESPONSE_HEADER_NAMES)
        self.response_headers.setObjectName("httpInspector_responseHeadersTree")
        self.response_headers.on_change = self.response_changed
        self.response_headers.on_edit = lambda: self._edit_header(self.response_headers, self.response_changed)
        self.response_headers.on_add = lambda name: self._add_header(self.response_headers, name,
                                                                     self.response_changed)
        layout.addWidget(self.response_headers, 1)
        self.response_buttons = QWidget()
        self.response_buttons.setObjectName("httpInspector_hboxResponseHeaderButtons")
        buttons_layout = QVBoxLayout(self.response_buttons)
        buttons_layout.setContentsMargins(0, 0, 0, 0)
        self.response_status = QLabel("Status: ")
        self.response_status.setObjectName("httpInspector_labelResponseStatus")
        buttons_layout.addWidget(self.response_status)
        row = QHBoxLayout()
        self.response_save = QPushButton("Save")
        self.response_save.setObjectName("httpInspector_buttonResponseSave")
        self.response_save.clicked.connect(self.save_response)
        self.response_revert = QPushButton("Revert")
        self.response_revert.setObjectName("httpInspector_buttonResponseRevert")
        self.response_revert.clicked.connect(self.revert_response)
        row.addWidget(self.response_save)
        row.addWidget(self.response_revert)
        row.addStretch(1)
        buttons_layout.addLayout(row)
        layout.addWidget(self.response_buttons)
        return box

    # State ------------------------------------------------------------------------

    def _restore_state(self):
        geometry = self.prefs.get(GEOMETRY_PREF, None)
        if isinstance(geometry, list) and len(geometry) == 2:
            self.resize(int(geometry[0]), int(geometry[1]))
        sizes = self.prefs.get(SPLITTERS_PREF, None)
        if isinstance(sizes, dict):
            for key, splitter in self._splitters().items():
                value = sizes.get(key)
                if isinstance(value, list) and len(value) == splitter.count():
                    splitter.setSizes([int(v) for v in value])
        columns = self.prefs.get(COLUMNS_PREF, None)
        columns = columns if isinstance(columns, dict) else {}
        header = self.tree.header()
        for index, (key, _label, hidden, can_hide) in enumerate(COLUMNS):
            saved = columns.get(key) if isinstance(columns.get(key), dict) else {}
            self.tree.setColumnHidden(index, bool(saved.get("hidden", hidden)) and can_hide)
            if saved.get("width"):
                header.resizeSection(index, int(saved["width"]))
        order = columns.get("_order")
        if isinstance(order, list) and sorted(order) == sorted(COLUMN_KEYS):
            for visual, key in enumerate(order):
                header.moveSection(header.visualIndex(COLUMN_KEYS.index(key)), visual)

    def _splitters(self):
        return {"vertical": self.vertical, "columns": self.columns, "request": self.request_split,
                "response": self.response_split}

    def save_state(self):
        self.prefs.set(GEOMETRY_PREF, [self.width(), self.height()])
        self.prefs.set(SPLITTERS_PREF, {k: s.sizes() for k, s in self._splitters().items()})
        header = self.tree.header()
        columns = {key: {"hidden": self.tree.isColumnHidden(i), "width": header.sectionSize(i)}
                   for i, key in enumerate(COLUMN_KEYS)}
        columns["_order"] = [COLUMN_KEYS[header.logicalIndex(v)] for v in range(len(COLUMN_KEYS))]
        self.prefs.set(COLUMNS_PREF, columns)

    def _column_menu(self, pos):
        """The column picker (all but State)."""
        menu = QMenu(self)
        for index, (_key, label, _hidden, can_hide) in enumerate(COLUMNS):
            if not can_hide:
                continue
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(not self.tree.isColumnHidden(index))
            action.toggled.connect(lambda on, i=index: self.tree.setColumnHidden(i, not on))
        menu.exec(self.tree.header().mapToGlobal(pos))

    def closeEvent(self, event):
        self.save_state()
        self._disconnect()
        if self.ruleset_dialog is not None:
            self.ruleset_dialog.close()
        super().closeEvent(event)

    def _disconnect(self):
        if self.inspector is None:
            return
        for signal, slot in ((self.inspector.rows_changed, self.rebuild),
                             (self.inspector.pair_changed, self.on_pair_changed),
                             (self.inspector.break_request, self.on_break_request),
                             (self.inspector.break_response, self.on_break_response)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        try:
            self.inspector.listening_changed.disconnect()
        except (RuntimeError, TypeError):
            pass
        self.inspector.remove_ui_observer()
        self.inspector = None

    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        if obj is self.tree and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.submit_held()
                return True
        return super().eventFilter(obj, event)

    def do_element_enabling(self):
        if self.inspector is None:
            return
        listening = self.inspector.is_listening
        self.action_break_request.setChecked(self.inspector.break_on_request)
        self.action_break_response.setChecked(self.inspector.break_on_response)
        if hasattr(self, "menu_break_request"):
            self.menu_break_request.setChecked(self.inspector.break_on_request)
            self.menu_break_response.setChecked(self.inspector.break_on_response)
            self.menu_start.setEnabled(not listening)
            self.menu_stop.setEnabled(listening)
        if listening:
            self.action_start.setText("Stop Proxy")
            self.action_start.setIcon(_icon("http_inspector_stop.png"))
            self.action_start.setToolTip("Stop the HTTP Inspector Proxy")
            color = _skin_color(".box-state-error", "background-color", "#ff4744")
            self.setWindowTitle(f"HTTP Inspector: Listening on localhost:{self.inspector.port}")
        else:
            self.action_start.setText("Start Proxy")
            self.action_start.setIcon(_icon("http_inspector_start.png"))
            self.action_start.setToolTip("Start the HTTP Inspector Proxy")
            color = _skin_color(".box-state-ok", "background-color", "#a6b25b")
            self.setWindowTitle("HTTP Inspector: Stopped")
        if self.start_button is not None:
            self.start_button.setStyleSheet(
                f"QToolButton {{ color: #ffffff; background-color: {QColor(color).name()}; "
                "border-radius: 2px; padding: 2px 6px; }")

    # The proxy's commands -------------------------------------------------------------

    def start_stop(self):
        if self.inspector.is_listening:
            self.inspector.stop_listener()
        else:
            ok, error = self.inspector.start_listener()
            if not ok:
                from qtedit import dialogs
                dialogs.alert(self.prefs, "Could not start listening", text=error,
                              title="HTTP Inspector Error", parent=self)
        self.do_element_enabling()

    def toggle_break_on_request(self):
        self.inspector.break_on_request = not self.inspector.break_on_request
        self.do_element_enabling()

    def toggle_break_on_response(self):
        self.inspector.break_on_response = not self.inspector.break_on_response
        self.do_element_enabling()

    def clear_history(self):
        self.inspector.clear()
        self.select_pair(None)

    def show_ruleset(self):
        if self.ruleset_dialog is None:
            self.ruleset_dialog = RulesetDialog(self.inspector, self.prefs, self)
            self.ruleset_dialog.finished.connect(lambda _r: setattr(self, "ruleset_dialog", None))
        self.ruleset_dialog.show()
        self.ruleset_dialog.raise_()
        self.ruleset_dialog.activateWindow()
        return self.ruleset_dialog

    # The list ---------------------------------------------------------------------

    def rebuild(self):
        """notifyRowsChanged: the rows again, keeping the selection."""
        if self.inspector is None:
            return
        current = self.current
        pairs = list(self.inspector.pairs)
        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            self._items = {}
            for pair in pairs:
                item = QTreeWidgetItem()
                item.setData(0, Qt.ItemDataRole.UserRole, pair)
                self._fill_item(item, pair)
                self.tree.addTopLevelItem(item)
                self._items[pair] = item
            item = self._items.get(current)
            if item is not None:
                self.tree.setCurrentItem(item)
        finally:
            self.tree.blockSignals(False)
        if current is not None and current not in self._items:
            self.select_pair(None)

    def _fill_item(self, item, pair):
        for index, key in enumerate(COLUMN_KEYS):
            if key == "flags":
                item.setText(index, "")
                if pair.flags & hi.FLAGS_BREAK_REQUEST:
                    item.setIcon(index, _icon("http_inspector_break_request.png"))
                elif pair.flags & hi.FLAGS_BREAK_RESPONSE:
                    item.setIcon(index, _icon("http_inspector_break_response.png"))
                else:
                    item.setIcon(index, QIcon())
            else:
                item.setText(index, pair.text(key))

    def pair_for_row(self, row):
        item = self.tree.topLevelItem(row)
        return item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None

    def row_for_pair(self, pair):
        item = self._items.get(pair)
        return self.tree.indexOfTopLevelItem(item) if item is not None else -1

    def on_pair_changed(self, pair):
        """notifyProxyPairHasChanged."""
        item = self._items.get(pair)
        if item is None:
            self.rebuild()
            item = self._items.get(pair)
            if item is None:
                return
        self._fill_item(item, pair)
        if pair is self.current:
            self.select_pair(pair)
        self.tree.scrollToItem(item)

    def _select_row_for_pair(self, pair):
        item = self._items.get(pair)
        if item is None:
            self.rebuild()
            item = self._items.get(pair)
        if item is not None:
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(item)
            self.tree.blockSignals(False)
            self.tree.scrollToItem(item)
        self.current = pair

    def on_break_request(self, pair):
        self._select_row_for_pair(pair)
        self.select_pair(pair)
        self.raise_()
        self.activateWindow()

    def on_break_response(self, pair):
        self._select_row_for_pair(pair)
        self.select_pair(pair)
        self.raise_()
        self.activateWindow()

    def on_select(self):
        item = self.tree.currentItem()
        self.select_pair(item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None)

    def select_pair(self, pair):
        self.current = pair
        self.request_headers.has_pair = self.response_headers.has_pair = pair is not None
        self._update_request_ui(pair)
        self._update_response_ui(pair)

    def submit_held(self):
        """Enter in the list: submit the held request or response."""
        pair = self.current
        if pair is None:
            return
        if pair.flags & hi.FLAGS_BREAK_REQUEST:
            self.save_request()
        elif pair.flags & hi.FLAGS_BREAK_RESPONSE:
            self.save_response()

    # Request and response ---------------------------------------------------------

    def _update_buttons(self, in_break, modified, label, submit, revert, respond, box):
        """_updateReqRespUI."""
        if in_break:
            submit.setText("Submit")
            label.setText("Status: Modified, waiting to submit..." if modified else "Status: Waiting to submit...")
        else:
            submit.setText("Save")
            label.setText("Status: Modified..." if modified else "")
        if respond is not None:
            respond.setVisible(bool(in_break))
        revert.setEnabled(bool(modified))
        box.setVisible(bool(in_break or modified))

    def _update_request_modify_ui(self):
        pair = self.current
        in_break = bool(pair and pair.flags & hi.FLAGS_BREAK_REQUEST)
        modified = bool(pair and (pair.flags & hi.FLAGS_REQUEST_MODIFIED or self.request_view.modify()))
        self._update_buttons(in_break, modified, self.request_status, self.request_save, self.request_revert,
                             self.request_respond, self.request_buttons)

    def _update_response_modify_ui(self):
        pair = self.current
        in_break = bool(pair and pair.flags & hi.FLAGS_BREAK_RESPONSE)
        modified = bool(pair and (pair.flags & hi.FLAGS_RESPONSE_MODIFIED or self.response_view.modify()))
        self._update_buttons(in_break, modified, self.response_status, self.response_save, self.response_revert,
                             None, self.response_buttons)

    def _update_request_ui(self, pair):
        self._loading = True
        try:
            request = pair.request if pair is not None else None
            self.command_box.setEditText(request.method if request else "")
            self.url_box.setText(request.url if request else "")
            self.request_headers.set_rows(list(request.headers) if request else [])
            _set_view_text(self.request_view, pair.decoded_request_data() if pair else "")
            for widget in (self.command_box, self.url_box, self.request_view):
                widget.setEnabled(pair is not None)
        finally:
            self._loading = False
        self._update_request_modify_ui()

    def _update_response_ui(self, pair):
        self._loading = True
        try:
            response = pair.response if pair is not None else None
            language = ""
            text = ""
            self.response_stack.setCurrentIndex(0)
            if response is not None:
                content_type = pair.content_type.lower()
                if content_type.startswith("image/"):
                    data = response.data
                    zipped = response.headers.get("content-encoding")
                    if zipped:
                        data = hi.unzip(zipped, data)
                    image = QImage.fromData(data)
                    self.response_image.setPixmap(QPixmap.fromImage(image) if not image.isNull() else QPixmap())
                    self.response_stack.setCurrentIndex(1)
                language = response_language(content_type)
                if language:
                    text = pair.decoded_response_data()
            self.version_box.setEditText(pair.version if response else "")
            self.status_box.setText(pair.status if response else "")
            self.response_headers.set_rows(list(response.headers) if response else [])
            _set_view_text(self.response_view, text)
            if language:
                self.response_view.set_komodo_language(language)
            for widget in (self.version_box, self.status_box, self.response_view):
                widget.setEnabled(pair is not None)
        finally:
            self._loading = False
        self._update_response_modify_ui()

    def request_changed(self):
        if self._loading or self.current is None:
            return
        self.current.flags |= hi.FLAGS_REQUEST_MODIFIED
        self._update_request_modify_ui()

    def response_changed(self):
        if self._loading or self.current is None:
            return
        self.current.flags |= hi.FLAGS_RESPONSE_MODIFIED
        self._update_response_modify_ui()

    def save_request(self):
        """Save the edits; a held request goes on with them (Submit)."""
        pair = self.current
        if pair is None or pair.request is None:
            return
        pair.flags &= ~hi.FLAGS_REQUEST_MODIFIED
        held = bool(pair.flags & hi.FLAGS_BREAK_REQUEST)
        request = pair.request
        request.method = self.command_box.currentText()
        request.url = self.url_box.text()
        request.headers = hi.Headers(self.request_headers.rows())
        if self.request_view.modify():
            pair.set_decoded_request_data(self.request_view.getText())
        self._update_request_ui(pair)
        if held:
            self.inspector.resume(pair)

    def revert_request(self):
        pair = self.current
        if pair is None:
            return
        pair.flags &= ~hi.FLAGS_REQUEST_MODIFIED
        self._update_request_ui(pair)

    def save_response(self):
        pair = self.current
        if pair is None or pair.response is None:
            return
        pair.flags &= ~hi.FLAGS_RESPONSE_MODIFIED
        held = bool(pair.flags & hi.FLAGS_BREAK_RESPONSE)
        response = pair.response
        status = self.status_box.text().strip()
        if status != response.status:
            # The reason goes with a new status (it was the old status's).
            response.reason = hi.status_text(status) or response.reason
            response.status = status
        pair.set_version(self.version_box.currentText())
        response.headers = hi.Headers(self.response_headers.rows())
        if self.response_view.modify():
            pair.set_decoded_response_data(self.response_view.getText())
        self._update_response_ui(pair)
        if held:
            self.inspector.resume(pair)

    def revert_response(self):
        pair = self.current
        if pair is None:
            return
        pair.flags &= ~hi.FLAGS_RESPONSE_MODIFIED
        self._update_response_ui(pair)

    def respond_with_status(self, status):
        """Respond with...: the held request isn't sent; the client gets
        this status (or, for Timeout, nothing)."""
        pair = self.current
        if pair is None or not pair.flags & hi.FLAGS_BREAK:
            return
        pair.forced_response_status = status
        self.inspector.resume(pair)

    def _edit_header(self, tree, changed):
        row = tree.current_row()
        if row < 0:
            return
        name, value = tree.rows()[row]
        result = edit_header(self, self.prefs, name, value)
        if result is not None:
            tree.set_row(row, *result)
            changed()

    def _add_header(self, tree, name, changed):
        result = edit_header(self, self.prefs, name, "")
        if result is not None:
            tree.add_row(*result)
            changed()


# The rules -------------------------------------------------------------------------

REQUIREMENT_CHOICES = [("URL", hi.RULE_ON_URL), ("Method", hi.RULE_ON_METHOD), ("Status", hi.RULE_ON_STATUS),
                       ("Version", hi.RULE_ON_VERSION), ("Header", hi.RULE_ON_HEADER), ("Data", hi.RULE_ON_DATA),
                       ("Client IP", hi.RULE_ON_CLIENT_IP_ADDRESS)]
MATCH_CHOICES = [("contains", hi.MATCH_USING_STRING), ("regex", hi.MATCH_USING_REGEX)]
ACTION_CHOICES = [("Break", hi.ACTION_BREAK), ("Delay", hi.ACTION_DELAY), ("Timeout", hi.ACTION_TIMEOUT),
                  ("Modify Field", hi.ACTION_MODIFY_FIELD), ("Set Header", hi.ACTION_SET_HEADER),
                  ("Remove Header", hi.ACTION_REMOVE_HEADER)]
DELAY_CHOICES = [("literal", hi.ACTION_FLAG_LITERAL), ("random", hi.ACTION_FLAG_RANDOM)]
FIELD_CHOICES = [("Method", hi.ACTION_FLAG_METHOD), ("URL", hi.ACTION_FLAG_URL),
                 ("Client IP", hi.ACTION_FLAG_CLIENT_IP), ("Status", hi.ACTION_FLAG_STATUS),
                 ("Data", hi.ACTION_FLAG_DATA)]


def _choice_box(choices, value=None):
    box = QComboBox()
    for label, data in choices:
        box.addItem(label, data)
    if value is not None:
        _set_choice(box, value)
    return box


def _set_choice(box, value):
    index = box.findData(value)
    if index >= 0:
        box.setCurrentIndex(index)


class _Row(QWidget):
    """A row with + and - (the bindings' buttonsBox)."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.layout_ = QHBoxLayout(self)
        self.layout_.setContentsMargins(2, 2, 2, 2)
        self.add_button = QPushButton("+")
        self.remove_button = QPushButton("-")
        for button in (self.add_button, self.remove_button):
            button.setFixedWidth(28)
        self.add_button.clicked.connect(lambda: owner.add_row(after=self))
        self.remove_button.clicked.connect(lambda: owner.remove_row(self))

    def finish(self):
        self.layout_.addStretch(1)
        self.layout_.addWidget(self.add_button)
        self.layout_.addWidget(self.remove_button)


class RequirementRow(_Row):
    """httpInspector_ruleMatch."""

    def __init__(self, owner, requirement=None):
        super().__init__(owner)
        requirement = requirement or hi.RuleRequirement()
        self.type_box = _choice_box(REQUIREMENT_CHOICES, requirement.type)
        self.field_box = QLineEdit(requirement.field)
        self.field_box.setPlaceholderText("Header name")
        self.match_box = _choice_box(MATCH_CHOICES, requirement.match_type)
        self.value_box = QLineEdit(requirement.value)
        self.layout_.addWidget(self.type_box)
        self.layout_.addWidget(self.field_box, 2)
        self.layout_.addWidget(self.match_box)
        self.layout_.addWidget(self.value_box, 2)
        self.finish()
        self.type_box.currentIndexChanged.connect(lambda _i: self.update_ui())
        self.update_ui()

    def update_ui(self):
        self.field_box.setVisible(self.type_box.currentData() == hi.RULE_ON_HEADER)

    def value(self):
        return hi.RuleRequirement(self.type_box.currentData(), self.match_box.currentData(),
                                  self.field_box.text() if self.type_box.currentData() == hi.RULE_ON_HEADER else "",
                                  self.value_box.text())


class ActionRow(_Row):
    """httpInspector_ruleAction."""

    def __init__(self, owner, action=None):
        super().__init__(owner)
        action = action or hi.RuleAction()
        self.type_box = _choice_box(ACTION_CHOICES, action.type)
        self.delay_box = _choice_box(DELAY_CHOICES, action.flags if action.type == hi.ACTION_DELAY else None)
        self.field_box = _choice_box(FIELD_CHOICES, action.flags if action.type == hi.ACTION_MODIFY_FIELD else None)
        self.label1 = QLabel()
        self.value1 = QLineEdit(action.value1)
        self.label2 = QLabel()
        self.value2 = QLineEdit(action.value2)
        for widget in (self.type_box, self.delay_box, self.field_box, self.label1):
            self.layout_.addWidget(widget)
        self.layout_.addWidget(self.value1, 2)
        self.layout_.addWidget(self.label2)
        self.layout_.addWidget(self.value2, 2)
        self.finish()
        self.type_box.currentIndexChanged.connect(lambda _i: self.update_ui())
        self.delay_box.currentIndexChanged.connect(lambda _i: self.update_ui())
        self.update_ui()

    def update_ui(self):
        kind = self.type_box.currentData()
        show = {"delay": False, "field": False, "1": None, "2": None}
        if kind == hi.ACTION_DELAY:
            show["delay"] = True
            if self.delay_box.currentData() == hi.ACTION_FLAG_LITERAL:
                show["1"] = "Value (ms):"
            else:
                show["1"], show["2"] = "Between (ms):", "and:"
        elif kind == hi.ACTION_MODIFY_FIELD:
            show["field"] = True
            show["1"] = "Value:"
        elif kind == hi.ACTION_SET_HEADER:
            show["1"], show["2"] = "Name:", "Value:"
        elif kind == hi.ACTION_REMOVE_HEADER:
            show["1"] = "Name:"
        self.delay_box.setVisible(show["delay"])
        self.field_box.setVisible(show["field"])
        for label, box, text in ((self.label1, self.value1, show["1"]), (self.label2, self.value2, show["2"])):
            label.setVisible(text is not None)
            box.setVisible(text is not None)
            label.setText(text or "")

    def value(self):
        kind = self.type_box.currentData()
        flags = 0
        if kind == hi.ACTION_DELAY:
            flags = self.delay_box.currentData()
        elif kind == hi.ACTION_MODIFY_FIELD:
            flags = self.field_box.currentData()
        value1 = self.value1.text() if self.value1.isVisibleTo(self) else ""
        value2 = self.value2.text() if self.value2.isVisibleTo(self) else ""
        return hi.RuleAction(kind, flags, value1, value2)


class _RowList(QWidget):
    """A richlistbox of rows, never fewer than one."""

    def __init__(self, make_row):
        super().__init__()
        self.make_row = make_row
        self.rows = []
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(0)
        self.box.addStretch(1)

    def add_row(self, value=None, after=None):
        row = self.make_row(self, value)
        index = self.rows.index(after) + 1 if after in self.rows else len(self.rows)
        self.rows.insert(index, row)
        self.box.insertWidget(index, row)
        self._enable()
        return row

    def remove_row(self, row):
        if len(self.rows) <= 1 or row not in self.rows:
            return
        self.rows.remove(row)
        row.setParent(None)
        row.deleteLater()
        self._enable()

    def _enable(self):
        for row in self.rows:
            row.remove_button.setEnabled(len(self.rows) > 1)

    def values(self):
        return [row.value() for row in self.rows]


class RuleDialog(QDialog):
    """httpInspectorRuleDialog.xul: one rule. The rule changes only on Save."""

    def __init__(self, rule, prefs=None, parent=None):
        super().__init__(parent)
        self.setObjectName("komodo_httpInspector_ruleDialog")
        self.setWindowTitle("HTTP Inspector Rule")
        self.rule = rule
        self.prefs = prefs if prefs is not None else get_global_prefs()
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name_box = QLineEdit(rule.name)
        self.name_box.setObjectName("httpInspectorRule_textboxName")
        form.addRow("Rule Name:", self.name_box)
        self.type_box = _choice_box([("Request message", hi.TYPE_REQUEST), ("Response message", hi.TYPE_RESPONSE),
                                     ("Both request and response messages", hi.TYPE_REQUEST_RESPONSE)], rule.type)
        self.type_box.setObjectName("httpInspectorRule_menulistRuleType")
        form.addRow("Rule Type:", self.type_box)
        layout.addLayout(form)
        match = QHBoxLayout()
        self.match_all = QRadioButton("Match on all of the following")
        self.match_any = QRadioButton("Match on any of the following")
        group = QButtonGroup(self)
        group.addButton(self.match_all)
        group.addButton(self.match_any)
        (self.match_any if rule.match_any else self.match_all).setChecked(True)
        match.addWidget(self.match_all)
        match.addWidget(self.match_any)
        match.addStretch(1)
        layout.addLayout(match)
        self.requirements = _RowList(lambda owner, value: RequirementRow(owner, value))
        for requirement in rule.requirements or [None]:
            self.requirements.add_row(requirement)
        layout.addWidget(self._scroll(self.requirements), 1)
        layout.addWidget(QLabel("Action to perform:"))
        self.actions = _RowList(lambda owner, value: ActionRow(owner, value))
        for action in rule.actions or [None]:
            self.actions.add_row(action)
        layout.addWidget(self._scroll(self.actions), 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        save, cancel = QPushButton("Save"), QPushButton("Cancel")
        save.setDefault(True)
        save.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        geometry = self.prefs.get(RULE_GEOMETRY_PREF, None)
        self.resize(*(geometry if isinstance(geometry, list) and len(geometry) == 2 else (640, 480)))

    @staticmethod
    def _scroll(widget):
        scroll = QScrollArea()
        scroll.setWidget(widget)
        scroll.setWidgetResizable(True)
        return scroll

    def result_rule(self):
        """The rule as the dialog shows it (saveToRule)."""
        return hi.Rule(self.name_box.text(), self.type_box.currentData(), self.match_any.isChecked(),
                       self.rule.enabled, self.requirements.values(), self.actions.values())

    def done(self, result):
        self.prefs.set(RULE_GEOMETRY_PREF, [self.width(), self.height()])
        super().done(result)


def edit_rule(rule, prefs=None, parent=None):
    """The edited copy of the rule, or None when cancelled."""
    dialog = RuleDialog(rule, prefs, parent)
    try:
        if dialog.exec() == QDialog.DialogCode.Accepted:
            return dialog.result_rule()
        return None
    finally:
        dialog.deleteLater()


class RulesetDialog(QDialog):
    """httpInspectorRuleset.xul: the rules in their order."""

    def __init__(self, inspector, prefs=None, parent=None):
        super().__init__(parent)
        self.setObjectName("komodo_httpInspector_ruleset")
        self.setWindowTitle("HTTP Inspector Rules")
        self.setModal(False)
        self.inspector = inspector
        self.prefs = prefs if prefs is not None else get_global_prefs()
        self.ruleset = [r.copy() for r in inspector.ruleset]
        self.modified = False
        layout = QHBoxLayout(self)
        self.tree = QTreeWidget()
        self.tree.setObjectName("httpInspectorRuleset_mainTree")
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Rule name", "Type", "Description", "Enabled"])
        self.tree.setRootIsDecorated(False)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setStretchLastSection(False)
        self.tree.itemDoubleClicked.connect(lambda item, column: column != 3 and self.edit_rule())
        self.tree.itemChanged.connect(self._item_changed)
        layout.addWidget(self.tree, 1)
        buttons = QVBoxLayout()
        self.buttons = {}
        for key, label, slot in (("new", "New...", self.new_rule), ("edit", "Edit...", self.edit_rule),
                                 ("delete", "Delete", self.delete_rule), (None, None, None),
                                 ("up", "Move Up", self.move_rule_up), ("down", "Move Down", self.move_rule_down)):
            if key is None:
                buttons.addSpacing(12)
                continue
            button = QPushButton(label)
            button.clicked.connect(slot)
            buttons.addWidget(button)
            self.buttons[key] = button
        buttons.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        geometry = self.prefs.get(RULESET_GEOMETRY_PREF, None)
        self.resize(*(geometry if isinstance(geometry, list) and len(geometry) == 2 else (640, 480)))
        self.fill()

    def fill(self, select=None):
        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            for rule in self.ruleset:
                item = QTreeWidgetItem([rule.name, hi.RULE_TYPE_TEXT.get(rule.type, "Unknown type"),
                                        rule.rule_text(), ""])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(3, Qt.CheckState.Checked if rule.enabled else Qt.CheckState.Unchecked)
                item.setToolTip(2, rule.rule_text())
                self.tree.addTopLevelItem(item)
            if select is not None and 0 <= select < len(self.ruleset):
                self.tree.setCurrentItem(self.tree.topLevelItem(select))
        finally:
            self.tree.blockSignals(False)

    def _item_changed(self, item, column):
        if column != 3:
            return
        row = self.tree.indexOfTopLevelItem(item)
        if 0 <= row < len(self.ruleset):
            self.ruleset[row].enabled = item.checkState(3) == Qt.CheckState.Checked
            self.modified = True

    def current_row(self):
        item = self.tree.currentItem()
        return self.tree.indexOfTopLevelItem(item) if item is not None else -1

    def save(self, select=None):
        self.inspector.set_ruleset([r.copy() for r in self.ruleset])
        self.modified = False
        self.fill(select)

    def new_rule(self):
        rule = edit_rule(hi.Rule(enabled=True), self.prefs, self)
        if rule is not None:
            self.ruleset.append(rule)
            self.save(len(self.ruleset) - 1)

    def edit_rule(self):
        row = self.current_row()
        if 0 <= row < len(self.ruleset):
            rule = edit_rule(self.ruleset[row], self.prefs, self)
            if rule is not None:
                self.ruleset[row] = rule
                self.save(row)

    def delete_rule(self):
        row = self.current_row()
        if 0 <= row < len(self.ruleset):
            del self.ruleset[row]
            self.save(min(row, len(self.ruleset) - 1))

    def move_rule_up(self):
        row = self.current_row()
        if 0 < row < len(self.ruleset):
            self.ruleset.insert(row - 1, self.ruleset.pop(row))
            self.save(row - 1)

    def move_rule_down(self):
        row = self.current_row()
        if 0 <= row < len(self.ruleset) - 1:
            self.ruleset.insert(row + 1, self.ruleset.pop(row))
            self.save(row + 1)

    def done(self, result):
        if self.modified:
            self.save()
        self.prefs.set(RULESET_GEOMETRY_PREF, [self.width(), self.height()])
        super().done(result)

    def closeEvent(self, event):
        if self.modified:
            self.save()
        self.prefs.set(RULESET_GEOMETRY_PREF, [self.width(), self.height()])
        super().closeEvent(event)


_window = None


def open_http_inspector(main_window=None, prefs=None):
    """ko.httpinspector.open: the window, brought to the front if open."""
    global _window
    if _window is not None:
        _window.show()
        _window.raise_()
        _window.activateWindow()
        return _window
    open_preferences = getattr(main_window, "open_preferences", None)
    window = HttpInspectorWindow(prefs=prefs, open_preferences=open_preferences)
    _window = window

    def forget(*_args):
        global _window
        if _window is window:
            _window = None
    window.destroyed.connect(forget)
    window.show()
    return window


def current_window():
    return _window
