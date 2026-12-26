"""Komodo's main toolbar, komodo.p.xul's #main-toolboxrow-wrapper: the
standard buttons on the left (#main-toolboxrow), the notification box in
the middle (#middle-toolboxrow) and the macro and workspace buttons on the
right (#second-toolboxrow), each set in toolbaritem groups.

Komodo persists each group's and button's kohidden attribute and the
toolbar mode in the window's localstore; qtedit keeps them in prefs.
View > Toolbars > Customize (customize.py) edits them."""

from dataclasses import dataclass, field
from typing import List, Optional

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMenu, QSizePolicy, QSpacerItem, QToolBar, QToolButton, QWidget,
)

from qtedit import icons
from qtedit.menus import reset_hover, track_hover
from qtedit.skin.css import komodo_stylesheet

HIDDEN_PREF = "ui.toolbar.kohidden"  # {element id: bool}
MODE_PREF = "ui.toolbar.mode"  # "icons", "text" or "full"
NOTIFICATION_PREF = "ui.toolbar.notificationShowing"  # #middle-toolboxrow
CLASSIC_PREF = "ui.classic.toolbar"
# #main-toolboxrow, #second-toolboxrow { width: calc(50vw - 270px) } outside
# the classic toolbar; what doesn't fit goes into the overflow menu
# (bindings/toolbar.xml#toolboxrow-overflow).
ROW_WIDTH_OFFSET = 270
# Measured in Komodo 12.10 (icons mode): a button is its 16px glyph with
# 5px padding; #historyRecentLocations is 12px wide without left padding;
# the menu-vertical tab picker is a full button; the overflow button 23px.
BUTTON_SIZE = 26
NARROW_WIDTHS = {"historyRecentLocations": 18}
OVERFLOW_WIDTH = 23
OVERFLOW_GLYPH = ".overflow-toolbarbutton > .toolbarbutton-text:before"
MODES = [("Icons", "icons"), ("Text", "text"), ("Icons & Text", "full")]


@dataclass
class Button:
    id: str
    command: Optional[str]
    glyph: str  # the CSS rule whose `content` is the icon
    label: str
    tooltip: str
    hidden: bool = False  # the default kohidden
    kind: str = "button"  # "checkbox", "menu" or "menu-button" (a command and a menu)


@dataclass
class Group:
    id: str
    buttons: List[Button] = field(default_factory=list)
    hidden: bool = False


# komodo.p.xul, with the labels and tooltips of komodo.dtd.
LEFT = [
    Group("standard-toolbaritem1", [
        Button("historyBackButton", "cmd_historyBack", ".history-back-icon:before",
               "Back", "Go back one location"),
        Button("historyForwardButton", "cmd_historyForward", ".history-forward-icon:before",
               "Forward", "Go forward one location"),
        Button("historyRecentLocations", None, None, "", "Recent locations", kind="menu"),
        Button("undoButton", "cmd_undo", ".native-undo-icon:before", "Undo", "Undo Last Action"),
        Button("redoButton", "cmd_redo", ".native-redo-icon:before", "Redo", "Redo Last Action"),
    ]),
    Group("standard-toolbaritem2", [
        Button("newTabButton", "cmd_newTab", ".newtab-icon:before", "New Tab...", "New Tab",
               hidden=True),
        Button("newButton", "cmd_new", ".native-new-file-icon:before", "New",
               "New File Using Default Language"),
        Button("openButton", "cmd_open", ".native_open_icon:before", "Open", "Open File"),
        Button("saveButton", "cmd_save", ".native-save-icon:before", "Save File", "Save File"),
        Button("saveAllButton", "cmd_saveAll", ".save-all-buffers-icon:before", "Save All",
               "Save All Files", hidden=True),
    ]),
    Group("standard-toolbaritem3", [
        Button("cutButton", "cmd_cut", ".native-cut-icon:before", "Cut", "Cut", hidden=True),
        Button("copyButton", "cmd_copy", ".native-copy-icon:before", "Copy", "Copy", hidden=True),
        Button("pasteButton", "cmd_paste", ".native-paste-icon:before", "Paste", "Paste", hidden=True),
    ]),
    Group("standard-toolbaritem4", [
        Button("printButton", "cmd_print", ".native-print-icon:before", "Print", "Print", hidden=True),
        Button("helpButton", "cmd_helpHelp", ".help-icon:before", "Help", "Help", hidden=True),
    ]),
    # Komodo IDE's debugging buttons (the .debug-*-icon classes).
    Group("debug-toolbaritem1", [
        Button("debugGoButton", "cmd_dbgGo", ".debug-continue-icon:before", "Go/Continue",
               "Start or continue debugging"),
        Button("debugBreakButton", "cmd_dbgBreakNow", ".debug-break-icon:before", "Break Now",
               "Break now"),
        Button("debugStopButton", "cmd_dbgStop", ".debug-stop-icon:before", "Stop", "Stop debugging"),
        Button("debugStepInButton", "cmd_dbgStepIn", ".debug-stepin-icon:before", "Step In", "Step in"),
        Button("debugStepOverButton", "cmd_dbgStepOver", ".debug-stepover-icon:before", "Step Over",
               "Step over"),
        Button("debugStepOutButton", "cmd_dbgStepOut", ".debug-stepout-icon:before", "Step Out",
               "Step out"),
    ]),
    # Komodo IDE's #side-bottom-toolbar (#if WITH_RX, debugger/overlay.p.xul).
    Group("toolsToolbarGroup", [
        # The Unit Testing add-on's button, prepended (unittest/bootstrap.js).
        Button("unittest", "cmd_openUnittestDialog", ".icon-lab:before", "Unit Testing",
               "Open Unit Testing Dialog"),
        Button("buttonInteractiveShell", "cmd_startInteractiveShell", ".ishell-icon > .box-inherit:before",
               "Shell", "Start an Interactive Shell", kind="menu-button"),
        # modules/profiler/content/profiler-overlay.xul (insertafter="buttonInteractiveShell").
        Button("buttonCodeProfiler", "cmd_openProfiler", ".profiler-icon > .box-inherit:before",
               "Code Profiler", "Open Code Profiler interface", kind="menu-button"),
        Button("buttonRxToolkit", "cmd_toolsRx", ".rx-icon:before", "Rx", "Rx Toolkit"),
        # modules/httpinspector/content/overlay.xul.
        Button("httpInspectorButton", "cmd_httpInspector", ".http-inspector:before", "HTTP Inspector",
               "HTTP Inspector"),
        # The DevDocs add-on's button, appended (modules/devdocs).
        Button("openDocs", "cmd_doc_open_current", ".docs-icon:before", "Open devdocs.io", "Open devdocs.io"),
    ]),
]
RIGHT = [
    Group("macro-toolbaritem1", [
        Button("macroNew", "cmd_macroNew", ".macro-new-icon:before", "New Userscript",
               "Write new Userscript to save to Toolbox", hidden=True),
        Button("macroRecord", "cmd_startMacroMode", ".macro-record-icon:before", "Record",
               "Record Macro"),
        Button("macroPause", "cmd_pauseMacroMode", ".macro-pause-icon:before", "Pause",
               "Pause Macro Recording", hidden=True),
        Button("macroStop", "cmd_stopMacroMode", ".macro-stop-icon:before", "Stop",
               "Stop Recording Macro"),
        Button("macroPlay", "cmd_executeLastMacro", ".macro-play-icon:before", "Run Last",
               "Play Last Macro"),
        Button("macroSave", "cmd_saveMacroToToolbox", ".macro-save-icon:before", "Save",
               "Save Macro to Toolbox as Userscript"),
    ]),
    Group("workspace-toolbaritem1", [
        Button("toggleLeftPane", "cmd_viewLeftPane", "#toggleLeftPane:before", "Toggle Left",
               "Show/Hide Left Pane", kind="checkbox"),
        Button("toggleBottomPane", "cmd_viewBottomPane", "#toggleBottomPane:before",
               "Toggle Bottom", "Show/Hide Bottom Pane", kind="checkbox"),
        Button("toggleRightPane", "cmd_viewRightPane", "#toggleRightPane:before", "Toggle Right",
               "Show/Hide Right Pane", kind="checkbox"),
        # Its menu-vertical binding shows only the dropmarker.
        Button("tabPicker", None, None, "Show Tab", "Show Specific Sidebar/Tab", kind="menu"),
    ]),
]
ROWS = [("main-toolboxrow", "Toolbar - Left", LEFT), ("second-toolboxrow", "Toolbar - Right", RIGHT)]

# The skin's colours (#toolbox_main, its toolbaritems and buttons).
_SELECTOR = "#komodo_main #toolbox_main"


def _css(selector, prop, default):
    return komodo_stylesheet().value(f"{_SELECTOR} {selector}", prop, default)


def is_hidden(prefs, element):
    """The element's kohidden, from prefs or else its default."""
    return (prefs.get(HIDDEN_PREF) or {}).get(element.id, element.hidden)


def group_hidden(prefs, group):
    """updateToolbarViewState: a group shows if it is not hidden and any
    of its buttons is not."""
    return is_hidden(prefs, group) or all(is_hidden(prefs, b) for b in group.buttons)


def set_hidden(prefs, element_id, hidden):
    state = dict(prefs.get(HIDDEN_PREF) or {})
    state[element_id] = hidden
    prefs.set(HIDDEN_PREF, state)


def mode(prefs):
    value = prefs.get(MODE_PREF) or "icons"
    return value if value in dict((v, k) for k, v in MODES) else "icons"


# #komodo_main #toolbox_main toolbarbutton { font-size: 16px !important }
# ("Force 16px icons"), dropmarkers included.
GLYPH_PX = 16


def icon_for(button, size=16):
    """The button's IcoMoon glyph, white like the skin draws it."""
    css = komodo_stylesheet()
    if button.kind == "menu" and button.glyph is None:
        return icons.glyph(icons.css_glyph(css.value("dropmarker:before", "content")), 16,
                           QColor("#ffffff"), font_px=GLYPH_PX)
    content = css.value(button.glyph, "content")
    if not content:
        return icons.glyph(" ", size)
    return icons.glyph(icons.css_glyph(content), size, QColor(css.value(button.glyph, "color", "#ffffff")),
                       font_px=GLYPH_PX)


class NotificationBox(QFrame):
    """#notification-widget: a white box in the middle of the toolbar.
    Without a notification it shows its default text (#notification-
    widget-default); notify.Notifier shows its "widget" notifications in
    it (#tpl-notify-widget: icon, text in the priority's color, undo, the
    menu). The notification icon at the end toggles the Notifications
    widget."""

    clicked = Signal()
    notifications_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("notification-widget-textbox")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 8, 0)
        layout.setSpacing(0)
        self.icon = QLabel()
        self.icon.hide()
        self.label = QLabel("")
        self.label.setObjectName("notification-widget-text")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.undo_button = self._button("undo")
        self.menu_button = self._button("menu > .box-inherit")
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.notifications_button = self._button("notification-icon")
        self.notifications_button.setToolTip("Notifications")
        self.notifications_button.clicked.connect(self.notifications_requested)
        layout.addWidget(self.icon)
        layout.addWidget(self.label, 1)
        for button in (self.undo_button, self.menu_button, self.notifications_button):
            layout.addWidget(button)
        self.undo_button.hide()
        self.menu_button.hide()
        self.setFixedHeight(32)
        self.setMinimumWidth(120)
        textbox = "#notification-widget #notification-widget-textbox"
        label = f'#komodo_main {textbox} label[anonid="notification-widget-text"]'
        self._color = _css(label, "color", "#28282e")
        self._font_px = self._rem_px(_css(label, "font-size", "1.2rem"), 14)
        self._small_px = self._rem_px(_css(label + ".small", "font-size", "0.9rem"), 11)
        self.setStyleSheet(
            f"QFrame#notification-widget-textbox {{ background: {_css(textbox, 'background', '#ffffff')};"
            f" border-radius: {_css(textbox, 'border-radius', '2px')}; }}"
            " QToolButton { background: transparent; border: 0; padding: 0; margin: 0 2px; }"
            " QToolButton::menu-indicator { image: none; width: 0; }")
        self._notif = None
        self._on_click = None
        self._set_label_style(self._color, self._font_px)
        self._set_icon_color(self._color)

    @staticmethod
    def _rem_px(size, default):
        from qtedit.skin import qss
        return round(float(size[:-3]) * qss.rem_px()) if size.endswith("rem") else default

    def _button(self, selector):
        button = QToolButton(self)
        button.setObjectName(selector.split()[0])
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button._glyph = icons.css_glyph(
            _css(f"#notification-widget-textbox button.{selector}:before", "content", '"?"'))
        return button

    def _set_icon_color(self, color):
        for button in (self.undo_button, self.menu_button, self.notifications_button):
            button.setIcon(icons.glyph(button._glyph, 16, QColor(color)))

    def _set_label_style(self, color, font_px):
        self.label.setStyleSheet(f"color: {color}; background: transparent; font-size: {font_px}px;"
                                 " margin: 0 8px;")

    _default_text = ""

    def set_default_text(self, text):
        """#notification-widget-default-text: shown while there is no
        notification (Commando sets "Go to Anything")."""
        self._default_text = text
        if self._notif is None:
            self.label.setText(text)
        self.label.setCursor(Qt.CursorShape.IBeamCursor)

    def show_notification(self, notif, menu=None, on_click=None):
        """#tpl-notify-widget for a notify._Notif."""
        from qtedit import notify
        from qtedit.skin.css import load_colors
        self._notif = notif
        self._on_click = on_click if notif.command else None
        color = notify.priority_color(notif.priority, load_colors()) or self._color
        self._set_label_style(color, self._small_px)
        self._set_icon_color(color)
        self.label.setText(notif.message)
        self.label.setToolTip(notif.message)
        self.label.setCursor(Qt.CursorShape.PointingHandCursor if notif.command
                             else Qt.CursorShape.ArrowCursor)
        if notif.icon:
            self.icon.setPixmap(icons.ko_svg(*notif.icon, 16, color).pixmap(16, 16))
        self.icon.setVisible(bool(notif.icon))
        self.undo_button.setVisible(bool(notif.undo))
        if notif.undo:
            try:
                self.undo_button.clicked.disconnect()
            except (RuntimeError, TypeError):
                pass
            self.undo_button.clicked.connect(notif.undo)
        self.menu_button.setMenu(menu)
        self.menu_button.setVisible(menu is not None)

    def clear_notification(self):
        self._notif = None
        self._on_click = None
        self._set_label_style(self._color, self._font_px)
        self._set_icon_color(self._color)
        self.label.setText(self._default_text)
        self.label.setToolTip("")
        self.label.setCursor(Qt.CursorShape.IBeamCursor)
        self.icon.hide()
        self.undo_button.hide()
        self.menu_button.hide()
        self.menu_button.setMenu(None)

    def notification(self):
        return self._notif

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self._notif is None:
                self.clicked.emit()
            elif self._on_click is not None:
                self._on_click()
            event.accept()
            return
        super().mousePressEvent(event)


def add_button(button, before=None, after=None):
    """ko/button register: a button in the group of the button `before`
    or `after` names (else the workspace group, before the pane
    toggles). Returns the group; the toolbars then need button_added."""
    anchor = before or after
    for _row_id, _title, groups in ROWS:
        for group in groups:
            ids = [b.id for b in group.buttons]
            if anchor in ids:
                group.buttons.insert(ids.index(anchor) + (1 if after and not before else 0), button)
                return group
    group = RIGHT[-1]
    group.buttons.insert(0, button)
    return group


def find_button(button_id):
    """(group, button) or None."""
    for _row_id, _title, groups in ROWS:
        for group in groups:
            for button in group.buttons:
                if button.id == button_id:
                    return group, button
    return None


def remove_button(button_id):
    for _row_id, _title, groups in ROWS:
        for group in groups:
            for button in group.buttons:
                if button.id == button_id:
                    group.buttons.remove(button)
                    return True
    return False


@dataclass
class DynamicButton:
    """ko/dynamic-button register's options. command is a command id or
    a callable; menuitems returns a list of menu items, each a dict with
    label, command (a callable without arguments or a command id), and
    optionally acceltext, tooltip and enabled, or None for a separator.
    is_enabled decides whether the button shows at all; state returns
    (counter, state), counter None for no badge and state "ok", "error",
    "warning" or "info". The callables get the main window: every window
    shows the button. menuitems_initialize (Komodo IDE) are the items
    the "Add .." button offers while is_enabled says no (Initialize a
    package.json, a new publishing configuration). A menu item with
    "items" is a submenu, "icon" its .icon-<name>, "shown" and "hidden"
    callables for its popupshown/popuphiding. An item with "checked"
    is a checkbox (type="checkbox"); "hovered" and "unhovered" are its
    onmouseover/onmouseout."""
    id: str
    label: str
    tooltip: str = ""
    icon: str = "question4"
    command: object = None
    menuitems: object = None
    is_enabled: object = None
    state: object = None
    group: str = "default"
    group_ordinal: int = 1000
    ordinal: int = 0
    menuitems_initialize: object = None


# #side-top-toolbar's buttons, in registration order.
DYNAMIC: List[DynamicButton] = []
_dynamic_listeners = []


def register_dynamic(button):
    """dynamicb.register: replaces a button of the same id."""
    unregister_dynamic(button.id, notify=False)
    DYNAMIC.append(button)
    _dynamic_changed()
    return button


def unregister_dynamic(button_id, notify=True):
    found = [b for b in DYNAMIC if b.id == button_id]
    for button in found:
        DYNAMIC.remove(button)
    if found and notify:
        _dynamic_changed()
    return bool(found)


def _dynamic_changed():
    for listener in list(_dynamic_listeners):
        listener()


ADD_BUTTON_ID = "dynamic-button-add"


def available_to_add(window):
    """getAvailableToAdd: a submenu per button that is hidden (is_enabled
    says no) and has menuitems_initialize."""
    available = []
    for button in DYNAMIC:
        if button.menuitems_initialize is None or button.is_enabled is None:
            continue
        try:
            if button.is_enabled(window):
                continue
        except Exception:  # a broken check: offer nothing for it
            continue
        items = button.menuitems_initialize
        items = items(window) if callable(items) else items
        if items:
            available.append({"label": button.label, "icon": button.icon, "items": list(items)})
    return available


def ensure_add_button():
    """Komodo IDE's "Add .." button, first on the side toolbar."""
    if not any(b.id == ADD_BUTTON_ID for b in DYNAMIC):
        register_dynamic(DynamicButton(ADD_BUTTON_ID, "Add ..", "Add ..", icon="plus", menuitems=available_to_add,
                                       is_enabled=lambda window: True, group="add", group_ordinal=0, ordinal=0))


def dynamic_groups():
    """[(group, [buttons])], by group ordinal then button ordinal."""
    groups = {}
    for button in DYNAMIC:
        groups.setdefault(button.group, []).append(button)
    ordered = sorted(groups.items(), key=lambda item: min(b.group_ordinal for b in item[1]))
    return [(name, sorted(buttons, key=lambda b: b.ordinal)) for name, buttons in ordered]


_COUNTER_SELECTOR = "#komodo_main #side-top-toolbar .dynamic-button{} label.toolbarbutton-counter"
_STATE_COLORS = {"ok": "#a6b25b", "error": "#ff4744", "warning": "#ff6a44", "info": "#3f8aff"}


def counter_color(state):
    """The badge colour the skin gives `.dynamic-button.<state>`."""
    css = komodo_stylesheet()
    value = css.value(_COUNTER_SELECTOR.format("." + state), "background")
    return QColor(value or css.value(_COUNTER_SELECTOR.format(""), "background")
                  or _STATE_COLORS.get(state, _STATE_COLORS["info"]))


class DynamicToolButton(QToolButton):
    """A .dynamic-button: its icon with label.toolbarbutton-counter, a
    16px round badge, over the icon's right half."""

    def __init__(self, spec, parent=None):
        super().__init__(parent)
        self.spec = spec
        self.counter = None
        self.state = "info"

    fixed_size = None  # Komodo's measured box; the stylesheet's min-width mustn't widen it

    def event(self, event):
        result = super().event(event)
        if self.fixed_size is not None and event.type() in (QEvent.Type.Polish, QEvent.Type.StyleChange):
            self.setFixedSize(self.fixed_size)
        return result

    def set_counter(self, counter, state="info"):
        counter = None if counter is None else str(counter)
        if (counter, state) != (self.counter, self.state):
            self.counter, self.state = counter, state
            self.setProperty("koState", state)
            self.update()

    MARKER_WIDTH = 12

    def paintEvent(self, event):
        super().paintEvent(event)
        from PySide6.QtGui import QFont, QPainter
        painter = QPainter(self)
        split = self.popupMode() == QToolButton.ToolButtonPopupMode.MenuButtonPopup
        content = self.width() - (self.MARKER_WIDTH if split else 0)
        if split:
            # The menu-button's dropmarker, white like the icons.
            marker = icon_for(Button("", None, None, "", "", kind="menu")).pixmap(16, 16)
            painter.drawPixmap(content + (self.MARKER_WIDTH - 16) // 2, (self.height() - 16) // 2, marker)
        if self.counter is None:
            painter.end()
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = 16
        # margin-left: -24px puts the badge over the icon's right half.
        x = content // 2
        y = self.height() // 2 - 2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(counter_color(self.state))
        painter.drawEllipse(x, y, size, size)
        font = QFont(self.font())
        font.setPixelSize(10)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(x, y, size, size, Qt.AlignmentFlag.AlignCenter, self.counter)
        painter.end()


class KomodoToolbar(QToolBar):
    """The toolbox. commands maps command ids to menus.Command; checked
    and menus give the checkbox buttons' state and the menu buttons'
    fillers by button id."""

    changed = Signal()

    def __init__(self, prefs, commands, checked=None, menus=None, parent=None):
        super().__init__("Main", parent)
        self.setObjectName("toolbox_main")
        self.setMovable(False)
        self.setFloatable(False)
        self._prefs = prefs
        self._commands = commands
        self._checked = checked or {}
        self._menus = menus or {}
        self.buttons = {}  # button id -> QToolButton
        self.groups = {}  # group id -> QFrame

        background = _css("#main-toolboxrow-wrapper", "background", "#3f8aff")
        item_background = _css("toolbar toolbaritem", "background", "#326ecd")
        hover = _css("toolbar toolbaritem > toolbarbutton:hover", "background", "#2858a4")
        # No min-width here: a stylesheet minimum wins over setFixedSize()
        # whenever Qt polishes a button, and the sizes are Komodo's
        # measured boxes (_size_button, DynamicToolButton.fixed_size).
        self.setStyleSheet(
            f"QToolBar#toolbox_main {{ background: {background}; border: 0; padding: 4px; spacing: 0; }}"
            f" QWidget#main-toolboxrow-wrapper, QWidget#main-toolboxrow, QWidget#middle-toolboxrow,"
            f" QWidget#second-toolboxrow, QWidget#side-top-toolbar {{ background: transparent; }}"
            f" QFrame[koToolbaritem=\"true\"] {{ background: {item_background}; border-radius: 1px; }}"
            f" QFrame[koToolbaritem=\"true\"] QToolButton {{ color: #ffffff; background: transparent;"
            f" border: 0; border-radius: 1px; padding: 5px; }}"
            f" QFrame[koToolbaritem=\"true\"] QToolButton:hover,"
            f" QFrame[koToolbaritem=\"true\"] QToolButton:checked {{ background: {hover}; }}"
            f" QFrame[koToolbaritem=\"true\"] QToolButton:disabled {{ color: rgba(255, 255, 255, 0.4); }}"
            f" QFrame[koToolbaritem=\"true\"] QToolButton::menu-indicator {{ image: none; width: 0; }}"
            f" QToolButton[dynamicButton=\"true\"]::menu-button {{ border: 0; background: transparent;"
            f" width: {DynamicToolButton.MARKER_WIDTH}px; }}"
            f" QToolButton[dynamicButton=\"true\"]::menu-arrow {{ image: none; }}")

        self._box = QWidget()
        self._box.setObjectName("main-toolboxrow-wrapper")
        self._layout = QHBoxLayout(self._box)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self._rows = {}
        for row_id, _title, groups in ROWS:
            row = QWidget()
            row.setObjectName(row_id)
            row_layout = QHBoxLayout(row)
            # toolbaritem { margin: 5px }, not collapsed between items.
            row_layout.setContentsMargins(5, 5, 5, 5)
            row_layout.setSpacing(10)
            for group in groups:
                row_layout.addWidget(self._build_group(group))
            self._rows[row_id] = row
            if row_id == "main-toolboxrow":
                # #side-top-toolbar, the dynamic buttons after the standard ones.
                self._side = QWidget()
                self._side.setObjectName("side-top-toolbar")
                side_layout = QHBoxLayout(self._side)
                side_layout.setContentsMargins(0, 0, 0, 0)
                side_layout.setSpacing(10)
                row_layout.addWidget(self._side)
        self._overflown = []  # QToolButtons and group frames the overflow hid
        self._overflow_buttons = {}  # row id -> (QFrame, QToolButton)
        for row_id in ("main-toolboxrow", "second-toolboxrow"):
            self._overflow_buttons[row_id] = self._build_overflow(row_id)
        self.dynamic_buttons = {}  # id -> DynamicToolButton
        self._dynamic_groups = {}  # group name -> QFrame
        self._dynamic_wanted = {}  # id -> shown when there's room
        self._build_dynamic()
        _dynamic_listeners.append(self._build_dynamic)
        self.destroyed.connect(lambda *_a, f=self._build_dynamic: (
            _dynamic_listeners.remove(f) if f in _dynamic_listeners else None))
        self.notification_box = NotificationBox()
        middle = QWidget()
        middle.setObjectName("middle-toolboxrow")
        middle_layout = QHBoxLayout(middle)
        middle_layout.setContentsMargins(12, 0, 12, 0)
        # Pushes the box to the end where the classic toolbar packs it.
        self._middle_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        middle_layout.addItem(self._middle_spacer)
        # Grows up to its maximum width beside the spacer.
        self.notification_box.setSizePolicy(QSizePolicy.Policy.Expanding,
                                            self.notification_box.sizePolicy().verticalPolicy())
        middle_layout.addWidget(self.notification_box)
        self._rows["middle-toolboxrow"] = middle
        self.addWidget(self._box)
        self._box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.apply_prefs()

        # Komodo's command controllers update the buttons as state
        # changes; qtedit asks the commands a few times a second.
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self.update_states)
        self._timer.start()

    def _build_group(self, group):
        frame = QFrame()
        frame.setObjectName(group.id)
        frame.setProperty("koToolbaritem", True)
        # Its buttons' height, centred in a taller toolbar (the classic
        # one); only the dynamic groups stretch, as in Komodo 12.10.
        frame.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        for button in group.buttons:
            layout.addWidget(self._build_button(button))
        self.groups[group.id] = frame
        return frame

    def _build_button(self, button):
        tool = QToolButton()
        tool.setObjectName(button.id)
        tool.setToolTip(button.tooltip)
        tool.setText(button.label)
        tool.setIcon(icon_for(button))
        tool.setIconSize(QSize(16, 16))
        tool.setAutoRaise(True)
        if button.id in NARROW_WIDTHS:
            # #historyRecentLocations { padding-left: 0 }: room for the
            # 16px dropmarker glyph without scaling it down.
            tool.setStyleSheet("QToolButton { padding-left: 0; padding-right: 2px; }")
        if button.kind == "checkbox":
            tool.setCheckable(True)
        if button.kind in ("menu", "menu-button"):
            menu = QMenu(tool)
            filler = self._menus.get(button.id)
            if filler is not None:
                menu.aboutToShow.connect(lambda m=menu, f=filler: (m.clear(), f(m)))
            tool.setMenu(menu)
            tool.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup if button.kind == "menu"
                              else QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        if button.command is not None:
            tool.clicked.connect(lambda _c=False, b=button: self._run(b))
        self.buttons[button.id] = tool
        return tool

    def _build_dynamic(self):
        """dynamic-button's toolbaritems, one per group, rebuilt as
        buttons come and go."""
        layout = self._side.layout()
        while layout.count():
            widget = layout.takeAt(0).widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.dynamic_buttons, self._dynamic_groups = {}, {}
        for name, specs in dynamic_groups():
            frame = QFrame()
            frame.setObjectName(f"dynamic-group-{name}")
            frame.setProperty("koToolbaritem", True)
            frame_layout = QHBoxLayout(frame)
            frame_layout.setContentsMargins(0, 0, 0, 0)
            frame_layout.setSpacing(0)
            for spec in specs:
                frame_layout.addWidget(self._build_dynamic_button(spec))
            layout.addWidget(frame)
            self._dynamic_groups[name] = frame
        self._update_dynamic()

    def _build_dynamic_button(self, spec):
        tool = DynamicToolButton(spec)
        tool.setObjectName(spec.id)
        tool.setProperty("dynamicButton", True)
        tool.setToolTip(spec.tooltip or spec.label)
        tool.setText(spec.label)
        tool.setIcon(icon_for(Button(spec.id, None, f".icon-{spec.icon}:before", spec.label, "")))
        tool.setIconSize(QSize(16, 16))
        tool.setAutoRaise(True)
        tool.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        if spec.menuitems is not None:
            menu = QMenu(tool)
            menu.aboutToShow.connect(lambda m=menu, s=spec: self._fill_dynamic_menu(m, s))
            tool.setMenu(menu)
            tool.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup if spec.command
                              else QToolButton.ToolButtonPopupMode.InstantPopup)
        if spec.command is not None:
            tool.clicked.connect(lambda _c=False, c=spec.command: self._run_dynamic(c, True))
        # Measured in Komodo 12.10: 24px for the icon and 12px for a
        # menu-button's dropmarker; a plain one is a 26px button.
        split = tool.popupMode() == QToolButton.ToolButtonPopupMode.MenuButtonPopup
        tool.fixed_size = QSize(24 + DynamicToolButton.MARKER_WIDTH if split else BUTTON_SIZE, BUTTON_SIZE)
        tool.setFixedSize(tool.fixed_size)
        self.dynamic_buttons[spec.id] = tool
        return tool

    def _run_dynamic(self, command, with_window=False):
        if callable(command):
            command(self.window()) if with_window else command()
        else:
            target = self._commands.get(command)
            if target is not None:
                target.run()
        self.update_states()

    DYNAMIC_MENU_WIDTH = 320

    def _fill_dynamic_menu(self, menu, spec):
        """updateMenu: the items menuitems returns, None a separator."""
        menu.clear()
        reset_hover(menu)
        self._fill_dynamic_items(menu, spec.menuitems(self.window()) or [])

    def _fill_dynamic_items(self, menu, items):
        for item in items:
            if item is None:
                menu.addSeparator()
                continue
            if "items" in item:
                sub = menu.addMenu(item.get("label", ""))
                if item.get("icon"):
                    sub.setIcon(icon_for(Button("", None, f".icon-{item['icon']}:before", item.get("label", ""), "")))
                self._fill_dynamic_items(sub, item["items"])
                if item.get("shown") is not None:
                    sub.aboutToShow.connect(item["shown"])
                if item.get("hidden") is not None:
                    sub.aboutToHide.connect(item["hidden"])
                continue
            # menupopup { max-width: 320px } with crop="end".
            text, accel = item.get("label", ""), item.get("acceltext") or ""
            metrics = menu.fontMetrics()
            room = self.DYNAMIC_MENU_WIDTH - (metrics.horizontalAdvance(accel) + 40 if accel else 0)
            text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(room, 40))
            action = menu.addAction(text + ("\t" + accel if accel else ""))
            if item.get("tooltip") or text != item.get("label", ""):
                action.setToolTip(item.get("tooltip") or item.get("label", ""))
                menu.setToolTipsVisible(True)
            enabled = item.get("enabled", True)
            action.setEnabled(bool(enabled() if callable(enabled) else enabled))
            if "checked" in item:
                checked = item["checked"]
                action.setCheckable(True)
                action.setChecked(bool(checked() if callable(checked) else checked))
            if item.get("hovered") is not None or item.get("unhovered") is not None:
                track_hover(menu, action, item.get("hovered"), item.get("unhovered"))
            command = item.get("command")
            if command is not None:
                action.triggered.connect(lambda _c=False, c=command: self._run_dynamic(c))

    def _dynamic_enabled(self, spec):
        if spec.is_enabled is not None:
            return bool(spec.is_enabled(self.window()))
        if isinstance(spec.command, str):
            command = self._commands.get(spec.command)
            return command is not None and (command.enabled is None or bool(command.enabled()))
        return spec.command is not None

    def _update_dynamic(self):
        """isEnabled hides a button (.dynamic-button[disabled] is
        display: none); a group without buttons collapses."""
        shown_groups = 0
        refit = False
        for name, specs in dynamic_groups():
            frame = self._dynamic_groups.get(name)
            if frame is None:
                continue
            any_shown = False
            for spec in specs:
                tool = self.dynamic_buttons[spec.id]
                try:
                    enabled = self._dynamic_enabled(spec)
                    state = spec.state(self.window()) if enabled and spec.state is not None else None
                except Exception:  # an add-on's button must not stop the toolbar
                    import logging
                    logging.getLogger(__name__).exception("dynamic button %s", spec.id)
                    enabled, state = False, None
                if self._dynamic_wanted.get(spec.id) != enabled:
                    self._dynamic_wanted[spec.id] = enabled
                    refit = True
                tool.setVisible(enabled and tool not in self._overflown)
                if state is not None:
                    tool.set_counter(*state)
                elif spec.state is not None:
                    tool.set_counter(None)
                any_shown = any_shown or enabled
            frame.setVisible(any_shown and frame not in self._overflown)
            shown_groups += any_shown
        self._side.setVisible(bool(shown_groups))
        if refit:
            # With the toolbar as context: dropped if the window closes first.
            QTimer.singleShot(0, self, self._fit_rows)

    def button_added(self, group, button):
        """add_button put `button` into `group`: show it here too."""
        frame = self.groups[group.id]
        tool = self._build_button(button)
        frame.layout().insertWidget(group.buttons.index(button), tool)
        self.apply_prefs()

    def button_removed(self, button_id):
        tool = self.buttons.pop(button_id, None)
        if tool is not None:
            tool.setParent(None)
            tool.deleteLater()
        self.apply_prefs()

    def _run(self, button):
        command = self._commands.get(button.command)
        if command is not None:
            command.run()
        self.update_states()

    def apply_prefs(self):
        """Hidden state, mode and layout from the prefs."""
        prefs = self._prefs
        self._overflown = []  # the visibility below starts over
        style = {
            "icons": Qt.ToolButtonStyle.ToolButtonIconOnly,
            "text": Qt.ToolButtonStyle.ToolButtonTextOnly,
            "full": Qt.ToolButtonStyle.ToolButtonTextUnderIcon,
        }[mode(prefs)]
        for _row_id, _title, groups in ROWS:
            for group in groups:
                for button in group.buttons:
                    shown = not is_hidden(prefs, button)
                    tool = self.buttons.get(button.id)
                    if tool is None:
                        # Registered since, and button_added hasn't come here
                        # (a toolbar the add-on manager doesn't know).
                        continue
                    tool.setVisible(shown)
                    # The dropmarkers have no label and keep their arrow.
                    tool.setToolButtonStyle(style if button.glyph else Qt.ToolButtonStyle.ToolButtonIconOnly)
                    self._size_button(tool, button, style == Qt.ToolButtonStyle.ToolButtonIconOnly)
                self.groups[group.id].setVisible(not group_hidden(prefs, group))
        # Rebuild the row order: classic.toolbar.less puts the right
        # buttons after the left ones and the notification box last.
        while self._layout.count():
            self._layout.takeAt(0)
        left, middle, right = (self._rows[k] for k in
                               ("main-toolboxrow", "middle-toolboxrow", "second-toolboxrow"))
        notification = bool(prefs.get(NOTIFICATION_PREF, True))
        middle.setVisible(notification)
        box_margins = sum(middle.layout().getContentsMargins()[::2])
        if prefs.get(CLASSIC_PREF):
            # #notification-widget { min-width: 250px; max-width: 350px }
            # holds the textbox and its 12px margins; #middle-toolboxrow
            # flexes and packs it at the end.
            self._layout.addWidget(left)
            self._layout.addWidget(right)
            self.notification_box.setMaximumWidth(350 - box_margins)
            self.notification_box.setMinimumWidth(250 - box_margins)
            # Measured in Komodo 12.10: the classic box is 30px high,
            # 4px inside the toolbar's padding (a 46px toolbar).
            self.notification_box.setFixedHeight(30)
            middle.layout().setContentsMargins(12, 4, 12, 4)
            self._middle_spacer.changeSize(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
            # The box takes the space first, up to its maximum.
            middle.layout().setStretch(0, 1)
            middle.layout().setStretch(1, 1000)
            middle.layout().invalidate()
            self._layout.addWidget(middle, 1)
        else:
            # Both rows are half the window less 270px (_fit_rows); the
            # box fills what's between.
            self._layout.addWidget(left)
            self._middle_spacer.changeSize(0, 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
            middle.layout().setStretch(0, 0)
            middle.layout().setStretch(1, 0)
            middle.layout().invalidate()
            self.notification_box.setMaximumWidth(16777215)
            self.notification_box.setMinimumWidth(0)
            self.notification_box.setFixedHeight(32)
            middle.layout().setContentsMargins(12, 0, 12, 0)
            if notification:
                self._layout.addWidget(middle, 1)
            else:
                self._layout.addStretch(1)
            self._layout.addWidget(right)
        self._fit_rows()
        self.update_states()
        self.changed.emit()

    @staticmethod
    def _size_button(tool, button, icons_only):
        """Komodo's button boxes in icons mode; with labels the label
        decides the width."""
        if icons_only or not button.glyph:
            tool.setFixedSize(NARROW_WIDTHS.get(button.id, BUTTON_SIZE), BUTTON_SIZE)
        else:
            tool.setMinimumSize(0, BUTTON_SIZE)
            tool.setMaximumSize(16777215, 16777215)

    def _build_overflow(self, row_id):
        """The row's overflow button (collapsed until something overflows):
        after the left row's buttons, before the right row's (whose box
        direction is reversed)."""
        frame = QFrame()
        frame.setObjectName(f"{row_id}-overflow")
        frame.setProperty("koToolbaritem", True)
        frame.setFixedSize(OVERFLOW_WIDTH, BUTTON_SIZE)
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        tool = QToolButton()
        tool.setObjectName("overflow-toolbarbutton")
        tool.setIcon(icon_for(Button("overflow-toolbarbutton", None, OVERFLOW_GLYPH, "", "")))
        tool.setIconSize(QSize(16, 16))
        tool.setFixedSize(OVERFLOW_WIDTH, BUTTON_SIZE)
        tool.setAutoRaise(True)
        menu = QMenu(tool)
        menu.aboutToShow.connect(lambda m=menu, r=row_id: self._fill_overflow_menu(m, r))
        tool.setMenu(menu)
        tool.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        layout.addWidget(tool)
        frame.hide()
        # The groups keep their size, the space between goes to a spacer:
        # groups | space | overflow on the left, overflow | space | groups
        # on the right (pack="end", reversed).
        row = self._rows[row_id]
        row.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        row_layout = row.layout()
        if row_id == "second-toolboxrow":
            row_layout.insertStretch(0, 1)
            row_layout.insertWidget(0, frame)
        else:
            row_layout.addStretch(1)
            row_layout.addWidget(frame)
        return frame, tool

    def _row_items(self, row_id):
        """(group frame, [QToolButton]) of a row, in layout order."""
        row = self._rows[row_id]
        overflow_frame = self._overflow_buttons.get(row_id, (None,))[0]
        frames = []
        layout = row.layout()
        for i in range(layout.count()):
            widget = layout.itemAt(i).widget()
            if widget is None or widget is overflow_frame:
                continue
            if widget is getattr(self, "_side", None):
                side = widget.layout()
                frames.extend(side.itemAt(j).widget() for j in range(side.count())
                              if side.itemAt(j).widget() is not None)
            else:
                frames.append(widget)
        return [(frame, frame.findChildren(QToolButton)) for frame in frames]

    def _fit_rows(self):
        """toolboxrow-overflow's _updateChildVisibility_callback: each row
        gets half the window less 270px; buttons that don't fit are hidden
        (the left row's from the end, the right row's from the start) and
        listed in the overflow menu."""
        for widget in self._overflown:
            widget.setVisible(True)
        self._overflown = []
        self._update_dynamic()  # the dynamic buttons as their state wants them
        classic = bool(self._prefs.get(CLASSIC_PREF))
        for row_id, (overflow_frame, _tool) in self._overflow_buttons.items():
            row = self._rows[row_id]
            overflow_frame.hide()
            if classic:
                row.setMinimumWidth(0)
                row.setMaximumWidth(16777215)
                continue
            width = max(0, self.width() // 2 - ROW_WIDTH_OFFSET)
            row.setFixedWidth(width)
            layout = row.layout()
            items = self._row_items(row_id)
            candidates = [(frame, tool) for frame, tools in items for tool in tools
                          if tool.isVisibleTo(row)]
            if row_id == "main-toolboxrow":
                candidates.reverse()

            def needed():
                # Qt caches the groups' size hints until its next layout
                # pass; the loop below needs them now.
                for widget in [frame for frame, _tools in items] + [self._side]:
                    widget.layout().invalidate()
                    widget.updateGeometry()  # drops the row's cached hint
                layout.invalidate()
                return layout.sizeHint().width()

            if needed() <= width:
                continue
            overflow_frame.show()
            while candidates and needed() > width:
                frame, tool = candidates.pop(0)
                tool.setVisible(False)
                self._overflown.append(tool)
                if not any(t.isVisibleTo(row) for t in frame.findChildren(QToolButton)):
                    frame.setVisible(False)
                    self._overflown.append(frame)

    def _fill_overflow_menu(self, menu, row_id):
        """The overflown buttons with a label, a separator between groups;
        a menu button's menu as a submenu."""
        menu.clear()
        last = None
        for frame, tools in self._row_items(row_id):
            for tool in tools:
                if tool not in self._overflown or not tool.text():
                    continue
                if last is not None and last is not frame:
                    menu.addSeparator()
                last = frame
                action = menu.addAction(tool.icon(), tool.text())
                action.setEnabled(tool.isEnabled())
                if tool.menu() is not None and tool.popupMode() == QToolButton.ToolButtonPopupMode.InstantPopup:
                    action.setMenu(tool.menu())
                else:
                    action.triggered.connect(lambda _c=False, t=tool: t.click())

    def overflown_buttons(self):
        return [w.objectName() for w in self._overflown if isinstance(w, QToolButton)]

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self._prefs.get(CLASSIC_PREF):
            self._fit_rows()

    def add_trailing_widget(self, widget):
        """A widget after the rows (the unified menu button)."""
        return self.addWidget(widget)

    def update_states(self):
        self._update_dynamic()
        for _row_id, _title, groups in ROWS:
            for group in groups:
                for button in group.buttons:
                    tool = self.buttons.get(button.id)
                    if tool is None:
                        continue
                    # Overflown buttons keep their state for the overflow
                    # menu and for when they come back.
                    if not tool.isVisibleTo(self) and tool not in self._overflown:
                        continue
                    command = self._commands.get(button.command) if button.command else None
                    if command is not None and command.enabled is not None:
                        tool.setEnabled(bool(command.enabled()))
                    check = self._checked.get(button.id)
                    if check is None and command is not None and button.kind == "checkbox":
                        check = command.checked
                    if check is not None:
                        tool.setChecked(bool(check()))
