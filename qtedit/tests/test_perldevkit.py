"""Komodo IDE's Perl Dev Kit (perldevkit/): finding the installations,
the license and version check, the PerlApp dialog's command line and
the PDK preferences page, with fake installations (devkit_support)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from devkit_support import WINDOWS, FakeDevKit, make_tool  # noqa: E402

from qtedit import prefs_panels  # noqa: E402
from qtedit.perldevkit import info as pdk_info, perlapp, prefs_ui  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402


class InfoTestCase(FakeDevKit, unittest.TestCase):
    def test_location_from_path(self):
        root = self.install("pdk", ["perlapp", "perlfb"], pai=True)
        info = pdk_info.info()
        # perlapp and perlfb are in the same installation: listed once.
        self.assertEqual(info.installation_paths(), [root])
        self.assertEqual(info.location(), root)
        self.assertTrue(info.has_app("perlapp"))
        self.assertFalse(info.has_app("perlsvc"))
        self.assertEqual(info.get_app_path("perlsvc"), os.path.join(root, "bin", "perlsvc"))
        self.assertTrue(info.exists(root))
        self.assertEqual(info.pai_path(root), os.path.join(root, "lib", "pai"))

    def test_no_installation(self):
        info = pdk_info.info()
        self.assertIsNone(info.location())
        self.assertFalse(info.has_app("perlapp"))
        self.assertIsNone(info.get_app_path("perlapp"))

    def test_prefs_and_fallback(self):
        pro = self.install("pro", ["perlapp"], pai=True, on_path=False)
        gui = self.install("gui", ["perlfb", "vbsperl"], on_path=False)
        self.set_pref(pdk_info.LOCATION_PREF, pro)
        self.assertEqual(pdk_info.info().location(), pro)
        # guiInfo falls back to pdkLocation.
        self.assertEqual(pdk_info.gui_info().location(), pro)
        self.set_pref(pdk_info.GUI_LOCATION_PREF, gui)
        pdk_info.location_pref_changed()
        self.assertEqual(pdk_info.gui_info().location(), gui)
        self.assertTrue(pdk_info.gui_info().has_app("vbsperl"))
        # Each forgets its location when either pref changes.
        self.set_pref(pdk_info.LOCATION_PREF, "")
        pdk_info.location_pref_changed()
        self.assertEqual(pdk_info.info().location(), gui)

    def test_found_tool_remembered_missing_not(self):
        root = self.install("pdk", ["perlapp"], pai=True)
        info = pdk_info.info()
        self.assertFalse(info.has_app("perlcov"))
        make_tool(os.path.join(root, "bin", "perlcov"))
        self.assertTrue(info.has_app("perlcov"))

    def test_license_and_version(self):
        root = self.install("pdk", ["perlapp"], pai=True)
        perlapp_path = os.path.join(root, "bin", "perlapp")
        self.respond({"perlapp --version": {"stdout": "PerlApp 6.0.2 build 600\nCopyright\n"}})
        self.assertEqual(pdk_info.license_and_version(perlapp_path), (True, "6.0.2"))
        self.respond({"perlapp --version": {"stdout": "(PerlApp version: 3.0.1 build 301)\n"}})
        self.assertEqual(pdk_info.license_and_version(perlapp_path), (True, "3.0.1"))
        self.respond({"perlapp --version": {"stderr": "You don't seem to have a valid license.\n", "code": 1}})
        self.assertEqual(pdk_info.license_and_version(perlapp_path), (False, None))
        # PerlApp 4 wrote it on stdout.
        self.respond({"perlapp --version": {
            "stdout": "Your license does not cover this version of the product.\nPerlApp 4.0.0\n"}})
        self.assertEqual(pdk_info.license_and_version(perlapp_path), (False, None))
        self.assertEqual(pdk_info.license_and_version(None), (False, None))
        self.assertEqual(pdk_info.version_number("5.0.3"), 5.0)
        self.assertEqual(pdk_info.version_number("4.1.2"), 4.1)
        self.assertEqual(pdk_info.version_number(None), 0.0)

    def test_find_tools(self):
        root = self.install("pdk", ["perlapp", "perlsvc", "plc"], pai=True, on_path=False)
        tools = pdk_info.find_tools(os.path.join(root, "bin"))
        self.assertEqual(tools["app"], os.path.join(root, "bin", "perlapp"))
        self.assertEqual(tools["net"], os.path.join(root, "bin", "plc"))
        self.assertIsNone(tools["tray"])
        self.assertIsNone(pdk_info.find_tools(None)["app"])  # not on PATH

    def test_perl_interpreter(self):
        perl = make_tool(os.path.join(self.tmp, "perl", "bin", "perl"))
        self.assertIsNone(pdk_info.perl_interpreter())
        pdk_info.SEARCH_PATH.append(os.path.dirname(perl))
        self.assertEqual(pdk_info.perl_interpreter(), perl)
        self.set_pref(pdk_info.PERL_PREF, "/opt/perl/bin/perl")
        self.assertEqual(pdk_info.perl_interpreter(), "/opt/perl/bin/perl")


class PerlAppCommandTestCase(unittest.TestCase):
    def settings(self, **values):
        settings = dict(perlapp.DEFAULTS, scriptname="/work/hello.pl", targetname="/work/hello")
        settings.update(values)
        return settings

    def test_options_for(self):
        self.assertIs(perlapp.options_for("app", 5.0), perlapp._APP_4)
        self.assertIs(perlapp.options_for("app", 6.0), perlapp._APP_4)  # pdkLastVersion
        self.assertIs(perlapp.options_for("app", 3.1), perlapp._APP_31)
        # 3.0 and 4.2 had no table in Komodo.
        self.assertIs(perlapp.options_for("app", 3.0), perlapp._APP_31)
        self.assertIs(perlapp.options_for("app", 4.2), perlapp._APP_4)
        self.assertIs(perlapp.options_for("tray", 4.0), perlapp.OPTIONS["tray"][5.0])
        # PerlSvc's 3.1 table no longer changes PerlApp's.
        self.assertEqual(perlapp.options_for("app", 3.1)["gui"], "-gui")
        self.assertEqual(perlapp.options_for("svc", 3.1)["gui"], "")
        self.assertNotIn("gui", perlapp.options_for("ctrl", 5.0))

    def test_default_command(self):
        command = perlapp.Command(self.settings(), "/pdk/bin/perlapp", 5.0)
        self.assertEqual(command.args(), ["/pdk/bin/perlapp", "--script", "hello.pl", "--exe", "hello",
                                          "--freestanding", "--verbose"])
        self.assertEqual(command.directory, "/work")
        self.assertEqual(command.status(), "Status: Ready to build")

    def test_all_options(self):
        settings = self.settings(
            dependencies="freestanding_noperl56", forceOverwrite=True, hideConsole=True, clean=True,
            verbose=False, debugging="other", hostname="dbg", port="9001",
            extraModules=["XML::Parser", "Foo"], trimModules=["Bar"],
            dataFiles=[{"sourceFile": "lib/a.dll", "destinationFile": "a.dll"},
                       {"sourceFile": "data.txt", "destinationFile": "d/data.txt"},
                       {"sourceFile": "b.so", "destinationFile": "b.so"}],
            versionInfo={"companyname": "ACME", "comments": "x"},
            libs=["/l1", "/l2"], blibs=["/b"], icons=["a.ico"], extras="--nologo")
        command = perlapp.Command(settings, "perlapp", 5.0)
        self.assertEqual(command.args(), [
            "perlapp", "--script", "hello.pl", "--exe", "hello", "--debug", "dbg:9001",
            "--freestanding", "--xclude", "--force", "--gui", "--clean", "--add", "XML::Parser;Foo",
            "--trim", "Bar", "--bind", "a.dll[file=lib/a.dll,extract];d/data.txt[file=data.txt];"
            "b.so[file=b.so,extract]", "--info", "companyname=ACME;comments=x", "--lib", "/l1;/l2",
            "--blib", "/b", "--icon", "a.ico"])
        self.assertTrue(command.text().endswith(" --nologo"))

    def test_debugging_modes(self):
        local = perlapp.Command(self.settings(debugging="localPdk"), "perlapp", 5.0)
        self.assertIn("--debug", local.args())
        self.assertNotIn("--add", local.args())
        komodo = perlapp.Command(self.settings(debugging="localKomodo"), "perlapp", 5.0, ("127.0.0.1", 9100),
                                 "/k/perllib")
        args = komodo.args()
        self.assertEqual(args[args.index("--debug") + 1], "127.0.0.1:9100")
        # generateHacksCommand: overload and Komodo's perl5db.pl.
        self.assertEqual(args[-4:], ["--add", "overload", "--lib", "/k/perllib"])

    def test_target_outside_the_directory(self):
        command = perlapp.Command(self.settings(targetname="/out/hello"), "perlapp", 5.0)
        self.assertEqual(command.target_args(False), ["--exe", "/out/hello"])

    def test_version_31_options(self):
        command = perlapp.Command(self.settings(dependencies="dependent", forceOverwrite=True, libs=["/l"]),
                                  "perlapp", 3.1)
        # "-exe=" takes its value in the same word; 3.1 has no --dependent,
        # --force or --lib: they are left out.
        self.assertEqual(command.args(), ["perlapp", "--script", "hello.pl", "-exe=hello", "-verbose"])

    def test_empty_target_and_script(self):
        command = perlapp.Command(self.settings(scriptname="", targetname=""), "perlapp", 5.0)
        self.assertEqual(command.args(), ["perlapp", "--freestanding", "--verbose"])
        self.assertEqual(command.status(), "Status: Need script name")
        self.assertEqual(perlapp.Command(self.settings(scriptname="x.pl"), "p", 5.0).status(),
                         "Status: Need directory for script name")

    def test_ask_codes_and_percent(self):
        settings = self.settings(scriptname="/work/100%.pl", targetname="/work/100%", libs=["/a%b"])
        command = perlapp.Command(settings, "perlapp", 5.0)
        text = command.for_interpolation(insert_ask=True)
        self.assertIn("%(ask:Script Name:100%.pl)", text)
        self.assertIn("%(ask:Executable:100%)", text)
        self.assertIn("/a%%b", text)
        self.assertIn("100%%.pl", command.for_interpolation())
        self.assertIn("100%.pl", command.text())

    def test_target_from_script(self):
        expected = "/w/a.exe" if WINDOWS else "/w/a"
        self.assertEqual(perlapp.target_from_script("/w/a.pl", "app"), expected)
        self.assertEqual(perlapp.target_from_script("/w/a.pl", "ctrl"), "/w/a.dll" if WINDOWS else "/w/a")

    def test_settings_round_trip(self):
        prefs = PrefSet()
        settings = perlapp.settings_from_prefs(prefs)
        self.assertEqual(settings, perlapp.DEFAULTS)
        settings["extraModules"].append("Foo")
        self.assertEqual(perlapp.DEFAULTS["extraModules"], [])  # a copy
        perlapp.save_settings(prefs, settings)
        self.assertEqual(perlapp.settings_from_prefs(prefs)["extraModules"], ["Foo"])


class PrefsPageTestCase(FakeDevKit, unittest.TestCase):
    def setUp(self):
        super().setUp()
        prefs_ui.register_panel()

    def panel(self, prefs=None):
        panel = prefs_panels.Panel(prefs_ui.PANEL_URL)
        self.addCleanup(panel.deleteLater)
        panel.load(prefs or PrefSet())
        return panel, panel._script

    def test_registered_below_perl(self):
        ui = prefs_panels.load_ui()
        languages = next(e for e in ui["tree"] if e.get("id") == "languagesItem")
        perl = next(e for e in languages["children"] if e.get("id") == "perlItem")
        self.assertEqual([c["id"] for c in perl["children"]], ["PDKSettings"])
        self.assertIsInstance(self.panel()[1], prefs_ui.PDKPrefsScript)

    def test_lists(self):
        root = self.install("pdk", ["perlapp"], pai=True)
        prefs = PrefSet()
        prefs.set(pdk_info.GUI_LOCATION_PREF, "/elsewhere")
        panel, script = self.panel(prefs)
        menu = script.widget.menus[pdk_info.LOCATION_PREF]
        self.assertEqual([menu.itemText(i) for i in range(menu.count())], [prefs_ui.FIND_ON_PATH, root])
        self.assertEqual(script.value(pdk_info.LOCATION_PREF), "")
        self.assertEqual(script.value(pdk_info.GUI_LOCATION_PREF), "/elsewhere")
        self.assertTrue(script.widget.not_found.isHidden())
        self.assertEqual(panel.changes(prefs), {})
        menu.setCurrentIndex(1)
        self.assertEqual(panel.changes(prefs), {pdk_info.LOCATION_PREF: root})
        self.assertTrue(panel.ok())

    def test_not_found_message(self):
        _panel, script = self.panel()
        self.assertFalse(script.widget.not_found.isHidden())

    def test_browse(self):
        root = self.install("pdk", ["perlapp"], pai=True, on_path=False)
        _panel, script = self.panel()
        alerts = []
        script.alert = alerts.append
        script.pick_folder = lambda start: os.path.join(root, "bin")  # the bin directory: its parent
        self.assertEqual(script.locate(pdk_info.LOCATION_PREF), root)
        self.assertEqual(script.value(pdk_info.LOCATION_PREF), root)
        script.pick_folder = lambda start: self.tmp
        self.assertIsNone(script.locate(pdk_info.GUI_LOCATION_PREF))
        self.assertIn("could not find PAI", alerts[0])

    def test_ok_requires_pai(self):
        prefs = PrefSet()
        prefs.set(pdk_info.LOCATION_PREF, self.tmp)
        panel, script = self.panel(prefs)
        alerts = []
        script.alert = alerts.append
        self.assertFalse(panel.ok())
        self.assertIn("No PDK installation could be found", alerts[0])


if __name__ == "__main__":
    unittest.main()
