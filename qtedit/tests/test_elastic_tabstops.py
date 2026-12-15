import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import elastic_tabstops  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402

_app = QApplication.instance() or QApplication([])


class ElasticTabstopsTestCase(unittest.TestCase):
    def setUp(self):
        self.editor = CodeEditor()
        self.editor.prefs.set("useSmartTabs", False)
        self.editor.prefs.set("tabWidth", 4)

    def tearDown(self):
        self.editor.deleteLater()
        _app.processEvents()

    def stops(self, line):
        result = []
        position = 0
        while True:
            position = self.editor.getNextTabStop(line, position)
            if not position:
                return result
            result.append(position)

    def cell(self, text):
        """_calcTabWidth for a cell of `text`."""
        e = self.editor
        width = e.textWidth(e.styleAt(0), text)
        minimum = e.tabWidth() * e.textWidth(32, " ") - elastic_tabstops.TAB_WIDTH_PADDING
        return max(width, minimum) + elastic_tabstops.TAB_WIDTH_PADDING

    def enable(self, text):
        self.editor.setText(text)
        self.editor.prefs.set("enableElasticTabstops", True)

    def test_off_by_default(self):
        self.editor.setText("a" * 20 + "\tb\nc\td\n")
        self.assertEqual(self.stops(0), [])

    def test_a_column_takes_its_widest_cell(self):
        wide = "w" * 20
        self.enable(f"a\tb\n{wide}\tc\tx\nd\te\tyyyyyyyyyyyyyyyyyy\tz\n\nq\tr\n")
        first = self.cell(wide)
        self.assertEqual(self.stops(0), [first])
        self.assertEqual(self.stops(1), [first, first + self.cell("c")])
        self.assertEqual(self.stops(2), [first, first + self.cell("e"),
                                         first + self.cell("e") + self.cell("y" * 18)])
        # After a line without tabs a new block starts.
        self.assertEqual(self.stops(4), [self.cell("q")])

    def test_typing_restretches_the_block(self):
        self.enable("a\tb\nc\td\n")
        self.assertEqual(self.stops(1), [self.cell("a")])
        self.editor.insertText(0, "a" * 30)
        self.assertEqual(self.stops(1), [self.cell("a" * 31)])
        self.editor.deleteRange(0, 30)
        self.assertEqual(self.stops(1), [self.cell("a")])

    def test_a_new_line_joins_the_block(self):
        self.enable("a\tb\n")
        self.editor.insertText(self.editor.length(), "much longer text\tc\n")
        self.assertEqual(self.stops(0), [self.cell("much longer text")])

    def test_tab_width_is_the_minimum(self):
        self.enable("a\tb\n")
        narrow = self.stops(0)
        self.editor.prefs.set("tabWidth", 16)
        self.assertEqual(self.stops(0), [self.cell("a")])
        self.assertGreater(self.stops(0)[0], narrow[0])

    def test_turning_it_off_clears_the_stops(self):
        self.enable("a" * 20 + "\tb\n")
        self.assertTrue(self.stops(0))
        self.editor.prefs.set("enableElasticTabstops", False)
        self.assertEqual(self.stops(0), [])


if __name__ == "__main__":
    unittest.main()
