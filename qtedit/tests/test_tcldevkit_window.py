"""Komodo IDE's Tcl Dev Kit in the main window: the commands, Tools >
Tcl Dev Kit, the toolbar button and running the tools, with fake
installations (devkit_support)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from devkit_support import WINDOWS, FakeDevKit, wait_for  # noqa: E402

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QMenu  # noqa: E402

from qtedit import help_menu, keybindings, tcldevkit, toolbar  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402
from qtedit.tcldevkit import info as tdk_info, launcher  # noqa: E402


@unittest.skipIf(WINDOWS, "the fake tools are Python scripts with a #! line")
class WindowTestCase(FakeDevKit, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from qtedit.main_window import MainWindow
        self.alerts = []
        saved = launcher.alert
        launcher.alert = lambda window, prompt, text=None: self.alerts.append(prompt)
        self.addCleanup(setattr, launcher, "alert", saved)
        self.urls = []
        saved_open = help_menu.open_url
        help_menu.open_url = lambda url, prefs=None: self.urls.append(url)
        self.addCleanup(setattr, help_menu, "open_url", saved_open)
        self.window = MainWindow(restore=False)
        self.addCleanup(self._close)
        self.work = os.path.join(self.tmp, "work dir")
        os.makedirs(self.work)

    def _close(self):
        self.window.close_without_asking()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def open(self, name, text="puts hi\n"):
        path = os.path.join(self.work, name)
        with open(path, "w") as f:
            f.write(text)
        self.window.open_file(path)
        return path

    def commands(self):
        return self.window._komodo_commands()

    def install_tdk(self, tools=("tclapp", "tclcompiler", "tclpe", "tclxref", "tclvfse", "tclinspector")):
        root = self.install("tdk", tools)
        tdk_info.reset()
        return root

    def tool_calls(self, tool):
        return [c for c in self.calls() if c["tool"] == tool]

    def test_commands_registered(self):
        for command_id, description in tcldevkit.DESCRIPTIONS.items():
            self.assertIn(command_id, self.commands())
            self.assertEqual(keybindings.descriptions().get(command_id), description)

    def test_tools_menu(self):
        menu = self.window.menuBar().findChild(QMenu, tcldevkit.MENU_ID)
        labels = [a.text().split("\t")[0] for a in menu.actions()]
        expected = ["TclApp", "TclCompiler", "TclSvc", "TclXref", "TclVFSE", "TclInspector", "Tcl Package Editor",
                    "TDK Community", "TDK Email Lists", "TDK Bug Database"]
        if not WINDOWS:
            expected.remove("TclSvc")
        self.assertEqual(labels, expected)

    def test_toolbar(self):
        group, button = toolbar.find_button(tcldevkit.TOOLBAR_BUTTON_ID)
        self.assertEqual(group.id, "toolsToolbarGroup")
        prefs = get_global_prefs()
        self.assertTrue(toolbar.is_hidden(prefs, button))
        root = self.install("tdk", ["tclapp"], on_path=False)
        self.set_pref(tdk_info.LOCATION_PREF, root)
        self.assertFalse(toolbar.is_hidden(prefs, button))
        self.assertTrue(prefs.get(tdk_info.INSTALLED_PREF))
        menu = QMenu()
        self.addCleanup(menu.deleteLater)
        tcldevkit.fill_toolbar_menu(menu, self.commands())
        actions = {a.objectName(): a for a in menu.actions()}
        self.assertEqual(actions["tb_tdkTclXref"].text(), "Run TclXref")
        self.assertTrue(actions["tb_tdkTclApp"].isEnabled())
        self.assertFalse(actions["tb_tdkTclPE"].isEnabled())
        self.assertTrue(actions["tb_tdkBugs"].isEnabled())

    def test_enabled(self):
        commands = self.commands()
        self.assertFalse(commands[tcldevkit.CMD_TCLAPP].enabled())
        self.assertTrue(commands[tcldevkit.CMD_COMMUNITY].enabled())
        self.install_tdk()
        # Installed is enough: no Tcl file needed.
        self.assertTrue(commands[tcldevkit.CMD_TCLAPP].enabled())
        self.assertTrue(commands[tcldevkit.CMD_TCLINSPECTOR].enabled())
        self.assertFalse(commands[tcldevkit.CMD_TCLSVC].enabled())

    def test_tclapp_with_project(self):
        root = self.install_tdk()
        self.assertTrue(self.commands()[tcldevkit.CMD_TCLAPP].run())
        self.assertTrue(wait_for(lambda: self.tool_calls("tclapp")))
        self.assertEqual(self.tool_calls("tclapp")[0]["args"], [])
        self.assertEqual(self.window._tdk_controller.last_argv, [os.path.join(root, "bin", "tclapp")])
        path = self.open("my app.tcl")
        project = os.path.join(self.work, "my app.tpj")
        open(project, "w").close()
        self.commands()[tcldevkit.CMD_TCLAPP].run()
        self.assertTrue(wait_for(lambda: len(self.tool_calls("tclapp")) == 2))
        self.assertEqual(self.tool_calls("tclapp")[1]["args"], ["-gui", project])
        self.commands()[tcldevkit.CMD_TCLPE].run()
        self.assertTrue(wait_for(lambda: self.tool_calls("tclpe")))
        self.assertEqual(self.tool_calls("tclpe")[0]["args"], ["-gui", path])
        self.commands()[tcldevkit.CMD_TCLXREF].run()
        self.assertTrue(wait_for(lambda: self.tool_calls("tclxref")))
        self.assertEqual(self.tool_calls("tclxref")[0]["args"], [])
        self.assertEqual(self.alerts, [])

    def test_not_tcl(self):
        self.install_tdk()
        self.open("notes.txt", "x\n")
        open(os.path.join(self.work, "notes.tpj"), "w").close()
        self.commands()[tcldevkit.CMD_TCLCOMPILER].run()
        self.assertTrue(wait_for(lambda: self.tool_calls("tclcompiler")))
        self.assertEqual(self.tool_calls("tclcompiler")[0]["args"], [])

    def test_resources(self):
        for command_id in (tcldevkit.CMD_COMMUNITY, tcldevkit.CMD_MAILINGLIST, tcldevkit.CMD_BUGS):
            self.commands()[command_id].run()
        self.assertEqual(self.urls, [tcldevkit.RESOURCES[tcldevkit.CMD_COMMUNITY],
                                     tcldevkit.RESOURCES[tcldevkit.CMD_MAILINGLIST],
                                     tcldevkit.RESOURCES[tcldevkit.CMD_BUGS]])

    def test_start_failure(self):
        root = self.install("tdk", ["tclapp"], on_path=False)
        self.set_pref(tdk_info.LOCATION_PREF, root)
        os.chmod(os.path.join(root, "bin", "tclapp"), 0o644)
        self.assertFalse(self.window._tdk_controller.run_app_ex(tdk_info.info(), "tclapp"))
        self.assertIn("Unknown error running", self.alerts[0])


if __name__ == "__main__":
    unittest.main()
