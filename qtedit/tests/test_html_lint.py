"""html_lint.py: koHTMLLinter's aggregator (one text per sub-language,
positions kept) and HTML Tidy's output."""
import os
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
