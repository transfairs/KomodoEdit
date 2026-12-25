"""The Key Bindings panel's key editor (keybindings.xml#editkeybinding,
in its prefsdialog mode) and the key capture behind it."""
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from qtedit import keybindings, menus
from qtedit.pref_tree import PrefTree
from qtedit.skin.menulist import Menulist

NONE_LABEL = "None"  # none.message
USED_BY_HEIGHT = 84

# Qt keys with a VKCodes name of their own.
_SPECIAL = {
    Qt.Key.Key_Backspace: "Backspace", Qt.Key.Key_Tab: "Tab", Qt.Key.Key_Backtab: "Tab",
    Qt.Key.Key_Return: "Return", Qt.Key.Key_Enter: "Return", Qt.Key.Key_Escape: "Escape",
    Qt.Key.Key_Space: "Space", Qt.Key.Key_PageUp: "Page_Up", Qt.Key.Key_PageDown: "Page_Down",
    Qt.Key.Key_End: "End", Qt.Key.Key_Home: "Home", Qt.Key.Key_Left: "Left", Qt.Key.Key_Up: "Up",
    Qt.Key.Key_Right: "Right", Qt.Key.Key_Down: "Down", Qt.Key.Key_Insert: "Insert",
    Qt.Key.Key_Delete: "Delete", Qt.Key.Key_Pause: "Pause", Qt.Key.Key_Print: "PrintScreen",
    Qt.Key.Key_CapsLock: "Caps_Lock", Qt.Key.Key_NumLock: "Num_Lock", Qt.Key.Key_ScrollLock: "Scroll_Lock",
    Qt.Key.Key_Help: "Help", Qt.Key.Key_Clear: "Clear",
}
_MODIFIER_KEYS = {Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Meta,
                  Qt.Key.Key_AltGr, Qt.Key.Key_Super_L, Qt.Key.Key_Super_R}


def event_to_label(event):
    """Manager.event2keylabel for a QKeyEvent: "Ctrl+Shift+F", "F5",
    "Ctrl+/"; '' for a bare modifier."""
    key = Qt.Key(event.key())
    if key in _MODIFIER_KEYS:
        return ""
    char = None
    if key in _SPECIAL:
        name = _SPECIAL[key]
    elif Qt.Key.Key_F1 <= key <= Qt.Key.Key_F24:
        name = f"F{key - Qt.Key.Key_F1 + 1}"
    elif 0x20 < key < 0x7f:
        name = char = chr(key).upper()
    else:
        return ""
    mods = event.modifiers()
    parts = []
    command, control = Qt.KeyboardModifier.MetaModifier, Qt.KeyboardModifier.ControlModifier
    if menus.MAC_KEYS:  # Qt's ControlModifier is Command there
        command, control = control, command
    if mods & command:
        parts.append("Meta")
    if mods & control:
        parts.append("Ctrl")
    if mods & Qt.KeyboardModifier.AltModifier:
        parts.append("Alt")
    if mods & Qt.KeyboardModifier.ShiftModifier:
        # Shift is kept with keys that have no character, with letters,
        # and with a character that has Ctrl or Meta (not Alt) too.
        if char is None or char.isalpha() or (parts and "Alt" not in parts):
            parts.append("Shift")
    parts.append(name)
    return "+".join(parts)


class KeyCaptureEdit(QLineEdit):
    """The New Key Sequence textbox: every key press is captured,
    Tab and Escape included."""

    captured = Signal(str)

    def event(self, event):
        if event.type() == QEvent.Type.KeyPress:
            label = event_to_label(event)
            if label:
                self.captured.emit(label)
            return True
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()  # keeps window shortcuts from taking the keys
            return True
        return super().event(event)


def _button(text):
    button = QPushButton(text)
    button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    button.setEnabled(False)
    return button


class KeyBindingEditor(QWidget):
    """editkeybinding: the selected command's key sequences (Clear,
    Clear All), a captured new sequence (Change, Add) and what it
    collides with. `bindings` is the scheme being edited and
    `ensure_writeable()` asks for a new scheme when it is a system one
    (newConfiguration); both are set by the panel script."""

    edited = Signal()
    commandChosen = Signal(str)  # a used-by row was picked

    def __init__(self, parent=None):
        super().__init__(parent)
        self.bindings = keybindings.Bindings()
        self.ensure_writeable = lambda: True
        self.command = None
        self.keyname = ""
        self.keylabels = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        current_label = QLabel("Current &Key Sequence")
        layout.addWidget(current_label)
        row = QHBoxLayout()
        row.setSpacing(0)
        self.currentlist = Menulist()
        self.currentlist.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.currentlist.hide()
        self.currentkey = QLineEdit(NONE_LABEL)
        self.currentkey.setReadOnly(True)
        current_label.setBuddy(self.currentkey)
        self.clear = _button("Clear")
        self.clearall = _button("Clear All")
        for widget, flex in ((self.currentlist, 1), (self.currentkey, 1), (self.clear, 0), (self.clearall, 0)):
            row.addWidget(widget, flex)
        layout.addLayout(row)

        layout.addWidget(QLabel("New Key Sequence"))
        row = QHBoxLayout()
        row.setSpacing(0)
        self.newkey = KeyCaptureEdit()
        self.change = _button("Change")
        self.add = _button("Add")
        row.addWidget(self.newkey, 1)
        row.addWidget(self.change)
        row.addWidget(self.add)
        layout.addLayout(row)

        self.not_available = QLabel("This key combination is not available.")
        self.not_available.setStyleSheet("color: darkred;")
        self.not_available.hide()
        layout.addWidget(self.not_available, 0, Qt.AlignmentFlag.AlignHCenter)

        layout.addWidget(QLabel("Key Sequence Currently Used By"))
        self.usedby = PrefTree([("", False, True)], listbox=True)
        self.usedby.setHeaderHidden(True)
        self.usedby.setEnabled(False)
        # rows="4": measured in Komodo, where the empty listbox sizes its
        # rows by Gecko's default 20px item height.
        self.usedby.setFixedHeight(USED_BY_HEIGHT)
        layout.addWidget(self.usedby)

        self.clear.clicked.connect(self._clear1)
        self.clearall.clicked.connect(self._clear_all)
        self.change.clicked.connect(lambda: self._assign(replace=True))
        self.add.clicked.connect(lambda: self._assign(replace=False))
        self.newkey.captured.connect(self.key_pressed)
        self.usedby.itemSelectionChanged.connect(self._used_by_selected)

    # State --------------------------------------------------------------

    def set_command(self, command):
        """selectKey."""
        self.command = command
        self.clear_used_bys()
        self.update_current_key()

    def current_label(self):
        if self.currentkey.isHidden():
            return self.currentlist.currentText()
        return "" if not self.keylabels else self.currentkey.text()

    def update_current_key(self):
        self.newkey.clear()
        self.keyname = ""
        self.keylabels = self.bindings.keys(self.command) if self.command else []
        self._update_keylabels()

    def _update_keylabels(self):
        if len(self.keylabels) < 2:
            self.currentkey.setText(self.keylabels[0] if self.keylabels else NONE_LABEL)
            self.currentkey.show()
            self.currentlist.hide()
        else:
            self.currentlist.clear()
            self.currentlist.addItems(self.keylabels)
            self.currentlist.setCurrentIndex(0)
            self.currentlist.show()
            self.currentkey.hide()
        self.update_buttons()

    def update_buttons(self):
        has_new = bool(self.newkey.text()) and self.command is not None
        self.change.setEnabled(has_new and bool(self.keylabels))
        self.add.setEnabled(has_new)
        self.clear.setEnabled(bool(self.keylabels))
        self.clearall.setEnabled(len(self.keylabels) > 1)

    def key_pressed(self, keyname):
        """onKeyDown: the first key of a sequence needs a modifier (or be
        a named key like F5); Backspace starts over."""
        if keyname != "Backspace" and (self.keyname or len(keyname) > 1):
            self.not_available.hide()
            self.keyname = f"{self.keyname}, {keyname}" if self.keyname else keyname
        else:
            self.not_available.setVisible(keyname != "Backspace")
            self.keyname = ""
        self.newkey.setText(self.keyname)
        self.update_used_bys()
        self.update_buttons()

    def clear_used_bys(self):
        self.newkey.clear()
        self.keyname = ""
        self.update_used_bys()

    def update_used_bys(self):
        self.usedby.blockSignals(True)
        self.usedby.clear()
        if self.keyname:
            self.usedby.setEnabled(True)
            for command, label in self.bindings.used_by(keybindings.sequence_of(self.keyname)):
                item = QTreeWidgetItem([keybindings.describe(command, label)])
                item.setData(0, Qt.ItemDataRole.UserRole, command)
                self.usedby.addTopLevelItem(item)
        else:
            self.usedby.setEnabled(False)
        self.usedby.blockSignals(False)

    def _used_by_selected(self):
        item = self.usedby.currentItem()
        if item is not None:
            self.commandChosen.emit(item.data(0, Qt.ItemDataRole.UserRole))

    # Editing ------------------------------------------------------------

    def _assign(self, replace):
        """_change / _add -> assignKey. (A new scheme made on the way
        reloads the editor, so the keys are taken first.)"""
        keyname, old = self.keyname, self.current_label()
        if self.command is None or not keyname or not self.ensure_writeable():
            return
        sequence = keybindings.sequence_of(keyname)
        self.bindings.clear_used_bys(self.command, sequence)
        if replace and old:
            self.bindings.clear_sequence(self.command, old)
        self.bindings.assign(self.command, sequence)
        self.update_current_key()
        self.update_used_bys()
        self.edited.emit()

    def _clear1(self):
        label = self.current_label()
        if self.command is None or not self.ensure_writeable():
            return
        if label:
            self.bindings.clear_sequence(self.command, label)
        self.update_current_key()
        self.update_used_bys()
        self.edited.emit()

    def _clear_all(self):
        if self.command is None or not self.ensure_writeable():
            return
        self.bindings.clear_binding(self.command)
        self.update_current_key()
        self.update_used_bys()
        self.edited.emit()
