"""Perl, Ruby and RHTML code intelligence end to end: qtedit's
CodeIntelClient against the real codeintel3 driver process, whose
SilverCity lexes with the Python ports of LexPerl and LexRuby."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qtedit.main_window import MainWindow  # noqa: E402

from test_codeintel_js import DriverBase  # noqa: E402


class PerlRubyDriverTestCase(DriverBase):
    def test_perl_package_subs(self):
        text = ("package Greeter;\nsub hello { print \"hi\\n\" }\nsub bye { }\n"
                "package main;\nGreeter::")
        cplns = self.complete("greeter.pl", text, "Perl")
        self.assertIn(("function", "hello"), cplns)
        self.assertIn(("function", "bye"), cplns)

    def test_ruby_own_class(self):
        text = ("class Greeter\n  def hello(name)\n  end\n  def bye\n  end\nend\n"
                "g = Greeter.new\ng.")
        cplns = self.complete("greeter.rb", text, "Ruby")
        self.assertIn(("function", "hello"), cplns)
        self.assertIn(("function", "bye"), cplns)

    def test_ruby_inside_rhtml(self):
        text = "<html>\n<% s = 'abc'\n   s."
        cplns = self.complete("page.rhtml", text, "RHTML")
        self.assertIn(("function", "upcase"), cplns)


class MainWindowTestCase(unittest.TestCase):
    def setUp(self):
        self.window = MainWindow(restore=False)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close_without_asking)

    def test_languages(self):
        for language in ("Perl", "Ruby", "RHTML"):
            editor = self.window.new_file(language)
            self.assertEqual(self.window.codeintel_language(editor), language)

    def test_prefs_sent(self):
        prefs = self.window.codeintel.prefs
        for name in ("perl", "ruby", "perlExtraPaths", "rubyExcludePaths"):
            self.assertIn(name, prefs)


if __name__ == "__main__":
    unittest.main()
