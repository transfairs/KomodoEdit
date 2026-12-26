"""Komodo IDE's Clipboard Manager (modules/clipboard_manager): the texts
copied during this session, newest first, in a list at the cursor
(cmd_historicPaste, Ctrl+Shift+V); the one picked is pasted over the
selection or at the cursor. cmd_clearClipboardHistory empties the list.

Komodo noted the clipboard after its copy and cut commands and when its
window came forward (picking up what other programs copied); here the
system clipboard tells every change, from qtedit or elsewhere. The list
keeps "clipboardmanager.max-entries" texts (10), a text copied again
moves to the top.

Komodo bugs not copied:
- the list stayed open when the editor lost the focus or another window
  came forward, and keys other than Enter, Tab and the arrows went to
  the editor behind it while it stayed open until the cursor moved;
- Escape didn't close it.
"""

from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtWidgets import QApplication, QListWidget, QListWidgetItem, QWidget

from qtedit import keybindings

COMMAND_PASTE = "cmd_historicPaste"
COMMAND_CLEAR = "cmd_clearClipboardHistory"
DESCRIPTIONS = {COMMAND_PASTE: "Editor: Paste from clipboard history",
                COMMAND_CLEAR: "Editor: Clear clipboard history"}
MAX_ENTRIES_PREF = "clipboardmanager.max-entries"
DEFAULT_MAX_ENTRIES = 10
SHOWN_CHARS = 200


def _crop_center(text, width):
    if len(text) <= width:
        return text
    half = (width - 1) // 2
    return text[:half] + "\u2026" + text[len(text) - (width - 1 - half):]


class ClipboardHistory(QObject):
    """ko/session-storage "clipboardmanager": one list for every window."""

    def __init__(self, prefs=None, clipboard=None, parent=None):
        super().__init__(parent)
        self._prefs = prefs
        self.history = []  # oldest first, as Komodo kept it
        self.clipboard = clipboard if clipboard is not None else QGuiApplication.clipboard()
        self.clipboard.dataChanged.connect(self.note)
        self.note()

    @property
    def prefs(self):
        if self._prefs is None:
            from qtedit.prefs import get_global_prefs
            return get_global_prefs()
        return self._prefs

    def max_entries(self):
        try:
            return max(int(self.prefs.get(MAX_ENTRIES_PREF, DEFAULT_MAX_ENTRIES)), 1)
        except (TypeError, ValueError):
            return DEFAULT_MAX_ENTRIES

    def note(self, text=None):
        """onCopy: the clipboard's text goes on top."""
        if text is None:
            text = self.clipboard.text()
        if not text:
            return
        if text in self.history:
            self.history.remove(text)
        self.history.append(text)
        del self.history[:-self.max_entries()]

    def entries(self):
        """Newest first, as the list shows them."""
        return list(reversed(self.history))

    def clear(self):
        self.history = []


_history = None


def history():
    global _history
    if _history is None:
        _history = ClipboardHistory()
    return _history


def reset(new=None):
    """Tests: a fresh history (or `new`)."""
    global _history
    if _history is not None and _history is not new:
        try:
            _history.clipboard.dataChanged.disconnect(_history.note)
        except (RuntimeError, TypeError):
            pass
    _history = new


class HistoryPopup(QListWidget):
    """The floating panel with the list."""

    def __init__(self, editor, entries):
        super().__init__(editor)
        self.editor = editor
        self.setObjectName("clipboard")
        self.setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setUniformItemSizes(True)
        for entry in entries:
            item = QListWidgetItem(_crop_center(entry, SHOWN_CHARS).replace("\n", "\u21b5"))
            item.setData(Qt.ItemDataRole.UserRole, entry)
            item.setToolTip(entry[:2000])
            self.addItem(item)
        self.setCurrentRow(0)
        self.itemClicked.connect(lambda _item: self.choose())
        self.itemActivated.connect(lambda _item: self.choose())
        self.chosen = None

    def show_at_cursor(self):
        ed = self.editor
        pos = ed.currentPos()
        x = ed.pointXFromPosition(pos)
        y = ed.pointYFromPosition(pos) + ed.textHeight(ed.lineFromPosition(pos))
        origin = ed.mapToGlobal(QPoint(x, y))
        rows = min(self.count(), 12)
        height = self.sizeHintForRow(0) * rows + 2 * self.frameWidth() + 2
        width = min(max(self.sizeHintForColumn(0) + 2 * self.frameWidth() + 24, 200), 520)
        self.resize(width, height)
        screen = QGuiApplication.screenAt(origin) or QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            if origin.y() + height > area.bottom():
                origin.setY(ed.mapToGlobal(QPoint(x, ed.pointYFromPosition(pos))).y() - height)
            origin.setX(max(area.left(), min(origin.x(), area.right() - width)))
        self.move(origin)
        self.show()
        self.setFocus()

    def choose(self):
        """onSelectItem."""
        item = self.currentItem()
        if item is None:
            return None
        text = item.data(Qt.ItemDataRole.UserRole)
        self.chosen = text
        self.close()
        paste(self.editor, text)
        return text

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
            self.choose()
            return
        if key == Qt.Key.Key_Escape:
            self.close()
            return
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown,
                   Qt.Key.Key_Home, Qt.Key.Key_End):
            super().keyPressEvent(event)
            return
        # Typing goes on in the editor, the list closes (onEditing).
        forwarded = QKeyEvent(QEvent.Type.KeyPress, key, event.modifiers(), event.text(),
                              event.isAutoRepeat(), event.count())
        editor = self.editor
        self.close()
        # ScintillaEdit's own setFocus(bool) hides QWidget's.
        QWidget.setFocus(editor, Qt.FocusReason.PopupFocusReason)
        QApplication.sendEvent(editor, forwarded)

    def closeEvent(self, event):
        global _popup
        if _popup is self:
            _popup = None
        self.deleteLater()
        super().closeEvent(event)


_popup = None


def paste(editor, text):
    """A selection is replaced, else the text goes in at the cursor, the
    cursor after it."""
    editor.beginUndoAction()
    try:
        if not editor.selectionEmpty():
            editor.replaceSel(text)
        else:
            pos = editor.currentPos()
            editor.insertText(pos, text)
            end = pos + len(text.encode("utf-8"))
            editor.setSel(end, end)
    finally:
        editor.endUndoAction()


def open_popup(editor):
    """this.open: nothing without history; one list at a time."""
    global _popup
    entries = history().entries()
    if editor is None or not entries:
        return None
    if _popup is not None:
        _popup.close()
    _popup = HistoryPopup(editor, entries)
    _popup.show_at_cursor()
    return _popup


def current_popup():
    return _popup


_registered = False


def ensure_registered():
    """The descriptions, and the history from the first window on."""
    global _registered
    if _registered:
        return
    _registered = True
    for command, description in DESCRIPTIONS.items():
        keybindings.register_description(command, description)
    from qtedit import prefs
    prefs.DEFAULT_PREFS.setdefault(MAX_ENTRIES_PREF, DEFAULT_MAX_ENTRIES)
    history()
