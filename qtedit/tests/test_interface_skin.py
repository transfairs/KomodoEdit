"""skin/interface.py: interface and widget color schemes, the interface
font (pref-ui), and the skin compiled for them."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtGui import QFontDatabase  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtedit.editor import effective_font  # noqa: E402
from qtedit.prefs import PrefSet  # noqa: E402
from qtedit.skin import css, interface  # noqa: E402

_app = QApplication.instance() or QApplication([])

NODE = shutil.which("node") or shutil.which("nodejs")


class SkinTestCase(unittest.TestCase):
    def setUp(self):
        self.cache = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.cache, True)
        patcher = mock.patch.object(interface, "cache_dir", lambda: self.cache)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(css.set_skin_dir, css.skin_dir())

    def test_default_colors_are_the_snapshot(self):
        self.assertEqual(interface._colors_only(interface.colors_less(PrefSet())),
                         interface._colors_only(interface._snapshot_colors()))

    def test_default_uses_the_snapshot(self):
        with mock.patch.object(interface, "compile_skin") as compile_skin:
            self.assertEqual(interface.activate(PrefSet()), css.SNAPSHOT_DIR)
        compile_skin.assert_not_called()
        self.assertEqual(css.skin_dir(), css.SNAPSHOT_DIR)

    def test_missing_scheme_is_default(self):
        prefs = PrefSet()
        prefs.set("interface-scheme", "No Such Scheme")
        self.assertEqual(interface.colors_less(prefs), interface.colors_less(PrefSet()))

    def test_widget_scheme_sets_the_widget_colors(self):
        prefs = PrefSet()
        prefs.set("widget-scheme", "Monokai")
        lines = interface.colors_less(prefs).splitlines()
        self.assertIn("@background: #2c2c33;", lines)  # the interface scheme's
        self.assertIn("@widget: #272822;", lines)

    def test_font_prefs_when_not_deferring(self):
        prefs = PrefSet()
        prefs.set("interface-font-defer", False)
        prefs.set("interface-font", "Some Font")
        prefs.set("interface-font-size", "1.1rem")
        lines = interface.colors_less(prefs).splitlines()
        self.assertEqual(lines[:2], ["@font: Some Font;", "@size: 1.1rem;"])

    def test_without_node_the_snapshot_stays(self):
        prefs = PrefSet()
        prefs.set("interface-scheme", "Monokai")
        with mock.patch.object(interface, "node_executable", return_value=None), \
                self.assertLogs("qtedit.skin.interface", "WARNING"):
            self.assertEqual(interface.activate(prefs), css.SNAPSHOT_DIR)

    def test_a_failing_compile_keeps_the_snapshot(self):
        prefs = PrefSet()
        prefs.set("interface-scheme", "Monokai")
        with mock.patch.object(interface, "node_executable", return_value="/bin/false"), \
                self.assertLogs("qtedit.skin.interface", "WARNING"):
            self.assertEqual(interface.activate(prefs), css.SNAPSHOT_DIR)
        self.assertEqual(os.listdir(self.cache), [])  # no half-built skin left

    @unittest.skipUnless(NODE, "needs Node.js")
    def test_compiled_skin(self):
        prefs = PrefSet()
        prefs.set("interface-scheme", "Monokai")
        prefs.set("widget-scheme", "Monokai")
        directory = interface.activate(prefs)
        self.assertTrue(directory.startswith(self.cache))
        self.assertEqual(css.load_colors()["background"], "#272822")
        with open(os.path.join(directory, "global.css"), encoding="utf-8") as f:
            compiled = f.read()
        with open(os.path.join(css.SNAPSHOT_DIR, "global.css"), encoding="utf-8") as f:
            snapshot = f.read()
        self.assertNotEqual(compiled, snapshot)
        self.assertIn("#272822", compiled)
        self.assertIsNotNone(css.komodo_stylesheet().rule("#tabbrowser-tabs"))
        # Built once: the cached skin needs no Node any more.
        with mock.patch.object(interface, "node_executable", return_value=None):
            self.assertEqual(interface.activate(prefs), directory)

    @unittest.skipUnless(NODE, "needs Node.js")
    def test_compiling_the_default_colors_gives_the_snapshot(self):
        target = os.path.join(self.cache, "default")
        directory = interface.compile_skin(interface._snapshot_colors(), NODE, target=target)
        self.assertEqual(directory, target)
        for name in css.COMPILED_FILES:
            with open(os.path.join(directory, name), "rb") as a, \
                    open(os.path.join(css.SNAPSHOT_DIR, name), "rb") as b:
                self.assertEqual(a.read(), b.read(), name)


class FontTestCase(unittest.TestCase):
    def test_the_scheme_decides(self):
        # Default's window face ends in sans-serif, its size is 1rem.
        family, px = interface.font_settings(PrefSet(), "Desktop Sans", 14.0)
        if family is not None:
            self.assertEqual(family, effective_font(interface.DEFAULT_FONT))
        self.assertEqual(px, 14.0)

    def test_font_prefs(self):
        families = QFontDatabase.families()
        if not families:
            self.skipTest("no fonts (Qt's offscreen platform on Windows reads only PySide6/lib/fonts)")
        installed = families[0]
        prefs = PrefSet()
        prefs.set("interface-font-defer", False)
        prefs.set("interface-font", installed)
        prefs.set("interface-font-size", "1.5rem")
        self.assertEqual(interface.font_settings(prefs, "Desktop Sans", 14.0), (installed, 21.0))
        prefs.set("interface-font-size", "12px")
        self.assertEqual(interface.font_settings(prefs, "Desktop Sans", 14.0)[1], 12.0)
        prefs.set("interface-font-size", "9")
        self.assertEqual(interface.font_settings(prefs, "Desktop Sans", 14.0)[1], 9.0)
        prefs.set("interface-font-size", "big")
        self.assertEqual(interface.font_settings(prefs, "Desktop Sans", 14.0)[1], 14.0)
        prefs.set("interface-font", "sans-serif")
        self.assertIsNone(interface.font_settings(prefs, "Desktop Sans", 14.0)[0])


class WatchTestCase(unittest.TestCase):
    def test_refreshes_once_per_save(self):
        prefs = PrefSet()
        with mock.patch.object(interface, "refresh") as refresh:
            interface.watch(_app, prefs)
            prefs.set("interface-scheme", "Monokai")
            prefs.set("widget-scheme", "Monokai")
            prefs.set("editor-scheme", "Monokai")
            QCoreApplication.processEvents()
            refresh.assert_called_once_with(_app, prefs)
            prefs.set("showWhitespace", True)
            QCoreApplication.processEvents()
            self.assertEqual(refresh.call_count, 1)


if __name__ == "__main__":
    unittest.main()
