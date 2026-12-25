import json
import os
import tempfile
import unittest

from qtedit.toolbox import model

KTF = """<!--
komodo tool: HTML 5
===================
is_clean: true
language: HTML5
type: template
version: 1.1.5
===================-->
<!DOCTYPE html>
<html></html>
"""


class TemplatesTestCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()

    def test_read_clean_data(self):
        data = model.read_clean_data(KTF, "x.ktf")
        self.assertEqual((data["name"], data["language"], data["type"]), ("HTML 5", "HTML5", "template"))
        self.assertEqual(data["value"], "<!DOCTYPE html>\n<html></html>\n")
        self.assertIsNone(model.read_clean_data("just text\nmore\nlines\n", "y.ktf"))
        python = model.read_clean_data("# komodo tool: Python3\n# ===\n# language: Python3\n"
                                       "# type: template\n# ===\n", "p.ktf")
        self.assertEqual((python["language"], python["value"]), ("Python3", ""))

    def test_scan_update_and_create(self):
        path = os.path.join(self.root, "HTML 5.ktf")
        with open(path, "w", encoding="utf-8") as f:
            f.write(KTF)
        (trail, item), = model.templates(model.scan_toolbox(self.root))
        self.assertEqual((trail, item.language), ([], "HTML5"))
        model.update_item(path, item.name, item.type, "<p>x</p>\n", language=item.language)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), KTF.split("<!DOCTYPE")[0] + "<p>x</p>\n")
        model.create_item(self.root, "Mine", model.TEMPLATE, "a\nb", language="Python")
        names = sorted((i.name, i.language, i.value) for _t, i in model.templates(model.scan_toolbox(self.root)))
        self.assertEqual(names, [("HTML 5", "HTML5", "<p>x</p>\n"), ("Mine", "Python", "a\nb")])

    def test_update_keeps_a_snippets_other_fields(self):
        path = model.create_item(self.root, "s", model.SNIPPET, "x")
        item, = model.scan_toolbox(self.root).items
        self.assertEqual((item.data["set_selection"], item.language), ("false", "Text"))
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        data.update(auto_abbreviation="true", language="Python", keyboard_shortcut="Ctrl+1")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        model.update_item(path, "s", model.SNIPPET, "y")
        item, = model.scan_toolbox(self.root).items
        self.assertEqual((item.value, item.language, item.data["auto_abbreviation"],
                          item.data["keyboard_shortcut"]), ("y", "Python", "true", "Ctrl+1"))

    def test_import_file_templates_once(self):
        self.assertTrue(model.import_file_templates(self.root))
        self.assertTrue(os.path.isdir(os.path.join(self.root, "File Templates", "Languages")))
        self.assertFalse(os.path.exists(os.path.join(self.root, "File Templates", "Web", ".consign")))
        self.assertFalse(model.import_file_templates(self.root))


class SampleToolsTestCase(unittest.TestCase):
    """koInitService.installSampleTools."""

    def test_samples_installed_once_per_platform(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertTrue(model.import_sample_tools(root, windows=False))
            names = sorted(os.listdir(root))
            self.assertIn("Sample_Macros", names)
            self.assertIn("HTML", names)
            self.assertIn("Find_in_Files.ktf", names)
            self.assertIn("Count_words_in_selection_using_wc_.ktf", names)
            self.assertNotIn("Start_Browser.ktf", names)
            tree = model.scan_toolbox(root)
            find = next(i for i in tree.items if i.name == "Find in Files")
            self.assertEqual(find.type, model.COMMAND)
            self.assertIn("xargs", find.value)  # the .std variant
            macros = next(f for f in tree.folders if f.name == "Sample Macros").items
            self.assertEqual(sorted(m.name for m in macros),
                             ["Create Directory Shortcut", "Run the current Macro", "View about:config",
                              "Watch Komodo Error Log"])
            self.assertTrue(all(m.data["language"] == "JavaScript" for m in macros))
            # Deleted samples stay deleted.
            os.remove(os.path.join(root, "Find_in_Files.ktf"))
            self.assertFalse(model.import_sample_tools(root, windows=False))
            self.assertNotIn("Find_in_Files.ktf", os.listdir(root))

    def test_windows_variants(self):
        with tempfile.TemporaryDirectory() as root:
            model.import_sample_tools(root, windows=True)
            names = os.listdir(root)
            self.assertIn("Start_Browser.ktf", names)
            self.assertNotIn("Count_words_in_selection_using_wc_.ktf", names)
            with open(os.path.join(root, "Find_in_Files.ktf"), encoding="utf-8") as f:
                self.assertNotIn("xargs", f.read())
