import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import help_menu, keybindings  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402

_app = QApplication.instance() or QApplication([])


class HelpUrlTestCase(unittest.TestCase):
    def test_urls(self):
        self.assertEqual(help_menu.URLS["cmd_helpPythonMailingLists"], "http://code.activestate.com/lists/#Python")
        self.assertEqual(help_menu.URLS["cmd_helpViewBugs"], "https://github.com/Komodo/KomodoEdit/issues")
        self.assertEqual(help_menu.help_url(PrefSet()), "http://docs.activestate.com/komodo")

    def test_browser_pref_is_used(self):
        prefs = PrefSet()
        prefs.set("browser", "firefox --new-window")
        with mock.patch("qtedit.help_menu.QProcess.startDetached", return_value=(True, 1)) as start:
            self.assertTrue(help_menu.open_url("http://x/", prefs))
        start.assert_called_once_with("firefox", ["--new-window", "http://x/"])
        with mock.patch("qtedit.help_menu.QDesktopServices.openUrl", return_value=True) as desktop:
            self.assertTrue(help_menu.open_url("http://x/", PrefSet()))
        desktop.assert_called_once()


class KeybindingTableTestCase(unittest.TestCase):
    def test_table_groups_by_category(self):
        b = keybindings.Bindings("binding cmd_save Ctrl+S\nbinding cmd_save F2\nbinding cmd_open Ctrl+O\n")
        text = help_menu.keybinding_table("Legacy", b)
        self.assertIn("<title>Komodo Keybindings [Legacy]</title>", text)
        self.assertEqual(text.count("<h2>General</h2>"), 1)
        self.assertIn("<p>Save</p>", text)
        self.assertIn("<p>F2</p></td></tr><tr><td><p>Ctrl+S</p>", text)
        self.assertNotIn("Undo", text)

    def test_show_writes_and_opens(self):
        with mock.patch("qtedit.help_menu.open_url") as opened:
            path = help_menu.show_keybindings(PrefSet())
        self.addCleanup(os.remove, path)
        self.assertTrue(opened.call_args[0][0].startswith("file://"))
        with open(path, encoding="utf-8") as f:
            self.assertIn("[Legacy]", f.read())


if __name__ == "__main__":
    unittest.main()
