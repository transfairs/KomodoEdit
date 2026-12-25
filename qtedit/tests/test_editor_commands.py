import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import editor_commands as ec  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402

_app = QApplication.instance() or QApplication([])

PYTHON = {"line": ["# ", "#"]}
CPP = {"line": ["//"], "block": [["/*", "*/"]], "markup": "*"}
HTML = {"block": [["<!--", "-->"]]}


class EditorTestCase(unittest.TestCase):
    def setUp(self):
        self.editor = CodeEditor()

    def tearDown(self):
        # Same as test_find_frame.py: leftover widgets stall test_python.py.
        self.editor.deleteLater()
        _app.processEvents()

    def set_text(self, text):
        self.editor.setText(text)

    def text(self):
        return self.editor.current_text()

    def select_lines(self, first, last):
        """Whole lines first..last, ending at the start of the next line."""
        self.editor.setSel(self.editor.positionFromLine(first), self.editor.positionFromLine(last + 1))


class DelimiterLookupTestCase(unittest.TestCase):
    def test_komodo_names_and_pygments_aliases(self):
        self.assertEqual(ec.comment_delimiters(["Python"]), PYTHON)
        # Pygments says "Batchfile", Komodo "Batch".
        self.assertEqual(ec.comment_delimiters(["Batchfile", "batch", "bat"]), {"line": ["rem ", "REM "]})
        self.assertIsNone(ec.comment_delimiters(["NoSuchLanguage"]))

    def test_php_comment_style(self):
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
        self.assertEqual(ec.comment_delimiters(["PHP"])["line"], ["//", "#"])
        prefs.set("phpCommentStyle", "#,//")
        try:
            self.assertEqual(ec.comment_delimiters(["PHP"])["line"], ["#", "//"])
        finally:
            prefs.set("phpCommentStyle", "//,#")


class CommentTestCase(EditorTestCase):
    def test_line_comment_uses_common_indent(self):
        self.set_text("def f():\n    a = 1\n        b = 2\nc\n")
        self.select_lines(1, 2)
        ec.comment(self.editor, PYTHON)
        self.assertEqual(self.text(), "def f():\n    # a = 1\n    #     b = 2\nc\n")

    def test_uncomment_accepts_any_listed_prefix(self):
        self.set_text("    # a\n    #b\nc\n")
        self.select_lines(0, 1)
        ec.uncomment(self.editor, PYTHON)
        self.assertEqual(self.text(), "    a\n    b\nc\n")

    def test_caret_only_comments_its_line_and_keeps_column(self):
        self.set_text("x = 1\ny = 2\n")
        self.editor.gotoPos(8)  # "y |= 2"... column 2 of line 1
        ec.comment(self.editor, PYTHON)
        self.assertEqual(self.text(), "x = 1\n# y = 2\n")
        self.assertEqual(self.editor.currentPos(), 10)

    def test_partial_line_selection_prefers_block(self):
        self.set_text("int a = b + c;\n")
        self.editor.setSel(8, 13)  # "b + c"
        ec.comment(self.editor, CPP)
        self.assertEqual(self.text(), "int a = /*b + c*/;\n")
        ec.uncomment(self.editor, CPP)
        self.assertEqual(self.text(), "int a = b + c;\n")

    def test_block_only_language(self):
        # A selection gets one block comment around it (Komodo checks
        # "no 'line' key and selStart < selEnd" before falling back) ...
        self.set_text("<p>\n<b>\n")
        self.select_lines(0, 1)
        ec.comment(self.editor, HTML)
        self.assertEqual(self.text(), "<!--<p>\n<b>\n-->")
        # ... while a bare caret comments its line with the block pair.
        self.set_text("<p>\n<b>\n")
        self.editor.gotoPos(1)
        ec.comment(self.editor, HTML)
        self.assertEqual(self.text(), "<!--<p>-->\n<b>\n")
        ec.uncomment(self.editor, HTML)
        self.assertEqual(self.text(), "<p>\n<b>\n")

    def test_comment_is_one_undo_step(self):
        self.set_text("a\nb\n")
        self.select_lines(0, 1)
        ec.comment(self.editor, PYTHON)
        self.editor.undo()
        self.assertEqual(self.text(), "a\nb\n")


class RectangleTestCase(EditorTestCase):
    """Komodo's *InRectangleSelection / _convertCaseOfRectangularBlock."""

    def select_rectangle(self, first_line, first_col, last_line, last_col):
        ed = self.editor
        ed.setSelectionMode(ec.SEL_RECTANGLE)
        ed.setRectangularSelectionAnchor(ed.findColumn(first_line, first_col))
        ed.setRectangularSelectionCaret(ed.findColumn(last_line, last_col))

    def rectangle(self):
        ed = self.editor
        return (ed.selectionMode(), ed.column(ed.rectangularSelectionCaret()),
                ed.column(ed.rectangularSelectionAnchor()))

    def test_line_comment_wraps_each_slice(self):
        self.set_text("a = 1 + x\nb = 2 + y\nc = 3\n")
        self.select_rectangle(0, 4, 1, 5)
        ec.comment(self.editor, PYTHON)
        self.assertEqual(self.text(), "a = # 1 + x\nb = # 2 + y\nc = 3\n")
        # The block is selected again, now including the prefix.
        self.assertEqual(self.editor.selectionMode(), ec.SEL_RECTANGLE)
        self.assertEqual(self.editor.lineFromPosition(self.editor.rectangularSelectionCaret()), 0)
        self.assertEqual(self.editor.lineFromPosition(self.editor.rectangularSelectionAnchor()), 1)

    def test_comment_uses_block_pair_and_undoes_in_one_step(self):
        self.set_text("f(aa, bb)\nf(cc, dd)\n")
        self.select_rectangle(0, 2, 1, 4)
        ec.comment(self.editor, HTML)
        self.assertEqual(self.text(), "f(<!--aa-->, bb)\nf(<!--cc-->, dd)\n")
        self.editor.undo()
        self.assertEqual(self.text(), "f(aa, bb)\nf(cc, dd)\n")

    def test_uncomment_each_slice(self):
        self.set_text("x = # 1\ny = #2\nz = 3456\n")
        self.select_rectangle(0, 4, 2, 7)
        ec.uncomment(self.editor, PYTHON)
        self.assertEqual(self.text(), "x = 1\ny = 2\nz = 3456\n")
        self.assertEqual(self.editor.selectionMode(), ec.SEL_RECTANGLE)

    def test_uncomment_keeps_text_around_the_slices(self):
        # Komodo's _uncommentLines replaced each whole line with the
        # uncommented slice, dropping indentation and the text around it.
        self.set_text("    f(#a) + 1\n    g(#b) + 2\n")
        self.select_rectangle(0, 6, 1, 8)
        ec.uncomment(self.editor, PYTHON)
        self.assertEqual(self.text(), "    f(a) + 1\n    g(b) + 2\n")

    def test_uncomment_block_slices(self):
        self.set_text("f(/*aa*/)\nf(/*bb*/)\n")
        self.select_rectangle(0, 2, 1, 8)
        ec.uncomment(self.editor, CPP)
        self.assertEqual(self.text(), "f(aa)\nf(bb)\n")

    def test_convert_case_keeps_rectangle(self):
        self.set_text("abc def\nghi jkl\nmno\n")
        self.select_rectangle(0, 4, 1, 7)
        ec.convert_selection_by_line(self.editor, str.upper)
        self.assertEqual(self.text(), "abc DEF\nghi JKL\nmno\n")
        self.assertEqual(self.rectangle(), (ec.SEL_RECTANGLE, 7, 4))


class TextCommandTestCase(EditorTestCase):
    def test_title_case_and_hex(self):
        self.assertEqual(ec.title_case("hello  wide world"), "Hello  Wide World")
        self.assertEqual(ec.from_hex(ec.to_hex("ä1")), "ä1")

    def test_convert_by_line_keeps_selection(self):
        self.set_text("straße\nab\n")
        self.editor.setSel(0, self.editor.lineEndPosition(1))
        ec.convert_selection_by_line(self.editor, str.upper)
        self.assertEqual(self.text(), "STRASSE\nAB\n")
        self.assertEqual(self.editor.selectionEnd(), self.editor.lineEndPosition(1))

    def test_tabify_whole_buffer_without_selection(self):
        self.set_text("        a\n    b\n\tc  d\n")
        ec.tabify(self.editor, 4)
        self.assertEqual(self.text(), "\t\ta\n\tb\n\tc  d\n")
        ec.untabify(self.editor, 4)
        self.assertEqual(self.text(), "        a\n    b\n    c  d\n")

    def test_join(self):
        self.set_text("foo   \n   bar\nbaz\n")
        self.editor.gotoPos(0)
        ec.join_lines(self.editor)
        self.assertEqual(self.text(), "foo bar\nbaz\n")

    def test_remove_trailing_whitespace(self):
        self.set_text("a  \nb\t\n")
        ec.remove_trailing_whitespace(self.editor)
        self.assertEqual(self.text(), "a\nb\n")


class NavigationTestCase(EditorTestCase):
    def test_bookmarks_cycle_and_wrap(self):
        self.set_text("\n".join("line%d" % i for i in range(10)))
        for line in (2, 7):
            self.editor.gotoLine(line)
            ec.toggle_bookmark(self.editor)
        self.editor.gotoLine(0)
        self.assertTrue(ec.goto_next_bookmark(self.editor))
        self.assertEqual(self.editor.lineFromPosition(self.editor.currentPos()), 2)
        self.assertTrue(ec.goto_previous_bookmark(self.editor))  # wraps to 7
        self.assertEqual(self.editor.lineFromPosition(self.editor.currentPos()), 7)
        ec.remove_all_bookmarks(self.editor)
        self.assertFalse(ec.goto_next_bookmark(self.editor))

    def test_toggle_bookmark_twice_removes_it(self):
        self.set_text("a\nb\n")
        ec.toggle_bookmark(self.editor)
        ec.toggle_bookmark(self.editor)
        self.assertEqual(self.editor.markerGet(0) & (1 << ec.MARKNUM_BOOKMARK), 0)

    def test_fold_jumps(self):
        self.set_text("class A:\n  def f():\n    pass\n  def g():\n    pass\n")
        base, header = ec.FOLDLEVELBASE, ec.FOLDLEVELHEADERFLAG
        levels = [base | header, (base + 1) | header, base + 2, (base + 1) | header, base + 2, base]
        for line, level in enumerate(levels):
            self.editor.setFoldLevel(line, level)
        self.editor.gotoLine(2)
        ec.jump_to_parent_fold(self.editor)
        self.assertEqual(self.editor.lineFromPosition(self.editor.currentPos()), 1)
        ec.jump_to_next_fold(self.editor)
        self.assertEqual(self.editor.lineFromPosition(self.editor.currentPos()), 3)
        ec.jump_to_previous_fold(self.editor)
        self.assertEqual(self.editor.lineFromPosition(self.editor.currentPos()), 1)

    def _folds(self):
        self.set_text("class A:\n  def f():\n    pass\n  def g():\n    pass\n")
        base, header = ec.FOLDLEVELBASE, ec.FOLDLEVELHEADERFLAG
        levels = [base | header, (base + 1) | header, base + 2, (base + 1) | header, base + 2, base]
        for line, level in enumerate(levels):
            self.editor.setFoldLevel(line, level)

    def expanded(self):
        return [bool(self.editor.foldExpanded(line)) for line in (0, 1, 3)]

    def test_fold_collapse_and_expand(self):
        self._folds()
        self.editor.gotoLine(2)
        ec.fold_collapse(self.editor)
        self.assertEqual(self.expanded(), [True, False, True])
        self.assertEqual(self.editor.lineFromPosition(self.editor.currentPos()), 1)
        ec.fold_expand(self.editor)
        self.assertEqual(self.expanded(), [True, True, True])
        ec.fold_toggle(self.editor)
        self.assertEqual(self.expanded(), [True, False, True])

    def test_fold_recursive(self):
        self._folds()
        self.editor.gotoLine(4)
        ec.fold_collapse_recursive(self.editor)
        self.assertEqual(self.expanded(), [True, True, False])
        self.editor.gotoLine(0)
        self.editor.toggleFold(0)
        self.editor.toggleFold(1)
        ec.fold_expand_recursive(self.editor)
        self.assertEqual(self.expanded(), [True, True, True])

    def test_block_select(self):
        self._folds()
        self.editor.gotoLine(2)
        ec.block_select(self.editor)
        self.assertEqual((self.editor.selectionStart(), self.editor.selectionEnd()),
                         (self.editor.positionFromLine(1), self.editor.positionFromLine(3)))
        ec.block_select(self.editor)
        self.assertEqual((self.editor.selectionStart(), self.editor.selectionEnd()),
                         (0, self.editor.positionFromLine(5)))
        ec.block_select(self.editor)
        self.assertEqual((self.editor.selectionStart(), self.editor.selectionEnd()),
                         (0, self.editor.length()))

    def selected(self):
        return self.text()[self.editor.selectionStart():self.editor.selectionEnd()]

    def test_delimited_block_select(self):
        self.set_text('if (a) { f(g("foobar")) }\n')
        self.editor.gotoPos(17)
        expected = ['foobar', '"foobar"', '("foobar")', 'g("foobar")', '(g("foobar"))', ' f(g("foobar")) ',
                    '{ f(g("foobar")) }']
        for text in expected:
            ec.delimited_block_select(self.editor)
            self.assertEqual(self.selected(), text)

    def test_delimited_block_select_xml(self):
        self.set_text('<div class="x"><h1>foobar</h1></div>\n')
        self.editor.gotoPos(21)
        for text in ['foobar', '<h1>foobar</h1>']:
            ec.delimited_block_select(self.editor, xml=True)
            self.assertEqual(self.selected(), text)

    def test_select_to_matching_brace(self):
        self.set_text("x = (a, (b))\n")
        self.editor.gotoPos(4)
        ec.go_matching_brace(self.editor, True)
        self.assertEqual(self.selected(), "(a, (b))")
        self.editor.gotoPos(5)
        ec.go_matching_brace(self.editor, True)
        self.assertEqual(self.selected(), "a, (b)")
        self.editor.gotoPos(12)
        ec.go_matching_brace(self.editor, False)
        self.assertEqual(self.editor.currentPos(), 4)


class RepositionCaretAfterTabTestCase(EditorTestCase):
    """repositionCaretAfterTab: whether Up/Down keep the column of the
    caret from before Tab / Shift+Tab or take the new one."""

    def column_after(self, command, reposition, start="ab"):
        # spaces below too: Up/Down keep a pixel X, the same column in any font
        self.set_text(start + "\n" + " " * 10 + "x\n")
        self.editor.setUseTabs(False)
        self.editor.setIndent(4)
        self.editor.setTabWidth(4)
        self.editor.gotoPos(0)
        self.editor.chooseCaretX()
        command(self.editor, reposition_caret=reposition)
        self.editor.lineDown()
        return self.editor.column(self.editor.currentPos())

    def test_indent(self):
        self.assertEqual(self.column_after(ec.indent, True), 4)
        self.assertEqual(self.column_after(ec.indent, False), 0)
        self.assertEqual(self.editor.caretSticky(), 0)

    def test_dedent(self):
        def dedent(ed, reposition_caret):
            ed.gotoPos(4)
            ed.chooseCaretX()
            ec.dedent(ed, reposition_caret)
        self.assertEqual(self.column_after(dedent, True, "    ab"), 0)
        self.assertEqual(self.column_after(dedent, False, "    ab"), 4)


class WordCharsTestCase(EditorTestCase):
    """koDocumentSettingsManager: variableIndicators join the word chars."""

    def word_at(self, text, pos):
        self.set_text(text)
        return self.editor.current_text()[self.editor.wordStartPosition(pos, True):
                                          self.editor.wordEndPosition(pos, True)]

    def test_languages(self):
        from qtedit.prefs import get_global_prefs
        self.editor.set_komodo_language("Perl")
        self.assertEqual(self.word_at("print @list;", 8), "@list")
        self.editor.set_komodo_language("Python")
        self.assertEqual(self.word_at("x = $abc", 6), "abc")
        self.editor.set_komodo_language("PHP")
        self.assertEqual(self.word_at("<?php $abc;", 8), "$abc")
        prefs = get_global_prefs()
        prefs.set("phpDoubleClickSelectsEntireVariable", False)
        try:
            self.editor._on_pref_changed("phpDoubleClickSelectsEntireVariable")
            self.assertEqual(self.word_at("<?php $abc;", 8), "abc")
        finally:
            prefs.set("phpDoubleClickSelectsEntireVariable", True)


class QuickBookmarkTestCase(EditorTestCase):
    """editor.js toggleQuickBookmark / goToQuickBookmark."""

    def test_toggle_move_and_go(self):
        self.set_text("a\nb\nc\nd\n")
        self.editor.gotoLine(1)
        ec.toggle_quick_bookmark(self.editor, 3)
        self.assertEqual(ec.quick_bookmark_line(self.editor, 3), 1)
        self.assertTrue(self.editor.markerGet(1) & (1 << ec.QUICK_BOOKMARK_MARKERS[3]))
        self.assertIsNone(ec.quick_bookmark_line(self.editor, 4))
        self.editor.gotoLine(3)
        ec.toggle_quick_bookmark(self.editor, 3)  # moves it
        self.assertEqual(ec.quick_bookmark_line(self.editor, 3), 3)
        self.assertFalse(self.editor.markerGet(1))
        self.editor.gotoLine(0)
        ec.goto_quick_bookmark(self.editor, 3)
        self.assertEqual(self.editor.lineFromPosition(self.editor.currentPos()), 3)
        ec.toggle_quick_bookmark(self.editor, 3)  # same line: off
        self.assertIsNone(ec.quick_bookmark_line(self.editor, 3))
        self.assertFalse(self.editor.markerGet(3))

    def test_deleted_line_drops_it(self):
        self.set_text("a\nb\n")
        self.editor.gotoLine(1)
        ec.toggle_quick_bookmark(self.editor, 0)
        self.editor.setText("")
        self.assertIsNone(ec.quick_bookmark_line(self.editor, 0))


class CutCopyTestCase(EditorTestCase):
    """koScintillaController's cut/copy without a selection."""

    def clipboard(self):
        return _app.clipboard().text()

    def test_copy_line_without_selection(self):
        self.set_text("one\ntwo\nthree")
        self.editor.gotoPos(self.editor.positionFromLine(1) + 2)
        ec.copy(self.editor, True)
        self.assertEqual(self.clipboard(), "two\n")
        self.assertEqual(self.editor.currentPos(), self.editor.positionFromLine(1))
        self.editor.gotoPos(self.editor.positionFromLine(2) + 1)
        ec.copy(self.editor, True)
        self.assertEqual(self.clipboard(), "three\n")  # EOL added on the last line
        self.assertEqual(self.text(), "one\ntwo\nthree")

    def test_cut_collects_lines(self):
        self.set_text("one\ntwo\nthree\n")
        self.editor.gotoPos(1)
        ec.cut(self.editor, True)
        ec.cut(self.editor, True)
        self.assertEqual(self.text(), "three\n")
        self.assertEqual(self.clipboard(), "one\ntwo\n")
        ec.undo(self.editor)
        self.assertEqual(self.text(), "two\nthree\n")

    def test_not_smart_or_with_selection(self):
        self.set_text("one\ntwo\n")
        _app.clipboard().setText("x")
        ec.cut(self.editor, False)
        ec.copy(self.editor, False)
        self.assertEqual((self.text(), self.clipboard()), ("one\ntwo\n", "x"))
        self.editor.setSel(0, 2)
        ec.cut(self.editor, True)
        self.assertEqual((self.text(), self.clipboard()), ("e\ntwo\n", "on"))


class BraceMatchTestCase(EditorTestCase):
    """SciMoz::BraceMatch: the brace before the caret wins, else the one
    after it."""

    def test_find(self):
        self.set_text("f(a[1]) x")
        for pos, expected in ((2, (1, 6)), (1, (1, 6)), (6, (5, 3)), (7, (6, 1)), (9, (-1, -1))):
            self.editor.gotoPos(pos)
            self.assertEqual(ec.find_matching_brace(self.editor), expected, pos)
        self.set_text("f(a")
        self.editor.gotoPos(2)
        self.assertEqual(ec.find_matching_brace(self.editor), (1, -1))

    def test_guide(self):
        self.set_text("if (x) {\n    y();\n    }")
        self.editor.gotoPos(self.editor.length())
        ec.brace_match(self.editor)
        self.assertEqual(self.editor.highlightGuide(), 4)
        self.editor.gotoPos(0)
        ec.brace_match(self.editor)
        self.assertEqual(self.editor.highlightGuide(), 0)

    def test_after_typing(self):
        self.set_text("")
        self.editor.gotoPos(0)
        self.editor.show()
        self.editor.addText("()")
        self.editor.repaint()  # Scintilla reports SCN_UPDATEUI while painting
        _app.processEvents()
        self.assertTrue(self.editor._brace_timer.isActive())


class ReflowTestCase(EditorTestCase):
    TEXT = ("This is a long paragraph which is useful in testing reflow\n"
            "and it continues here.\n"
            "\n"
            "Second paragraph stays.\n")

    def setUp(self):
        super().setUp()
        self.editor.setUseTabs(False)
        self.editor.setTabWidth(8)

    COMMENT = ("{open}\n"
               " * one two three four five six seven eight nine ten eleven twelve\n"
               " * thirteen\n"
               " */\n")
    WRAPPED = (" * one two three four five six\n"
               " * seven eight nine ten eleven\n"
               " * twelve thirteen\n")

    def reflow_comment(self, filename, text, line):
        self.set_text(text)
        self.editor.set_lexer_for_filename(filename, text)
        self.editor.gotoPos(self.editor.positionFromLine(line) + 5)
        ec.reflow_paragraph(self.editor, 30)
        return self.text()

    def test_block_comments_keep_their_stars(self):
        # reflow.getLine: SCE_C_COMMENTDOC, SCE_CSS_COMMENT, SCE_UDL_SSL_COMMENTBLOCK.
        js = self.COMMENT.format(open="/**") + "x = 1;\n"
        self.assertEqual(self.reflow_comment("a.js", js, 1), "/**\n" + self.WRAPPED + " */\nx = 1;\n")
        css = self.COMMENT.format(open="/*") + "p {}\n"
        self.assertEqual(self.reflow_comment("a.css", css, 1), "/*\n" + self.WRAPPED + " */\np {}\n")
        php = "<?php\n" + self.COMMENT.format(open="/*") + "?>\n"
        self.assertEqual(self.reflow_comment("a.php", php, 2),
                         "<?php\n/*\n" + self.WRAPPED + " */\n?>\n")

    def test_plain_js_comment_is_a_block_comment_too(self):
        # Komodo only counted "/**" (SCE_C_COMMENTDOC) and lost the stars.
        js = self.COMMENT.format(open="/*")
        self.assertEqual(self.reflow_comment("a.js", js, 1), "/*\n" + self.WRAPPED + " */\n")
        self.set_text("// a\n")
        self.editor.set_lexer_for_filename("a.js", self.text())
        self.assertEqual(self.editor.block_comment_ranges(), [])

    def test_caret_reflows_its_paragraph_only(self):
        self.set_text(self.TEXT)
        self.editor.gotoPos(self.TEXT.index("useful"))
        ec.reflow_paragraph(self.editor, 30)
        self.assertEqual(self.text(), (
            "This is a long paragraph which\nis useful in testing reflow\nand it continues here.\n"
            "\nSecond paragraph stays.\n"))
        # Same number of non-whitespace characters before the caret.
        pos = self.editor.currentPos()
        self.assertEqual(self.text()[pos:pos + 6], "useful")

    def test_selection_ending_on_blank_line_stays_in_paragraph(self):
        self.set_text(self.TEXT)
        self.editor.setSel(0, self.TEXT.index("\n\n") + 1)
        ec.reflow_paragraph(self.editor, 80)
        self.assertEqual(self.text(), (
            "This is a long paragraph which is useful in testing reflow and it continues\nhere.\n"
            "\nSecond paragraph stays.\n"))

    def test_comment_prefix_and_tabs(self):
        self.set_text("\t# one two three four five six seven\n")
        self.editor.setUseTabs(True)
        self.editor.gotoPos(1)
        ec.reflow_paragraph(self.editor, 25)
        # The tab counts as 8 columns, so "four" no longer fits.
        self.assertEqual(self.text(), "\t# one two three\n\t# four five six\n\t# seven\n")

    def test_one_undo_step(self):
        self.set_text(self.TEXT)
        ec.reflow_paragraph(self.editor, 30)
        self.editor.undo()
        self.assertEqual(self.text(), self.TEXT)


class KomodoLanguageTestCase(EditorTestCase):
    def test_pygments_names_become_komodo_names(self):
        self.assertEqual(ec.komodo_language_name(["Batchfile", "batch", "bat"]), "Batch")
        self.assertEqual(ec.komodo_language_name(["INI", "ini", "cfg"]), "Ini")
        self.assertIsNone(ec.komodo_language_name(["NotALanguage"]))
        self.editor.set_lexer_for_filename("x.bat")
        self.assertEqual(self.editor.language_name(), "Batch")

    def test_default_extensions(self):
        # koLanguage.defaultExtension, as koDocumentService names new files.
        self.assertEqual(ec.default_extension("Text"), ".txt")
        self.assertEqual(ec.default_extension("python3"), ".py")
        self.assertEqual(ec.default_extension("Makefile"), ".mak")
        self.assertEqual(ec.default_extension("Docker"), "")  # None in Komodo
        self.assertEqual(ec.default_extension("NotALanguage"), ".txt")

    def test_text_buffer_is_komodo_text(self):
        self.editor.set_lexer_by_name("Text")
        self.assertEqual(self.editor.language_name(), "Text")

    def test_batch_styles_like_komodo(self):
        from qtedit.editor import BATCH_COMMENT_STYLE, BATCH_LABEL_STYLE, BATCH_OPERATOR_STYLE, \
            BATCH_WORD_STYLE, batch_pieces
        styled = [(text, style) for text, style in batch_pieces(
            "@echo on\nREM x=1\nc:\n:label\n:: note\nset A=1\n") if text.strip()]
        self.assertIn(("REM x=1", BATCH_COMMENT_STYLE), styled)
        self.assertIn(("c:", BATCH_WORD_STYLE), styled)  # drive change
        self.assertIn((":label", BATCH_LABEL_STYLE), styled)
        self.assertIn((":: note", BATCH_COMMENT_STYLE), styled)
        self.assertIn(("=", BATCH_OPERATOR_STYLE), styled)
        # No keyword list in Komodo's Batch language: echo/set stay default.
        self.assertNotIn(BATCH_WORD_STYLE, [s for t, s in styled if t in ("e", "s")])


class CaretSetCancelTestCase(EditorTestCase):
    def test_add_and_remove_next_word(self):
        self.set_text("foo bar foo foobar foo")
        self.editor.gotoPos(1)
        for _ in range(3):
            ec.add_next_word_to_caret_set(self.editor)
        ranges = [(self.editor.selectionNStart(i), self.editor.selectionNEnd(i))
                  for i in range(self.editor.selections())]
        self.assertEqual(ranges, [(0, 3), (8, 11), (19, 22)])
        ec.remove_prev_word_in_caret_set(self.editor)
        self.assertEqual(self.editor.selections(), 2)

    def test_cancel_clears_find_highlighting(self):
        self.set_text("foo foo")
        self.editor.setIndicatorCurrent(27)
        self.editor.indicatorFillRange(0, 3)
        ec.cancel(self.editor)
        self.assertEqual(self.editor.indicatorAllOnFor(1) & (1 << 27), 0)
