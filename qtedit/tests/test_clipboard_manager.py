"""Komodo IDE's Clipboard Manager: the copied texts and Paste from
clipboard history."""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from PySide6.QtCore import QObject, Qt, Signal  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import clipboard_manager as cm  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FakeClipboard(QObject):
    dataChanged = Signal()

    def __init__(self):
        super().__init__()
        self._text = ""

    def text(self):
        return self._text

    def setText(self, text):
        self._text = text
        self.dataChanged.emit()


class HistoryTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet()
        self.clipboard = FakeClipboard()
        self.history = cm.ClipboardHistory(self.prefs, self.clipboard)

    def test_newest_first_without_repeats(self):
        for text in ("one", "two", "", "one", "three"):
            self.clipboard.setText(text)
        self.assertEqual(self.history.entries(), ["three", "one", "two"])
        self.history.clear()
        self.assertEqual(self.history.entries(), [])

    def test_max_entries(self):
        self.prefs.set(cm.MAX_ENTRIES_PREF, 3)
        for i in range(6):
            self.clipboard.setText(f"t{i}")
        self.assertEqual(self.history.entries(), ["t5", "t4", "t3"])
        self.prefs.set(cm.MAX_ENTRIES_PREF, "nonsense")
        self.clipboard.setText("x")
        self.assertEqual(len(self.history.entries()), 4)

    def test_crop(self):
        self.assertEqual(cm._crop_center("abcdefghij", 5), "ab\u2026ij")
        self.assertEqual(cm._crop_center("abc", 5), "abc")


class PopupTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.editor import CodeEditor
        self.clipboard = FakeClipboard()
        cm.reset(cm.ClipboardHistory(PrefSet(), self.clipboard))
        self.addCleanup(cm.reset)
        self.editor = CodeEditor()
        self.editor.resize(500, 300)
        self.editor.show()
        self.addCleanup(self._drop_editor)
        self.editor.setText("hello world")
        for text in ("first", "zweite \u00e4", "third"):
            self.clipboard.setText(text)

    def _drop_editor(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        self.editor.close()
        self.editor.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        _app.processEvents()

    def test_nothing_without_history(self):
        cm.history().clear()
        self.assertIsNone(cm.open_popup(self.editor))

    def test_pick_with_keys(self):
        self.editor.setSel(5, 5)
        popup = cm.open_popup(self.editor)
        self.assertEqual([popup.item(i).text() for i in range(popup.count())], ["third", "zweite \u00e4", "first"])
        self.assertEqual(popup.currentRow(), 0)
        QTest.keyClick(popup, Qt.Key.Key_Down)
        QTest.keyClick(popup, Qt.Key.Key_Return)
        self.assertEqual(self.editor.getText(), "hellozweite \u00e4 world")
        self.assertEqual(self.editor.currentPos(), 5 + len("zweite \u00e4".encode()))
        self.assertIsNone(cm.current_popup())
        self.editor.undo()
        self.assertEqual(self.editor.getText(), "hello world")

    def test_replaces_selection(self):
        self.editor.setSel(6, 11)
        popup = cm.open_popup(self.editor)
        QTest.keyClick(popup, Qt.Key.Key_Tab)
        self.assertEqual(self.editor.getText(), "hello third")

    def test_escape_and_typing_close(self):
        self.editor.setSel(0, 0)
        popup = cm.open_popup(self.editor)
        QTest.keyClick(popup, Qt.Key.Key_Escape)
        self.assertIsNone(cm.current_popup())
        self.assertEqual(self.editor.getText(), "hello world")
        popup = cm.open_popup(self.editor)
        QTest.keyClicks(popup, "x")
        self.assertIsNone(cm.current_popup())
        self.assertEqual(self.editor.getText(), "xhello world")

    def test_second_open_replaces_the_first(self):
        first = cm.open_popup(self.editor)
        second = cm.open_popup(self.editor)
        self.assertIsNot(first, second)
        self.assertIs(cm.current_popup(), second)
        second.close()


if __name__ == "__main__":
    unittest.main()
