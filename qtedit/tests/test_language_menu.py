import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from qtedit import language_menu, prefs, prefs_panels  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.prefs_dialog import PreferencesDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])

# Komodo 12.10's primary languages (its build's komodo-language-info).
KOMODO_PRIMARY = [
    "AngularJS", "C++", "CoffeeScript", "CSS", "Django", "Go", "Handlebars", "HTML", "HTML5",
    "JavaScript", "JSON", "JSX", "LaravelBlade", "Less", "Markdown", "Mustache", "Node.js", "Perl",
    "PHP", "Python", "Python3", "RHTML", "Ruby", "SCSS", "Tcl", "Text", "XML",
]


class LanguageMenuTestCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._saved = prefs._global_prefs
        prefs._global_prefs = prefs.GlobalPrefSet(os.path.join(self._dir.name, "prefs.json"))

    def tearDown(self):
        prefs._global_prefs = self._saved
        self._dir.cleanup()

    def test_hierarchy(self):
        primaries, others = language_menu.language_hierarchy()
        self.assertEqual(primaries, KOMODO_PRIMARY)
        self.assertEqual(len(primaries) + len(others), 128)  # 129 without Rx (internal)
        self.assertNotIn("Rx", others)
        self.assertIn("Errors", others)  # Komodo's build drops its "internal = True"
        self.assertIn("Smarty", others)
        self.assertEqual(others[:3], ["ActionScript", "Ada", "Apache"])

    def test_primary_pref(self):
        user = PrefSet()
        user.set("languages/Ada/primary", True)
        user.set("languages/Text/primary", False)
        primaries, others = language_menu.language_hierarchy(user)
        self.assertIn("Ada", primaries)
        self.assertIn("Text", others)

    def test_view_as_menu(self):
        chosen = []
        menu = QMenu()
        language_menu.fill_view_as_menu(menu, "Python", chosen.append, on_reset=lambda: None)
        texts = [a.text() for a in menu.actions()]
        self.assertEqual(texts[:3], ["A&ngularJS", "&C++", "&CoffeeScript"])
        self.assertIn("P&ython", texts)
        self.assertEqual(texts[-3:], ["Other", "", "Reset to best guess"])
        python = next(a for a in menu.actions() if a.text() == "P&ython")
        self.assertTrue(python.isChecked())
        other = menu.findChild(QMenu)
        ada = next(a for a in other.actions() if a.text() == "Ada")
        ada.trigger()
        self.assertEqual(chosen, ["Ada"])
        self.assertFalse(python.isChecked())

    def test_langlist(self):
        langlist = language_menu.LanguageList(["(none)", "Off"], ["", "disabled"], prefix="> ")
        values = []
        langlist.valueChanged.connect(values.append)
        menu = langlist.build_menu()
        texts = [a.text() for a in menu.actions()]
        self.assertEqual(texts[:3], ["> (none)", "> Off", "AngularJS"])
        self.assertFalse(menu.actions()[1].isEnabled())
        self.assertEqual(texts[-1], "Other")
        self.assertTrue(langlist.setValue("Python"))
        self.assertEqual((langlist.value(), langlist.currentText()), ("Python", "> Python"))
        self.assertFalse(langlist.setValue("NoSuchLanguage"))
        next(a for a in menu.actions() if a.text() == "Perl").trigger()
        self.assertEqual((values, langlist.currentText()), (["Perl"], "> Perl"))


class NewFilesPanelTestCase(unittest.TestCase):
    def test_default_language_for_new_files(self):
        user = PrefSet()
        dialog = PreferencesDialog(prefs=user)
        try:
            panel = dialog.panel("chrome://komodo/content/pref/pref-newfiles.xul")
            langlist = panel.elements["fileDefaultNew"]
            self.assertIsInstance(langlist, language_menu.LanguageList)
            self.assertTrue(langlist.isEnabled())
            self.assertEqual(langlist.value(), "Text")  # Komodo's default
            next(a for a in langlist.build_menu().actions() if a.text() == "Python").trigger()
            self.assertEqual(dialog.changes(), {"fileDefaultNew": "Python"})
            # Script-driven langlists stay disabled.
            panel = dialog.panel("chrome://komodo/content/pref/pref-indentation.xul")
            self.assertFalse(panel.elements["langList"].isEnabled())
            self.assertEqual(panel.elements["langList"].toolTip(), prefs_panels.NOT_SUPPORTED_TIP)
        finally:
            dialog.deleteLater()
            _app.processEvents()


if __name__ == "__main__":
    unittest.main()
