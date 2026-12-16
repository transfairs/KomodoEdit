import shutil
import sys
import time
import unittest

from PySide6.QtWidgets import QApplication

from qtedit import eol, lint, linters
from qtedit.editor import CodeEditor
from qtedit.prefs import PrefSet

app = QApplication.instance() or QApplication([])


def prefs(**values):
    p = PrefSet()
    p.set("lintEOLs", False)
    p.set("pythonDefaultInterpreter", sys.executable)
    p.set("python3DefaultInterpreter", sys.executable)
    p.set("lint_python_with_standard_python", True)
    p.set("lint_python3_with_standard_python", True)
    for name, value in values.items():
        p.set(name, value)
    return p


def run(language, text, p=None):
    request = lint.LintRequest(1, text, language, None, None, p or prefs(), eol.EOL_LF, False)
    return lint.run_request(request)


def summary(results):
    return [(r.description, r.severity, r.line_start, r.column_start, r.line_end, r.column_end)
            for r in results]


class LintResultsTestCase(unittest.TestCase):
    def test_add_drops_duplicates_and_overlapping_warnings_become_errors(self):
        results = lint.LintResults()
        error = lint.LintResult("e", lint.SEV_ERROR, 2, 1, 2, 5)
        results.add(error)
        results.add(lint.LintResult("e", lint.SEV_ERROR, 2, 1, 2, 5))
        results.add(lint.LintResult("w", lint.SEV_WARNING, 2, 3, 2, 8))
        self.assertEqual(len(results), 2)
        self.assertEqual((results.num_errors(), results.num_warnings()), (2, 0))

    def test_next_result_wraps_around(self):
        results = lint.LintResults([lint.LintResult("a", lint.SEV_ERROR, 2, 1, 2, 4),
                                    lint.LintResult("b", lint.SEV_WARNING, 5, 1, 5, 4)])
        self.assertEqual(results.next_result(1, 1).description, "a")
        self.assertEqual(results.next_result(2, 2).description, "b")
        self.assertEqual(results.next_result(6, 1).description, "a")

    def test_create_add_result_moves_up_past_empty_lines(self):
        results = lint.LintResults()
        lint.create_add_result(results, ["x = 1", "", ""], lint.SEV_ERROR, 3, "eof")
        self.assertEqual(summary(results), [("eof", lint.SEV_ERROR, 1, 1, 1, 6)])

    def test_mixed_eols(self):
        found = lint.mixed_eol_results("a\nb\r\nc\r\nd\n", eol.EOL_LF)
        self.assertEqual([(r.line_start, r.line_end) for r in found], [(2, 3)])


class LintersTestCase(unittest.TestCase):
    def test_python_syntax_error(self):
        results, error = run("Python", "import os\ndef f(:\n    pass\n")
        self.assertIsNone(error)
        self.assertEqual(summary(results),
                         [("SyntaxError: invalid syntax (at column 7)", lint.SEV_ERROR, 2, 1, 2, 8)])

    def test_python_compile_warning_lands_on_its_own_line(self):
        results, _ = run("Python3", "x = 1\ny = '\\d'\n")
        self.assertEqual([(r.severity, r.line_start) for r in results], [(lint.SEV_WARNING, 2)])
        self.assertIn("SyntaxWarning", results.results[0].description)

    def test_clean_python_and_turned_off(self):
        self.assertEqual(len(run("Python", "print('ok')\n")[0]), 0)
        p = prefs(lint_python_with_standard_python=False)
        self.assertEqual(len(run("Python", "def f(:\n", p)[0]), 0)

    def test_python_without_an_interpreter_reports_an_error(self):
        p = prefs(pythonDefaultInterpreter="/nonexistent/python")
        results, error = run("Python", "x = 1\n", p)
        self.assertIsNone(results)
        self.assertIn("python", error)

    def test_json(self):
        results, _ = run("JSON", '{"a": 1,\n "b": }\n')
        self.assertEqual(summary(results), [("JSON: Expecting value", lint.SEV_ERROR, 2, 7, 2, 8)])
        self.assertEqual(len(run("JSON", '{"a": [1, 2]}')[0]), 0)

    def test_xml(self):
        results, _ = run("XML", "<a>\n<b></a>\n")
        self.assertEqual([(r.description, r.line_start) for r in results], [("XML: mismatched tag", 2)])
        self.assertEqual(len(run("XML", "<a><b/></a>")[0]), 0)

    def test_generic_linter_pref_and_check_now(self):
        p = prefs()
        p.set("genericLinter:JSON", False)
        self.assertEqual(len(run("JSON", "{", p)[0]), 0)
        request = lint.LintRequest(1, "{", "JSON", None, None, p, eol.EOL_LF, True)
        self.assertEqual(len(lint.run_request(request)[0]), 1)

    def test_mixed_eols_when_lintEOLs(self):
        results, _ = run("Text", "a\r\nb\n", prefs(lintEOLs=True))
        self.assertEqual([r.line_start for r in results], [1])
        self.assertIsNone(linters.linter_for("Text"))


def needs(tool):
    return unittest.skipUnless(shutil.which(tool), f"{tool} not installed")


class CommandLineLintersTestCase(unittest.TestCase):
    @needs("perl")
    def test_perl_error_and_warning(self):
        results, error = run("Perl", "use strict;\n$x = 1;\n")
        self.assertIsNone(error)
        self.assertEqual([(r.severity, r.line_start) for r in results], [(lint.SEV_ERROR, 2)])
        self.assertIn('Global symbol "$x"', results.results[0].description)
        self.assertNotIn("compilation errors", results.results[0].description)
        results, _ = run("Perl", "use warnings;\nmy @a = (1);\nmy $y = @a[0];\nprint $y;\n")
        self.assertEqual([(r.severity, r.line_start) for r in results], [(lint.SEV_WARNING, 3)])
        self.assertEqual(len(run("Perl", "print 'ok';\n")[0]), 0)

    @needs("php")
    def test_php(self):
        results, _ = run("PHP", "<p>\n<?php\necho 'x'\n$y = 1;\n?>\n")
        self.assertEqual([(r.severity, r.line_start) for r in results], [(lint.SEV_ERROR, 4)])
        self.assertTrue(results.results[0].description.startswith("Parse error: syntax error"))
        self.assertEqual(len(run("PHP", "<?php echo 1; ?>\n")[0]), 0)

    @needs("bash")
    def test_bash_in_english(self):
        results, _ = run("Bash", "if true; then\n  echo x\n")
        self.assertEqual([r.line_start for r in results], [2])
        self.assertTrue(results.results[0].description.startswith("syntax error"))

    @needs("node")
    def test_javascript(self):
        results, _ = run("JavaScript", "var a = 1;\nfunction f( {\n}\n")
        self.assertEqual([r.severity for r in results], [lint.SEV_ERROR])
        self.assertIn("SyntaxError", results.results[0].description)
        self.assertEqual(len(run("JavaScript", "let a = 1;\nconsole.log(a);\n")[0]), 0)
        self.assertEqual(len(run("JavaScript", "let (\n", prefs(lintWithJSHint=False))[0]), 0)

    @needs("node")
    def test_jshint(self):
        text = "var a = 1\nfunction f() {\n}\n\n\n"
        results, _ = run("JavaScript", text)
        self.assertEqual(sorted(summary(results)), [
            ("'a' is defined but never used.", lint.SEV_WARNING, 1, 1, 1, 10),
            ("'f' is defined but never used.", lint.SEV_WARNING, 2, 1, 2, 15),
            ("Missing semicolon.", lint.SEV_WARNING, 1, 1, 1, 10),
        ])
        # jshintOptions replace Komodo's defaults (moz, unused, esnext).
        results, _ = run("JavaScript", text, prefs(jshintOptions="asi=true"))
        self.assertEqual(len(results), 0)
        results, _ = run("JavaScript", text, prefs(lintWithJSHint=False))
        self.assertEqual(len(results), 0)

    @needs("node")
    def test_jshint_drops_what_it_cannot_parse(self):
        results, _ = run("JavaScript", "const a = {b: 1};\nconsole.log(a?.b);\nclass X { y = 1 }\n")
        self.assertEqual(len(results), 0)

    def test_jshint_argv(self):
        p = prefs(jshintOptions="unused=true")
        self.assertEqual(linters.jshint_argv(p, "JavaScript"),
                         [linters.JSHINT, "unused=true", "strict=false", "esnext=true"])
        self.assertEqual(linters.jshint_argv(prefs(jshintOptions="esversion=6 strict=true"), "Node.js"),
                         [linters.JSHINT, "esversion=6", "strict=true", "node=1"])
        p = prefs(jshint_linter_chooser="specific", jshint_linter_specific=__file__)
        self.assertEqual(linters.jshint_argv(p, "JavaScript")[0], __file__)
        p = prefs(jshint_linter_chooser="specific", jshint_linter_specific="/nonexistent/jshint.js")
        self.assertEqual(linters.jshint_argv(p, "JavaScript")[0], linters.JSHINT)

    def test_jshint_version_text(self):
        from qtedit.prefs_panels import jshint_version_text
        self.assertEqual(jshint_version_text(linters.JSHINT), "Selected Version: 2.9.5")
        self.assertEqual(jshint_version_text("/nonexistent/jshint.js"), "No such file")
        self.assertEqual(jshint_version_text(""), "")

    def test_missing_interpreter(self):
        results, error = run("Perl", "1;\n", prefs(perlDefaultInterpreter="/nonexistent/perl"))
        self.assertIsNone(results)
        self.assertIn("perl", error)

    def test_shebang_debug_switch(self):
        cases = {"#!perl -d": "#!perl ", "#!perl -d:foo": "#!perl ", "#!perl -cd": "#!perl -c",
                 "#!perl -01d": "#!perl -01", "#!perl -dMmymodule": "#!perl -Mmymodule",
                 "#!perl -V:d": "#!perl -V:d", "#!/usr/bin/perl -w": "#!/usr/bin/perl -w",
                 "#!/bin/sh -- # -*- perl -*- -pd": "#!/bin/sh -- # -*- perl -*- -p", "foo -d": "foo -d"}
        for line, expected in cases.items():
            self.assertEqual(linters.remove_dash_d_from_shebang(line), expected, line)


def wait_for(predicate, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return False


class LintBufferTestCase(unittest.TestCase):
    def make_editor(self, text, language="JSON"):
        ed = CodeEditor()
        ed.use_prefs(prefs(editUseLinting=True, lintDelay=200))
        ed.set_lexer_by_name(language)
        ed.setText(text)
        ed.enable_linting()
        return ed

    def test_results_show_as_indicators_and_tooltip(self):
        ed = self.make_editor('{"a": 1,\n "b": }\n')
        self.assertTrue(wait_for(lambda: ed.lint.results is not None))
        line_start = ed.positionFromLine(1)
        self.assertEqual(ed.indicatorValueAt(lint.DECORATOR_ERROR, line_start + 6), 1)
        self.assertEqual(ed.indicatorValueAt(lint.DECORATOR_ERROR, line_start + 1), 0)
        self.assertEqual(lint.tooltip_text(ed, ed.lint.results, line_start + 6), "JSON: Expecting value")

    def test_editing_relints_and_clear(self):
        ed = self.make_editor('{"a": }')
        self.assertTrue(wait_for(lambda: ed.lint.results is not None and len(ed.lint.results)))
        ed.setText('{"a": 1}')
        self.assertTrue(wait_for(lambda: ed.lint.results is not None and not len(ed.lint.results)))
        self.assertEqual(ed.indicatorValueAt(lint.DECORATOR_ERROR, 3), 0)
        ed.setText('{"a": }')
        self.assertTrue(wait_for(lambda: ed.lint.results is not None and len(ed.lint.results)))
        ed.lint.clear()
        self.assertIsNone(ed.lint.results)
        self.assertEqual(ed.indicatorValueAt(lint.DECORATOR_ERROR, 6), 0)

    def test_turning_linting_off_clears(self):
        ed = self.make_editor('{"a": }')
        self.assertTrue(wait_for(lambda: ed.lint.results is not None))
        ed.prefs.set("editUseLinting", False)
        self.assertIsNone(ed.lint.results)
        ed.setText("{")
        app.processEvents()
        self.assertFalse(ed.lint._timer.isActive())


if __name__ == "__main__":
    unittest.main()


class CSSLintersTestCase(unittest.TestCase):
    """koCSSExLinter: Komodo's CSS parser (codeintel2's css_linter, see
    test_csslint.py) for CSS, and as the fallback for Less, SCSS and Sass
    without lessc or sass."""

    def test_css_with_komodo_parser_by_default(self):
        results, error = run("CSS", "a { color: red; }\n.b { width: 10qq; }\n")
        self.assertIsNone(error)
        self.assertEqual(summary(results), [
            ("got an unsupported or unrecognized numeric unit: 'qq'", lint.SEV_ERROR, 2, 15, 2, 17)])

    def test_css_parser_off(self):
        results, _error = run("CSS", "a { color: red; ", prefs(lint_css_komodo_parser_enabled=False))
        self.assertEqual(summary(results), [])

    def test_error_at_end_of_file(self):
        results, _error = run("CSS", "a {\n  color: red;\n\n")
        self.assertEqual([(r.description, r.line_start) for r in results],
                         [("expecting '}', hit end of file, reached end of file", 2)])  # Komodo's wording

    def test_less_and_scss_fall_back_to_the_parser(self):
        p = prefs(lessLinterType="builtin", scssLinterType="builtin")
        for language in ("Less", "SCSS"):
            results, _error = run(language, ".a { width: 10qq; }\n", p)
            self.assertEqual([r.line_start for r in results], [1], language)
        results, _error = run("Less", ".a { width: 10qq; }\n", prefs(lessLinterType="none"))
        self.assertEqual(summary(results), [])

    def test_less_output(self):
        text = "a {\n  b: c\n}\n"
        output = "ParseError: Unrecognised input in /tmp/x.less on line 2, column 3:\n1 a {\n"
        self.assertEqual(summary(linters.less_output_results(output, text)),
                         [("Unrecognised input", lint.SEV_ERROR, 2, 3, 2, 7)])

    def test_sass_output(self):
        text = "a {\n  b: c\n  d: e;\n}\n"
        ruby = "Syntax error: Invalid CSS after \"c\": expected \";\"\n        on line 2 of /tmp/x.scss\n"
        self.assertEqual(summary(linters.sass_output_results(ruby, text, "scss")),
                         [("scss: Invalid CSS after \"c\": expected \";\"", lint.SEV_ERROR, 2, 1, 2, 7)])
        dart = ("Error: expected \";\".\n  ,\n2 |   b: c\n  |       ^\n  '\n"
                "  /tmp/x.scss 2:7  root stylesheet\n")
        self.assertEqual(summary(linters.sass_output_results(dart, text, "scss")),
                         [("scss: expected \";\".", lint.SEV_ERROR, 2, 7, 2, 7)])


class JSHintPrefsTestCase(unittest.TestCase):
    def test_panel(self):
        from qtedit.prefs_panels import Panel, load_ui
        url = next(u for u in load_ui()["panels"] if u.endswith("/pref-syntax-checking.xul"))
        panel = Panel(url)
        self.addCleanup(panel.deleteLater)
        p = prefs(lintWithJSHint=True)
        panel.load(p)
        e = panel.elements
        self.assertTrue(e["jshintOptions"].isEnabled())
        self.assertTrue(e["jshint_linter_specific"].isEnabled())
        e["jshint_linter_specific"].setText(linters.JSHINT)
        self.assertTrue(e["jshint_specific_linter"].isChecked())
        self.assertEqual(e["jshint_linter_specific_version"].text(), "Selected Version: 2.9.5")
        e["jshint_linter_specific"].setText("")
        self.assertTrue(e["jshint_default_linter"].isChecked())
        e["lintWithJSHint"].setChecked(False)
        self.assertFalse(e["jshintOptions"].isEnabled())
        self.assertFalse(e["jshintPrefsVbox"].isVisibleTo(panel))
        e["lintWithJSHint"].setChecked(True)
        e["jshintOptions"].setPlainText("asi=true")
        e["jshint_linter_specific"].setText(linters.JSHINT)
        changes = panel.changes(p)
        self.assertEqual(changes["jshintOptions"], "asi=true")
        self.assertEqual(changes["jshint_linter_chooser"], "specific")
        self.assertEqual(changes["jshint_linter_specific"], linters.JSHINT)
