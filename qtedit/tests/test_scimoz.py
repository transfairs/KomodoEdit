import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402
from pyside6_scintilla import ScintillaEdit  # noqa: E402

from qtedit import scimoz_api  # noqa: E402
from qtedit.scimoz import SciMoz, SciMozError  # noqa: E402

_app = QApplication.instance() or QApplication([])


class SciMozTestCase(unittest.TestCase):
    def setUp(self):
        self.ed = ScintillaEdit()
        self.addCleanup(self.ed.deleteLater)
        self.ed.setText("abc\ndéf\n")
        self.sm = SciMoz(self.ed)

    def test_attributes(self):
        sm = self.sm
        self.assertEqual(sm.text, "abc\ndéf\n")
        self.assertEqual(sm.textLength, 9)
        self.assertEqual(sm.length, 9)
        sm.currentPos = 2
        sm.anchor = 0
        self.assertEqual(sm.selText, "ab")
        self.assertEqual(sm.selectionStart, 0)
        sm.text = "xyz"
        self.assertEqual(self.ed.getText(), "xyz")
        # A setter with the word in the middle: autoCSetAutoHide.
        sm.autoCAutoHide = False
        self.assertFalse(sm.autoCAutoHide)
        with self.assertRaises(SciMozError):
            sm.textLength = 3

    def test_text_id_counts_changes(self):
        first = self.sm.textId
        self.assertEqual(self.sm.textId, first)
        self.sm.replaceSel("q")
        self.assertEqual(self.sm.textId, first + 1)

    def test_methods_in_komodo_spelling(self):
        sm = self.sm
        self.assertEqual(sm.getLineEndPosition(1), 8)
        self.assertEqual(sm.lineFromPosition(5), 1)
        self.assertEqual(sm.getTextRange(0, 3), "abc")
        self.assertEqual(sm.getWCharAt(5), "é")
        # Characters (UTF-16), not bytes, before byte position 7.
        self.assertEqual(sm.charPosAtPosition(7), 6)
        self.assertEqual(sm.positionAtChar(4, 2), 7)
        self.assertEqual(sm.SC_EOL_LF, 2)
        self.assertEqual(sm.MARGIN_SYMBOLS, 0)

    def test_out_parameters_as_pyxpcom(self):
        self.assertEqual(self.sm.getLine(1), (5, "déf\n"))
        self.sm.gotoPos(6)
        self.assertEqual(self.sm.getCurLine(), (2, "déf\n"))

    def test_out_parameters_for_javascript(self):
        self.assertEqual(self.sm.call_js("getLine", [1, {}]), (5, [(1, "déf\n")]))

    def test_text_and_length_forms(self):
        sm = self.sm
        sm.gotoPos(0)
        sm.addText("1")
        sm.addText(1, "2")  # the old (length, text) form
        self.assertEqual(self.ed.getText()[:2], "12")
        sm.insertText(0, "0")
        self.assertEqual(self.ed.getText()[:3], "012")

    def test_unavailable(self):
        with self.assertRaises(SciMozError):
            self.sm.hookEvents(None, 0)
        self.sm.markClosed()  # a no-op
        with self.assertRaises(AttributeError):
            self.sm.noSuchThing

    def test_every_member_is_reachable(self):
        """Each ISciMoz attribute reads, and each method resolves to the
        binding or a written-out one, except the deliberate gaps."""
        for name in scimoz_api.ATTRIBUTES:
            self.sm.get_attribute(name)
        from qtedit import scimoz
        for name, (_, params) in scimoz_api.METHODS.items():
            if name in scimoz._UNAVAILABLE or name in scimoz._NO_OPS or hasattr(self.sm, "_m_" + name):
                continue
            names = [name, scimoz._without_get(name)]
            self.assertTrue(any(n and callable(getattr(self.ed, n, None)) for n in names), name)
