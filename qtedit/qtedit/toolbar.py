"""Komodo's main toolbar, komodo.p.xul's #main-toolboxrow-wrapper: the
standard buttons on the left (#main-toolboxrow), the notification box in
the middle (#middle-toolboxrow) and the macro and workspace buttons on the
right (#second-toolboxrow), each set in toolbaritem groups.

Komodo persists each group's and button's kohidden attribute and the
toolbar mode in the window's localstore; qtedit keeps them in prefs.
View > Toolbars > Customize (customize.py) edits them."""

from dataclasses import dataclass, field
from typing import List, Optional

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMenu, QSizePolicy, QToolBar, QToolButton, QWidget,
)

from qtedit import icons
from qtedit.skin.css import komodo_stylesheet

HIDDEN_PREF = "ui.toolbar.kohidden"  # {element id: bool}
MODE_PREF = "ui.toolbar.mode"  # "icons", "text" or "full"
NOTIFICATION_PREF = "ui.toolbar.notificationShowing"  # #middle-toolboxrow
CLASSIC_PREF = "ui.classic.toolbar"
MODES = [("Icons", "icons"), ("Text", "text"), ("Icons & Text", "full")]


@dataclass
class Button:
    id: str
    command: Optional[str]
    glyph: str  # the CSS rule whose `content` is the icon
    label: str
    tooltip: str
    hidden: bool = False  # the default kohidden
    kind: str = "button"  # "checkbox" or "menu"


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


def icon_for(button, size=16):
    """The button's IcoMoon glyph, white like the skin draws it."""
    css = komodo_stylesheet()
    if button.kind == "menu" and button.glyph is None:
        return icons.glyph(icons.css_glyph(css.value("dropmarker:before", "content")), 16,
                           QColor("#ffffff"))
    content = css.value(button.glyph, "content")
    if not content:
        return icons.glyph(" ", size)
    return icons.glyph(icons.css_glyph(content), size, QColor(css.value(button.glyph, "color", "#ffffff")))


class NotificationBox(QFrame):
    """#notification-widget: a white box in the middle of the toolbar
    that shows the latest status message (notify.js from "widget")."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("notification-widget-textbox")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 8, 0)
        self.label = QLabel("")
        self.label.setObjectName("notification-widget-text")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.label, 1)
        self.setFixedHeight(32)
        self.setMinimumWidth(120)
        textbox = "#notification-widget #notification-widget-textbox"
        label = f'#komodo_main {textbox} label[anonid="notification-widget-text"]'
        from qtedit.skin import qss
        font_size = _css(label, "font-size", "1.2rem")
        font_px = round(float(font_size[:-3]) * qss.rem_px()) if font_size.endswith("rem") else 14
        self.setStyleSheet(
            f"QFrame#notification-widget-textbox {{ background: {_css(textbox, 'background', '#ffffff')};"
            f" border-radius: {_css(textbox, 'border-radius', '2px')}; }}"
            f" QLabel {{ color: {_css(label, 'color', '#28282e')}; background: transparent;"
            f" font-size: {font_px}px; }}")

    clicked = Signal()

    _default_text = ""

    def set_default_text(self, text):
        """#notification-widget-default-text: shown while there is no
        message (Commando sets "Go to Anything")."""
        self._default_text = text
        if not self.label.text():
            self.label.setText(text)
        self.label.setCursor(Qt.CursorShape.IBeamCursor)

    def show_message(self, text):
        self.label.setText(text or self._default_text)
        self.label.setToolTip(text)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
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
        self.setStyleSheet(
            f"QToolBar#toolbox_main {{ background: {background}; border: 0; padding: 4px; spacing: 0; }}"
            f" QWidget#main-toolboxrow-wrapper, QWidget#main-toolboxrow, QWidget#middle-toolboxrow,"
            f" QWidget#second-toolboxrow {{ background: transparent; }}"
            f" QFrame[koToolbaritem=\"true\"] {{ background: {item_background}; border-radius: 1px; }}"
            f" QFrame[koToolbaritem=\"true\"] QToolButton {{ color: #ffffff; background: transparent;"
            f" border: 0; border-radius: 1px; padding: 5px; min-width: 18px; }}"
            f" QFrame[koToolbaritem=\"true\"] QToolButton:hover,"
            f" QFrame[koToolbaritem=\"true\"] QToolButton:checked {{ background: {hover}; }}"
            f" QFrame[koToolbaritem=\"true\"] QToolButton:disabled {{ color: rgba(255, 255, 255, 0.4); }}"
            f" QFrame[koToolbaritem=\"true\"] QToolButton::menu-indicator {{ image: none; width: 0; }}")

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
        self.notification_box = NotificationBox()
        middle = QWidget()
        middle.setObjectName("middle-toolboxrow")
        middle_layout = QHBoxLayout(middle)
        middle_layout.setContentsMargins(12, 0, 12, 0)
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
        if not button.glyph:
            tool.setFixedWidth(12 + 10)  # #historyRecentLocations width: 12px
        tool.setAutoRaise(True)
        if button.kind == "checkbox":
            tool.setCheckable(True)
        if button.kind == "menu":
            menu = QMenu(tool)
            filler = self._menus.get(button.id)
            if filler is not None:
                menu.aboutToShow.connect(lambda m=menu, f=filler: (m.clear(), f(m)))
            tool.setMenu(menu)
            tool.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        if button.command is not None:
            tool.clicked.connect(lambda _c=False, b=button: self._run(b))
        self.buttons[button.id] = tool
        return tool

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
        style = {
            "icons": Qt.ToolButtonStyle.ToolButtonIconOnly,
            "text": Qt.ToolButtonStyle.ToolButtonTextOnly,
            "full": Qt.ToolButtonStyle.ToolButtonTextUnderIcon,
        }[mode(prefs)]
        for _row_id, _title, groups in ROWS:
            for group in groups:
                for button in group.buttons:
                    shown = not is_hidden(prefs, button)
                    tool = self.buttons[button.id]
                    tool.setVisible(shown)
                    # The dropmarkers have no label and keep their arrow.
                    tool.setToolButtonStyle(style if button.glyph else Qt.ToolButtonStyle.ToolButtonIconOnly)
                self.groups[group.id].setVisible(not group_hidden(prefs, group))
        # Rebuild the row order: classic.toolbar.less puts the right
        # buttons after the left ones and the notification box last.
        while self._layout.count():
            self._layout.takeAt(0)
        left, middle, right = (self._rows[k] for k in
                               ("main-toolboxrow", "middle-toolboxrow", "second-toolboxrow"))
        notification = bool(prefs.get(NOTIFICATION_PREF, True))
        middle.setVisible(notification)
        if prefs.get(CLASSIC_PREF):
            self._layout.addWidget(left)
            self._layout.addWidget(right)
            self._layout.addStretch(1)
            self.notification_box.setMaximumWidth(350)
            self.notification_box.setMinimumWidth(250)
            self.notification_box.setFixedHeight(26)
            self._layout.addWidget(middle)
        else:
            # The three rows flex alike: left, centred box, right.
            self._layout.addWidget(left)
            self._layout.addStretch(1)
            self.notification_box.setMaximumWidth(16777215)
            self.notification_box.setMinimumWidth(120)
            self.notification_box.setFixedHeight(32)
            if notification:
                self._layout.addWidget(middle, 3)
                self._layout.addStretch(1)
            self._layout.addWidget(right)
        self.update_states()
        self.changed.emit()

    def add_trailing_widget(self, widget):
        """A widget after the rows (the unified menu button)."""
        return self.addWidget(widget)

    def update_states(self):
        for _row_id, _title, groups in ROWS:
            for group in groups:
                for button in group.buttons:
                    tool = self.buttons[button.id]
                    if not tool.isVisibleTo(self):
                        continue
                    command = self._commands.get(button.command) if button.command else None
                    if command is not None and command.enabled is not None:
                        tool.setEnabled(bool(command.enabled()))
                    check = self._checked.get(button.id)
                    if check is None and command is not None and button.kind == "checkbox":
                        check = command.checked
                    if check is not None:
                        tool.setChecked(bool(check()))
