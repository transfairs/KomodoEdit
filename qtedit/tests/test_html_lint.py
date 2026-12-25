"""html_lint.py: koHTMLLinter's aggregator (one text per sub-language,
positions kept) and HTML Tidy's output."""
import os
import sys
import shutil
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import eol, html_lint, lint, linters  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

app = QApplication.instance() or QApplication([])

PAGE = ('<!DOCTYPE html>\n<html><head>\n<style>\nbody { color: red; width: 10qq; }\n</style>\n'
        '<script>\nvar a = 1;\n</script>\n</head>\n<body onclick="return go(event);" style="margin: 1zz">\n'
        '<p>hi</p>\n</body></html>\n')


def segments_of(text):
    editor = CodeEditor()
    editor.set_komodo_language("HTML")
    editor.setText(text)
    editor.colourise(0, -1)
    try:
        return html_lint.language_segments(editor)
    finally:
        editor.deleteLater()


def request(text, language="HTML", **prefs):
    p = PrefSet()
    p.set("lintEOLs", False)
    for name, value in prefs.items():
        p.set(name, value)
    r = lint.LintRequest(1, text, language, None, None, p, eol.EOL_LF, False)
    r.segments = segments_of(text) if language.startswith("HTML") else None
    return r


class Recorder:
    """Sub-linters that keep the text each language got."""

    def __init__(self):
        self.texts = {}

    def __call__(self, language):
        def linter(sub):
            self.texts[language] = sub.text
            return []
        return linter


class AggregatorTestCase(unittest.TestCase):
    def test_segments(self):
        self.assertEqual([language for _s, _e, language in segments_of(PAGE)],
                         ["HTML", "CSS", "HTML", "JavaScript", "HTML", "JavaScript", "HTML", "CSS", "HTML"])

    def test_each_language_keeps_the_positions(self):
        recorder = Recorder()
        html_lint.HTMLAggregator("HTML", recorder).lint(request(PAGE))
        self.assertEqual(set(recorder.texts), {"HTML5", "CSS", "JavaScript"})  # the doctype says HTML5
        for language, text in recorder.texts.items():
            self.assertEqual(text.count("\n"), PAGE.count("\n"), language)
        css = recorder.texts["CSS"].splitlines()
        self.assertEqual(css[3], "body { color: red; width: 10qq; }")
        # The style attribute becomes a rule in the blanks before it.
        line = css[9]
        self.assertTrue(line.rstrip().endswith("_x{margin: 1zz }"), line)
        self.assertEqual(line.index("margin"), PAGE.splitlines()[9].index("margin"))
        js = recorder.texts["JavaScript"].splitlines()
        self.assertEqual(js[6], "var a = 1;")
        # An event handler with return/event becomes a function.
        self.assertIn("function __kof_1(event) {return go(event); }", js[9])
        # The markup linter sees the markup, CSS and JS, no inserted code.
        self.assertEqual(recorder.texts["HTML5"], PAGE)

    def test_css_results_with_language_prefix(self):
        results = linters.linter_for("HTML")(request(PAGE, lintHTMLTidy=False))
        found = sorted((r.line_start, r.description) for r in results
                       if r.description.startswith("CSS"))
        self.assertEqual(found, [
            (4, "CSS: got an unsupported or unrecognized numeric unit: 'qq'"),
            (10, "CSS: got an unsupported or unrecognized numeric unit: 'zz'")])
        attr = next(r for r in results if r.line_start == 10 and r.description.startswith("CSS"))
        # Code was inserted on that line: the result covers the line.
        self.assertEqual((attr.column_start, attr.column_end), (1, len(PAGE.splitlines()[9]) + 1))

    @unittest.skipUnless(shutil.which("node"), "needs node")
    def test_javascript_errors(self):
        text = "<html><body>\n<script>\nvar x = ;\n</script>\n</body></html>\n"
        results = linters.linter_for("HTML")(request(text, lintHTMLTidy=False))
        self.assertEqual([(r.line_start, r.description.split(":")[0]) for r in results],
                         [(3, "JavaScript")])

    def test_without_segments_the_whole_text_is_markup(self):
        recorder = Recorder()
        r = request("<p>x</p>\n", language="HTML")
        r.segments = None
        html_lint.HTMLAggregator("HTML", recorder).lint(r)
        self.assertEqual(recorder.texts, {"HTML": "<p>x</p>\n"})


class TidyTestCase(unittest.TestCase):
    OUTPUT = ("line 3 column 1 - Warning: <p> proprietary attribute \"foo\"\n"
              "line 4 column 5 - Error: <blink> is not recognized!\n"
              "line 2 column 1 - Info: Document content looks like HTML5\n"
              "Tidy found 1 warning and 1 error!\n")

    def run_tidy(self, text, **prefs):
        r = request(text, **prefs)
        with mock.patch.object(html_lint, "tidy_executable", return_value="/usr/bin/tidy"), \
                mock.patch.object(linters, "_run", return_value=(2, "", self.OUTPUT)) as run:
            results = html_lint.lint_tidy(r, html5=True)
        return results, run.call_args[0][0]

    def test_errors_only_by_default(self):
        text = "<!DOCTYPE html>\n<html>\n<p foo=1>\n    <blink>x</blink>\n</html>\n"
        results, argv = self.run_tidy(text)
        self.assertEqual([(r.description, r.severity, r.line_start, r.column_start, r.column_end)
                          for r in results],
                         [("Error: <blink> is not recognized!", lint.SEV_ERROR, 4, 5, 12)])  # just past the ">"
        self.assertIn("--new-blocklevel-tags", argv)

    def test_warnings(self):
        text = "<!DOCTYPE html>\n<html>\n<p foo=1>\n    <blink>x</blink>\n</html>\n"
        results, _argv = self.run_tidy(text, tidy_errorlevel="warnings")
        self.assertEqual([r.severity for r in results], [lint.SEV_WARNING, lint.SEV_ERROR])

    def test_off(self):
        r = request("<p>\n", lintHTMLTidy=False)
        self.assertEqual(html_lint.lint_tidy(r), [])


class LintBufferSegmentsTestCase(unittest.TestCase):
    def test_request_carries_the_segments(self):
        editor = CodeEditor()
        self.addCleanup(editor.deleteLater)
        editor.set_komodo_language("HTML")
        editor.setText(PAGE)
        editor.colourise(0, -1)
        seen = []
        with mock.patch.object(lint.service(), "add", side_effect=seen.append):
            editor.enable_linting()
            editor.lint.issue()
        self.assertTrue(seen and seen[-1].segments)
        self.assertEqual(seen[-1].segments[1][2], "CSS")


class PerlHTMLLintersTestCase(unittest.TestCase):
    """_invokePerlLinter, with a stand-in perl printing the module's output."""

    def setUp(self):
        import stat
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = os.path.join(self.tmp.name, "out.txt")
        if sys.platform.startswith("win"):
            self.perl = os.path.join(self.tmp.name, "perl.bat")
            with open(self.perl, "w") as f:
                f.write(f'@echo off\nif "%~1"=="-MHTML::Lint" exit /b 0\nif "%~1"=="-MHTML::Tidy" exit /b 1\n'
                        f'findstr "^" > NUL\ntype "{self.output}"\n')
            html_lint._perl_modules.clear()
            self.addCleanup(html_lint._perl_modules.clear)
            return
        self.perl = os.path.join(self.tmp.name, "perl")
        with open(self.perl, "w") as f:
            f.write(f"#!/bin/sh\n[ \"$1\" = \"-MHTML::Lint\" ] && exit 0\n"
                    f"[ \"$1\" = \"-MHTML::Tidy\" ] && exit 1\ncat > /dev/null\ncat '{self.output}'\n")
        os.chmod(self.perl, os.stat(self.perl).st_mode | stat.S_IEXEC)
        html_lint._perl_modules.clear()
        self.addCleanup(html_lint._perl_modules.clear)

    def run_linter(self, pref, output, text):
        with open(self.output, "w") as f:
            f.write(output)
        req = request(text, perlDefaultInterpreter=self.perl, **{pref: True})
        return [(r.description, r.severity, r.line_start, r.column_end)
                for r in html_lint.lint_perl_html(req, pref)]

    def test_html_tidy(self):
        text = "<html>\n<p>one\n\n\n<b>two\n"
        output = ("input (2:1) Warning: missing </p>\n"
                  "input (1:1) Info: Document content looks like HTML 3.2\n"
                  "input (5:1) Error: <b> is not closed\n"
                  "input (4:1) Warning: on an empty line\n"
                  "something else\n")
        self.assertEqual(self.run_linter("lintHTML_CheckWith_Perl_HTML_Tidy", output, text), [
            ("missing </p>", lint.SEV_WARNING, 2, 7),
            ("<b> is not closed", lint.SEV_ERROR, 5, 7),
            ("on an empty line", lint.SEV_WARNING, 2, 7),
        ])

    def test_html_lint(self):
        text = "<html>\n<p>one\n"
        output = " (1:1) <html> tag is required\n (2:4) Unclosed <p>\n"
        self.assertEqual(self.run_linter("lintHTML_CheckWith_Perl_HTML_Lint", output, text), [
            ("<html> tag is required", lint.SEV_WARNING, 1, 7),
            ("Unclosed <p>", lint.SEV_WARNING, 2, 7),
        ])

    def test_off_without_pref(self):
        req = request("<p>x\n", perlDefaultInterpreter=self.perl)
        self.assertEqual(list(html_lint.lint_perl_html(req, "lintHTML_CheckWith_Perl_HTML_Lint")), [])

    def test_have_module(self):
        prefs = PrefSet()
        prefs.set("perlDefaultInterpreter", self.perl)
        self.assertTrue(html_lint.perl_has_module(prefs, "HTML::Lint"))
        self.assertFalse(html_lint.perl_has_module(prefs, "HTML::Tidy"))

    def test_terminal_linters(self):
        with mock.patch.object(html_lint, "lint_tidy", return_value=[]), \
                mock.patch.object(html_lint, "lint_html5lib", return_value=[]), \
                mock.patch.object(html_lint, "lint_perl_html", return_value=[]) as perl:
            html_lint._terminal_html_linter(False)(request("<p>x\n"))
            self.assertEqual(sorted(c.args[1] for c in perl.call_args_list),
                             sorted(html_lint.PERL_HTML_LINTERS))
            perl.reset_mock()
            html_lint._terminal_html_linter(True)(request("<p>x\n", "HTML5"))
            perl.assert_not_called()

    def test_prefs_page(self):
        from qtedit.prefs_panels import Panel, load_ui
        url = next(u for u in load_ui()["panels"] if u.endswith("/pref-syntax-checking.xul"))
        panel = Panel(url)
        self.addCleanup(panel.deleteLater)
        prefs = PrefSet()
        prefs.set("perlDefaultInterpreter", self.perl)
        panel.current_language = "HTML"
        panel.load(prefs)
        e = panel.elements
        self.assertTrue(e["lintHTML_CheckWith_Perl_HTML_Lint"].isEnabled())
        self.assertFalse(e["lintHTML_CheckWith_Perl_HTML_Tidy"].isEnabled())
        self.assertFalse(e["lint_html5lib_groupbox"].isVisibleTo(panel))
        panel._script.show_language("HTML5")
        self.assertTrue(e["lint_html5lib_groupbox"].isVisibleTo(e["lint_html5lib_groupbox"].parentWidget()))
        self.assertFalse(e["lint_html_perl_html_lint_groupbox"].isVisibleTo(
            e["lint_html_perl_html_lint_groupbox"].parentWidget()))
