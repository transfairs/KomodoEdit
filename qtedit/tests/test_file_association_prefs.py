import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from qtedit import file_associations, prefs  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.prefs_dialog import PreferencesDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])

URL = "chrome://komodo/content/pref/pref-association.xul"


class DiffsTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet()
        saved = prefs._global_prefs
        prefs._global_prefs = self.prefs
        self.addCleanup(setattr, prefs, "_global_prefs", saved)

    def test_diffs_change_the_lookup(self):
        self.assertEqual(file_associations.suggest_language_for_file("a.rb"), "Ruby")
        self.assertEqual(file_associations.suggest_language_for_file("a.qtx"), "")
        self.prefs.set("fileAssociationDiffs", "[('+', '*.qtx', 'Lua'), ('-', '*.rb', 'Ruby')]")
        self.assertEqual(file_associations.suggest_language_for_file("a.qtx"), "Lua")
        self.assertNotEqual(file_associations.suggest_language_for_file("a.rb"), "Ruby")
        self.assertIn(("*.qtx", "Lua"), file_associations.associations())

    def test_pref_string_is_a_diff_against_the_factory(self):
        pairs = [p for p in file_associations.associations() if p != ("*.rb", "Ruby")]
        pairs.append(("*.qtx", "Lua"))
        text = file_associations.create_pref_string(pairs)
        self.assertEqual(file_associations.parse_diffs(text), [("+", "*.qtx", "Lua"), ("-", "*.rb", "Ruby")])
        self.assertEqual(file_associations.create_pref_string(file_associations.associations()), "[]")


class AssociationPanelTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet()
        saved = prefs._global_prefs
        prefs._global_prefs = self.prefs
        self.addCleanup(setattr, prefs, "_global_prefs", saved)
        self.dialog = PreferencesDialog(prefs=self.prefs)
        self.addCleanup(self.dialog.deleteLater)
        self.panel = self.dialog.panel(URL)
        self.e = self.panel.elements

    def row(self, pattern):
        tree = self.e["associationList"]
        return next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                    if tree.topLevelItem(i).text(0) == pattern)

    def test_lists_associations_and_shows_the_language(self):
        tree = self.e["associationList"]
        self.assertTrue(tree.isEnabled())
        self.assertEqual(tree.currentItem(), tree.topLevelItem(0))
        tree.setCurrentItem(self.row("*.rb"))
        self.assertEqual(self.e["languageList"].value(), "Ruby")
        self.assertEqual(self.dialog.changes(), {})

    def test_change_language_remove_add(self):
        self.e["associationList"].setCurrentItem(self.row("*.rb"))
        self.e["languageList"].setValue("Python")
        self.e["languageList"].valueChanged.emit("Python")
        self.e["associationList"].setCurrentItem(self.row("*.pl"))
        self.e["removeButton"].click()
        self.assertFalse(self.e["addButton"].isEnabled())
        self.e["addPatternTextfield"].setText("*.py")  # taken
        self.assertFalse(self.e["addButton"].isEnabled())
        self.e["addPatternTextfield"].setText("*.qtx")
        self.e["addLanguageList"].setValue("Lua")
        self.e["addButton"].click()
        self.assertEqual(self.e["addPatternTextfield"].text(), "")
        diffs = file_associations.parse_diffs(self.dialog.changes()["fileAssociationDiffs"])
        self.assertEqual(sorted(diffs), [("+", "*.qtx", "Lua"), ("+", "*.rb", "Python"),
                                         ("-", "*.pl", "Perl"), ("-", "*.rb", "Ruby")])
        self.dialog.accept()
        self.assertEqual(file_associations.suggest_language_for_file("x.qtx"), "Lua")

    def test_ok_asks_about_a_typed_pattern(self):
        self.e["addPatternTextfield"].setText("*.qtx")
        self.e["addLanguageList"].setValue("Lua")
        with mock.patch("qtedit.prefs_panels.QMessageBox.exec", return_value=QMessageBox.StandardButton.Cancel):
            self.assertFalse(self.dialog.apply())
        with mock.patch("qtedit.prefs_panels.QMessageBox.exec", return_value=QMessageBox.StandardButton.Yes):
            self.assertTrue(self.dialog.apply())
        self.assertEqual(file_associations.suggest_language_for_file("x.qtx"), "Lua")


if __name__ == "__main__":
    unittest.main()
