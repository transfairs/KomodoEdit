import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox  # noqa: E402

from qtedit import prefs_panels  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.prefs_dialog import PreferencesDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])


class SnapshotTestCase(unittest.TestCase):
    def test_komodo_categories(self):
        labels = [e["label"] for e in prefs_panels.load_ui()["tree"]]
        self.assertEqual(labels[:5], ["Appearance", "Code Intelligence", "Color Scheme", "Commando", "Editor"])
        self.assertIn("Workspace", labels)
        self.assertEqual(len(prefs_panels.load_ui()["panels"]), 34)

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

    def test_two_prefs_per_widget(self):
        self.dialog.show_panel("editorItem")
        panel = self.dialog.stack.currentWidget().widget()
        reload = panel.elements["reload_changed_files"]
        reload.setCurrentIndex(reload.findData("false,"))
        self.assertEqual(self.dialog.changes(), {"donotask_reload_changed_files": False,
                                                 "donotask_action_reload_changed_files": ""})

    def test_unsupported_prefs_are_disabled(self):
        self.dialog.show_panel("editorItem")
        panel = self.dialog.stack.currentWidget().widget()
        self.assertFalse(panel.elements["showWhitespace"].isEnabled())
        self.assertEqual(panel.elements["showWhitespace"].toolTip(), prefs_panels.NOT_SUPPORTED_TIP)

    def test_filter(self):
        self.dialog.filter.setText("whitespace")
        visible = [i.text(0) for i in self.dialog._items() if not i.isHidden()]
        self.assertIn("Editor", visible)
        self.assertNotIn("Printing", visible)
        self.dialog.filter.clear()
        self.assertFalse(any(i.isHidden() for i in self.dialog._items()))


if __name__ == "__main__":
    unittest.main()
