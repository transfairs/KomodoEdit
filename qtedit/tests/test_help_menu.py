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


class LanguageHelpTestCase(unittest.TestCase):
    """ko.help.language / ko.help.alternate."""

    def test_command_choice(self):
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
        self.assertEqual(help_menu.language_help_command("PHP", prefs, "linux"),
                         ("%(browser) http://www.php.net/manual-lookup.php?pattern=%W", "PHP Help"))
        # searchURL with a query: as it is; a bare site: through Google.
        self.assertEqual(help_menu.language_help_command("SQL", prefs, "linux"),
                         ("%(browser) http://www.google.com/search?q=sql+%W", "SQL Help"))
        self.assertEqual(help_menu.language_help_command("Node.js", prefs, "darwin"),
                         ("open http://www.google.com/search?q=site%3Ahttp%3A%2F%2Fnodejs.org%2Fdocs%2Flatest"
                          "%2Fapi%2Findex.html+%W", "Node.js Help"))
        self.assertEqual(help_menu.language_help_command("Diff", prefs, "linux"),
                         ("%(browser) http://www.google.com/search?q=%W", "Help"))
        self.assertEqual(help_menu.language_help_command(None, prefs, "linux")[1], "Help")

    def test_window_runs_the_command(self):
        from qtedit.main_window import MainWindow
        window = MainWindow()
        try:
            editor = window.new_file("PHP")
            editor.setText("<html><?php echo strlen($x); ?></html>")
            with mock.patch.object(window._runner, "command") as command:
                editor.gotoPos(2)
                window._komodo_commands()["cmd_helpLanguage"].run()
                editor.gotoPos(18)
                window._komodo_commands()["cmd_helpLanguage"].run()
                window._komodo_commands()["cmd_helpLanguageAlternate"].run()
            names = [c.kwargs["name"] for c in command.call_args_list]
            self.assertEqual(names, ["HTML Help", "PHP Help", "Alternate Help"])
            self.assertEqual(command.call_args_list[1].args[0],
                             "%(browser) http://www.php.net/manual-lookup.php?pattern=%W")
            self.assertEqual(command.call_args_list[1].kwargs["runIn"], "no-console")
        finally:
            window.close_without_asking()
            window.deleteLater()
            _app.processEvents()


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
