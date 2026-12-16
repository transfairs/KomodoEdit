import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from pyside6_scintilla import colour_to_scintilla  # noqa: E402

from qtedit import dialogs, prefs, scheme_editor, schemes  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


class ColorSchemeEditorTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(schemes, "user_scheme_dir", return_value=self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.prefs = PrefSet()
        saved = prefs._global_prefs
        prefs._global_prefs = self.prefs
        self.addCleanup(setattr, prefs, "_global_prefs", saved)
        self.editor = scheme_editor.ColorSchemeEditor(prefs=self.prefs)
        self.addCleanup(self.editor.deleteLater)

    def select(self, name):
        item = self.editor._find_property(name)
        self.assertIsNotNone(item, name)
        self.editor.property_list.setCurrentItem(item)

    def test_opens_on_the_editor_scheme(self):
        e = self.editor
        self.assertEqual(e.scheme_list.currentData(), "Default")
        self.assertEqual(e.language_list.value(), scheme_editor.EDITOR)
        self.assertEqual(e.selected_property()["name"], "default_fixed")
        self.assertTrue(e.field_rows["face"].isVisibleTo(e))
        self.assertFalse(e.field_rows["color"].isVisibleTo(e))
        self.assertFalse(e.save_button.isVisibleTo(e))  # Komodo's own scheme
        self.assertIn("import math", e.sample.current_text())
        self.assertEqual(e.sample.language_name(), "Python")

    def test_first_change_asks_for_a_new_scheme(self):
        e = self.editor
        self.select("comments")
        with mock.patch.object(dialogs, "prompt", return_value="Mine"):
            e.fields["fore"]._on_pick(0x0000FF)
        self.assertEqual(e.scheme.name, "Mine")
        self.assertEqual(e.scheme_list.currentData(), "Mine")
        self.assertTrue(e.save_button.isVisibleTo(e))
        self.assertEqual(colour_to_scintilla(e.sample.styleFore(1)), 0x0000FF)  # red, as 0xBBGGRR
        self.assertEqual(schemes.load("Default").aspect("", "comments", "fore"),
                         schemes.editable("Default").aspect("", "comments", "fore"))
        self.assertNotIn("Mine", schemes.scheme_names())  # not saved yet
        e.save_button.click()
        self.assertEqual(schemes.load("Mine").aspect("", "comments", "fore"), 0x0000FF)
        e.apply_scheme()
        self.assertEqual(self.prefs.get("editor-scheme"), "Mine")
        with mock.patch.object(dialogs, "yes_no", return_value="Yes"):
            e.delete_scheme()
        self.assertNotIn("Mine", schemes.scheme_names())
        self.assertEqual(self.prefs.get("editor-scheme"), "Default")  # inherited again
        self.assertEqual(e.scheme.name, "Default")

    def test_cancelled_name_changes_nothing(self):
        e = self.editor
        self.select("comments")
        with mock.patch.object(dialogs, "prompt", return_value=None):
            e.fields["bold"].click()
        self.assertEqual(e.scheme.name, "Default")
        self.assertFalse(e.scheme.dirty)
        self.assertFalse(e.fields["bold"].isChecked())

    def test_taken_name_is_asked_again(self):
        e = self.editor
        with mock.patch.object(dialogs, "prompt", side_effect=["Monokai", "a/b", "Fresh"]) as prompt, \
                mock.patch.object(dialogs, "alert") as alert:
            self.assertTrue(e.new_scheme())
        self.assertEqual(prompt.call_count, 3)
        self.assertEqual(alert.call_count, 2)
        self.assertEqual(e.scheme.name, "Fresh")

    def test_language_styles(self):
        e = self.editor
        e.language_list.setValue("Perl")
        e.on_update_language("Perl")
        self.assertEqual(self.prefs.get(scheme_editor.LANGUAGE_PREF), "Perl")
        self.assertIn("$salad", e.sample.current_text())
        names = [e.property_list.item(i).data(0x0100)["name"] for i in range(e.property_list.count())]
        self.assertIn("comments", names)
        self.assertNotIn("bracebad", names)
        e.scheme = e.scheme.clone("PerlOnly")
        e.sample.scheme_override = e.scheme
        self.select("comments")
        e.fields["fore"]._on_pick(0x00FF00)
        self.assertEqual(e.scheme.languages["Perl"]["comments"]["fore"], 0x00FF00)
        self.assertNotEqual(e.scheme.common["comments"].get("fore"), 0x00FF00)
        e.reset_property()
        self.assertEqual(e.scheme.languages["Perl"]["comments"], {})

    def test_indicator_sample_and_click(self):
        e = self.editor
        self.select("linter_error")
        self.assertEqual(e.loaded_sample, "indicators")
        self.assertTrue(e.field_rows["indicator-style"].isVisibleTo(e))
        line = scheme_editor.INDICATOR_NAMES.index("tag_matching")
        e.sample.gotoPos(e.sample.positionFromLine(line) + 1)
        e.on_click_sample()
        self.assertEqual(e.selected_property()["name"], "tag_matching")
        self.select("comments")
        e.sample.gotoPos(e.sample.current_text().index("# one line") + 2)
        e.on_click_sample()
        self.assertEqual(e.selected_property()["name"], "comments")


class ColorSchemePanelTestCase(unittest.TestCase):
    def test_button_opens_the_editor(self):
        from qtedit.prefs_dialog import PreferencesDialog
        dialog = PreferencesDialog(prefs=PrefSet())
        self.addCleanup(dialog.deleteLater)
        panel = dialog.panel("chrome://komodo/content/pref/pref-alllangfonts.xul")
        button = panel.elements["openEditor"]
        self.assertTrue(button.isEnabled())
        with mock.patch.object(scheme_editor, "show") as show, \
                mock.patch.object(dialogs, "yes_no_cancel", return_value="Cancel") as ask:
            button.click()
        ask.assert_called_once()  # another panel is open: save the prefs?
        show.assert_not_called()
        with mock.patch.object(scheme_editor, "show") as show, \
                mock.patch.object(dialogs, "yes_no_cancel", return_value="No"):
            button.click()
        show.assert_called_once()


if __name__ == "__main__":
    unittest.main()
