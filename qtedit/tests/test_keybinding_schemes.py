"""tools/build_keybinding_schemes.py: Komodo's .p.kkf schemes preprocessed
for each platform, and the Mac key names (Command is "Meta" in a .kkf,
"Ctrl" in Qt)."""
import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent, QKeySequence  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit import keybindings, menus  # noqa: E402
from qtedit.key_prefs import event_to_label  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import build_keybinding_schemes as build  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def _bindings(text):
    return {tuple(line.split()[1:]) for line in text.splitlines() if line.startswith("binding ")}


@unittest.skipUnless(os.path.isdir(build.SOURCE_DIR), "needs Komodo's src/schemes")
class BuildTestCase(unittest.TestCase):
    def test_shipped_schemes_are_up_to_date(self):
        """The Linux output is the schemes an installed Komodo has (Vi
        with Default and _vi included), and nothing shipped is stale."""
        for platform, shipped in keybindings.SYSTEM_SCHEME_DIRS.items():
            with tempfile.TemporaryDirectory() as tmp:
                built = build.build_platform(platform, tmp)
            self.assertEqual(sorted(built), sorted(os.listdir(shipped)), platform)
            for name, text in built.items():
                self.assertEqual(text, _read(os.path.join(shipped, name)), (platform, name))

    def test_platform_differences(self):
        dirs = keybindings.SYSTEM_SCHEME_DIRS
        sublime = {p: _bindings(_read(os.path.join(d, "Sublime.kkf"))) for p, d in dirs.items()}
        self.assertIn(("cmd_convertLowerCase", "Ctrl+Alt+U"), sublime["linux"])
        self.assertIn(("cmd_convertLowerCase", "Ctrl+Shift+U"), sublime["win"])
        self.assertNotIn(("cmd_convertLowerCase", "Ctrl+Alt+U"), sublime["win"])
        mac_default = _bindings(_read(os.path.join(dirs["darwin"], "Default.kkf")))
        self.assertIn(("cmd_save", "Meta+S"), mac_default)
        # Komodo's Mac build installs the PC scheme as Windows.kkf.
        self.assertEqual(_read(os.path.join(dirs["darwin"], "Windows.kkf")),
                         _read(os.path.join(dirs["win"], "Default.kkf")).replace("\r\n", "\n"))

    def test_preprocess(self):
        text = ('a\n# #if PLATFORM == "darwin"\nmac\n# #else\nother\n# #endif\n'
                '# #include "X.kkf"\nz\n')
        self.assertEqual(build.preprocess(text, "linux", {"X.kkf": "x\n"}),
                         "a\n\n\n\nother\n\nx\n\nz\n")
        self.assertEqual(build.preprocess(text, "darwin", {"X.kkf": "x\n"}),
                         "a\n\nmac\n\n\n\nx\n\nz\n")
        with self.assertRaises(ValueError):
            build.preprocess('# #if PLATFORM == "win"\n', "win", {})


class SchemeDirTestCase(unittest.TestCase):
    def test_every_platform_has_its_schemes(self):
        for platform, directory in keybindings.SYSTEM_SCHEME_DIRS.items():
            self.assertTrue(os.path.isfile(os.path.join(directory, "Default.kkf")), platform)


class MacKeysTestCase(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(menus, "MAC_KEYS", True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_kkf_to_sequence(self):
        Q = Qt.KeyboardModifier
        self.assertEqual(menus.kkf_to_sequence("Meta+S"), QKeySequence(Q.ControlModifier | Qt.Key.Key_S))
        self.assertEqual(menus.kkf_to_sequence("Ctrl+Meta+Shift+F"),
                         QKeySequence(Q.MetaModifier | Q.ControlModifier | Q.ShiftModifier | Qt.Key.Key_F))
        # A "Ctrl+..." key name stays the key.
        self.assertEqual(menus.kkf_to_sequence("Meta+K Ctrl+Page_Down"),
                         QKeySequence("Ctrl+K, Meta+PgDown"))

    def test_event_label(self):
        Q = Qt.KeyboardModifier

        def label(key, mods):
            return event_to_label(QKeyEvent(QEvent.Type.KeyPress, key, mods))
        self.assertEqual(label(Qt.Key.Key_S, Q.ControlModifier), "Meta+S")
        self.assertEqual(label(Qt.Key.Key_A, Q.MetaModifier), "Ctrl+A")
        self.assertEqual(label(Qt.Key.Key_Z, Q.ControlModifier | Q.MetaModifier | Q.ShiftModifier), "Meta+Ctrl+Shift+Z")


if __name__ == "__main__":
    unittest.main()
