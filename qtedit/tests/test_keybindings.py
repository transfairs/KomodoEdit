import os
import shutil
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QKeySequence  # noqa: E402
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox  # noqa: E402

from qtedit import keybindings, prefs  # noqa: E402
from qtedit.key_prefs import event_to_label  # noqa: E402
from qtedit.menus import Command, MenuBuilder  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.prefs_dialog import PreferencesDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])

URL = "chrome://komodo/content/pref/pref-keys.xul"


class UserDirTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        patcher = mock.patch.object(keybindings, "user_scheme_dir", return_value=self.tmp)
        patcher.start()
        self.addCleanup(patcher.stop)
        keybindings._cache.clear()
        self.addCleanup(keybindings._cache.clear)


class BindingsTestCase(UserDirTestCase):
    def test_system_schemes(self):
        names = keybindings.scheme_names()
        self.assertIn("Default", names)
        self.assertIn("Legacy", names)
        self.assertNotIn("_vi", names)
        self.assertFalse(keybindings.is_writeable("Legacy"))
        legacy = keybindings.load("Legacy")
        self.assertEqual(legacy.active_keys("cmd_save"), ["Ctrl+S"])
        self.assertEqual(legacy.keys("cmd_bufferClose"), ["Ctrl+F4", "Ctrl+W"])  # assignKey prepends

    def test_used_by_and_collisions(self):
        b = keybindings.Bindings("binding cmd_a Ctrl+K Ctrl+J\nbinding cmd_b Ctrl+S\n")
        self.assertEqual(b.used_by(["Ctrl+K"]), [("cmd_a", "Ctrl+K, Ctrl+J")])  # a prefix
        self.assertEqual(b.used_by(["Ctrl+S", "X"]), [("cmd_b", "Ctrl+S")])  # longer
        self.assertEqual(b.used_by(["Ctrl+Q"]), [])
        b.clear_used_bys("cmd_c", ["Ctrl+K"])
        b.assign("cmd_c", ["Ctrl+K"])
        self.assertEqual(b.active_keys("cmd_c"), ["Ctrl+K"])
        self.assertEqual(b.keys("cmd_a"), [])

    def test_serialize_round_trip(self):
        b = keybindings.Bindings("version 51\n# c\nbinding cmd_a Ctrl+K Ctrl+J\nbinding cmd_a F2\n")
        text = b.serialize()
        self.assertEqual(text, "version 51\nbinding cmd_a F2\nbinding cmd_a Ctrl+K Ctrl+J")
        self.assertEqual(keybindings.Bindings(text).keys("cmd_a"), ["Ctrl+K, Ctrl+J", "F2"])

    def test_user_scheme_saved_and_current(self):
        keybindings.save_scheme("Mine", "binding cmd_save F9\n")
        self.assertTrue(keybindings.is_writeable("Mine"))
        p = PrefSet()
        p.set(keybindings.PREF, "Mine")
        self.assertEqual(keybindings.current(p).active_keys("cmd_save"), ["F9"])
        keybindings.delete_scheme("Mine")
        self.assertNotIn("Mine", keybindings.scheme_names())

    def test_descriptions(self):
        self.assertEqual(keybindings.describe("cmd_save", "Ctrl+S"), "General: Save [Ctrl+S]")
        self.assertEqual(keybindings.describe("cmd_noSuch"), "cmd_noSuch")
        self.assertIsNotNone(keybindings.valid_new_name("a/b", []))
        self.assertIsNotNone(keybindings.valid_new_name("Legacy", ["Legacy"]))
        self.assertIsNone(keybindings.valid_new_name("My keys", ["Legacy"]))


class EventLabelTestCase(unittest.TestCase):
    def label(self, key, mods=Qt.KeyboardModifier.NoModifier):
        return event_to_label(QKeyEvent(QEvent.Type.KeyPress, key, mods))

    def test_labels(self):
        C, S, A = (Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier,
                   Qt.KeyboardModifier.AltModifier)
        self.assertEqual(self.label(Qt.Key.Key_F, C | S), "Ctrl+Shift+F")
        self.assertEqual(self.label(Qt.Key.Key_PageDown, S), "Shift+Page_Down")
        self.assertEqual(self.label(Qt.Key.Key_F5), "F5")
        self.assertEqual(self.label(Qt.Key.Key_Slash, C), "Ctrl+/")
        self.assertEqual(self.label(Qt.Key.Key_Question, S), "?")
        self.assertEqual(self.label(Qt.Key.Key_Question, C | S), "Ctrl+Shift+?")
        self.assertEqual(self.label(Qt.Key.Key_Question, A | S), "Alt+?")
        self.assertEqual(self.label(Qt.Key.Key_Control, C), "")


class MenuKeysTestCase(UserDirTestCase):
    def test_menu_follows_the_scheme(self):
        window = QMainWindow()
        self.addCleanup(window.deleteLater)
        scheme = {"cmd_save": ["Ctrl+S"]}
        builder = MenuBuilder(window, {"cmd_save": Command(lambda: None)},
                              keys=lambda c: scheme.get(c, []))
        builder.build(window.menuBar(), [{"type": "menu", "id": "m", "label": "File", "children": [
            {"type": "menuitem", "id": "a", "label": "Save", "command": "cmd_save", "shortcut": "Ctrl+S"},
            {"type": "menuitem", "id": "b", "label": "Revert", "command": "cmd_revert"}]}])
        save = builder.actions["cmd_save"]
        self.assertEqual(save.text(), "Save\tCtrl+S")
        scheme["cmd_save"] = ["Ctrl+K, S", "F2"]
        scheme["cmd_revert"] = ["F3"]
        builder.apply_keybindings()
        self.assertEqual(save.text(), "Save\tF2")
        self.assertEqual(save.shortcuts(), [QKeySequence("Ctrl+K, S"), QKeySequence("F2")])
        revert = window.menuBar().actions()[0].menu().actions()[1]
        self.assertEqual(revert.text(), "Revert\tF3")
        self.assertEqual(revert.shortcuts(), [])  # not implemented: text only


class KeysPanelTestCase(UserDirTestCase):
    def setUp(self):
        super().setUp()
        self.prefs = PrefSet()
        saved = prefs._global_prefs
        prefs._global_prefs = self.prefs
        self.addCleanup(setattr, prefs, "_global_prefs", saved)
        self.dialog = PreferencesDialog(prefs=self.prefs)
        self.addCleanup(self.dialog.deleteLater)
        self.panel = self.dialog.panel(URL)
        self.script = self.panel._script
        self.e = self.panel.elements
        self.editor = self.e["keybinding"]

    def select(self, command):
        tree = self.e["keybinding-tree"]
        item = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                    if tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) == command)
        tree.setCurrentItem(item)

    def test_shows_the_scheme_and_commands(self):
        self.assertEqual(self.e["configurations"].currentText(), "Legacy")
        self.assertFalse(self.e["deleteConfiguration"].isEnabled())
        self.e["commands-filter-textbox"].setText("general save")
        self.assertEqual(self.e["deck"].currentIndex(), 1)
        self.select("cmd_save")
        self.assertEqual(self.editor.currentkey.text(), "Ctrl+S")
        self.assertTrue(self.editor.clear.isEnabled())
        self.e["commands-filter-textbox"].setText("zzzz qqq")
        self.assertEqual(self.e["deck"].currentIndex(), 0)
        self.assertEqual(self.dialog.changes(), {})

    def test_key_capture_and_used_by(self):
        self.select("cmd_save")
        self.editor.key_pressed("O")  # a bare character can't start a sequence
        self.assertFalse(self.editor.not_available.isHidden())
        self.assertEqual(self.editor.newkey.text(), "")
        self.editor.key_pressed("Ctrl+O")
        self.assertTrue(self.editor.not_available.isHidden())
        used = [self.editor.usedby.topLevelItem(i).text(0) for i in range(self.editor.usedby.topLevelItemCount())]
        self.assertEqual(used, ["General: Open File dialog... [Ctrl+O]"])
        self.assertTrue(self.editor.add.isEnabled())
        self.editor.key_pressed("Backspace")
        self.assertEqual(self.editor.newkey.text(), "")

    def test_editing_a_system_scheme_makes_a_new_one(self):
        self.select("cmd_save")
        self.editor.key_pressed("Ctrl+K")
        self.editor.key_pressed("S")
        self.assertEqual(self.editor.newkey.text(), "Ctrl+K, S")
        with mock.patch("qtedit.prefs_panels.QInputDialog.getText", return_value=("Mine", True)):
            self.editor.change.click()
        self.assertEqual(self.e["configurations"].currentText(), "Mine")
        self.assertTrue(self.e["deleteConfiguration"].isEnabled())
        self.assertEqual(self.editor.currentkey.text(), "Ctrl+K, S")
        self.dialog.accept()
        self.assertEqual(self.prefs.get(keybindings.PREF), "Mine")
        self.assertEqual(keybindings.current(self.prefs).active_keys("cmd_save"), ["Ctrl+K, S"])
        self.assertEqual(keybindings.current(self.prefs).active_keys("cmd_open"), ["Ctrl+O"])

    def test_cancelled_name_changes_nothing(self):
        self.select("cmd_save")
        self.editor.key_pressed("F9")
        with mock.patch("qtedit.prefs_panels.QInputDialog.getText", return_value=("", False)):
            self.editor.add.click()
        self.assertEqual(self.e["configurations"].currentText(), "Legacy")
        self.assertEqual(self.editor.bindings.active_keys("cmd_save"), ["Ctrl+S"])

    def test_add_clear_and_delete_in_a_user_scheme(self):
        keybindings.save_scheme("Mine", keybindings.load("Legacy").serialize())
        self.script.update_config_menu()
        self.script.switch("Mine")
        self.select("cmd_save")
        self.editor.key_pressed("F9")
        self.editor.add.click()
        self.assertFalse(self.editor.currentlist.isHidden())
        self.assertEqual(self.editor.currentlist.currentText(), "F9")
        self.editor.clearall.click()
        self.assertEqual(self.editor.currentkey.text(), "None")
        self.dialog.apply()
        self.assertEqual(keybindings.load("Mine").keys("cmd_save"), [])
        with mock.patch("qtedit.prefs_panels.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.e["deleteConfiguration"].click()
        self.assertNotIn("Mine", keybindings.scheme_names())
        self.assertNotEqual(self.e["configurations"].currentText(), "Mine")


if __name__ == "__main__":
    unittest.main()
