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
