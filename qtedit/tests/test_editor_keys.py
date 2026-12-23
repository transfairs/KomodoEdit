"""Komodo's editor key commands (editor_keys) and a keybinding scheme's
single keystrokes reaching them from the editor."""
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from qtedit import editor_keys, keybindings, macros  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.main_window import MainWindow  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402

_app = QApplication.instance() or QApplication([])
CTRL = Qt.KeyboardModifier.ControlModifier
ALT = Qt.KeyboardModifier.AltModifier


class EditorKeysTestCase(unittest.TestCase):
    """The command bodies, on a bare editor."""

    def setUp(self):
        self.ed = CodeEditor()
        self.ed.setEOLMode(2)  # LF

    def tearDown(self):
        self.ed.deleteLater()

    def set(self, text, pos=0, anchor=None):
        self.ed.setText(text)
        self.ed.setSel(pos if anchor is None else anchor, pos)

    def text(self):
        return self.ed.getText().rstrip("\0")

    def test_transpose_chars(self):
        self.set("xyz", 1)
        editor_keys.transpose(self.ed)
        self.assertEqual((self.text(), self.ed.currentPos()), ("yxz", 2))
        self.set("xy\n", 2)  # at the line end: the two before, no move
        editor_keys.transpose(self.ed)
        self.assertEqual((self.text(), self.ed.currentPos()), ("yx\n", 2))
        self.set("x\nyz", 2)  # at a line start: the EOL and the next char
        editor_keys.transpose(self.ed)
        self.assertEqual((self.text(), self.ed.currentPos()), ("xy\nz", 3))
        messages = []
        self.set("abc", 2, anchor=0)
        editor_keys.transpose(self.ed, messages.append)
        self.assertEqual(self.text(), "abc")
        self.assertTrue(messages)

    def test_transpose_words(self):
        self.set("one two three", 4)  # at the start of "two": swap back
        editor_keys.transpose_words(self.ed)
        self.assertEqual(self.text(), "two one three")
        self.assertEqual(self.ed.currentPos(), 7)
        self.set("one two three", 5)  # inside "two": swap forward
        editor_keys.transpose_words(self.ed)
        self.assertEqual(self.text(), "one three two")
        self.assertEqual(self.ed.currentPos(), 13)

    def test_kill_line_collects(self):
        self.set("abc def\nnext\n", 4)
        editor_keys.kill_line(self.ed)
        self.assertEqual(self.text(), "abc \nnext\n")
        editor_keys.kill_line(self.ed)  # only the EOL left: it goes too
        self.assertEqual(self.text(), "abc next\n")
        self.assertEqual(QGuiApplication.clipboard().text(), "def\n")

    def test_line_duplicate(self):
        self.set("a\nb\n", 0)
        editor_keys.line_duplicate(self.ed, down=True)
        self.assertEqual(self.text(), "a\na\nb\n")
        self.assertEqual(self.ed.lineFromPosition(self.ed.currentPos()), 1)
        self.set("a\nb\n", 2)
        editor_keys.line_duplicate(self.ed, down=False)
        self.assertEqual(self.text(), "a\nb\nb\n")
        self.assertEqual(self.ed.lineFromPosition(self.ed.currentPos()), 1)
        self.set("x foo y\n", 5, anchor=2)  # an in-line selection: own line below
        editor_keys.line_duplicate(self.ed, down=True)
        self.assertEqual(self.text(), "x foo y\nfoo\n")
        self.assertEqual(self.ed.getSelText().rstrip("\0"), "foo")

    def test_inline_selection_duplicate(self):
        self.set("ab", 2, anchor=0)
        editor_keys.inline_selection_duplicate(self.ed, right=True)
        self.assertEqual(self.text(), "abab")
        self.assertEqual((self.ed.anchor(), self.ed.currentPos()), (2, 4))

    def test_line_delete_selection(self):
        self.set("1\n2\n3\n4\n", 5, anchor=2)
        editor_keys.line_delete(self.ed)
        self.assertEqual(self.text(), "1\n4\n")
        self.assertEqual(self.ed.currentPos(), 2)

    def test_open_and_split_line(self):
        self.set("ab", 1)
        editor_keys.open_line(self.ed)
        self.assertEqual((self.text(), self.ed.currentPos()), ("a\nb", 1))
        self.ed.setUseTabs(False)
        self.set("    abcd", 6)
        editor_keys.split_line(self.ed)
        self.assertEqual(self.text(), "    ab\n      cd")
        self.assertEqual(self.ed.currentPos(), 6)

    def test_delete_blank_lines(self):
        self.set("a\n\n\n\nb\n", 3)  # on a blank line: one stays
        editor_keys.delete_blank_lines(self.ed)
        self.assertEqual(self.text(), "a\n\nb\n")
        self.set("a\n\n\nb\n", 0)  # on a text line: the following go
        editor_keys.delete_blank_lines(self.ed)
        self.assertEqual(self.text(), "a\nb\n")
        self.set("a\n\nb\n", 2)  # an isolated blank line goes
        editor_keys.delete_blank_lines(self.ed)
        self.assertEqual(self.text(), "a\nb\n")

    def test_tab_aware_paste(self):
        self.set("    ", 4)  # the block's own indentation becomes the caret's
        editor_keys.tab_aware_paste(self.ed, "if x:\n  y\n  z")
        self.assertEqual(self.text(), "    if x:\n    y\n    z")
        self.assertEqual(self.ed.currentPos(), 4)

    def test_same_line_word_motion(self):
        self.set("ab\ncd", 3)  # from the line start it may leave the line
        editor_keys.word_left_same_line(self.ed)
        self.assertEqual(self.ed.currentPos(), 2)
        self.set("ab\n  cd", 5)
        editor_keys.word_left_same_line(self.ed)
        self.assertEqual(self.ed.currentPos(), 3)

    def test_shift_always(self):
        self.ed.setUseTabs(False)
        self.ed.setIndent(4)
        self.set("x = 1", 2, anchor=0)
        editor_keys.shift_always(self.ed, 1, self.fail)
        self.assertEqual(self.text(), "    x = 1")
        self.assertEqual((self.ed.anchor(), self.ed.currentPos()), (4, 6))
        editor_keys.shift_always(self.ed, -1, self.fail)
        self.assertEqual(self.text(), "x = 1")

    def test_transient_marks(self):
        messages = []
        self.set("first line\nsecond line\n", 2)
        editor_keys.mark_set(self.ed, messages.append)
        self.ed.gotoPos(15)
        editor_keys.mark_exchange(self.ed, messages.append)
        self.assertEqual(self.ed.currentPos(), 2)
        editor_keys.mark_exchange(self.ed, messages.append)
        self.assertEqual(self.ed.currentPos(), 15)
        editor_keys.copy_region(self.ed)
        self.assertEqual(QGuiApplication.clipboard().text(), "rst line\nseco")
        # The mark follows edits above it.
        self.ed.insertText(0, "new\n")
        self.ed.gotoPos(0)
        editor_keys.mark_move_back(self.ed)
        self.assertEqual(self.ed.currentPos(), 6)
        editor_keys.mark_pop(self.ed, messages.append)
        self.assertEqual(messages[-1], "0 transient marks remaining")
        editor_keys.mark_pop(self.ed, messages.append)
        self.assertEqual(messages[-1], "No transient marks to pop")

    def test_cut_region(self):
        self.set("hello world", 0)
        editor_keys.mark_set(self.ed, lambda _m: None)
        self.ed.gotoPos(5)
        editor_keys.cut_region(self.ed)
        self.assertEqual(self.text(), " world")

    def test_single_keystrokes_skip_native(self):
        bindings = keybindings.Bindings("binding cmd_lineNext Down\nbinding cmd_lineNext Ctrl+N\n"
                                        "binding cmd_end Ctrl+X Ctrl+E\n")
        found = editor_keys.single_keystrokes(bindings, {"cmd_lineNext", "cmd_end"})
        self.assertEqual(found, {"Ctrl+N": "cmd_lineNext"})


class SchemeDispatchTestCase(unittest.TestCase):
    """A scheme's keys in a window's editor."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = os.path.join(self.tmp.name, "a.txt")
        with open(path, "w") as f:
            f.write("hello world\nsecond line\n")
        prefs = get_global_prefs()
        self.addCleanup(prefs.delete, keybindings.PREF)
        prefs.set(keybindings.PREF, "Emacs")
        self.window = MainWindow(restore=False)
        self.window.open_file(path)
        self.window.show()  # window shortcuts need a shown window
        self.ed = self.window._editor()
        QWidget.setFocus(self.ed)
        _app.processEvents()

    def tearDown(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        _app.processEvents()
        self.tmp.cleanup()

    def test_emacs_keys(self):
        self.ed.gotoPos(0)
        QTest.keyClick(self.ed, Qt.Key.Key_E, CTRL)
        self.assertEqual(self.ed.currentPos(), 11)
        QTest.keyClick(self.ed, Qt.Key.Key_N, CTRL)
        self.assertEqual(self.ed.lineFromPosition(self.ed.currentPos()), 1)
        QTest.keyClick(self.ed, Qt.Key.Key_A, CTRL)
        self.assertEqual(self.ed.currentPos(), 12)
        QTest.keyClick(self.ed, Qt.Key.Key_F, CTRL)
        self.assertEqual(self.ed.currentPos(), 13)
        QTest.keyClick(self.ed, Qt.Key.Key_B, ALT)
        self.assertEqual(self.ed.currentPos(), 12)
        QTest.keyClick(self.ed, Qt.Key.Key_K, CTRL)
        self.assertEqual(self.ed.getText().rstrip("\0"), "hello world\n\n")

    def test_emacs_chord(self):
        """Ctrl+X Ctrl+X, a chord, is a window shortcut."""
        self.ed.gotoPos(0)
        QTest.keyClick(self.ed, Qt.Key.Key_Space, CTRL)
        QTest.keyClick(self.ed, Qt.Key.Key_E, CTRL)
        QTest.keyClick(self.ed, Qt.Key.Key_X, CTRL)
        QTest.keyClick(self.ed, Qt.Key.Key_X, CTRL)
        self.assertEqual(self.ed.currentPos(), 0)

    def test_native_keys_left_alone(self):
        self.ed.gotoPos(0)
        QTest.keyClick(self.ed, Qt.Key.Key_Right)
        QTest.keyClick(self.ed, Qt.Key.Key_Return)
        self.assertEqual(self.ed.getText().rstrip("\0")[:3], "h\ne")

    def test_recorded_once(self):
        recorder = self.window._macro_recorder
        recorder.start()
        QTest.keyClick(self.ed, Qt.Key.Key_E, CTRL)
        QTest.keyClick(self.ed, Qt.Key.Key_Left)
        recorder.stop()
        code = recorder.code()
        self.assertEqual(code.count("cmd_end"), 1)
        self.assertEqual(code.count("cmd_left"), 1)
        self.assertEqual(recorder.mode, macros.STOPPED)

    def test_every_listed_command_exists(self):
        """Komodo's editor key commands all run something now."""
        commands = self.window._komodo_commands()
        extra = ["cmd_home", "cmd_killLine", "cmd_transientMarkSet", "cmd_newlinePrevious",
                 "cmd_deleteBlankLines"]
        for name in list(editor_keys.SIMPLE) + extra:
            self.assertIn(name, commands)


if __name__ == "__main__":
    unittest.main()
