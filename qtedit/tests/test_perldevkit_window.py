"""Komodo IDE's Perl Dev Kit and PerlApp dialog in the main window: the
commands, Tools > Perl Dev Kit, Tools > Build Standalone Perl
Application, the toolbar button, running the tools and building with
the dialog, with fake installations (devkit_support)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from devkit_support import WINDOWS, FakeDevKit, make_tool, wait_for  # noqa: E402

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QMenu  # noqa: E402

from qtedit import keybindings, perldevkit, shell, toolbar  # noqa: E402
from qtedit.perldevkit import info as pdk_info, launcher, perlapp  # noqa: E402
from qtedit.prefs import get_global_prefs  # noqa: E402


@unittest.skipIf(WINDOWS, "the fake tools are Python scripts with a #! line")
class WindowTestCase(FakeDevKit, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from qtedit.main_window import MainWindow
        self.alerts = []
        for module in (launcher, perlapp):
            saved = module.alert
            module.alert = lambda window, prompt, text=None, *a, **k: self.alerts.append((prompt, text, k))
            self.addCleanup(setattr, module, "alert", saved)
        self.perl = make_tool(os.path.join(self.tmp, "perl", "bin", "perl"))
        self.set_pref(pdk_info.PERL_PREF, self.perl)
        self.window = MainWindow(restore=False)
        self.addCleanup(self._close)
        self.work = os.path.join(self.tmp, "work dir")
        os.makedirs(self.work)

    def _close(self):
        dialog = getattr(self.window, "_perlapp_dialog", None)
        if dialog is not None:
            dialog.close()
            dialog.deleteLater()
        self.window.close_without_asking()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def open(self, name, text="print 1;\n"):
        path = os.path.join(self.work, name)
        with open(path, "w") as f:
            f.write(text)
        self.window.open_file(path)
        return path

    def commands(self):
        return self.window._komodo_commands()

    def install_pdk(self, tools=("perlapp", "perlfb", "perlcov"), version="6.0.2"):
        root = self.install("pdk", tools, pai=True)
        self.respond({"perlapp --version": {"stdout": f"PerlApp {version} build 1\n"}})
        pdk_info.reset()  # the installations on PATH are looked for again
        return root

    def tool_calls(self, tool):
        return [c for c in self.calls() if c["tool"] == tool and c["args"] != ["--version"]]

    # -- wiring ------------------------------------------------------------------------

    def test_commands_registered(self):
        for command_id, description in perldevkit.DESCRIPTIONS.items():
            self.assertIn(command_id, self.commands())
            self.assertEqual(keybindings.descriptions().get(command_id), description)

    def test_tools_menu(self):
        tools = self.window.menuBar().findChild(QMenu, "menu_tools")
        items = [a.menu().objectName() if a.menu() else a.text().split("\t")[0] for a in tools.actions()]
        index = items.index(perldevkit.MENU_ID)
        self.assertEqual(items[index + 1], "menu_tdk")  # the Tcl Dev Kit's comes after
        self.assertEqual(items[index + 2].replace("&", ""), "Watch File...")
        self.assertEqual(items[-1].replace("&", ""), "Build Standalone Perl Application")
        pdk_menu = self.window.menuBar().findChild(QMenu, perldevkit.MENU_ID)
        labels = [a.text().split("\t")[0] for a in pdk_menu.actions()]
        if WINDOWS:
            self.assertEqual(len(labels), 8)
        else:
            # PerlSvc, PerlCtrl, PerlTray, VBScript Converter and PerlNET are
            # Windows only.
            self.assertEqual(labels, ["PerlApp", "PerlCov", "Filter Builder"])

    def test_toolbar_button(self):
        group, button = toolbar.find_button(perldevkit.TOOLBAR_BUTTON_ID)
        self.assertEqual(group.id, "toolsToolbarGroup")
        ids = [b.id for b in group.buttons]
        self.assertEqual(ids.index("tb_tdkTclMenu"), ids.index(perldevkit.TOOLBAR_BUTTON_ID) + 1)
        prefs = get_global_prefs()
        self.assertIn(perldevkit.TOOLBAR_BUTTON_ID, self.window._toolbar.buttons)
        self.assertTrue(toolbar.is_hidden(prefs, button))  # no PDK
        self.assertFalse(prefs.get(pdk_info.INSTALLED_PREF))
        root = self.install("pdk", ["perlapp"], pai=True, on_path=False)
        self.set_pref(pdk_info.LOCATION_PREF, root)
        self.assertFalse(toolbar.is_hidden(prefs, button))
        self.assertTrue(prefs.get(pdk_info.INSTALLED_PREF))
        # The user's choice wins over the default.
        self.addCleanup(prefs.set, toolbar.HIDDEN_PREF, dict(prefs.get(toolbar.HIDDEN_PREF) or {}))
        toolbar.set_hidden(prefs, perldevkit.TOOLBAR_BUTTON_ID, True)
        self.assertTrue(toolbar.is_hidden(prefs, button))

    def test_toolbar_menu(self):
        self.install_pdk()
        self.open("hello.pl")
        menu = QMenu()
        self.addCleanup(menu.deleteLater)
        perldevkit.fill_toolbar_menu(menu, self.commands())
        actions = {a.objectName(): a for a in menu.actions()}
        self.assertEqual(actions["tb_pdkPerlApp"].text(), "Run PerlApp")
        self.assertTrue(actions["tb_pdkPerlApp"].isEnabled())
        self.assertTrue(actions["tb_pdkPerlFilterBuilder"].isEnabled())
        if not WINDOWS:
            self.assertNotIn("tb_pdkPerlSvc", actions)

    # -- enabling ----------------------------------------------------------------------

    def test_enabled(self):
        commands = self.commands()
        self.assertFalse(commands[perldevkit.CMD_PERLAPP].enabled())
        self.assertFalse(commands[perldevkit.CMD_FILTERBUILDER].enabled())
        self.install_pdk()
        self.assertFalse(commands[perldevkit.CMD_PERLAPP].enabled())  # no Perl file
        self.assertTrue(commands[perldevkit.CMD_FILTERBUILDER].enabled())
        self.assertTrue(commands[perldevkit.CMD_PERLCOV].enabled())
        self.assertFalse(commands[perldevkit.CMD_VBSCONVERTER].enabled())
        self.open("hello.py", "print(1)\n")
        self.assertFalse(commands[perldevkit.CMD_PERLAPP].enabled())
        self.assertFalse(commands[perldevkit.CMD_BUILD_PERLAPP].enabled())
        self.open("hello.pl")
        self.assertTrue(commands[perldevkit.CMD_PERLAPP].enabled())
        self.assertTrue(commands[perldevkit.CMD_BUILD_PERLAPP].enabled())
        self.assertFalse(commands[perldevkit.CMD_PERLSVC].enabled())
        self.window._komodo_commands()["cmd_new"].run()  # an untitled buffer
        self.assertFalse(commands[perldevkit.CMD_PERLAPP].enabled())
        self.assertFalse(commands[perldevkit.CMD_BUILD_PERLAPP].enabled())

    # -- running -----------------------------------------------------------------------

    def test_run_perlapp(self):
        root = self.install_pdk()
        path = self.open("hello.pl")
        self.assertTrue(self.commands()[perldevkit.CMD_PERLAPP].run())
        self.assertTrue(wait_for(lambda: self.tool_calls("perlapp")))
        call = self.tool_calls("perlapp")[0]
        self.assertEqual(call["args"], ["--interactive", "--perl", self.perl, "--exe", "hello", path])
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.work))
        self.assertIsNone(call["PAI_OPT"])
        self.assertEqual(self.alerts, [])
        self.assertEqual(self.window._pdk_controller.last_argv[0], os.path.join(root, "bin", "perlapp"))

    def test_project_file(self):
        self.install_pdk()
        self.open("hello.pl")
        project = os.path.join(self.work, "hello.perlapp")
        open(project, "w").close()
        self.commands()[perldevkit.CMD_PERLAPP].run()
        self.assertTrue(wait_for(lambda: self.tool_calls("perlapp")))
        self.assertEqual(self.tool_calls("perlapp")[0]["args"][-1], project)

    def test_debugging(self):
        from qtedit.debugger import listener
        self.install_pdk()
        self.open("hello.pl")
        current = listener.listener()
        self.assertTrue(current.start(0))
        self.addCleanup(current.stop)
        saved = launcher.PERL_DBGP_DIR
        launcher.PERL_DBGP_DIR = "/opt/komodo/perllib"
        self.addCleanup(setattr, launcher, "PERL_DBGP_DIR", saved)
        self.commands()[perldevkit.CMD_PERLAPP].run()
        self.assertTrue(wait_for(lambda: self.tool_calls("perlapp")))
        self.assertEqual(self.tool_calls("perlapp")[0]["PAI_OPT"],
                         f'--debug "Komodo:127.0.0.1:{current.port()}:/opt/komodo/perllib"')

    def test_failure_shown(self):
        self.install_pdk()
        self.open("hello.pl")
        self.respond({"perlapp --version": {"stdout": "PerlApp 6.0.2\n"},
                      "perlapp": {"stderr": "boom\n", "code": 2}})
        self.commands()[perldevkit.CMD_PERLAPP].run()
        self.assertTrue(wait_for(lambda: self.alerts))
        prompt, text, _ = self.alerts[0]
        self.assertEqual(prompt, launcher.ERROR_TITLE)
        self.assertIn("Stderr:\nboom", text)

    def test_license_checks(self):
        self.install_pdk(version="5.0.3")
        self.open("hello.pl")
        self.commands()[perldevkit.CMD_PERLAPP].run()
        self.assertEqual(self.alerts[-1][0], "Komodo requires Perl Dev Kit version 6 or later.")
        self.respond({"perlapp --version": {"stderr": "You don't seem to have a valid license.\n"}})
        self.commands()[perldevkit.CMD_PERLAPP].run()
        self.assertEqual(self.alerts[-1][0], launcher.NO_LICENSE)
        self.assertEqual(self.tool_calls("perlapp"), [])
        self.set_pref(pdk_info.PERL_PREF, "")
        self.commands()[perldevkit.CMD_PERLAPP].run()
        self.assertEqual(self.alerts[-1][0], launcher.NO_PERL)

    def test_gui_tools(self):
        self.install_pdk()
        path = self.open("hello.pl")
        self.commands()[perldevkit.CMD_FILTERBUILDER].run()
        self.commands()[perldevkit.CMD_PERLCOV].run()
        self.assertTrue(wait_for(lambda: self.tool_calls("perlfb") and self.tool_calls("perlcov")))
        self.assertEqual(self.tool_calls("perlfb")[0]["args"], ["--input", path])
        self.assertEqual(self.tool_calls("perlcov")[0]["args"], ["gui", path])

    # -- the PerlApp dialog ------------------------------------------------------------

    def open_dialog(self, version="5.0.3"):
        root = self.install_pdk(tools=("perlapp", "perlfb"), version=version)
        self.set_pref(pdk_info.LOCATION_PREF, root)
        path = self.open("hello.pl")
        self.commands()[perldevkit.CMD_BUILD_PERLAPP].run()
        dialog = self.window._perlapp_dialog
        return root, path, dialog

    def test_dialog_opens(self):
        root, path, dialog = self.open_dialog()
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.scriptname.text(), path)
        self.assertEqual(dialog.targetname.text(), os.path.join(self.work, "hello"))
        self.assertEqual(dialog.status.text(), "Status: Ready to build")
        self.assertIn(f"executed in the '{self.work}' directory", dialog.command_label.text())
        text = dialog.command_view.toPlainText()
        perlapp_path = shell.quote(os.path.join(root, "bin", "perlapp"))
        self.assertTrue(text.startswith(f"{perlapp_path} --script hello.pl --exe hello"), text)
        self.assertFalse(dialog.debug_button.isEnabled())
        self.assertFalse(dialog.toolbox_button.isEnabled())
        # The same window again.
        self.commands()[perldevkit.CMD_BUILD_PERLAPP].run()
        self.assertIs(self.window._perlapp_dialog, dialog)

    def test_pdk6_notice(self):
        self.open_dialog(version="6.0.2")
        prompt, _text, options = self.alerts[-1]
        self.assertEqual(prompt, perlapp.NEW_GUI)
        self.assertEqual(options.get("do_not_ask_pref"), perlapp.XPI_UPDATE_PREF)

    def test_dialog_checks(self):
        self.install_pdk(tools=("perlfb",))
        self.open("hello.pl")
        self.commands()[perldevkit.CMD_BUILD_PERLAPP].run()
        self.assertIn("could not find an installation of Perl Dev Kit", self.alerts[-1][0])
        self.assertIsNone(getattr(self.window, "_perlapp_dialog", None))

    def test_build_and_toolbox(self):
        root, path, dialog = self.open_dialog()
        dialog.extra_modules["field"].setText("XML::Parser")
        dialog.change_module_name(dialog.extra_modules, True)
        self.assertTrue(dialog.extra_modules["add"].isEnabled())
        dialog.add_module(dialog.extra_modules)
        self.assertIn("--add XML::Parser", dialog.command_view.toPlainText())
        self.respond({"perlapp --version": {"stdout": "PerlApp 5.0.3\n"},
                      "perlapp": {"stdout": "built\n", "touch": os.path.join(self.work, "hello")}})
        self.assertTrue(dialog.build())
        self.assertTrue(wait_for(lambda: not dialog.building))
        self.assertEqual(dialog.status.text(), "Status: Build was Successful.")
        call = self.tool_calls("perlapp")[0]
        self.assertEqual(call["args"][:4], ["--script", "hello.pl", "--exe", "hello"])
        self.assertIn("XML::Parser", call["args"])
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.work))
        # Build saved the settings in the file's prefs.
        self.assertEqual(self.window._editor().prefs.get(perlapp.PREF)["extraModules"], ["XML::Parser"])
        self.assertTrue(dialog.toolbox_button.isEnabled())
        added = []
        self.window.add_command_to_toolbox = lambda command, options: added.append((command, options))
        dialog.toolbox_button.click()
        command, options = added[0]
        self.assertIn("%(ask:Script Name:hello.pl)", command)
        self.assertEqual(options["cwd"], f"%(ask:Directory:{self.work})")
        self.assertEqual(options["name"], f"{os.path.join(root, 'bin', 'perlapp')} hello.pl")
        self.assertFalse(dialog.toolbox_button.isEnabled())
        # The target exists now: overwrite?
        dialog.ask_overwrite = lambda target: "Yes"
        self.assertTrue(dialog.build())
        self.assertTrue(wait_for(lambda: not dialog.building))
        self.assertIn("--force", self.tool_calls("perlapp")[1]["args"])
        self.assertFalse(dialog.force.isChecked())
        dialog.ask_overwrite = lambda target: "Cancel"
        self.assertFalse(dialog.build())

    def test_failed_build(self):
        _root, _path, dialog = self.open_dialog()
        dialog.debugging.setCurrentIndex(dialog.debugging.findData("localKomodo"))
        dialog.change_debugging(True)
        self.assertFalse(dialog.hostname.isEnabled())
        self.respond({"perlapp --version": {"stdout": "PerlApp 5.0.3\n"}, "perlapp": {"code": 1}})
        dialog.build()
        self.assertTrue(wait_for(lambda: not dialog.building))
        self.assertIn("NOT successful", dialog.status.text())
        self.assertFalse(dialog.debug_button.isEnabled())

    def test_debug_after_build(self):
        from qtedit.debugger import listener
        self.addCleanup(listener.listener().stop)
        _root, _path, dialog = self.open_dialog()
        dialog.debugging.setCurrentIndex(dialog.debugging.findData("localKomodo"))
        dialog.change_debugging(True)
        target = make_tool(os.path.join(self.tmp, "out", "bin", "hello"))
        self.respond({"perlapp --version": {"stdout": "PerlApp 5.0.3\n"}, "perlapp": {}})
        dialog.targetname.setText(target)
        dialog.update_command_string()
        dialog.ask_overwrite = lambda path: "Yes"
        dialog.build()
        self.assertTrue(wait_for(lambda: not dialog.building))
        self.assertEqual(dialog.status.text(), "Status: Build was Successful.  Ready to debug.")
        self.assertTrue(dialog.debug_button.isEnabled())

        def ask(queries, title):
            self.assertEqual(title, "Launch Options")
            queries[0].answer = self.work
            queries[1].answer = "one two"
            return True
        dialog.ask_launch = ask
        self.assertTrue(dialog.debug())
        self.assertTrue(listener.listener().is_listening())
        self.assertTrue(wait_for(lambda: [c for c in self.calls() if c["tool"] == "hello"]))
        call = [c for c in self.calls() if c["tool"] == "hello"][0]
        self.assertEqual(call["args"], ["one", "two"])
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.work))

    def test_dialog_tabs(self):
        _root, _path, dialog = self.open_dialog()
        # Restore Defaults resets the options, not the script.
        dialog.verbose.setChecked(False)
        dialog.force.setChecked(True)
        dialog.restore_default_general()
        self.assertTrue(dialog.verbose.isChecked())
        self.assertFalse(dialog.force.isChecked())
        self.assertTrue(dialog.scriptname.text().endswith("hello.pl"))
        # Selecting a module offers its Delete.
        dialog.trim_modules["field"].setText("Foo")
        dialog.add_module(dialog.trim_modules)
        dialog.trim_modules["list"].setCurrentRow(0)
        self.assertEqual(dialog.trim_modules["field"].text(), "Foo")
        self.assertTrue(dialog.trim_modules["delete"].isEnabled())
        dialog.delete_module(dialog.trim_modules)
        self.assertEqual(dialog.trim_modules["list"].count(), 0)
        # Version info.
        dialog.version_tree.setCurrentItem(dialog.version_tree.topLevelItem(2))
        self.assertIn("company", dialog.version_prompt.text())
        dialog.version_value.setText("ACME")
        dialog.update_version_field()
        self.assertEqual(dialog.version_tree.topLevelItem(2).text(1), "ACME")
        self.assertIn("--info companyname=ACME", dialog.command_view.toPlainText())
        dialog.clear_version_field()
        self.assertEqual(dialog.version_tree.topLevelItem(2).text(1), perlapp.USE_DEFAULT)
        # Bound files, relative to the script's directory.
        data = os.path.join(self.work, "lib", "a.dll")
        dialog.edit_file_entry = lambda source, destination, title: ("lib/a.dll", "a.dll")
        dialog.add_file()
        self.assertIn("a.dll[file=lib/a.dll,extract]", dialog.command_view.toPlainText())
        self.assertFalse(dialog.edit_file_button.isEnabled())
        dialog.data_files.setCurrentItem(dialog.data_files.topLevelItem(0))
        self.assertTrue(dialog.edit_file_button.isEnabled())
        dialog.edit_file_entry = lambda source, destination, title: (source, "b.dll")
        dialog.edit_file()
        self.assertEqual(dialog.files, [{"sourceFile": "lib/a.dll", "destinationFile": "b.dll"}])
        dialog.delete_all_files()
        self.assertEqual(dialog.files, [])
        # Library paths and icons.
        dialog.pick_folder = lambda start: "/usr/lib/perl"
        dialog.add_file_option(dialog.libs, True)
        dialog.pick_file = lambda start: data
        dialog.add_file_option(dialog.icons, False)
        self.assertEqual(dialog.icons.values(), [os.path.join("lib", "a.dll")])
        text = dialog.command_view.toPlainText()
        self.assertIn("--lib /usr/lib/perl", text)
        self.assertIn("--icon lib/a.dll", text)
        self.assertFalse(dialog.libs.delete_button.isEnabled())
        dialog.libs.list.setCurrentRow(0)
        self.assertTrue(dialog.libs.delete_button.isEnabled())
        dialog.delete_file_option(dialog.libs)
        self.assertEqual(dialog.libs.values(), [])
        # Apply keeps them for the file.
        dialog.extras.setPlainText("--nologo")
        dialog.apply()
        saved = self.window._editor().prefs.get(perlapp.PREF)
        self.assertEqual(saved["icons"], [os.path.join("lib", "a.dll")])
        self.assertEqual(saved["extras"], "--nologo")


@unittest.skipIf(WINDOWS, "the fake tools are Python scripts with a #! line")
class FileAddDialogTestCase(unittest.TestCase):
    def test_browse_and_ok(self):
        from qtedit.perldevkit.perlapp_dialog import FileAddDialog
        dialog = FileAddDialog(base_dir="/work")
        self.addCleanup(dialog.deleteLater)
        dialog.pick_file = lambda start: "/work/data/x.txt"
        dialog.browse()
        self.assertEqual(dialog.values(), (os.path.join("data", "x.txt"), "x.txt"))
        dialog.pick_file = lambda start: "/other/y.txt"
        dialog.browse()
        self.assertEqual(dialog.values(), ("/other/y.txt", "y.txt"))
        dialog.destination.setText("")
        dialog.accept()
        self.assertEqual(dialog.result(), 0)  # both are needed


if __name__ == "__main__":
    unittest.main()
