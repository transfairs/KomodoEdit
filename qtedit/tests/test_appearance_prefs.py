import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QFontDatabase  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import editor as editor_module, prefs  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.prefs_dialog import PreferencesDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])

URL = "chrome://komodo/content/pref/pref-ui.xul"


class EditorFontTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet()
        saved = prefs._global_prefs
        prefs._global_prefs = self.prefs
        self.addCleanup(setattr, prefs, "_global_prefs", saved)

    def test_effective_font(self):
        installed = QFontDatabase.families()[0]
        self.assertEqual(editor_module.effective_font(f'"No Such Font", "{installed}", serif'), installed)
        self.assertEqual(editor_module.effective_font('"No Such Font", Fallback'), "Fallback")

    def test_defer_uses_the_scheme(self):
        self.assertEqual(editor_module.editor_font_settings(self.prefs)[1:],
                         (editor_module.EDITOR_FONT_SIZE, editor_module.LINE_SPACING))

    def test_prefs_apply_to_open_editors(self):
        editor = editor_module.CodeEditor()
        self.addCleanup(editor.deleteLater)
        family = QFontDatabase.families()[0]
        self.prefs.set("editor-font", family)
        self.prefs.set("editor-font-size", 17)
        self.prefs.set("editor-line-spacing", 5)
        self.assertEqual(editor.styleSize(editor_module.STYLE_DEFAULT), editor_module.EDITOR_FONT_SIZE)
        self.prefs.set("editor-font-defer", False)
        self.assertEqual(editor.styleSize(editor_module.STYLE_DEFAULT), 17)
        self.assertEqual(editor.styleSize(0), 17)
        self.assertEqual(editor.styleFont(editor_module.STYLE_DEFAULT), family)
        self.assertEqual(editor.extraDescent(), 3)  # ceil(5 / 2)
        self.prefs.set("editor-font-defer", True)
        self.assertEqual(editor.styleSize(0), editor_module.EDITOR_FONT_SIZE)


class AppearancePanelTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet()
        self.dialog = PreferencesDialog(prefs=self.prefs)
        self.addCleanup(self.dialog.deleteLater)
        self.e = self.dialog.panel(URL).elements

    def test_defer_disables_the_font_widgets(self):
        self.assertTrue(self.e["editor-font-defer"].isChecked())
        self.assertFalse(self.e["editor-font"].isEnabled())
        self.assertFalse(self.e["editor-font-size"].isEnabled())
        self.e["editor-font-defer"].setChecked(False)
        self.assertTrue(self.e["editor-font"].isEnabled())
        self.assertTrue(self.e["editor-line-spacing"].isEnabled())
        self.assertFalse(self.e["interface-font"].isEnabled())  # its own defer box
        self.assertEqual(self.dialog.changes(), {"editor-font-defer": False})

    def test_choosing_a_font_saves_it(self):
        self.assertEqual(self.e["editor-font"].value(),
                         editor_module.effective_font(self.prefs.get("editor-font")))
        family = QFontDatabase.families()[-1]
        self.e["editor-font-defer"].setChecked(False)
        self.e["editor-font"]._choose(family)
        self.e["editor-font-size"].setCurrentIndex(self.e["editor-font-size"].findData("14"))
        self.dialog.accept()
        self.assertEqual(self.prefs.get("editor-font"), family)
        self.assertEqual(self.prefs.get("editor-font-size"), 14)

    def test_editor_scheme_list(self):
        combo = self.e["editor-scheme"]
        self.assertTrue(self.e["link-schemes"].isChecked())
        self.e["link-schemes"].click()  # off, so the editor scheme is its own
        self.assertTrue(combo.isEnabled())
        self.assertEqual(combo.currentData(), "Default")
        names = [combo.itemData(i) for i in range(combo.count()) if combo.itemData(i)]
        self.assertIn("Monokai", names)
        self.assertLess(names.index("Monokai"), names.index("Classic"))  # dark first
        combo.setCurrentIndex(combo.findData("Monokai"))
        self.dialog.accept()
        self.assertEqual(self.prefs.get("editor-scheme"), "Monokai")

    def test_link_schemes(self):
        self.assertTrue(self.e["interface-scheme"].isEnabled())
        self.assertFalse(self.e["widget-scheme"].isEnabled())
        self.assertFalse(self.e["editor-scheme"].isEnabled())
        self.e["link-schemes"].click()
        self.assertTrue(self.e["widget-scheme"].isEnabled())
        interface = self.e["interface-scheme"]
        interface.setCurrentIndex(interface.findData("Monokai"))
        interface.activated.emit(interface.currentIndex())
        self.assertEqual(self.e["editor-scheme"].currentData(), "Default")  # not linked
        self.e["link-schemes"].click()
        self.assertFalse(self.e["editor-scheme"].isEnabled())
        self.assertEqual(self.e["widget-scheme"].currentData(), "Monokai")
        self.assertEqual(self.e["editor-scheme"].currentData(), "Monokai")
        interface.setCurrentIndex(interface.findData("Classic"))
        interface.activated.emit(interface.currentIndex())
        self.assertEqual(self.e["editor-scheme"].currentData(), "Classic")
        self.dialog.accept()
        for pref in ("interface-scheme", "widget-scheme", "editor-scheme"):
            self.assertEqual(self.prefs.get(pref), "Classic")

    def test_loading_keeps_differing_schemes(self):
        prefs = PrefSet()
        prefs.set("editor-scheme", "Monokai")
        dialog = PreferencesDialog(prefs=prefs)
        self.addCleanup(dialog.deleteLater)
        e = dialog.panel(URL).elements
        self.assertEqual(e["editor-scheme"].currentData(), "Monokai")
        self.assertEqual(dialog.changes(), {})

    def test_interface_font(self):
        self.assertFalse(self.e["interface-font-size"].isEnabled())
        self.e["interface-font-defer"].setChecked(False)
        self.assertTrue(self.e["interface-font"].isEnabled())
        self.assertTrue(self.e["interface-font-size"].isEnabled())
        family = QFontDatabase.families()[-1]
        self.e["interface-font"]._choose(family)
        self.e["interface-font-size"].setCurrentIndex(self.e["interface-font-size"].findData("1.1rem"))
        self.dialog.accept()
        self.assertEqual(self.prefs.get("interface-font"), family)
        self.assertEqual(self.prefs.get("interface-font-size"), "1.1rem")
        self.assertFalse(self.prefs.get("interface-font-defer"))

    def test_window_borders(self):
        """ui.hide.chrome is inverted ("Use native window borders"); the
        window button prefs show only without them."""
        borders, button_prefs = self.e["ui.hide.chrome"], self.e["windowButtonPrefs"]
        self.assertTrue(borders.isEnabled())
        self.assertTrue(borders.isChecked())
        self.assertTrue(button_prefs.isHidden())
        borders.setChecked(False)
        self.assertFalse(button_prefs.isHidden())
        self.assertTrue(self.e["ui.windowbuttons.left"].isEnabled())
        self.e["ui.windowbuttons.left"].setChecked(True)
        self.e["ui.windowbuttons.close.ordinal"].setText("0")
        self.dialog.accept()
        self.assertTrue(self.prefs.get("ui.hide.chrome"))
        self.assertTrue(self.prefs.get("ui.windowbuttons.left"))
        self.assertEqual(self.prefs.get("ui.windowbuttons.close.ordinal"), 0)


if __name__ == "__main__":
    unittest.main()
