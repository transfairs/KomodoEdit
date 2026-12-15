import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import tag_match  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])

TEXT = ('<html>\n  <body class="x">\n    <div><p>hi</p></div>\n    <br/>\n'
        '    <div>\n      <div>in</div>\n    </div>\n  </body>\n</html>\n')


def prefs(**values):
    result = PrefSet()
    for name, value in values.items():
        result.set(name, value)
    return result


class TagMatchTestCase(unittest.TestCase):
    def setUp(self):
        self.ed = CodeEditor()
        self.ed.setText(TEXT)
        self.assertTrue(self.ed.set_komodo_language("HTML"))
        self.prefs = prefs(showMatchingTagsOnClick=True, showMatchingTags_constrainSearchInViewPort=False,
                           showMatchingTags_clearInterval=1000, editMatchingTags=True)

    def at(self, sub, offset=0, nth=0):
        pos = -1
        for _ in range(nth + 1):
            pos = TEXT.index(sub, pos + 1)
        return pos + offset

    def test_start_and_end_tags_match(self):
        found = tag_match.find_matching_tag(self.ed, self.at("<body", 2))
        self.assertEqual(found, (True, self.at("<body"), self.at('"x">', 3), self.at("</body>"),
                                 self.at("</body>", 6)))
        self.assertEqual(tag_match.find_matching_tag(self.ed, self.at("</body>", 3))[1:], found[1:])
        self.assertFalse(tag_match.find_matching_tag(self.ed, self.at("</body>", 3))[0])

    def test_nested_tags_of_the_same_name(self):
        outer = tag_match.find_matching_tag(self.ed, self.at("<div>", 2, nth=1))
        self.assertEqual(outer[3], self.at("</div>", 0, nth=2))
        inner = tag_match.find_matching_tag(self.ed, self.at("</div>", 3, nth=1))
        self.assertEqual(inner[1], self.at("<div>", 0, nth=2))

    def test_between_tags_and_outside(self):
        # </p>|</div>: the tag on the left.
        found = tag_match.find_matching_tag(self.ed, self.at("</p>", 4))
        self.assertEqual(found[1], self.at("<p>"))
        # <div>|<p>: the tag on the right.
        found = tag_match.find_matching_tag(self.ed, self.at("<p>"))
        self.assertEqual(found[1], self.at("<p>"))
        self.assertIsNone(tag_match.find_matching_tag(self.ed, self.at("<br/>", 2)))

    def test_click_flashes_the_matching_tag(self):
        self.ed.gotoPos(self.at("<body", 3))
        start, end = tag_match.flash(self.ed, self.prefs)
        self.assertEqual((start, end), (self.at("</body>"), self.at("</body>", 7)))
        self.assertEqual(self.ed.indicatorValueAt(tag_match.INDICATOR, start + 1), 1)
        tag_match.clear(self.ed)
        self.assertEqual(self.ed.indicatorValueAt(tag_match.INDICATOR, start + 1), 0)
        self.prefs.set("showMatchingTagsOnClick", False)
        self.assertIsNone(tag_match.flash(self.ed, self.prefs))

    def test_click_off_a_tag_name_does_nothing(self):
        self.ed.gotoPos(self.at('"x"', 1))
        self.assertIsNone(tag_match.flash(self.ed, self.prefs))

    def test_selecting_a_tag_name_selects_its_match(self):
        start = self.at("<body", 1)
        self.ed.setSelection(start + 4, start)
        self.assertTrue(tag_match.edit_matching_tag(self.ed, self.prefs))
        self.assertEqual(self.ed.selections(), 2)
        end_name = self.at("</body>", 2)
        self.assertEqual((self.ed.selectionNStart(1), self.ed.selectionNEnd(1)), (end_name, end_name + 4))
        QTest.keyClicks(self.ed, "main")
        self.assertIn('<main class="x">', self.ed.current_text())
        self.assertIn("</main>", self.ed.current_text())

    def test_selecting_an_end_tag_name_selects_only_the_start_tag_name(self):
        end_name = self.at("</body>", 2)
        self.ed.setSelection(end_name + 4, end_name)
        self.assertTrue(tag_match.edit_matching_tag(self.ed, self.prefs))
        start = self.at("<body", 1)
        self.assertEqual((self.ed.selectionNStart(1), self.ed.selectionNEnd(1)), (start, start + 4))

    def test_partial_names_and_the_pref(self):
        start = self.at("<body", 1)
        self.ed.setSelection(start + 2, start)
        self.assertFalse(tag_match.edit_matching_tag(self.ed, self.prefs))
        self.ed.setSelection(start + 4, start)
        self.prefs.set("editMatchingTags", False)
        self.assertFalse(tag_match.edit_matching_tag(self.ed, self.prefs))

    def test_indentation_guide(self):
        self.ed.setIndentationGuides(1)
        self.ed.gotoPos(self.at("<body", 2))
        self.assertTrue(tag_match.highlight_guide(self.ed))
        self.assertEqual(self.ed.highlightGuide(), 2)
        self.ed.gotoPos(self.at("hi"))
        self.ed.gotoPos(0)
        self.assertFalse(tag_match.highlight_guide(self.ed))  # no indentation

    def test_the_editor_keeps_both_names_while_typing(self):
        for name, value in self.prefs._values.items():
            self.ed.prefs.set(name, value)
        start = self.at("<body", 1)
        self.ed.setSelection(start + 4, start)
        self.ed._on_update_ui(2)  # SC_UPDATE_SELECTION, no mouse button down
        self.assertTrue(self.ed._lite_multicaret)
        self.ed._on_update_ui(2)  # the update for the added selection
        self.assertEqual(self.ed.selections(), 2)
        QTest.keyClicks(self.ed, "main")
        self.ed._on_update_ui(3)
        self.assertIn("</main>", self.ed.current_text())
        QTest.keyClick(self.ed, Qt.Key.Key_Right)
        self.ed._on_update_ui(2)  # only the caret moved
        self.assertEqual(self.ed.selections(), 1)
        self.assertFalse(self.ed._lite_multicaret)

    def test_the_editor_clears_the_flash_after_the_interval(self):
        self.ed.prefs.set("showMatchingTagsOnClick", True)
        self.ed.prefs.set("showMatchingTags_clearInterval", 10)
        self.ed.gotoPos(self.at("<body", 3))
        self.ed._flash_matching_tag()
        self.assertTrue(self.ed._tag_flash_timer.isActive())
        self.ed._tag_flash_timer.timeout.emit()
        self.assertEqual(self.ed.indicatorValueAt(tag_match.INDICATOR, self.at("</body>", 1)), 0)

    def test_matching_delimiter(self):
        ed = CodeEditor()
        ed.setText('x = "abc" + y\n')
        ed.set_lexer_by_name("python")
        ed.colourise(0, -1)
        ed.prefs.set("editMatchingDelimiter", True)
        ed.setSelection(5, 4)  # the opening quote
        ed._on_update_ui(2)
        self.assertEqual(ed.selections(), 2)
        self.assertEqual((ed.selectionNStart(1), ed.selectionNEnd(1)), (8, 9))
        QTest.keyClicks(ed, "'")
        self.assertEqual(ed.current_text(), "x = 'abc' + y\n")
        ed._on_update_ui(3)  # the change: one caret again
        self.assertEqual(ed.selections(), 1)
        ed.setSelection(11, 10)  # "+" is an operator
        ed._on_update_ui(2)
        self.assertEqual(ed.selections(), 1)
        ed.prefs.set("editMatchingDelimiter", False)
        ed.setSelection(9, 8)
        ed._on_update_ui(2)
        self.assertEqual(ed.selections(), 1)

    def test_not_in_plain_text(self):
        ed = CodeEditor()
        ed.setText("<a>x</a>")
        self.assertIsNone(tag_match.xml_rules(ed, 1))
        self.assertIsNone(tag_match.flash(ed, self.prefs))


if __name__ == "__main__":
    unittest.main()
