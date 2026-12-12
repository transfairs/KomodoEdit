import os
import tempfile
import unittest

from PySide6.QtWidgets import QApplication

from qtedit.prefs import DocumentPrefStore, PrefSet
from qtedit.projects import model as project_model

app = QApplication.instance() or QApplication([])


class PrefChainTestCase(unittest.TestCase):
    def test_child_sees_parent_changes_unless_set_locally(self):
        root = PrefSet()
        project = PrefSet(root)
        doc = PrefSet(project)
        seen = []
        doc.changed.connect(seen.append)
        root.set("tabWidth", 3)
        self.assertEqual(doc.get("tabWidth"), 3)
        project.set("tabWidth", 5)
        self.assertEqual(doc.get("tabWidth"), 5)
        doc.set("tabWidth", 7)
        root.set("tabWidth", 2)
        self.assertEqual(doc.get("tabWidth"), 7)
        self.assertEqual(seen, ["tabWidth", "tabWidth", "tabWidth"])
        doc.delete("tabWidth")
        self.assertEqual(doc.get("tabWidth"), 5)

    def test_set_parent_reports_the_names_that_moved(self):
        root = PrefSet()
        project = PrefSet(root)
        project.set("useTabs", True)
        project.set("indentWidth", 8)
        doc = PrefSet(root)
        doc.set("indentWidth", 2)
        seen = []
        doc.changed.connect(seen.append)
        doc.set_parent(project)
        self.assertEqual(seen, ["useTabs"])
        self.assertTrue(doc.get("useTabs"))
        seen.clear()
        doc.set_parent(root)
        self.assertEqual(seen, ["useTabs"])
        project.set("useTabs", False)  # no longer connected
        self.assertEqual(seen, ["useTabs"])


class ProjectPrefsTestCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = self._dir.name

    def tearDown(self):
        self._dir.cleanup()

    def _write(self, prefs_xml):
        path = os.path.join(self.dir, "p.komodoproject")
        with open(path, "w") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<project id="x" kpf_version="5" name="p.komodoproject">\n'
                    f'<preference-set idref="x">{prefs_xml}</preference-set>\n</project>\n')
        return path

    def test_typed_values_and_round_trip(self):
        path = self._write(
            '<string id="import_exclude_matches">*.*~;*%25*;tmp</string>'
            '<boolean id="useTabs">1</boolean><long id="indentWidth">2</long>'
            '<double id="ratio">0.5</double><string relative="path" id="dir">sub</string>'
            '<preference-set id="nested"><long id="a">1</long></preference-set>')
        project = project_model.load_project(path)
        values = project_model.project_prefs(project)
        self.assertEqual(values["import_exclude_matches"], "*.*~;*%*;tmp")
        self.assertIs(values["useTabs"], True)
        self.assertEqual(values["indentWidth"], 2)
        self.assertEqual(values["ratio"], 0.5)
        self.assertEqual(values["dir"], os.path.join(self.dir, "sub"))
        self.assertNotIn("nested", values)

        self.assertFalse(project_model.set_project_pref(project, "indentWidth", 2))
        self.assertTrue(project_model.set_project_pref(project, "indentWidth", 3))
        self.assertTrue(project_model.set_project_pref(project, "tabWidth", 4))
        self.assertTrue(project_model.set_project_pref(project, "useTabs", None))
        self.assertTrue(project_model.set_project_pref(project, "pattern", "a%b"))
        project_model.save_project(project)
        with open(path) as f:
            text = f.read()
        self.assertIn('<string id="pattern">a%25b</string>', text)
        self.assertIn('<long id="a">1</long>', text)
        values = project_model.project_prefs(project_model.load_project(path))
        self.assertEqual((values["indentWidth"], values["tabWidth"], values["pattern"]), (3, 4, "a%b"))
        self.assertNotIn("useTabs", values)

    def test_contains_path(self):
        project = project_model.load_project(self._write(""))
        self.assertTrue(project_model.contains_path(project, os.path.join(self.dir, "a", "b.py")))
        self.assertFalse(project_model.contains_path(project, self.dir + "x/b.py"))
        elsewhere = tempfile.mkdtemp()
        try:
            project.folders.append(project_model.ProjectFolder("lib", os.path.relpath(elsewhere, self.dir)))
            self.assertTrue(project_model.contains_path(project, os.path.join(elsewhere, "c.py")))
        finally:
            os.rmdir(elsewhere)


class DocumentPrefStoreTestCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._dir.name, "docstate.json")

    def tearDown(self):
        self._dir.cleanup()

    def test_local_values_persist_and_follow_save_as(self):
        root = PrefSet()
        store = DocumentPrefStore(self.path, size=2)
        prefs = store.prefs_for("/a.py", root)
        prefs.set("tabWidth", 3)
        root.set("indentWidth", 9)  # inherited: not stored
        again = DocumentPrefStore(self.path, size=2)
        self.assertEqual(again.get("/a.py"), {"tabWidth": 3})
        store.rekey(prefs, "/b.py")
        self.assertEqual(DocumentPrefStore(self.path).get("/b.py"), {"tabWidth": 3})
        store.prefs_for("/c.py", root).set("useTabs", True)
        store.prefs_for("/d.py", root).set("useTabs", True)
        reread = DocumentPrefStore(self.path)
        self.assertEqual(reread.get("/a.py"), {})  # the oldest fell out
        self.assertEqual(reread.get("/d.py"), {"useTabs": True})
        prefs.delete("tabWidth")


if __name__ == "__main__":
    unittest.main()


class IndentationPrefsTestCase(unittest.TestCase):
    def setUp(self):
        from qtedit.editor import CodeEditor
        self.root = PrefSet()
        self.editor = CodeEditor()
        self.prefs = PrefSet(self.root)
        self.editor.use_prefs(self.prefs)

    def _load(self, text, language):
        self.editor.setText(text)
        self.editor.set_komodo_language(language)
        self.editor.guess_indentation()
        ed = self.editor
        return ed.useTabs(), ed.indent(), ed.tabWidth()

    def test_language_values_come_first_at_every_level(self):
        from qtedit import indentation
        project = PrefSet(self.root)
        doc = PrefSet(project)
        self.root.set("indentWidth", 4)
        self.assertEqual(indentation.language_pref(doc, "Ruby", "indentWidth"), 2)  # Komodo's default
        self.assertTrue(indentation.language_pref(doc, "Makefile", "useTabs"))
        project.set("indentWidth", 8)
        self.root.set("languages/Ruby/indentWidth", 3)
        self.assertEqual(indentation.language_pref(doc, "Ruby", "indentWidth"), 3)
        self.assertEqual(indentation.language_pref(doc, "Python", "indentWidth"), 8)

    def test_smart_tabs_guess_from_code_lines(self):
        self.root.set("useSmartTabs", True)
        text = 'def f():\n  # comment\n  """doc\n x"""\n  return 1\n'
        self.assertEqual(self._load(text, "Python"), (False, 2, 2))
        self.assertEqual(self._load("if x:\n\tpass\n", "Python"), (True, 4, 4))
        self.assertEqual(self._load("x = 1\n", "Python"), (False, 4, 4))
        self.prefs.set("indentWidth", 3)  # the file's own value wins
        self.assertEqual(self.editor.indent(), 3)

    def test_without_smart_tabs_the_prefs_apply(self):
        self.root.set("useSmartTabs", False)
        self.root.set("tabWidth", 8)
        self.assertEqual(self._load("def f():\n  return 1\n", "Python"), (False, 4, 8))
        self.root.set("languages/Python/indentWidth", 6)
        self.assertEqual(self.editor.indent(), 6)
