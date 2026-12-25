import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from PySide6.QtWidgets import QApplication, QMessageBox

from qtedit import menus, troubleshooting

app = QApplication.instance() or QApplication([])


class FlagsTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.config = os.path.join(self.root, "config")
        self.data = os.path.join(self.root, "data")
        self.cache = os.path.join(self.root, "cache")
        for d in (self.config, self.data, self.cache):
            os.makedirs(d)
        for name, value in (("config_dir", self.config), ("data_dir", self.data), ("cache_dir", self.cache)):
            patcher = mock.patch.object(troubleshooting, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch("qtedit.prefs._prefs_file_path",
                             return_value=os.path.join(self.config, "prefs.json"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, *parts, text="x"):
        path = os.path.join(*parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def start_with(self, flag):
        troubleshooting.write_flag(flag)
        return troubleshooting.check_startup_flags()

    def test_no_flag(self):
        self.assertIsNone(troubleshooting.check_startup_flags())

    def test_clean_doc_state(self):
        self.write(self.config, "docstate.json")
        self.write(self.config, "prefs.json", text="{}")
        self.assertEqual(self.start_with("cleanDocState"), "cleanDocState")
        self.assertEqual(sorted(os.listdir(self.config)), ["prefs.json"])
        self.assertIsNone(troubleshooting.check_startup_flags())  # the flag is used up

    def test_clean_view_state_keeps_other_prefs(self):
        self.write(self.config, "sessions.json")
        self.write(self.config, "prefs.json",
                   text=json.dumps({"mruFileList": ["/a"], "mruProjectList": ["/p"], "tabWidth": 3}))
        self.start_with("cleanViewState")
        self.assertFalse(os.path.exists(os.path.join(self.config, "sessions.json")))
        with open(os.path.join(self.config, "prefs.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"tabWidth": 3})

    def test_temp_profile_comes_back_on_the_next_start(self):
        self.write(self.config, "prefs.json", text='{"tabWidth": 3}')
        self.write(self.data, "history.sqlite")
        self.start_with("tempProfile")
        self.assertFalse(os.path.exists(self.config))
        self.write(self.config, "prefs.json", text="{}")  # the temporary profile's
        troubleshooting.check_startup_flags()
        with open(os.path.join(self.config, "prefs.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"tabWidth": 3})
        self.assertTrue(os.path.exists(os.path.join(self.data, "history.sqlite")))

    def test_temp_no_toolbox(self):
        self.write(self.config, "toolbox", "a.komodotool")
        self.start_with("tempNoToolbox")
        self.assertFalse(os.path.exists(os.path.join(self.config, "toolbox")))
        self.write(self.config, "toolbox", "default.komodotool")
        troubleshooting.check_startup_flags()
        self.assertEqual(os.listdir(os.path.join(self.config, "toolbox")), ["a.komodotool"])

    def test_temp_no_addons(self):
        self.write(os.path.join(self.config, "addons", "mine@t"), "addon.json")
        self.start_with("tempNoAddons")
        self.assertFalse(os.path.exists(os.path.join(self.config, "addons")))
        troubleshooting.check_startup_flags()
        self.assertEqual(os.listdir(os.path.join(self.config, "addons")), ["mine@t"])

    def test_clean_profile_backs_up(self):
        os.makedirs(self.config + "-backup")
        self.write(self.config, "prefs.json")
        troubleshooting.write_flag("cleanProfile")
        troubleshooting.check_startup_flags()
        self.assertFalse(os.path.exists(self.config))
        self.assertTrue(os.path.exists(os.path.join(self.config + "-backup-1", "prefs.json")))
        self.assertTrue(os.path.isdir(self.data + "-backup"))

    def test_clean_codeintel_and_caches(self):
        self.write(self.data, "codeintel", "db", "x")
        self.write(self.data, "history.sqlite")
        self.start_with("cleanCodeintel")
        self.assertEqual(os.listdir(self.data), ["history.sqlite"])
        self.write(self.cache, "a")
        self.start_with("cleanCaches")
        self.assertFalse(os.path.exists(self.cache))

    def test_restart_confirms_and_restarts(self):
        window = mock.Mock()
        window.close.return_value = True
        started = []
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            self.assertFalse(troubleshooting.restart_with_flag(window, "cleanDocState", started.append))
        self.assertFalse(os.path.exists(os.path.join(self.config, "flags")))
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Ok), \
                mock.patch("PySide6.QtWidgets.QApplication.quit"):
            self.assertTrue(troubleshooting.restart_with_flag(
                window, "cleanDocState", lambda program, args: started.append(program)))
        self.assertEqual(len(started), 1)
        with open(os.path.join(self.config, "flags"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "cleanDocState")

    def test_cancelled_quit_drops_the_flag(self):
        window = mock.Mock()
        window.close.return_value = False
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Ok):
            self.assertFalse(troubleshooting.restart_with_flag(window, "cleanCaches", lambda *a: None))
        self.assertFalse(os.path.exists(os.path.join(self.config, "flags")))


class WaitForPreviousTestCase(unittest.TestCase):

    def test_waits_without_ending_it(self):
        """The old qtedit finishes on its own (os.kill(pid, 0) would end
        it on Windows)."""
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1)"])
        try:
            with mock.patch.dict(os.environ, {troubleshooting.WAIT_PID_ENV: str(proc.pid)}):
                troubleshooting.wait_for_previous(timeout=3)
                self.assertNotIn(troubleshooting.WAIT_PID_ENV, os.environ)
            self.assertEqual(proc.wait(10), 0)
        finally:
            proc.kill()


class MenuTestCase(unittest.TestCase):
    def test_troubleshooting_items_get_command_ids(self):
        found = []

        def walk(nodes):
            for n in nodes:
                if n.get("type") == "menuitem" and "restartWithFlag" in (n.get("oncommand") or ""):
                    found.append((n["label"], menus.command_id_of(n)))
                walk(n.get("children", []))
        for m in menus.load_menus():
            walk(m.get("children", []))
        self.assertEqual(found, [(label, f"restartWithFlag:{flag}")
                                 for label, flag in troubleshooting.MENU_FLAGS.items()])


if __name__ == "__main__":
    unittest.main()
