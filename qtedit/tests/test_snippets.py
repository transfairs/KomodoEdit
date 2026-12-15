import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import editor_commands, snippets, tabstops  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402

_app = QApplication.instance() or QApplication([])


class ParserTestCase(unittest.TestCase):
    def test_fields_and_order(self):
        tree = tabstops.parse("for [[%tabstop1:i]] in [[%tabstop2:x]]:\n  [[%tabstop1]][[%tabstop]]")
        table = tree.insertion_table
        self.assertEqual([(n.is_backref, n.backref_number, n.is_anchor) for n in table],
                         [(True, 1, True), (True, 2, True), (True, 1, False), (False, None, False)])
        self.assertEqual(table[3].indicator, tabstops.TSZW)
        # Touching fields never share an indicator.
        touching = tabstops.parse("[[%tabstop:a]][[%tabstop:b]]").insertion_table
        self.assertNotEqual(touching[0].indicator, touching[1].indicator)
        self.assertEqual(tree.backrefs, {1: "i", 2: "x"})

    def test_escapes_soft_and_nesting(self):
        tree = tabstops.parse(r"[[%tabstop:a\]b]][[%soft:)]]")
        self.assertEqual(tree.nodes[0].text, "a]b")
        self.assertIsInstance(tree.nodes[1], tabstops.SoftChars)
        nested = tabstops.parse("[[%tabstop:a[[%tabstop:b]]c]]").nodes[0]
        self.assertIsInstance(nested, tabstops.Nested)
        self.assertEqual([type(n).__name__ for n in nested.nodes], ["Plain", "Field", "Plain"])

    def test_errors(self):
        with self.assertRaises(tabstops.LiveTextParserError):
            tabstops.parse("[[%tabstop:x")
        with self.assertRaises(tabstops.LiveTextParserError):
            tabstops.parse("[[%tabstopx]]")
        tree = tabstops.parse("[[%tabstop1:x]] [[%tabstop1:y]]")
        self.assertEqual(len(tree.warnings), 1)
        self.assertTrue(tabstops.text_has_tabstops("a [[%tabstop:b]]"))
        self.assertFalse(tabstops.text_has_tabstops("a [[%s]]"))


class SnippetTestCase(unittest.TestCase):
    def setUp(self):
        self.ed = CodeEditor()
        self.alerts, self.notes = [], []

    def tearDown(self):
        self.ed.deleteLater()

    def text(self):
        return bytes(self.ed.getText(self.ed.length() + 1)).decode().rstrip("\0")

    def insert(self, value, start="", caret=0, sel=None, **attrs):
        self.ed.setText(start)
        self.ed.setSel(*(sel or (caret, caret)))
        return snippets.insert(self.ed, snippets.Snippet("t", value, **attrs), prefs={},
                               alert=lambda m, t=None: self.alerts.append(m), notify=self.notes.append)

    def settle(self):
        for _ in range(3):
            _app.processEvents()

    def test_plain_text_and_percent(self):
        self.assertFalse(self.insert("a%%b", "xy", 1))
        self.assertEqual(self.text(), "xa%by")
        self.assertEqual(self.ed.currentPos(), 4)

    def test_set_selection_markers_and_relative_indent(self):
        self.insert("if x:\n    !@#_anchor\n    pass!@#_currentPos", "    \n", 4,
                    indent_relative=True, set_selection=True)
        self.assertEqual(self.text(), "    if x:\n        \n        pass\n")
        self.assertEqual(self.ed.anchor(), 18)
        self.assertEqual(self.ed.currentPos(), 31)

    def test_word_and_selection(self):
        self.insert("<b>[[%w]]</b>", "hello world", 7)
        self.assertEqual(self.text(), "hello <b>world</b>")
        self.insert("([[%s]])", "abc", sel=(0, 2))
        self.assertEqual(self.text(), "(ab)c")
        self.insert("([[%s]])", "abc", 0)
        self.assertEqual(self.text(), "abc")
        self.assertIn("expects a selection", self.alerts[-1])

    def test_eol_follows_buffer(self):
        self.ed.setEOLMode(0)  # CRLF
        self.insert("a\nb")
        self.assertEqual(self.text(), "a\r\nb")

    def test_ejs_refused(self):
        self.insert("<%= 1 %>", treat_as_ejs=True)
        self.assertEqual(self.text(), "")
        self.assertIn("EJS", self.notes[-1])

    def test_parse_error_alerts(self):
        self.assertFalse(self.insert("[[%tabstop:x"))
        self.assertIn("parsing error", self.alerts[-1])

    def test_soft_characters(self):
        self.insert("f([[%soft:)]]")
        self.assertEqual(self.text(), "f()")
        self.assertTrue(self.ed.indicatorValueAt(tabstops.SOFT_CHAR, 2))

    def test_tabstops_and_linked_fields(self):
        self.assertTrue(self.insert("for [[%tabstop1:i]] in [[%tabstop2:r]]:\n    p([[%tabstop1]])[[%tabstop]]",
                                    "x\n", 2))
        self.assertEqual(self.text(), "x\nfor i in r:\n    p(i)\n")
        self.assertEqual((self.ed.selectionStart(), self.ed.selectionEnd()), (6, 7))
        QTest.keyClicks(self.ed, "k")
        self.settle()
        QTest.keyClicks(self.ed, "ey")
        self.settle()
        self.assertEqual(self.text(), "x\nfor key in r:\n    p(key)\n")
        editor_commands.indent(self.ed)
        self.assertEqual((self.ed.selectionStart(), self.ed.selectionEnd()), (13, 14))
        self.assertFalse(self.ed.in_linked_tabstop)
        QTest.keyClicks(self.ed, "xs")
        self.settle()
        self.assertEqual(self.text(), "x\nfor key in xs:\n    p(key)\n")
        editor_commands.indent(self.ed)
        self.assertEqual(self.ed.currentPos(), self.text().index(")\n") + 1)
        self.assertEqual(self.ed.tabstop_table, [])
        # No fields left: Tab indents again.
        editor_commands.indent(self.ed)
        self.assertIsNone(self.ed.tabstop_table)

    def test_escape_clears_fields(self):
        self.insert("[[%tabstop:a]] [[%tabstop:b]]")
        editor_commands.cancel(self.ed)
        self.assertIsNone(self.ed.tabstop_table)
        self.assertFalse(any(self.ed.indicatorValueAt(i, 2) for i in range(tabstops.TSZW, tabstops.TS5 + 1)))

    def test_nested_field(self):
        self.insert("[[%tabstop:a[[%tabstop:b]]c]]d")
        self.assertEqual((self.ed.anchor(), self.ed.currentPos()), (0, 3))
        editor_commands.indent(self.ed)
        self.assertEqual((self.ed.anchor(), self.ed.currentPos()), (1, 2))


class CompleteWordTestCase(unittest.TestCase):
    def setUp(self):
        self.ed = CodeEditor()

    def tearDown(self):
        self.ed.deleteLater()

    def text(self):
        return bytes(self.ed.getText(self.ed.length() + 1)).decode().rstrip("\0")

    def test_cycles_through_buffer_words(self):
        self.ed.setText("alpha alpine\nal\nalbum")
        self.ed.gotoPos(15)
        self.assertTrue(editor_commands.complete_word(self.ed))
        self.assertEqual(self.text(), "alpha alpine\nalpine\nalbum")
        editor_commands.complete_word(self.ed)
        self.assertEqual(self.text(), "alpha alpine\nalpha\nalbum")
        editor_commands.complete_word(self.ed)
        self.assertEqual(self.text(), "alpha alpine\nalbum\nalbum")
        editor_commands.complete_word(self.ed)
        self.assertEqual(self.text(), "alpha alpine\nal\nalbum")
        editor_commands.complete_word(self.ed, backwards=True)
        self.assertEqual(self.text(), "alpha alpine\nalbum\nalbum")

    def test_tab_completes(self):
        self.ed.setText("value\nva")
        self.ed.gotoPos(8)
        editor_commands.indent(self.ed, tab_completes=True)
        self.assertEqual(self.text(), "value\nvalue")
        self.ed.setText("x\nva")
        self.ed.gotoPos(4)
        editor_commands.indent(self.ed, tab_completes=True)
        self.assertNotEqual(self.text(), "x\nva")
        self.assertTrue(self.text().startswith("x\nva"))


if __name__ == "__main__":
    unittest.main()
