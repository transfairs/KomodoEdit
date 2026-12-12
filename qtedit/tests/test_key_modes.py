import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from qtedit import key_modes
from qtedit.editor import CodeEditor

_app = QApplication.instance() or QApplication([])


class KeyModesTestCase(unittest.TestCase):
    def setUp(self):
        self.editor = CodeEditor()

    def tearDown(self):
        self.editor.deleteLater()
        _app.processEvents()

    def text(self):
        return self.editor.current_text()

    def test_raw_key(self):
        key_modes.RawKeyMode(self.editor)
        QTest.keyClick(self.editor, Qt.Key.Key_Tab)
        key_modes.RawKeyMode(self.editor)
        QTest.keyClick(self.editor, Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(self.editor, Qt.Key.Key_A)
        self.assertEqual(self.text(), "\t\x0ca")

    def test_repeat_typed_character(self):
        mode = key_modes.RepeatMode(self.editor)
        QTest.keyClicks(self.editor, "12x")
        self.assertFalse(mode.active)
        self.assertEqual(self.text(), "x" * 12)

    def test_repeat_default_factor_multiply_and_take(self):
        mode = key_modes.RepeatMode(self.editor)
        messages = []
        mode.message.connect(messages.append)
        mode.multiply()
        self.assertEqual(messages, ["Number of Repeats: 16"])
        self.assertEqual(mode.take_count(), 16)
        self.assertFalse(mode.active)

    def test_repeat_editor_key(self):
        self.editor.setText("abcdef")
        self.editor.gotoPos(0)
        key_modes.RepeatMode(self.editor)
        QTest.keyClicks(self.editor, "3")
        QTest.keyClick(self.editor, Qt.Key.Key_Right)
        self.assertEqual(self.editor.currentPos(), 3)
