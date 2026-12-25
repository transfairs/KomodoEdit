import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import environ  # noqa: E402
from qtedit.env_prefs import EnvPrefs  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.prefs_dialog import PreferencesDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])

URL = "chrome://komodo/content/pref/pref-environ.xul"


WINDOWS = sys.platform.startswith("win")


@unittest.skipIf(WINDOWS, "POSIX syntax: $FOO, shell functions")
class MergeTestCase(unittest.TestCase):
    """KoEnvironUtils.MergeEnvironmentStrings (test_koEnviron.py)."""

    def test_override_and_interpolate(self):
        base = {"MOZ_BITS": "32", "FOO": "bar"}
        self.assertEqual(environ.merge(base, ["MOZ_BITS=52"])["MOZ_BITS"], "52")
        self.assertEqual(environ.merge(base, ["MOZ_BITS=was $MOZ_BITS"])["MOZ_BITS"], "was 32")
        self.assertEqual(environ.merge(base, ["MOZ_BITS=was $(MOZ_BITS)"])["MOZ_BITS"], "was 32")
        self.assertEqual(environ.merge(base, ["X=$(NOPE)"])["X"], "$(NOPE)")  # bug 45297

    def test_empty_value_removes(self):
        self.assertNotIn("FOO", environ.merge({"FOO": "bar"}, ["FOO="]))

    def test_shell_functions_skipped(self):
        self.assertEqual(environ.merge({}, ["mc=() {", "  ls", "}", "A=1"]), {"A": "1"})


class WindowsMergeTestCase(unittest.TestCase):
    """The Windows forms (%FOO%, names in any case), on every platform."""

    def setUp(self):
        patcher = mock.patch.multiple(environ, _WINDOWS=True,
                                      _ENV_STR_RE=environ.re.compile(r"^(?P<name>[^&=\r\n\t]+)=(?P<value>.*)$"),
                                      _SKIP_RES=[],
                                      _REF_RE=environ.re.compile(r"(?P<ref>%(?P<name>[^&=\r\n\t%]+)%)"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_override_and_interpolate(self):
        base = {"MOZ_BITS": "32"}
        self.assertEqual(environ.merge(base, ["moz_bits=was %Moz_Bits%"])["MOZ_BITS"], "was 32")
        self.assertEqual(environ.merge(base, ["X=$MOZ_BITS %NOPE%"])["X"], "$MOZ_BITS %NOPE%")
        self.assertNotIn("MOZ_BITS", environ.merge(base, ["Moz_Bits="]))


@unittest.skipIf(WINDOWS, "POSIX paths and $FOO references")
class UserEnvironmentTestCase(unittest.TestCase):
    STARTUP = {"PATH": "/usr/bin:/bin", "HOME": "/home/x"}

    def test_implicit_path_addition_without_overrides(self):
        env = environ.user_environment(PrefSet(), self.STARTUP)
        self.assertEqual(env["PATH"], "/usr/bin:/bin:/usr/local/bin")

    def test_overrides(self):
        prefs = PrefSet()
        prefs.set("userEnvironmentStartupOverride", "PATH=$HOME/bin:$PATH\nEDITOR=vi\nHOME=\n")
        env = environ.user_environment(prefs, self.STARTUP)
        # Like Komodo, any override with a PATH counts as a PATH override.
        self.assertEqual(env["PATH"], "/home/x/bin:/usr/bin:/bin")
        self.assertEqual(env["EDITOR"], "vi")
        self.assertNotIn("HOME", env)

    def test_protected_vars_are_left_out(self):
        startup = environ._startup_environment({"_": "/usr/bin/env", "MOZ_X": "1", "KOMODO_Y": "2", "A": "b"})
        self.assertEqual(startup, {"A": "b"})


class EnvironPanelTestCase(unittest.TestCase):
    def setUp(self):
        self.prefs = PrefSet()
        self.prefs.set("userEnvironmentStartupOverride", "ZED=1\nALPHA=2")
        self.dialog = PreferencesDialog(prefs=self.prefs)
        self.panel = self.dialog.panel(URL)
        self.system = self.panel.elements["env-sys"]
        self.user = self.panel.elements["user-env-prefs"]
        self.answers = []
        EnvPrefs.edit_window = lambda _self, name, value, parent: self.answers.pop(0)

    def tearDown(self):
        EnvPrefs.edit_window = None
        self.dialog.deleteLater()
        _app.processEvents()

    def test_lists(self):
        names = [name for name, _value in self.system.tree.variables()]
        self.assertEqual(names, sorted(environ.STARTUP_ENVIRONMENT))
        self.assertFalse(self.system.new_button.isVisibleTo(self.system))
        self.assertEqual(self.user.tree.variables(), [("ALPHA", "2"), ("ZED", "1")])
        self.assertTrue(self.user.isEnabled())
        self.assertFalse(self.user.edit_button.isEnabled())
        self.assertEqual(self.dialog.changes(), {})  # sorting alone changes nothing

    def test_new_edit_delete(self):
        self.answers = [("NEW", "x"), ("ZED", "9")]
        self.user.new_button.click()
        self.user.tree.setCurrentItem(self.user.tree.topLevelItem(1))  # ZED
        self.assertTrue(self.user.edit_button.isEnabled())
        self.user.edit_button.click()
        self.user.tree.setCurrentItem(self.user.tree.topLevelItem(0))  # ALPHA
        self.user.delete_button.click()
        self.assertEqual(self.dialog.changes(), {"userEnvironmentStartupOverride": "NEW=x\nZED=9\n"})
        self.dialog.accept()
        self.assertEqual(self.prefs.get("userEnvironmentStartupOverride"), "NEW=x\nZED=9\n")

    def test_double_click_on_startup_variable_copies_it(self):
        self.system.set_value("SHELL=/bin/sh\nZED=0")
        self.system.tree.setCurrentItem(self.system.tree.topLevelItem(0))
        self.system.edit_var()  # new: inserted as it is
        self.answers = [("ZED", "5")]
        self.system.tree.setCurrentItem(self.system.tree.topLevelItem(1))
        self.system.edit_var()  # existing: the user list's edit dialog
        self.assertEqual(self.user.tree.variables(), [("ALPHA", "2"), ("SHELL", "/bin/sh"), ("ZED", "5")])

    def test_header_click_sorts(self):
        self.user.tree.header().sectionClicked.emit(0)  # already by name: reversed
        self.assertEqual([n for n, _v in self.user.tree.variables()], ["ZED", "ALPHA"])
        self.user.tree.header().sectionClicked.emit(1)
        self.assertEqual([v for _n, v in self.user.tree.variables()], ["1", "2"])


if __name__ == "__main__":
    unittest.main()
