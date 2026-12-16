import os
import tempfile
import unittest
from unittest import mock

from PySide6.QtWidgets import QApplication

from qtedit import keybindings, startup_wizard
from qtedit.prefs import PrefSet

app = QApplication.instance() or QApplication([])


class StartupWizardTestCase(unittest.TestCase):
    def make(self, **values):
        prefs = PrefSet()
        for name, value in values.items():
            prefs.set(name, value)
        wizard = startup_wizard.StartupWizard(prefs=prefs, open_url=lambda url: None,
                                              browsers=[("/usr/bin/firefox", "firefox")])
        self.addCleanup(wizard.deleteLater)
        return wizard, prefs

    def test_pages_and_buttons(self):
        wizard, _ = self.make()
        self.assertEqual(wizard.pages.count(), 3)
        wizard.show()
        self.assertFalse(wizard.back_button.isVisible())
        self.assertTrue(wizard.next_button.isVisible())
        wizard.next_button.click()
        wizard.next_button.click()
        self.assertEqual(wizard.pages.currentIndex(), 2)
        self.assertTrue(wizard.finish_button.isVisible())
        self.assertFalse(wizard.next_button.isVisible())
        wizard.back_button.click()
        self.assertEqual(wizard.pages.currentIndex(), 1)

    def test_fields_start_from_the_prefs(self):
        wizard, _ = self.make(tabWidth=3, useTabs=True, showLineNumbers=False, browser="/opt/b")
        f = wizard.fields
        self.assertEqual(f["indentWidth"].value(), 3)
        self.assertTrue(f["taborspace"].isChecked())
        self.assertFalse(f["showLineNumbers"].isChecked())
        self.assertEqual(f["browser"].currentData(), "/opt/b")
        self.assertEqual(f["colorScheme"].currentData(), "Default")
        for name in ("classicMode", "analytics"):
            self.assertFalse(f[name].isEnabled(), name)
        self.assertTrue(f["nativeBorders"].isEnabled())
        self.assertTrue(f["nativeBorders"].isChecked())  # qtedit's ui.hide.chrome default
        self.assertFalse(f["analytics"].isChecked())

    def test_finish_writes_the_supported_prefs(self):
        wizard, prefs = self.make()
        f = wizard.fields
        f["indentWidth"].setValue(2)
        f["taborspace"].setChecked(True)
        f["minimap"].setChecked(True)
        f["nativeBorders"].setChecked(False)
        f["softchars"].setChecked(False)
        f["autoDelimiters"].setChecked(False)
        f["autofill"].setChecked(True)
        f["snippetBehavior"].group.buttons()[1].setChecked(True)
        f["browser"].setCurrentIndex(f["browser"].findData("/usr/bin/firefox"))
        names = keybindings.scheme_names()
        f["keybinding"].setCurrentIndex(f["keybinding"].findData(names[-1]))
        f["colorScheme"].setCurrentIndex(f["colorScheme"].findData("Tomorrow_Light"))
        wizard.accept()
        self.assertEqual(prefs.get("editor-scheme"), "Tomorrow_Light")
        self.assertEqual(prefs.get("interface-scheme"), "Tomorrow_Light")
        self.assertEqual(prefs.get("widget-scheme"), "Tomorrow_Light")
        self.assertEqual((prefs.get("tabWidth"), prefs.get("indentWidth")), (2, 2))
        self.assertTrue(prefs.get("useTabs"))
        self.assertTrue(prefs.get("editShowMinimap"))
        self.assertTrue(prefs.get("ui.hide.chrome"))
        self.assertFalse(prefs.get("editSmartSoftCharacters"))
        self.assertFalse(prefs.get("codeintelAutoInsertEndTag"))
        self.assertEqual(prefs.get("browser"), "/usr/bin/firefox")
        self.assertEqual(prefs.get(keybindings.PREF), names[-1])
        self.assertFalse(prefs.get("editSmartWrapSelection"))
        self.assertTrue(prefs.get("codeintel_completion_auto_fillups_enabled"))
        self.assertTrue(prefs.get("enableAutoAbbreviations"))
        self.assertEqual(prefs.get("autoAbbreviationTriggerCharacters"), "\\t")

    def test_cancel_changes_nothing(self):
        wizard, prefs = self.make(tabWidth=4)
        wizard.fields["indentWidth"].setValue(8)
        wizard.reject()
        self.assertEqual(prefs.get("tabWidth"), 4)

    def test_new_profile(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "prefs.json")
            with mock.patch("qtedit.prefs._prefs_file_path", return_value=path):
                self.assertTrue(startup_wizard.is_new_profile())
                open(path, "w").close()
                self.assertFalse(startup_wizard.is_new_profile())


if __name__ == "__main__":
    unittest.main()
