import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from qtedit import prefs, soft_chars  # noqa: E402
from tests.test_indentation import EditorKeysTestCase  # noqa: E402


class SoftCharsTestCase(EditorKeysTestCase):
    """Komodo's soft characters with its default prefs."""

    def keys(self, language, text, keys):
        """Like type(), with "\\t" Tab and "\\x1b" Escape, and the soft
        characters shown as <...>."""
        self.type(language, text, "")
        special = {"\t": Qt.Key.Key_Tab, "\x1b": Qt.Key.Key_Escape, "\n": Qt.Key.Key_Return,
                   "\b": Qt.Key.Key_Backspace}
        for key in keys:
            if key in special:
                QTest.keyClick(self.editor, special[key])
            else:
                QTest.keyClicks(self.editor, key)
        return self.marked()

    def marked(self):
        ed = self.editor
        raw = ed.current_text().encode("utf-8")
        out, pos = [], ed.currentPos()
        for i in range(len(raw) + 1):
            if i == pos:
                out.append("|")
            if i < len(raw):
                ch = raw[i:i + 1].decode("utf-8", errors="replace")
                out.append(f"<{ch}>" if soft_chars.is_soft(ed, i) else ch)
        return "".join(out)

    def test_brackets_get_soft_partners(self):
        self.assertEqual(self.keys("Python", "x = |", "foo("), "x = foo(|<)>")
        self.assertEqual(self.keys("Python", "x = |", "["), "x = [|<]>")
        self.assertEqual(self.keys("Python", "x = |", "f(["), "x = f([|<]><)>")

    def test_typing_over(self):
        self.assertEqual(self.keys("Python", "x = |", "foo(1)"), "x = foo(1)|")
        self.assertEqual(self.keys("Python", "x = |", "f([1])"), "x = f([1])|")

    def test_only_at_end_of_line(self):
        self.assertEqual(self.keys("Python", "x = | + y", "("), "x = (| + y")
        prefs.get_global_prefs().set("enableSmartSoftCharactersInsideLine", True)
        self.assertEqual(self.keys("Python", "x = | + y", "("), "x = (|<)> + y")
        self.assertEqual(self.keys("Python", "x = |y", "("), "x = (|y")

    def test_quotes(self):
        self.assertEqual(self.keys("Python", "x = |", '"'), 'x = "|<">')
        self.assertEqual(self.keys("Python", "x = |", '"ab"'), 'x = "ab"|')
        self.assertEqual(self.keys("Text", "x = |", '"'), 'x = "|')  # unstyled: none

    def test_backspace_removes_the_pair(self):
        self.assertEqual(self.keys("Python", "x = |", "(\b"), "x = |")
        self.assertEqual(self.keys("Python", "x = |", '"\b'), "x = |")

    def test_tab_skips_and_escape_hardens(self):
        self.assertEqual(self.keys("Python", "x = |", "f([\t"), "x = f([])|")
        self.assertEqual(self.keys("Python", "x = |", "f(\x1b"), "x = f(|)")

    def test_return_between_braces(self):
        self.assertEqual(self.keys("JavaScript", "if (x) |", "{\n"), "if (x) {\n    |\n}")
        self.assertEqual(self.keys("Python", "x = |", "f(\n"), "x = f(\n    |\n)")

    def test_brace_above_indented_line(self):
        """_acceptUnlessNextLineIsIndented: no soft "}" when the next
        line is indented under this one."""
        self.assertEqual(self.keys("JavaScript", "if (x) |\n    y();", "{"), "if (x) {|\n    y();")
        self.assertEqual(self.keys("JavaScript", "if (x) |\ny();", "{"), "if (x) {|<}>\ny();")

    def test_pref_off(self):
        prefs.get_global_prefs().set("editSmartSoftCharacters", False)
        self.assertEqual(self.keys("Python", "x = |", "("), "x = (|")


if __name__ == "__main__":
    unittest.main()
