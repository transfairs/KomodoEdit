import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox  # noqa: E402

from qtedit import prefs_dialog, prefs_panels  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.prefs_dialog import PreferencesDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])


class SnapshotTestCase(unittest.TestCase):
    def test_komodo_categories(self):
        ours = prefs_panels.REGISTERED_URLS  # (e.g. the debugger's, once a window made it)
        labels = [e["label"] for e in prefs_panels.load_ui()["tree"] if e["url"] not in ours]
        self.assertEqual(labels[:5], ["Appearance", "Code Intelligence", "Color Scheme", "Commando", "Editor"])
        self.assertIn("Workspace", labels)
        panels = [url for url in prefs_panels.load_ui()["panels"] if url not in ours]
        self.assertEqual(len(panels), 37)  # pref.xul + project.xul

    def test_defaults(self):
        prefs = PrefSet()
        self.assertEqual((prefs.get("tabWidth"), prefs.get("useTabs"), prefs.get("caretStyle")), (4, False, 1))
        self.assertIsNone(prefs.get("noSuchPref"))
        self.assertEqual(prefs.get("noSuchPref", 3), 3)


class DialogTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet()
        self.dialog = PreferencesDialog(prefs=self.prefs)

    def tearDown(self):
        self.dialog.deleteLater()
        _app.processEvents()

    def test_every_panel_builds_without_changing_prefs(self):
        for url in prefs_panels.load_ui()["panels"]:
            self.dialog.panel(url)
        self.assertEqual(self.dialog.changes(), {})

    def test_ok_writes_changed_prefs_cancel_does_not(self):
        self.dialog.show_panel("editorItem")
        panel = self.dialog.stack.currentWidget().widget()
        check = panel.elements["checkDiskFile"]
        self.assertIsInstance(check, QCheckBox)
        self.assertTrue(check.isChecked() and check.isEnabled())
        reload = panel.elements["reload_changed_files"]
        self.assertIsInstance(reload, QComboBox)
        self.assertEqual(reload.currentText(), "Reload all files")  # true,All
        check.setChecked(False)
        self.assertFalse(reload.isEnabled())  # updateDoNotAskWidgets
        self.assertEqual(self.dialog.changes(), {"checkDiskFile": False})
        self.dialog.reject()
        self.assertTrue(self.prefs.get("checkDiskFile"))
        self.dialog.accept()
        self.assertIs(self.prefs.get("checkDiskFile"), False)

    def test_checkbox_for_a_pref_without_default(self):
        url = next(u for u in prefs_panels.load_ui()["panels"] if u.endswith("commando/content/ui/pref.xul"))
        panel = self.dialog.panel(url)
        panel.elements["commando_relative_from_currentview"].setChecked(True)
        self.assertEqual(self.dialog.changes(), {"commando_relative_from_currentview": True})

    def test_encoding_list(self):
        panel = self.dialog.panel("chrome://komodo/content/pref/pref-intl.xul")
        combo = panel.elements["encodingDefault"]
        self.assertTrue(combo.isEnabled())
        self.assertEqual(combo.currentData(), "utf-8")
        combo.setCurrentIndex(combo.findData("cp1252"))
        self.assertEqual(self.dialog.changes(), {"encodingDefault": "cp1252"})

    def test_find_panel_enabling(self):
        panel = self.dialog.panel("chrome://komodo/content/pref/pref-find.xul")
        check, box = panel.elements["find-skipLargeFilesEnabled"], panel.elements["find-skipFileSizesLargerThan"]
        self.assertTrue(check.isChecked() and box.isEnabled())
        self.assertEqual(box.text(), "104857600")
        check.setChecked(False)
        self.assertFalse(box.isEnabled())  # pref_findSkipLargeFiles_doEnabling
        box.setText("10")
        self.assertEqual(self.dialog.changes(), {"find-skipLargeFilesEnabled": False,
                                                 "find-skipFileSizesLargerThan": 10})

    def test_web_panel_browsers(self):
        from unittest import mock
        self.prefs.set("browser", "/opt/my browser/run")
        with mock.patch("qtedit.preview.possible_browsers", return_value=[("/usr/bin/firefox", "firefox")]):
            panel = self.dialog.panel("chrome://komodo/content/pref/pref-web.xul")
        combo = panel.elements["selectedbrowser"]
        self.assertTrue(combo.isEnabled())
        self.assertEqual([combo.itemData(i) for i in range(combo.count())],
                         ["", "/usr/bin/firefox", "/opt/my browser/run"])
        self.assertEqual(combo.currentData(), "/opt/my browser/run")
        with mock.patch("qtedit.prefs_panels.QFileDialog.getOpenFileName", return_value=("/x y/b", "")):
            panel._script.browse()
        self.assertEqual(self.dialog.changes(), {"browser": '"/x y/b"'})

    def test_two_prefs_per_widget(self):
        self.dialog.show_panel("editorItem")
        panel = self.dialog.stack.currentWidget().widget()
        reload = panel.elements["reload_changed_files"]
        reload.setCurrentIndex(reload.findData("false,"))
        self.assertEqual(self.dialog.changes(), {"donotask_reload_changed_files": False,
                                                 "donotask_action_reload_changed_files": ""})

    def test_unsupported_prefs_are_disabled(self):
        # pychecker: Python 2 only and long dead
        panel = self.dialog.panel("chrome://komodo/content/pref/pref-syntax-checking.xul")
        self.assertFalse(panel.elements["lint_python_with_pychecker"].isEnabled())
        self.assertEqual(panel.elements["lint_python_with_pychecker"].toolTip(),
                         prefs_panels.NOT_SUPPORTED_TIP)
        self.dialog.show_panel("editorItem")
        panel = self.dialog.stack.currentWidget().widget()
        self.assertTrue(panel.elements["showWhitespace"].isEnabled())

    def test_filter(self):
        self.dialog.filter.setText("whitespace")
        visible = [i.text(0) for i in self.dialog._items() if not i.isHidden()]
        self.assertIn("Editor", visible)
        self.assertNotIn("Printing", visible)
        self.dialog.filter.clear()
        self.assertFalse(any(i.isHidden() for i in self.dialog._items()))


class StyleTestCase(unittest.TestCase):
    """Values the dialog takes from Komodo's skin."""

    def test_skin_values(self):
        from qtedit.skin import qss
        spec = qss.control_spec(14.67)
        self.assertEqual((spec.checkbox, spec.radio), (("\uf0c8", "\uf14a"), ("\uf111", "\uf058")))
        self.assertEqual((spec.glyph_px, spec.checkbox_spacing, spec.radio_spacing), (14, 4, 4))
        metrics = qss.groupbox_metrics(14.67)
        self.assertEqual(metrics, {"padding": (5, 0, 5, 0), "body_padding": (10, 10, 10, 10),
                                   "body_margin_bottom": 22})
        self.assertEqual(prefs_dialog.category_row_height(), 24)

    def test_inline_style_margins(self):
        panel = prefs_panels.Panel("chrome://komodo/content/pref/pref-editor.xul")
        inner = panel.elements["detect_changed_files_vbox"]
        wrapper = inner.parentWidget()
        self.assertEqual(wrapper.layout().contentsMargins().left(), 27)  # style="margin-left: 27px;"
        self.assertIn("padding-top: 5px", panel.elements["showFileConflictAlertDialog"].styleSheet())
        panel.deleteLater()


if __name__ == "__main__":
    unittest.main()


class IndentationPanelTestCase(unittest.TestCase):
    def test_per_language_settings(self):
        from qtedit.prefs import PrefSet
        from qtedit.prefs_dialog import PreferencesDialog
        prefs = PrefSet()
        dialog = PreferencesDialog(prefs=prefs, current_language="Ruby")
        panel = dialog.panel("chrome://komodo/content/pref/pref-indentation.xul")
        e = panel.elements
        self.assertEqual((e["langList"].value(), e["indentWidthLang"].text()), ("Ruby", "2"))
        e["indentWidthLang"].setText("3")
        panel._script.change_language("Makefile", select=True)
        self.assertTrue(e["useTabsLang"].isChecked())
        e["useTabsLang"].setChecked(False)
        self.assertEqual(dialog.changes(), {"languages/Ruby/indentWidth": 3,
                                            "languages/Makefile/useTabs": False})
        dialog.apply()
        self.assertEqual(prefs.get("languages/Ruby/indentWidth"), 3)
        self.assertEqual(dialog.changes(), {})
