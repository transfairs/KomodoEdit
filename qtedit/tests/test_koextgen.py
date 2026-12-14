import json
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import koextgen  # noqa: E402

_app = QApplication.instance() or QApplication([])


class KoExtGenTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, *parts):
        with open(os.path.join(self.dir, *parts), encoding="utf-8") as f:
            return f.read()

    def data(self, **extra):
        data = {"vars": koextgen.default_vars(os.path.join(self.dir, "foo.komodoproject")),
                "lang": "Foo", "ext": ".foo", "keywords": ["begin", "end"],
                "line_comment_slashslash": True, "block_comment_c": True}
        data.update(extra)
        return data

    def test_default_vars(self):
        ext_vars = koextgen.default_vars("/x/foo.komodoproject")
        self.assertEqual(ext_vars["name"], "Foo Language")
        self.assertEqual(ext_vars["id"], "foo_language@yourdomain.org")
        self.assertEqual(ext_vars["homepageURL"], "http://yourdomain.org/foo_language")
        self.assertEqual(koextgen.code_safe_lang("C++ Script"), "CPP_Script")

    def test_language_project(self):
        koextgen.create_language_project(self.dir, self.data())
        rdf = self.read("install.rdf")
        self.assertIn("<em:id>foo_language@yourdomain.org</em:id>", rdf)
        self.assertIn("<em:name>foo_language</em:name>", rdf)
        self.assertIn("<em:creator>Me</em:creator>", rdf)
        self.assertIn("content foolanguage content/", self.read("chrome.manifest"))
        udl = self.read("udl", "foo-mainlex.udl")
        self.assertIn("language Foo", udl)
        self.assertIn('# Keywords\n        "begin",\n        "end"\n', udl)
        self.assertIn("\n'//' : paint", udl)
        self.assertIn("\n'/*' : paint", udl)
        self.assertIn("\n#'#' : paint", udl)
        component = self.read("components", "koFoo_UDL_Language.py")
        self.assertIn("defaultExtension = '.foo'", component)
        self.assertIn("lang_from_udl_family = {'SSL': 'Foo'}", component)
        self.assertNotIn("#'//'", component)
        self.assertTrue(os.path.exists(os.path.join(self.dir, "templates", "Common", "Foo.foo")))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "pylib")))
        macros = sorted(os.listdir(os.path.join(self.dir, ".komodotools")))
        self.assertIn("Build.komodotool", macros)
        with open(os.path.join(self.dir, ".komodotools", "UDL Visualization.komodotool")) as f:
            self.assertEqual(json.load(f)["language"], "Python")

    def test_codeintel_and_html_based(self):
        koextgen.create_language_project(self.dir, self.data(enable_codeintel=True, is_html_based=True))
        self.assertIn("'M': 'HTML'", self.read("components", "koFoo_UDL_Language.py"))
        codeintel = self.read("pylib", "codeintel_foo.py")
        self.assertIn('\n    m_lang = "HTML"', codeintel.replace("        ", "    "))
        self.assertIn("class FooLexer(UDLLexer)", codeintel)
        self.assertTrue(os.path.exists(os.path.join(self.dir, "pylib", "cile_foo.py")))

    def test_needs_install_rdf(self):
        with self.assertRaises(koextgen.KoExtError):
            koextgen.create_udl_lang_skel(self.dir, "Foo")

    def test_wizard_data(self):
        wizard = koextgen.ExtGenWizard(koextgen.default_vars("/x/foo.komodoproject"))
        page = wizard.info_page
        page.fields["author-domain"].setText("example.com")
        self.assertEqual(page.id_label.text(), "foo_language@example.com")
        wizard.language_page.lang.setText("Foo")
        wizard.language_page.ext.setText(".foo")
        wizard.language_page.html_based.setChecked(True)
        wizard.language_page.xml_based.setChecked(True)
        data = wizard.data()
        self.assertFalse(data["is_html_based"])
        self.assertTrue(data["is_xml_based"])
        self.assertEqual(data["vars"]["id"], "foo_language@example.com")


if __name__ == "__main__":
    unittest.main()
