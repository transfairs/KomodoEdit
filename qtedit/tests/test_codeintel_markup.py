"""HTML, XML, CSS and PHP code intelligence end to end: qtedit's
CodeIntelClient against the real codeintel3 driver process (UDL
multi-language buffers, the XML catalogs), and the main window's routing
and prefs for them."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication  # noqa: E402

from qtedit import catalogs  # noqa: E402
from qtedit.main_window import MainWindow  # noqa: E402
from qtedit.paths import KOMODO_ROOT  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402

from test_codeintel_js import DriverTestCase as _DriverTestCase, wait_for  # noqa: E402


class DriverTestCase(_DriverTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        results = {}
        cls.client.set_xml_catalogs(catalogs.xml_catalogs({}), callback=lambda r: results.setdefault("ok", r))
        assert wait_for(results, "ok") is not None

    def complete_preceding(self, name, text, language):
        """Complete Word's triggerPrecedingCompletion at the end of `text`:
        the trigger's position and the completions."""
        path = os.path.join(self.tmp.name, name)
        with open(path, "w") as f:
            f.write(text)
        results = {}
        self.client.scan_document(path, text, language, callback=lambda r: results.setdefault("scan", r))
        self.assertIsNotNone(wait_for(results, "scan"))
        self.client.trg_from_pos(path, len(text), lambda r: results.setdefault("trg", r),
                                 text=text, language=language, **{"curr-pos": len(text)})
        trg = wait_for(results, "trg").get("trg")
        self.assertTrue(trg, results["trg"])
        self.client.eval_trigger(trg, lambda r: results.setdefault("eval", r))
        return trg["pos"], [tuple(c) for c in wait_for(results, "eval").get("cplns") or []]

    def test_html_elements_from_the_doctype(self):
        text = ('<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN"\n'
                ' "http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">\n'
                "<html>\n<body>\n<")
        cplns = self.complete("page.html", text, "HTML")
        self.assertIn(("element", "div"), cplns)
        self.assertIn(("element", "table"), cplns)
        self.assertNotIn(("element", "html"), cplns)

    def test_html5_attribute_values(self):
        text = '<!DOCTYPE html>\n<html>\n<body>\n<p dir="'
        cplns = self.complete("dir.html", text, "HTML5")
        self.assertIn(("attribute_value", "ltr"), cplns)
        self.assertIn(("attribute_value", "rtl"), cplns)

    def test_javascript_inside_html(self):
        text = '<html>\n<script type="text/javascript">\nvar s = "abc";\ns.'
        cplns = self.complete("script.html", text, "HTML")
        self.assertIn(("function", "indexOf"), cplns)

    def test_css_properties(self):
        cplns = self.complete("style.css", "body {\n    b", "CSS")
        self.assertIn(("property", "background-color: "), cplns)

    def test_css_preceding(self):
        text = "body {\n    backgr"
        pos, cplns = self.complete_preceding("preceding.css", text, "CSS")
        self.assertEqual(pos, len("body {\n    "))
        self.assertIn(("property", "background-color: "), cplns)

    def test_css_inside_html(self):
        text = "<html>\n<style>\nbody { color: "
        cplns = self.complete("style.html", text, "HTML")
        self.assertIn(("value", "inherit"), cplns)
        self.assertIn(("value", "rgb("), cplns)

    def test_xslt_from_the_namespace(self):
        text = ('<?xml version="1.0"?>\n'
                '<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform">\n'
                "<xsl:")
        cplns = self.complete("sheet.xsl", text, "XSLT")
        # The prefix is typed already.
        self.assertIn(("element", "template"), cplns)

    def test_php_own_class(self):
        text = ("<?php\nclass Greeter {\n    function hello($name) {}\n    public $count;\n}\n"
                "$g = new Greeter();\n$g->")
        cplns = self.complete("greeter.php", text, "PHP")
        self.assertIn(("function", "hello"), cplns)
        self.assertIn(("variable", "count"), cplns)

    def test_php_builtin_functions(self):
        text = "<?php\n$s = str_rep"
        pos, cplns = self.complete_preceding("builtins.php", text, "PHP")
        self.assertEqual(pos, len("<?php\n$s = "))
        self.assertIn(("function", "str_replace"), cplns)


class XMLCatalogsTestCase(unittest.TestCase):
    def test_order(self):
        paths = catalogs.xml_catalogs({catalogs.XML_CATALOGS_PREF: os.pathsep.join(["/a.xml", "", "/b.xml"])})
        self.assertEqual(paths[:2], ["/a.xml", "/b.xml"])
        self.assertEqual(paths[-1], os.path.join(KOMODO_ROOT, "src", "editor", "catalogs", "catalog.xml"))
        self.assertTrue(os.path.isfile(paths[-1]))
        # MXML brings its own catalog.
        self.assertTrue(any(p.endswith(os.path.join("MXML", "xmlcatalogs", "catalog.xml")) for p in paths))


class MainWindowTestCase(unittest.TestCase):
    def setUp(self):
        self.window = MainWindow(restore=False)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.close_without_asking)

    def test_languages(self):
        for language in ("HTML", "HTML5", "XML", "XSLT", "CSS", "Less", "SCSS", "PHP", "Django", "Twig"):
            editor = self.window.new_file(language)
            self.assertEqual(self.window.codeintel_language(editor), language)

    def test_prefs_sent(self):
        prefs = get_global_prefs()
        sent_catalogs = []
        self.window.codeintel.set_xml_catalogs = sent_catalogs.append
        prefs.set("phpDefaultInterpreter", "/opt/php/bin/php")
        prefs.set("phpExtraPaths", "/opt/php-lib")
        prefs.set(catalogs.XML_CATALOGS_PREF, "/my/catalog.xml")
        for name in ("phpDefaultInterpreter", "phpExtraPaths", catalogs.XML_CATALOGS_PREF):
            self.addCleanup(prefs.delete, name)
        QCoreApplication.processEvents()
        sent = self.window.codeintel.prefs
        self.assertEqual(sent["php"], "/opt/php/bin/php")
        self.assertEqual(sent["phpExtraPaths"], "/opt/php-lib")
        self.assertEqual(sent_catalogs[-1][0], "/my/catalog.xml")
