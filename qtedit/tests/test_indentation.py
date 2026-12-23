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


class CommentIndentationTestCase(EditorKeysTestCase):
    """_inCommentIndent, _finishedBlockComment, _continuationLineIndent
    and _analyzeLineCommentIndent."""

    def shift_return(self, language, text):
        self.editor.set_komodo_language(language)
        self.editor.setText(text.replace("|", "", 1))
        self.editor.gotoPos(len(text[:text.index("|")].encode("utf-8")))
        QTest.keyClick(self.editor, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        raw = self.editor.current_text().encode("utf-8")
        pos = self.editor.currentPos()
        return raw[:pos].decode() + "|" + raw[pos:].decode()

    def test_block_comments_continue(self):
        self.assertEqual(self.type("C++", "/* start|", "\n"), "/* start\n * |")
        self.assertEqual(self.type("JavaScript", "    /**|", "\n"), "    /**\n     *|")
        self.assertEqual(self.type("JavaScript", "/**\n * text|", "\n"), "/**\n * text\n * |")
        self.assertEqual(self.type("CSS", "/* a|", "\n"), "/* a\n * |")
        # Not closed yet, so not styled as a comment by Pygments.
        self.assertEqual(self.type("JavaScript", "/**\n * one|", "\n"), "/**\n * one\n * |")
        self.assertEqual(self.type("JavaScript", "s = '/*';|", "\n"), "s = '/*';\n|")

    def test_after_a_block_comment(self):
        self.assertEqual(self.type("JavaScript", "    /**\n     * x\n     */|", "\n"),
                         "    /**\n     * x\n     */\n    |")
        # A whole comment on one line is like a line comment.
        self.assertEqual(self.type("C++", "  /* one */|", "\n"), "  /* one */\n  |")

    def test_line_comments(self):
        # Return keeps the indent, Shift+Return continues the comment.
        self.assertEqual(self.type("Python", "    # note|", "\n"), "    # note\n    |")
        self.assertEqual(self.shift_return("Python", "    # note|"), "    # note\n    # |")
        self.assertEqual(self.shift_return("JavaScript", "x(); // why|"), "x(); // why\n     // |")
        self.assertEqual(self.shift_return("Python", "### deep|"), "### deep\n### |")

    def test_hanging_comments_end(self):
        # A run of comments hanging off a code line: indent as after it.
        text = "if (x) {   // one\n           // two|"
        self.assertEqual(self.type("JavaScript", text, "\n"), text.replace("|", "") + "\n    |")

    def test_continuation_lines(self):
        self.assertEqual(self.type("Perl", "my $x = 1 + \\|", "\n"), "my $x = 1 + \\\n        |")
        self.assertEqual(self.type("Perl", "  foo \\|", "\n"), "  foo \\\n  |")


class KeywordIndentationTestCase(EditorKeysTestCase):
    """koLanguageKeywordBase and koRubyLanguage."""

    def type_at_end(self, language, text, keys):
        """Like type() with the caret at the end; the result shows it as
        "^" (Ruby's block parameters use "|")."""
        self.editor.set_komodo_language(language)
        self.editor.setText(text)
        self.editor.gotoPos(self.editor.length())
        for key in keys:
            if key == "\n":
                QTest.keyClick(self.editor, Qt.Key.Key_Return)
            else:
                QTest.keyClicks(self.editor, key)
        raw = self.editor.current_text().encode("utf-8")
        pos = self.editor.currentPos()
        return raw[:pos].decode() + "^" + raw[pos:].decode()

    def test_ruby_blocks(self):
        self.assertEqual(self.type("Ruby", "def f|", "\n"), "def f\n    |")
        self.assertEqual(self.type("Ruby", "def f\n    x = 1|", "\n"), "def f\n    x = 1\n    |")
        self.assertEqual(self.type("Ruby", "class A\n    def f|", "\n"), "class A\n    def f\n        |")
        self.assertEqual(self.type_at_end("Ruby", "x.each do |y| puts y end", "\n"), "x.each do |y| puts y end\n^")

    def test_ruby_end_dedents(self):
        self.assertEqual(self.type("Ruby", "def f\n    x\n    en|", "d"), "def f\n    x\nend|")
        text = "class A\n    def f\n        x\n    end|"
        self.assertEqual(self.type("Ruby", text, "\n"), text.replace("|", "") + "\n    |")
        self.assertEqual(self.type("Ruby", "if a\n    b\n    els|", "e"), "if a\n    b\nelse|")

    def test_ruby_modifiers_and_dedenters(self):
        self.assertEqual(self.type("Ruby", "def f\n    return 1|", "\n"), "def f\n    return 1\n|")
        self.assertEqual(self.type("Ruby", "def f\n    return 1 if a|", "\n"),
                         "def f\n    return 1 if a\n    |")
        self.assertEqual(self.type("Ruby", "def f\n    x = 1 unless a|", "\n"),
                         "def f\n    x = 1 unless a\n    |")
        self.assertEqual(self.type("Ruby", "x = if a|", "\n"), "x = if a\n    |")
        self.assertEqual(self.type("Ruby", "while a do|", "\n"), "while a do\n    |")

    def test_ruby_line_up_and_do_header(self):
        self.assertEqual(self.type("Ruby", "foo(a,|", "\n"), "foo(a,\n    |")
        self.assertEqual(self.type_at_end("Ruby", "x.each do |a, b", "|"), "x.each do |a, b|^\nend")
        self.assertEqual(self.type_at_end("Ruby", "x.each do |y|", "\n"), "x.each do |y|\n    ^")
        self.editor.set_komodo_language("Ruby")
        self.editor.setText("x.each do |y\n    z\nend")
        self.editor.gotoPos(len("x.each do |y"))
        QTest.keyClicks(self.editor, "|")
        self.assertEqual(self.editor.current_text(), "x.each do |y|\n    z\nend")

    def test_lua(self):
        self.assertEqual(self.type("Lua", "function f()|", "\n"), "function f()\n    |")
        self.assertEqual(self.type("Lua", "if x then|", "\n"), "if x then\n    |")
        self.assertEqual(self.type("Lua", "if x then y() end|", "\n"), "if x then y() end\n|")
        self.assertEqual(self.type("Lua", "return function()|", "\n"), "return function()\n    |")
        self.assertEqual(self.type("Lua", "if x then\n    y()\n    en|", "d"), "if x then\n    y()\nend|")

    def test_dedent_after_the_keyword(self):
        self.editor.prefs.set("edit.indent.keyword.dedent_on_last_char", False)
        self.assertEqual(self.type("Lua", "if x then\n    y()\n    en|", "d"), "if x then\n    y()\n    end|")
        self.assertEqual(self.type("Lua", "if x then\n    y()\n    end|", " "), "if x then\n    y()\nend |")
        self.assertEqual(self.type("Lua", "if x then\n    y()\n    end|", "\n"), "if x then\n    y()\nend\n|")

    def test_pascal_and_basic(self):
        self.assertEqual(self.type("Pascal", "begin|", "\n"), "begin\n    |")
        self.assertEqual(self.type("VisualBasic", "If x Then|", "\n"), "If x Then\n    |")
        self.assertEqual(self.type("VisualBasic", "Private Sub F()|", "\n"), "Private Sub F()\n    |")


if __name__ == "__main__":
    unittest.main()
