"""template_lint.py: the templating languages' linters on top of the
HTML aggregator (koPHPLinter.py, src/udl/skel/*/components)."""
import os
import shutil
import tempfile
import textwrap
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import eol, html_lint, lint, linters, template_lint  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402
from qtedit.lint import SEV_ERROR, SEV_WARNING, LintResult  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

app = QApplication.instance() or QApplication([])


def segments_of(text, language):
    editor = CodeEditor()
    editor.set_komodo_language(language)
    editor.setText(text)
    editor.colourise(0, -1)
    try:
        return html_lint.language_segments(editor)
    finally:
        editor.deleteLater()


def request(text, language, path=None, cwd=None, segments=True, **prefs):
    p = PrefSet()
    p.set("lintEOLs", False)
    for name, value in prefs.items():
        p.set(name, value)
    r = lint.LintRequest(1, text, language, path, cwd, p, eol.EOL_LF, False)
    r.segments = segments_of(text, language) if segments else None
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


def markup(texts):
    """The markup text (HTML or HTML5, as the aggregator decided)."""
    return next(t for name, t in texts.items() if name.startswith("HTML"))


def recorded(text, language, **kwargs):
    recorder = Recorder()
    with mock.patch.object(html_lint, "sub_linter", recorder):
        linters.linter_for(language)(request(text, language, **kwargs))
    return recorder.texts


PHP_PAGE = ('<html><body>\n<?php\n$a = ;\n?>\n<p><?= $b ?></p>\n'
            '<script>var x = <?= 1 ?>;</script>\n</body></html>\n')


class RegistrationTestCase(unittest.TestCase):
    def test_every_language_has_a_linter(self):
        for language in ("PHP", "Django", "Mason", "TemplateToolkit", "RHTML", "EJS", "JSERB",
                         "epMojo", "XBL", "XUL", "MXML", "AngularJS"):
            self.assertIsNotNone(linters.linter_for(language), language)

    def test_template_text_linters(self):
        # The aggregator gets the template language's own text linter, not
        # the document linter (which would aggregate again).
        self.assertIs(html_lint.sub_linter("Mason"), template_lint.mason_text)
        self.assertIsNone(html_lint.sub_linter("EJS"))
        self.assertIs(html_lint.sub_linter("Perl"), linters.linter_for("Perl"))

    def test_xul_and_mxml_are_xml(self):
        self.assertIs(linters.linter_for("XUL"), linters.lint_xml)
        self.assertIs(linters.linter_for("MXML"), linters.lint_xml)


class PHPTestCase(unittest.TestCase):
    def test_texts(self):
        texts = recorded(PHP_PAGE, "PHP")
        php = texts["PHP"].splitlines()
        self.assertEqual(php[2], "$a = ;")
        # PHP gets its emitters too (_take_all_languages).
        self.assertIn("<?= $b ?>", php[4])
        self.assertNotIn("<?", markup(texts))
        self.assertEqual(len(markup(texts)), len(PHP_PAGE))
        # The JavaScript gets a 0 for the emitter in it.
        self.assertRegex(texts["JavaScript"], r"var x = +0;")

    @unittest.skipUnless(shutil.which("php"), "needs php")
    def test_php_l(self):
        results = list(linters.linter_for("PHP")(request(PHP_PAGE, "PHP")))
        self.assertEqual([(r.line_start, r.severity) for r in results], [(3, SEV_ERROR)])
        self.assertTrue(results[0].description.startswith("PHP: "), results[0].description)
        self.assertIn("syntax error", results[0].description)

    @unittest.skipUnless(shutil.which("php"), "needs php")
    def test_without_segments_the_whole_file(self):
        results = list(linters.linter_for("PHP")(request("<?php\n$a = ;\n", "PHP", segments=False)))
        self.assertEqual([r.line_start for r in results], [2])
        self.assertFalse(results[0].description.startswith("PHP: "))


class MasonTestCase(unittest.TestCase):
    def test_perl_part(self):
        perl, warnings = template_lint.mason_perl_part(
            "<p>\n% my $x = 1;\n<% $x %>\n<%init>\nmy $y = 2;\n</%init>\n<%args>\n$z\n</%args>\n")
        lines = perl.splitlines()
        self.assertEqual(lines[1], "  my $x = 1;")
        self.assertEqual(lines[2].strip(), "print $x ;")
        self.assertEqual(lines[4], "my $y = 2;")  # code of init, perl and once blocks
        self.assertEqual(lines[7].strip(), "")    # the others dropped
        self.assertEqual(warnings, [])

    def test_end_tag_warnings(self):
        _perl, warnings = template_lint.mason_perl_part("</%init>\n<%perl>\n</%once>\n")
        self.assertEqual([(w.line_start, w.severity, w.description) for w in warnings],
                         [(1, SEV_WARNING, "Got end tag </%init>, not in a tag"),
                          (3, SEV_WARNING, "Expected </%perl>, got </%once>")])

    def test_perl_lines_go_to_mason(self):
        texts = recorded("<html><body>\n% my $y = 1;\n<p>x</p>\n</body></html>\n", "Mason")
        self.assertEqual(texts["Mason"].splitlines()[1], "% my $y = 1;")
        self.assertNotIn("Perl", texts)  # mapped to Mason (udlMapping)

    @unittest.skipUnless(shutil.which("perl"), "needs perl")
    def test_perl_error(self):
        text = "<html><body>\n% my $y = ;\n<p>x</p>\n</body></html>\n"
        results = list(linters.linter_for("Mason")(request(text, "Mason")))
        self.assertEqual([(r.line_start, r.severity) for r in results], [(2, SEV_ERROR)])
        self.assertTrue(results[0].description.startswith("Mason: syntax error"))


class TemplateToolkitTestCase(unittest.TestCase):
    def test_perl_part(self):
        text = "<p>[% x %]</p>\n[% PERL %]\nmy $y = '[% z %]';\n[% END %]\n"
        perl = template_lint.tt_perl_part(text)
        self.assertEqual(len(perl), len(text))
        self.assertEqual(perl.splitlines()[0].strip(), "")
        self.assertEqual(perl.splitlines()[2], "my $y = '       ';")

    @unittest.skipUnless(shutil.which("perl"), "needs perl")
    def test_perl_error(self):
        text = "<html><body>\n[% PERL %]\nmy $y = ;\n[% END %]\n</body></html>\n"
        results = list(linters.linter_for("TemplateToolkit")(request(text, "TemplateToolkit")))
        self.assertEqual([r.line_start for r in results], [3])
        self.assertTrue(results[0].description.startswith("TemplateToolkit: "))


class RHTMLTestCase(unittest.TestCase):
    def test_ruby_part(self):
        text = "<p><% if x %>\n<%= foo %>\n<% end -%></p>"
        ruby = template_lint.rhtml_ruby_part(text)
        self.assertEqual(ruby.splitlines()[0].strip(), "if x")
        self.assertEqual(ruby.splitlines()[1].strip(), "foo")
        self.assertEqual(ruby.splitlines()[2].strip(), "end")

    def test_ruby_text_lines_reset(self):
        found = [LintResult("syntax error", SEV_ERROR, 1, 1, 1, 99)]
        with mock.patch.object(linters, "lint_ruby", return_value=found) as ruby:
            results = list(template_lint.rhtml_text(request("<% foo( %>\n", "RHTML", segments=False)))
        self.assertEqual(ruby.call_args[0][0].text, "    foo(   \n")
        self.assertEqual(results[0].column_end, len("<% foo( %>"))

    def test_rails_view(self):
        self.assertTrue(template_lint.is_rails_view("/w/app/views/posts/index.html.erb"))
        self.assertFalse(template_lint.is_rails_view("/w/views/posts/index.html.erb"))
        self.assertFalse(template_lint.is_rails_view(None))

    def test_emitter_wrapped(self):
        texts = recorded("<html><body>\n<%= foo %>\n</body></html>\n", "RHTML")
        self.assertIn("Proc.new { foo }.call;", texts["Ruby"])


class EJSTestCase(unittest.TestCase):
    def test_doctype_inserted(self):
        texts = recorded("<p>\n<% var a = 1; %>\n</p>\n", "EJS")
        markup_text = markup(texts)
        self.assertTrue(markup_text.startswith("<!DOCTYPE html>"), markup_text)
        self.assertIn("HTML5", texts)

    def test_no_doctype_before_html(self):
        texts = recorded("<html>\n<% var a = 1; %>\n</html>\n", "EJS")
        markup_text = markup(texts)
        self.assertTrue(markup_text.startswith("<html>"), markup_text)


class XBLTestCase(unittest.TestCase):
    def test_return_outside_function_dropped(self):
        found = [LintResult("SyntaxError: Illegal return statement", SEV_ERROR, 1),
                 LintResult("return not in function", SEV_ERROR, 1),
                 LintResult("SyntaxError: Unexpected token '='", SEV_ERROR, 1)]
        with mock.patch.object(linters, "lint_javascript", return_value=found):
            results = template_lint.xbl_javascript(request("x", "XBL", segments=False))
        self.assertEqual([r.description for r in results], ["SyntaxError: Unexpected token '='"])

    def test_handler_javascript(self):
        text = ('<bindings><binding id="x"><handlers><handler event="click">go(1);'
                '</handler></handlers></binding></bindings>\n')
        with mock.patch.object(linters, "lint_javascript", return_value=[]) as js, \
                mock.patch.object(linters, "lint_xml", return_value=[]):
            linters.linter_for("XBL")(request(text, "XBL"))
        self.assertIn("function __kof_1(event) {go(1);", js.call_args[0][0].text)


class AngularJSTestCase(unittest.TestCase):
    def test_tidy_html5(self):
        with mock.patch.object(html_lint, "lint_tidy", return_value=[]) as tidy:
            linters.linter_for("AngularJS")(request("<p ng-app></p>\n", "AngularJS", segments=False))
        self.assertEqual(tidy.call_args[1], {"html5": True})


FAKE_DJANGO = {
    "django/__init__.py": "def setup():\n    pass\n",
    "django/template/__init__.py": textwrap.dedent("""\
        import re
        class TemplateSyntaxError(Exception):
            pass
        class Template:
            def __init__(self, source):
                m = re.search(r"\\{%\\s*(bogus)", source)
                if m:
                    raise TemplateSyntaxError("Invalid block tag: '%s'" % m.group(1))
        """),
}


class DjangoTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        for name, source in FAKE_DJANGO.items():
            path = os.path.join(self.tmp, "lib", name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(source)
        self.site = os.path.join(self.tmp, "site", "mysite")
        os.makedirs(os.path.join(self.tmp, "site", "templates"))
        os.makedirs(self.site)
        open(os.path.join(self.site, "settings.py"), "w").close()

    def lint(self, text, cwd):
        r = request(text, "Django", cwd=cwd, pythonExtraPaths=os.path.join(self.tmp, "lib"))
        return list(linters.linter_for("Django")(r))

    def test_settings_dir(self):
        templates = os.path.join(self.tmp, "site", "templates")
        self.assertEqual(template_lint.django_settings_dir(templates), self.site)  # a sibling
        self.assertEqual(template_lint.django_settings_dir(self.site), self.site)
        self.assertIsNone(template_lint.django_settings_dir(os.path.join(self.tmp, "lib")))

    def test_invalid_block_tag(self):
        text = "<html><body>\n{% if x %}\n<p>{{ y }}</p>\n  {% bogus 1 %}\n{% endif %}\n</body></html>\n"
        results = self.lint(text, os.path.join(self.tmp, "site", "templates"))
        self.assertEqual([(r.line_start, r.column_start, r.column_end) for r in results],
                         [(4, 6, 11)])
        self.assertEqual(results[0].description,
                         "Django: TemplateSyntaxError: Invalid block tag: 'bogus'\n")

    def test_no_settings_no_check(self):
        text = "<html><body>\n{% bogus %}\n</body></html>\n"
        self.assertEqual(self.lint(text, os.path.join(self.tmp, "lib")), [])

    def test_result_on_last_line_otherwise(self):
        result = template_lint.django_result("<p>\n{{ x }}\n\n", "TemplateSyntaxError: odd\n")
        self.assertEqual((result.line_start, result.column_start, result.column_end), (2, 1, 7))

    def test_could_not_parse_the_remainder(self):
        text = "<p>{{ x|y:z }}</p>"
        result = template_lint.django_result(
            text, "TemplateSyntaxError: Could not parse the remainder: ':z' from 'x|y:z'\n")
        self.assertEqual((result.line_start, result.column_start, result.column_end), (1, 10, 12))


if __name__ == "__main__":
    unittest.main()
