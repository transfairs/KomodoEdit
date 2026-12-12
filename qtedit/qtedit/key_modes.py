"""Code > Enter Next Character as Raw Literal (cmd_rawKey) and Repeat
Next Keystroke N Times (cmd_repeatNextCommandBy).

Komodo swaps the scintilla widget's key_handler for one keypress
(src/chrome/komodo/content/editor.js rawHandler) or until a non-digit
(library/repeatController.js _multiHandler); losing focus cancels
either. Here an event filter on the editor does the same. Shortcut
keys reach Qt's QActions before the editor's KeyPress, so the raw mode
claims them through ShortcutOverride; the repeat mode lets them through
and commands.js's part (run the next command N times) is
RepeatMode.take_count(), asked by the main window's command wrapper.
"""
from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

DEFAULT_REPEAT_FACTOR = 4  # defaultRepeatFactor, "Like in Emacs"

_RAW_KEYS = {Qt.Key.Key_Escape: 27, Qt.Key.Key_Return: 13, Qt.Key.Key_Enter: 13,
             Qt.Key.Key_Tab: 9, Qt.Key.Key_Backspace: 8}


def raw_text(event):
    """rawHandler: Ctrl+letter as its control character, Escape, Return,
    Tab and Backspace as their codes, else the typed character."""
    key = event.key()
    if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
        if Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            return chr(key - Qt.Key.Key_A + 1)
        return None
    if key in _RAW_KEYS:
        return chr(_RAW_KEYS[key])
    text = event.text()
    return text if text and text.isprintable() else None


_MODIFIER_KEYS = {Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta,
                  Qt.Key.Key_AltGr, Qt.Key.Key_CapsLock}


class RawKeyMode(QObject):
    """The next key typed in `editor` goes in literally."""

    def __init__(self, editor):
        super().__init__(editor)
        self._editor = editor
        editor.installEventFilter(self)

    def _done(self):
        self._editor.removeEventFilter(self)
        self.deleteLater()

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        if kind == QEvent.Type.FocusOut:
            self._done()
        elif kind == QEvent.Type.KeyPress and event.key() not in _MODIFIER_KEYS:
            text = raw_text(event)
            if text is not None:
                self._editor.replaceSel(text)
            self._done()
            return True
        return False


class RepeatMode(QObject):
    """Digits set the count (else defaultRepeatFactor, multiplied by each
    repeat of the command); then a typed character goes in that many
    times, or the next command runs that many times; Escape cancels."""

    message = Signal(str)

    def __init__(self, editor, factor=DEFAULT_REPEAT_FACTOR):
        super().__init__(editor)
        self._editor = editor
        self.factor = factor
        self.repeat_counter = 0
        self.default_counter = factor
        self.active = True
        editor.installEventFilter(self)

    def count(self):
        return self.default_counter if self.default_counter > 0 else self.repeat_counter

    def notify(self):
        self.message.emit(f"Number of Repeats: {self.count()}")

    def multiply(self):
        """The repeat command again: _lookingAtRepeatCommand."""
        self.default_counter *= self.factor
        self.notify()

    def cancel(self):
        if self.active:
            self.active = False
            self._editor.removeEventFilter(self)
            self.deleteLater()

    def take_count(self):
        count = self.count()
        self.cancel()
        return count

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.FocusOut:
            self.cancel()
        elif kind == QEvent.Type.KeyPress and event.key() not in _MODIFIER_KEYS:
            text = event.text()
            mods = event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
                                        | Qt.KeyboardModifier.MetaModifier)
            if not mods and len(text) == 1 and text.isdigit():
                self.default_counter = 0
                self.repeat_counter = self.repeat_counter * 10 + int(text)
                self.notify()
                return True
            if event.key() == Qt.Key.Key_Escape:
                self.cancel()
                return True
            if text and text.isprintable() and not mods:
                count = self.take_count()
                self._editor.replaceSel(text * count)
                return True
            # Keys the editor handles itself (arrows, Delete, ...), which
            # Komodo ran as repeated commands: the key N times.
            count = self.take_count()
            for _ in range(count - 1):
                QApplication.sendEvent(self._editor, QKeyEvent(
                    event.type(), event.key(), event.modifiers(), event.text()))
        return False
