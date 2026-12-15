import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import indentation, prefs  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402

_app = QApplication.instance() or QApplication([])


class EditorKeysTestCase(unittest.TestCase):
    """A CodeEditor over fresh prefs (Komodo's defaults), driven by keys."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._saved = prefs._global_prefs
        prefs._global_prefs = prefs.GlobalPrefSet(os.path.join(self._dir.name, "prefs.json"))
        self.editor = CodeEditor()

    def tearDown(self):
        self.editor.deleteLater()
        _app.processEvents()
        prefs._global_prefs = self._saved
        self._dir.cleanup()

    def type(self, language, text, keys):
        """Set `text` ("|" marks the caret), then press `keys`: "\\n"
        Return, "\\b" Backspace, anything else is typed."""
        self.editor.set_komodo_language(language)
        caret = len(text[:text.index("|")].encode("utf-8"))
        self.editor.setText(text.replace("|", "", 1))
        self.editor.gotoPos(caret)
        for key in keys:
            if key == "\n":
                QTest.keyClick(self.editor, Qt.Key.Key_Return)
            elif key == "\b":
                QTest.keyClick(self.editor, Qt.Key.Key_Backspace)
            else:
                QTest.keyClicks(self.editor, key)
        text = self.editor.current_text()
        pos = self.editor.currentPos()
        raw = text.encode("utf-8")
        return raw[:pos].decode() + "|" + raw[pos:].decode()


class IndentationTestCase(EditorKeysTestCase):
    """Return/Backspace/"}" as in Komodo (Komodo's default prefs: smart
    indent, 4 spaces, backspace dedents, electric braces)."""

    def test_rules_from_komodo(self):
        self.assertEqual(indentation.language_rules("Python")["supportsSmartIndent"], "python")
        self.assertEqual(indentation.language_rules("JavaScript")["indent_open_chars"], "{")
        self.assertEqual(indentation.language_rules("No such")["supportsSmartIndent"], "text")

    def test_python(self):
        self.assertEqual(self.type("Python", "def f():|", "\n"), "def f():\n    |")
        self.assertEqual(self.type("Python", "    x = 1|", "\n"), "    x = 1\n    |")
        self.assertEqual(self.type("Python", "    return x|", "\n"), "    return x\n|")
        self.assertEqual(self.type("Python", "if x:  # why|", "\n"), "if x:  # why\n    |")
        self.assertEqual(self.type("Python", "s = ':'|", "\n"), "s = ':'\n|")

    def test_dedent_on_colon(self):
        self.assertEqual(self.type("Python", "if x:\n    y\n    else|", ":"), "if x:\n    y\n    else:|")
        self.editor.prefs.set("dedentOnColon", True)
        self.assertEqual(self.type("Python", "if x:\n    y\n    else|", ":"), "if x:\n    y\nelse:|")
        self.assertEqual(self.type("Python", "if x:\n    y\n    z|", ":"), "if x:\n    y\n    z:|")

    def test_indent_strings_after_parens(self):
        self.assertEqual(self.type("Python", 'some_function("|', "\n"), 'some_function("\n              |')
        self.editor.prefs.set("indentStringsAfterParens", True)
        self.assertEqual(self.type("Python", 'some_function("|', "\n"), 'some_function("\n    |')

    def test_line_up(self):
        self.assertEqual(self.type("Python", "foo(a,|", "\n"), "foo(a,\n    |")
        self.assertEqual(self.type("Python", "x = foo(|", "\n"), "x = foo(\n    |")
        self.assertEqual(self.type("Python", "foo = (bar and\n       baz)|", "\n"),
                         "foo = (bar and\n       baz)\n|")

    def test_brace_block(self):
        self.assertEqual(self.type("JavaScript", "if (x) {|", "\n"), "if (x) {\n    |")
        self.assertEqual(self.type("JavaScript", "if (x) {|}", "\n"), "if (x) {\n    |\n}")
        self.assertEqual(self.type("JavaScript", "if (x) {\n    y();|", "\n}"),
                         "if (x) {\n    y();\n}|")

    def test_backspace_dedents(self):
        self.assertEqual(self.type("Python", "if x:\n        |", "\b"), "if x:\n    |")
        self.assertEqual(self.type("Python", "x = 1|", "\b"), "x = |")
        prefs.get_global_prefs().set("editBackspaceDedents", False)
        self.assertEqual(self.type("Python", "if x:\n        |", "\b"), "if x:\n       |")

    def test_styles(self):
        prefs.get_global_prefs().set("editAutoIndentStyle", "plain")
        self.assertEqual(self.type("Python", "    def f():|", "\n"), "    def f():\n    |")
        prefs.get_global_prefs().set("editAutoIndentStyle", "none")
        self.assertEqual(self.type("Python", "    def f():|", "\n"), "    def f():\n|")

    def test_text(self):
        self.assertEqual(self.type("Text", "  hello|", "\n"), "  hello\n  |")


if __name__ == "__main__":
    unittest.main()
