import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import language_guess, main_window  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


def guess(text, prefs=None):
    return language_guess.guess_from_contents(text[:1000], text[-1000:], prefs or PrefSet())


class ContentsTestCase(unittest.TestCase):
    def test_shebang(self):
        self.assertEqual(guess("#!/usr/bin/env python3\nprint()\n"), (["Python3"], [], ["Python3"]))
        self.assertEqual(guess("#!/usr/bin/perl -w\n")[0], ["Perl"])
        self.assertEqual(guess("#!/bin/bash\n")[0], ["Bash"])
        self.assertEqual(guess("#!/usr/bin/env node\n")[0], ["Node.js"])
        self.assertEqual(guess("#!/bin/false\n")[0], [])

    def test_ambiguous_shebang_reports(self):
        messages = []
        text = '#!/bin/sh\n# restart with tclsh \\\nexec tclsh "$0" "$@"\n'
        langs, _mode, shebang = language_guess.guess_from_contents(text, text, PrefSet(), messages.append)
        self.assertEqual((langs, shebang), ([], ["Bash", "Tcl"]))
        self.assertIn("ambiguous shebang", messages[0])

    def test_emacs_mode_wins(self):
        self.assertEqual(guess("#!/bin/sh\n# -*- mode: tcl; tab-width: 4 -*-\n"), (["Tcl"], ["Tcl"], []))
        self.assertEqual(guess("/* -*- C++ -*- */\n")[0], ["C++"])
        self.assertEqual(guess("// -*- mode: c -*-\n")[0], ["C++"])  # modeNames
        tail = "x = 1\n# Local Variables:\n# mode: perl\n# End:\n"
        self.assertEqual(guess(tail)[0], ["Perl"])

    def test_malformed_mode_line(self):
        with self.assertRaises(ValueError):
            language_guess.emacs_local_variables("-*- mode: tcl; bogus -*-", "")

    def test_xml(self):
        self.assertEqual(guess('<?xml version="1.0"?>\n<root/>')[0], ["XML"])
        xslt = ('<?xml version="1.0"?>\n<xsl:stylesheet version="1.0" '
                'xmlns:xsl="http://www.w3.org/1999/XSL/Transform">')
        self.assertEqual(guess(xslt)[0], ["XSLT", "XML"])
        xhtml = ('<?xml version="1.0"?>\n<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" '
                 '"http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">\n<html>')
        self.assertEqual(guess(xhtml)[0], ["HTML", "XML"])
        self.assertEqual(guess("<!doctype html>\n<html>")[0], ["HTML5"])

    def test_django_tags(self):
        self.assertEqual(guess("<p>{% if a %}{{ a }}{% endif %}</p>")[0], ["Django", "Twig", "Smarty"])
        self.assertEqual(guess("<p>{% one %}</p>")[0], [])

    def test_prefs_turn_detection_off(self):
        prefs = PrefSet()
        for name in ("emacsLocalModeVariableDetection", "xmlDeclDetection", "shebangDetection"):
            prefs.set(name, False)
        self.assertEqual(guess("#!/usr/bin/perl\n", prefs)[0], [])
        self.assertEqual(guess("# -*- mode: tcl -*-\n", prefs)[0], [])
        self.assertEqual(guess('<?xml version="1.0"?>\n<a/>', prefs)[0], [])


class ChoiceTestCase(unittest.TestCase):
    def choose(self, filename_language, text):
        return language_guess.guess_language(filename_language, text, PrefSet())

    def test_choice_like_guess_language(self):
        self.assertEqual(self.choose(None, "#!/usr/bin/perl\n"), "Perl")
        self.assertEqual(self.choose("Python3", "#!/usr/bin/env python3\n"), "Python3")
        self.assertEqual(self.choose("Python3", ""), "Python3")
        self.assertIsNone(self.choose(None, "plain"))
        # Contents win over the name, unless they only say generic markup.
        self.assertEqual(self.choose("Text", "#!/bin/bash\n"), "Bash")
        self.assertEqual(self.choose("JavaScript", '<?xml version="1.0"?><a/>'), "JavaScript")
        xslt = '<?xml version="1.0"?>\n<xsl:stylesheet xmlns:xsl="http://www.w3.org/1999/XSL/Transform">'
        self.assertEqual(self.choose("XML", xslt), "XSLT")
        self.assertEqual(self.choose("XML", '<?xml version="1.0"?><a/>'), "XML")


class JavaScriptOrNodeTestCase(unittest.TestCase):
    """_distinguishJavaScriptOrNode."""

    NODE = 'var fs = require("fs");\nmodule.exports = fs;\n'
    BROWSER = 'document.title = "x";\nalert("hi");\n'

    def test_distinguish(self):
        from qtedit.js_distinguisher import distinguish
        prefs = PrefSet()
        node = lambda: "/usr/bin/node"  # noqa: E731
        self.assertEqual(distinguish(self.NODE, prefs, node), "Node.js")
        self.assertEqual(distinguish(self.BROWSER, prefs, node), "JavaScript")
        self.assertEqual(distinguish(self.NODE, prefs, lambda: None), "JavaScript")  # no Node.js around
        prefs.set("autoDetectJSvsNode", False)
        self.assertEqual(distinguish(self.NODE, prefs, node), "JavaScript")
        prefs.set("preferJavaScriptOverNode", False)
        self.assertEqual(distinguish(self.BROWSER, prefs, node), "Node.js")
        self.assertEqual(distinguish("", prefs, node), "Node.js")

    def test_guess_language(self):
        from unittest import mock
        prefs = PrefSet()
        prefs.set("nodejsDefaultInterpreter", "/usr/bin/node")
        self.assertEqual(language_guess.guess_language("JavaScript", self.NODE, prefs), "Node.js")
        self.assertEqual(language_guess.guess_language("JavaScript", self.BROWSER, prefs), "JavaScript")
        # A mode line decides by itself.
        self.assertEqual(language_guess.guess_language(
            "JavaScript", "// -*- mode: JavaScript -*-\n" + self.NODE, prefs), "JavaScript")
        with mock.patch("qtedit.js_distinguisher.distinguish", side_effect=AssertionError):
            language_guess.guess_language("Python3", self.NODE, prefs)


class WindowTestCase(unittest.TestCase):
    def test_script_without_extension_opens_in_its_language(self):
        window = main_window.MainWindow()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "runme")
                with open(path, "w") as f:
                    f.write("#!/usr/bin/env python3\nprint('hi')\n")
                window.open_file(path)
                self.assertEqual(window._editor().language_name(), "Python3")
        finally:
            window.close_without_asking()
            window.deleteLater()
            _app.processEvents()


if __name__ == "__main__":
    unittest.main()
