"""Komodo IDE's Tcl Dev Kit (tcldevkit/): finding the installation, the
project files the tools get and the TDK preferences page, with fake
installations (devkit_support)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from devkit_support import FakeDevKit  # noqa: E402

from qtedit import prefs_panels  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.tcldevkit import info as tdk_info, launcher, prefs_ui  # noqa: E402


class InfoTestCase(FakeDevKit, unittest.TestCase):
    def test_location(self):
        self.assertIsNone(tdk_info.info().location())
        root = self.install("tdk", ["tclapp", "tclchecker", "tclpe"])
        tdk_info.reset()
        info = tdk_info.info()
        self.assertEqual(info.installation_paths(), [root])
        self.assertEqual(info.location(), root)
        self.assertTrue(info.has_app("tclpe"))
        self.assertFalse(info.has_app("tclxref"))
        self.assertTrue(info.exists(root))
        self.assertFalse(info.exists(self.tmp))

    def test_pref(self):
        root = self.install("tdk", ["tclapp"], on_path=False)
        other = self.install("other", ["tclchecker"])
        self.set_pref(tdk_info.LOCATION_PREF, root)
        self.assertEqual(tdk_info.info().location(), root)
        self.set_pref(tdk_info.LOCATION_PREF, "")
        tdk_info.location_pref_changed()
        self.assertEqual(tdk_info.info().location(), other)


class ProjectFilesTestCase(FakeDevKit, unittest.TestCase):
    def test_gui_options(self):
        script = os.path.join(self.tmp, "app.tcl")
        self.assertIsNone(launcher.gui_options(script, "tclapp"))
        self.assertIsNone(launcher.gui_options(None, "tclapp"))
        tpj = os.path.join(self.tmp, "app.tpj")
        open(tpj, "w").close()
        self.assertEqual(launcher.gui_options(script, "tclapp"), [("-gui", tpj)])
        own = os.path.join(self.tmp, "app.tclapp")
        open(own, "w").close()
        self.assertEqual(launcher.gui_options(script, "tclapp"), [("-gui", own)])
        self.assertEqual(launcher.gui_options(script, "tclcompiler"), [("-gui", tpj)])

    def test_package_editor_options(self):
        script = os.path.join(self.tmp, "pkg.tcl")
        other = os.path.join(self.tmp, "pkg.txt")
        self.assertEqual(launcher.package_editor_options(script), [("-gui", script)])
        self.assertIsNone(launcher.package_editor_options(other))
        teapot = os.path.join(self.tmp, "teapot.txt")
        open(teapot, "w").close()
        self.assertEqual(launcher.package_editor_options(other), [("-gui", teapot)])
        tap = os.path.join(self.tmp, "pkg.tap")
        open(tap, "w").close()
        self.assertEqual(launcher.package_editor_options(script), [("-gui", tap)])
        tclpe = os.path.join(self.tmp, "pkg.tclpe")
        open(tclpe, "w").close()
        self.assertEqual(launcher.package_editor_options(script), [("-gui", tclpe)])


class PrefsPageTestCase(FakeDevKit, unittest.TestCase):
    def setUp(self):
        super().setUp()
        prefs_ui.register_panel()

    def panel(self, prefs=None):
        panel = prefs_panels.Panel(prefs_ui.PANEL_URL)
        self.addCleanup(panel.deleteLater)
        panel.load(prefs or PrefSet())
        return panel, panel._script

    def test_registered_below_languages(self):
        ui = prefs_panels.load_ui()
        languages = next(e for e in ui["tree"] if e.get("id") == "languagesItem")
        ids = [c["id"] for c in languages["children"]]
        # No Tcl page in qtedit: after Ruby, where it would be.
        self.assertEqual(ids[ids.index("rubyItem") + 1], "TDKSettings")
        self.assertIsInstance(self.panel()[1], prefs_ui.TDKPrefsScript)

    def test_list_and_changes(self):
        root = self.install("tdk", ["tclapp"])
        prefs = PrefSet()
        panel, script = self.panel(prefs)
        menu = script.widget.menu
        self.assertEqual([menu.itemText(i) for i in range(menu.count())], [prefs_ui.FIND_ON_PATH, root])
        self.assertTrue(script.widget.not_found.isHidden())
        menu.setCurrentIndex(1)
        self.assertEqual(panel.changes(prefs), {tdk_info.LOCATION_PREF: root})
        self.assertTrue(panel.ok())

    def test_browse_and_ok(self):
        root = self.install("tdk", ["tclapp"], on_path=False)
        panel, script = self.panel()
        self.assertFalse(script.widget.not_found.isHidden())
        alerts = []
        script.alert = alerts.append
        script.pick_folder = lambda start: root
        self.assertEqual(script.locate(), root)
        self.assertEqual(script.value(), root)
        script.pick_folder = lambda start: os.path.join(root, "bin")
        self.assertIsNone(script.locate())
        self.assertIn("could not find tclapp", alerts[-1])
        script.widget.menu.addItem(self.tmp, self.tmp)
        script.widget.menu.setCurrentIndex(script.widget.menu.count() - 1)
        self.assertFalse(panel.ok())
        self.assertIn("No TDK installation could be found", alerts[-1])


if __name__ == "__main__":
    unittest.main()
