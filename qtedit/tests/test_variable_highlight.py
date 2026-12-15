import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import variable_highlight  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402

_app = QApplication.instance() or QApplication([])

TEXT = "def f(abc):\n    abc = abc + 1  # abc\n    return abcd, x.abc\n"


def highlighted(ed):
    result, pos = [], 0
    while pos < ed.length():
        end = ed.indicatorEnd(variable_highlight.INDICATOR, pos)
        if ed.indicatorValueAt(variable_highlight.INDICATOR, pos):
            result.append(pos)
        if end <= pos:
            break
        pos = end
    return result


class HighlightTestCase(unittest.TestCase):
    def setUp(self):
        self.ed = CodeEditor()
        self.ed.set_lexer_for_filename("x.py", "")
        self.ed.setText(TEXT)
        self.ed.gotoPos(7)

    def tearDown(self):
        self.ed.deleteLater()

    def test_auto_skips_comments_and_longer_words(self):
        self.assertTrue(self.ed.variable_highlighter.highlight("mouse"))
        self.assertEqual(highlighted(self.ed), [6, 16, 22, 56])

    def test_manual_takes_comments_too(self):
        self.assertTrue(self.ed.variable_highlighter.highlight("manual"))
        self.assertEqual(highlighted(self.ed), [6, 16, 22, 33, 56])

    def test_auto_needs_a_variable_and_min_length(self):
        self.ed.gotoPos(1)  # "def"
        self.assertFalse(self.ed.variable_highlighter.highlight("mouse"))
        self.ed.setText("x = x + 1\n")
        self.ed.gotoPos(0)
        self.assertFalse(self.ed.variable_highlighter.highlight("mouse"))
        self.ed.prefs.set("codeintel_highlight_variables_min_auto_length", 1)
        self.assertTrue(self.ed.variable_highlighter.highlight("mouse"))
        self.assertEqual(highlighted(self.ed), [0, 4])

    def test_selection_other_than_the_word(self):
        self.ed.setSel(6, 8)
        self.assertFalse(self.ed.variable_highlighter.highlight("manual"))
        self.ed.setSel(6, 9)
        self.assertTrue(self.ed.variable_highlighter.highlight("manual"))

    def test_scope_and_definitions(self):
        own = {"name": "abc", "line": 1, "ilk": "argument", "scopestart": 1, "scopeend": 2}
        other = dict(own, line=3, ilk="variable")
        defns = {9: [own], 19: [own], 25: [own], 59: [other]}
        asked = []

        def defns_at(pos, callback):
            asked.append(pos)
            callback(defns.get(pos, []))
        self.ed.variable_highlighter = variable_highlight.VariableHighlighter(self.ed, defns_at, lambda: True)
        self.assertTrue(self.ed.variable_highlighter.highlight("mouse"))
        # Lines 1-2 are the scope: line 3's x.abc isn't looked at.
        self.assertEqual(asked, [9, 9, 19, 25])
        self.assertEqual(highlighted(self.ed), [6, 16, 22])

    def test_mouse_click_highlights(self):
        self.ed.resize(400, 200)
        self.ed.show()
        QTest.qWaitForWindowExposed(self.ed)
        point = QPoint(self.ed.pointXFromPosition(17) + 1, self.ed.pointYFromPosition(17) + 3)
        QTest.mouseClick(self.ed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
        self.assertEqual(highlighted(self.ed), [6, 16, 22, 56])
        self.ed.prefs.set("codeintel_highlight_variables_auto_mouse", False)
        variable_highlight.clear(self.ed)
        QTest.mouseClick(self.ed.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
        self.assertEqual(highlighted(self.ed), [])

    def test_typing_highlights_after_the_delay(self):
        self.ed.prefs.set("codeintel_highlight_variables_auto_keyboard", True)
        self.ed.prefs.set("codeintel_highlight_variables_auto_delay", 0)
        self.ed.gotoPos(9)
        self.ed.addText(1, "x")
        self.ed.deleteBack()
        QTest.qWait(20)
        self.assertEqual(highlighted(self.ed), [6, 16, 22, 56])
        self.ed.gotoPos(TEXT.index("# abc") + 5)  # in the comment: nothing
        self.ed.addText(1, " ")
        QTest.qWait(20)
        self.assertEqual(highlighted(self.ed), [])


if __name__ == "__main__":
    unittest.main()
