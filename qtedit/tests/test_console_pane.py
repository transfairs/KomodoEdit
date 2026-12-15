import json
import logging
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from qtedit import console_pane  # noqa: E402
from qtedit.console_pane import ConsolePane  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FakeWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("main")
        self.current = "the editor"

    def _editor(self):
        return self.current


class ConsoleTestCase(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()
        self.prefs = PrefSet()
        self.pane = ConsolePane(self.window, self.prefs)
        self.pane.clear()  # the log so far
        self.pane.resize(600, 300)

    def tearDown(self):
        self.pane.deleteLater()
        self.window.deleteLater()
        _app.processEvents()

    def run_input(self, text):
        self.pane.input.setPlainText(text)
        self.key(Qt.Key.Key_Return)

    def key(self, key, modifiers=Qt.KeyboardModifier.NoModifier):
        self.pane.input.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, modifiers))

    def rows(self):
        out = self.pane.output
        return [(out.topLevelItem(i).text(0), out.topLevelItem(i).text(1))
                for i in range(out.topLevelItemCount())]

    def test_expressions_and_statements(self):
        self.run_input("1 + 2")
        self.run_input("x = 'hi'")
        self.run_input("print(x * 2)")
        self.run_input("window.windowTitle(), editor")
        self.assertEqual(self.rows(), [
            (">", "1 + 2"), ("<", "int 3"),
            (">", "x = 'hi'"),
            (">", "print(x * 2)"), ("log", "hihi"),
            # formatComplex: members shortened to 10 characters
            (">", "window.windowTitle(), editor"), ("<", "tuple ['main', 'the edito ..]"),
        ])
        self.assertEqual(self.pane.input.toPlainText(), "")

    def test_exceptions_expand_to_their_trace(self):
        self.run_input("def f():\n    return 1 / 0")
        self.run_input("f()")
        out = self.pane.output
        item = out.topLevelItem(out.topLevelItemCount() - 1)
        self.assertEqual(item.text(0), "exc")
        self.assertEqual(item.text(1), "ZeroDivisionError: division by zero (file: <console>, line: 2)")
        self.assertEqual(item.child(0).text(1), "  Stack Trace:")
        self.assertGreater(item.childCount(), 2)

    def test_objects_expand(self):
        self.run_input("{'b': 1, 'a': [1, 2]}")
        item = self.pane.output.topLevelItem(1)
        self.assertEqual(item.text(1), "dict {'a': list, 'b': 1}")
        item.setExpanded(True)
        self.assertEqual([item.child(i).text(1) for i in range(item.childCount())],
                         ["'a': list [1, 2]", "'b': int 1"])
        long_text = "x" * 80
        self.run_input(repr(long_text))
        item = self.pane.output.topLevelItem(3)
        self.assertEqual(item.text(1), "str '" + "x" * 49 + " ..")
        self.assertEqual(item.child(0).text(1), repr(long_text))

    def test_history(self):
        self.run_input("1")
        self.run_input("2")
        self.assertEqual(json.loads(self.prefs.get(console_pane.HISTORY_PREF)), ["2", "1"])
        self.key(Qt.Key.Key_Up)
        self.assertEqual(self.pane.input.toPlainText(), "2")
        self.key(Qt.Key.Key_Up)
        self.assertEqual(self.pane.input.toPlainText(), "1")
        self.key(Qt.Key.Key_Up)
        self.assertEqual(self.pane.input.toPlainText(), "1")
        self.key(Qt.Key.Key_Down)
        self.assertEqual(self.pane.input.toPlainText(), "2")
        self.key(Qt.Key.Key_Down)
        self.assertEqual(self.pane.input.toPlainText(), "")

    def test_shift_enter_and_tab(self):
        self.pane.input.setPlainText("if True:")
        self.pane.input.moveCursor(self.pane.input.textCursor().MoveOperation.End)
        self.key(Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        self.key(Qt.Key.Key_Tab)
        self.pane.input.insertPlainText("print('in')")
        self.assertEqual(self.pane.input.toPlainText(), "if True:\n    print('in')")
        self.assertGreater(self.pane.input.height(), self.pane.input.fontMetrics().lineSpacing() * 2)
        self.key(Qt.Key.Key_Return)
        self.assertEqual(self.rows()[-1], ("log", "in"))

    def test_clear(self):
        self.run_input("1")
        self.run_input("/clear")
        self.assertEqual(self.rows(), [("<", "Console Cleared")])

    def test_log_messages(self):
        logging.getLogger("qtedit.test").warning("careful")
        logging.getLogger("qtedit.test").info("not shown")
        self.assertEqual(self.rows(), [("wrn", "qtedit.test: careful")])
        later = ConsolePane(self.window, self.prefs)
        self.addCleanup(later.deleteLater)
        self.assertEqual(later.output.topLevelItem(later.output.topLevelItemCount() - 1).text(1),
                         "qtedit.test: careful")

    def test_completions(self):
        self.pane.namespace["thing"] = type("Thing", (), {"alpha": 1, "beta": 2, "_hidden": 3})()
        self.assertEqual(self.pane.auto_complete("thi"), ["thing"])
        self.assertEqual(self.pane.auto_complete("thing.al"), ["alpha"])
        self.assertEqual(self.pane.auto_complete("thing."), ["beta", "alpha"])
        self.assertEqual(self.pane.auto_complete("thing.alpha"), [])
        self.assertEqual(self.pane.auto_complete("f(1).x"), [])  # nothing is called
        self.pane.input.setPlainText("x = thing.al")
        self.pane.input.moveCursor(self.pane.input.textCursor().MoveOperation.End)
        self.pane._select_completion("alpha")
        self.assertEqual(self.pane.input.toPlainText(), "x = thing.alpha")

    def test_suggestion_keys(self):
        self.pane.show()
        self.pane.namespace["thing"] = type("Thing", (), {"alpha": 1, "alps": 2})()
        self.pane.input.setPlainText("thing.al")
        self.pane.input.moveCursor(self.pane.input.textCursor().MoveOperation.End)
        self.pane._suggest()
        self.assertTrue(self.pane.suggestions.isVisible())
        self.key(Qt.Key.Key_Tab)  # the common prefix
        self.assertEqual(self.pane.input.toPlainText(), "thing.alp")
        self.pane._suggest()
        # Listed reversed, the first match by the input and chosen.
        self.assertEqual(self.pane.suggestions.currentItem().text(), "alpha")
        self.key(Qt.Key.Key_Up)
        self.assertEqual(self.pane.suggestions.currentItem().text(), "alps")
        self.key(Qt.Key.Key_Down)
        self.key(Qt.Key.Key_Return)  # takes the suggestion, runs nothing
        self.assertEqual(self.pane.input.toPlainText(), "thing.alpha")
        self.assertFalse(self.pane.suggestions.isVisible())
        self.assertEqual(self.rows(), [])


if __name__ == "__main__":
    unittest.main()
